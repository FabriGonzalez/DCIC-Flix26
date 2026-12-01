"""chat: conversa sobre el catálogo con Gemini, con herramientas de búsqueda (docs/chat.md).

Solo HTTP interno: está en internal-net (Mongo y recommender) y en egress-net (Gemini),
sin puerto publicado. El frontend le llega a través del backend (C2).

    POST /chat  {mensajes: [{rol, texto, peliculas?}], usuario?: {id, para_vos}}
                → {texto, peliculas: [movie_id]}
      422 formato · 503 sin API key, LLM sin respuesta o Mongo caído

Los ids de `peliculas` los completa el backend con las tarjetas (C11).

/health (D12): crítica Mongo; informativa el recommender. Sin Rabbit: el chat no usa
colas, así que no usa DataService, que exige Rabbit y la topología. El LLM queda fuera
del health (D12: una API externa caída no tira servicios propios); el cuerpo dice si
hay API key (`llm`), para que el backend sepa si ofrecer el chat.

Ante un error irrecuperable (D14), detiene uvicorn y el proceso termina con código 1;
`restart: unless-stopped` lo vuelve a levantar.
"""

import asyncio
import logging
import sys
from contextlib import asynccontextmanager

import httpx
import uvicorn
from fastapi import FastAPI, Response
from pymongo.errors import PyMongoError

from dcicflix_common import config
from dcicflix_common import logging as logs
from dcicflix_common.aio import mongo
from dcicflix_common.aio.monitor import HealthMonitor
from dcicflix_common.config import ConfigError, MongoSettings

from app import conversation
from app.conversation import Message
from app.llm import Gemini, LlmUnavailable
from app.schema import ChatRequest
from app.tools import Toolbox, User

SERVICE = "chat"
PORT = 8000

log = logging.getLogger(SERVICE)


def create_app(on_fatal) -> FastAPI:
    mongo_client = mongo.client(MongoSettings.from_env())
    recommender_url = config.recommender_url()
    http = httpx.AsyncClient(timeout=3)
    api_key = config.llm_api_key()
    models = config.chat_llm_models()
    llm = Gemini(api_key, models) if api_key else None

    async def check_mongo() -> None:
        await mongo.ping(mongo_client)

    async def check_recommender() -> None:
        # Sano alcanza: si tiene índice lo dice el /status del backend, que decide si hay chat (C6).
        (await http.get(f"{recommender_url}/health")).raise_for_status()

    monitor = HealthMonitor(SERVICE, critical={"mongodb": check_mongo}, info={"recommender": check_recommender})

    async def connect() -> None:
        try:
            await mongo.wait_until_ready(mongo_client)
            # Sin esto, /health daría 503 hasta el siguiente chequeo, 10 s después.
            await monitor.check_once()
        except Exception as exc:
            # Los errores de conexión se reintentan sin límite: lo que llega acá (credenciales
            # rechazadas) es irrecuperable.
            on_fatal(exc)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if api_key is None:
            log.warning("sin LLM_API_KEY: el chat responde que no está disponible")
        else:
            log.info("modelos del chat, en orden: %s", ", ".join(models))
        tasks = [
            asyncio.create_task(connect(), name="connect"),
            asyncio.create_task(monitor.run(), name="health-monitor"),
        ]
        yield
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await http.aclose()
        await mongo_client.close()

    app = FastAPI(title="DCIC-Flix chat", lifespan=lifespan)

    @app.get("/health")
    async def health(response: Response) -> dict:
        response.status_code, body = monitor.response()
        return {**body, "llm": api_key is not None}

    @app.post("/chat")
    async def chat(request: ChatRequest, response: Response) -> dict:
        if llm is None:
            response.status_code = 503
            return {"detail": "el chat no está disponible: falta la API key del LLM"}
        user = None if request.usuario is None else User(request.usuario.id, request.usuario.para_vos)
        toolbox = Toolbox(mongo_client, http, recommender_url, user)
        messages = [Message(m.rol, m.texto, m.peliculas) for m in request.mensajes]
        try:
            result = await conversation.reply(llm, toolbox, messages)
        except LlmUnavailable as exc:
            log.warning("chat sin LLM: %s", exc)
            response.status_code = 503
            return {"detail": "el asistente no responde ahora, probá en un rato"}
        except PyMongoError as exc:
            log.warning("chat sin MongoDB: %s", type(exc).__name__)
            response.status_code = 503
            return {"detail": "no se pudo leer el catálogo"}
        return {"texto": result.text, "peliculas": result.movie_ids}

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
