"""Bounded store for assembled request results.

The key of an entry is the full request — gate, score floor and limit —
because all three decide what the answer looks like.  When the store is full
the oldest resident is dropped (FIFO), so a burst of distinct requests cannot
grow it without bound and identical runs evict identically.  A store with
capacity zero holds nothing at all.

The store keeps the canonical answer lists it is given; callers receive
copies from :mod:`politeq.query`, so mutating a returned answer never touches
a resident.
"""

from __future__ import annotations


class Cache:
    """A small key/value store with a bounded resident count."""

    def __init__(self, capacity=8):
        self.capacity = max(0, int(capacity))
        self._data = {}
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key_of(spec):
        return (spec["gate"], spec["min_score"], spec["limit"])

    def get(self, spec):
        key = self.key_of(spec)
        if key in self._data:
            self.hits += 1
            return self._data[key]
        self.misses += 1
        return None

    def put(self, spec, value):
        key = self.key_of(spec)
        if key in self._data:
            self._data[key] = value
            return
        if self.capacity <= 0:
            return
        while len(self._data) >= self.capacity:
            # dict insertion order is the admission order; pop the oldest.
            self._data.pop(next(iter(self._data)))
        self._data[key] = value

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return sorted(self._data, key=repr)
