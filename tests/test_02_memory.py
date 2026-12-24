"""
test_02_memory.py
=================
Tests for eli.memory — the full memory subsystem.
"""


def test_memory_db_paths_exists():
    from eli.memory import resolve_db_paths
    paths = resolve_db_paths()
    assert paths is not None
    assert any(getattr(paths, a, None) for a in ("user_db", "agent_db", "memory_db"))
