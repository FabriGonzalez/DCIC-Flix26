"""El cliente de Gemini del chat, con un cliente falso que devuelve respuestas y errores reales del SDK."""

import asyncio

import pytest

pytest.importorskip("google.genai")
import httpx2  # noqa: E402
from google.genai import errors, types  # noqa: E402

from app.llm import Call, Gemini, LlmUnavailable  # noqa: E402


def api_error(code):
    cls = errors.ClientError if code < 500 else errors.ServerError
    return cls(code, {"error": {"code": code, "message": "x", "status": "X"}})


def function_call(name, args, call_id="call-1"):
    content = types.Content(
        role="model",
        parts=[types.Part(function_call=types.FunctionCall(id=call_id, name=name, args=args), thought_signature=b"sig")],
    )
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=content)],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=120, candidates_token_count=15, thoughts_token_count=5
        ),
    )


class FakeModels:
    """script[model]: lo que responde ese modelo en cada pedido (una respuesta o una excepción)."""

    def __init__(self, script):
        self.script = {model: list(steps) for model, steps in script.items()}
        self.calls = []

    async def generate_content(self, model, contents, config):
        self.calls.append({"model": model, "contents": list(contents), "config": config})
        step = self.script[model].pop(0)
        if isinstance(step, Exception):
            raise step
        return step


class FakeClient:
    def __init__(self, script):
        self.aio = type("Aio", (), {"models": FakeModels(script)})()


def gemini(script, models=("a", "b")):
    return Gemini("key", list(models), client=FakeClient(script))


DECLARATIONS = [{"name": "buscar_peliculas", "description": "Busca.", "parameters": {"type": "object", "properties": {}}},
                {"name": "mi_perfil", "description": "Perfil."}]  # fmt: skip


def first_turn(llm, only=None):
    session = llm.session("sistema", [("user", "hola")], DECLARATIONS)
    return session, asyncio.run(session.next(only=only))


def test_a_turn_with_a_function_call():
    llm = gemini({"a": [function_call("buscar_peliculas", {"director": "mann"})]})
    session, turn = first_turn(llm)
    assert turn.calls == [Call("buscar_peliculas", {"director": "mann"}, "call-1")]
    assert turn.model == "a" and turn.prompt_tokens == 120 and turn.output_tokens == 20
    request = llm.client.aio.models.calls[0]
    assert request["config"].tool_config.function_calling_config.mode == "ANY"
    assert request["config"].tool_config.function_calling_config.allowed_function_names is None
    assert [d.name for d in request["config"].tools[0].function_declarations] == ["buscar_peliculas", "mi_perfil"]
    # El turno del modelo vuelve entero, con su firma: no reconstruido.
    assert session.contents[-1].parts[0].thought_signature == b"sig"


def test_tool_results_go_back_with_the_call_id():
    llm = gemini({"a": [function_call("buscar_peliculas", {}, call_id="xyz")]})
    session, turn = first_turn(llm)
    session.answer([(turn.calls[0], {"resultado": {"total": 3}})])
    response = session.contents[-1].parts[0].function_response
    assert session.contents[-1].role == "user"
    assert (response.id, response.name, response.response) == ("xyz", "buscar_peliculas", {"resultado": {"total": 3}})


def test_only_restricts_the_callable_tools():
    llm = gemini({"a": [function_call("responder", {"texto": "hola", "peliculas": []})]})
    first_turn(llm, only=["responder"])
    config = llm.client.aio.models.calls[0]["config"]
    assert config.tool_config.function_calling_config.allowed_function_names == ["responder"]


@pytest.mark.parametrize(
    "failure",
    [api_error(429), api_error(503), api_error(404), api_error(400), httpx2.ReadTimeout("lento"),
     types.GenerateContentResponse(candidates=[])],
    ids=["cuota", "caido", "dado-de-baja", "no-acepta", "timeout", "vacia"],
)  # fmt: skip
def test_falls_back_to_the_next_model(failure):
    llm = gemini({"a": [failure], "b": [function_call("mi_perfil", {})]})
    _, turn = first_turn(llm)
    assert turn.model == "b"
    assert [c["model"] for c in llm.client.aio.models.calls] == ["a", "b"]


def test_a_rejected_key_stops_at_once():
    llm = gemini({"a": [api_error(401)], "b": [function_call("mi_perfil", {})]})
    with pytest.raises(LlmUnavailable, match="rechazó la key"):
        first_turn(llm)
    assert [c["model"] for c in llm.client.aio.models.calls] == ["a"]


def test_all_models_failing_is_unavailable_without_waiting():
    llm = gemini({"a": [api_error(429)], "b": [api_error(503)]})
    with pytest.raises(LlmUnavailable, match=r"a: 429, b: 503"):
        first_turn(llm)


def test_uses_v1beta_where_the_aliases_exist():
    from app import llm as module

    client = module.Gemini("key", ["a"]).client
    assert client._api_client._http_options.api_version == "v1beta"
