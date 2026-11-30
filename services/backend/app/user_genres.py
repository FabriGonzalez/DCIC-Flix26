"""Los géneros que elige el usuario en el onboarding (docs/recomendador.md 3.5, R7).

    GET /genres                {items: [...]}                       los que se ofrecen, en orden
    GET /users/{id}/genres     {genres: [...] | null, hasVotes}     null: nunca se le preguntó
    PUT /users/{id}/genres     {genres: [...]}                      de 1 a 3, o [] para saltear

Se guardan en el mismo documento de `users`, campo `genres`. La carga de usuarios no lo
pisa: agrega los que faltan y no toca los que están (users.py). Sin el campo, al usuario
nunca se le preguntó; con [], salteó el onboarding y no se le vuelve a ofrecer solo.

Solo ordenan la portada: no entran en el puntaje por contenido, que sale de los votos.
"""

from typing import Any

from pymongo import AsyncMongoClient

from app import users

# Los 25 géneros del dataset limpio menos Short (un formato, no un tema), News (43
# películas) y Talk-Show (1). De más a menos películas, como las filas por género. Fija y
# no pedida al recommender: así guardar los géneros no depende de que esté listo.
OFFERED = (
    "Drama", "Comedy", "Romance", "Thriller", "Crime", "Action",
    "Adventure", "Documentary", "Horror", "Biography", "Family", "Mystery",
    "Fantasy", "Sci-Fi", "History", "Animation", "Music", "War",
    "Musical", "Sport", "Western", "Film-Noir",
)
MAX_CHOSEN = 3  # con más, la elección deja de decir algo


class Invalid(Exception):
    """El cuerpo del PUT no es una elección válida: 422."""


class UnknownUser(Exception):
    """No existe el usuario: 404."""


def validate(body: Any) -> list[str]:
    """La lista de géneros del cuerpo, en el orden en que vino. Lanza Invalid."""
    if not isinstance(body, dict) or not isinstance(body.get("genres"), list):
        raise Invalid('el cuerpo tiene que ser {"genres": [...]}')
    genres = body["genres"]
    if len(genres) > MAX_CHOSEN:
        raise Invalid(f"se eligen como mucho {MAX_CHOSEN} géneros")
    unknown = [g for g in genres if g not in OFFERED]  # también descarta lo que no es texto
    if unknown:
        raise Invalid(f"géneros que no se ofrecen: {unknown}")
    if len(set(genres)) != len(genres):
        raise Invalid("hay géneros repetidos")
    return genres


async def saved(mongo: AsyncMongoClient, user_id: str) -> list[str] | None:
    """Los géneros guardados; None si nunca eligió ni salteó. Lanza UnknownUser o PyMongoError."""
    doc = await mongo.get_default_database()[users.COLLECTION].find_one({"_id": user_id}, {"genres": 1})
    if doc is None:
        raise UnknownUser(user_id)
    genres = doc.get("genres")
    return [g for g in genres if isinstance(g, str)] if isinstance(genres, list) else None


async def has_votes(mongo: AsyncMongoClient, user_id: str) -> bool:
    """Si tiene algún voto activo: con votos, el onboarding no hace falta."""
    found = await mongo.get_default_database()[users.REVIEWS].find_one(users.votes_filter(user_id), {"_id": 1})
    return found is not None


async def read(mongo: AsyncMongoClient, user_id: str) -> dict:
    """Lanza UnknownUser o PyMongoError."""
    genres = await saved(mongo, user_id)
    return {"genres": genres, "hasVotes": await has_votes(mongo, user_id)}


async def save(mongo: AsyncMongoClient, user_id: str, genres: list[str]) -> dict:
    """Reemplaza la elección. Lanza UnknownUser o PyMongoError."""
    result = await mongo.get_default_database()[users.COLLECTION].update_one(
        {"_id": user_id}, {"$set": {"genres": genres}}
    )
    if result.matched_count == 0:
        raise UnknownUser(user_id)
    return {"genres": genres}
