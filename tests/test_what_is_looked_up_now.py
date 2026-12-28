"""The time, the date, the weather and the news are read from what a message asks, not from the words in it (routing/lookups.py)."""
import pytest

from eli.execution.router_enhanced import route


def _asked(said):
    out = route(said)
    kept = {k: v for k, v in (out.get("args") or {}).items() if v and k in ("location", "topic", "query", "commands")}
    return out["action"], kept


@pytest.mark.parametrize("said,action,args", [
    ("i need to know what the bloody time is, and which day it is?!", "TIME", {}),
    ("ok what time is it", "TIME", {}),
    ("you're wrong, what time is it really?", "TIME", {}),
    ("what year is it", "DATE", {}),
    ("what day of the week is it", "DATE", {}),
    ("and the weather?", "GET_WEATHER", {}),
    ("what is the weather this afternoon in Cork", "GET_WEATHER", {"location": "Cork"}),
    ("will i need a coat in Oslo tomorrow", "GET_WEATHER", {"location": "Oslo"}),
    ("how cold is it in Oslo", "GET_WEATHER", {"location": "Oslo"}),
    ("what's going on with the weather today?", "GET_WEATHER", {}),
    ("what is the weather and should I take a coat?", "GET_WEATHER", {}),
    ("show me physics news", "NEWS_FETCH", {"topic": "physics"}),
    ("find news about volcanoes", "NEWS_FETCH", {"topic": "volcanoes"}),
    ("search the news for solar storms", "NEWS_FETCH", {"query": "solar storms"}),
    ("great, any news?", "NEWS_FETCH", {}),
    ("what's happening in the world", "NEWS_FETCH", {}),
])
def test_what_is_asked_is_looked_up(said, action, args):
    assert _asked(said) == (action, args)


@pytest.mark.parametrize("said", [
    "i know what time it is", "i need time", "what is the best time to plant tomatoes", "what a day", "date night",
    "how do you know it's raining", "rain sounds for sleeping", "great weather today", "the weather was lovely yesterday",
    "Coastal regatta 'grand race' postponed after storm warnings", "i need a coat for the wedding",
    "Here is the news.", "Let me check the news for you.", "i have good news", "no news is good news", "what's new with you",
    "did you hear the news", "write a story about a lighthouse keeper. tell me when it is done"])
def test_words_about_them_look_nothing_up(said):
    assert route(said)["action"] not in ("TIME", "DATE", "GET_WEATHER", "NEWS_FETCH")


@pytest.mark.parametrize("said,commands", [
    ("open spotify and tell me the weather in Cork", ["open spotify", "tell me the weather in Cork"]),
    ("what's the weather in Cork and set a timer for 5 minutes", ["what's the weather in Cork", "set a timer for 5 minutes"]),
    ("what's the time, what's the weather in Cork and play some jazz",
     ["what's the time", "what's the weather in Cork", "play some jazz"]),
    ("can you open spotify and tell me the time?", ["can you open spotify", "tell me the time?"])])
def test_a_lookup_beside_a_command_leaves_neither_out(said, commands):
    """Each got the weather or the time alone, and the other half was dropped without a word."""
    assert _asked(said) == ("MULTI_COMMAND", {"commands": commands})


def test_a_lookup_for_later_is_scheduled():
    assert route("get me the news every morning at 8")["action"] == "SCHEDULE_TASK"


@pytest.fixture
def net_on(monkeypatch):
    monkeypatch.setenv("ELI_OFFLINE", "0")


@pytest.fixture
def net_off(monkeypatch):
    monkeypatch.setenv("ELI_OFFLINE", "1")


@pytest.mark.parametrize("said,query", [
    ("google the opening hours of the science museum", "opening hours of the science museum"),
    ("look the tide tables up", "tide tables"),
    ("do another web search for kites", "kites"),
    ("Do a web search on kites and ELI", "kites and ELI"),
    ("find me a good pub in Cork", "good pub in Cork"),
    ("find out what time the shop closes", "what time the shop closes"),
    ("read up on kites online", "kites"),
    ("wanna do a web search and get some reviews of the harbour hotel", "reviews of the harbour hotel"),
    ("search the web and tell me who won the match", "who won the match"),
    ("do a web search and find me a cheap hotel in Cork", "cheap hotel in Cork"),
])
def test_a_search_is_answered_here_with_the_net_on(net_on, said, query):
    assert _asked(said) == ("WEB_SEARCH", {"query": query})


def test_with_the_net_off_a_search_opens_in_the_browser_unless_the_web_was_named(net_off):
    assert _asked("find cheap flights to rome") == ("OPEN_BROWSER", {"query": "cheap flights to rome"})
    assert _asked("search the web for kites") == ("WEB_SEARCH", {"query": "kites"})


@pytest.mark.parametrize("said", ["find the largest log", "find my keys", "look for my glasses", "find the first thing", "look up at the sky",
                                  "find licence in", "Google Chrome", "find out why you are slow", "you have access to the web, do a search"])
def test_what_is_here_or_names_nothing_is_not_searched_for_on_the_web(net_on, said):
    """"find" and ten letters opened a browser: "find the largest log" searched the web for it."""
    assert route(said)["action"] not in ("WEB_SEARCH", "OPEN_BROWSER")


@pytest.mark.parametrize("said,query", [
    ("when is the new dune movie out", "when is the new dune movie out"),
    ("is the second season out yet", "is the second season out yet"),
    ("who won the match last night", "who won the match last night"),
    ("how much is a pint in Oslo", "how much is a pint in Oslo"),
    ("what the hell are you talking about when is the new dune movie out", "when is the new dune movie out"),
])
def test_what_changes_from_week_to_week_is_looked_up_when_the_net_is_on(net_on, said, query):
    assert _asked(said) == ("WEB_SEARCH", {"query": query})


@pytest.mark.parametrize("said", ["when is my meeting out", "how much is it", "how much is 5 times 3", "who won",
                                  "how do you know the album comes out soon if you don't know the release date"])
def test_what_no_search_can_answer_is_not_searched_for(net_on, said):
    assert route(said)["action"] != "WEB_SEARCH"


def test_what_changes_is_talked_about_with_the_net_off(net_off):
    assert route("who won the match last night")["action"] == "CHAT"


@pytest.mark.parametrize("said,runs", [
    ("find ~ -name '*.txt'", True), ("grep foo bar.txt", True), ("ls -la", True), ("uptime", True),
    ("grep is a useful tool for this", False), ("find it hard to sleep", False), ("free the birds", False)])
def test_a_line_typed_for_the_shell_is_run_as_typed(net_off, said, runs):
    out = route(said)
    assert (out["action"] == "SHELL_EXEC") is runs and (not runs or out["args"]["cmd"] == said)
