"""Cliente de Gemini del chat (docs/chat.md, C13 y C16). Único módulo que habla con la API.

    Session: la conversación en el formato del SDK
      next()           ─▶ un turno del modelo ─▶ Turn {calls, text, model, tokens}
      answer(results)  ─▶ agrega lo que devolvieron las herramientas

El resto del chat ve solo Turn y Call: conversation.py se prueba sin el SDK.

Cada turno se agrega a la conversación tal como lo devolvió el modelo, no reconstruido:
los modelos con razonamiento adjuntan una firma (thought signature) que tiene que volver
en el pedido siguiente.

Fallback entre modelos, como el cleaning-agent, pero sin sus esperas de 60 s: acá
alguien está mirando la pantalla. Si un modelo no responde (cuota, caída, timeout, o
lo dieron de baja) se prueba el siguiente; si fallan todos, LlmUnavailable enseguida.
"""

import logging
from dataclasses import dataclass
from typing import Any

import httpx2
from google import genai
from google.genai import errors, types

log = logging.getLogger(__name__)

TIMEOUT_MS = 10_000  # por pedido; un turno con herramientas tarda 1–3 s (medido en P4)
# v1beta y no v1, el default del SDK: los alias (gemini-flash-lite-latest) y los modelos
# preview (gemini-3-flash-preview) de CHAT_LLM_MODELS solo existen ahí (medido en P4: 404 en v1).
API_VERSION = "v1beta"
TEMPERATURE = 0.3  # pocas variaciones: responde sobre datos, no escribe ficción


class LlmUnavailable(Exception):
    """Ningún modelo respondió, o la API rechazó la key."""


@dataclass(frozen=True)
class Call:
    name: str
    args: dict[str, Any]
    id: str | None = None


@dataclass(frozen=True)
class Turn:
    calls: list[Call]
    text: str | None
    model: str
    prompt_tokens: int
    output_tokens: int


class Gemini:
    def __init__(self, api_key: str, models: list[str], client=None):
        self.models = models
        self.client = client or genai.Client(
            api_key=api_key,
            # Un solo intento por modelo: reintentar en el mismo demora la respuesta, y el
            # siguiente modelo tiene su propia cuota.
            http_options=types.HttpOptions(
                api_version=API_VERSION, timeout=TIMEOUT_MS, retry_options=types.HttpRetryOptions(attempts=1)
            ),
        )

    def session(self, system: str, history: list[tuple[str, str]], declarations: list[dict]) -> "Session":
        """history: (rol, texto) con rol "user" o "model", del más viejo al más nuevo."""
        contents = [types.Content(role=role, parts=[types.Part(text=text)]) for role, text in history]
        tool = types.Tool(
            function_declarations=[
                types.FunctionDeclaration(
                    name=d["name"], description=d["description"], parameters_json_schema=d.get("parameters")
                )
                for d in declarations
            ]
        )
        return Session(self, system, contents, tool)

    async def generate(self, contents: list, config: types.GenerateContentConfig):
        """La respuesta del primer modelo que responda, y su nombre."""
        failures = []
        for model in self.models:
            try:
                response = await self.client.aio.models.generate_content(model=model, contents=contents, config=config)
            except errors.APIError as exc:
                if exc.code in (401, 403):
                    raise LlmUnavailable(f"la API rechazó la key ({exc.code})") from exc
                # 429 cuota, 5xx caída, 404 modelo dado de baja, 400 algo que este modelo no
                # acepta: el siguiente puede responder.
                log.warning("LLM %s respondió %s: %s", model, exc.code, str(exc)[:200])
                failures.append(f"{model}: {exc.code}")
                continue
            except (httpx2.TransportError, OSError, TimeoutError) as exc:
                log.warning("LLM %s no respondió (%s)", model, type(exc).__name__)
                failures.append(f"{model}: {type(exc).__name__}")
                continue
            if not response.candidates or response.candidates[0].content is None:
                log.warning("LLM %s devolvió una respuesta vacía", model)
                failures.append(f"{model}: vacía")
                continue
            return response, model
        raise LlmUnavailable("ningún modelo respondió (" + ", ".join(failures) + ")")


class Session:
    def __init__(self, gemini: Gemini, system: str, contents: list, tool: types.Tool):
        self._gemini = gemini
        self._system = system
        self._tool = tool
        self.contents = contents

    async def next(self, *, only: list[str] | None = None) -> Turn:
        """Un turno del modelo, que tiene que llamar a una herramienta (modo ANY).

        only: las únicas herramientas que puede llamar (para forzar la respuesta final).
        """
        config = types.GenerateContentConfig(
            system_instruction=self._system,
            tools=[self._tool],
            tool_config=types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(mode="ANY", allowed_function_names=only)
            ),
            temperature=TEMPERATURE,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        response, model = await self._gemini.generate(self.contents, config)
        content = response.candidates[0].content
        self.contents.append(content)
        parts = content.parts or []
        calls = [Call(p.function_call.name, dict(p.function_call.args or {}), p.function_call.id) for p in parts if p.function_call]
        text = "".join(p.text for p in parts if p.text and not p.thought).strip() or None
        usage = response.usage_metadata
        return Turn(
            calls=calls,
            text=text,
            model=model,
            prompt_tokens=(usage.prompt_token_count or 0) if usage else 0,
            output_tokens=((usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)) if usage else 0,
        )

    def answer(self, results: list[tuple[Call, dict]]) -> None:
        """Lo que devolvió cada herramienta, en un solo mensaje, en el orden de las llamadas."""
        parts = [
            types.Part(function_response=types.FunctionResponse(id=call.id, name=call.name, response=result))
            for call, result in results
        ]
        self.contents.append(types.Content(role="user", parts=parts))
