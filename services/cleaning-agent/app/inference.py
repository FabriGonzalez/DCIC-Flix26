"""Rating inferido por el LLM (B15): la parte pura, sin red ni base.

Le tocan las reseñas activas que siguen sin rating después de las reglas (B5, B6) y
cuyo comentario es útil: sin texto no hay de dónde inferir. Se mandan en lotes; cada
respuesta se valida y se guarda en la caché antes de seguir, para que repetir la
limpieza tras una caída no vuelva a pagar lo que ya se pidió (ANOMALIAS, sección 7).
"""

import hashlib
import json
import logging
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Protocol

from app.changes import Change, setPath

log = logging.getLogger(__name__)

RULE = "B15"
BATCH_SIZE = 25
# Cambiarla invalida la caché: las respuestas viejas eran a otra pregunta.
PROMPT_VERSION = 1

PROMPT = """You infer the star rating (1 to 5) that a user gave to a movie, from the text of their review.
You receive a JSON list of reviews, each with an "id" and a "comment".
Answer with one item per review, with the same "id":
- "rating": an integer from 1 to 5, or null if the text does not let you infer it with reasonable confidence.
- "reason": one short sentence in Spanish (Rioplatense) explaining what in the text supports the rating.
Judge only from the text. Do not use what you know about the movie."""

# Esquema de la respuesta (JSON Schema): el modelo no puede devolver otra forma.
RESPONSE_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "rating": {"type": ["integer", "null"], "minimum": 1, "maximum": 5},
            "reason": {"type": "string"},
        },
        "required": ["id", "rating", "reason"],
    },
}


@dataclass(frozen=True)
class Inference:
    rating: int | None  # None: el modelo dijo que no se puede inferir
    reason: str
    model: str


class LlmUnavailable(Exception):
    """Ningún modelo respondió (cuota agotada, caídas). Lo que falte queda en null."""


class Rater(Protocol):
    def rate(self, prompt: str, payload: str, schema: dict) -> tuple[str, str]:
        """Devuelve (texto de la respuesta, modelo que respondió). Si nadie responde, LlmUnavailable."""


def needsInference(review: dict) -> bool:
    return not review["deleted"] and review.get("rating") is None and not review["commentHidden"]


def commentHash(comment: str) -> str:
    return hashlib.sha256(comment.encode()).hexdigest()


def cacheKey(review: dict) -> tuple[str, str, int]:
    """Una respuesta guardada vale si es de la misma reseña, el mismo texto y el mismo prompt."""
    return str(review["_id"]), commentHash(review["comment"]), PROMPT_VERSION


def parseAnswer(text: str, expectedIds: set[str], model: str) -> dict[str, Inference]:
    """Valida la respuesta de un lote. Lo que no cumple se descarta (la reseña queda en null).

    El esquema ya restringe la forma, pero se revisa igual: un id inventado o repetido, o
    un rating fuera de rango, no tienen que llegar a la base. Lo descartado y lo omitido
    se registra en el log, para que no pase en silencio.
    """
    try:
        items = json.loads(text)
    except json.JSONDecodeError:
        items = None
    if not isinstance(items, list):
        log.warning("respuesta de %s que no es una lista JSON: el lote queda sin rating", model)
        return {}
    result: dict[str, Inference] = {}
    discarded: Counter = Counter()
    for item in items:
        if not isinstance(item, dict):
            discarded["no es un objeto"] += 1
            continue
        reviewId, rating, reason = item.get("id"), item.get("rating"), item.get("reason")
        if reviewId not in expectedIds:
            discarded["id desconocido"] += 1
            continue
        if reviewId in result:
            discarded["id repetido"] += 1
            continue
        # bool es subclase de int: True no es un rating.
        validRating = isinstance(rating, int) and not isinstance(rating, bool) and 1 <= rating <= 5
        if rating is not None and not validRating:
            discarded["rating inválido"] += 1
            continue
        reason = reason.strip() if isinstance(reason, str) else ""
        result[reviewId] = Inference(rating, reason, model)
    if omitted := len(expectedIds) - len(result):
        log.warning("%s: %d reseñas del lote sin respuesta válida (descartado: %s)", model, omitted, dict(discarded) or "nada; omitidas")
    return result


def _batches(items: list, size: int) -> Iterable[list]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def _ask(reviews: list[dict], rater: Rater, save, batchSize: int) -> tuple[dict[str, Inference], bool]:
    """Pide en lotes. Devuelve lo respondido y si el LLM siguió disponible hasta el final."""
    result: dict[str, Inference] = {}
    for batch in _batches(reviews, batchSize):
        payload = json.dumps([{"id": str(r["_id"]), "comment": r["comment"]} for r in batch], ensure_ascii=False)
        try:
            text, model = rater.rate(PROMPT, payload, RESPONSE_SCHEMA)
        except LlmUnavailable as exc:
            log.warning("LLM no disponible: %s", exc)
            return result, False
        answers = parseAnswer(text, {str(r["_id"]) for r in batch}, model)
        save([(r, answers[str(r["_id"])]) for r in batch if str(r["_id"]) in answers])
        result.update(answers)
    return result, True


def inferRatings(
    reviews: list[dict],
    rater: Rater,
    cached: dict[tuple[str, str, int], Inference],
    save: Callable[[list[tuple[dict, Inference]]], None],
    batchSize: int = BATCH_SIZE,
) -> dict[str, Inference]:
    """Inferencias por id de reseña: de la caché, o pidiéndolas en lotes.

    `save` recibe cada lote respondido, apenas llega. Las que quedan sin respuesta válida
    (el modelo las omitió o respondió algo inválido) se piden una vez más, aparte. Si todos
    los modelos fallan, se corta: lo respondido se usa y el resto queda en null.
    """
    candidates = [r for r in reviews if needsInference(r)]
    result: dict[str, Inference] = {}
    pending = []
    for review in candidates:
        hit = cached.get(cacheKey(review))
        if hit is None:
            pending.append(review)
        else:
            result[str(review["_id"])] = hit
    log.info("LLM: %d reseñas sin rating, %d ya en la caché, %d a pedir", len(candidates), len(result), len(pending))

    answers, available = _ask(pending, rater, save, batchSize)
    result.update(answers)
    retry = [r for r in pending if str(r["_id"]) not in result]
    if available and retry:
        log.info("LLM: segunda pasada para %d reseñas sin respuesta válida", len(retry))
        answers, _ = _ask(retry, rater, save, batchSize)
        result.update(answers)
    if missing := len(candidates) - len(result):
        log.warning("LLM: %d reseñas quedan sin rating", missing)
    return result


def applyInferences(reviews: list[dict], inferences: dict[str, Inference]) -> dict:
    """Pone el rating inferido. Devuelve los cambios por _id (solo los que cambian algo)."""
    changes: dict = {}
    for review in reviews:
        inference = inferences.get(str(review["_id"]))
        if inference is None or inference.rating is None or not needsInference(review):
            continue
        reviewChanges: list[Change] = []
        setPath(review, "rating", inference.rating, RULE, reviewChanges)
        # La auditoría guarda la justificación y qué modelo la dio (consigna: /audit).
        reviewChanges = [
            Change(c.field, c.rule, c.before, c.after, f"{inference.model}: {inference.reason}") for c in reviewChanges
        ]
        changes[review["_id"]] = reviewChanges
    return changes
