def test_recent_updates_routes_to_grounded_self_report():
    from eli.execution.router_enhanced import route

    r = route("Tell me about yourself, eli. What updates and checks have been performed as of late?")

    assert r["action"] == "SELF_REPORT"
    assert r["args"]["self_report_scope"] == "recent_updates"
    assert r["meta"]["grounded_required"] is True
    assert r["meta"]["forbid_chat_fallback"] is True


def test_recent_updates_executor_surface_is_grounded():
    from eli.execution.executor_enhanced import execute

    out = execute(
        "SELF_REPORT",
        {
            "question": "Tell me about yourself, eli. What updates and checks have been performed as of late?",
            "self_report_scope": "recent_updates",
        },
    )

    txt = out["content"]

    assert out["evidence_source"] == "self_report_recent_updates_git_runtime"
    assert "Grounded ELI self-report / recent update evidence:" in txt
    assert "Recent Git updates:" in txt
    assert "Runtime snapshot:" in txt

    assert "Grounding rule:" not in txt
    assert "must not claim it happened" in out["report"]["policy"]["grounding_rule"]

    forbidden = [
        "Spotify once",
        "3 rewired",
        "usual nutty self",
        "digital hoarder",
    ]
    import re
    non_git = "\n".join(l for l in txt.splitlines() if not re.match(r"\s*- [0-9a-f]{7,40}\b", l))
    for bad in forbidden:
        assert bad not in non_git
