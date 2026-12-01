"""Herramientas del chat (docs/chat.md): lo que el LLM puede consultar del catálogo.

    el LLM pide   buscar_peliculas({"generos": ["Comedy"], "anio_desde": 1990})
          │
          ▼
    Toolbox.call(nombre, argumentos) ── valida con el modelo de pydantic ──▶ la herramienta
          │                                                                     │
          ◀──────────── {"resultado": ...}  o  {"error": "..."} ────────────────┘

- **Pocos resultados con los campos justos (C14):** el LLM ve 10 películas, no 19.000.
- **Los ids que devuelve quedan en `seen`:** la respuesta final solo puede citar esos (C12).
- **Un modelo de pydantic por herramienta:** valida los argumentos y de él sale el JSON
  schema que ve el LLM (`declarations`). Las dos cosas no se pueden desincronizar.
- **Errores:** un argumento inválido o un recommender caído vuelven al LLM como
  {"error": ...}, para que pruebe otra cosa. Mongo caído no: sin Mongo no hay chat, y
  PyMongoError sube hasta la ruta (503).
- **Base limpia:** el chat funciona solo con el sistema listo (C6), así que asume el
  contrato de ANOMALIAS, sección 7 (deleted siempre presente, year int, ...).
- Nombres, campos y descripciones en castellano, salvo los valores del dataset (géneros,
  títulos, tramas), que están en inglés.
"""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

import httpx
from bson import ObjectId
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from pymongo import AsyncMongoClient

from dcicflix_common import text

log = logging.getLogger(__name__)

ACTIVE = {"deleted": False}
LIMIT_MAX = 10  # C14
SEARCH_CANDIDATES = 100  # lo que se le pide al recommender antes de filtrar
MIN_VOTES_FOR_RATING = 1000  # ordenar por rating sin esto pone primero películas con 45 votos
REVIEWS_SHOWN = 10
COMMENT_MAX = 300  # caracteres por reseña
PLOT_MAX = 1500  # caracteres del fullplot en la ficha
VOTES_SHOWN = 20
FOR_YOU_SHOWN = 10

# Los 25 del catálogo limpio (distinct de genres). Una lista cerrada: el LLM no puede
# inventar "Sci Fi" o "Science Fiction".
Genre = Literal[
    "Action", "Adventure", "Animation", "Biography", "Comedy", "Crime", "Documentary", "Drama",
    "Family", "Fantasy", "Film-Noir", "History", "Horror", "Music", "Musical", "Mystery", "News",
    "Romance", "Sci-Fi", "Short", "Sport", "Talk-Show", "Thriller", "War", "Western",
]  # fmt: skip

SUMMARY_FIELDS = {
    "title": 1, "year": 1, "type": 1, "genres": 1, "directors": 1, "cast": 1, "imdb.rating": 1,
    "imdb.votes": 1, "plot": 1,
}  # fmt: skip


class ToolError(Exception):
    """Algo que el LLM tiene que saber para seguir: va en {"error": ...}."""


@dataclass(frozen=True)
class User:
    """El usuario elegido en el frontend (C4). El backend manda el id y su "Para vos" (C9)."""

    id: str
    for_you: list[str] = field(default_factory=list)


# --- Argumentos ---------------------------------------------------------------------------


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Filters(Arguments):
    titulo: str | None = Field(None, max_length=100, description="Parte del título original (casi siempre en inglés).")
    generos: list[Genre] = Field(
        default_factory=list, max_length=5, description="Géneros, en inglés. La película tiene que tenerlos todos."
    )
    director: str | None = Field(None, max_length=100, description="Parte del nombre de un director.")
    actor: str | None = Field(None, max_length=100, description="Parte del nombre de alguien del elenco.")
    anio_desde: int | None = Field(None, ge=1880, le=2100, description="Año de estreno mínimo, incluido.")
    anio_hasta: int | None = Field(None, ge=1880, le=2100, description="Año de estreno máximo, incluido.")
    imdb_min: float | None = Field(None, ge=0, le=10, description="Rating de IMDb mínimo, de 0 a 10.")
    tipo: Literal["movie", "series"] | None = Field(None, description="Solo películas (movie) o solo series (series).")

    @model_validator(mode="after")
    def _years_in_order(self):
        if self.anio_desde is not None and self.anio_hasta is not None and self.anio_desde > self.anio_hasta:
            raise ValueError("anio_desde es mayor que anio_hasta")
        return self


class SearchMovies(Filters):
    orden: Literal["popularidad", "rating", "recientes", "antiguas"] = Field(
        "popularidad",
        description=(
            "popularidad: más votadas en IMDb. rating: mejor rating de IMDb, solo entre las que tienen "
            f"al menos {MIN_VOTES_FOR_RATING} votos. recientes / antiguas: por año."
        ),
    )
    limite: int = Field(LIMIT_MAX, ge=1, le=LIMIT_MAX, description="Cuántas devolver.")


class SearchByPlot(Filters):
    descripcion: str = Field(
        ...,
        min_length=3,
        max_length=500,
        description=(
            "De qué trata la película, EN INGLÉS (las tramas del catálogo están en inglés), "
            'como una sinopsis corta: "a heist that goes wrong", "a robot falls in love".'
        ),
    )
    limite: int = Field(LIMIT_MAX, ge=1, le=LIMIT_MAX, description="Cuántas devolver.")


def _movie_id():
    return Field(..., pattern=r"^[0-9a-f]{24}$", description="El id de la película, tal como lo devolvió otra herramienta.")


class ShowMovie(Arguments):
    id: str = _movie_id()


class Similar(Arguments):
    id: str = _movie_id()
    limite: int = Field(LIMIT_MAX, ge=1, le=LIMIT_MAX, description="Cuántas devolver.")


class MyProfile(Arguments):
    pass


# --- Herramientas -------------------------------------------------------------------------


class Toolbox:
    """Las herramientas de una conversación: un Toolbox por pedido, con el usuario de ese pedido."""

    def __init__(self, mongo: AsyncMongoClient, http: httpx.AsyncClient, recommender_url: str, user: User | None):
        self.db = mongo.get_default_database()
        self.http = http
        self.recommender_url = recommender_url
        self.user = user
        self.seen: set[str] = set()
        self._votes: dict[str, int] | None = None  # movie_id → estrellas; se lee la primera vez

    async def call(self, name: str, arguments: dict[str, Any]) -> dict:
        tool = TOOLS.get(name)
        if tool is None:
            return {"error": f"no existe la herramienta {name}"}
        try:
            parsed = tool.arguments.model_validate(arguments or {})
        except ValidationError as exc:
            problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'argumentos'}: {e['msg']}" for e in exc.errors())
            return {"error": f"argumentos inválidos: {problems}"}
        try:
            return {"resultado": await tool.run(self, parsed)}
        except ToolError as exc:
            return {"error": str(exc)}

    # buscar_peliculas
    async def search_movies(self, args: SearchMovies) -> dict:
        query = {**ACTIVE, **filters_query(args)}
        if args.orden == "rating":
            query["imdb.votes"] = {"$gte": MIN_VOTES_FOR_RATING}
        if args.orden == "antiguas":
            # En orden ascendente, null va primero: las de año desconocido no son "las más antiguas".
            query["year"] = {**query.get("year", {}), "$ne": None}
        movies = self.db["movies"]
        total = await movies.count_documents(query)
        cursor = movies.find(query, SUMMARY_FIELDS).sort(ORDERS[args.orden]).limit(args.limite)
        return {"total": total, "peliculas": await self._summaries(await cursor.to_list())}

    # buscar_por_trama
    async def search_by_plot(self, args: SearchByPlot) -> dict:
        body = await self._recommender("/search", {"q": args.descripcion, "limit": SEARCH_CANDIDATES})
        scores = {item["movie_id"]: item["score"] for item in body["items"]}
        query = {**ACTIVE, **filters_query(args), "_id": {"$in": [ObjectId(i) for i in scores]}}
        documents = await self.db["movies"].find(query, SUMMARY_FIELDS).to_list()
        documents.sort(key=lambda d: -scores[str(d["_id"])])
        found = await self._summaries(documents[: args.limite])
        for movie in found:
            movie["parecido"] = round(scores[movie["id"]], 2)
        # Si los filtros dejan pocas, el LLM tiene que saber que no buscó en todo el catálogo.
        return {"candidatas_por_trama": len(scores), "peliculas": found}

    # ver_pelicula
    async def show_movie(self, args: ShowMovie) -> dict:
        document = await self.db["movies"].find_one({"_id": ObjectId(args.id), **ACTIVE})
        if document is None:
            raise ToolError(f"no hay ninguna película con el id {args.id}")
        detail = {
            **await self._summary(document),
            "actores": _texts(document.get("cast"))[:8],
            "guionistas": _texts(document.get("writers"))[:3],
            "duracion_min": document.get("runtime"),
            "clasificacion": document.get("rated"),
            "paises": _texts(document.get("countries")),
            "idiomas": _texts(document.get("languages")),
            "premios": (document.get("awards") or {}).get("text"),
            # fullplot es la versión larga; cuando falta (≈300 películas) queda la corta.
            "trama": _clip(document.get("fullplot") or document.get("plot"), PLOT_MAX),
            "resenas": await self._reviews(document["_id"]),
        }
        return _compact(detail)

    # similares
    async def similar(self, args: Similar) -> dict:
        body = await self._recommender(f"/movies/{args.id}/similar", {"limit": args.limite}, missing="esa película")
        ids = [item["movie_id"] for item in body["items"]]
        documents = await self.db["movies"].find({"_id": {"$in": [ObjectId(i) for i in ids]}, **ACTIVE}, SUMMARY_FIELDS).to_list()
        by_id = {str(d["_id"]): d for d in documents}
        return {"peliculas": await self._summaries([by_id[i] for i in ids if i in by_id])}

    # mi_perfil
    async def my_profile(self, args: MyProfile) -> dict:
        if self.user is None:
            raise ToolError("no hay un usuario elegido: respondé sin personalizar y sugerí elegir uno arriba a la derecha")
        user = await self.db["users"].find_one({"_id": self.user.id}, {"name": 1, "genres": 1}) or {}
        cursor = self.db["reviews"].find(votes_filter(self.user.id), {"movie_id": 1, "rating": 1, "date": 1})
        votes = await cursor.sort([("date", -1), ("_id", -1)]).to_list()
        titles = await self._titles([v["movie_id"] for v in votes[:VOTES_SHOWN]])
        for_you = [ObjectId(i) for i in self.user.for_you[:FOR_YOU_SHOWN] if ObjectId.is_valid(i)]
        documents = await self.db["movies"].find({"_id": {"$in": for_you}, **ACTIVE}, SUMMARY_FIELDS).to_list()
        by_id = {d["_id"]: d for d in documents}
        return {
            "nombre": user.get("name"),
            # None: nunca eligió. []: salteó el onboarding.
            "generos_elegidos": user.get("genres"),
            "votos_total": len(votes),
            "votos_recientes": [
                {"id": str(v["movie_id"]), **titles.get(v["movie_id"], {}), "estrellas": v["rating"]}
                for v in votes[:VOTES_SHOWN]
            ],
            "para_vos": await self._summaries([by_id[i] for i in for_you if i in by_id]),
        }

    # --- Historial ------------------------------------------------------------------------

    async def remember(self, ids: list[str]) -> dict[str, str]:
        """Las películas que mostraron las respuestas anteriores, como "Título (año), id ...".

        Quedan en `seen`: se pueden volver a citar. Los ids llegan del navegador, así que solo
        cuentan los de películas activas; uno inventado no se recuerda ni se puede citar.
        """
        wanted = [ObjectId(i) for i in dict.fromkeys(ids) if ObjectId.is_valid(i)]
        if not wanted:
            return {}
        cursor = self.db["movies"].find({"_id": {"$in": wanted}, **ACTIVE}, {"title": 1, "year": 1})
        found = {}
        for d in await cursor.to_list():
            movie_id = str(d["_id"])
            year = f" ({d['year']})" if d.get("year") else ""
            found[movie_id] = f"{d.get('title')}{year}, id {movie_id}"
        self.seen.update(found)
        return found

    # --- Piezas comunes -------------------------------------------------------------------

    async def _recommender(self, path: str, params: dict, *, missing: str | None = None) -> dict:
        try:
            response = await self.http.get(f"{self.recommender_url}{path}", params=params)
        except httpx.HTTPError as exc:
            log.warning("recommender %s: %s", path, type(exc).__name__)
            raise ToolError("el recomendador no responde: usá las otras herramientas") from exc
        if response.status_code == 404 and missing is not None:
            raise ToolError(f"el recomendador no tiene {missing}")
        if response.status_code != 200:
            log.warning("recommender %s: HTTP %s", path, response.status_code)
            raise ToolError("el recomendador no responde: usá las otras herramientas")
        return response.json()

    async def _voted(self) -> dict[str, int]:
        if self._votes is None:
            self._votes = {}
            if self.user is not None:
                cursor = self.db["reviews"].find(votes_filter(self.user.id), {"movie_id": 1, "rating": 1})
                self._votes = {str(v["movie_id"]): v["rating"] for v in await cursor.to_list()}
        return self._votes

    async def _summary(self, document: dict) -> dict:
        movie_id = str(document["_id"])
        self.seen.add(movie_id)
        imdb = document.get("imdb") or {}
        return _compact({
            "id": movie_id,
            "titulo": document.get("title"),
            "anio": document.get("year"),
            "tipo": document.get("type"),
            "generos": _texts(document.get("genres")),
            "directores": _texts(document.get("directors"))[:3],
            "actores": _texts(document.get("cast"))[:3],
            "imdb": imdb.get("rating"),
            "votos_imdb": imdb.get("votes"),
            "trama": document.get("plot"),
            "tu_voto": (await self._voted()).get(movie_id),
        })  # fmt: skip

    async def _summaries(self, documents: list[dict]) -> list[dict]:
        return [await self._summary(d) for d in documents]

    async def _titles(self, ids: list[ObjectId]) -> dict[ObjectId, dict]:
        cursor = self.db["movies"].find({"_id": {"$in": ids}}, {"title": 1, "year": 1})
        found = {d["_id"]: _compact({"titulo": d.get("title"), "anio": d.get("year")}) for d in await cursor.to_list()}
        self.seen.update(str(i) for i in found)
        return found

    async def _reviews(self, movie_id: ObjectId) -> dict:
        reviews = self.db["reviews"]
        stats = await (await reviews.aggregate([
            {"$match": {"movie_id": movie_id, **ACTIVE}},
            {"$group": {"_id": None, "total": {"$sum": 1}, "promedio": {"$avg": "$rating"}}},
        ])).to_list()  # fmt: skip
        recent = await reviews.find(
            {"movie_id": movie_id, **ACTIVE, "commentHidden": False},
            {"user_id": 1, "user_name": 1, "rating": 1, "comment": 1, "date": 1},
        ).sort([("date", -1), ("_id", -1)]).limit(REVIEWS_SHOWN).to_list()
        # Las del ingest-consumer no traen nombre: se busca en users, como la ficha del backend.
        nameless = {r["user_id"] for r in recent if "user_name" not in r and "user_id" in r}
        names = {}
        if nameless:
            names = {u["_id"]: u.get("name") async for u in self.db["users"].find({"_id": {"$in": list(nameless)}}, {"name": 1})}
        total, average = (stats[0]["total"], stats[0]["promedio"]) if stats else (0, None)
        return {
            "total": total,
            # $avg ignora los null (reseñas sin rating, sin LLM): es el promedio de las que tienen.
            "promedio_estrellas": None if average is None else round(average, 1),
            "recientes": [
                _compact({
                    "autor": r.get("user_name") or names.get(r.get("user_id")),
                    "estrellas": r.get("rating"),
                    "comentario": _clip(r.get("comment"), COMMENT_MAX),
                    "fecha": r["date"].date().isoformat() if isinstance(r.get("date"), datetime) else None,
                })  # fmt: skip
                for r in recent
            ],
        }


ORDERS = {
    "popularidad": [("imdb.votes", -1), ("_id", 1)],
    "rating": [("imdb.rating", -1), ("imdb.votes", -1), ("_id", 1)],
    "recientes": [("year", -1), ("imdb.votes", -1), ("_id", 1)],
    "antiguas": [("year", 1), ("imdb.votes", -1), ("_id", 1)],
}


def filters_query(args: Filters) -> dict:
    """Los filtros comunes como condiciones de Mongo sobre `movies`."""
    query: dict[str, Any] = {}
    for name, field_name in (("titulo", "title"), ("director", "directors"), ("actor", "cast")):
        value = getattr(args, name)
        condition = text.contains(value) if value else None
        if condition is not None:
            query[field_name] = condition
    if args.generos:
        query["genres"] = {"$all": args.generos}
    years = {}
    if args.anio_desde is not None:
        years["$gte"] = args.anio_desde
    if args.anio_hasta is not None:
        years["$lte"] = args.anio_hasta
    if years:
        query["year"] = years
    if args.imdb_min is not None:
        query["imdb.rating"] = {"$gte": args.imdb_min}
    if args.tipo is not None:
        query["type"] = args.tipo
    return query


def votes_filter(user_id: str) -> dict:
    """Los votos activos del usuario, igual que users.votes_filter del backend y el recommender."""
    return {"user_id": user_id, "deleted": False, "rating": {"$in": [1, 2, 3, 4, 5]}}


def _texts(value: Any) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _clip(value: Any, limit: int) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def _compact(data: dict) -> dict:
    """Sin los campos vacíos: cada token que no dice nada es cuota."""
    return {k: v for k, v in data.items() if v is not None and v != []}


# --- Catálogo de herramientas -------------------------------------------------------------


@dataclass(frozen=True)
class Tool:
    description: str
    arguments: type[Arguments]
    run: Callable[[Toolbox, Any], Awaitable[dict]]


TOOLS: dict[str, Tool] = {
    "buscar_peliculas": Tool(
        "Busca en el catálogo por título, géneros, director, actor, años, rating o tipo, y ordena. "
        "Devuelve el total que cumple los filtros y hasta 10 películas. Sirve también para contar.",
        SearchMovies,
        Toolbox.search_movies,
    ),
    "buscar_por_trama": Tool(
        "Busca películas por de qué tratan, comparando una descripción (en inglés) con las tramas. "
        "Acepta los mismos filtros que buscar_peliculas y los aplica sobre las 100 tramas más parecidas.",
        SearchByPlot,
        Toolbox.search_by_plot,
    ),
    "ver_pelicula": Tool(
        "La ficha de una película: elenco, duración, premios, trama larga y las reseñas de los usuarios "
        "(cantidad, promedio de estrellas y las más recientes).",
        ShowMovie,
        Toolbox.show_movie,
    ),
    "similares": Tool(
        "Las películas más parecidas a una, según el recomendador (trama, géneros y personas en común).",
        Similar,
        Toolbox.similar,
    ),
    "mi_perfil": Tool(
        "Lo que se sabe del usuario que pregunta: nombre, géneros elegidos, sus votos más recientes y su "
        'fila "Para vos" del recomendador. Usala para recomendar o si pregunta por sus votos.',
        MyProfile,
        Toolbox.my_profile,
    ),
}


def declarations() -> list[dict]:
    """Las herramientas como las ve el LLM: nombre, descripción y JSON schema de los argumentos."""
    result = []
    for name, tool in TOOLS.items():
        declaration = {"name": name, "description": tool.description}
        schema = _plain_schema(tool.arguments.model_json_schema())
        if schema.get("properties"):
            declaration["parameters"] = schema
        result.append(declaration)
    return result


def _plain_schema(schema: Any) -> Any:
    """El JSON schema de pydantic sin lo que no le sirve al LLM: los títulos, los default null y
    el anyOf [X, null] de los opcionales (opcional ya es no estar en `required`)."""
    if isinstance(schema, list):
        return [_plain_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    options = schema.get("anyOf")
    if options and len(options) == 2 and {"type": "null"} in options:
        inner = next(option for option in options if option != {"type": "null"})
        schema = {**{k: v for k, v in schema.items() if k != "anyOf"}, **inner}
    return {
        key: _plain_schema(value)
        for key, value in schema.items()
        if key != "title" and not (key == "default" and value is None) and key != "additionalProperties"
    }
