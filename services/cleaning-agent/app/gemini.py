"""Cliente de Gemini con fallback entre modelos. Único módulo que habla con la API.

Cada pedido prueba los modelos en orden. Si uno no puede responder ahora (cuota, caída,
timeout), pasa al siguiente: cada modelo tiene su propia cuota. Si fallan todos, espera
y repite la vuelta, porque el límite por minuto se renueva solo; si tampoco alcanza,
da por terminado el LLM (LlmUnavailable) y la limpieza sigue sin él.
"""

import logging
import time
from collections.abc import Callable

import httpx2
from google import genai
from google.genai import errors, types

from app.inference import LlmUnavailable

log = logging.getLogger(__name__)

ROUNDS = 3
ROUND_WAIT_S = 60
TIMEOUT_MS = 90_000
# Reintentos del SDK en el mismo modelo antes de pasar al siguiente.
ATTEMPTS_PER_MODEL = 2
RETRYABLE = {408, 429, 500, 502, 503, 504}


class GeminiRater:
    def __init__(self, apiKey: str, models: list[str], sleep: Callable[[float], None] = time.sleep, client=None):
        self.models = models
        self.sleep = sleep
        self.client = client or genai.Client(
            api_key=apiKey,
            http_options=types.HttpOptions(
                timeout=TIMEOUT_MS,
                retry_options=types.HttpRetryOptions(attempts=ATTEMPTS_PER_MODEL, http_status_codes=sorted(RETRYABLE)),
            ),
        )

    def rate(self, prompt: str, payload: str, schema: dict) -> tuple[str, str]:
        config = types.GenerateContentConfig(
            system_instruction=prompt,
            response_mime_type="application/json",
            response_json_schema=schema,
            temperature=0,
        )
        for round_ in range(1, ROUNDS + 1):
            for model in self.models:
                try:
                    response = self.client.models.generate_content(model=model, contents=payload, config=config)
                except errors.APIError as exc:
                    if exc.code in (401, 403):
                        # Key inválida o sin permiso: ningún modelo va a andar.
                        raise LlmUnavailable(f"la API rechazó la key ({exc.code})") from exc
                    if exc.code in RETRYABLE or exc.code == 404:
                        # 404: el modelo ya no existe (Google los da de baja); se sigue con el resto.
                        log.warning("LLM %s respondió %s; pruebo el siguiente", model, exc.code)
                        continue
                    raise LlmUnavailable(f"{model} rechazó el pedido ({exc.code}): {exc}") from exc
                except (httpx2.TransportError, OSError) as exc:  # red caída o timeout (el SDK usa httpx2)
                    log.warning("LLM %s no respondió (%s); pruebo el siguiente", model, type(exc).__name__)
                    continue
                if response.text:
                    return response.text, model
                log.warning("LLM %s devolvió una respuesta vacía; pruebo el siguiente", model)
            if round_ < ROUNDS:
                log.warning("ningún modelo respondió; espero %d s (vuelta %d de %d)", ROUND_WAIT_S, round_, ROUNDS)
                self.sleep(ROUND_WAIT_S)
        raise LlmUnavailable(f"ningún modelo respondió en {ROUNDS} vueltas")
