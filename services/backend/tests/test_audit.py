import asyncio
from datetime import datetime, timedelta

import pytest
from bson import ObjectId

from app import audit

STARTED = datetime(2026, 11, 30, 19, 0, 0)
FINISHED = STARTED + timedelta(seconds=362)


def before_start(seconds: int = 60) -> ObjectId:
    """Un id de un documento del dataset: creado antes de que empezara la limpieza."""
    return ObjectId.from_datetime(STARTED - timedelta(seconds=seconds))


WINNER, LOSER, OTHER = before_start(6), before_start(5), before_start(4)
LLM, ORPHAN, HIDDEN = before_start(3), before_start(2), before_start(1)
NEW_VOTE = ObjectId.from_datetime(FINISHED + timedelta(hours=1))  # posterior: no se revisó


def change(field, rule, before, after, note=None):
    return {"field": field, "rule": rule, "before": before, "after": after, "note": note}


MOVIES = [
    {"_id": WINNER, "title": "Black Rain", "year": 1989, "deleted": False, "deletedReason": None, "mergedInto": None},
    {"_id": LOSER, "title": "Black Rain", "year": 1989, "deleted": True, "deletedReason": "duplicateMovie", "mergedInto": WINNER},
    {"_id": OTHER, "title": "Other", "year": 2000, "deleted": False, "deletedReason": None, "mergedInto": None},
]
REVIEWS = [
    {"_id": LLM, "movie_id": WINNER, "user_id": "usr_1", "user_name": "Ana", "user_email": "ana@x.com",
     "comment": "Loved it.", "rating": 4, "deleted": False, "deletedReason": None},
    {"_id": ORPHAN, "movie_id": ObjectId(), "user_id": "usr_2", "user_name": "Bruno", "comment": "x",
     "rating": 3, "deleted": True, "deletedReason": "orphan"},
    {"_id": HIDDEN, "movie_id": WINNER, "user_id": "usr_3", "user_name": "Carla", "comment": "asdf",
     "rating": 2, "deleted": False, "deletedReason": None, "commentHidden": True},
    {"_id": NEW_VOTE, "movie_id": WINNER, "user_id": "usr_4", "rating": 5, "deleted": False, "deletedReason": None},
]  # fmt: skip
AUDIT = [
    {"_id": LOSER, "collection": "movies", "changes": [
        change("year", "P1", "1989è", 1989), change("deleted", "G2", None, True)]},
    {"_id": OTHER, "collection": "movies", "changes": [change("title", "P4", "  Other ", "Other")]},
    {"_id": LLM, "collection": "reviews", "changes": [
        change("movie_id", "G2", LOSER, WINNER), change("rating", "B15", None, 4, "gemini-x: Lo elogia.")]},
    {"_id": ORPHAN, "collection": "reviews", "changes": [change("deleted", "B11", None, True)]},
    {"_id": HIDDEN, "collection": "reviews", "changes": [
        change("commentHidden", "B7", False, True), change("date", "B2", 1_756_000_000_000, datetime(2025, 8, 24))]},
]  # fmt: skip
def one(field):
    """Los campos de una regla que tocó ese campo una sola vez."""
    return [{"field": field, "changes": 1}]


DONE = {"_id": "state", "status": "done", "startedAt": STARTED, "finishedAt": FINISHED}


# --- Valores --------------------------------------------------------------------------


def test_to_json_keeps_raw_values_and_converts_ids_and_dates():
    oid = ObjectId()
    assert audit.to_json(
        {"a": oid, "b": datetime(2025, 8, 24), "c": [1_756_000_000_000, "  Other ", None]}
    ) == {"a": str(oid), "b": "2025-08-24T00:00:00+00:00", "c": [1_756_000_000_000, "  Other ", None]}


# --- Contra Mongo -----------------------------------------------------------------------


def run(mongo_uri: str, call):
    from pymongo import AsyncMongoClient

    async def go():
        client = AsyncMongoClient(mongo_uri)
        try:
            return await call(client)
        finally:
            await client.close()

    return asyncio.run(go())


def insert(mongo_uri: str, mark: dict | None = DONE) -> None:
    import pymongo

    with pymongo.MongoClient(mongo_uri) as client:
        db = client.get_default_database()
        db.movies.insert_many(MOVIES)
        db.reviews.insert_many(REVIEWS)
        db.audit.insert_many(AUDIT)
        if mark is not None:
            db.cleaning.insert_one(mark)


@pytest.mark.mongo
@pytest.mark.parametrize("mark", [None, {**DONE, "status": "running"}], ids=["sin marca", "running"])
def test_not_available_until_cleaning_is_done(mongo_uri, mark):
    insert(mongo_uri, mark)
    with pytest.raises(audit.NotCleaned):
        run(mongo_uri, audit.summary)
    with pytest.raises(audit.NotCleaned):
        run(mongo_uri, lambda client: audit.records(client, None, None, 1))


@pytest.mark.mongo
def test_summary_totals_deletions_and_rules(mongo_uri):
    insert(mongo_uri)
    result = run(mongo_uri, audit.summary)

    assert result["cleaning"] == {
        "startedAt": "2026-11-30T19:00:00+00:00",
        "finishedAt": "2026-11-30T19:06:02+00:00",
        "seconds": 362.0,
    }
    assert result["totals"] == {
        "movies": {"reviewed": 3, "modified": 2, "deleted": {"duplicateMovie": 1}},
        # El voto posterior a la limpieza no cuenta como revisado.
        "reviews": {"reviewed": 3, "modified": 3, "deleted": {"orphan": 1}},
    }
    rules = {(r["collection"], r["rule"]): (r["changes"], r["documents"], r["fields"]) for r in result["rules"]}
    assert rules == {
        ("movies", "P1"): (1, 1, one("year")),
        ("movies", "G2"): (1, 1, one("deleted")),
        ("movies", "P4"): (1, 1, one("title")),
        ("reviews", "G2"): (1, 1, one("movie_id")),
        ("reviews", "B15"): (1, 1, one("rating")),
        ("reviews", "B11"): (1, 1, one("deleted")),
        ("reviews", "B7"): (1, 1, one("commentHidden")),
        ("reviews", "B2"): (1, 1, one("date")),
    }


@pytest.mark.mongo
def test_a_rule_on_two_fields_is_one_row_counting_documents_once(mongo_uri):
    insert(mongo_uri)
    import pymongo

    with pymongo.MongoClient(mongo_uri) as client:
        client.get_default_database().audit.update_one(
            {"_id": OTHER},
            {"$push": {"changes": {"$each": [change("awards.wins", "A25", 5, 3), change("awards.nominations", "A25", 2, 4)]}}},
        )
        client.get_default_database().audit.update_one(
            {"_id": LOSER}, {"$push": {"changes": change("awards.wins", "A25", 1, 0)}}
        )
    [a25] = [r for r in run(mongo_uri, audit.summary)["rules"] if r["rule"] == "A25"]
    assert (a25["changes"], a25["documents"]) == (3, 2)  # 2 películas, no 3
    assert a25["fields"] == [{"field": "awards.wins", "changes": 2}, {"field": "awards.nominations", "changes": 1}]


@pytest.mark.mongo
def test_records_identify_each_document(mongo_uri):
    insert(mongo_uri)
    result = run(mongo_uri, lambda client: audit.records(client, None, None, 1))
    assert (result["total"], result["page"], result["pageSize"]) == (5, 1, audit.PAGE_SIZE)
    items = {i["id"]: i for i in result["items"]}

    loser = items[str(LOSER)]
    assert (loser["title"], loser["deleted"], loser["deletedReason"], loser["mergedInto"]) == (
        "Black Rain", True, "duplicateMovie", str(WINNER)
    )
    assert loser["changes"][0] == change("year", "P1", "1989è", 1989)

    llm = items[str(LLM)]
    assert (llm["movieTitle"], llm["userName"], llm["comment"]) == ("Black Rain", "Ana", "Loved it.")
    assert llm["changes"][0]["before"] == str(LOSER)
    assert llm["changes"][1]["note"] == "gemini-x: Lo elogia."
    assert "user_email" not in llm and "userEmail" not in llm

    # Se ve el texto oculto y el valor crudo de antes (epoch), sin embellecer.
    hidden = items[str(HIDDEN)]
    assert hidden["comment"] == "asdf"
    assert hidden["changes"][1]["before"] == 1_756_000_000_000
    assert hidden["changes"][1]["after"] == "2025-08-24T00:00:00+00:00"


@pytest.mark.mongo
@pytest.mark.parametrize(
    "collection, rule, expected",
    [("movies", None, {LOSER, OTHER}), (None, "G2", {LOSER, LLM}), ("reviews", "G2", {LLM}), (None, "Z9", set())],
)
def test_records_filter_by_collection_and_rule(mongo_uri, collection, rule, expected):
    insert(mongo_uri)
    result = run(mongo_uri, lambda client: audit.records(client, collection, rule, 1))
    assert {i["id"] for i in result["items"]} == {str(x) for x in expected}
    assert result["total"] == len(expected)


@pytest.mark.mongo
def test_records_paginate(mongo_uri, monkeypatch):
    insert(mongo_uri)
    monkeypatch.setattr(audit, "PAGE_SIZE", 2)
    pages = [run(mongo_uri, lambda client, p=p: audit.records(client, None, None, p)) for p in (1, 2, 3, 4)]
    ids = [i["id"] for page in pages for i in page["items"]]
    assert [len(page["items"]) for page in pages] == [2, 2, 1, 0]
    assert ids == sorted(ids) and len(set(ids)) == 5
