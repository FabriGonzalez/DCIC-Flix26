"""Validación del pedido de POST /chat (sin levantar el servicio)."""

import pytest
from pydantic import ValidationError

from app.schema import MESSAGE_MAX, ChatRequest


def request(*messages, **extra):
    return {"mensajes": list(messages), **extra}


Q = {"rol": "usuario", "texto": "¿Algo de Kubrick?"}
A = {"rol": "asistente", "texto": "The Shining.", "peliculas": ["a" * 24]}


def test_a_conversation_with_user():
    parsed = ChatRequest.model_validate(request(Q, A, Q, usuario={"id": "usr_0001", "para_vos": ["b" * 24]}))
    assert len(parsed.mensajes) == 3 and parsed.usuario.id == "usr_0001"


@pytest.mark.parametrize(
    ("body", "problem"),
    [
        (request(), "mensajes"),
        (request(Q, A), "el último mensaje tiene que ser del usuario"),
        (request({"rol": "usuario", "texto": "x" * (MESSAGE_MAX + 1)}), "más de 1000 caracteres"),
        (request({"rol": "sistema", "texto": "hola"}), "rol"),
        (request({**Q, "texto": ""}), "texto"),
        (request(Q, usuario={"id": ""}), "usuario.id"),
        (request(Q, extra=1), "extra"),
    ],
)
def test_invalid_requests(body, problem):
    with pytest.raises(ValidationError, match=problem):
        ChatRequest.model_validate(body)


def test_a_long_answer_in_the_history_is_accepted():
    long_answer = {"rol": "asistente", "texto": "x" * 3000}
    ChatRequest.model_validate(request(Q, long_answer, Q))
