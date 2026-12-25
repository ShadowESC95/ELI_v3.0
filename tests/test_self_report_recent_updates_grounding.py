def test_recent_updates_routes_to_grounded_self_report():
    from eli.execution.router_enhanced import route

    r = route("Tell me about yourself, eli. What updates and checks have been performed as of late?")

    assert r["action"] == "SELF_REPORT"
    assert r["args"]["self_report_scope"] == "recent_updates"
    assert r["meta"]["grounded_required"] is True
    assert r["meta"]["forbid_chat_fallback"] is True

