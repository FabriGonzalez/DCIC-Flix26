"""El chat para el frontend: POST /chat y GET /chat/status (docs/chat.md).

El backend es la única puerta (C2): reenvía al servicio chat y completa lo que el chat no sabe.

    frontend ── {mensajes, user_id?} ──▶ backend
                                          ├─ con usuario: ¿existe? y su "Para vos" (for_you, C9)
                                          ├─ POST chat/chat {mensajes, usuario: {id, para_vos}}
                                          └─ ids citados ─▶ tarjetas (catalog.cards_by_id, C11)
    frontend ◀── {texto, peliculas: [tarjeta]}

El formato de los mensajes lo valida el chat: el backend solo mira la forma general y le
devuelve al frontend el 422 del chat tal cual.

GET /chat/status dice si ofrecer el chat, para que el panel lo sepa antes de que el usuario
escriba: el sistema tiene que estar listo (C6), el chat responder y tener API key.
"""

import logging
from typing import Any

import httpx
from pymongo import AsyncMongoClient

from app import catalog, for_you, recommender, status

log = logging.getLogger("backend")

# El chat corta cada mensaje a los 45 s (conversation.DEADLINE_S): margen para la red y las tarjetas.
TIMEOUT = 60

UNAVAILABLE = "el chat no está disponible"


class Invalid(Exception):
    """El cuerpo no tiene la forma {mensajes: [...], user_id?: texto}."""


class UnknownUser(Exception):
    pass


class ChatError(Exception):
    """El chat respondió con un error para el frontend, o no respondió."""

    def __init__(self, status_code: int, detail: Any):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class ChatProbe:
    """Check informativo del monitor (D12) que además anota si el chat tiene API key.

    El /health del chat da 200 sin key (el LLM queda fuera del health): lo que dice si puede
    conversar es el campo "llm" del cuerpo. Igual que RecommenderProbe con "ready".
    """

    def __init__(self, http: httpx.AsyncClient, url: str):
        self._http = http
        self._url = url
        self.up = False
        self.llm = False

    async def check(self) -> None:
        up, llm = False, False
        try:
            response = await self._http.get(f"{self._url}/health")
            response.raise_for_status()
            up, llm = True, response.json().get("llm") is True
        finally:
            self.up, self.llm = up, llm


def availability(state: str, probe: ChatProbe) -> dict:
    """{available, reason}: reason es el estado del sistema, "unavailable" o "no-llm"."""
    if state != status.READY:
        return {"available": False, "reason": state}
    if not probe.up:
        return {"available": False, "reason": "unavailable"}
    if not probe.llm:
        return {"available": False, "reason": "no-llm"}
    return {"available": True, "reason": None}


def parse(body: Any) -> tuple[list, str | None]:
    """Los mensajes y el usuario elegido. El detalle de cada mensaje lo valida el chat."""
    if not isinstance(body, dict) or set(body) - {"mensajes", "user_id"}:
        raise Invalid("se espera {mensajes, user_id?}")
    messages, user_id = body.get("mensajes"), body.get("user_id")
    if not isinstance(messages, list) or not messages:
        raise Invalid("mensajes tiene que ser una lista con al menos un mensaje")
    if user_id is not None and (not isinstance(user_id, str) or not user_id.strip()):
        raise Invalid("user_id tiene que ser un texto")
    return messages, user_id


async def ask(
    chat_http: httpx.AsyncClient,
    chat_url: str,
    http: httpx.AsyncClient,
    recommender_url: str,
    mongo: AsyncMongoClient,
    messages: list,
    user_id: str | None,
) -> dict:
    """La respuesta del chat con las tarjetas. Lanza UnknownUser, ChatError o PyMongoError."""
    request: dict = {"mensajes": messages}
    if user_id is not None:
        request["usuario"] = {"id": user_id, "para_vos": await _for_you_ids(http, recommender_url, mongo, user_id)}
    try:
        response = await chat_http.post(f"{chat_url}/chat", json=request)
    except httpx.HTTPError as exc:
        log.warning("chat sin respuesta: %s", type(exc).__name__)
        raise ChatError(503, UNAVAILABLE) from exc
    if response.status_code in (422, 503):
        # 422: un mensaje mal formado. 503: sin key, sin LLM o sin Mongo. El detalle es del chat.
        raise ChatError(response.status_code, response.json().get("detail"))
    if response.status_code != 200:
        log.warning("chat respondió HTTP %s", response.status_code)
        raise ChatError(503, UNAVAILABLE)
    body = response.json()
    cards = await catalog.cards_by_id(mongo, body["peliculas"])
    return {"texto": body["texto"], "peliculas": [cards[i] for i in body["peliculas"] if i in cards]}


async def _for_you_ids(http: httpx.AsyncClient, url: str, mongo: AsyncMongoClient, user_id: str) -> list[str]:
    """Los ids de su "Para vos". Lanza UnknownUser. Sin recommender, una lista vacía: el chat
    responde igual, sin esa pista."""
    try:
        found = await for_you.for_user(http, url, mongo, user_id)
    except recommender.RecommenderUnavailable as exc:
        log.warning("chat sin el Para vos de %s: %s", user_id, exc)
        return []
    if found is None:
        raise UnknownUser(user_id)
    return [item["id"] for item in found["items"]]
