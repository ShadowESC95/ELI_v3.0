from __future__ import annotations

import os

import pytest


def test_hybrid_memory_question_classifies_as_personal_deep_explain():
    from eli.execution.route_contracts import classify_precedence_route

    r = classify_precedence_route(
        "Explain exactly how your memory system works internally — which files, "
        "which DB tables, which functions and what you actually remember about me. "
        "We are not in quick mode."
    )

    assert r is not None
    assert r["action"] == "PERSONAL_MEMORY_DEEP_EXPLAIN"
    assert r["meta"]["task_family"] == "personal_memory"


def test_pure_memory_internals_not_stolen_by_personal_deep_contract():
    from eli.execution.route_contracts import classify_precedence_route

    r = classify_precedence_route(
        "Explain exactly how your memory system works internally — which files, which DB tables, which functions."
    )

    assert r is None


def test_pure_personal_memory_not_stolen_by_hybrid_contract():
    from eli.execution.route_contracts import classify_precedence_route

    r = classify_precedence_route(
        "What do you know about me from memory? Give me everything."
    )

    assert r is None


def test_user_model_provenance_static_vs_dynamic():
    from eli.execution.route_contracts import (
        classify_precedence_route,
        wants_user_model_provenance,
    )

    text = (
        "Is the about me section hardcoded or does your understanding of me evolve?"
    )
    assert wants_user_model_provenance(text)
    r = classify_precedence_route(text)
    assert r is not None
    assert r["action"] == "PERSONAL_MEMORY_DEEP_EXPLAIN"


# ── what kind of thing an action is ──────────────────────────────────────────

def test_the_name_of_an_action_says_whether_it_changes_anything():
    from eli.execution.route_contracts import changes_something

    for name in ("OPEN_APP", "CLOSE_APP", "PLAY_MEDIA", "STOP_MEDIA", "MEDIA_CONTROL", "VOLUME", "SHELL_EXEC",
                 "OPEN_POWER_SETTINGS", "MAXIMISE_WINDOW", "CREATE_FILE", "SET_ALARM", "MEMORY_FORGET"):
        assert changes_something(name), name
    for name in ("NOW_PLAYING", "GET_WEATHER", "LIST_DIR", "READ_FILE", "MEMORY_RECALL", "WEB_SEARCH", "NEWS_FETCH",
                 "SELF_REPORT", "RUNTIME_STATUS", "EXPLAIN_LAST_RESPONSE", "ANALYZE_PDF_FOLDER", "CHAT", "NOOP", "", None):
        assert not changes_something(name), name


def test_the_engine_asks_it_instead_of_keeping_lists_of_its_own():
    """Sets in the engine each held part of this and had drifted (one lacked STOP_MEDIA, another
    CREATE_FILE). Every name the last two held is still one that changes something, and what the
    model is told ran this turn follows the same rule."""
    from types import SimpleNamespace
    from eli.execution.route_contracts import changes_something
    from eli.kernel.stages import fast_actions
    from eli.kernel.stages.prompt_assembly import PromptAssemblyMixin

    for name in ("RUN_CMD", "SHELL_EXEC", "GENERATE_SCRIPT", "GENERATE_PROJECT", "FIX_FILE", "CODE_SOLVE",
                 "CREATE_FOLDER", "DELETE_FILE", "OPEN_APP", "CLOSE_APP", "MINIMIZE_APP", "OPEN_URL", "OPEN_IDE",
                 "OPEN_IN_IDE", "VOLUME", "PLAY_MEDIA", "PAUSE_MEDIA", "NEXT_MEDIA", "SELF_PATCH", "SELF_UPGRADE",
                 "KEYBOARD", "MOUSE_CONTROL"):
        assert changes_something(name), name
    assert not hasattr(fast_actions, "_AUTHORITY_FAILCLOSED_ACTIONS")

    def told(action, content):
        bus = SimpleNamespace(intent_action=action, agent_results=[],
                              action_result={"ok": True, "action": action, "content": content})
        return PromptAssemblyMixin._execution_grounding_block(SimpleNamespace(), bus)

    assert "really ran: CREATE_FILE" in told("CREATE_FILE", "wrote notes.txt")
    assert "really ran: OPEN_APP" in told("OPEN_APP", "opened the editor")
    assert "NO system action executed" in told("RUNTIME_STATUS", "model and context figures")


def test_a_sentence_fits_its_action_when_it_tells_eli_to_do_it():
    from eli.execution.route_contracts import fits

    stop = {"action": "STOP_MEDIA", "args": {}, "meta": {"entities": {"target": "spotify"}}}
    assert fits("stop spotify", stop) and fits("could you stop spotify please", stop)
    assert not fits("you need to stop lying to me about spotify and giving false task updates and reports", stop)
    assert not fits("you did not stop spotify", stop)
    assert not fits("Spotify received that stop signal, paused the track, but left the app window open "
                    "because it was not told to quit", stop)
    assert fits("pause the music for a second while i take this call", {"action": "PAUSE_MEDIA", "args": {}})
    assert fits("purge stale context", {"action": "PERSONA_REFRESH", "args": {}}), "a rule's own phrasing need not name its action"
    # some sentence of the message has to be the instruction
    assert not fits("well done. you did not need to stop spotify though", stop)
    assert fits("well done. stop spotify", stop)
    # a rule may pass the whole message along for the executor to read the details from
    later = "delete background task for 02:00 on Sunday, August 2nd"
    assert fits(later, {"action": "CANCEL_TASK", "args": {"job_id": None, "text": later}})
    play = {"action": "PLAY_MEDIA", "args": {"query": "the long and winding road to nowhere in particular at all"}}
    assert fits("play the long and winding road to nowhere in particular at all", play), "its argument is its own words"
    assert fits("anything at all, however long, about whatever it may be and then some more words",
                {"action": "RUNTIME_STATUS", "args": {}}), "a reading action changes nothing"


def test_a_message_that_asks_to_be_told_something_asks_for_the_reply():
    """"tell me a story" was resolved to GENERATE_DOCUMENT by one model, and a document was written instead of a story
    told. Being told something is the reply: no action that changes something fits it, a reading one still does."""
    from eli.execution.route_contracts import fits

    document = {"action": "GENERATE_DOCUMENT", "args": {"topic": "a story"}}
    for said in ("tell me a story", "can you tell me a story about a lighthouse keeper", "tell us a joke"):
        assert not fits(said, document), said
    assert not fits("tell me how to open the music player", {"action": "OPEN_APP", "args": {"app": "music player"}})
    assert fits("tell me the time", {"action": "GET_TIME", "args": {}})
    assert fits("write a story about a lighthouse keeper", document)
    # told later, when something happens, is a watch or a reminder; beside another instruction it is a part
    assert fits("tell me to stretch at five", {"action": "SET_REMINDER", "args": {"text": "stretch", "time": "17:00"}})
    assert fits("write a story about a lighthouse keeper. tell me when it is done", document)


def test_a_profile_or_an_understanding_of_something_else_is_not_the_users_own():
    """"explain dynamic memory allocation in c" and "the aerodynamic profile of a wing" got the user's own
    profile, explained from memory."""
    from eli.execution.route_contracts import classify_precedence_route, wants_user_model_provenance

    for asked in ("explain dynamic memory allocation in c", "explain the aerodynamic profile of a wing",
                  "what's a good template for a linkedin profile",
                  "how did humans evolve their understanding of fire"):
        assert not wants_user_model_provenance(asked), asked
        assert classify_precedence_route(asked) is None, asked
    assert wants_user_model_provenance("is my profile a static template or does it evolve?")


def test_the_world_question_is_not_the_users_profile_in_the_router_either():
    from eli.execution.router_enhanced import route

    for asked in ("explain dynamic memory allocation in c", "what's a good template for a linkedin profile"):
        assert route(asked)["action"] not in ("PERSONAL_MEMORY_DEEP_EXPLAIN", "USER_IDENTITY_SUMMARY"), asked


def test_who_a_message_names():
    from eli.execution.route_contracts import names_eli

    for said in ("can you fix your code", "why did you fail", "audit router_enhanced",
                 "debug this error: ValueError in eli/core/paths.py", "eli, check the router"):
        assert names_eli(said), said
    # the one asked is not what the message is about
    for said in ("can you fix the errors in this paragraph", "do you know why startups fail",
                 "write a script called sort.py"):
        assert not names_eli(said), said


def test_a_question_about_what_was_done_is_told_from_a_request():
    from eli.execution.route_contracts import asks_what_was_done

    for asked in ("did you inspect any of those files?", "have you read the report yet?",
                  "did you run the tests", "were the tests run?"):
        assert asks_what_was_done(asked), asked
    for told in ("have the summary ready by tomorrow", "examine eli/memory/memory.py for errors",
                 "is there any issues with the files?", "did you inspect it? also examine the gui file"):
        assert not asks_what_was_done(told), told


def test_where_the_name_comes_from_is_asked_of_the_users_own_name():
    from eli.execution.route_contracts import asks_where_the_name_comes_from as asks

    assert asks("how do you know my name") and asks("where is my name stored") and asks("which file is my name in")
    for asked in ("where is the file named report.pdf located", "which file has the username in it",
                  "how do you know the name of that song"):
        assert not asks(asked), asked


def test_every_stage_that_changes_something_is_held_to_the_fit_test():
    """Only six stages were: "you remind me of my brother" set an alarm from the agenda stage."""
    from eli.execution.router_enhanced import route
    assert route("you remind me of my brother")["action"] != "SET_ALARM"
    assert route("remind me to call the dentist at 5")["action"] == "SET_ALARM"


def test_a_final_contract_that_changes_the_action_is_held_to_it_too(monkeypatch):
    """The media contract ran after the fit test and turned a statement into a song request."""
    from eli.execution import router_enhanced as r
    monkeypatch.setattr(r, "_eli_media_contract_post", lambda raw, result: {
        "action": "PLAY_MEDIA", "args": {"query": raw, "target": "spotify"}, "confidence": 0.97,
        "meta": {"matched_by": "media.test_rewrite"}})
    assert r.route("you did not open the folder i asked for")["action"] != "PLAY_MEDIA"
    assert r.route("play golden hour by jvke")["action"] == "PLAY_MEDIA"


def test_who_the_user_is_is_decided_in_one_place_with_the_scope_it_asks_for():
    """'Who am I' was decided by eight copies of the same words in the router, its intent stages and
    the executor, with four different actions: which answered depended on their order. One classifier
    (route_contracts.identity_question) decides it now, scope and all: a bare "and my name?" is a name
    question, the report of what ELI keeps is the report (it was a MEMORY_RECALL the executor turned
    into one), and a request to remake that report is the refresh, not the reading."""
    import inspect
    from eli.execution import executor_enhanced, router_enhanced, route_contracts
    from eli.execution.router_enhanced import route
    from eli.execution.routing.intents import input_agents, self_report
    cases = {
        "who am i": ("USER_IDENTITY_SUMMARY", "identity_only"),
        "and my name?": ("USER_IDENTITY_SUMMARY", "name_only"),
        "And my name.": ("USER_IDENTITY_SUMMARY", "name_only"),
        "what's my name": ("USER_IDENTITY_SUMMARY", "name_only"),
        "do you remember me": ("USER_IDENTITY_SUMMARY", "memory_presence_only"),
        "you don't know me": ("USER_IDENTITY_SUMMARY", "memory_presence_only"),
        "my persona": ("USER_IDENTITY_SUMMARY", "identity_only"),
        "show user info": ("USER_INFO_REPORT", None),
        "dump my profile": ("USER_INFO_REPORT", None),
    }
    for said, (action, scope) in cases.items():
        decided = route_contracts.identity_question(said)
        assert decided and decided["action"] == action, said
        routed = route(said)
        assert routed["action"] == action, (said, routed["action"])
        assert (routed.get("args") or {}).get("identity_scope") == scope, (said, routed.get("args"))
    assert route_contracts.identity_question("what do you know about me") is None, "the personal memory summary's"
    assert route_contracts.identity_question("my name is Sky") is None
    assert route("rebuild profile report")["action"] == "REFRESH_USER_INFO"
    for module in (router_enhanced, self_report, input_agents, executor_enhanced):
        source = inspect.getsource(module)
        for copy in ("identity.user_summary_preempt", "router.user_identity_summary", "memory.identity.preempt",
                     "memory.user_recall\"", "memory.user_recall.chat_handoff", "_prefer_user_info_report",
                     "router.memory_status_to_chat"):
            assert copy not in source, (module.__name__, copy)


# ── what an action can take ───────────────────────────────────────────────────────────────────────

_ONLINE = {"OPEN_BROWSER", "WEB_SEARCH", "WEB_FETCH", "NEWS_FETCH"}


@pytest.mark.parametrize("said", [
    "search {here}", "search {here} for the word licence", "look in {here} for anything about kites", "find every text file in {here}",
    "search my files for the tax return", "search ~/projcts/kite for the word licence",
])
def test_a_place_on_this_machine_is_never_looked_up_on_the_web(said, tmp_path):
    from eli.execution.router_enhanced import route
    assert route(said.format(here=tmp_path))["action"] not in _ONLINE


def test_the_web_is_searched_when_it_is_the_web_that_is_meant(tmp_path):
    from eli.execution.router_enhanced import route
    for said in ("search for my laptop charger", "search for tide times", f"search the web for {tmp_path}"):
        assert route(said)["action"] in _ONLINE, said


def test_a_folder_is_searched_for_words_by_a_command_that_only_reads(tmp_path):
    import shlex
    from eli.execution.router_enhanced import route
    from eli.execution.shell_gate import READS, classify
    for said in (f"search {tmp_path} for the word licence", f"find licence in {tmp_path}"):
        r = route(said)
        assert r["action"] == "SHELL_EXEC" and classify(r["args"]["cmd"])[0] == READS
        words = shlex.split(r["args"]["cmd"], posix=os.name != "nt")
        assert any("licence" in w for w in words) and any(str(tmp_path) in w for w in words)


@pytest.mark.parametrize("said,line", [
    ("also run git -C {here} log --oneline | grep -i fix", "git -C {here} log --oneline | grep -i fix"),
    ("run git -C {here} status", "git -C {here} status"), ("execute df -h", "df -h"), ("please run ls -la", "ls -la"),
])
def test_a_line_for_the_shell_is_not_an_app_or_a_folder(said, line, tmp_path):
    from eli.execution.router_enhanced import route
    r = route(said.format(here=tmp_path))
    assert (r["action"], r["args"].get("cmd")) == ("SHELL_EXEC", line.format(here=tmp_path))


def test_an_app_a_folder_and_a_task_still_go_where_they_did(tmp_path):
    from eli.execution.router_enhanced import route
    for said, action in (("run firefox", "OPEN_APP"), (f"open {tmp_path}", "OPEN_FILE_SYSTEM"), ("run the tests", "RUN_TESTS")):
        assert route(said)["action"] == action, said
    assert route(f"close {tmp_path}")["action"] != "CLOSE_APP", "a folder is not an app"


def test_the_models_own_choice_is_held_to_the_same(tmp_path):
    from eli.execution.route_contracts import cannot_take, has_what_it_needs
    said = f"have a look through {tmp_path}"
    assert cannot_take(said, {"action": "WEB_SEARCH", "args": {"query": str(tmp_path)}})
    assert not has_what_it_needs(said, {"action": "WEB_SEARCH", "args": {"query": str(tmp_path)}})
    assert cannot_take("run git log | grep fix", {"action": "OPEN_FILE_SYSTEM", "args": {"path": "git log | grep fix"}})
    assert not cannot_take("open the notes", {"action": "OPEN_FILE_SYSTEM", "args": {"path": "notes"}})
