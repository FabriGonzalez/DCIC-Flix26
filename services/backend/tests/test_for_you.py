import asyncio

import httpx
import pytest
from bson import ObjectId

from app import catalog, for_you, recommender, users

URL = "http://recommender:8000"


def fake_recommender(source: str = "ranking", items: list[dict] | None = None, ranking_of: dict | None = None, seen=None):
    """/users/{id}/recommendations con ese source e items; /rankings?genre= con (id, wr) por género."""
    ranking_of = ranking_of or {}

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request.url)
        if request.url.path == "/rankings":
            genre = request.url.params["genre"]
            if genre not in ranking_of:
                return httpx.Response(404, json={"detail": "el género no existe"})
            limit = int(request.url.params["limit"])
            ranked = [{"movie_id": i, "wr": wr} for i, wr in ranking_of[genre]][:limit]
            return httpx.Response(200, json={"genre": genre, "items": ranked})
        return httpx.Response(200, json={"source": source, "items": items or []})

    return handler


# --- Unión de rankings por género (sin Mongo) -------------------------------------------


def run_genre_ids(handler, genres: list[str], exclude: set[str] = frozenset()) -> list[str]:
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            return await for_you.genre_ids(http, URL, genres, set(exclude))

    return asyncio.run(go())


def test_union_is_ordered_by_wr_without_repeats():
    handler = fake_recommender(ranking_of={
        "Drama": [("a", 4.5), ("b", 4.0), ("c", 3.0)],
        "Crime": [("b", 4.0), ("d", 4.2)],
    })
    assert run_genre_ids(handler, ["Drama", "Crime"]) == ["a", "d", "b", "c"]


def test_ties_are_broken_by_id():
    handler = fake_recommender(ranking_of={"Drama": [("z", 4.0), ("m", 4.0)], "Crime": [("a", 4.0)]})
    assert run_genre_ids(handler, ["Drama", "Crime"]) == ["a", "m", "z"]


def test_voted_are_excluded_and_each_genre_asks_for_more_to_stay_exact():
    # Las votadas ocupan los primeros puestos: pidiendo solo LIMIT faltarían películas.
    voted = {f"v{n}" for n in range(3)}
    best = [(f"v{n}", 5.0) for n in range(3)] + [(f"m{n:02}", 4.0 - n / 100) for n in range(20)]
    seen = []
    result = run_genre_ids(fake_recommender(ranking_of={"Drama": best}, seen=seen), ["Drama"], voted)
    assert result == [f"m{n:02}" for n in range(for_you.LIMIT)]
    assert seen[0].params["limit"] == str(for_you.LIMIT + 3)


def test_ask_never_exceeds_the_recommender_maximum():
    seen = []
    voted = {f"v{n}" for n in range(200)}
    run_genre_ids(fake_recommender(ranking_of={"Drama": []}, seen=seen), ["Drama"], voted)
    assert seen[0].params["limit"] == str(for_you.RANKING_MAX)


def test_unknown_genre_is_skipped(caplog):
    handler = fake_recommender(ranking_of={"Drama": [("a", 4.0)]})
    assert run_genre_ids(handler, ["Drama", "Telenovela"]) == ["a"]
    assert "Telenovela" in caplog.text


@pytest.mark.parametrize("code", [503, 500])
def test_recommender_error_in_a_ranking_is_unavailable(code):
    with pytest.raises(recommender.RecommenderUnavailable):
        run_genre_ids(lambda request: httpx.Response(code, json={"detail": "x"}), ["Drama"])


# --- Contra Mongo -----------------------------------------------------------------------


def insert(mongo_uri: str, collection: str, documents: list[dict]) -> None:
    import pymongo

    with pymongo.MongoClient(mongo_uri) as client:
        client.get_default_database()[collection].insert_many(documents)


def run_for_user(mongo_uri: str, handler, user_id: str) -> dict | None:
    from pymongo import AsyncMongoClient

    async def go():
        client = AsyncMongoClient(mongo_uri)
        try:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
                return await for_you.for_user(http, URL, client, user_id)
        finally:
            await client.close()

    return asyncio.run(go())


def movies(mongo_uri: str, *titles: str) -> list[ObjectId]:
    ids = [ObjectId() for _ in titles]
    insert(mongo_uri, catalog.COLLECTION, [
        {"_id": i, "title": t, "deleted": False} for i, t in zip(ids, titles)
    ])
    return ids


def vote(user_id: str, movie_id: ObjectId, rating, deleted: bool = False) -> dict:
    return {"user_id": user_id, "movie_id": movie_id, "rating": rating, "deleted": deleted}


@pytest.mark.mongo
def test_content_keeps_the_recommender_order_and_explains_with_the_voted_title(mongo_uri):
    voted, first, second = movies(mongo_uri, "Votada", "Primera", "Segunda")
    insert(mongo_uri, users.COLLECTION, [{"_id": "usr_0001", "name": "Ana"}])
    handler = fake_recommender("content", [
        {"movie_id": str(second), "score": 0.9, "because": str(voted)},
        {"movie_id": str(first), "score": 0.5, "because": None},
    ])
    result = run_for_user(mongo_uri, handler, "usr_0001")
    assert result["source"] == "content"
    assert [card["title"] for card in result["items"]] == ["Segunda", "Primera"]
    assert result["items"][0]["because"] == {"id": str(voted), "title": "Votada"}
    assert result["items"][1]["because"] is None
    assert result["items"][1] == {**catalog.to_card({"_id": first, "title": "Primera"}), "because": None}


@pytest.mark.mongo
def test_content_ignores_the_saved_genres(mongo_uri):
    (movie,) = movies(mongo_uri, "Por contenido")
    insert(mongo_uri, users.COLLECTION, [{"_id": "usr_0001", "name": "Ana", "genres": ["Drama"]}])
    seen = []
    handler = fake_recommender("content", [{"movie_id": str(movie), "score": 1.0, "because": None}], seen=seen)
    assert [c["title"] for c in run_for_user(mongo_uri, handler, "usr_0001")["items"]] == ["Por contenido"]
    assert [url.path for url in seen] == ["/users/usr_0001/recommendations"]  # sin pedir rankings


@pytest.mark.mongo
def test_without_useful_votes_but_with_genres_it_is_the_best_of_those_genres(mongo_uri):
    drama, crime, comedy = movies(mongo_uri, "Drama", "Crimen", "Comedia")
    insert(mongo_uri, users.COLLECTION, [{"_id": "usr_2001", "name": "Ana", "genres": ["Drama", "Crime"]}])
    handler = fake_recommender("ranking", ranking_of={
        "Drama": [(str(drama), 4.0)], "Crime": [(str(crime), 4.5)], "Comedy": [(str(comedy), 5.0)],
    })
    result = run_for_user(mongo_uri, handler, "usr_2001")
    assert result["source"] == "genres"
    assert [card["title"] for card in result["items"]] == ["Crimen", "Drama"]
    assert all(card["because"] is None for card in result["items"])


@pytest.mark.mongo
def test_genres_row_leaves_out_what_the_user_already_voted(mongo_uri):
    # Votos todos negativos: el recommender responde "ranking", pero el usuario ya las vio.
    disliked, deleted_vote, other = movies(mongo_uri, "La odió", "Voto borrado", "Otra")
    insert(mongo_uri, users.COLLECTION, [{"_id": "usr_0001", "name": "Ana", "genres": ["Drama"]}])
    insert(mongo_uri, users.REVIEWS, [
        vote("usr_0001", disliked, 1),
        vote("usr_0001", deleted_vote, 1, deleted=True),
        vote("usr_0002", other, 1),  # de otro usuario
    ])
    handler = fake_recommender("ranking", ranking_of={
        "Drama": [(str(disliked), 5.0), (str(deleted_vote), 4.8), (str(other), 4.5)],
    })
    result = run_for_user(mongo_uri, handler, "usr_0001")
    assert [card["title"] for card in result["items"]] == ["Voto borrado", "Otra"]


@pytest.mark.mongo
@pytest.mark.parametrize("saved", [None, []], ids=["never-asked", "skipped"])
def test_without_votes_or_genres_there_is_no_row(mongo_uri, saved):
    user = {"_id": "usr_2001", "name": "Ana"}
    if saved is not None:
        user["genres"] = saved
    insert(mongo_uri, users.COLLECTION, [user])
    seen = []
    result = run_for_user(mongo_uri, fake_recommender("ranking", [{"movie_id": "x", "score": 4.0, "because": None}], seen=seen), "usr_2001")
    assert result == {"source": "none", "items": []}
    assert all(url.path != "/rankings" for url in seen)


@pytest.mark.mongo
def test_unknown_user_is_none_without_asking_the_recommender(mongo_uri):
    def handler(request):
        raise AssertionError("no debería pedirle nada al recommender")

    assert run_for_user(mongo_uri, handler, "../health") is None


@pytest.mark.mongo
def test_recommender_down_is_unavailable(mongo_uri):
    insert(mongo_uri, users.COLLECTION, [{"_id": "usr_0001", "name": "Ana"}])

    def handler(request):
        raise httpx.ConnectError("recommender caído")

    with pytest.raises(recommender.RecommenderUnavailable):
        run_for_user(mongo_uri, handler, "usr_0001")
