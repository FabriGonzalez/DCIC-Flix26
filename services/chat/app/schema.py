"""El pedido de POST /chat (main.py). Aparte para probarlo sin FastAPI ni uvicorn."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app import conversation

MESSAGE_MAX = 1000  # caracteres por pregunta (C14)
ANSWER_MAX = 4000  # las respuestas del asistente vuelven en el historial


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rol: Literal["usuario", "asistente"]
    texto: str = Field(..., min_length=1, max_length=ANSWER_MAX)
    peliculas: list[str] = Field(default_factory=list, max_length=conversation.MOVIES_MAX)

    @model_validator(mode="after")
    def _question_length(self):
        if self.rol == "usuario" and len(self.texto) > MESSAGE_MAX:
            raise ValueError(f"la pregunta tiene más de {MESSAGE_MAX} caracteres")
        return self


class ChatUser(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(..., min_length=1, max_length=100)
    para_vos: list[str] = Field(default_factory=list, max_length=100)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Más que HISTORY_MAX se acepta y se recorta: el frontend no tiene que saber el tope.
    mensajes: list[ChatMessage] = Field(..., min_length=1, max_length=100)
    usuario: ChatUser | None = None

    @model_validator(mode="after")
    def _ends_with_a_question(self):
        if self.mensajes[-1].rol != "usuario":
            raise ValueError("el último mensaje tiene que ser del usuario")
        return self
