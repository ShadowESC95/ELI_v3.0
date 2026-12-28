import pytest
from eli.memory.memory import Memory

class TestMemoryManager:
    @pytest.fixture(autouse=True)
    def setup(self, tmp_path):
        """Create a temporary memory instance for each test."""
        db_path = tmp_path / "test_memory.sqlite3"
        self.memory = Memory(db_path=db_path)
        yield
        if db_path.exists():
            db_path.unlink()


    def test_get_recent_memories(self):
        mem = self.memory
        mem.store_memory("The dentist appointment is on Friday")
        mem.store_memory("The library books are due back next week")
        recent = mem.get_recent_memories(limit=2)
        assert len(recent) >= 2

    def test_get_stats(self):
        mem = self.memory
        mem.store_memory("The car insurance renews in June")
        stats = mem.get_stats()
        assert stats["total"] >= 1


if __name__ == "__main__":
    pytest.main([__file__])
