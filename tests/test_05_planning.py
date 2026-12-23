"""
test_05_planning.py
===================
Tests for eli.planning — goals, habits, proposals, autonomy, proactive daemon.
"""


def test_goal_proposals_reach_the_proposal_queue(monkeypatch, tmp_path):
    from eli.planning import goal_tick, proposal_queue
    seen = {}
    monkeypatch.setattr(proposal_queue, "append_governed_proposal", lambda **kw: seen.update(kw) or {"id": 1})
    out = goal_tick._emit_governed_proposal({"title": "t", "reason": "r"})
    assert out["ok"] is True and "import failed" not in str(out)
