"""El bucle de la conversación, con un LLM y herramientas falsos (sin SDK ni Mongo)."""

import asyncio

import pytest

from app import conversation
from app.conversation import FINAL, MAX_ROUNDS, Message
from app.llm import Call, LlmUnavailable, Turn
from app.tools import User

A, B, C = "a" * 24, "b" * 24, "c" * 24


def turn(*calls: Call, text=None) -> Turn:
    return Turn(calls=list(calls), text=text, model="modelo-a", prompt_tokens=100, output_tokens=10)


def search(**args) -> Call:
    return Call("buscar_peliculas", args)


def answer(text="Te recomiendo Heat.", ids=()) -> Call:
    return Call(FINAL, {"texto": text, "peliculas": list(ids)})


class FakeSession:
    def __init__(self, script, llm):
        self.script = list(script)
        self.llm = llm

    async def next(self, *, only=None):
        self.llm.only.append(only)
        if not self.script:
            raise AssertionError("el guion se terminó")
        return self.script.pop(0)

    def answer(self, results):
        self.llm.answers.append(results)


class FakeLlm:
    def __init__(self, *script):
        self.script = script
        self.only, self.answers = [], []

    def session(self, system, history, declarations):
        self.system, self.history, self.declarations = system, history, declarations
        return FakeSession(self.script, self)


class FakeToolbox:
    """Cada llamada "devuelve" las películas de `finds` y las anota en seen, como el Toolbox real."""

    def __init__(self, finds=(A, B), user=None, known=(A, B, C)):
        self.finds, self.user, self.known = list(finds), user, set(known)
        self.seen, self.calls = set(), []

    async def call(self, name, args):
        self.calls.append((name, args))
        self.seen.update(self.finds)
        return {"resultado": {"peliculas": [{"id": i} for i in self.finds]}}

    async def remember(self, ids):
        found = {i: f"Película {i[0]}, id {i}" for i in ids if i in self.known}
        self.seen.update(found)
        return found


def run(llm, toolbox=None, messages=None):
    messages = messages or [Message("usuario", "¿Qué me recomendás?")]
    return asyncio.run(conversation.reply(llm, toolbox or FakeToolbox(), messages))


def test_search_then_answer():
    llm = FakeLlm(turn(search(director="mann")), turn(answer(ids=[A])))
    toolbox = FakeToolbox()
    result = run(llm, toolbox)
    assert result.text == "Te recomiendo Heat." and result.movie_ids == [A]
    assert toolbox.calls == [("buscar_peliculas", {"director": "mann"})]
    assert result.rounds == 2 and result.tools_used == ["buscar_peliculas"]
    assert result.prompt_tokens == 200 and result.output_tokens == 20
    # Lo que devolvió la herramienta vuelve al LLM, junto con la llamada que lo pidió.
    [[(call, output)]] = llm.answers
    assert call.name == "buscar_peliculas" and output["resultado"]["peliculas"][0]["id"] == A


def test_ids_the_tools_never_returned_are_discarded():
    llm = FakeLlm(turn(search()), turn(answer(ids=[A, "inventado", C, A, 42])))
    result = run(llm, FakeToolbox(finds=[A]))
    assert result.movie_ids == [A]  # sin repetir
    assert result.discarded == ["inventado", C, "42"]


def test_answer_without_searching_cannot_cite_movies():
    result = run(FakeLlm(turn(answer(text="Mirá The Matrix.", ids=[A]))))
    assert result.text == "Mirá The Matrix." and result.movie_ids == [] and result.discarded == [A]


def test_after_max_rounds_only_the_answer_is_allowed():
    script = [turn(search(pagina=n)) for n in range(MAX_ROUNDS)] + [turn(answer(ids=[B]))]
    llm = FakeLlm(*script)
    result = run(llm)
    assert llm.only == [None] * MAX_ROUNDS + [[FINAL]]
    assert result.rounds == MAX_ROUNDS + 1 and result.movie_ids == [B]


def test_parallel_calls_are_all_answered_in_order():
    llm = FakeLlm(turn(search(titulo="heat"), Call("ver_pelicula", {"id": A})), turn(answer()))
    toolbox = FakeToolbox()
    run(llm, toolbox)
    assert [name for name, _ in toolbox.calls] == ["buscar_peliculas", "ver_pelicula"]
    assert [call.name for call, _ in llm.answers[0]] == ["buscar_peliculas", "ver_pelicula"]


def test_plain_text_is_used_when_the_model_skips_the_tools():
    result = run(FakeLlm(turn(text="Hola, ¿qué querés ver?")))
    assert result.text == "Hola, ¿qué querés ver?" and result.movie_ids == []


def test_a_turn_with_nothing_is_an_unavailable_llm():
    with pytest.raises(LlmUnavailable):
        run(FakeLlm(turn()))


@pytest.mark.parametrize("args", [{}, {"texto": "  ", "peliculas": "no es lista"}, {"texto": 3}])
def test_a_malformed_answer_falls_back(args):
    result = run(FakeLlm(turn(Call(FINAL, args))))
    assert result.text == conversation.FALLBACK_TEXT and result.movie_ids == []


def test_movies_are_capped():
    many = [f"{n:024x}" for n in range(15)]
    result = run(FakeLlm(turn(search()), turn(answer(ids=many))), FakeToolbox(finds=many))
    assert result.movie_ids == many[: conversation.MOVIES_MAX]


def test_history_reminds_the_movies_already_shown_and_they_can_be_cited():
    messages = [
        Message("usuario", "Algo de Michael Mann"),
        Message("asistente", "Heat y Collateral.", [A, B, "inventado"]),
        Message("usuario", "Contame más de la segunda"),
    ]
    llm = FakeLlm(turn(answer(text="Collateral es de 2004.", ids=[B])))
    result = run(llm, FakeToolbox(known=[A, B]), messages)
    assert llm.history == [
        ("user", "Algo de Michael Mann"),
        ("model", f"Heat y Collateral.\n\n[Películas que mostré:\n- Película a, id {A}\n- Película b, id {B}]"),
        ("user", "Contame más de la segunda"),
    ]
    assert result.movie_ids == [B]  # sin buscar de nuevo


def test_history_is_trimmed():
    messages = [Message("usuario" if n % 2 == 0 else "asistente", f"m{n}") for n in range(31)]
    llm = FakeLlm(turn(answer()))
    run(llm, messages=messages)
    assert len(llm.history) == conversation.HISTORY_MAX
    assert llm.history[-1] == ("user", "m30")


def test_the_prompt_and_tools_depend_on_the_user():
    llm = FakeLlm(turn(answer()))
    run(llm, FakeToolbox(user=User("usr_0001")))
    assert "Hay un usuario elegido" in llm.system
    assert [d["name"] for d in llm.declarations][-1] == FINAL
    llm = FakeLlm(turn(answer()))
    run(llm)
    assert "No hay un usuario elegido" in llm.system


def test_a_slow_conversation_is_cut_at_the_deadline(monkeypatch):
    monkeypatch.setattr(conversation, "DEADLINE_S", 0.05)

    class SlowSession(FakeSession):
        async def next(self, *, only=None):
            await asyncio.sleep(1)

    class SlowLlm(FakeLlm):
        def session(self, system, history, declarations):
            return SlowSession([], self)

    with pytest.raises(LlmUnavailable, match="sin respuesta en 0.05 s"):
        run(SlowLlm())
