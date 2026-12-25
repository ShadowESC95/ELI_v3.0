"""Behaviour lock: two bugs seen live in a real session.

#2  A command typed early ("pause spotify") was captured as the user's NAME, so
    every self-report greeted them as "You're pause spotify."
#3  "Can you explain what you meant by 'the context window was full of noise'?"
    routed to the raw EXPLAIN_COGNITION_RUNTIME data dump (paths, line numbers,
    every DB table) — the user's "that is not what i asked". The trigger fired on
    a bare 'context window' match inside quoted prose.
"""

import pytest

from eli.runtime.identity_validation import normalize_identity_candidate as _norm
from eli.execution.router_enhanced import route


@pytest.mark.parametrize("command", [
    "pause spotify", "open chrome", "play music", "turn off the lights",
    "set a timer", "mute the volume", "skip track", "search the web",
])
def test_command_phrases_are_not_valid_names(command):
    assert _norm(command) == "", f"{command!r} was accepted as a name"


@pytest.mark.parametrize("name", [
    "Alex", "Alex Harlow", "Mark", "Mary Jane", "Bill", "O'Brien",
])
def test_real_names_still_accepted(name):
    assert _norm(name) == name


def test_single_word_overlap_with_a_verb_is_left_alone():
    """The command guard only fires on the verb+object SHAPE, not lone words."""
    assert _norm("Sky") == "Sky"


def test_set_user_name_rejects_a_command(executor_name_store):
    """End to end: the persistence chokepoint refuses to store a command."""
    from eli.kernel import state
    ex, named = executor_name_store
    assert state.set_user_name("pause spotify") == "" and named() == ""


@pytest.fixture()
def executor_name_store(tmp_path, monkeypatch):
    """The executor's SET_USER_NAME against a sandboxed profile, memory and settings."""
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ELI_API_USERS_FILE", str(tmp_path / "api_users.json"))
    from eli.execution import executor_enhanced as ex
    from eli.kernel import state
    return ex, lambda: state.get_user_name("")


def _name_claims():
    """(value, status) of each claim naming the turn's user, the oldest first."""
    from eli.memory import claims
    from eli.memory.memory import get_memory
    from eli.memory.policy import owner_key
    conn = get_memory()._get_connection()
    try:
        return [(c["value"], c["status"]) for c in claims.history(conn, "identity.name",
                                                                    subject=claims.user_subject(owner_key()))]
    finally:
        conn.close()


@pytest.mark.parametrize("name", ["Will", "May", "Can Ozturk"])
def test_a_name_that_is_also_a_word_is_still_a_name(executor_name_store, name):
    ex, named = executor_name_store
    out = ex.set_user_name(name)
    assert out["ok"] is True and named() == name


def test_the_executor_leaves_a_names_letters_to_the_shared_validator(executor_name_store, monkeypatch):
    import eli.runtime.identity_validation as iv
    ex, named = executor_name_store
    monkeypatch.setattr(iv, "normalize_identity_candidate", lambda value, **k: str(value).strip())
    assert ex.set_user_name("Zoë")["ok"] is True and named() == "Zoë"
    monkeypatch.setattr(iv, "normalize_identity_candidate", lambda value, **k: "")
    assert ex.set_user_name("pause spotify")["ok"] is False


def test_a_name_from_one_word_asks_before_replacing_the_stored_one(executor_name_store):
    """"I'm Sam" read as a name overwrote the stored one and cleared every name row unasked: one word
    after "I'm" is no declaration. ELI asks; the yes says "my name is Sam", which sets it."""
    from eli.execution.effectors.memory_ops import _h_set_user_name
    from eli.runtime.pending_proposal import get_pending_proposal
    from eli.runtime.profile_extractor import write_patterns_from_turn
    ex, named = executor_name_store
    write_patterns_from_turn("my name is Robin")
    assert ex.set_user_name("Robin", declared_by="my_name_is")["ok"] is True
    out = _h_set_user_name("SET_USER_NAME", {"name": "Sam", "declared_by": "i_am_word"})
    assert out["changed"] is False and out["user_name"] == "Robin" and out["explain_in_words"] is True
    assert named() == "Robin" and "my name is Sam" in str(get_pending_proposal())
    assert _name_claims() == [("User's name is Robin.", "current")], "nothing cleared unasked"
    out = _h_set_user_name("SET_USER_NAME", {"name": "Robin", "declared_by": "i_am_word"})
    assert out.get("changed") is not False and named() == "Robin"
    _h_set_user_name("SET_USER_NAME", {"name": "Sam", "declared_by": "my_name_is"})
    assert named() == "Sam" and _name_claims() == [("User's name is Robin.", "superseded")]


def test_how_eli_knows_your_name_is_read_from_its_stores(executor_name_store):
    """It was a stub: a list of kinds of place a name could be, read from nothing."""
    from eli.kernel.state import profile_path
    from eli.runtime.profile_extractor import write_patterns_from_turn
    ex, named = executor_name_store
    write_patterns_from_turn("my name is Rowan")
    ex.set_user_name("Rowan", declared_by="my_name_is")
    said = ex.execute("NAME_SOURCE_AUDIT", {})["content"]
    assert "The name I hold for you: Rowan." in said and str(profile_path()) in said, said
    assert "User's name is Rowan." in said and "you said so" in said, said


def test_a_name_set_anywhere_ends_the_claims_of_the_name_it_replaced(executor_name_store):
    """Set from the settings window, the profile changed and the claims still named the person by the old name."""
    from eli.kernel import state
    from eli.runtime.profile_extractor import write_patterns_from_turn
    ex, named = executor_name_store
    write_patterns_from_turn("my name is Rowan")
    state.set_user_name("Rowan")
    state.set_user_name("Rowan")
    assert _name_claims() == [("User's name is Rowan.", "current")], "saving the same name clears nothing"
    state.set_user_name("Sam")
    assert named() == "Sam" and _name_claims() == [("User's name is Rowan.", "superseded")]
    said = ex.execute("NAME_SOURCE_AUDIT", {})["content"]
    old = next(line for line in said.splitlines() if "User's name is Rowan." in line)
    assert "The name I hold for you: Sam." in said and " to " in old, said


def test_a_shorter_name_inside_the_old_one_still_replaces_it(executor_name_store):
    """The name rows kept were those the new name was a part of, so Samantha stayed after the name became Sam."""
    from eli.kernel import state
    from eli.runtime.profile_extractor import write_patterns_from_turn
    from eli.cognition.stance_store import revisions_for
    from eli.memory.memory import get_memory
    write_patterns_from_turn("my name is Samantha")
    state.set_user_name("Sam")
    assert _name_claims() == [("User's name is Samantha.", "superseded")]
    conn = get_memory()._get_connection()
    try:
        assert [(r["old"], r["new"]) for r in revisions_for(conn.cursor(), "identity.name")] == [
            ("User's name is Samantha.", "Sam")], "what was taken out is on record"
    finally:
        conn.close()


def test_the_name_route_tells_the_executor_how_it_was_said():
    from eli.execution.router_enhanced import route
    got = route("I'm Alex")
    assert got["args"] == {"name": "Alex", "declared_by": "i_am_word"}


def test_asking_who_i_am_never_stores_a_name(executor_name_store):
    from eli.memory.memory import get_memory
    ex, named = executor_name_store
    con = get_memory()._get_connection()
    try:
        con.execute("INSERT INTO user_patterns (pattern_type, pattern_data, ts) "
                    "VALUES ('identity.name', 'Their dog is called Rex.', 1.0)")
        con.commit()
    finally:
        con.close()
    text = ex.execute("USER_IDENTITY_SUMMARY", {"identity_scope": "name_only"})["content"]
    assert named() == "" and "Rex" not in text
    assert "No confirmed name is stored for the active user." in text


@pytest.mark.parametrize("text", [
    'can you explain "the context window was full of noise"?',
    "what do you mean the context window was full of noise?",
    "you said the context window was noisy — explain that",
    "So what improved, calibration wise? Can you explain what you meant?",
])
def test_explaining_a_prior_claim_does_not_dump_runtime(text):
    action = str(route(text).get("action"))
    assert action != "EXPLAIN_COGNITION_RUNTIME", f"{text!r} dumped the runtime map"


_GROUNDED_DIAGNOSTICS = {"EXPLAIN_COGNITION_RUNTIME", "GPU_STATUS", "RUNTIME_STATUS"}


@pytest.mark.parametrize("text", [
    "what is my context window size?",
    "show me the current inference runtime",
    "what are my gpu layers set to?",
])
def test_real_diagnostics_still_route_to_a_grounded_report(text):
    assert str(route(text).get("action")) in _GROUNDED_DIAGNOSTICS


def test_a_slow_reply_is_answered_from_the_turn_record():
    """Now "why did you take 20 minutes?" is answered from the turn record of that reply
    (the engine's last-turn explainer, reached through chat), not by a runtime report."""
    from eli.cognition.self_claims import asks_about_own_behaviour
    text = "why did you take 20 minutes to respond?"
    assert str(route(text).get("action")) == "CHAT"
    assert asks_about_own_behaviour(text)


@pytest.mark.parametrize("asked", ["where is the file named report.pdf located", "which file has the username in it",
                                   "how do you know the name of that song"])
def test_a_name_that_is_not_the_users_is_not_the_name_source_audit(asked):
    """"named", "username" and "the name of that song" got the audit of where ELI keeps the user's name."""
    assert route(asked)["action"] != "NAME_SOURCE_AUDIT"


@pytest.mark.parametrize("asked", ["how do you know my name", "where is my name stored", "which file is my name in"])
def test_where_the_users_name_comes_from_is_still_the_audit(asked):
    assert route(asked)["action"] == "NAME_SOURCE_AUDIT"


def test_a_members_new_name_clears_only_their_own_name_rows(executor_name_store):
    """The purge of name rows that no longer match ran over every user's rows, so an API member
    naming themself deleted the owner's name."""
    from eli.kernel import request_context as rc, state
    from eli.runtime import api_users
    from eli.runtime.profile_extractor import write_patterns_from_turn
    assert api_users.add_user("member-b", role="member")["ok"]
    write_patterns_from_turn("my name is Rowan")
    token = rc.user_id_var.set("member-b")
    try:
        write_patterns_from_turn("my name is Kit")
        state.set_user_name("Jules")
        assert _name_claims() == [("User's name is Kit.", "superseded")]
    finally:
        rc.user_id_var.reset(token)
    assert _name_claims() == [("User's name is Rowan.", "current")]


def test_a_name_is_kept_once_in_the_callers_profile_and_status_reads_it_there(executor_name_store, monkeypatch):
    """The executor's state file kept a copy of the owner's name, which status read for every caller
    (a member asking was told the owner's). A name is written to the caller's own profile alone, and
    status reads that."""
    from eli.core.runtime_settings import load_settings_from_disk
    from eli.kernel import request_context as rc
    from eli.runtime import api_users
    ex, named = executor_name_store
    assert api_users.add_user("member-b", role="member")["ok"]
    monkeypatch.setattr(ex, "_ollama_ps", lambda: {})
    token = rc.user_id_var.set("member-b")
    try:
        assert ex.set_user_name("Jules")["ok"] is True and named() == "Jules"
        assert ex.get_status()["user_name"] == "Jules"
    finally:
        rc.user_id_var.reset(token)
    assert ex.set_user_name("Rowan")["ok"] is True and named() == "Rowan"
    assert ex.get_status()["user_name"] == "Rowan"
    assert not load_settings_from_disk().get("user_name"), "no copy beside the profile"


def test_asking_whether_eli_knows_you_is_answered_from_what_it_holds():
    from eli.execution import executor_enhanced as ex
    from eli.memory import get_memory
    from eli.core.paths import user_db_path
    said = ex.execute("USER_IDENTITY_SUMMARY", {"identity_scope": "memory_presence_only"})["content"]
    assert said.startswith("No: I hold nothing of yours yet.")
    get_memory(db_path=user_db_path()).store_conversation("talk", "user", "the spare key is under the blue pot")
    said = ex.execute("USER_IDENTITY_SUMMARY", {"identity_scope": "memory_presence_only"})["content"]
    assert said.startswith("Yes: I hold 0 memories and 1 conversation turn of yours.")


def test_a_name_given_before_anything_is_stored_is_saved(executor_name_store):
    """A first run asks the name before ELI's memory is made: saving it opened a store that was not there, and failed."""
    from eli.core.paths import user_db_path
    ex, named = executor_name_store
    assert not user_db_path().exists()
    assert ex.set_user_name("Rowan")["ok"] is True and named() == "Rowan"
