"""Configuración de los servicios, leída de variables de entorno.

Cada servicio pide solo las piezas que usa. Si falta una variable obligatoria,
el servicio falla al arrancar con un mensaje que las nombra a todas, en lugar de
fallar más tarde con un error de conexión confuso.
"""

import os
from dataclasses import dataclass
from urllib.parse import quote_plus


class ConfigError(RuntimeError):
    """Faltan variables de entorno obligatorias."""


def _require(*names: str) -> dict[str, str]:
    values = {name: os.environ.get(name, "") for name in names}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise ConfigError("faltan variables de entorno: " + ", ".join(missing))
    return values


@dataclass(frozen=True)
class RabbitSettings:
    host: str
    user: str
    password: str
    port: int = 5672

    @classmethod
    def from_env(cls) -> "RabbitSettings":
        env = _require("RABBITMQ_HOST", "RABBITMQ_USER", "RABBITMQ_PASSWORD")
        return cls(env["RABBITMQ_HOST"], env["RABBITMQ_USER"], env["RABBITMQ_PASSWORD"])

    def __repr__(self) -> str:  # sin la contraseña, por si termina en un log
        return f"RabbitSettings(host={self.host!r}, port={self.port}, user={self.user!r})"


@dataclass(frozen=True)
class MongoSettings:
    host: str
    user: str
    password: str
    db: str
    port: int = 27017

    @classmethod
    def from_env(cls) -> "MongoSettings":
        env = _require("MONGO_HOST", "MONGO_USER", "MONGO_PASSWORD", "MONGO_DB")
        return cls(env["MONGO_HOST"], env["MONGO_USER"], env["MONGO_PASSWORD"], env["MONGO_DB"])

    @property
    def uri(self) -> str:
        # authSource=admin: el usuario root se crea en la base admin, no en MONGO_DB.
        # quote_plus: un "@" o un "/" en la contraseña no rompe la URI.
        return (
            f"mongodb://{quote_plus(self.user)}:{quote_plus(self.password)}"
            f"@{self.host}:{self.port}/{self.db}?authSource=admin"
        )

    def __repr__(self) -> str:
        return f"MongoSettings(host={self.host!r}, port={self.port}, user={self.user!r}, db={self.db!r})"


def log_level() -> str:
    return os.environ.get("LOG_LEVEL", "INFO").upper()


def recommender_url() -> str:
    """URL base del recommender, para el backend y el chat (por ejemplo http://recommender:8000)."""
    return _require("RECOMMENDER_URL")["RECOMMENDER_URL"].rstrip("/")


def chat_url() -> str:
    """URL base del chat, para el backend (por ejemplo http://chat:8000)."""
    return _require("CHAT_URL")["CHAT_URL"].rstrip("/")


def llm_api_key() -> str | None:
    """Opcional (D15): sin key, las funciones con LLM quedan deshabilitadas."""
    return os.environ.get("LLM_API_KEY") or None


# Modelos de Gemini estables, en el orden en que se prueban (fallback). Se cambia con
# LLM_MODELS sin tocar código: Google da de baja modelos cada pocos meses.
DEFAULT_LLM_MODELS = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.6-flash")


def llm_models() -> list[str]:
    """LLM_MODELS: nombres separados por comas. Vacía o ausente, los de DEFAULT_LLM_MODELS."""
    return _model_list("LLM_MODELS", DEFAULT_LLM_MODELS)


# Los del chat (docs/chat.md, C16), aparte de los de la limpieza: el chat necesita respuestas
# rápidas y la limpieza, cuota para miles de reseñas. Se cambian con CHAT_LLM_MODELS.
DEFAULT_CHAT_LLM_MODELS = (
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-3.1-flash-lite-preview",
)


def chat_llm_models() -> list[str]:
    """CHAT_LLM_MODELS: como LLM_MODELS, para el chat. Vacía o ausente, DEFAULT_CHAT_LLM_MODELS."""
    return _model_list("CHAT_LLM_MODELS", DEFAULT_CHAT_LLM_MODELS)


def _model_list(variable: str, default: tuple[str, ...]) -> list[str]:
    models = [m.strip() for m in os.environ.get(variable, "").split(",") if m.strip()]
    return models or list(default)
