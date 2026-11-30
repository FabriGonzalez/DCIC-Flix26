import asyncio

import pytest
from bson import ObjectId

from app import user_genres, users

# --- Lo que se ofrece y la validación ---------------------------------------------------


def test_offers_22_genres_without_the_excluded_ones():
    assert len(user_genres.OFFERED) == len(set(user_genres.OFFERED)) == 22
    assert not {"Short", "News", "Talk-Show"} & set(user_genres.OFFERED)
    assert "Film-Noir" in user_genres.OFFERED


@pytest.mark.parametrize("genres", [[], ["Drama"], ["Sci-Fi", "Film-Noir", "Drama"]])
def test_zero_to_three_offered_genres_are_valid_and_keep_their_order(genres):
    assert user_genres.validate({"genres": genres}) == genres


@pytest.mark.parametrize(
    "body",
    [
        None,
        ["Drama"],
        {},
        {"genres": "Drama"},
        {"genres": ["Drama", "Comedy", "Crime", "Action"]},  # más de 3
        {"genres": ["Short"]},  # excluido
        {"genres": ["drama"]},  # la clave es la del dataset, en inglés
        {"genres": [1]},
        {"genres": [{"$ne": None}]},
        {"genres": ["Drama", "Drama"]},
    ],
)
def test_invalid_bodies_are_rejected(body):
    with pytest.raises(user_genres.Invalid):
        user_genres.validate(body)


# --- Contra Mongo -----------------------------------------------------------------------


def run(mongo_uri: str, make):
    """Corre make(client) con un AsyncMongoClient atado a este event loop."""
    from pymongo import AsyncMongoClient

    async def go():
        client = AsyncMongoClient(mongo_uri)
        try:
            return await make(client)
        finally:
            await client.close()

    return asyncio.run(go())


def insert(mongo_uri: str, collection: str, documents: list[dict]) -> None:
    import pymongo

    with pymongo.MongoClient(mongo_uri) as client:
        client.get_default_database()[collection].insert_many(documents)


@pytest.mark.mongo
@pytest.mark.parametrize("stored, expected", [(None, None), ([], []), (["Drama", "Crime"], ["Drama", "Crime"])])
def test_never_asked_is_null_and_skipped_is_empty(mongo_uri, stored, expected):
    user = {"_id": "usr_2001", "name": "Ana"}
    if stored is not None:
        user["genres"] = stored
    insert(mongo_uri, users.COLLECTION, [user])
    assert run(mongo_uri, lambda m: user_genres.read(m, "usr_2001")) == {"genres": expected, "hasVotes": False}


@pytest.mark.mongo
def test_only_active_votes_with_stars_count(mongo_uri):
    insert(mongo_uri, users.COLLECTION, [{"_id": u, "name": u} for u in ("usr_0001", "usr_0002", "usr_0003")])
    insert(mongo_uri, users.REVIEWS, [
        {"user_id": "usr_0001", "movie_id": ObjectId(), "rating": 4, "deleted": False},
        {"user_id": "usr_0002", "movie_id": ObjectId(), "rating": 4, "deleted": True},
        {"user_id": "usr_0003", "movie_id": ObjectId(), "rating": None, "deleted": False},
    ])
    votes = {u: run(mongo_uri, lambda m, u=u: user_genres.has_votes(m, u)) for u in ("usr_0001", "usr_0002", "usr_0003")}
    assert votes == {"usr_0001": True, "usr_0002": False, "usr_0003": False}


@pytest.mark.mongo
def test_save_replaces_the_choice(mongo_uri):
    insert(mongo_uri, users.COLLECTION, [{"_id": "usr_2001", "name": "Ana", "genres": ["Drama"]}])

    async def save_then_read(m):
        saved = await user_genres.save(m, "usr_2001", ["Comedy", "Horror"])
        return saved, await user_genres.saved(m, "usr_2001")

    assert run(mongo_uri, save_then_read) == ({"genres": ["Comedy", "Horror"]}, ["Comedy", "Horror"])


@pytest.mark.mongo
@pytest.mark.parametrize("action", ["read", "save"])
def test_unknown_user(mongo_uri, action):
    async def act(m):
        if action == "read":
            return await user_genres.read(m, "usr_9999")
        return await user_genres.save(m, "usr_9999", ["Drama"])

    with pytest.raises(user_genres.UnknownUser):
        run(mongo_uri, act)
    import pymongo

    with pymongo.MongoClient(mongo_uri) as client:  # el PUT no crea usuarios
        assert client.get_default_database()[users.COLLECTION].count_documents({}) == 0


@pytest.mark.mongo
def test_reloading_users_keeps_the_saved_genres(mongo_uri):
    # Cada arranque del backend vuelve a cargar los usuarios: no tiene que pisar lo elegido.
    insert(mongo_uri, users.REVIEWS, [
        {"user_id": "usr_0001", "user_name": "Casey", "user_email": "c@x.test", "movie_id": ObjectId(), "rating": 4, "deleted": False},
    ])

    async def load_save_reload(m):
        await users.load(m)
        await user_genres.save(m, "usr_0001", ["Drama"])
        await user_genres.save(m, "usr_2001", [])
        await users.load(m)
        return await user_genres.saved(m, "usr_0001"), await user_genres.saved(m, "usr_2001")

    assert run(mongo_uri, load_save_reload) == (["Drama"], [])
