"""backend: /health (D12), /status (status.py), /audit (audit.py), /movies (catalog.py), la ficha (movie.py,
reviews.py), las similares (similar.py), las filas por género (rankings.py), "Para vos" (for_you.py), los géneros del usuario (user_genres.py), los votos (votes.py, publisher.py), /users (users.py) y el chat (chat.py).

Críticas: Mongo, Rabbit y la topología. Informativas: el recommender y el chat. Si no
están, el backend sigue sano y el catálogo, navegable.

Ante un error irrecuperable (D14), detiene uvicorn y el proceso termina con código 1;
`restart: unless-stopped` lo vuelve a levantar.
"""

import logging
import sys
from contextlib import asynccontextmanager
from typing import Any, Literal

import httpx
import uvicorn
from fastapi import Body, FastAPI, Query, Response
from pymongo.errors import PyMongoError

from dcicflix_common import config
from dcicflix_common import logging as logs
from dcicflix_common.aio.service import DataService
from dcicflix_common.config import ConfigError

from app import audit, catalog, chat, for_you, movie, publisher, rankings, recommender as recommender_api, reviews, similar, status, user_genres, users, votes

SERVICE = "backend"
PORT = 8000

log = logging.getLogger(SERVICE)


def create_app(on_fatal) -> FastAPI:
    http = httpx.AsyncClient(timeout=3)
    recommender_url = config.recommender_url()
    recommender = status.RecommenderProbe(http, recommender_url)
    chat_url = config.chat_url()
    chat_probe = chat.ChatProbe(http, chat_url)
    # Aparte del de 3 s: una respuesta del chat tarda varios segundos (chat.TIMEOUT).
    chat_http = httpx.AsyncClient(timeout=chat.TIMEOUT)
    data = DataService(SERVICE, on_fatal=on_fatal, info={"recommender": recommender.check, "chat": chat_probe.check})
    user_loader = users.UserLoader(data.mongo, on_fatal=on_fatal)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await data.start()
        user_loader.start()
        yield
        await user_loader.stop()
        await data.stop()
        await http.aclose()
        await chat_http.aclose()

    app = FastAPI(title="DCIC-Flix backend", lifespan=lifespan)

    @app.get("/health")
    async def health(response: Response) -> dict:
        response.status_code, body = data.health()
        return body

    @app.get("/status")
    async def system_status(response: Response) -> dict:
        try:
            mark = await status.read_mark(data.mongo)
        except PyMongoError:
            # Sin la marca no sabemos el estado: decir "cleaning" sería inventarlo.
            response.status_code = 503
            return {"detail": "no se pudo leer la marca de limpieza"}
        return {"state": status.combine(mark, recommender.ready)}

    # La auditoría de la limpieza (ruta oculta /audit del frontend). 409 mientras la limpieza
    # no terminó: los números a medias confunden. Ya está disponible durante la indexación.
    CLEANING_IN_PROGRESS = {"detail": "la auditoría está disponible cuando termina la limpieza"}

    @app.get("/audit/summary")
    async def audit_summary(response: Response) -> dict:
        try:
            return await audit.summary(data.mongo)
        except audit.NotCleaned:
            response.status_code = 409
            return CLEANING_IN_PROGRESS
        except PyMongoError:
            response.status_code = 503
            return {"detail": "no se pudo leer la auditoría"}

    @app.get("/audit/records")
    async def audit_records(
        response: Response,
        collection: Literal["movies", "reviews"] | None = None,
        rule: str | None = Query(None, max_length=10),
        page: int = Query(1, ge=1, le=10_000),
    ) -> dict:
        try:
            return await audit.records(data.mongo, collection, rule, page)
        except audit.NotCleaned:
            response.status_code = 409
            return CLEANING_IN_PROGRESS
        except PyMongoError:
            response.status_code = 503
            return {"detail": "no se pudo leer la auditoría"}

    @app.get("/movies")
    async def list_movies(
        response: Response,
        q: str = Query("", max_length=100),
        page: int = Query(1, ge=1, le=10_000),
        genre: str = Query("", max_length=50),
    ) -> dict:
        try:
            return await catalog.list_movies(data.mongo, q, page, genre)
        except PyMongoError:
            response.status_code = 503
            return {"detail": "no se pudo leer el catálogo"}

    @app.get("/movies/{movie_id}")
    async def movie_detail(movie_id: str, response: Response) -> dict:
        try:
            found = await movie.get_movie(data.mongo, movie_id)
        except PyMongoError:
            response.status_code = 503
            return {"detail": "no se pudo leer la película"}
        if found is None:
            response.status_code = 404
            return {"detail": "no existe la película"}
        return found

    @app.get("/movies/{movie_id}/reviews")
    async def movie_reviews(movie_id: str, response: Response) -> dict:
        try:
            found = await reviews.list_reviews(data.mongo, movie_id)
        except PyMongoError:
            response.status_code = 503
            return {"detail": "no se pudieron leer las reseñas"}
        if found is None:
            response.status_code = 404
            return {"detail": "no existe la película"}
        return found

    @app.post("/movies/{movie_id}/reviews", status_code=202)
    async def vote(movie_id: str, response: Response, body: Any = Body(None)) -> dict:
        # Any: el formato lo valida Interaction, con las mismas reglas que el ingest-consumer.
        try:
            new_vote = votes.build(movie_id, body)
            await votes.submit(
                data.mongo,
                new_vote,
                recommender_ready=recommender.ready,
                users_loaded=user_loader.loaded,
                publish=lambda v: publisher.publish(data.rabbit, v),
            )
        except votes.Rejected as exc:
            if exc.status_code == 503:
                log.warning("voto rechazado: %s (%s)", exc.detail, exc.__cause__)
            response.status_code = exc.status_code
            return {"detail": exc.detail}
        except PyMongoError:
            response.status_code = 503
            return {"detail": "no se pudo comprobar el voto"}
        return votes.to_response(new_vote)

    @app.get("/users")
    async def list_users(response: Response, q: str = Query("", max_length=100)) -> dict:
        if not user_loader.loaded:
            response.status_code = 503
            return {"detail": "los usuarios se están cargando"}
        try:
            return await users.list_users(data.mongo, q)
        except PyMongoError:
            response.status_code = 503
            return {"detail": "no se pudieron leer los usuarios"}

    # Los géneros del onboarding (user_genres.py). No dependen del recommender: se guardan y
    # se leen aunque el sistema esté limpiando o indexando.
    USERS_LOADING = {"detail": "los usuarios se están cargando"}
    UNKNOWN_USER = {"detail": "no existe el usuario"}

    @app.get("/genres")
    async def offered_genres() -> dict:
        return {"items": list(user_genres.OFFERED)}

    @app.get("/users/{user_id}/genres")
    async def get_user_genres(user_id: str, response: Response) -> dict:
        if not user_loader.loaded:
            response.status_code = 503
            return USERS_LOADING
        try:
            return await user_genres.read(data.mongo, user_id)
        except user_genres.UnknownUser:
            response.status_code = 404
            return UNKNOWN_USER
        except PyMongoError:
            response.status_code = 503
            return {"detail": "no se pudieron leer los géneros"}

    @app.put("/users/{user_id}/genres")
    async def put_user_genres(user_id: str, response: Response, body: Any = Body(None)) -> dict:
        try:
            genres = user_genres.validate(body)
        except user_genres.Invalid as exc:
            response.status_code = 422
            return {"detail": str(exc)}
        if not user_loader.loaded:
            response.status_code = 503
            return USERS_LOADING
        try:
            return await user_genres.save(data.mongo, user_id, genres)
        except user_genres.UnknownUser:
            response.status_code = 404
            return UNKNOWN_USER
        except PyMongoError:
            response.status_code = 503
            return {"detail": "no se pudieron guardar los géneros"}

    async def recommendations_ready() -> bool:
        """Recomendaciones solo en "ready". Lanza PyMongoError si no se puede leer la marca."""
        return status.combine(await status.read_mark(data.mongo), recommender.ready) == status.READY

    # Similares y filas por género, como los votos (votes.py): 409 si el sistema funciona pero
    # no está listo, 503 si algo se cayó; en los dos casos el frontend vuelve a consultar /status.
    # El monitor puede tardar hasta 10 s en notar que el recommender se cayó: mientras, es un 503.
    NOT_READY = {"detail": "las recomendaciones se habilitan cuando el sistema está listo"}
    UNAVAILABLE = {"detail": "el recomendador no está disponible"}

    @app.get("/movies/{movie_id}/similar")
    async def similar_movies(movie_id: str, response: Response) -> dict:
        try:
            if not await recommendations_ready():
                response.status_code = 409
                return NOT_READY
            found = await similar.list_similar(http, recommender_url, data.mongo, movie_id)
        except recommender_api.RecommenderUnavailable as exc:
            log.warning("similares sin recommender: %s", exc)
            response.status_code = 503
            return UNAVAILABLE
        except PyMongoError:
            response.status_code = 503
            return {"detail": "no se pudieron leer las películas similares"}
        if found is None:
            response.status_code = 404
            return {"detail": "no existe la película"}
        return {"items": found}

    @app.get("/rankings")
    async def genre_rows(response: Response, user_id: str | None = None) -> dict:
        # Con user_id, sus géneros van primero. Sin él, el orden por defecto.
        if user_id is not None and not user_loader.loaded:
            response.status_code = 503
            return USERS_LOADING
        try:
            if not await recommendations_ready():
                response.status_code = 409
                return NOT_READY
            first = [] if user_id is None else await user_genres.saved(data.mongo, user_id) or []
            return {"rows": await rankings.list_rows(http, recommender_url, data.mongo, first)}
        except user_genres.UnknownUser:
            response.status_code = 404
            return UNKNOWN_USER
        except recommender_api.RecommenderUnavailable as exc:
            log.warning("filas por género sin recommender: %s", exc)
            response.status_code = 503
            return UNAVAILABLE
        except PyMongoError:
            response.status_code = 503
            return {"detail": "no se pudieron leer las filas por género"}

    @app.get("/users/{user_id}/recommendations")
    async def recommendations_for_user(user_id: str, response: Response) -> dict:
        # Mientras se cargan los usuarios, "no existe" podría ser falso (igual que el voto).
        if not user_loader.loaded:
            response.status_code = 503
            return USERS_LOADING
        try:
            if not await recommendations_ready():
                response.status_code = 409
                return NOT_READY
            found = await for_you.for_user(http, recommender_url, data.mongo, user_id)
        except recommender_api.RecommenderUnavailable as exc:
            log.warning("para vos sin recommender: %s", exc)
            response.status_code = 503
            return UNAVAILABLE
        except PyMongoError:
            response.status_code = 503
            return {"detail": "no se pudieron leer las recomendaciones"}
        if found is None:
            response.status_code = 404
            return UNKNOWN_USER
        return found

    # El chat (chat.py), como los votos: 409 mientras el sistema no está listo (C6).
    @app.get("/chat/status")
    async def chat_status(response: Response) -> dict:
        try:
            state = status.combine(await status.read_mark(data.mongo), recommender.ready)
        except PyMongoError:
            response.status_code = 503
            return {"detail": "no se pudo leer la marca de limpieza"}
        return chat.availability(state, chat_probe)

    @app.post("/chat")
    async def chat_message(response: Response, body: Any = Body(None)) -> dict:
        # Any: el formato de los mensajes lo valida el chat; acá solo la forma general.
        try:
            messages, user_id = chat.parse(body)
        except chat.Invalid as exc:
            response.status_code = 422
            return {"detail": str(exc)}
        if user_id is not None and not user_loader.loaded:
            response.status_code = 503
            return USERS_LOADING
        try:
            if not await recommendations_ready():
                response.status_code = 409
                return {"detail": "el chat se habilita cuando el sistema está listo"}
            return await chat.ask(chat_http, chat_url, http, recommender_url, data.mongo, messages, user_id)
        except chat.UnknownUser:
            response.status_code = 404
            return UNKNOWN_USER
        except chat.ChatError as exc:
            response.status_code = exc.status_code
            return {"detail": exc.detail}
        except PyMongoError:
            response.status_code = 503
            return {"detail": "no se pudo leer el catálogo"}

    return app


def main() -> None:
    logs.setup(SERVICE)
    exit_code = 0
    server: uvicorn.Server | None = None

    def on_fatal(exc: BaseException) -> None:
        nonlocal exit_code
        log.error("error irrecuperable, termino: %s: %s", type(exc).__name__, exc)
        exit_code = 1
        server.should_exit = True  # uvicorn cierra en orden: lifespan, conexiones

    try:
        app = create_app(on_fatal)
    except ConfigError as exc:
        log.error("error irrecuperable, termino: %s", exc)
        sys.exit(1)
    # log_config=None: los logs de uvicorn salen con el formato común.
    server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=PORT, log_config=None))
    server.run()
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
