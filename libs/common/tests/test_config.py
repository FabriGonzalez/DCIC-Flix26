import pytest

from dcicflix_common import config
from dcicflix_common.config import ConfigError, MongoSettings, RabbitSettings


def test_falta_de_variables_las_nombra_a_todas(monkeypatch):
    monkeypatch.setenv("RABBITMQ_HOST", "rabbitmq")
    monkeypatch.delenv("RABBITMQ_USER", raising=False)
    monkeypatch.setenv("RABBITMQ_PASSWORD", "")
    with pytest.raises(ConfigError, match="RABBITMQ_USER, RABBITMQ_PASSWORD"):
        RabbitSettings.from_env()


def test_uri_de_mongo_escapa_credenciales_y_autentica_en_admin():
    settings = MongoSettings(host="mongodb", user="ana", password="p@ss/:word", db="peliculas-proyectos")
    assert settings.uri == "mongodb://ana:p%40ss%2F%3Aword@mongodb:27017/peliculas-proyectos?authSource=admin"


@pytest.mark.parametrize(
    "settings",
    [RabbitSettings("rabbitmq", "ana", "secreta"), MongoSettings("mongodb", "ana", "secreta", "db")],
    ids=["rabbit", "mongo"],
)
def test_repr_no_muestra_la_contrasena(settings):
    assert "secreta" not in repr(settings)


def test_api_key_del_llm_es_opcional(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    assert config.llm_api_key() is None


@pytest.mark.parametrize("value", ["", " , "])
def test_modelos_del_llm_por_defecto(monkeypatch, value):
    monkeypatch.setenv("LLM_MODELS", value)
    assert config.llm_models() == list(config.DEFAULT_LLM_MODELS)


def test_modelos_del_llm_en_orden_y_sin_espacios(monkeypatch):
    monkeypatch.setenv("LLM_MODELS", " modelo-a ,modelo-b")
    assert config.llm_models() == ["modelo-a", "modelo-b"]


@pytest.mark.parametrize("value", ["", " , "])
def test_modelos_del_chat_por_defecto(monkeypatch, value):
    monkeypatch.setenv("CHAT_LLM_MODELS", value)
    assert config.chat_llm_models() == list(config.DEFAULT_CHAT_LLM_MODELS)


def test_modelos_del_chat_aparte_de_los_de_la_limpieza(monkeypatch):
    monkeypatch.setenv("LLM_MODELS", "de-la-limpieza")
    monkeypatch.setenv("CHAT_LLM_MODELS", "chat-a, chat-b")
    assert config.chat_llm_models() == ["chat-a", "chat-b"]
    assert config.llm_models() == ["de-la-limpieza"]


def test_url_del_chat_sin_barra_final(monkeypatch):
    monkeypatch.setenv("CHAT_URL", "http://chat:8000/")
    assert config.chat_url() == "http://chat:8000"
