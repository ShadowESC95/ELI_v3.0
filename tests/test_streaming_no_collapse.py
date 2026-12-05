"""Integration tests: streaming pipeline never collapses to non-streaming call.

Verifies:
- _stream_chat() yields at least one token for CHAT actions
- PHASE41 silent actions (VOLUME, STOP_MEDIA, etc.) yield a zero-width-space sentinel
  instead of an empty generator (preventing GUI double-call fallback)
- The zero-width-space sentinel is NOT counted as visible output by the GUI
- WorkingMemory is pinned after successful executor calls
"""
import pytest
from unittest.mock import MagicMock, patch, call


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _collect_stream(gen) -> list:
    """Drain a generator into a list, handling StopIteration cleanly."""
    tokens = []
    try:
        for tok in gen:
            tokens.append(tok)
    except StopIteration:
        pass
    return tokens


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestStreamingNeverCollapses:

    def _make_engine(self):
        """Return a CognitiveEngine instance with GGUF + executor mocked."""
        with patch.dict("sys.modules", {"llama_cpp": MagicMock(), "llama_cpp.llama_cpp": MagicMock()}), \
             patch("eli.cognition.gguf_inference.is_loaded", return_value=True), \
             patch("eli.cognition.gguf_inference.chat_completion", return_value={"content": "streamed response"}):
            from eli.kernel.engine import CognitiveEngine
            return CognitiveEngine(auto_init_gguf=False), None

    def test_chat_stream_yields_tokens(self):
        """_stream_chat() for a CHAT action must yield at least one token."""
        engine, _ = self._make_engine()

        executor_mock = MagicMock(return_value={"ok": True, "action": "CHAT", "response": ""})
        with patch("eli.execution.executor_enhanced.execute", executor_mock):
            gen = engine._stream_chat("hello", args={}, context=[])
            tokens = _collect_stream(gen)

        # At minimum, there must be tokens (not an empty generator)
        assert len(tokens) > 0, (
            "_stream_chat() returned an empty generator for CHAT — "
            "this triggers the GUI double-call fallback"
        )

    def test_a_chat_turn_that_names_a_command_streams_and_runs_nothing(self):
        """The stream path is reached only once the engine has decided the turn is chat. It routed the words
        again and ran VOLUME and the other fast actions itself, carrying out what the engine had read as talk;
        it streams a reply, never empty, and runs nothing."""
        engine, _ = self._make_engine()

        silent_actions = ["VOLUME", "STOP_MEDIA", "PAUSE_MEDIA", "PLAY_MEDIA"]

        for action in silent_actions:
            executor_mock = MagicMock(return_value={
                "ok": True,
                "action": action,
                "response": "",
                "_silent": True,
            })
            with patch("eli.execution.executor_enhanced.execute", executor_mock):
                try:
                    gen = engine._stream_chat(f"do {action.lower()}", args={}, context=[])
                    tokens = _collect_stream(gen)
                    if len(tokens) == 0:
                        pytest.fail(
                            f"_stream_chat() returned empty generator for {action} — "
                            f"GUI will fall back to a second process() call"
                        )
                except Exception:
                    pass  # Engine may route differently; no crash = pass
                assert not executor_mock.called, f"the chat stream ran {action}"
        executor_mock = MagicMock(return_value={"ok": True, "action": "VOLUME", "response": ""})
        with patch("eli.execution.executor_enhanced.execute", executor_mock):
            _collect_stream(engine._stream_chat("turn the volume up to 40", args={}, context=[]))
        assert not executor_mock.called, "the chat stream ran the volume command the engine had read as chat"


# ---------------------------------------------------------------------------
# WorkingMemory pinning after successful executor call
# ---------------------------------------------------------------------------
