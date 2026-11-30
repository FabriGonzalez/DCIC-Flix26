"""Rating inferido por el LLM (B15), sin red: un rater falso responde lo que se le diga."""

import itertools
import json

from app.inference import (
    PROMPT_VERSION,
    RULE,
    Inference,
    LlmUnavailable,
    applyInferences,
    cacheKey,
    commentHash,
    inferRatings,
    needsInference,
    parseAnswer,
)


_ids = itertools.count()


def _review(**fields):
    base = {
        "_id": f"r{next(_ids)}",
        "rating": None,
        "comment": "Loved every minute, the cast is superb.",
        "deleted": False,
        "commentHidden": False,
    }
    base.update(fields)
    return base


class FakeRater:
    """Responde a cada lote con `answer(ids)`; o falla con LlmUnavailable desde el lote `failFrom`."""

    def __init__(self, answer=None, failFrom=None):
        self.answer = answer or (lambda ids: [{"id": i, "rating": 4, "reason": "Elogia al elenco."} for i in ids])
        self.failFrom = failFrom
        self.calls = []

    def rate(self, prompt, payload, schema):
        ids = [item["id"] for item in json.loads(payload)]
        self.calls.append(ids)
        if self.failFrom is not None and len(self.calls) > self.failFrom:
            raise LlmUnavailable("cuota agotada")
        return json.dumps(self.answer(ids)), "modelo-falso"


# --- A quién le toca ---------------------------------------------------------


def test_onlyActiveReviewsWithoutRatingAndWithUsefulComment():
    assert needsInference(_review())
    assert not needsInference(_review(rating=3))
    assert not needsInference(_review(deleted=True))
    assert not needsInference(_review(commentHidden=True))  # sin texto no hay de dónde inferir


# --- Validación de la respuesta ----------------------------------------------


def test_parseAnswerKeepsValidItems():
    text = json.dumps([{"id": "a", "rating": 5, "reason": " Dice que es perfecta. "}, {"id": "b", "rating": None, "reason": "No opina."}])
    assert parseAnswer(text, {"a", "b"}, "m") == {
        "a": Inference(5, "Dice que es perfecta.", "m"),
        "b": Inference(None, "No opina.", "m"),
    }


def test_parseAnswerDropsInvalidItems():
    items = [
        {"id": "inventado", "rating": 3, "reason": "x"},
        {"id": "a", "rating": 6, "reason": "fuera de rango"},
        {"id": "b", "rating": True, "reason": "bool no es un rating"},
        {"id": "c", "rating": "4", "reason": "texto"},
        {"id": "d", "rating": 2, "reason": "primera"},
        {"id": "d", "rating": 5, "reason": "repetida: gana la primera"},
        "no es un objeto",
    ]
    assert parseAnswer(json.dumps(items), {"a", "b", "c", "d"}, "m") == {"d": Inference(2, "primera", "m")}


def test_parseAnswerNotJsonOrNotAList():
    assert parseAnswer("no es json", {"a"}, "m") == {}
    assert parseAnswer('{"id": "a"}', {"a"}, "m") == {}


# --- Lotes y caché -----------------------------------------------------------


def test_infersInBatchesAndSavesEachBatch():
    reviews = [_review() for _ in range(5)] + [_review(rating=2)]
    rater, saved = FakeRater(), []
    result = inferRatings(reviews, rater, {}, saved.append, batchSize=2)
    assert [len(c) for c in rater.calls] == [2, 2, 1]  # la que ya tiene rating no se manda
    assert len(saved) == 3
    assert set(result) == {str(r["_id"]) for r in reviews[:5]}


def test_cachedAnswersAreNotRequestedAgain():
    hit, miss = _review(), _review()
    cached = {cacheKey(hit): Inference(1, "guardada", "m")}
    rater = FakeRater()
    result = inferRatings([hit, miss], rater, cached, lambda answers: None)
    assert rater.calls == [[str(miss["_id"])]]
    assert result[str(hit["_id"])] == Inference(1, "guardada", "m")


def test_cacheIsInvalidatedWhenTheCommentChanges():
    review = _review()
    cached = {(str(review["_id"]), commentHash("otro texto"), PROMPT_VERSION): Inference(1, "vieja", "m")}
    rater = FakeRater()
    inferRatings([review], rater, cached, lambda answers: None)
    assert rater.calls == [[str(review["_id"])]]


def test_whenTheLlmIsUnavailableTheRestStaysWithoutRating():
    reviews = [_review() for _ in range(4)]
    rater, saved = FakeRater(failFrom=1), []
    result = inferRatings(reviews, rater, {}, saved.append, batchSize=2)
    assert len(rater.calls) == 2  # el segundo lote falla y no se piden más
    assert set(result) == {str(r["_id"]) for r in reviews[:2]}
    assert len(saved) == 1


def test_invalidItemsAreNotSaved():
    reviews = [_review(), _review()]
    bad = str(reviews[0]["_id"])
    rater = FakeRater(answer=lambda ids: [{"id": i, "rating": 9 if i == bad else 3, "reason": "x"} for i in ids])
    saved = []
    inferRatings(reviews, rater, {}, saved.append)
    assert [(r["_id"], inf.rating) for batch in saved for r, inf in batch] == [(reviews[1]["_id"], 3)]


# --- Aplicar y auditar -------------------------------------------------------


def test_applySetsRatingAndAuditsReasonAndModel():
    review = _review()
    changes = applyInferences([review], {str(review["_id"]): Inference(4, "Elogia al elenco.", "gemini-x")})
    assert review["rating"] == 4
    [change] = changes[review["_id"]]
    assert (change.field, change.rule, change.before, change.after) == ("rating", RULE, None, 4)
    assert change.note == "gemini-x: Elogia al elenco."


def test_applyLeavesNullWhenTheModelCouldNotInfer():
    review = _review()
    assert applyInferences([review], {str(review["_id"]): Inference(None, "No opina.", "m")}) == {}
    assert review["rating"] is None


def test_applyIgnoresReviewsThatNoLongerNeedIt():
    review = _review(rating=2)
    assert applyInferences([review], {str(review["_id"]): Inference(5, "x", "m")}) == {}
    assert review["rating"] == 2


# --- Segunda pasada ----------------------------------------------------------


def _omitFirstTime(skipped):
    """Omite la primera reseña de cada lote la primera vez que la ve; la segunda, responde."""
    seen = set()

    def answer(ids):
        items = []
        for i in ids:
            if i in skipped and i not in seen:
                seen.add(i)
                continue
            items.append({"id": i, "rating": 4, "reason": "x"})
        return items

    return answer


def test_omittedReviewsAreAskedAgainOnce():
    reviews = [_review() for _ in range(3)]
    omitted = str(reviews[1]["_id"])
    rater = FakeRater(answer=_omitFirstTime({omitted}))
    result = inferRatings(reviews, rater, {}, lambda answers: None)
    assert rater.calls == [[str(r["_id"]) for r in reviews], [omitted]]
    assert set(result) == {str(r["_id"]) for r in reviews}


def test_aReviewOmittedTwiceStaysWithoutRating(caplog):
    reviews = [_review(), _review()]
    always = str(reviews[0]["_id"])
    rater = FakeRater(answer=lambda ids: [{"id": i, "rating": 4, "reason": "x"} for i in ids if i != always])
    with caplog.at_level("WARNING"):
        result = inferRatings(reviews, rater, {}, lambda answers: None)
    assert len(rater.calls) == 2  # una sola segunda pasada, no un bucle
    assert set(result) == {str(reviews[1]["_id"])}
    assert "1 reseñas quedan sin rating" in caplog.text


def test_noSecondPassWhenTheLlmIsUnavailable():
    reviews = [_review() for _ in range(4)]
    rater = FakeRater(answer=lambda ids: [], failFrom=1)  # primer lote sin respuestas válidas, después cae
    inferRatings(reviews, rater, {}, lambda answers: None, batchSize=2)
    assert len(rater.calls) == 2


def test_discardedItemsAreLogged(caplog):
    with caplog.at_level("WARNING"):
        parseAnswer(json.dumps([{"id": "otro", "rating": 3, "reason": "x"}]), {"a"}, "m")
    assert "1 reseñas del lote sin respuesta válida" in caplog.text
    assert "id desconocido" in caplog.text
