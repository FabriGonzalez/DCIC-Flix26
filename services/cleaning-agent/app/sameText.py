"""Rating copiado de reseñas con el mismo comentario (B16, ANOMALIAS sección 7).

Los comentarios del dataset salen de plantillas: un mismo texto aparece en varias
reseñas, y en las que tienen rating, casi siempre con el mismo. A una reseña que llega
sin rating se le copia el de las copias de su texto, si todas coinciden. Lo que no se
resuelve así queda para el LLM (B15).
"""

import copy
from collections import defaultdict

from app.changes import Change, setPath
from app.inference import needsInference

RULE = "B16"


def _isSource(review: dict) -> bool:
    """Rating que ya era válido antes de B16: del dataset o de B5, B6 y B14."""
    return not review["deleted"] and not review["commentHidden"] and review.get("rating") is not None


def copyRatingFromSameText(reviews: list[dict]) -> tuple[list[dict], dict]:
    """Devuelve (reseñas, cambios por _id). No modifica la entrada.

    Las fuentes se fijan antes de copiar: un rating copiado no se usa para otra copia.
    """
    ratingsByText: dict[str, set[int]] = defaultdict(set)
    sourcesByText: dict[str, int] = defaultdict(int)
    for review in reviews:
        if _isSource(review):
            ratingsByText[review["comment"]].add(review["rating"])
            sourcesByText[review["comment"]] += 1

    changesById: dict = {}
    result = []
    for raw in reviews:
        ratings = ratingsByText.get(raw["comment"]) if needsInference(raw) else None
        # Copias que no coinciden (por ejemplo, los "Update: Changed my mind"): no se copia.
        if not ratings or len(ratings) > 1:
            result.append(raw)
            continue
        review = copy.copy(raw)
        changes: list[Change] = []
        setPath(review, "rating", next(iter(ratings)), RULE, changes)
        sources = sourcesByText[review["comment"]]
        note = f"copiado de {sources} reseña{'s' if sources > 1 else ''} con el mismo texto"
        changesById[review["_id"]] = [Change(c.field, c.rule, c.before, c.after, note) for c in changes]
        result.append(review)
    return result, changesById
