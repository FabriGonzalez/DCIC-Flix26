"""Catálogo para el frontend: GET /movies (README, "Catálogo").

La consigna pide que el catálogo se pueda recorrer en todo momento, también mientras se
limpia. En ese rato `movies` tiene los datos crudos (year en texto, géneros como texto,
duplicados, sin `deleted`) y el cleaning-agent los va reemplazando por _id.

Criterio: el backend no rescata nada, valida. Cada campo se devuelve solo si cumple lo que
garantiza el contrato limpio (analysis/ANOMALIAS.md, sección 7); si no, sale null. Corregir
es trabajo del cleaning-agent: repetir sus reglas acá sería mantenerlas en dos lugares
para cubrir los segundos que dura la limpieza.
"""

import logging
from typing import Any

from bson import ObjectId
from pymongo import AsyncMongoClient

from dcicflix_common import text

COLLECTION = "movies"
PAGE_SIZE = 24  # divisible por 2, 3, 4 y 6: la grilla queda completa en cualquier ancho

# Las copias duplicadas tienen deleted: true. $ne y no `deleted: false` porque, durante la
# limpieza, los documentos crudos todavía no tienen el campo.
ACTIVE = {"deleted": {"$ne": True}}

log = logging.getLogger("backend")

# Solo lo que muestra la tarjeta: no traer plot, cast, tomatoes...
CARD_FIELDS = {"title": 1, "year": 1, "poster": 1, "genres": 1, "imdb.rating": 1, "imdb.votes": 1}


def _is_number(value: Any) -> bool:
    # bool es subclase de int en Python: True no es un año.
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def to_card(document: dict) -> dict:
    """Una película de Mongo (limpia o cruda) a la forma que muestra el frontend."""
    title = document.get("title")
    year = document.get("year")
    poster = document.get("poster")
    genres = document.get("genres")
    imdb = document.get("imdb")
    rating = imdb.get("rating") if isinstance(imdb, dict) else None
    return {
        "id": str(document["_id"]),
        "title": title if isinstance(title, str) else None,
        "year": year if isinstance(year, int) and not isinstance(year, bool) and year > 0 else None,
        "poster": poster if isinstance(poster, str) and poster.startswith("https://") else None,
        "genres": [g for g in genres if isinstance(g, str)] if isinstance(genres, list) else [],
        # La escala ×10 del crudo (72 en vez de 7,2) es un número, pero no cumple 0–10.
        "imdbRating": rating if _is_number(rating) and 0 < rating <= 10 else None,
    }


def title_filter(query: str) -> dict:
    """Filtro de búsqueda por título: contiene el texto, sin distinguir mayúsculas y con la
    normalización de `è` del dataset (text.contains)."""
    condition = text.contains(query)
    return {} if condition is None else {"title": condition}


def genre_filter(genre: str) -> dict:
    """Filtro por género, con el nombre exacto del dataset ("Sci-Fi").

    $elemMatch y no {"genres": genre}: este último también encuentra los crudos con el
    género como texto ("Drama"), que to_card devuelve sin géneros. Así, durante la limpieza
    solo aparecen las ya limpias, coherente con lo que muestra la tarjeta.
    """
    return {"genres": {"$elemMatch": {"$eq": genre}}} if genre else {}


def match(query: str, genre: str) -> dict:
    return {**ACTIVE, **title_filter(query), **genre_filter(genre)}


def pipeline(query: str, page: int, genre: str = "") -> list[dict]:
    """La página `page` (desde 1) del catálogo, de más a menos votada en IMDb."""
    return [
        {"$match": match(query, genre)},
        {"$project": CARD_FIELDS},
        # Ordenar directo por imdb.votes pondría primero los votos en texto del crudo
        # ("1,208"): en Mongo los strings van después de los números, y en orden
        # descendente quedan arriba. Lo que no es número cuenta como null y va al final.
        {"$addFields": {"sortVotes": {"$cond": [{"$isNumber": "$imdb.votes"}, "$imdb.votes", None]}}},
        # _id desempata: sin un orden total, una película podría repetirse o faltar entre páginas.
        {"$sort": {"sortVotes": -1, "_id": 1}},
        {"$skip": (page - 1) * PAGE_SIZE},
        {"$limit": PAGE_SIZE},
    ]


async def list_movies(mongo: AsyncMongoClient, query: str, page: int, genre: str = "") -> dict:
    """Lanza PyMongoError si Mongo no responde."""
    collection = mongo.get_default_database()[COLLECTION]
    total = await collection.count_documents(match(query, genre))
    cursor = await collection.aggregate(pipeline(query, page, genre))
    documents = await cursor.to_list()
    return {
        "items": [to_card(d) for d in documents],
        "page": page,
        "pageSize": PAGE_SIZE,
        "total": total,
    }


async def cards_by_id(mongo: AsyncMongoClient, ids: list[str]) -> dict[str, dict]:
    """Las tarjetas de las películas activas entre esos ids, en una sola consulta.

    Para lo que devuelve el recommender (similares, rankings): su índice se arma con la base
    ya limpia, así que no debería faltar ninguna. Si falta, se anota y quien llama la saltea:
    mejor una fila más corta que ninguna. Lanza PyMongoError si Mongo no responde.
    """
    wanted = [ObjectId(i) for i in ids if ObjectId.is_valid(i)]
    cursor = mongo.get_default_database()[COLLECTION].find({"_id": {"$in": wanted}, **ACTIVE}, CARD_FIELDS)
    found = {str(d["_id"]): to_card(d) for d in await cursor.to_list()}
    missing = sorted(set(ids) - found.keys())
    if missing:
        log.warning("el recommender devolvió películas que no están activas en Mongo: %s", missing)
    return found
