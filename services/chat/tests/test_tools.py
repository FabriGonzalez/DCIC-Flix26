"""Herramientas del chat contra un Mongo descartable y un recommender simulado."""

import asyncio
import json
from datetime import datetime

import httpx
import pymongo
import pytest
from bson import ObjectId
from pymongo import AsyncMongoClient

from app import tools
from app.tools import Toolbox, User

URL = "http://recommender:8000"

HEAT, COLLATERAL, AMELIE, GEM, LOST, HEAT_COPY, BROTHERS = (ObjectId() for _ in range(7))


def movie(_id, title, year, genres, directors, cast, rating, votes, **extra):
    return {
        "_id": _id, "title": title, "year": year, "genres": genres, "directors": directors, "cast": cast,
        "imdb": {"rating": rating, "votes": votes}, "type": "movie", "plot": f"Plot of {title}.",
        "deleted": False, "deletedReason": None, "mergedInto": None, **extra,
    }  # fmt: skip


MOVIES = [
    movie(HEAT, "Heat", 1995, ["Crime", "Drama", "Thriller"], ["Michael Mann"], ["Al Pacino", "Robert De Niro"],
          8.3, 500_000, fullplot="The long plot of Heat.", runtime=170, awards={"text": "Nominated."}),
    movie(COLLATERAL, "Collateral", 2004, ["Crime", "Drama", "Thriller"], ["Michael Mann"], ["Tom Cruise"], 7.5, 300_000),
    movie(AMELIE, "Amèlie", 2001, ["Comedy", "Romance"], ["Jean-Pierre Jeunet"], ["Audrey Tautou"], 8.3, 600_000),
    movie(GEM, "Tiny Gem", 1999, ["Drama"], ["Nobody"], ["Someone"], 9.5, 45),
    movie(LOST, "Lost Reel", None, ["Drama"], ["Nobody"], ["Someone"], 6.0, 2_000),
    {**movie(HEAT_COPY, "Heat", 1995, ["Crime"], ["Michael Mann"], [], 8.3, 500_000),
     "deleted": True, "deletedReason": "duplicateMovie", "mergedInto": HEAT},
    {**movie(BROTHERS, "Band of Brothers", 2001, ["Action", "Drama", "History"], [], ["Damian Lewis"], 9.6, 183_802),
     "type": "series"},
]  # fmt: skip


def review(movie_id, user_id, rating, comment, day, *, name=True, hidden=False, deleted=False):
    document = {
        "movie_id": movie_id, "user_id": user_id, "rating": rating, "comment": comment,
        "date": datetime(2024, 1, day), "commentHidden": hidden, "deleted": deleted,
    }  # fmt: skip
    if name:
        document["user_name"] = {"usr_0001": "Ana", "usr_0002": "Beto", "usr_0003": "Caro"}[user_id]
    return document


REVIEWS = [
    review(HEAT, "usr_0001", 5, "A masterpiece of the genre.", 1),
    review(HEAT, "usr_0003", 4, "asdfgh", 2, hidden=True),
    review(HEAT, "usr_0003", None, "Hard to say.", 3),
    review(HEAT, "usr_0002", 3, "Too long for me.", 4, name=False),  # del ingest-consumer
    review(HEAT, "usr_0002", 1, "Duplicated vote.", 5, deleted=True),
    review(COLLATERAL, "usr_0001", 3, "Fine.", 6),
]
USERS = [{"_id": "usr_0001", "name": "Ana", "genres": ["Crime"]}, {"_id": "usr_0002", "name": "Beto"}]


@pytest.fixture
def seeded(mongo_uri):
    with pymongo.MongoClient(mongo_uri) as client:
        db = client.get_default_database()
        db.movies.insert_many(MOVIES)
        db.reviews.insert_many(REVIEWS)
        db.users.insert_many(USERS)
    return mongo_uri


def fake_recommender(down: bool = False, seen: list | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request.url)
        if down:
            return httpx.Response(503, json={"detail": "el recomendador todavía no tiene índice"})
        if request.url.path == "/search":
            items = [(HEAT, 0.8), (COLLATERAL, 0.6), (AMELIE, 0.1), (HEAT_COPY, 0.05)]
            return httpx.Response(200, json={"items": [{"movie_id": str(i), "score": s} for i, s in items]})
        if request.url.path == f"/movies/{HEAT}/similar":
            return httpx.Response(200, json={"items": [{"movie_id": str(COLLATERAL), "score": 0.9},
                                                       {"movie_id": str(AMELIE), "score": 0.2}]})  # fmt: skip
        return httpx.Response(404, json={"detail": "la película no está activa"})

    return handler


def call(uri, name, arguments=None, *, user=None, recommender=None):
    """Llama a una herramienta y devuelve (respuesta, ids vistos). La respuesta pasa por JSON,
    como la va a ver el LLM: un ObjectId o una fecha sin convertir hacen fallar el test."""

    async def go():
        transport = httpx.MockTransport(recommender or fake_recommender())
        async with httpx.AsyncClient(transport=transport) as http:
            mongo = AsyncMongoClient(uri)
            try:
                box = Toolbox(mongo, http, URL, user)
                result = await box.call(name, arguments or {})
                return json.loads(json.dumps(result)), box.seen
            finally:
                await mongo.close()

    return asyncio.run(go())


def titles(result):
    return [m["titulo"] for m in result["resultado"]["peliculas"]]


# --- Declaraciones (sin Mongo) -------------------------------------------------------------


def test_declarations_are_plain_json_schema():
    declarations = {d["name"]: d for d in tools.declarations()}
    assert set(declarations) == {"buscar_peliculas", "buscar_por_trama", "ver_pelicula", "similares", "mi_perfil"}
    text = json.dumps(declarations)
    for unsupported in ('"anyOf"', '"$ref"', '"title"', '"additionalProperties"'):
        assert unsupported not in text
    search = declarations["buscar_peliculas"]["parameters"]
    assert search["properties"]["titulo"]["type"] == "string"
    assert "Sci-Fi" in search["properties"]["generos"]["items"]["enum"]
    assert "required" not in search  # todo opcional
    assert declarations["buscar_por_trama"]["parameters"]["required"] == ["descripcion"]
    assert "parameters" not in declarations["mi_perfil"]


# --- Validación ----------------------------------------------------------------------------


@pytest.mark.mongo
@pytest.mark.parametrize(
    ("name", "arguments", "expected"),
    [
        ("no_existe", {}, "no existe la herramienta no_existe"),
        ("buscar_peliculas", {"generos": ["Sci Fi"]}, "argumentos inválidos: generos.0"),
        ("buscar_peliculas", {"anio_desde": 2000, "anio_hasta": 1990}, "anio_desde es mayor que anio_hasta"),
        ("buscar_peliculas", {"limite": 50}, "argumentos inválidos: limite"),
        ("buscar_peliculas", {"inventado": 1}, "argumentos inválidos: inventado"),
        ("ver_pelicula", {"id": "Heat"}, "argumentos inválidos: id"),
        ("buscar_por_trama", {}, "argumentos inválidos: descripcion"),
    ],
)
def test_invalid_calls_return_an_error_for_the_llm(seeded, name, arguments, expected):
    result, seen = call(seeded, name, arguments)
    assert expected in result["error"]
    assert seen == set()


# --- buscar_peliculas ----------------------------------------------------------------------


@pytest.mark.mongo
def test_search_by_director_skips_discarded_copies_and_counts(seeded):
    result, seen = call(seeded, "buscar_peliculas", {"director": "mann"})
    assert result["resultado"]["total"] == 2
    assert titles(result) == ["Heat", "Collateral"]  # popularidad: más votos primero
    assert seen == {str(HEAT), str(COLLATERAL)}
    heat = result["resultado"]["peliculas"][0]
    assert heat == {
        "id": str(HEAT), "titulo": "Heat", "anio": 1995, "tipo": "movie", "generos": ["Crime", "Drama", "Thriller"],
        "directores": ["Michael Mann"], "actores": ["Al Pacino", "Robert De Niro"], "imdb": 8.3,
        "votos_imdb": 500_000, "trama": "Plot of Heat.",
    }  # fmt: skip


@pytest.mark.mongo
def test_title_search_normalizes_lost_characters(seeded):
    result, _ = call(seeded, "buscar_peliculas", {"titulo": "amélie"})
    assert titles(result) == ["Amèlie"]


@pytest.mark.mongo
def test_rating_order_needs_enough_votes(seeded):
    result, _ = call(seeded, "buscar_peliculas", {"generos": ["Drama"], "orden": "rating"})
    assert "Tiny Gem" not in titles(result)  # 9,5 con 45 votos
    assert titles(result)[0] == "Band of Brothers"


@pytest.mark.mongo
def test_oldest_first_skips_unknown_years(seeded):
    result, _ = call(seeded, "buscar_peliculas", {"generos": ["Drama"], "orden": "antiguas"})
    assert titles(result)[0] == "Heat"
    assert "Lost Reel" not in titles(result)


@pytest.mark.mongo
def test_filters_combine(seeded):
    result, _ = call(seeded, "buscar_peliculas", {"generos": ["Crime", "Thriller"], "anio_desde": 2000})
    assert titles(result) == ["Collateral"]
    result, _ = call(seeded, "buscar_peliculas", {"tipo": "series"})
    assert titles(result) == ["Band of Brothers"]
    result, _ = call(seeded, "buscar_peliculas", {"actor": "de niro", "imdb_min": 8})
    assert titles(result) == ["Heat"]


@pytest.mark.mongo
def test_user_votes_are_marked(seeded):
    result, _ = call(seeded, "buscar_peliculas", {"director": "mann"}, user=User("usr_0001"))
    assert [m.get("tu_voto") for m in result["resultado"]["peliculas"]] == [5, 3]


# --- buscar_por_trama ----------------------------------------------------------------------


@pytest.mark.mongo
def test_plot_search_filters_the_candidates_in_score_order(seeded):
    requests = []
    result, seen = call(
        seeded, "buscar_por_trama", {"descripcion": "a heist", "anio_desde": 2000},
        recommender=fake_recommender(seen=requests),
    )  # fmt: skip
    assert requests[0].params["q"] == "a heist" and requests[0].params["limit"] == "100"
    assert result["resultado"]["candidatas_por_trama"] == 4
    assert titles(result) == ["Collateral", "Amèlie"]
    assert [m["parecido"] for m in result["resultado"]["peliculas"]] == [0.6, 0.1]
    assert seen == {str(COLLATERAL), str(AMELIE)}  # la copia descartada no aparece


@pytest.mark.mongo
def test_plot_search_without_recommender_tells_the_llm(seeded):
    result, _ = call(seeded, "buscar_por_trama", {"descripcion": "a heist"}, recommender=fake_recommender(down=True))
    assert result == {"error": "el recomendador no responde: usá las otras herramientas"}


# --- ver_pelicula --------------------------------------------------------------------------


@pytest.mark.mongo
def test_show_movie_with_reviews(seeded):
    result, seen = call(seeded, "ver_pelicula", {"id": str(HEAT)}, user=User("usr_0001"))
    detail = result["resultado"]
    assert detail["trama"] == "The long plot of Heat."
    assert detail["duracion_min"] == 170 and detail["premios"] == "Nominated."
    assert detail["tu_voto"] == 5
    reviews = detail["resenas"]
    assert reviews["total"] == 4  # sin la borrada; la oculta cuenta
    assert reviews["promedio_estrellas"] == 4.0  # 5, 4 y 3: la sin rating no entra
    assert [r.get("autor") for r in reviews["recientes"]] == ["Beto", "Caro", "Ana"]  # sin la oculta
    assert reviews["recientes"][0] == {"autor": "Beto", "estrellas": 3, "comentario": "Too long for me.",
                                       "fecha": "2024-01-04"}  # fmt: skip
    assert "estrellas" not in reviews["recientes"][1]  # sin rating
    assert seen == {str(HEAT)}


@pytest.mark.mongo
@pytest.mark.parametrize("movie_id", [HEAT_COPY, ObjectId()], ids=["descartada", "inexistente"])
def test_show_movie_unknown(seeded, movie_id):
    result, _ = call(seeded, "ver_pelicula", {"id": str(movie_id)})
    assert result == {"error": f"no hay ninguna película con el id {movie_id}"}


# --- similares -----------------------------------------------------------------------------


@pytest.mark.mongo
def test_similar_keeps_the_recommender_order(seeded):
    result, _ = call(seeded, "similares", {"id": str(HEAT), "limite": 2})
    assert titles(result) == ["Collateral", "Amèlie"]


@pytest.mark.mongo
def test_similar_of_a_movie_the_recommender_does_not_have(seeded):
    result, _ = call(seeded, "similares", {"id": str(GEM)})
    assert result == {"error": "el recomendador no tiene esa película"}


# --- mi_perfil -----------------------------------------------------------------------------


@pytest.mark.mongo
def test_profile_without_user(seeded):
    result, _ = call(seeded, "mi_perfil")
    assert result["error"].startswith("no hay un usuario elegido")


@pytest.mark.mongo
def test_profile_with_user(seeded):
    user = User("usr_0001", for_you=[str(AMELIE), str(BROTHERS), "no-es-un-id"])
    result, seen = call(seeded, "mi_perfil", user=user)
    profile = result["resultado"]
    assert profile["nombre"] == "Ana" and profile["generos_elegidos"] == ["Crime"]
    assert profile["votos_total"] == 2
    assert profile["votos_recientes"] == [
        {"id": str(COLLATERAL), "titulo": "Collateral", "anio": 2004, "estrellas": 3},
        {"id": str(HEAT), "titulo": "Heat", "anio": 1995, "estrellas": 5},
    ]
    assert [m["titulo"] for m in profile["para_vos"]] == ["Amèlie", "Band of Brothers"]
    assert seen == {str(HEAT), str(COLLATERAL), str(AMELIE), str(BROTHERS)}


# --- Historial -----------------------------------------------------------------------------


@pytest.mark.mongo
def test_remember_only_active_movies(seeded):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake_recommender())) as http:
            mongo = AsyncMongoClient(seeded)
            try:
                box = Toolbox(mongo, http, URL, None)
                return await box.remember([str(HEAT), str(HEAT_COPY), str(LOST), "inventado", str(HEAT)]), box.seen
            finally:
                await mongo.close()

    found, seen = asyncio.run(go())
    assert found == {str(HEAT): f"Heat (1995), id {HEAT}", str(LOST): f"Lost Reel, id {LOST}"}
    assert seen == {str(HEAT), str(LOST)}
