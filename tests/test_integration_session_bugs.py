"""Integration: regression tests for bugs found in live ELI session logs.

Each test is named after the actual symptom observed in session, with a
comment linking it to the fix. These tests must fail BEFORE the fix and
pass AFTER — they are the tests that would have caught the bugs early.

Bugs covered (numbered as they were found; 3 has no test here):
  1. "what are you doing" → SELF_REPORT (router pattern over-triggers)
  2. CAI critique leaks into final response (bad_final guard)
  5. World state: the nine rooms are defined
  6. EXPLAIN_COGNITION_RUNTIME named code that was gone (the audit's own checks are in test_executor_helpers)
"""
import pytest
import re
from unittest.mock import MagicMock


class TestRouterSelfReportOverTrigger:
    """The 'what are you' regex must not match 'what are you doing/working/up to'."""

    @pytest.mark.parametrize("text", [
        "what are you doing",
        "what are you doing in the anomaly room",
        "what are you working on",
        "what are you up to",
        "whatche doing",
        "what are you doing right now",
        "what are you thinking about",
        "what are you building",
        "what are you doing in there",
    ])
    def test_activity_questions_not_routed_to_self_report(self, text):
        from eli.execution.router_enhanced import route
        result = route(text)
        action = (result or {}).get("action", "")
        assert action != "SELF_REPORT", (
            f"'{text}' was routed to SELF_REPORT — "
            f"activity questions should route to CHAT, not SELF_REPORT. "
            f"Got action={action!r}, confidence={result.get('confidence')}"
        )

    @pytest.mark.parametrize("text", [
        "what are you",
        "what are you?",
        "what are you exactly",
        "tell me what you are",
    ])
    def test_bare_identity_questions_route_to_self_report_or_chat(self, text):
        """Bare 'what are you' should still get SELF_REPORT or CHAT — not silently disappear."""
        from eli.execution.router_enhanced import route
        result = route(text)
        action = (result or {}).get("action", "")
        assert action in {"SELF_REPORT", "CHAT"}, (
            f"'{text}' routed to unexpected action {action!r}"
        )

    @pytest.mark.parametrize("text", [
        "Whatche doing in the anomoly room, bud?",
        "hey what are you doing over there",
        "what are you doing with that file",
    ])
    def test_casual_activity_phrasing_not_self_report(self, text):
        from eli.execution.router_enhanced import route
        result = route(text)
        action = (result or {}).get("action", "")
        assert action != "SELF_REPORT", (
            f"Casual activity question '{text}' routed to SELF_REPORT "
            f"(should be CHAT). action={action!r}"
        )


class TestCAICritiqueLeak:
    """_run_constitutional_ai must reject a revision that contains P-lines."""

    def _make_engine(self):
        from eli.kernel.engine import CognitiveEngine
        return CognitiveEngine(auto_init_gguf=False)

    def test_revision_containing_p_fail_lines_is_rejected(self):
        """If revision output has 'P1: FAIL', return initial draft instead."""
        engine = self._make_engine()
        initial = "ELI is an autonomous AI assistant with 171 capabilities."
        engine._get_chat_response = MagicMock(side_effect=[
            initial,
            "1. P1: the capability count needs clarifying — verify it before stating it.",
            "P1: FAIL — still present\nP2: PASS\nP3: PASS\nP4: PASS\nP5: PASS",
        ])
        result = engine._run_constitutional_ai("Describe ELI.", "", {}, "")
        assert re.search(r"P\d:\s*(PASS|FAIL)", result) is None, (
            f"CAI returned P1-P5 critique lines in the final response: {result!r}"
        )

    def test_revision_containing_critique_apology_is_rejected(self):
        """If revision starts with 'Apologies... Critique:' pattern, reject it."""
        engine = self._make_engine()
        initial = "ELI has 171 capabilities including reasoning modes."
        leaked_revision = (
            "Apologies for the previous response. Here is my critique:\n"
            "P1: FAIL — inaccurate capability count\nP2: PASS\n"
        )
        engine._get_chat_response = MagicMock(side_effect=[
            initial,
            "1. P1: the capability count may be inaccurate — check it.",
            leaked_revision,
        ])
        result = engine._run_constitutional_ai("How many capabilities does ELI have?", "", {}, "")
        assert "Apologies" not in result or result.strip() == initial.strip() or (
            re.search(r"P\d:\s*(PASS|FAIL)", result) is None
        ), f"CAI returned an apology/critique prefix: {result[:120]!r}"

    def test_cai_good_revision_passes_through(self):
        """A clean revision with no critique markers must be returned as-is."""
        engine = self._make_engine()
        clean_revision = "ELI is an embodied language intelligence system with 171 capabilities."
        engine._get_chat_response = MagicMock(side_effect=[
            "Initial rough answer.",
            "1. P3: the answer needs more detail — expand it.",
            clean_revision,
        ])
        result = engine._run_constitutional_ai("Describe ELI.", "", {}, "")
        assert result.strip() == clean_revision.strip(), (
            f"CAI discarded a valid clean revision. Got: {result!r}"
        )


class TestWorldStateInPersonaHandoff:
    """The world ontology defines all 9 symbolic rooms."""

    def test_all_nine_room_names_defined_in_world_ontology(self):
        """The world ontology must define all 9 rooms."""
        from eli.world.core.ontology import DEFAULT_ROOMS
        room_keys = set(DEFAULT_ROOMS.keys())
        expected = {
            "core_room", "memory_archive", "workshop", "reflection_chamber",
            "debug_basement", "upgrade_bay", "simulation_lab", "anomaly_room",
            "evidence_wall",
        }
        missing = expected - room_keys
        assert not missing, (
            f"World ontology is missing rooms: {missing}. "
            f"These rooms can never appear in world state context."
        )


class TestTheCognitionReportIsThePipeline:
    """The cognition report gave grep line numbers for names that were gone, and said "missing" for each."""

    def test_every_stage_is_named_and_nothing_is_called_missing(self):
        from eli.execution.executor_enhanced import _explain_cognition_runtime_report, _format_cognition_runtime
        from eli.kernel.pipeline import STEPS
        text = _format_cognition_runtime(_explain_cognition_runtime_report())
        assert all(step["name"] in text for step in STEPS)
        assert ": lines missing" not in text
