"""
Unit tests for the Storage class.
"""
import pytest

from src.storage import Storage


class TestStorage:
    def test_set_and_get(self):
        s = Storage()
        s.set(b"name", b"Alice")
        assert s.get(b"name") == b"Alice"
        assert s.get(b"missing") is None

    def test_delete(self):
        s = Storage()
        s.set(b"key", b"value")
        assert s.delete(b"key") is True
        assert s.delete(b"missing") is False
        assert s.get(b"key") is None

    def test_exists(self):
        s = Storage()
        s.set(b"key", b"value")
        assert s.exists(b"key") is True
        assert s.exists(b"missing") is False

    def test_incr(self):
        s = Storage()
        # New key -> starts at 0, then increments
        assert s.incr(b"counter") == 1
        assert s.incr(b"counter") == 2
        assert s.incr(b"counter", 5) == 7
        assert s.get(b"counter") == b"7"

    def test_incr_on_non_integer_raises(self):
        s = Storage()
        s.set(b"foo", b"bar")
        with pytest.raises(ValueError, match="not an integer"):
            s.incr(b"foo")

    def test_decr(self):
        s = Storage()
        # Using incr with negative amount
        s.set(b"counter", b"10")
        assert s.incr(b"counter", -1) == 9
        assert s.incr(b"counter", -5) == 4

    def test_mset(self):
        s = Storage()
        mapping = {b"a": b"1", b"b": b"2", b"c": b"3"}
        s.mset(mapping)
        assert s.get(b"a") == b"1"
        assert s.get(b"b") == b"2"
        assert s.get(b"c") == b"3"

    def test_mget(self):
        s = Storage()
        s.set(b"a", b"1")
        s.set(b"b", b"2")
        # c is missing
        result = s.mget([b"a", b"b", b"c"])
        assert result == [b"1", b"2", None]