"""Bounded per-process feed order. No ORM objects, post bodies or permissions."""
from collections import OrderedDict
from dataclasses import dataclass
from threading import Lock
from time import monotonic

OrderKey = tuple[str, str, str, str, str, bool]


@dataclass(frozen=True)
class Snapshot:
    ids: tuple[int, ...]
    versions: dict[int, str] | None = None


class FeedOrders:
    def __init__(self, ttl: float = 120, capacity: int = 512, max_ids: int = 150_000):
        self.ttl = ttl
        self.capacity = capacity
        self.max_ids = max_ids
        self._size = 0
        self._lock = Lock()
        self._entries: OrderedDict[OrderKey, tuple[float, Snapshot]] = OrderedDict()

    def get(self, key: OrderKey) -> tuple[int, ...] | None:
        snapshot = self.lookup(key)
        return snapshot.ids if snapshot else None

    def lookup(self, key: OrderKey) -> Snapshot | None:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            expires, snapshot = entry
            if monotonic() >= expires:
                del self._entries[key]
                self._size -= len(snapshot.ids)
                return None
            self._entries.move_to_end(key)
            return snapshot

    def put(self, key: OrderKey, ids: tuple[int, ...], versions: dict[int, str] | None = None) -> None:
        with self._lock:
            old = self._entries.pop(key, None)
            if old:
                self._size -= len(old[1].ids)
            if len(ids) > self.max_ids:
                return
            self._entries[key] = monotonic() + self.ttl, Snapshot(ids, versions)
            self._size += len(ids)
            while len(self._entries) > self.capacity or self._size > self.max_ids:
                _, (_, evicted) = self._entries.popitem(last=False)
                self._size -= len(evicted.ids)
