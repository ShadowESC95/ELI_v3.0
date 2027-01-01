"""Whatever ELI offers, asks or proposes, the user's reply is read against it.

The first version of this only kept an offer when the router had an action for it. An offer
ELI would carry out by writing ("Want me to walk you through it?", a plan followed by "shall I
go ahead with any of these?") left nothing behind, so "yes please" reached the model as two
bare words. Now every reply leaves a record of what it left open: the steps it offered
(actions, and tasks ELI does by writing), the question it ended on, and any detail an action
asked for. "yes", "do 2", "the second one", "the abstract one", "no thanks" and a plain answer
are each read against that record, in code, whatever the conversation is about.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from eli.kernel import request_context as rc
from eli.runtime import agenda as ag
from eli.runtime import pending_proposal as pp

WRITING = ("A vector index stores each piece of text as a list of numbers. "
           "Want me to walk you through how the search actually works, step by step?")
PLAN = ("I can help with the write-up in three ways:\n\n1. Draft an outline for the report.\n2. Write the abstract.\n"
        "3. List the open questions for the discussion section.\n\nWould you like me to go ahead with any of these?")
EITHER = ("There are two ways. Option A re-embeds everything nightly. Option B embeds only what changed. "
          "Which one should I plan around?")
MIXED = ("Yes. Let's proceed directly to the issue at hand.\n\nFirstly, let's verify the exact details of both meetings:\n\n"
         "1. **Review and Prepare**:\n   - Ensure all materials for the presentation are complete.\n2. **Schedule Check**:\n"
         "   - Double-check your calendar to ensure no other meetings conflict with this new time slot.\n3. **Notifications**:\n"
         "   - Set reminders for 4 PM today (5 hours before the presentation) to alert you about the upcoming meeting.\n"
         "   - Consider setting another reminder at 6:00 PM as a final check-in point.\n\nWould you like me to help you set up "
         "these reminders or take any other actions?")


@pytest.fixture()
def proposals(tmp_path, monkeypatch):
    monkeypatch.setattr(pp, "_path", lambda: tmp_path / "pending_proposal.json")
    yield


@pytest.fixture()
def agenda(tmp_path, monkeypatch):
    monkeypatch.setenv("ELI_AGENDA_DB", str(tmp_path / "agenda.sqlite3"))
    monkeypatch.setenv("ELI_CALENDAR_FILE", str(tmp_path / "calendar.ics"))
    monkeypatch.setattr("eli.kernel.state.get_active_user_id", lambda *a, **k: "owner")
    monkeypatch.setattr(ag, "_deliver", lambda item, missed: None)
    yield


def _kinds(text, **kw):
    return [(i["n"], i["kind"], i["command"]) for i in pp.read_reply(text, **kw)["items"]]


def _leave_open(text):
    got = pp.read_reply(text)
    pp.set_pending_proposal("", items=got["items"], question=got["question"], from_reply=True)


def test_an_offer_eli_carries_out_by_writing_is_kept_in_the_users_words():
    assert _kinds(WRITING) == [(None, "task", "walk me through how the search actually works")]
    assert _kinds("That is the short version. Want me to elaborate?") == [(None, "task", "elaborate")]
    assert _kinds("Shall I draft the email to John?") == [(None, "action", "draft the email to John")]
    assert _kinds("I could show you your options?") == [(None, "task", "show me my options")]


def test_a_plan_eli_asks_to_go_ahead_with_is_kept_step_by_step():
    assert _kinds(PLAN) == [(1, "task", "Draft an outline for the report"), (2, "task", "Write the abstract"),
                            (3, "task", "List the open questions for the discussion section")]
    labelled = ("Here is a plan:\n\n1. **Draft the outline**\n2. **Write the abstract**: about 200 words.\n"
                "3. **Check the weather for Friday**\n\nWhich of these should I start with?")
    assert _kinds(labelled) == [(1, "task", "Draft the outline"), (2, "task", "Write the abstract: about 200 words"),
                                (3, "action", "Check the weather for Friday")]


def test_a_step_with_an_action_and_a_step_without_sit_in_the_same_list():
    kinds = [(n, kind) for n, kind, _ in _kinds(MIXED)]
    assert kinds == [(1, "task"), (2, "action"), (3, "action"), (3, "action")]


@pytest.mark.parametrize("reply", [
    "Three facts about Mars:\n1. It has two moons.\n2. Its day is 24.6 hours long.\n3. It is red because of iron oxide.",
    "I can see why that is frustrating. I'll keep that in mind. You want me to be more direct.",
    "Paris is the capital of France.",
    "Good morning. How did the presentation go last night?",
    EITHER,
    "What would you like me to do next?",
])
def test_a_reply_that_offers_nothing_leaves_no_step_behind(reply):
    assert pp.read_reply(reply)["items"] == []


def test_a_list_of_facts_is_not_a_plan_because_an_offer_follows_it():
    facts = ("Three facts about Mars:\n1. It has two moons.\n2. Its day is 24.6 hours long.\n"
             "3. It is red because of iron oxide.\n\nWant me to tell you about Jupiter too?")
    assert _kinds(facts) == [(None, "task", "tell me about Jupiter too")]


def test_a_yes_answers_the_later_of_two_offers():
    """Live: "…open the website instead? … Do you want me to inspect the target, logs, or generated artifact
    instead?" and "yes" opened the website."""
    reply = ("Could not open the app. Do you want me to open its website instead? It failed twice. "
             "Do you want me to check the weather for tomorrow instead?")
    assert [i["action"] for i in pp.read_reply(reply)["items"]] == ["GET_WEATHER"]
    listed = "1. Want me to check the weather?\n2. Want me to list your events?\nWhich should I do?"
    assert {i["n"] for i in pp.read_reply(listed)["items"]} == {1, 2}


def test_the_question_a_reply_ends_on_is_kept_and_a_question_in_passing_is_not():
    assert pp.read_reply(EITHER)["question"] == "Which one should I plan around?"
    assert pp.read_reply("Good morning. How did the presentation go last night?")["question"].startswith("How did")
    assert pp.read_reply("Did it rain? No idea. Anyway, the build passed.")["question"] == ""


def test_something_only_the_users_own_words_may_start_is_never_a_task_for_the_model():
    got = pp.read_reply("The persona is locked. Want me to clear the persona lock?")["items"]
    assert [(i["kind"], i["command"]) for i in got] == [("explicit", "clear the persona lock")]
    assert "clear the persona lock" in pp.own_words_line(["clear the persona lock"])


def test_the_result_of_an_action_offers_only_what_it_asks():
    done = "Reminder set for today at 16:00: Go over my slides. I'll remind you then.\n- Check the news later."
    assert pp.read_reply(done, offers_only=True)["items"] == []
    asked = pp.read_reply(done + " Want me to check the news now?", offers_only=True)["items"]
    assert [i["action"] for i in asked] == ["NEWS_FETCH"]


def test_a_record_with_only_a_question_is_not_an_offer_to_older_callers(proposals):
    pp.set_pending_proposal("", question="Which one should I plan around?", from_reply=True)
    assert pp.get_pending_proposal() is None
    assert pp.get_follow_up()["question"] == "Which one should I plan around?"
    pp.clear_pending_proposal()
    assert pp.get_follow_up() is None


def test_an_offer_spoken_as_what_eli_will_do_if_you_want_is_kept_as_the_request_it_stands_for(proposals):
    """Live: "I’ll have Spotify queue up *The 9th Harbour* again if you want to hear it properly, or we can
    move on" was not kept, so "go for it" reached the model, which wrote "Done. Queueing ..." with nothing
    run. The offer in ELI's voice is kept as the request it stands for, and a yes runs it."""
    from eli.execution.router_enhanced import route
    reply = ("Good call.\n\nI’ll have Spotify queue up *The Long Road* again if you want to hear it properly, "
             "or we can move on to something else. Your call.")
    assert _kinds(reply) == [(None, "action", "queue up The Long Road on Spotify")]
    assert pp.read_reply(reply)["items"][0]["action"] == "PLAY_MEDIA"
    _leave_open(reply)
    got = route("go for it")
    assert got["action"] == "PLAY_MEDIA" and got["meta"]["matched_by"] == "pending_proposal.confirm"
    assert got["args"]["target"] == "spotify" and "long road" in got["args"]["query"].lower()
    assert _kinds("I'll explain the difference if you want.") == [(None, "task", "explain the difference")]


@pytest.mark.parametrize("text", ["yes please", "yes", "ok", "sure", "go ahead", "do it", "sounds good", "that works",
                                  "why not", "go for it", "I said yes already", "YES! DO 1-3", "both", "perfect, do it",
                                  "yes please do that", "i'd like that"])
def test_ways_of_agreeing(text):
    assert pp.is_consent(text)


@pytest.mark.parametrize("text", ["all good thanks", "not now", "no thanks", "thanks", "great weather today",
                                  "yes please dig into the timestamps", "ok but what about the cost", "the second one",
                                  "what's an abstract?"])
def test_things_that_are_not_agreement(text):
    assert not pp.is_consent(text)


@pytest.mark.parametrize("text, good", [("yes, always", True), ("always", True), ("go ahead, and don't ask me again", True),
                                        ("yes please do it from now on", True), ("yes", False), ("go ahead", False),
                                        ("you always say that", False), ("why do you always ask?", False)])
def test_a_yes_for_good_is_told_from_a_yes_for_once(text, good):
    assert pp.says_always(text) is good
    assert pp.is_consent(text) or not good


def test_yes_to_a_writing_offer_is_carried_out_as_that_task(proposals):
    from eli.execution.router_enhanced import route
    _leave_open(WRITING)
    got = route("yes please")
    assert got["action"] == "CHAT" and got["meta"]["matched_by"] == "pending_proposal.confirm"
    assert got["args"]["agreed"]["tasks"] == ["walk me through how the search actually works"]
    assert got["args"]["agreed"]["commands"] == [] and pp.get_follow_up() is None


@pytest.mark.parametrize("reply,tasks", [
    ("yes please", ["Draft an outline for the report", "Write the abstract",
                    "List the open questions for the discussion section"]),
    ("do 2", ["Write the abstract"]),
    ("yes, 1 and 3", ["Draft an outline for the report", "List the open questions for the discussion section"]),
    ("the second one", ["Write the abstract"]),
    ("the abstract one", ["Write the abstract"]),
    ("just the outline", ["Draft an outline for the report"]),
    ("2", ["Write the abstract"]),
])
def test_a_reply_picks_from_the_plan_by_number_or_by_name(proposals, reply, tasks):
    from eli.execution.router_enhanced import route
    _leave_open(PLAN)
    got = route(reply)
    assert got["meta"]["matched_by"] == "pending_proposal.confirm" and got["args"]["agreed"]["tasks"] == tasks


@pytest.mark.parametrize("reply", ["what's an abstract?", "how long would the outline take", "tell me a joke instead",
                                   "the weather"])
def test_a_new_question_or_request_is_not_taken_as_a_pick(proposals, reply):
    from eli.execution.router_enhanced import route
    _leave_open(PLAN)
    assert (route(reply).get("meta") or {}).get("matched_by") != "pending_proposal.confirm"


def test_a_decline_drops_what_was_offered(proposals):
    from eli.execution.router_enhanced import route
    _leave_open(WRITING)
    assert (route("no thanks").get("meta") or {}).get("matched_by") != "pending_proposal.confirm"
    assert pp.get_follow_up() is None
    assert (route("yes please").get("meta") or {}).get("matched_by") != "pending_proposal.confirm"


def test_agreeing_to_a_mixed_list_runs_the_actions_and_writes_the_rest(proposals):
    from eli.execution.router_enhanced import route
    _leave_open(MIXED)
    got = route("YES! DO 1-3")["args"]["agreed"]
    assert got["tasks"] == ["Ensure all materials for the presentation are complete"]
    assert len(got["commands"]) == 3 and got["commands"][0].startswith("Double-check your calendar")
    _leave_open(MIXED)
    only_actions = route("do 2 and 3")
    assert only_actions["action"] == "MULTI_COMMAND" and only_actions["args"]["results_only"] is True


def test_yes_to_an_offer_that_needs_the_users_own_words_is_passed_on_as_that(proposals):
    from eli.execution.router_enhanced import route
    _leave_open("The persona is locked. Want me to clear the persona lock?")
    got = route("yes")["args"]["agreed"]
    assert got["explicit"] == ["clear the persona lock"] and got["tasks"] == [] and got["commands"] == []


def _engine(monkeypatch, reply="Here is the walk-through."):
    from eli.kernel.engine import CognitiveEngine
    seen = SimpleNamespace(messages=[], agreed=[], ran=[])

    def process(message, **kw):
        seen.messages.append(message)
        seen.agreed.append(dict(rc.agreed_task_var.get() or {}))
        if kw.get("stream"):
            return (piece for piece in [reply])
        return {"ok": True, "action": "CHAT", "response": reply, "content": reply}

    def execute(action, args=None, *a, **k):
        seen.ran.append((action, list((args or {}).get("commands") or []), (args or {}).get("results_only")))
        return {"ok": True, "action": action, "response": "On your calendar today:\n- nothing", "content": ""}

    monkeypatch.setattr("eli.kernel.engine.execute_action", execute)
    me = SimpleNamespace(process=process)
    return CognitiveEngine._carry_out_agreed, me, seen


def test_an_agreed_task_runs_as_a_turn_of_its_own_with_the_task_as_its_message(monkeypatch):
    carry, me, seen = _engine(monkeypatch)
    out = carry(me, "yes please", {"tasks": ["walk me through how the search actually works"], "commands": [],
                                   "explicit": [], "offer": "Want me to walk you through it?"})
    assert seen.messages == ["walk me through how the search actually works"] and seen.ran == []
    assert seen.agreed[0]["said"] == "yes please" and seen.agreed[0]["message"] == seen.messages[0]
    assert out["response"] == "Here is the walk-through."
    assert rc.agreed_task_var.get() is None


def test_agreed_actions_run_first_and_their_results_lead_the_reply(monkeypatch):
    carry, me, seen = _engine(monkeypatch, reply="Checklist: slides, notes, clicker.")
    agreed = {"commands": ["check my calendar", "remind me at 4pm"], "tasks": ["Ensure all materials are complete"],
              "explicit": [], "offer": ""}
    out = carry(me, "YES! DO 1-3", agreed)
    assert seen.ran == [("MULTI_COMMAND", ["check my calendar", "remind me at 4pm"], True)]
    assert out["response"] == "On your calendar today:\n- nothing\n\nChecklist: slides, notes, clicker."
    assert seen.agreed[0]["done"] == "On your calendar today:\n- nothing"
    talked = len(seen.messages)
    stream = carry(me, "YES! DO 1-3", agreed, stream=True)
    first = next(stream)
    assert first == "On your calendar today:\n- nothing\n\n" and len(seen.messages) == talked, "shown before the reply is prepared"
    assert "".join(str(p) for p in stream) == "Checklist: slides, notes, clicker."


@pytest.mark.parametrize("runs", [True, False])
def test_commands_run_on_the_owners_word_are_read_against_what_they_were_offered_for(monkeypatch, runs):
    """"I confirm: run the commands" was answered with the commands' output and nothing else, and the owner asked
    "and, so ??" twice for what it meant. A command still waiting for its word ran nothing, and nothing is read."""
    carry, me, seen = _engine(monkeypatch, reply="You hold 412 memories, and 3 were added today.")

    def run(commands, said="", ran=None):
        if not runs:
            return "Not run yet, waiting for you:\n- `sqlite3 notes.db .tables`"
        ran.extend(c["command"] for c in commands)
        return "memories 412"
    monkeypatch.setattr("eli.runtime.shell_followup.run", run)
    agreed = {"shell": [{"command": "sqlite3 notes.db .tables", "asked": "how many memories do you hold?"}],
              "tasks": [], "commands": [], "explicit": [], "offer": ""}
    out = carry(me, "I confirm: run the commands", agreed)
    if runs:
        assert seen.messages == ['Tell me what the output of those commands shows, for what I asked: '
                                 '"how many memories do you hold?"']
        assert seen.agreed[0]["done"] == "memories 412" and "SHELL_EXEC" in seen.agreed[0]["ran"]
        assert out["response"] == "memories 412\n\nYou hold 412 memories, and 3 were added today."
    else:
        assert seen.messages == [] and out["response"].startswith("Not run yet")


def test_yes_to_an_explicit_only_offer_says_what_to_say_and_calls_no_model(monkeypatch):
    carry, me, seen = _engine(monkeypatch)
    out = carry(me, "yes", {"commands": [], "tasks": [], "explicit": ["clear the persona lock"], "offer": ""})
    assert seen.messages == [] and seen.ran == []
    assert out["response"] == 'That one I only do on your own words, not on a yes to mine. Say "clear the persona lock" and I will.'


def test_the_task_turn_is_chat_without_routing_or_resolving_eli_s_words_again(monkeypatch):
    from eli.kernel import engine as E
    monkeypatch.setattr(E, "route_intent", lambda text: pytest.fail("the task was routed again"))
    token = rc.agreed_task_var.set({"said": "yes", "message": "play the outline back to me", "done": ""})
    try:
        got = E.CognitiveEngine._parse_intent(SimpleNamespace(), "play the outline back to me", [])
    finally:
        rc.agreed_task_var.reset(token)
    assert got["action"] == "CHAT" and got["meta"]["matched_by"] == "pending_proposal.task"


def test_the_model_is_told_what_the_message_is_a_reply_to():
    from eli.kernel.stages.prompt_assembly import _follow_up_line
    assert _follow_up_line() == ""
    facts = rc.turn_facts_var.set({"user_input": "Write the abstract"})
    agreed = rc.agreed_task_var.set({"said": "do 2", "message": "Write the abstract", "done": "Reminder set for 16:00."})
    try:
        line = _follow_up_line()
        assert line.startswith('\nAGREED: You offered this in your last message and the user answered "do 2".')
        assert "Do it now, completely" in line and "ALREADY DONE THIS TURN" in line and "Reminder set for 16:00." in line
        printed = "\n".join(f"{n} kite.py" for n in range(400))
        rc.agreed_task_var.get().update(done=printed, ran_lines=["ls"])
        assert "399 kite.py" in _follow_up_line(), "the first 600 characters were all it was given of what it was asked about"
        rc.turn_facts_var.get()["user_input"] = "something else"
        assert _follow_up_line() == ""
    finally:
        rc.agreed_task_var.reset(agreed)
        rc.turn_facts_var.reset(facts)
    facts = rc.turn_facts_var.set({"user_input": "the second one", "answers_question": "Which one should I plan around?"})
    try:
        line = _follow_up_line()
        assert 'ASKING THE USER: "Which one should I plan around?"' in line and "Do not ask the same question again" in line
    finally:
        rc.turn_facts_var.reset(facts)


def test_the_commands_in_a_message_run_and_the_rest_of_it_is_answered(monkeypatch):
    """Live: "see, you can do it! open spotify" was answered by the model alone ("Spotify is opening
    now."), and a complaint ending "open nasa website" stopped the film and opened nothing."""
    from eli.execution.router_enhanced import route
    carry, me, seen = _engine(monkeypatch, reply="Told you it would come back.")
    plan = route("see, you can do it! open spotify")
    assert plan["meta"]["matched_by"] == "message.instructions_and_talk"
    out = carry(me, "see, you can do it! open spotify", plan["args"]["agreed"])
    assert seen.ran == [("MULTI_COMMAND", ["open spotify"], True)]
    assert seen.messages == ["see, you can do it!"] and seen.agreed[0]["rest_of_message"] is True
    assert out["response"] == "On your calendar today:\n- nothing\n\nTold you it would come back."


def test_what_is_done_with_the_writing_gets_the_writing(monkeypatch):
    """"write a letter ... and save it as a pdf" saved the reply before it: the save ran first."""
    from eli.execution.router_enhanced import route
    said, ran = "write a letter to the council and save it as a pdf", []
    for stream in (False, True):
        carry, me, seen = _engine(monkeypatch, reply="# The lamp on Quay Street\n\nIt has been out since Monday.")
        monkeypatch.setattr("eli.kernel.engine.execute_action", lambda action, args=None, *a, **k: ran.append((action, args))
                            or {"ok": True, "response": "Document saved."})
        out = carry(me, said, route(said)["args"]["agreed"], stream=stream)
        text = "".join(str(p) for p in out) if stream else out["response"]
        assert seen.messages == ["write a letter to the council"] and seen.agreed[0]["after"] == ["save it as a pdf"]
        assert ran.pop() == ("DOC_GENERATE", {"format": "pdf", "text": "# The lamp on Quay Street\n\nIt has been out since Monday.\n"})
        assert ran == [] and text.endswith("Document saved.")
    from eli.kernel.stages.prompt_assembly import _follow_up_line
    facts = rc.turn_facts_var.set({"user_input": "write a letter to the council"})
    agreed = rc.agreed_task_var.set(seen.agreed[0])
    try:
        assert "save it as a pdf" in _follow_up_line() and "only the thing asked for" in _follow_up_line()
    finally:
        rc.agreed_task_var.reset(agreed)
        rc.turn_facts_var.reset(facts)


def test_the_model_is_told_the_commands_ran_and_to_claim_nothing_else():
    from eli.kernel.stages.prompt_assembly import _follow_up_line
    facts = rc.turn_facts_var.set({"user_input": "see, you can do it!"})
    agreed = rc.agreed_task_var.set({"said": "see, you can do it! open spotify", "message": "see, you can do it!",
                                     "done": "Opened app: Spotify", "rest_of_message": True})
    try:
        line = _follow_up_line()
        assert "THE USER'S MESSAGE ALSO HELD COMMANDS" in line and "Opened app: Spotify" in line
        assert "Nothing else was carried out this turn" in line and "AGREED" not in line
    finally:
        rc.agreed_task_var.reset(agreed)
        rc.turn_facts_var.reset(facts)


def test_what_the_model_resolves_is_held_to_what_the_sentence_tells_eli_to_do(monkeypatch):
    """The model's guess at an action runs only when the sentence tells ELI to do it."""
    from eli.kernel import engine as E
    monkeypatch.setattr(E, "route_intent", lambda text: {"action": "CHAT", "args": {"message": text}, "confidence": 0.3,
                                                         "meta": {"matched_by": "fallback.chat"}})
    monkeypatch.setattr("eli.cognition.llm_intent.parse_cached",
                        lambda text, context="", like="": {"action": "STOP_MEDIA", "args": {}, "confidence": 0.95,
                                      "meta": {"matched_by": "llm_intent.resolver"}})
    me = E.CognitiveEngine()
    talk = me._parse_intent("why does it stop whenever i open the other one?", [])
    assert talk["action"] == "CHAT"
    told = me._parse_intent("halt the tunes please", [])
    assert told["action"] == "STOP_MEDIA"


def test_every_reply_replaces_what_the_last_one_left_open(proposals):
    from eli.kernel.engine import CognitiveEngine
    me = SimpleNamespace(memory=SimpleNamespace(add_conversation_turn=lambda *a, **k: None), session_id="s", user_id="u",
                         _in_nested_turn=lambda: False)
    token = rc.turn_facts_var.set({"user_input": "x"})
    try:
        CognitiveEngine._store_assistant_turn(me, PLAN)
        assert [i["n"] for i in pp.get_follow_up()["items"]] == [1, 2, 3]
        CognitiveEngine._store_assistant_turn(me, EITHER)
        left = pp.get_follow_up()
        assert left["items"] == [] and left["question"] == "Which one should I plan around?"
        CognitiveEngine._store_assistant_turn(me, "Paris is the capital of France.")
        assert pp.get_follow_up() is None
    finally:
        rc.turn_facts_var.reset(token)


def test_a_reply_that_comes_late_does_not_close_what_a_later_turn_asked(proposals, monkeypatch):
    """"play <title>" asked "Where should I play it: Spotify or YouTube?" while an earlier "play <song> by
    <artist>" was still running. When that one finished, its reply (which offered nothing) closed the
    question, and the answer "spotify" went to chat."""
    import time as _t
    from eli.execution import executor_enhanced as exe
    from eli.execution.effectors import media as em
    from eli.execution.router_enhanced import route
    from eli.kernel.engine import CognitiveEngine
    monkeypatch.setattr(em, "_spotify_running", lambda: True)
    monkeypatch.setattr("eli.runtime.action_outcomes._runs", lambda **k: [])
    me = SimpleNamespace(memory=SimpleNamespace(add_conversation_turn=lambda *a, **k: None), session_id="s", user_id="u",
                         _in_nested_turn=lambda: False)
    now = _t.perf_counter()

    def in_turn(request, began, do):
        token = rc.turn_facts_var.set({"request_id": request, "t0": now - began, "user_input": request})
        try:
            return do()
        finally:
            rc.turn_facts_var.reset(token)

    asked = in_turn("req-later", 5.0, lambda: exe.execute("PLAY_MEDIA", {"query": "puffin lanterns"}))
    assert asked["asks_user"] is True
    in_turn("req-earlier", 30.0, lambda: CognitiveEngine._store_assistant_turn(
        me, "Spotify is playing “Orlo — Crack the Bottle”, not “trouble” by orlo."))
    assert pp.get_follow_up()["awaiting"]["needs"] == "service"
    got = in_turn("req-answer", 1.0, lambda: route("spotify"))
    assert got["action"] == "PLAY_MEDIA" and got["args"].get("target") == "spotify"
    assert got["args"].get("query") == "puffin lanterns"
    in_turn("req-ask", 0.8, lambda: CognitiveEngine._store_assistant_turn(me, EITHER))
    assert pp.get_follow_up()["question"] == "Which one should I plan around?"
    in_turn("req-next", 0.5, lambda: CognitiveEngine._store_assistant_turn(me, "Paris is the capital of France."))
    assert pp.get_follow_up() is None


@pytest.mark.parametrize("text,short", [("the second one", True), ("B", True), ("friday at 3pm", True),
                                        ("what do you mean?", False), ("how long would that take", False), ("", False),
                                        ("well I was thinking we could look at the whole thing again from the start maybe", False)])
def test_what_counts_as_a_short_answer(text, short):
    assert pp.is_short_answer(text) is short


def test_the_answer_to_when_is_it_completes_the_request(agenda, proposals):
    from eli.execution import executor_enhanced as ex
    from eli.execution.router_enhanced import route
    asked = ex.execute("ADD_EVENT", {"text": "add dentist appointment to my calendar"})
    assert not asked["ok"] and asked["response"].startswith("I can add that. When is it?")
    assert pp.get_follow_up()["awaiting"] == {"command": "add dentist appointment to my calendar", "action": "ADD_EVENT",
                                              "needs": "when"}
    got = route("friday at 3pm")
    assert got["action"] == "ADD_EVENT" and got["meta"]["matched_by"] == "pending_proposal.answer"
    added = ex.execute("ADD_EVENT", got["args"])
    assert added["ok"] and added["response"].startswith("Added to your calendar: Dentist appointment, ")
    assert "at 15:00" in added["response"]


def test_a_new_command_after_a_question_is_a_new_command(agenda, proposals):
    from eli.execution import executor_enhanced as ex
    from eli.execution.router_enhanced import route
    ex.execute("ADD_EVENT", {"text": "add dentist appointment to my calendar"})
    assert pp.get_follow_up()["question"] == "When is it?"
    assert route("set a timer for 5 minutes")["action"] == "SET_TIMER"
    assert route("what's on tomorrow")["action"] == "LIST_EVENTS"


def test_the_answer_to_when_should_i_remind_you_sets_the_reminder(agenda, proposals):
    from eli.execution import executor_enhanced as ex
    from eli.execution.router_enhanced import route
    asked = ex.execute("SET_ALARM", {"text": "remind me to call mum"})
    assert asked["response"].startswith("When should I remind you?")
    got = route("in 20 minutes")
    assert got["action"] == "SET_ALARM" and got["meta"]["matched_by"] == "pending_proposal.answer"
    assert ex.execute("SET_ALARM", got["args"])["response"].startswith("Reminder set for ")


@pytest.mark.parametrize("answer", ["the second one", "2", "the check-up", "the check-up one please"])
def test_which_one_is_answered_by_number_or_by_name(agenda, proposals, answer):
    from eli.execution import executor_enhanced as ex
    from eli.execution.router_enhanced import route
    ex.execute("ADD_EVENT", {"text": "add dentist appointment in 3 days at 2:30pm to my calendar"})
    ex.execute("ADD_EVENT", {"text": "add dentist check-up in 10 days at 10am to my calendar"})
    asked = ex.execute("REMOVE_EVENT", {"text": "cancel the dentist"})
    assert asked["error"] == "ambiguous" and len(pp.get_follow_up()["items"]) == 2
    got = route(answer)
    assert got["action"] == "REMOVE_EVENT"
    gone = ex.execute("REMOVE_EVENT", got["args"])
    assert gone["ok"] and gone["response"].startswith("Removed from your calendar: Dentist check-up")
    assert [e["title"] for e in ag.find("dentist", user_id="owner")] == ["Dentist appointment"]


def test_the_answer_to_which_folder_runs_the_request_with_that_folder(proposals, tmp_path, monkeypatch):
    """"Which folder? Give me the path." was never answered: a path was not a detail the follow-up
    knew, and "analyse <folder>" was not the action that asked, so the reply went to chat."""
    from eli.execution import executor_enhanced as ex
    from eli.execution.router_enhanced import route
    from eli.runtime import background_tasks
    monkeypatch.setattr(background_tasks, "work_targets", lambda *a, **k: [])
    papers = tmp_path / "field papers"
    papers.mkdir()
    asked = ex.execute("ANALYZE_PDF_FOLDER", {})
    assert asked["response"] == "Which folder? Give me the path."
    assert pp.get_follow_up()["awaiting"]["needs"] == "path"
    got = route(f"it's in {papers}")
    assert got["action"] == "ANALYZE_PDF_FOLDER" and got["meta"]["matched_by"] == "pending_proposal.answer"
    assert got["args"]["path"] == str(papers)
    assert pp.get_follow_up() is None


def test_the_answer_to_which_candidate_completes_the_request(proposals):
    """"These fix candidates are waiting; which one?" answered "2" went to chat: only a day, a time or a
    place was a detail the follow-up knew."""
    from eli.execution.router_enhanced import route
    pp.set_pending_proposal("", awaiting={"command": "approve candidate {answer}", "action": "APPROVE_CANDIDATE",
                                          "needs": "candidate"}, question="These fix candidates are waiting; which one?")
    got = route("2")
    assert got["action"] == "APPROVE_CANDIDATE" and got["meta"]["matched_by"] == "pending_proposal.answer"
    assert got["args"]["candidate_ids"] == [2]


@pytest.mark.parametrize("reply,is_it", [("~/papers", True), ("/data/scans", True), ("report.pdf", True),
                                         ("my downloads", True), ("the folder is ~/x", True),
                                         ("no thanks", False), ("what do you mean", False), ("play some jazz", False),
                                         ("the blue one", False)])
def test_a_reply_that_is_only_a_path_is_the_detail_asked_for(reply, is_it):
    assert pp.is_the_detail(reply, "path") is is_it


@pytest.mark.parametrize("reply,is_it", [("2", True), ("the second one", True), ("youtube", True),
                                         ("no thanks", False), ("yes", False), ("play some jazz", False),
                                         ("what do you mean", False)])
def test_any_other_detail_is_a_short_answer_that_is_no_yes_no_or_new_request(reply, is_it):
    assert pp.is_the_detail(reply, "candidate") is is_it


@pytest.mark.parametrize("reply,is_it", [("friday at 3pm", True), ("in 20 minutes", True), ("tomorrow", True),
                                         ("at 4", True), ("make it 7.30pm", True), ("next monday at 9", True),
                                         ("set a timer for 5 minutes", False), ("what's on tomorrow", False),
                                         ("play some jazz at 4pm", False), ("no idea", False)])
def test_a_reply_that_is_only_a_day_or_a_time_is_the_detail_asked_for(reply, is_it):
    assert pp.is_the_detail(reply, "when") is is_it


@pytest.mark.parametrize("word", ["Dublin", "Tuesday", "Pizza", "Spotify", "Morgan", "Tomorrow", "Brilliant"])
def test_a_word_on_its_own_is_not_the_users_name(proposals, word):
    from eli.execution.router_enhanced import route
    assert route(word)["action"] != "SET_USER_NAME"
    pp.set_pending_proposal("", question="Which city is the conference in?", from_reply=True)
    assert route(word)["action"] != "SET_USER_NAME"


def test_a_word_on_its_own_is_the_name_when_eli_asked_for_it(proposals):
    from eli.execution.router_enhanced import route
    pp.set_pending_proposal("", question="So, to start with, what should I call you?", from_reply=True)
    got = route("Morgan")
    assert got["action"] == "SET_USER_NAME" and got["args"]["name"] == "Morgan"


@pytest.mark.parametrize("reply", ["B", "2", "tomorrow", "later", "Dublin"])
def test_one_word_after_a_question_is_an_answer_not_a_fragment(proposals, reply):
    from eli.execution.router_enhanced import route
    assert route(reply)["action"] == "NOOP"
    pp.set_pending_proposal("", question="Which one should I plan around?", from_reply=True)
    assert route(reply)["action"] != "NOOP"


@pytest.mark.parametrize("text", ["the pasta needs 20 minutes", "in 20 minutes", "give me twenty minutes"])
def test_a_duration_is_not_a_complaint_about_speed(text):
    from eli.execution.router_enhanced import route
    assert route(text)["action"] != "EXPLAIN_COGNITION_RUNTIME"


def test_a_complaint_about_speed_is_answered_from_the_turn_record():
    """The last-turn rule reads how long the turn took (621087c9); "why did you take 20 minutes?" reaches
    the same explainer through chat (tests/test_name_and_explain_routing.py)."""
    from eli.execution.router_enhanced import route
    assert route("it took you 20 minutes to generate that answer?")["action"] == "ROUTING_FAULT_EXPLAIN"


@pytest.mark.parametrize("text", ["why does it take 20 minutes to boil an egg?", "why did it take 3 hours to fly there?"])
def test_a_question_about_how_long_something_else_takes_is_not_about_the_reply(text):
    from eli.cognition.self_claims import asks_about_own_behaviour
    from eli.execution.router_enhanced import route
    assert route(text)["action"] != "ROUTING_FAULT_EXPLAIN" and not asks_about_own_behaviour(text)


@pytest.mark.parametrize("text", ["help", "help me", "i need help", "help please", "commands", "what can i ask you?",
                                  "show me the commands", "what commands do you have"])
def test_asking_what_eli_can_do_lists_it(text):
    from eli.execution.router_enhanced import route
    assert route(text)["action"] == "HELP"


@pytest.mark.parametrize("text", ["help me with my essay", "help me plan my week", "help me understand compound interest",
                                  "what can i do about my landlord", "command line tips for git",
                                  "help me with the write-up for my index project"])
def test_asking_for_help_with_something_is_a_request_for_that(text):
    from eli.execution.router_enhanced import route
    assert route(text)["action"] != "HELP"


@pytest.mark.parametrize("text", ["what's a vector index?", "what is a knowledge graph", "what is faiss",
                                  "how does memory work in the brain", "how do i improve my memory",
                                  "my memory is terrible, any tips?"])
def test_general_questions_do_not_get_elis_own_internals(text):
    from eli.execution.router_enhanced import route
    assert route(text)["action"] not in ("EXPLAIN_MEMORY_RUNTIME", "PERSONAL_MEMORY_DEEP_EXPLAIN", "MEMORY_STATUS")


@pytest.mark.parametrize("text,action", [
    ("how does your memory work", "EXPLAIN_MEMORY_RUNTIME"), ("explain your memory system", "EXPLAIN_MEMORY_RUNTIME"),
    ("how do you use faiss", "EXPLAIN_MEMORY_RUNTIME"), ("is the vector index healthy", "EXPLAIN_MEMORY_RUNTIME"),
    ("how does the memory system work", "EXPLAIN_MEMORY_RUNTIME"), ("what is in my memory", "PERSONAL_MEMORY_DEEP_EXPLAIN"),
    ("explain my memory internals", "PERSONAL_MEMORY_DEEP_EXPLAIN"),
])
def test_questions_about_elis_memory_still_get_the_report(text, action):
    from eli.execution.router_enhanced import route
    assert route(text)["action"] == action


@pytest.mark.parametrize("disputed", [
    "Thats not right, there must be an error with your memory database",
    "that is not right, your memory tables must be broken",
    "you got that wrong, your memory database must be messed up",
])
def test_disputing_the_last_answer_is_not_a_question_about_the_memory_machinery(disputed):
    """Live: "Thats not right, there must be an error with your memory database" got the memory subsystem's
    internals. It disputes the last answer; it goes to chat, which re-checks."""
    from eli.cognition.correction_patterns import is_answer_correction
    from eli.execution.router_enhanced import route
    assert is_answer_correction(disputed)
    assert route(disputed)["action"] != "EXPLAIN_MEMORY_RUNTIME"
    assert route("how does your memory database work?")["action"] == "EXPLAIN_MEMORY_RUNTIME"
    for not_a_dispute in ("turn right at the lights", "the right answer is four", "that is right"):
        assert not is_answer_correction(not_a_dispute)


@pytest.mark.parametrize("text,place", [("check the weather for tomorrow", None), ("weather for tomorrow", None),
                                        ("what's the weather in Dublin tomorrow", "Dublin"), ("weather in Paris", "Paris"),
                                        ("what's the forecast for this weekend in Bristol", "Bristol"),
                                        ("Is it fine though? What's the weather in Larchmere like?", "Larchmere"),
                                        ("how's the weather in Oakvale looking", "Oakvale"),
                                        ("what's the weather in Brightwater going to be like tomorrow?", "Brightwater"),
                                        ("what is the weather in New Larchmere like at the moment?", "New Larchmere")])
def test_a_day_is_not_a_place_and_asking_about_tomorrow_is_not_a_job_for_tomorrow(text, place):
    from eli.execution.router_enhanced import route
    got = route(text)
    assert got["action"] == "GET_WEATHER" and got["args"]["location"] == place


@pytest.mark.parametrize("text", ["check the weather in York at 7am tomorrow", "get the news at 7am", "open spotify at 8pm"])
def test_a_clock_time_still_makes_it_a_job(text):
    from eli.execution.router_enhanced import route
    assert route(text)["action"] == "SCHEDULE_TASK"


def _weather_net(monkeypatch, calls):
    from datetime import date, timedelta
    from eli.plugins.weather import plugin as wp
    days = [(date.today() + timedelta(days=n)).isoformat() for n in range(14)]

    def fake(url):
        calls.append(url)
        if "geocoding" in url:
            return {"results": [{"name": "Dublin", "admin1": "Leinster", "country_code": "IE",
                                 "latitude": 53.3, "longitude": -6.2}]}
        if "daily=" in url:
            return {"daily": {"time": days, "weather_code": [61] * 14, "temperature_2m_min": [9] * 14,
                              "temperature_2m_max": [15] * 14, "precipitation_probability_max": [70] * 14}}
        return {"current": {"temperature_2m": 12, "apparent_temperature": 10, "relative_humidity_2m": 80,
                            "wind_speed_10m": 14, "weather_code": 3}}
    monkeypatch.setattr(wp, "_get_json", fake)
    monkeypatch.setattr("eli.core.netguard.should_block_network", lambda *a, **k: False)


def test_asked_about_tomorrow_the_answer_is_tomorrows_forecast_not_now(monkeypatch, proposals):
    from eli.execution import executor_enhanced as ex
    calls = []
    _weather_net(monkeypatch, calls)
    now = ex.execute("GET_WEATHER", {"location": "Dublin", "_raw_user_text": "what's the weather in Dublin"})
    assert now["response"].startswith("Weather for Dublin, Leinster, IE: 12°C")
    later = ex.execute("GET_WEATHER", {"location": "Dublin", "_raw_user_text": "what's the weather in Dublin tomorrow"})
    assert later["ok"] and later["response"].startswith("Forecast for Dublin, Leinster, IE, ")
    assert later["response"].endswith(": 9 to 15°C, slight rain, 70% chance of rain.") and any("daily=" in u for u in calls)


def test_the_place_looked_up_is_the_place_and_a_failure_is_not_told_it_is_another_attempt(monkeypatch, proposals):
    """Live: "What's the weather in <town> like?" looked up "<town> like", found nothing, and the reply
    said "This is attempt 2 for the same GET_WEATHER failure. Do you want me to inspect the target, logs,
    or generated artifact ...?" on the first failure (two agents had run the one request)."""
    from eli.execution import executor_enhanced as ex
    from eli.plugins.weather import plugin as wp
    calls = []
    _weather_net(monkeypatch, calls)
    ex.execute("GET_WEATHER", {"location": "Larchmere like", "_raw_user_text": "what's the weather in Larchmere like?"})
    assert "name=Larchmere&" in calls[0]
    monkeypatch.setattr(wp, "_get_json", lambda url: {"results": []})
    for _ in range(2):
        failed = ex.execute("GET_WEATHER", {"location": "Nowhere Fen", "_raw_user_text": "weather in Nowhere Fen"})
        assert not failed["ok"] and "attempt" not in failed["response"] and "Do you want me to" not in failed["response"]


def test_where_is_asked_once_and_the_answer_completes_the_request(monkeypatch, proposals):
    from eli.execution import executor_enhanced as ex
    from eli.execution.router_enhanced import route
    _weather_net(monkeypatch, [])
    token = rc.session_id_var.set("weather-test-session")
    in_conversation = rc.turn_facts_var.set({"conversation": "engine:user:weather-test-session"})
    try:
        asked = ex.execute("GET_WEATHER", {"location": None, "_raw_user_text": "check the weather for tomorrow"})
        assert asked["response"] == "Where? Give me a town or city." and asked["error"] == "missing_place"
        got = route("Dublin")
        assert got["action"] == "GET_WEATHER" and got["args"]["location"] == "Dublin"
        assert got["meta"]["matched_by"] == "pending_proposal.answer"
        assert ex.execute("GET_WEATHER", got["args"])["response"].startswith("Forecast for Dublin, Leinster, IE, ")
        again = ex.execute("GET_WEATHER", {"location": None, "_raw_user_text": "and the weather now"})
        assert again["response"].startswith("Weather for Dublin, Leinster, IE: 12°C")
    finally:
        rc.turn_facts_var.reset(in_conversation)
        rc.session_id_var.reset(token)


@pytest.mark.parametrize("reply,is_it", [("Dublin", True), ("in York", True), ("new york", True), ("it's Bristol", True),
                                         ("no", False), ("never mind", False), ("yes", False), ("what do you mean", False),
                                         ("somewhere near the coast i think maybe", False)])
def test_a_reply_that_is_only_a_place_is_the_detail_asked_for(reply, is_it):
    assert pp.is_the_detail(reply, "place") is is_it


@pytest.mark.parametrize("text", ["start with the outline", "run through it again", "start over", "start by explaining the plan"])
def test_starting_something_is_not_opening_an_app(text):
    from eli.execution.router_enhanced import route
    assert route(text)["action"] != "OPEN_APP"


@pytest.mark.parametrize("text", ["start spotify", "run firefox", "open steam", "launch vlc"])
def test_opening_an_app_still_opens_it(text):
    from eli.execution.router_enhanced import route
    assert route(text)["action"] in ("OPEN_APP", "OPEN_BROWSER", "PLAY_MEDIA", "OPEN_MEDIA_HUB")


@pytest.mark.parametrize("text", ["help me plan a study session for tonight", "write a speech for tomorrow",
                                  "find a recipe for tonight", "i need to study tonight", "make a packing list for tomorrow",
                                  "prepare some questions for my interview tomorrow", "check the weather for tomorrow"])
def test_a_request_about_a_day_is_answered_now_not_queued_for_2am(text):
    from eli.execution.router_enhanced import route
    assert route(text)["action"] != "SCHEDULE_TASK"


@pytest.mark.parametrize("text", ["research quantum computing overnight", "build me a script at 2am",
                                  "get a morning report ready for me tomorrow morning", "run the test suite tonight",
                                  "remind me to research flights tomorrow", "schedule a morning report every morning",
                                  "write the report later tonight", "have the summary ready by tomorrow, research the market"])
def test_a_request_to_do_it_later_is_still_a_job(text):
    from eli.execution.router_enhanced import route
    assert route(text)["action"] in ("SCHEDULE_TASK", "SET_ALARM")


def test_a_scheduled_test_run_is_stored_as_a_command_that_runs_tests():
    from eli.execution.router_enhanced import route
    job = route("run the test suite tonight")
    assert job["action"] == "SCHEDULE_TASK" and job["args"]["request"] == "run the test suite"
    assert route(job["args"]["request"])["action"] == "RUN_TESTS"


def test_the_calendar_can_be_asked_about_a_month(agenda):
    from datetime import datetime
    now = datetime(2026, 10, 5, 9, 5)
    ag.do_add_event({"text": "add dentist check-up on 20 October at 10am to my calendar"}, now=now)
    ag.do_add_event({"text": "add conference on 12 November at 9am to my calendar"}, now=now)
    this = ag.do_list_events({"text": "what's on my calendar this month"}, now=now)["response"]
    assert this.startswith("On your calendar for the rest of this month:") and "check-up" in this and "Conference" not in this
    following = ag.do_list_events({"text": "anything on next month"}, now=now)["response"]
    assert following.startswith("On your calendar next month:") and "Conference" in following and "check-up" not in following


@pytest.mark.parametrize("said,offered", [
    ("help me plan a study session for tonight", False),
    ("i have a meeting this evening", False),
    ("i have a team meeting at 8pm tonight", True),
    ("got a dentist appointment tomorrow at 2.30pm", True),
])
def test_an_event_is_offered_back_only_with_the_time_the_user_gave(agenda, said, offered):
    from datetime import datetime
    assert (ag.mentioned_event([said], now=datetime(2026, 10, 5, 9, 5)) is not None) is offered


def test_a_request_that_names_its_own_event_does_not_borrow_another_events_time(agenda):
    from datetime import datetime
    now = datetime(2026, 10, 5, 9, 5)
    said = "I was sure the ORBIT presentation was at 10am, but it is not until 7.30pm haha"
    assert ag.from_text("add dentist appointment to my calendar", earlier=[said], now=now) is None
    asked = ag.do_add_event({"text": "add dentist appointment to my calendar"}, earlier=[said], now=now)
    assert not asked["ok"] and asked["response"].startswith("I can add that. When is it?")
    same = ag.from_text("add the ORBIT presentation to my calendar", earlier=[said], now=now)
    assert same["title"] == "ORBIT presentation" and datetime.fromtimestamp(same["start_ts"]).strftime("%H:%M") == "19:30"
    it = ag.from_text("add it to my calendar", earlier=[said], now=now)
    assert it["title"] == "ORBIT presentation" and datetime.fromtimestamp(it["start_ts"]).strftime("%H:%M") == "19:30"


@pytest.mark.parametrize("reply,task", [
    ("That is the gist. Let me know if you'd like me to draft the cover letter.", "draft the cover letter"),
    ("If you want, I can walk you through the proof.", "walk me through the proof"),
    ("I can turn this into a checklist if you'd like.", "turn this into a checklist"),
    ("Just say the word and I'll write the summary.", "write the summary"),
    ("Need me to explain the second step?", "explain the second step"),
    ("How about I outline the chapters first?", "outline the chapters first"),
])
def test_an_offer_is_an_offer_however_it_is_phrased(reply, task):
    assert [(i["kind"], i["command"]) for i in pp.read_reply(reply)["items"]] == [("task", task)]


@pytest.mark.parametrize("reply", ["Is there anything else I can help with?", "Can I help with anything else?",
                                   "Want me to help with anything else?", "Let me know if you need anything else.",
                                   "I can see how that would be annoying if you had a deadline."])
def test_a_closing_pleasantry_is_not_something_to_carry_out(reply):
    assert pp.read_reply(reply)["items"] == []


def test_yes_to_an_offer_made_as_a_statement_is_carried_out(proposals):
    from eli.execution.router_enhanced import route
    _leave_open("That is the gist. Let me know if you'd like me to draft the cover letter.")
    got = route("yes please")
    assert got["meta"]["matched_by"] == "pending_proposal.confirm"
    assert got["args"]["agreed"]["tasks"] == ["draft the cover letter"]


@pytest.mark.parametrize("result,asks", [
    ({"ok": False, "response": "Which file do you mean?"}, True),
    ({"ok": False, "response": "No app called 'spotfy'. Did you mean 'spotify'?"}, True),
    ({"ok": False, "awaiting": {"command": "x", "action": "Y"}, "response": "When is it?"}, True),
    ({"ok": False, "response": "The file could not be read."}, False),
    ({"ok": True, "response": "Done. Anything else?"}, False),
    ("Which file?", False),
])
def test_an_action_that_answers_with_a_question_is_asking_not_failing(result, asks):
    from eli.kernel.engine import _asks_the_user
    assert _asks_the_user(result) is asks


def test_an_offer_survives_the_tidying_of_the_stored_reply(proposals):
    from eli.cognition.output_governor import govern_output
    from eli.kernel.engine import CognitiveEngine
    offer = "That is the gist. Let me know if you'd like me to draft the cover letter."
    assert govern_output(offer, is_grounded=False) == offer
    assert govern_output("That is the gist. Let me know if you need anything else!", is_grounded=False) == "That is the gist."
    stored = []
    me = SimpleNamespace(memory=SimpleNamespace(add_conversation_turn=lambda role, text, *a, **k: stored.append(text)),
                         session_id="s", user_id="u", _in_nested_turn=lambda: False)
    token = rc.turn_facts_var.set({"user_input": "x"})
    try:
        CognitiveEngine._store_assistant_turn(me, "Here it is. I'd be happy to turn this into a checklist if you'd like.")
        assert [i["command"] for i in pp.get_follow_up()["items"]] == ["turn this into a checklist"]
        assert stored == ["Here it is."]
    finally:
        rc.turn_facts_var.reset(token)


def test_what_a_reply_says_it_will_do_is_the_offer_when_it_asks_deal(proposals, tmp_path):
    """"I'll draft a patch ... I'll put the code in <path>. Deal?" -- "deal" ran nothing, and the
    next reply said the patch was written."""
    target = tmp_path / "fixes" / "tool_priority.patch"
    from eli.execution.router_enhanced import route
    reply = (f"I will draft a patch for the web agent that searches before it answers. "
             f"I'll put the code in {target}. You review it and run it.\nDeal?")
    pp.set_pending_proposal("", items=pp.read_reply(reply)["items"], question="Deal?", from_reply=True, written=reply)
    got = route("deal")["args"]["agreed"]
    assert got["tasks"] == ["draft a patch for the web agent that searches before it answers"]
    assert got["saves"] == [str(target)]
    assert pp.read_reply("Here is the summary of the film. Sound good?")["items"] == [], "nothing was said it would do"
    assert pp.read_reply("I'll be here if you need me. Okay?")["items"] == [], "being there is not a step"
    assert pp.read_reply("I'll check the calendar for you. Right?")["items"] == [], "a rhetorical tag asks for no go-ahead"


def test_agreeing_to_save_what_eli_wrote_saves_it_as_written(monkeypatch, tmp_path):
    from eli.execution.executor_enhanced import execute

    said = []

    def _create_file(args):
        from pathlib import Path
        p = Path(args["path"])
        if p.exists():
            return {"ok": False, "path": str(p), "response": f"Did not create {p}: a file is already there."}
        ran = execute("CREATE_FILE", args)
        said.append(str(ran.get("response") or ran.get("content") or "").strip())
        return ran

    carry, me, seen = _engine(monkeypatch, reply="Here it is:\n```diff\n- answer()\n+ search(); answer()\n```\nversion number stays.")
    monkeypatch.setattr("eli.kernel.engine.execute_action", lambda action, args=None, *a, **k:
                        _create_file(args) if action == "CREATE_FILE" else execute(action, args))
    target = tmp_path / "fixes" / "tool_priority.patch"
    out = carry(me, "deal", {"tasks": ["draft the patch"], "saves": [str(target)], "commands": [], "explicit": [], "offer": ""})
    assert target.read_text() == "- answer()\n+ search(); answer()\n", "the code block, word for word"
    assert said[-1] and out["response"].endswith(said[-1]), "what CREATE_FILE said is shown"
    again = carry(me, "deal", {"tasks": ["draft the patch"], "saves": [str(target)], "commands": [], "explicit": [], "offer": ""})
    assert again["response"].endswith("a file is already there."), "CREATE_FILE's own refusal, not a sentence of the engine's"

    streamed_to = tmp_path / "fixes" / "streamed.patch"
    streamed = "".join(str(p) for p in carry(me, "deal", {"tasks": ["draft the patch"], "saves": [str(streamed_to)],
                                                           "commands": [], "explicit": [], "offer": ""}, stream=True))
    assert streamed_to.exists() and streamed.endswith(said[-1])

    written_before = tmp_path / "draft.md"
    out = carry(me, "yes", {"tasks": [], "saves": [str(written_before)], "written": "The plan, in three lines.",
                            "commands": [], "explicit": [], "offer": ""})
    assert written_before.read_text() == "The plan, in three lines.\n" and seen.messages.count("draft the patch") == 3


def _as(user, session, fn, *a, **k):
    tokens = [rc.turn_facts_var.set({"request_id": "req-x"})]
    if user is not None:
        tokens.append(rc.user_id_var.set(user))
    if session is not None:
        tokens.append(rc.session_id_var.set(session))
    try:
        return fn(*a, **k)
    finally:
        for var, tok in zip((rc.turn_facts_var, rc.user_id_var, rc.session_id_var), tokens):
            var.reset(tok)


def test_an_offer_is_only_open_in_the_conversation_it_was_made_in():
    """One file for the process: an API caller's 'yes' carried out an offer made on the desktop."""
    _as("member-a", "s1", pp.set_pending_proposal, "set a reminder for the ferry", from_reply=True)
    assert _as("member-b", "s2", pp.get_follow_up) is None
    assert _as("member-b", "s1", pp.get_follow_up) is None
    assert _as(None, None, pp.get_follow_up) is None
    assert _as("member-a", "s1", pp.get_follow_up)["command"] == "set a reminder for the ferry"
    _as("member-a", "s1", pp.clear_pending_proposal)


def test_elis_own_offer_outside_a_turn_does_not_replace_a_conversations():
    _as(None, None, pp.set_pending_proposal, "open the tide table", from_reply=True)
    _as("member-a", "s1", pp.set_pending_proposal, "set a reminder for the ferry", from_reply=True)
    pp.set_pending_proposal("go for a walk while it is dry", summary="a check-in")
    assert _as("member-a", "s1", pp.get_follow_up)["command"] == "set a reminder for the ferry"
    assert _as(None, None, pp.get_follow_up)["command"] == "go for a walk while it is dry", "the newest thing said there"
    _as(None, None, pp.set_pending_proposal, "open the tide table", from_reply=True)
    assert _as(None, None, pp.get_follow_up)["command"] == "open the tide table"
    for who in ((None, None), ("member-a", "s1")):
        _as(*who, pp.clear_pending_proposal)


def test_an_offer_with_no_action_behind_it_is_not_kept():
    """'Do you want me to extract that log now?' was kept as a writing task; 'yes!' then ran a chat
    turn that wrote a pretend tool call."""
    assert pp.read_reply("Do you want me to extract that log now?")["items"] == []
    assert pp.read_reply("If you'd like, I can suggest checking the logs for errors.")["items"] == []
    assert _kinds("Want me to draft the email to the landlord?") == [(None, "action", "draft the email to the landlord")]


def test_a_line_that_describes_is_not_a_step_and_a_rhetorical_close_is_not_a_question():
    reply = ("Here is how the folders are laid out:\n"
             "- `tools/`, `plugins/`, `integrations/`: external interfaces (web search, file system, API calls)\n"
             "- `docs/`: the written guides\n\nOr are we done trying to coax a dead dog here?")
    out = pp.read_reply(reply)
    assert out == {"items": [], "question": ""}
    assert pp.read_reply("That's the plan. Want me to keep that state, or are we done here?")["question"]
    assert pp.read_reply("I've set it. Which day suits you?")["question"] == "Which day suits you?"


def test_a_yes_to_a_goal_proposal_confirms_it(monkeypatch):
    """A goal's proposal waits for the owner's yes (planning.goal_tick.confirm_goal_proposal)."""
    import eli.planning.goal_tick as gt
    from eli.kernel.engine import CognitiveEngine
    confirmed = []
    monkeypatch.setattr(gt, "confirm_goal_proposal",
                        lambda pid, **k: confirmed.append(pid) or {"ok": True, "outcome": "done"}, raising=False)
    pp.offer_goal_proposals([{"proposal_id": "p-1", "title": "tidy the seed catalogue"}])
    eng = CognitiveEngine()
    monkeypatch.setattr(eng, "_say_in_own_words", lambda *a, **k: "")
    out = eng.process("yes please", stream=False)
    assert confirmed == ["p-1"] and out["action"] == "CONFIRM_GOAL_PROPOSAL" and out["ok"] is True
    token = rc.turn_facts_var.set({"request_id": "req-x", "session_id": eng.session_id})
    try:
        assert "tidy the seed catalogue" in out["response"] and pp.get_follow_up() is None
    finally:
        rc.turn_facts_var.reset(token)
    assert eng.process("yes please", stream=False) is not None and confirmed == ["p-1"], "confirmed once"


def test_the_task_turn_knows_what_actually_ran_before_it(monkeypatch):
    carry, me, seen = _engine(monkeypatch)
    carry(me, "yes", {"tasks": ["write it up"], "commands": ["check my calendar"], "explicit": [], "offer": ""})
    assert seen.agreed[0]["ran"] == ["MULTI_COMMAND"]
    carry(me, "yes", {"tasks": ["write it up"], "commands": [], "explicit": [], "offer": ""})
    assert seen.agreed[1]["ran"] == []


@pytest.mark.parametrize("said", ["I'm tired", "I'm hungry.", "i am bored", "I'm home!", "im stressed", "I'm busy"])
def test_how_or_where_the_user_is_is_not_their_name(proposals, said):
    """"I'm tired" set the user's name to "tired", and the stored name rows that disagreed were deleted."""
    from eli.execution.router_enhanced import route
    assert route(said)["action"] != "SET_USER_NAME", said


def test_i_am_with_a_name_still_sets_it_typed_or_asked_for(proposals):
    from eli.execution.router_enhanced import route
    got = route("I'm Alex")
    assert got["action"] == "SET_USER_NAME" and got["args"]["name"] == "Alex"
    assert got["meta"]["declared_by"] == "i_am_word"
    pp.set_pending_proposal("", question="So, to start with, what should I call you?", from_reply=True)
    got = route("i'm alex")
    assert got["action"] == "SET_USER_NAME" and got["args"]["name"].lower() == "alex"
    assert got["meta"]["declared_by"] == "answer_to_name_question"


def test_i_am_with_a_word_the_name_validator_rejects_sets_nothing(proposals):
    """The router read "I'm X" past the one name validator every identity path uses."""
    from eli.execution.router_enhanced import route
    assert route("I'm Unknown")["action"] != "SET_USER_NAME"


@pytest.mark.parametrize("said", ["I'm Tired", "I'm Home", "I'm Back", "I'm Busy", "I'm Bored"])
def test_how_or_where_i_am_typed_with_a_capital_is_not_my_name(proposals, said):
    """'I'm Tired' typed in Title Case passed the name validator: it had no words for how or where
    someone is, so the capital alone made it a name."""
    from eli.execution.router_enhanced import route
    from eli.runtime.identity_validation import normalize_identity_candidate
    assert route(said)["action"] != "SET_USER_NAME"
    assert normalize_identity_candidate(said.split()[-1]) == ""
    for name in ("Joy", "Will", "May", "Sam Early"):
        assert normalize_identity_candidate(name) == name


def test_every_step_eli_numbered_and_asked_about_can_be_picked():
    """"2. check the time" was left out of the offer, so "the second one" picked nothing."""
    from eli.runtime.pending_proposal import actionable_items
    steps = "\n1. set a timer for 25 minutes\n2. check the time\n3. list your notes\n"
    assert [i["action"] for i in actionable_items(f"A few things:{steps}Which one would you like?")] == ["SET_TIMER", "TIME", "LIST_NOTES"]
    assert "TIME" not in [i["action"] for i in actionable_items(f"This morning was:{steps}It was a quiet one.")]
