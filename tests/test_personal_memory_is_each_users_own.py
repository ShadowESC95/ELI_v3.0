"""What ELI tells a person of themselves is theirs: the owner's facts, name and id never reach anyone else."""
from __future__ import annotations

import pytest


@pytest.fixture()
def two_users(tmp_path, monkeypatch):
    """The owner and an API member, each with a fact, a preference and a turn, written the way ELI writes them."""
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ELI_API_USERS_FILE", str(tmp_path / "api_users.json"))
    from eli.kernel import request_context as rc, state
    from eli.memory.memory import get_memory
    from eli.runtime import api_users
    from eli.runtime.profile_extractor import _insert_user_pattern, ensure_profile_tables
    assert api_users.add_user("api-user-b", role="member")["ok"]
    state.set_user_name("Rowan")
    mem = get_memory()
    ensure_profile_tables(mem.db_path)

    def write(fact, drink, said):
        mem.store_memory(fact)
        con = mem._get_connection()
        try:
            _insert_user_pattern(con.cursor(), "preference.drink", drink, provenance="user_explicit")
            con.commit()
        finally:
            con.close()
        mem.add_conversation_turn("user", said, session_id="s", user_id=rc.user_id_var.get() or None)

    write("My favourite colour is green.", "User prefers oolong tea", "my name is Rowan")
    token = rc.user_id_var.set("api-user-b")
    try:
        write("My favourite colour is amber.", "User prefers rooibos tea", "my name is Tamsin")
    finally:
        rc.user_id_var.reset(token)

    def asked_by(uid):
        return rc.user_id_var.set(uid)
    return asked_by, rc.user_id_var


def test_another_user_is_not_shown_the_owners_facts_or_messages(two_users):
    from eli.runtime.personal_memory_clean_response import build_clean_personal_memory_response
    asked_by, var = two_users
    token = asked_by("api-user-b")
    try:
        clean = build_clean_personal_memory_response("what do you know about me in depth")
    finally:
        var.reset(token)
    assert "green" not in clean and "oolong" not in clean and "Rowan" not in clean, clean
    assert "amber" in clean and "rooibos" in clean, clean


def test_the_owner_still_sees_their_own(two_users):
    from eli.runtime.personal_memory_clean_response import build_clean_personal_memory_response
    clean = build_clean_personal_memory_response("what do you know about me")
    assert "green" in clean and "oolong" in clean and "Rowan" in clean, clean
    assert "amber" not in clean and "rooibos" not in clean, clean


def test_the_routing_explanation_reads_the_askers_turns_only(two_users):
    from eli.runtime.routing_explanation import _recent_user_inputs
    asked_by, var = two_users
    token = asked_by("api-user-b")
    try:
        assert _recent_user_inputs() == ["my name is Tamsin"]
    finally:
        var.reset(token)
    assert _recent_user_inputs() == ["my name is Rowan"]


def test_the_owners_tone_is_learned_from_the_owners_turns_only(two_users):
    from eli.cognition.tone_analyzer import _fetch_recent_user_turns
    from eli.memory.memory import get_memory
    assert _fetch_recent_user_turns(get_memory()) == ["my name is Rowan"]


def test_a_table_that_keeps_no_owner_is_the_owners_alone(two_users):
    from eli.memory.policy import rows_of
    asked_by, var = two_users
    assert rows_of(["id", "text"]) == ("1=1", ())
    token = asked_by("api-user-b")
    try:
        assert rows_of(["id", "text"]) is None
        assert rows_of(["id", "user_id"]) == ("1=1 AND user_id = ?", ("api-user-b",))
    finally:
        var.reset(token)


def test_a_member_asking_who_they_are_is_told_of_themselves(tmp_path, monkeypatch):
    """Who-am-I gave the install owner's user ID to whoever asked, and counted every user's memories as theirs."""
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ELI_API_USERS_FILE", str(tmp_path / "api_users.json"))
    from eli.execution.executor_enhanced import execute
    from eli.kernel import request_context as rc, state
    from eli.memory.memory import get_memory
    from eli.runtime import api_users
    assert api_users.add_user("member-7", role="member")["ok"]
    owner = state.get_active_user_id()
    get_memory().store_memory("my bike is red")
    ask = {"identity_scope": "memory_presence_only"}
    token = rc.user_id_var.set("member-7")
    try:
        said = execute("USER_IDENTITY_SUMMARY", ask)["content"]
    finally:
        rc.user_id_var.reset(token)
    assert "No: I hold nothing of yours yet." in said and "Active user ID: member-7" in said, said
    assert owner not in said
    said = execute("USER_IDENTITY_SUMMARY", ask)["content"]
    assert "I hold 1 memory" in said and f"Active user ID: {owner}" in said, said


def test_the_name_is_shown_as_it_is_kept(monkeypatch):
    """str.title() turned "McKenna van der Berg" into "Mckenna Van Der Berg"."""
    from eli.runtime import personal_memory_clean_response as clean
    monkeypatch.setattr(clean, "_collect_facts", lambda *a, **k: (["Drinks oolong tea"], {}))
    monkeypatch.setattr("eli.kernel.state.get_user_name", lambda user_id=None: "McKenna van der Berg")
    assert "name is McKenna van der Berg " in clean.build_clean_personal_memory_response("what do you know about me")


def test_a_caller_who_is_no_member_is_the_owner(two_users):
    """With no per-user tokens the API's caller is the owner: its "anon" label hid the owner's own facts from them."""
    from eli.runtime.personal_memory_clean_response import build_clean_personal_memory_response
    asked_by, var = two_users
    token = asked_by("anon")
    try:
        clean = build_clean_personal_memory_response("what do you know about me")
    finally:
        var.reset(token)
    assert "green" in clean and "Rowan" in clean and "amber" not in clean, clean


def test_a_member_asking_what_was_processed_lately_is_shown_only_their_own(tmp_path, monkeypatch):
    """The recent-processing answer listed the owner's memories, observations and turns to whoever asked."""
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ELI_API_USERS_FILE", str(tmp_path / "api_users.json"))
    from eli.execution.executor_enhanced import execute
    from eli.kernel import request_context as rc
    from eli.memory.memory import get_memory
    from eli.runtime import api_users
    assert api_users.add_user("member-7", role="member")["ok"]
    mem = get_memory()
    mem.store_memory("The allotment gate code changed to the one on the shed door.", source="user")
    mem.add_observation(category="behavior_pattern", observation="Waters the beans before work.", source="habit_detector")
    mem.log_learning_event("turn", input_text="Where is the gate code kept?", output_text="On the shed door.")
    ask = {"memory_scope": "recent_processing", "question": "What have you been processing lately?"}
    token = rc.user_id_var.set("member-7")
    try:
        said = execute("MEMORY_STATUS", ask)["content"]
    finally:
        rc.user_id_var.reset(token)
    for owners in ("gate code", "beans", "shed door"):
        assert owners not in said, said
    said = execute("MEMORY_STATUS", ask)["content"]
    for owners in ("gate code changed", "Waters the beans", "On the shed door"):
        assert owners in said, said


def test_a_member_asking_how_much_is_remembered_is_told_their_own_counts(tmp_path, monkeypatch):
    """The memory counts were the whole install's: a member was told how many memories, turns and conversations
    the owner had, and how many vectors theirs were among."""
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ELI_API_USERS_FILE", str(tmp_path / "api_users.json"))
    from eli.execution.executor_enhanced import execute
    from eli.kernel import request_context as rc
    from eli.memory import memory_truth
    from eli.memory.memory import get_memory
    from eli.memory.vector_store import _dump_meta
    from eli.runtime import api_users
    assert api_users.add_user("member-7", role="member")["ok"]
    mem = get_memory()
    mem.store_memory("The allotment gate code changed to the one on the shed door.", source="user")
    mem.store_memory("The greenhouse thermometer reads two degrees low.", source="user")
    mem.add_conversation_turn("user", "Morning, is the frost gone?", session_id="owner-morning")
    mem.add_conversation_turn("user", "And the wind?", session_id="owner-noon")
    token = rc.user_id_var.set("member-7")
    try:
        mem.store_memory("The bike lock combination is written inside the shed.", source="user")
        mem.add_conversation_turn("user", "Evening, where did I leave the pump?", session_id="member-evening", user_id="member-7")
        meta = memory_truth.store_paths()["meta"]
        assert meta.resolve().is_relative_to(tmp_path.resolve()), meta
        meta.parent.mkdir(parents=True, exist_ok=True)
        _dump_meta(str(meta), [{"text": t, "memory_id": n, "user_id": who} for n, (t, who) in enumerate(
            (("gate code", ""), ("thermometer", ""), ("bike lock", "member-7")), 1)])
        _path, mine = memory_truth.memory_counts()
        status = execute("MEMORY_STATUS", {})["report"]
    finally:
        rc.user_id_var.reset(token)
    _path, everyone = memory_truth.memory_counts()
    assert (status["status"]["memory_entries"], status["status"]["conversation_turns"]) == (1, 1), status["status"]
    assert status["schema"]["user_db"]["memories"] == 1 and status["health"] == {}
    owners = execute("MEMORY_STATUS", {})["report"]
    assert owners["status"]["memory_entries"] == 3 and owners["health"], "the owner reads the whole store"
    assert (mine["long_term_memory_rows"], mine["memory_fts_rows"]) == (1, 1), mine
    assert (mine["conversation_turns"], mine["conversation_records"]) == (1, 1), mine
    assert mine["learning_replay_rows"] == 0, "learning replay keeps no owner: none of it is a member's"
    assert mine["faiss_vector_entries"] == 1, mine
    assert (everyone["long_term_memory_rows"], everyone["conversation_turns"], everyone["conversation_records"]) == (3, 3, 3)


def test_a_member_asking_what_the_memory_holds_is_shown_only_their_own(tmp_path, monkeypatch):
    """The memory inventory sampled the newest memories, observations and messages of everyone: a member asking
    what ELI's memory contains was read the owner's."""
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ELI_API_USERS_FILE", str(tmp_path / "api_users.json"))
    from eli.execution.executor_enhanced import execute
    from eli.kernel import request_context as rc
    from eli.memory.memory import get_memory
    from eli.runtime import api_users
    assert api_users.add_user("member-7", role="member")["ok"]
    mem = get_memory()
    mem.store_memory("The allotment gate code changed to the one on the shed door.", source="user")
    mem.add_conversation_turn("user", "The frost has gone from the bean rows.", session_id="owner-morning")
    ask = {"memory_scope": "contents", "question": "What does your memory contain?"}
    token = rc.user_id_var.set("member-7")
    try:
        mem.store_memory("The bike lock combination is written inside the shed.", source="user")
        mem.add_conversation_turn("user", "The pump went back in the garage.", session_id="member-evening",
                                  user_id="member-7")
        said = execute("MEMORY_STATUS", ask)["content"]
    finally:
        rc.user_id_var.reset(token)
    assert "bike lock combination" in said and "pump went back" in said, said
    assert "gate code" not in said and "frost has gone" not in said, said
    said = execute("MEMORY_STATUS", ask)["content"]
    assert "gate code" in said and "frost has gone" in said, said
    assert "bike lock" not in said and "pump went back" not in said, said


def test_a_members_morning_report_holds_only_their_own_day(tmp_path, monkeypatch):
    """The report counted every user's app launches and repeated actions, and listed the files ELI made for anyone;
    the same launches also became the owner's habits."""
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ELI_API_USERS_FILE", str(tmp_path / "api_users.json"))
    monkeypatch.setenv("ELI_OFFLINE", "1")
    from eli.execution import executor_enhanced as EX
    from eli.kernel import request_context as rc
    from eli.memory.memory import get_memory
    from eli.runtime import api_users
    assert api_users.add_user("member-7", role="member")["ok"]

    def as_(who, then):
        token = rc.user_id_var.set(who)
        try:
            return then()
        finally:
            rc.user_id_var.reset(token)

    for who, app, made in (("", "inkscape", "seed_rota.md"), ("member-7", "kstars", "telescope_log.md")):
        def day(app=app, made=made):
            for _ in range(2):
                get_memory().log_habit_event("app_launch", {"app": app})
            EX._action_post_dispatch("CREATE_FILE", {"path": made}, {"ok": True, "path": str(tmp_path / made)})
        as_(who, day)

    member = as_("member-7", lambda: EX.execute("MORNING_REPORT", {})["content"])
    owner = EX.execute("MORNING_REPORT", {})["content"]
    assert "kstars" in member and "telescope_log.md" in member, member
    assert "inkscape" not in member and "seed_rota.md" not in member, member
    assert "inkscape" in owner and "seed_rota.md" in owner, owner
    assert "kstars" not in owner and "telescope_log.md" not in owner, owner
    assert [e["details"]["app"] for e in get_memory().get_habit_events(event_type="app_launch")] == ["inkscape"] * 2


def test_a_member_asking_when_they_first_wrote_is_not_told_the_owners_time(tmp_path, monkeypatch):
    """"When was my first message?" read every user's turns, so a member who had written nothing got the owner's."""
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ELI_API_USERS_FILE", str(tmp_path / "api_users.json"))
    from eli.execution.executor_enhanced import execute
    from eli.kernel import request_context as rc
    from eli.memory.memory import get_memory
    from eli.runtime import api_users
    assert api_users.add_user("member-7", role="member")["ok"]
    get_memory().add_conversation_turn("user", "Remind me to sow the broad beans on Sunday.")

    def ask():
        token = rc.user_id_var.set("member-7")
        try:
            return execute("MESSAGE_TIME_QUERY", {"which": "first"})["content"]
        finally:
            rc.user_id_var.reset(token)

    assert ask().startswith("I have no record of a message from you"), ask()
    assert execute("MESSAGE_TIME_QUERY", {"which": "first"})["content"].startswith("Your first message was at ")
    get_memory().add_conversation_turn("user", "Which night is the meteor shower?", user_id="member-7")
    assert ask().startswith("Your first message was at "), ask()
