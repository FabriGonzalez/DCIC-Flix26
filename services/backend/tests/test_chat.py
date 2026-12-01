import asyncio
import json

import httpx
import pymongo
import pytest
from bson import ObjectId

from app import catalog, chat, status, users

CHAT, RECOMMENDER = "http://chat:8000", "http://recommender:8000"
QUESTION = {"rol": "usuario", "texto": "¿Algo de Michael Mann?"}


# --- Forma del pedido y disponibilidad (sin Mongo) ----------------------------------------


@pytest.mark.parametrize(
    "body",
    [None, [], {}, {"mensajes": []}, {"mensajes": "hola"}, {"mensajes": [QUESTION], "user_id": ""},
     {"mensajes": [QUESTION], "user_id": 7}, {"mensajes": [QUESTION], "usuario": {"id": "usr_0001"}}],
)  # fmt: skip
def test_invalid_bodies(body):
    with pytest.raises(chat.Invalid):
        chat.parse(body)


def test_parse_keeps_the_messages_for_the_chat_to_validate():
    odd = {"rol": "quien sabe"}
    assert chat.parse({"mensajes": [odd], "user_id": "usr_0001"}) == ([odd], "usr_0001")


def probe(up, llm):
    p = chat.ChatProbe(None, CHAT)
    p.up, p.llm = up, llm
    return p


@pytest.mark.parametrize(
    ("state", "up", "llm", "expected"),
    [
        (status.CLEANING, True, True, {"available": False, "reason": "cleaning"}),
        (status.INDEXING, True, True, {"available": False, "reason": "indexing"}),
        (status.READY, False, False, {"available": False, "reason": "unavailable"}),
        (status.READY, True, False, {"available": False, "reason": "no-llm"}),
        (status.READY, True, True, {"available": True, "reason": None}),
    ],
)
def test_availability(state, up, llm, expected):
    assert chat.availability(state, probe(up, llm)) == expected


@pytest.mark.parametrize(
    ("handler", "up", "llm"),
    [
        (lambda r: httpx.Response(200, json={"status": "ok", "llm": True}), True, True),
        (lambda r: httpx.Response(200, json={"status": "ok", "llm": False}), True, False),
        (lambda r: httpx.Response(503, json={"status": "error", "llm": True}), False, False),
    ],
    ids=["con-key", "sin-key", "sin-mongo"],
)
def test_probe_reads_the_llm_flag(handler, up, llm):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            p = chat.ChatProbe(http, CHAT)
            try:
                await p.check()
            except httpx.HTTPStatusError:
                pass  # el monitor lo anota como error
            return p.up, p.llm

    assert asyncio.run(go()) == (up, llm)


# --- Contra Mongo ------------------------------------------------------------------------


def fake_chat(reply=None, status_code=200, seen=None, fail=False):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(json.loads(request.content))
        if fail:
            raise httpx.ConnectError("sin chat")
        return httpx.Response(status_code, json=reply if reply is not None else {"detail": "x"})

    return handler


def fake_recommender(items=(), down=False):
    def handler(request: httpx.Request) -> httpx.Response:
        if down:
            return httpx.Response(503, json={"detail": "sin índice", "phase": "indexing"})
        return httpx.Response(200, json={"source": "content", "items": list(items)})

    return handler


def ask(mongo_uri, chat_handler, user_id=None, recommender_handler=None, messages=(QUESTION,)):
    from pymongo import AsyncMongoClient

    async def go():
        client = AsyncMongoClient(mongo_uri)
        try:
            async with (
                httpx.AsyncClient(transport=httpx.MockTransport(chat_handler)) as chat_http,
                httpx.AsyncClient(transport=httpx.MockTransport(recommender_handler or fake_recommender())) as http,
            ):
                return await chat.ask(chat_http, CHAT, http, RECOMMENDER, client, list(messages), user_id)
        finally:
            await client.close()

    return asyncio.run(go())


@pytest.fixture
def heat_and_collateral(mongo_uri):
    ids = [ObjectId(), ObjectId()]
    with pymongo.MongoClient(mongo_uri) as client:
        db = client.get_default_database()
        db[catalog.COLLECTION].insert_many([
            {"_id": ids[0], "title": "Heat", "year": 1995, "deleted": False},
            {"_id": ids[1], "title": "Collateral", "year": 2004, "deleted": False},
        ])  # fmt: skip
        db[users.COLLECTION].insert_one({"_id": "usr_0001", "name": "Ana"})
    return [str(i) for i in ids]


@pytest.mark.mongo
def test_answer_with_cards_in_the_cited_order(mongo_uri, heat_and_collateral):
    heat, collateral = heat_and_collateral
    seen = []
    reply = {"texto": "Collateral y Heat.", "peliculas": [collateral, "f" * 24, heat]}
    result = ask(mongo_uri, fake_chat(reply, seen=seen))
    assert seen == [{"mensajes": [QUESTION]}]  # sin usuario, no hay "usuario"
    assert result["texto"] == "Collateral y Heat."
    assert [card["title"] for card in result["peliculas"]] == ["Collateral", "Heat"]  # sin la que no existe
    assert result["peliculas"][0] == catalog.to_card({"_id": ObjectId(collateral), "title": "Collateral", "year": 2004})


@pytest.mark.mongo
def test_with_user_the_chat_gets_their_for_you_ids(mongo_uri, heat_and_collateral):
    heat, collateral = heat_and_collateral
    seen = []
    items = [{"movie_id": collateral, "score": 0.9, "because": None}, {"movie_id": heat, "score": 0.5, "because": None}]
    ask(mongo_uri, fake_chat({"texto": "ok", "peliculas": []}, seen=seen), "usr_0001", fake_recommender(items))
    assert seen[0]["usuario"] == {"id": "usr_0001", "para_vos": [collateral, heat]}


@pytest.mark.mongo
def test_without_recommender_the_chat_answers_without_for_you(mongo_uri, heat_and_collateral):
    seen = []
    ask(mongo_uri, fake_chat({"texto": "ok", "peliculas": []}, seen=seen), "usr_0001", fake_recommender(down=True))
    assert seen[0]["usuario"] == {"id": "usr_0001", "para_vos": []}


@pytest.mark.mongo
def test_unknown_user(mongo_uri, heat_and_collateral):
    seen = []
    with pytest.raises(chat.UnknownUser):
        ask(mongo_uri, fake_chat({"texto": "ok", "peliculas": []}, seen=seen), "usr_9999")
    assert seen == []  # no llega al chat


@pytest.mark.mongo
@pytest.mark.parametrize(
    ("handler", "code", "detail"),
    [
        (fake_chat({"detail": [{"msg": "texto muy largo"}]}, 422), 422, [{"msg": "texto muy largo"}]),
        (fake_chat({"detail": "falta la API key"}, 503), 503, "falta la API key"),
        (fake_chat({"detail": "x"}, 500), 503, chat.UNAVAILABLE),
        (fake_chat(fail=True), 503, chat.UNAVAILABLE),
    ],
    ids=["422-del-chat", "503-del-chat", "500", "caido"],
)
def test_chat_errors(mongo_uri, heat_and_collateral, handler, code, detail):
    with pytest.raises(chat.ChatError) as error:
        ask(mongo_uri, handler)
    assert (error.value.status_code, error.value.detail) == (code, detail)
