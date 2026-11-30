"""Auditoría de la limpieza para /audit: GET /audit/summary y GET /audit/records.

Lee la colección `audit` que escribe el cleaning-agent: un registro por documento cambiado,
`{_id, collection, changes: [{field, rule, before, after, note}]}` (analysis/ANOMALIAS.md,
sección 7). Solo tiene sentido con la limpieza terminada: a medias, los números confunden.

Los valores de `before` salen tal como estaban en el dataset (una fecha epoch es un número):
lo que se audita es lo que había, no una versión embellecida.
"""

from datetime import datetime, timezone
from typing import Any

from bson import ObjectId
from pymongo import AsyncMongoClient

from dcicflix_common import cleaning

AUDIT = "audit"
COLLECTIONS = ("movies", "reviews")
PAGE_SIZE = 20


class NotCleaned(Exception):
    """La limpieza todavía no terminó: no hay auditoría completa que mostrar."""


def _db(mongo: AsyncMongoClient):
    return mongo.get_default_database()


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc).isoformat() if value.tzinfo is None else value.isoformat()


def to_json(value: Any) -> Any:
    """Un valor de Mongo a JSON sin perder qué era: ObjectId y fechas pasan a texto."""
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, datetime):
        return _iso(value)
    if isinstance(value, dict):
        return {key: to_json(item) for key, item in value.items()}
    if isinstance(value, list):
        return [to_json(item) for item in value]
    return value


async def _finished_mark(mongo: AsyncMongoClient) -> dict:
    mark = await _db(mongo)[cleaning.COLLECTION].find_one({"_id": cleaning.DOCUMENT_ID})
    if mark is None or mark.get(cleaning.STATUS_FIELD) != cleaning.DONE:
        raise NotCleaned
    return mark


async def summary(mongo: AsyncMongoClient) -> dict:
    """Totales, descartes por motivo y cambios por regla. Lanza NotCleaned o PyMongoError."""
    mark = await _finished_mark(mongo)
    db = _db(mongo)
    started, finished = mark.get("startedAt"), mark.get("finishedAt")
    # Lo que revisó la limpieza: los documentos creados antes de que empezara. Las reseñas
    # de votos posteriores tienen un ObjectId más nuevo y no cuentan.
    reviewed = {"_id": {"$lt": ObjectId.from_datetime(started)}} if isinstance(started, datetime) else {}

    totals = {}
    for name in COLLECTIONS:
        deleted = await db[name].aggregate([
            {"$match": {**reviewed, "deleted": True}},
            {"$group": {"_id": "$deletedReason", "count": {"$sum": 1}}},
        ])  # fmt: skip
        totals[name] = {
            "reviewed": await db[name].count_documents(reviewed),
            "modified": await db[AUDIT].count_documents({"collection": name}),
            "deleted": {row["_id"]: row["count"] async for row in deleted},
        }

    # Una fila por regla, con sus campos. Los documentos se cuentan por regla y no se suman
    # campo a campo: A25 cambia victorias y nominaciones de las mismas 2.577 películas.
    # Cada conteo agrupa dos veces: la primera junta los cambios de cada documento, así la
    # segunda cuenta documentos distintos sin armar listas de ids (A16 toca 17.000 películas).
    def count_by(*keys: str) -> list[dict]:
        group = {"collection": "$collection", **{key: f"$changes.{key}" for key in keys}}
        return [
            {"$unwind": "$changes"},
            {"$group": {"_id": {**group, "doc": "$_id"}, "changes": {"$sum": 1}}},
            {"$group": {
                "_id": {key: f"$_id.{key}" for key in group},
                "changes": {"$sum": "$changes"},
                "documents": {"$sum": 1},
            }},
        ]  # fmt: skip

    fields: dict[tuple, list[dict]] = {}
    async for row in await db[AUDIT].aggregate([*count_by("rule", "field"), {"$sort": {"changes": -1, "_id.field": 1}}]):
        key = (row["_id"]["collection"], row["_id"]["rule"])
        fields.setdefault(key, []).append({"field": row["_id"]["field"], "changes": row["changes"]})
    rules = [
        {
            "collection": row["_id"]["collection"],
            "rule": row["_id"]["rule"],
            "changes": row["changes"],
            "documents": row["documents"],
            "fields": fields[(row["_id"]["collection"], row["_id"]["rule"])],
        }
        async for row in await db[AUDIT].aggregate(
            [*count_by("rule"), {"$sort": {"_id.collection": 1, "changes": -1, "_id.rule": 1}}]
        )
    ]

    return {
        "cleaning": {
            "startedAt": _iso(started),
            "finishedAt": _iso(finished),
            "seconds": (finished - started).total_seconds() if started and finished else None,
        },
        "totals": totals,
        "rules": rules,
    }


async def records(mongo: AsyncMongoClient, collection: str | None, rule: str | None, page: int) -> dict:
    """Registros paginados, con lo necesario para reconocer cada documento. Lanza NotCleaned."""
    await _finished_mark(mongo)
    db = _db(mongo)
    query: dict = {}
    if collection:
        query["collection"] = collection
    if rule:
        query["changes.rule"] = rule
    total = await db[AUDIT].count_documents(query)
    cursor = db[AUDIT].find(query).sort("_id", 1).skip((page - 1) * PAGE_SIZE).limit(PAGE_SIZE)
    found = await cursor.to_list()

    # Una consulta por colección para toda la página, no una por registro.
    movie_ids = [r["_id"] for r in found if r["collection"] == "movies"]
    review_ids = [r["_id"] for r in found if r["collection"] == "reviews"]
    review_fields = {"movie_id": 1, "user_id": 1, "user_name": 1, "comment": 1, "deleted": 1, "deletedReason": 1}
    reviews = {d["_id"]: d async for d in db.reviews.find({"_id": {"$in": review_ids}}, review_fields)}
    movie_ids += [d["movie_id"] for d in reviews.values() if isinstance(d.get("movie_id"), ObjectId)]
    movie_fields = {"title": 1, "year": 1, "deleted": 1, "deletedReason": 1, "mergedInto": 1}
    movies = {d["_id"]: d async for d in db.movies.find({"_id": {"$in": movie_ids}}, movie_fields)}

    items = []
    for record in found:
        doc = (movies if record["collection"] == "movies" else reviews).get(record["_id"], {})
        item = {
            "id": str(record["_id"]),
            "collection": record["collection"],
            "deleted": doc.get("deleted") is True,
            "deletedReason": doc.get("deletedReason"),
            "changes": to_json(record["changes"]),
        }
        if record["collection"] == "movies":
            item.update(title=doc.get("title"), year=doc.get("year"), mergedInto=to_json(doc.get("mergedInto")))
        else:
            movie = movies.get(doc.get("movie_id"), {})
            item.update(
                movieId=to_json(doc.get("movie_id")),
                movieTitle=movie.get("title"),
                userId=doc.get("user_id"),
                userName=doc.get("user_name"),
                # El texto, aunque esté oculto (B7): para auditar hay que poder ver qué se ocultó
                # y de qué texto infirió la nota el LLM (B15).
                comment=doc.get("comment"),
            )
        items.append(item)
    return {"items": items, "page": page, "pageSize": PAGE_SIZE, "total": total}
