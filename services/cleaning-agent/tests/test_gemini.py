"""Fallback entre modelos, con un cliente falso que levanta los errores reales del SDK."""

import pytest

pytest.importorskip("google.genai")
import httpx2  # noqa: E402
from google.genai import errors  # noqa: E402

from app.gemini import ROUND_WAIT_S, ROUNDS, GeminiRater  # noqa: E402
from app.inference import LlmUnavailable  # noqa: E402


class Response:
    def __init__(self, text):
        self.text = text


class FakeModels:
    """Cada modelo responde con lo que diga `script[model]`: un texto o una excepción, en orden.

    El último paso se repite para siempre.
    """

    def __init__(self, script):
        self.script = {model: list(steps) for model, steps in script.items()}
        self.calls = []

    def generate_content(self, model, contents, config):
        self.calls.append(model)
        steps = self.script[model]
        step = steps.pop(0) if len(steps) > 1 else steps[0]
        if isinstance(step, Exception):
            raise step
        return Response(step)


class FakeClient:
    def __init__(self, script):
        self.models = FakeModels(script)


def _apiError(code):
    cls = errors.ClientError if code < 500 else errors.ServerError
    return cls(code, {"error": {"code": code, "message": "x", "status": "X"}})


def _rater(script, models=("a", "b")):
    sleeps = []
    rater = GeminiRater("key", list(models), sleep=sleeps.append, client=FakeClient(script))
    return rater, rater.client.models, sleeps


def test_firstModelAnswers():
    rater, models, _ = _rater({"a": ["[]"], "b": ["[]"]})
    assert rater.rate("p", "[]", {}) == ("[]", "a")
    assert models.calls == ["a"]


@pytest.mark.parametrize("failure", [_apiError(429), _apiError(503), _apiError(404), httpx2.ReadTimeout("t"), Response("")])
def test_fallsBackToTheNextModel(failure):
    first = failure if isinstance(failure, Exception) else failure.text
    rater, models, _ = _rater({"a": [first], "b": ["[]"]})
    assert rater.rate("p", "[]", {}) == ("[]", "b")
    assert models.calls == ["a", "b"]


def test_waitsAndRetriesTheChainWhenAllFail():
    rater, models, sleeps = _rater({"a": [_apiError(429), "[]"], "b": [_apiError(429)]})
    assert rater.rate("p", "[]", {}) == ("[]", "a")
    assert models.calls == ["a", "b", "a"]
    assert sleeps == [ROUND_WAIT_S]


def test_givesUpAfterAllRounds():
    rater, models, sleeps = _rater({"a": [_apiError(429)], "b": [_apiError(503)]})
    with pytest.raises(LlmUnavailable):
        rater.rate("p", "[]", {})
    assert len(models.calls) == 2 * ROUNDS
    assert len(sleeps) == ROUNDS - 1


@pytest.mark.parametrize("code", [400, 401, 403])
def test_nonRetryableErrorsStopAtOnce(code):
    rater, models, sleeps = _rater({"a": [_apiError(code)], "b": ["[]"]})
    with pytest.raises(LlmUnavailable):
        rater.rate("p", "[]", {})
    assert models.calls == ["a"]
    assert sleeps == []
