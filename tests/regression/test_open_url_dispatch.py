import importlib


def test_open_url_helper_accepts_bare_domain(monkeypatch):
    ex = importlib.import_module("eli.execution.effectors.apps_windows")

    opened = {}

    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setattr("shutil.which", lambda name: None)
    monkeypatch.setattr(
        "webbrowser.open",
        lambda url, new=2: opened.setdefault("url", url) or True,
    )

    res = ex._eli_open_url_action("github.com")

    assert res["ok"] is True
    assert res["url"] == "https://github.com"
    assert opened["url"] == "https://github.com"


def test_open_url_helper_blocks_unsafe_schemes():
    ex = importlib.import_module("eli.execution.effectors.apps_windows")

    assert ex._eli_open_url_action("javascript:alert(1)")["ok"] is False
    assert ex._eli_open_url_action("file:///etc/passwd")["ok"] is False
    assert ex._eli_open_url_action("data:text/html,test")["ok"] is False


_TURNS = [
    {"role": "user", "content": "search nasa website"},
    {"role": "assistant", "content": "- *Official site:* https://www.nasa.gov/ (latest news)\n"
                                     "- *Live:* https://www.nasa.gov/nasa-live/ (launches).\n- Mobile: https://www.nasa.gov/?m=0"},
    {"role": "user", "content": "could you open that website in the browser please"},
]
_RESULTS = [
    {"title": "NASA - Wikipedia", "href": "https://en.m.wikipedia.org/wiki/NASA"},
    {"title": "NASA Live - NASA", "href": "https://www.nasa.gov/nasa-live/"},
    {"title": "NASA", "href": "https://www.nasa.gov/"},
]


def _search(results):
    return lambda query, max_results=8: results


def test_that_website_is_the_first_address_of_the_last_turn_that_gave_one():
    from eli.runtime import site_address as sa

    assert sa.referred_to(1, _TURNS) == "https://www.nasa.gov/"
    assert sa.referred_to(2, _TURNS) == "https://www.nasa.gov/nasa-live/"
    assert sa.referred_to(9, _TURNS) == "" and sa.referred_to(1, []) == ""


def test_that_website_after_a_restart_and_a_long_pause_is_the_one_named_before(tmp_path, monkeypatch):
    """"That website" looked back half an hour: named before a restart and a lunch break, it was not found. How far back
    is the talk: once a dozen other things are said, it is out of reach."""
    import time
    from eli.memory.document_index import SAID_LATELY
    from eli.runtime import site_address as sa
    from tests._state_env import said_at, state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    said_at([("user", "the allotment society's page is https://allotments.example.org/plots"),
             ("assistant", "Their plot list is on that page.")], time.time() - 3 * 3600, session_id="the-launch-before")
    assert sa.referred_to() == "https://allotments.example.org/plots"
    said_at([("user", f"the {n}th seed tray needs watering") for n in range(4, 4 + SAID_LATELY)], time.time())
    assert sa.referred_to() == ""


def test_a_named_site_is_found_in_the_conversation_then_on_the_web():
    from eli.runtime import site_address as sa

    assert sa.named("nasa", _TURNS, search=_search([])) == {"url": "https://www.nasa.gov/", "from": "this conversation"}
    assert sa.named("nasa", [], search=_search(_RESULTS)) == {"url": "https://www.nasa.gov/", "from": "a web search"}


def test_an_article_about_a_site_is_not_the_site():
    from eli.runtime import site_address as sa

    results = [{"title": "The New York Times - Wikipedia", "href": "https://en.wikipedia.org/wiki/The_New_York_Times"},
               {"title": "The New York Times - Breaking News, US News", "href": "https://www.nytimes.com/"}]
    assert sa.named("the new york times", [], search=_search(results))["url"] == "https://www.nytimes.com/"
    assert not sa.carries("nasa", "https://en.wikipedia.org/wiki/NASA")
    assert sa.carries("otter ai", "https://otter.ai/home") and sa.carries("bbc", "https://www.bbc.co.uk/news")


def test_no_address_found_is_said_and_nothing_is_opened(monkeypatch):
    from eli.runtime import site_address as sa
    ex = importlib.import_module("eli.execution.effectors.apps_windows")

    opened = []
    monkeypatch.setattr(ex, "_eli_open_url_action", lambda url=None, **kw: opened.append(url) or {"ok": True, "content": "x"})
    monkeypatch.setattr(sa, "named", lambda name, **kw: {"why": "a web search turned up no site of that name"})
    monkeypatch.setattr(sa, "referred_to", lambda which=1, **kw: "")

    res = ex._eli_open_named_site({"site": "zzqx"})
    assert res["ok"] is False and "no address for the zzqx website" in res["content"] and "no site of that name" in res["content"]
    res = ex._eli_open_named_site({"refers_to": "that website", "which": 1})
    assert res["ok"] is False and "No web address has come up" in res["content"]
    assert opened == []


def test_the_address_found_is_opened_and_the_reply_says_where_it_came_from(monkeypatch):
    from eli.runtime import site_address as sa
    ex = importlib.import_module("eli.execution.effectors.apps_windows")

    monkeypatch.setattr(ex, "_eli_open_url_action",
                        lambda url=None, **kw: {"ok": True, "action": "OPEN_URL", "url": url, "content": f"Opened URL: {url}"})
    monkeypatch.setattr(sa, "named", lambda name, **kw: {"url": "https://www.nasa.gov/", "from": "a web search"})

    res = ex._eli_open_named_site({"site": "nasa"})
    assert res["url"] == "https://www.nasa.gov/"
    assert res["content"] == "Opened URL: https://www.nasa.gov/ (the nasa site, from a web search)"


def test_words_to_find_on_a_site_are_searched_for_on_that_site(monkeypatch):
    """"open otters on example.net" opened the site and dropped "otters"."""
    ex = importlib.import_module("eli.execution.effectors.apps_windows")
    opened = []
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setattr("shutil.which", lambda name: None)
    monkeypatch.setattr("webbrowser.open", lambda url, new=2: opened.append(url) or True)
    res = ex._eli_open_url_action("example.net", query="otters")
    assert res["ok"] and "otters+site%3Aexample.net" in opened[-1] and res["content"].startswith("Searched example.net for “otters”")
    ex._eli_open_url_action("https://www.google.com/search?q=funny+cats", query="funny cats")
    assert opened[-1] == "https://www.google.com/search?q=funny+cats", "a search address that carries the words is opened as it is"


def test_the_browsers_search_of_words_on_a_site_is_kept_to_that_site(monkeypatch):
    so = importlib.import_module("eli.execution.effectors.system_open")
    opened = []
    monkeypatch.setattr(so, "open_browser", lambda url, **k: opened.append(url) or {"ok": True, "content": f"Opened {url}"})
    assert so._h_open_browser("OPEN_BROWSER", {"query": "example.net for otters"})["content"].startswith("Searched example.net for “otters”")
    assert "otters+site%3Aexample.net" in opened[-1]
    so._h_open_browser("OPEN_BROWSER", {"query": "tide tables"})
    assert "site%3A" not in opened[-1]


def test_an_address_is_never_glued_to_the_words_around_it():
    from eli.execution.portable_intent_contract import web_open_target
    assert web_open_target("otters on example.net") == ("OPEN_URL", {"url": "https://example.net", "query": "otters"})
    assert web_open_target("github.com page") == ("OPEN_URL", {"url": "https://github.com"})
    assert web_open_target("example.org and look up tide tables") == ("OPEN_URL", {"url": "https://example.org"}), \
        "the instruction after it is read by the chained reading"
    assert (web_open_target("notes.txt") or ("", {}))[1].get("url") != "https://notes.txt"


def test_sentences_with_addresses_route_to_what_they_say():
    from eli.execution.router_enhanced import route
    assert route("go to example.org and look up tide tables")["args"]["commands"] == ["go to example.org", "look up tide tables"]
    assert route("open github.com and gitlab.com")["args"]["urls"] == ["https://github.com", "https://gitlab.com"]
    assert route("open otters on example.net")["args"] == {"url": "https://example.net", "query": "otters"}
    assert route("open notes.txt")["action"] != "OPEN_URL"
