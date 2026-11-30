"""La fila "Para vos" de la portada: GET /users/{id}/recommendations (docs/recomendador.md 3.5).

| Caso                                  | source    | Fila                                               |
| :------------------------------------ | :-------- | :------------------------------------------------- |
| Votos que dicen algo del gusto        | "content" | La del recommender por contenido, con `because`    |
| Si no, con géneros elegidos           | "genres"  | Lo mejor (WR) dentro de sus géneros, sin lo votado |
| Sin votos ni géneros (o salteó)       | "none"    | Vacía: las filas por género ya muestran lo mismo   |

"Votos que dicen algo" lo decide el recommender: responde "ranking" tanto sin votos como
con votos todos por debajo del promedio del usuario (9.3). En el segundo caso el usuario
ya votó películas, y la fila por géneros no las repite.

El recommender no se entera de los géneros (3.5): el backend une los rankings de cada uno.
Si cada ranking trae las LIMIT + n mejores de su género (n = votadas a sacar), las LIMIT
mejores de la unión sin las votadas están seguro entre ellas: el resultado es exacto.
"""

import asyncio
import logging
from urllib.parse import quote

import httpx
from pymongo import AsyncMongoClient

from app import catalog, rankings, recommender, user_genres, users

LIMIT = rankings.PER_ROW  # igual que las filas por género, para que se vea como una más
RANKING_MAX = 100  # el máximo de `limit` del recommender (9.4)

CONTENT, GENRES, NONE = "content", "genres", "none"

log = logging.getLogger("backend")


async def voted_ids(mongo: AsyncMongoClient, user_id: str) -> set[str]:
    """Las películas que el usuario votó."""
    cursor = mongo.get_default_database()[users.REVIEWS].find(users.votes_filter(user_id), {"_id": 0, "movie_id": 1})
    return {str(d["movie_id"]) for d in await cursor.to_list()}


async def genre_ids(http: httpx.AsyncClient, url: str, genres: list[str], exclude: set[str]) -> list[str]:
    """Las LIMIT mejores por WR entre los rankings de esos géneros, sin repetir ni las excluidas."""
    per_genre = min(LIMIT + len(exclude), RANKING_MAX)
    bodies = await asyncio.gather(
        *(recommender.get(http, url, "/rankings", {"genre": g, "limit": per_genre}, missing_ok=True) for g in genres)
    )
    best: dict[str, float] = {}
    for genre, body in zip(genres, bodies):
        if body is None:
            # Un género guardado que el recommender no tiene: se saltea, no rompe la fila.
            log.warning("el recommender no tiene el género %r del usuario", genre)
            continue
        for item in body["items"]:
            if item["movie_id"] not in exclude:
                best[item["movie_id"]] = item["wr"]
    # El id desempata: dos pedidos iguales dan la misma fila.
    return sorted(best, key=lambda i: (-best[i], i))[:LIMIT]


async def for_user(http: httpx.AsyncClient, url: str, mongo: AsyncMongoClient, user_id: str) -> dict | None:
    """None si el usuario no existe. Lanza RecommenderUnavailable o PyMongoError."""
    try:
        genres = await user_genres.saved(mongo, user_id) or []  # nunca eligió o salteó: igual
    except user_genres.UnknownUser:
        return None
    # El id ya existe en `users`, pero va en el path del pedido: se escapa igual.
    body = await recommender.get(http, url, f"/users/{quote(user_id, safe='')}/recommendations", {"limit": LIMIT})
    if body["source"] == "content":
        source = CONTENT
        picks = [(item["movie_id"], item["because"]) for item in body["items"]]
    elif genres:
        source = GENRES
        picks = [(i, None) for i in await genre_ids(http, url, genres, await voted_ids(mongo, user_id))]
    else:
        return {"source": NONE, "items": []}

    # Las recomendadas y las votadas que las explican, en una sola consulta.
    wanted = [i for i, _ in picks] + [b for _, b in picks if b is not None]
    found = await catalog.cards_by_id(mongo, list(dict.fromkeys(wanted)))
    items = [{**found[i], "because": _because(found.get(b))} for i, b in picks if i in found]
    return {"source": source, "items": items}


def _because(card: dict | None) -> dict | None:
    """La película votada que más aportó, para "porque votaste…"."""
    return None if card is None else {"id": card["id"], "title": card["title"]}
