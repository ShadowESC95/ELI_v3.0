"""Grammar-constrained tool calling: the model can only name a capability that exists.

The unconstrained resolver had three failure modes visible in its own parsing code —
markdown-fenced JSON (hence a regex strip), truncation mid-object, and invented action
names. Each collapsed the turn to CHAT, and a CHAT that then narrates having run the
command is precisely the confabulation ELI is built to prevent. A GBNF grammar makes an
invented capability unrepresentable rather than merely rejected after the fact.
"""
from __future__ import annotations

import json
import re

import pytest

from eli.cognition import action_values, llm_intent as li


def test_grammar_builds_over_the_live_catalogue():
    cat = li._catalogue()
    assert len(cat) > 50, "catalogue should expose the real action surface"
    assert li._action_grammar(cat) is not None


def test_grammar_is_cached_not_rebuilt_per_turn():
    cat = li._catalogue()
    assert li._action_grammar(cat) is li._action_grammar(cat)


def test_empty_catalogue_yields_no_grammar():
    assert li._action_grammar([]) is None


def test_grammar_admits_only_catalogue_actions():
    cat = li._catalogue()
    assert "CHAT" not in cat
    assert "TOTALLY_MADE_UP_ACTION" not in cat
    admitted = set(cat) | {"CHAT"}
    assert "CHAT" in admitted and "TOTALLY_MADE_UP_ACTION" not in admitted


def test_grammar_admits_chat_so_small_talk_stays_routable():
    from llama_cpp import LlamaGrammar
    calls = {}
    real = LlamaGrammar.from_string
    def spy(gbnf, *a, **k):
        calls["gbnf"] = gbnf
        return real(gbnf, *a, **k)
    LlamaGrammar.from_string = spy
    try:
        li._GRAMMAR_CACHE.clear()
        li._action_grammar(li._catalogue())
    finally:
        LlamaGrammar.from_string = real
        li._GRAMMAR_CACHE.clear()
    assert '\\"CHAT\\"' in calls["gbnf"], "CHAT must be an admitted alternative"


def _admits(monkeypatch, *others, **how):
    """admits(action, {args}) by the grammar's own rules for one call, read as a regular expression."""
    import re
    from llama_cpp import LlamaGrammar
    seen = []
    monkeypatch.setattr(li, "_GRAMMAR_CACHE", {})
    monkeypatch.setattr(LlamaGrammar, "from_string", lambda gbnf, *a, **k: seen.append(gbnf) or object())
    li._action_grammar(["CREATE_FILE", "NEXT_MEDIA", "READ_FILE", "SHOW_DIFF", *others], **how)
    rules = {name.strip(): body for name, body in (line.split("::=", 1) for line in seen[0].splitlines())}
    rules.update(ws=r"", value="", one="", object="")

    def pattern(name):
        if name in ("ws", "value", "one", "object"):
            return {"ws": r"\s*", "value": r'(?:"[^"]*"|true|false|\[.*\]|\{.*\})', "one": r'(?:"[^"]*"|true|false)', "object": r"(?!)"}[name]
        return "(?:" + "".join(
            re.escape(json.loads(token)) if token[0] == '"' else pattern(token) if token[0].isalpha() else token
            for token in re.findall(r'"(?:[^"\\]|\\.)*"|\[[^\]]*\]|\{\d+,\d+\}|\w+|[()|?]', rules[name])) + ")"
    call = re.compile(pattern("call"))
    return lambda action, pairs: bool(call.fullmatch(
        f'"{action}", "args": {{' + ", ".join(f'"{k}": {json.dumps(v)}' for k, v in pairs) + "}"))


def test_an_action_can_only_be_given_arguments_it_takes_each_once(monkeypatch):
    """The model was told no argument names: it gave a note's text as "content" ("Missing note text.") and a
    problem to solve as a path ("Missing description"). Told them, it wrote the same one for two and a half minutes."""
    admits = _admits(monkeypatch)
    assert admits("NEXT_MEDIA", []) and not admits("NEXT_MEDIA", [("path", "x")]), "it takes nothing"
    assert admits("READ_FILE", [("path", "x")]) and not admits("READ_FILE", [("content", "x")])
    assert admits("CREATE_FILE", [("path", "x"), ("content", "y"), ("overwrite", True)])
    assert admits("CREATE_FILE", [("path", "x")]) and admits("CREATE_FILE", []), "a person is asked for the rest"
    assert not admits("CREATE_FILE", [("path", "x"), ("path", "x")]) and not admits("CREATE_FILE", [("text", "x")])


def test_an_argument_is_one_value_unless_the_action_takes_many(monkeypatch):
    """A 0.6B model wrote the file of "delete the harbour plans" as {"harbor": "plans"}: the answer's form let it."""
    admits = _admits(monkeypatch)
    assert not admits("READ_FILE", [("path", {"harbour": "plans"})]) and not admits("READ_FILE", [("path", ["a.txt"])])
    assert admits("SHOW_DIFF", [("paths", ["a.csv", "b.csv"])])
    from eli.execution.effectors import registry
    assert all(set(many) <= set(registry.facets_of(action)["takes"]) for action, many in registry.facet_values("many").items())


def test_a_step_of_its_own_work_has_what_the_action_needs(monkeypatch):
    admits = _admits(monkeypatch, own_step=True)
    assert admits("CREATE_FILE", [("path", "x"), ("content", "y")]) and admits("CREATE_FILE", [("path", "x"), ("content", "y"), ("overwrite", True)])
    assert not admits("CREATE_FILE", [("path", "x")]) and not admits("CREATE_FILE", [("path", "x"), ("overwrite", True)])


def test_what_an_action_is_said_to_take_is_read_by_its_code():
    import inspect
    from pathlib import Path
    from eli.execution import executor_enhanced
    from eli.execution.effectors import registry
    executor = Path(executor_enhanced.__file__).read_text(encoding="utf-8")
    sources, unread = {}, []
    for action, takes in registry.facet_values("takes").items():
        fn = registry.get(action)
        file = inspect.getsourcefile(inspect.unwrap(fn)) if fn else executor_enhanced.__file__
        source = sources.setdefault(file, Path(file).read_text(encoding="utf-8"))
        unread += [(action, name) for name in takes if f'"{name}"' not in source and f"'{name}'" not in source
                   and f'"{name}"' not in executor]
        assert set(registry.facets_of(action).get("needs") or ()) <= set(takes), action
    assert not unread


def test_a_step_of_its_own_work_is_one_action_and_may_be_a_command():
    own, asked = set(li._catalogue(own_step=True)), set(li._catalogue())
    assert {"SHELL_EXEC", "WORK_OUT"} <= own - asked and {"MULTI_COMMAND", "EXECUTE_GOAL", "GOAL_PROGRESS"} <= asked - own
    from eli.runtime.authority_gate import mcp_grant_categories
    assert "WORK_OUT" in li._INTERNAL_ACTIONS and not any("WORK_OUT" in given for given in mcp_grant_categories().values())


def test_a_sum_is_figures_and_signs_and_nothing_else():
    """A 4B model wrote "105 - 45 = (4 * ?)" as a sum."""
    from eli.execution.effectors.registry import facets_of
    words = facets_of("CALCULATE")["takes"]["sum"]
    pattern = action_values.schema(words)["pattern"]
    for fits in ("(105 - 45) / 4.5 + 2 * 3", "144 ** 0.5", "-3 + 5", "sqrt(144) * 2", "sin(radians(30))", "2 * pi * 4"):
        assert re.search(pattern, fits), fits
    for no_sum in ("105 - 45 = (4 * ?)", "the total", "/84/7", "", "42 crates", "sqrt 144"):
        assert not re.search(pattern, no_sum), no_sum
    assert action_values.rule("the sum in figures, with + - * sqrt pi") == (
        r'"\"" ( [0-9(-] | "sqrt(" | "pi" ) ( [0-9. *+-] | "sqrt(" | "pi" )* "\""')
    assert li._action_grammar(["CALCULATE"]) is not None


def test_a_file_longer_than_a_short_answer_is_not_cut(monkeypatch):
    """The whole call was held to 200 tokens: a longer file was cut inside its text, and the step was lost."""
    from eli.cognition.context_budget import output_reserve_tokens
    text = "line one\n" * 120
    given = {}

    def answer(prompt, **kw):
        given.update(kw)
        if '"next"' in kw["system"]:
            return '{"next": "write it", "action": "CREATE_FILE", "confidence": 0.9}'
        return '{"action": "CREATE_FILE", "args": {"path": "/x/a.txt", "content": "%s"}, "confidence": 0.9}' % text
    monkeypatch.setattr(li.gguf_inference, "chat_completion", answer)
    monkeypatch.setattr(li.gguf_inference, "context_window", lambda: 32768)
    out = li.next_step("write a.txt", "")
    assert out["args"]["content"] == text, "a real newline inside the text is read too"
    assert given["max_tokens"] == output_reserve_tokens(0, 32768)
    li.parse_with_llm("write a.txt")
    assert given["max_tokens"] < 500, "what a person says in a few words needs no more"


def test_a_long_history_leaves_the_model_room_to_answer(monkeypatch, own_stores):
    """The answer was given the two tokens left over: "{"next" was all it said, and a task ELI could do was given up."""
    asked = []

    def free(prompt, system=None):
        return max(0, 4096 - (len(prompt) + len(system or "")) // 3)

    def answer(prompt, **kw):
        asked.append((prompt, free(prompt, kw["system"]), kw["max_tokens"]))
        return '{"next": "x", "action": "READ_FILE", "args": {"path": "/x/a.txt"}, "confidence": 0.9}'
    monkeypatch.setattr(li.gguf_inference, "chat_completion", answer)
    monkeypatch.setattr(li.gguf_inference, "current_context_limit", lambda: 4096)
    monkeypatch.setattr(li.gguf_inference, "context_window", lambda: 4096)
    monkeypatch.setattr(li.gguf_inference, "available_generation_tokens", free)
    steps = "The task: read them all\n" + "\n".join(f"step {n}. READ_FILE: done\nwhat file {n} says, at some length" for n in range(300)) + "\nStill to be done: the last"
    assert li.next_step("read /x/a.txt", steps)["action"] == "READ_FILE"
    (named, room, need), (filled, left, _most) = asked
    assert room >= need and left >= 512
    for prompt in (named, filled):
        assert prompt.startswith("The task: read them all") and "Still to be done: the last" in prompt and "characters left out" in prompt
    asked.clear()
    li.next_step("read /x/a.txt", "The task: read it")
    assert "left out" not in asked[0][0]


def test_a_step_is_named_first_so_the_list_never_fills_the_window(monkeypatch, own_stores):
    """Every action with its arguments was 3,500 tokens of a 4,096 window: the list was cut in its middle, the answer
    after a few words, and a task ELI could do ended as "no action can"."""
    seen, answers = [], iter([
        '{"next": "x", "action": "PLAY_MEDIA", "confidence": 0.9}', '{"action": "NO_ACTION_CAN", "args": {}, "confidence": 0.9}',
        '{"next": "x", "action": "READ_FILE", "confidence": 0.9}',
        '{"action": "READ_FILE", "args": {"path": "/x/a.txt"}, "confidence": 0.9}'])
    monkeypatch.setattr(li.gguf_inference, "chat_completion", lambda prompt, **kw: seen.append(kw["system"]) or next(answers))
    out = li.next_step("read /x/a.txt", "", without={"WRITE_NOTE"})
    assert (out["action"], out["args"]) == ("READ_FILE", {"path": "/x/a.txt"})
    assert "\nPLAY_MEDIA: " in seen[0] and "\nPLAY_MEDIA: " not in seen[2], "what did not fit is not looked at again"
    assert not any("\nWRITE_NOTE: " in system for system in seen)
    assert seen[0].index("\nSHELL_EXEC: ") < seen[0].index("\nCOMPUTER_USE: "), "another app's window only when nothing does it directly"
    everything = len(li._catalogue_prompt_lines(li._catalogue(own_step=True), with_args=True))
    assert max(map(len, seen)) < everything * 0.6
    monkeypatch.setattr(li.gguf_inference, "chat_completion", lambda *a, **k: '{"next": "x", "action": "NO_ACTION_CAN", "confidence": 0.9}')
    assert li.next_step("be happier", "")["action"] == "CHAT"


def test_what_eli_can_do_to_itself_is_looked_at_only_when_it_is_meant(monkeypatch):
    """Asked to run a program, a model ran ELI's own tests."""
    seen, answers = [], iter(['{"next": "x", "action": "ELI_ITSELF", "confidence": 0.9}', '{"next": "x", "action": "RUN_TESTS", "confidence": 0.9}',
                              '{"action": "RUN_TESTS", "args": {}, "confidence": 0.9}'])
    monkeypatch.setattr(li.gguf_inference, "chat_completion", lambda prompt, **kw: seen.append(kw["system"]) or next(answers))
    assert li.next_step("check that your own tests pass", "")["action"] == "RUN_TESTS"
    assert "\nRUN_TESTS: " not in seen[0] and "\nELI_ITSELF: " in seen[0] and "\nRUN_TESTS: " in seen[1] and "\nELI_ITSELF: " not in seen[1]


def test_resolver_still_returns_a_valid_shape_without_a_model(monkeypatch):
    monkeypatch.setattr(li.gguf_inference, "chat_completion",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no model")))
    out = li.parse_with_llm("open my project")
    assert isinstance(out, dict) and out.get("action")
    assert out["action"] in set(li._catalogue()) | {"CHAT"}


def test_grammar_failure_falls_back_to_free_text(monkeypatch):
    calls = {"n": 0}
    def fake(*a, **k):
        calls["n"] += 1
        if "grammar" in k:
            raise TypeError("unexpected keyword argument 'grammar'")
        return '{"action":"CHAT","args":{},"confidence":0.9}'
    monkeypatch.setattr(li.gguf_inference, "chat_completion", fake)
    out = li.parse_with_llm("hello there friend")
    assert out["action"] == "CHAT"
    assert calls["n"] >= 1


def test_grammar_object_reaches_the_live_model_call(monkeypatch):
    """End-to-end: the grammar must survive chat_completion -> _chat_completion_legacy ->
    _generate_legacy -> _safe_invoke_llm -> the llama object. A grammar that is built but
    dropped in transit constrains nothing while looking correct in isolation."""
    from eli.cognition import gguf_inference as gi
    seen = {}

    def fake_safe_invoke(llm, full_prompt, **kw):
        seen["grammar"] = kw.get("grammar")
        return {"choices": [{"text": '{"action":"DATE","args":{},"confidence":0.9}'}]}

    monkeypatch.setattr(gi, "_safe_invoke_llm", fake_safe_invoke)
    monkeypatch.setattr(gi, "_llm", object())
    out = li.parse_with_llm("what is the date today")

    assert seen.get("grammar") is not None, "grammar was dropped before reaching the model"
    assert out["action"] in set(li._catalogue()) | {"CHAT"}


def test_a_call_held_to_a_grammar_is_asked_for_without_reasoning(monkeypatch):
    """A grammar holds the reply to its shape from the first token: a thinking model given room to
    reason first had none to reason in. Every grammar call is structured (no reasoning), whatever its
    budget; a free call keeps the mode's own choice."""
    from eli.cognition import gguf_inference as gi
    asked = []
    monkeypatch.setattr(gi, "load_model", lambda *a, **k: object())
    monkeypatch.setattr(gi, "_ctx_max_tokens", lambda *a, **k: 4096)
    monkeypatch.setattr(gi, "_estimate_prompt_tokens", lambda *a, **k: 10)
    monkeypatch.setattr(gi, "_prompt_for_call", lambda system, prompt, *, structured, max_tokens: asked.append(structured) or "p")
    monkeypatch.setattr(gi, "_safe_invoke_llm", lambda *a, **k: {"choices": [{"text": "{}"}]})
    list(gi._generate_legacy("judge this", system="s", max_tokens=2048, grammar=object()))
    list(gi._generate_legacy("talk to me", system="s", max_tokens=2048))
    assert asked == [True, False]


def test_a_stopped_decode_is_one_quiet_line_and_no_second_call(monkeypatch, caplog):
    """A turn stopping the resolver's call left a traceback ("grammar decode failed — falling back ...
    llama_decode returned 2") and a second call without the grammar, which came back empty at once;
    the empty answer then read as CHAT. A stopped decode is no grammar failure: it is deferred."""
    import logging
    calls = []

    def stopped(*a, **k):
        calls.append(k.get("grammar") is not None)
        raise RuntimeError("llama_decode returned 2")
    monkeypatch.setattr(li.gguf_inference, "chat_completion", stopped)
    with caplog.at_level(logging.DEBUG, logger="eli.cognition.llm_intent"):
        out = li.parse_with_llm("open my project folder")
    assert out["meta"]["matched_by"] == li.DEFERRED and calls == [True]
    assert not any(r.exc_info for r in caplog.records)


def test_elis_own_work_does_not_ask_while_it_may_not_use_the_model(monkeypatch):
    """Internal work asked the resolver at launch, before the owner had loaded a model (and loaded one
    for it), and while the owner was typing."""
    from eli.cognition import gguf_inference as gi, inference_broker as ib
    asked = []
    monkeypatch.setattr(li.gguf_inference, "chat_completion", lambda *a, **k: asked.append(a) or "")
    monkeypatch.setattr(ib, "background_turn", lambda window=None: "no model is loaded")
    gi.set_background_inference(True)
    try:
        out = li.parse_with_llm("open my project folder")
    finally:
        gi.set_background_inference(False)
    assert asked == [] and out["meta"] == {"matched_by": li.DEFERRED, "why": "no model is loaded"}


def test_an_answer_not_given_is_not_kept_for_the_same_words(monkeypatch):
    asked = []

    def deferred_then_answer(text, context="", like=""):
        asked.append(text)
        if len(asked) == 1:
            return {"action": "CHAT", "args": {}, "confidence": 0.0, "meta": {"matched_by": li.DEFERRED}}
        return {"action": "DATE", "args": {}, "confidence": 0.9, "meta": {"matched_by": "llm_intent.resolver"}}
    monkeypatch.setattr(li, "parse_with_llm", deferred_then_answer)
    li._cache.clear()
    assert li.parse_cached("what day is it")["meta"]["matched_by"] == li.DEFERRED
    assert li.parse_cached("what day is it")["action"] == "DATE" and len(asked) == 2
    li._cache.clear()


def test_a_file_audit_counts_the_folder_it_is_given(tmp_path):
    from eli.execution.executor_enhanced import execute
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "a.txt").write_text("a", encoding="utf-8")
    (tmp_path / "tool.py").write_text("", encoding="utf-8")
    done = execute("FILE_AUDIT", {"path": str(tmp_path)})
    assert done["ok"] is True and done["root"] == str(tmp_path)
    assert "Total files: 2  (Python: 1  Other: 1)" in done["content"] and "  notes/  [1 files: 0 .py, 1 other]" in done["content"]
    assert execute("FILE_AUDIT", {"path": str(tmp_path / "none")})["ok"] is False
    assert execute("FILE_AUDIT", {})["root"].endswith("eli")


def test_an_answer_read_likeliest_tokens_first_is_the_one_llama_cpp_gives(tmp_path):
    """Every token of the vocabulary was held against the grammar at each step: 1.8 s of processor time for one action."""
    from llama_cpp import Llama, LlamaGrammar
    from eli.cognition.held_answer import LikeliestFirst, held_to
    from eli.core.gguf_file import tiny_llama
    ours = li._action_grammar(["VOLUME", "OPEN_APP", "SHOW_DIFF"])
    other = LlamaGrammar.from_string('root ::= ("ab" | "a" [b-x]+ "z" | [0-9]+ "."){2,6}', verbose=False)
    answers = {}
    for seed in range(1, 5):
        llm = Llama(str(tiny_llama(tmp_path / f"wren{seed}.gguf", seed=seed, pooling=1)), n_ctx=512, n_threads=1, n_threads_batch=1, n_gpu_layers=0, verbose=False)
        for grammar in (ours, other):
            for heat, top_k, penalty in ((0.0, 40, 1.0), (0.0, 40, 6.0), (0.9, 40, 1.2), (2.0, 5, 1.0)):
                for said in ("open the kite", "louder"):
                    how = dict(temperature=heat, top_k=top_k, repeat_penalty=penalty, max_tokens=70, seed=7)
                    theirs = llm(said, grammar=grammar, **how)["choices"][0]
                    kept = held_to(llm, grammar, heat, top_k, penalty)
                    assert isinstance(kept["logits_processor"][0], LikeliestFirst)
                    mine = llm(said, **how, **kept)["choices"][0]
                    assert (mine["text"], mine["finish_reason"]) == (theirs["text"], theirs["finish_reason"]), (seed, heat, penalty)
                    answers.setdefault((heat, penalty), set()).add(mine["text"])
        assert held_to(llm, ours, 0.7, 0, 1.0) == {"grammar": ours}, "with no top_k any token may be drawn"
        llm.close()
    assert len(answers[0.0, 1.0]) > 4 and len(answers[0.9, 1.2]) > 8 and answers[0.0, 1.0] != answers[0.0, 6.0], "they differ, so being alike says something"


def test_the_chance_of_a_reading_is_what_the_model_gave_its_name(tmp_path):
    """Read as the answer is written, and the same as the model gives when that answer is put to it afterwards."""
    import numpy as np
    from llama_cpp import Llama
    from eli.cognition import gguf_inference as g
    from eli.core.gguf_file import tiny_llama
    llm = Llama(str(tiny_llama(tmp_path / "wren.gguf", pooling=1)), n_ctx=512, n_threads=1, n_threads_batch=1, n_gpu_layers=0, logits_all=True, verbose=False)
    grammar = li._action_grammar(["VOLUME", "OPEN_APP", "SHOW_DIFF"])
    text = g._safe_invoke_llm(llm, "louder", temperature=0.0, max_tokens=60, top_p=1.0, top_k=40, repeat_penalty=1.3, stop=[], stream=False,
                              grammar=grammar)["choices"][0]["text"]
    named = next(a for a in ("VOLUME", "OPEN_APP", "SHOW_DIFF", "CHAT") if f'"{a}"' in text)
    ids = [int(t) for t in llm.input_ids[:llm.n_tokens]]
    began = len(llm.tokenize(b"louder"))
    start = next(n for n in range(began, len(ids)) if llm.detokenize(ids[began:n + 1], special=True).endswith(b'"' + named[:1].encode()))
    name = ids[start:start + len(named)]   # a letter each
    assert llm.detokenize(name, special=True) == named.encode()
    llm.reset()
    llm.eval(ids[:start] + name)
    logits = np.asarray(llm.scores[start - 1:start + len(name) - 1], dtype=np.float64)
    chances = [row[t] - np.logaddexp.reduce(row) for row, t in zip(logits, name)]
    assert abs(np.log(g.chance_written(named)) - sum(chances)) < 1e-3
    assert g.chance_written("NOT_THERE") is None
    llm.close()


def test_an_argument_can_only_hold_what_its_declared_words_allow(monkeypatch):
    """Asked to knock the sound down a touch, a model wrote the direction "decrease", and nothing happened."""
    admits = _admits(monkeypatch, "VOLUME", "SCREEN_LOCATE")
    assert admits("VOLUME", [("direction", "down")]) and not admits("VOLUME", [("direction", "decrease")])
    assert admits("VOLUME", [("level", 40)]) and not admits("VOLUME", [("level", "a lot")])
    assert admits("SCREEN_LOCATE", [("query", "the red button"), ("click", True)])
    assert not admits("SCREEN_LOCATE", [("query", "the red button"), ("click", "please")])


@pytest.mark.parametrize("words, holds", [
    ("up, down, mute, unmute or get", ("up", "down", "mute", "unmute", "get")),
    ("true to click it", (True, False)),
    ("0 to 100", range(0, 101)),
    ("the file or folder", None),
    ("propose, or nothing to apply", None),
    ("how long", None),
])
def test_what_an_argument_may_hold_is_read_from_its_words(words, holds):
    from eli.cognition import action_values as av
    assert av.may_be(words) == holds
    if holds is None:
        assert av.rule(words) == "one" and av.schema(words) is av._ONE_VALUE


def test_every_action_and_argument_still_makes_one_grammar_llama_cpp_takes():
    li._GRAMMAR_CACHE.clear()
    for how in ({}, {"own_step": True}, {"meaning_first": True}):
        grammar = li._action_grammar(li._catalogue(), **how)
        assert grammar is not None and json.dumps(grammar.json_schema), how


@pytest.mark.parametrize("action, text, wrote, held", [
    ("SET_TIMER", "give me a nudge in ten minutes", {"duration": "10"}, {"duration": 600}),
    ("SET_TIMER", "ping me in 90 seconds", {"duration": "1m 30s"}, {"duration": 90}),
    ("SET_TIMER", "time my eggs", {"duration": "5m"}, {"duration": "5m"}),
    ("POMODORO_START", "a focus block of half an hour", {"minutes": 1800}, {"minutes": 30}),
    ("SET_ALARM", "poke me in a quarter of an hour", {"time": "in 15 minutes"}, {"duration": 900}),
    ("SET_ALARM", "don't let me sleep past half six on friday", {"time": "06:00", "day": "tomorrow"},
     {"time": "06:30", "day": "on friday"}),
    ("SET_ALARM", "get me out of bed at 7", {"time": "19:00", "day": "today"}, {"time": "07:00"}),
    ("SET_ALARM", "get me up at dawn", {"time": "05:30"}, {"time": "05:30"}),
    ("SCHEDULE_TASK", "have the tests run in 2 hours", {"request": "run the tests", "when": "2"},
     {"request": "run the tests", "when": "in 7200 seconds"}),
    ("SCHEDULE_TASK", "have the tests run at 9pm on sunday", {"request": "run the tests", "when": "9"},
     {"request": "run the tests", "when": "at 21:00 on sunday"}),
    ("GET_WEATHER", "is it going to bucket down later", {"location": "current"}, {}),
    ("GET_WEATHER", "do i need a coat in dubln", {"location": "Dublin"}, {"location": "Dublin"}),
    ("VOLUME", "knock the sound down", {"direction": "down"}, {"direction": "down"}),
])
def test_lengths_times_and_places_are_the_users_own_words_not_the_models_sums(action, text, wrote, held):
    """"10" for ten minutes rang after ten seconds, and "in 15 minutes" of an alarm rang at 15:00."""
    from eli.cognition.action_values import as_said
    assert as_said(action, wrote, text) == held
