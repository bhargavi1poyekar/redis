"""
String/bytes operations for Storage.
"""
from typing import Optional, Dict, List
from .data_store import DataStore


class StringStore:
    def __init__(self, data_store: DataStore):
        self._data = data_store

    def set(self, key: bytes, value: bytes, expiry: Optional[float] = None) -> None:
        self._data.set_entry(key, value, expiry)

    def get(self, key: bytes) -> Optional[bytes]:
        entry = self._data.get_entry(key)
        if entry is None or self._data._is_expired(entry):
            if entry is not None and self._data._is_expired(entry):
                self._data.delete_entry(key)
            return None
        value, _ = entry
        if not isinstance(value, bytes):
            raise TypeError(f"Key '{key.decode()}' holds a {type(value).__name__}, not a string")
        return value

    def delete(self, key: bytes) -> bool:
        return self._data.delete_entry(key)

    def exists(self, key: bytes) -> bool:
        entry = self._data.get_entry(key)
        if entry is None or self._data._is_expired(entry):
            if entry is not None and self._data._is_expired(entry):
                self._data.delete_entry(key)
            return False
        return True

    def incr(self, key: bytes, amount: int = 1) -> int:
        current = self.get(key)
        if current is None:
            new_value = amount
        else:
            try:
                int_val = int(current.decode())
            except (ValueError, UnicodeDecodeError):
                raise ValueError("Value is not an integer")
            new_value = int_val + amount
        self._data.set_entry(key, str(new_value).encode(), None)
        return new_value

    def mset(self, mapping: Dict[bytes, bytes]) -> None:
        for key, value in mapping.items():
            self._data.set_entry(key, value, None)

    def mget(self, keys: List[bytes]) -> List[Optional[bytes]]:
        result = []
        for key in keys:
            try:
                result.append(self.get(key))
            except TypeError:
                result.append(None)
        return result