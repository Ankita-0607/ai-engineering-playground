"""Caches in front of DocsQA, and a rate limiter.

ResponseCache    exact match on a normalized question ("What's the Pro price?" and
                 "what's the pro price" share an entry). Safe: only identical
                 questions share an answer.
SemanticCache    nearest cached question by embedding similarity, above a threshold.
                 Catches paraphrases, but can serve the answer to a *different*
                 question that looks similar ("Pro price" vs "Enterprise price").
                 eval_semantic_cache.py measures both sides.

Every key includes a version string (docs hash + prompt + model), so editing a doc
or the prompt invalidates the cache instead of serving stale answers.
"""

from __future__ import annotations

import re
import threading
import time
from collections import OrderedDict

import numpy as np


def normalize(question: str) -> str:
    q = re.sub(r"[^\w\s]", " ", question.lower())
    return re.sub(r"\s+", " ", q).strip()


class ResponseCache:
    def __init__(self, max_items: int = 10_000, ttl_s: float = 3600.0, clock=time.monotonic):
        self.max_items, self.ttl_s, self.clock = max_items, ttl_s, clock
        self._items: OrderedDict[str, tuple[float, dict]] = OrderedDict()
        self._lock = threading.Lock()
        self.hits = self.misses = 0

    def key(self, version: str, question: str) -> str:
        return f"{version}|{normalize(question)}"

    def get(self, version: str, question: str) -> dict | None:
        k = self.key(version, question)
        with self._lock:
            item = self._items.get(k)
            if item and self.clock() - item[0] < self.ttl_s:
                self._items.move_to_end(k)
                self.hits += 1
                return item[1]
            if item:
                del self._items[k]  # expired
            self.misses += 1
            return None

    def put(self, version: str, question: str, value: dict) -> None:
        with self._lock:
            self._items[self.key(version, question)] = (self.clock(), value)
            self._items.move_to_end(self.key(version, question))
            while len(self._items) > self.max_items:
                self._items.popitem(last=False)  # least recently used

    def stats(self) -> dict:
        total = self.hits + self.misses
        return {"items": len(self._items), "hits": self.hits, "misses": self.misses,
                "hit_rate": round(self.hits / total, 3) if total else None}  # fmt: skip


class SemanticCache:
    """Nearest-neighbour cache over question embeddings (cosine >= threshold)."""

    def __init__(self, embed, threshold: float):
        self.embed, self.threshold = embed, threshold
        self.keys: list[tuple[str, str]] = []  # (version, question)
        self.values: list[dict] = []
        self.matrix = np.zeros((0, 0))

    def nearest(self, version: str, question: str) -> tuple[int | None, float]:
        if not self.keys:
            return None, 0.0
        sims = self.matrix @ self.embed([question])[0]
        sims = np.where([v == version for v, _ in self.keys], sims, -1.0)
        i = int(np.argmax(sims))
        return i, float(sims[i])

    def get(self, version: str, question: str) -> dict | None:
        i, sim = self.nearest(version, question)
        return self.values[i] if i is not None and sim >= self.threshold else None

    def put(self, version: str, question: str, value: dict) -> None:
        vec = self.embed([question])
        self.matrix = vec if not self.keys else np.vstack([self.matrix, vec])
        self.keys.append((version, question))
        self.values.append(value)


class RateLimiter:
    """Token bucket per client: `rate_per_min` sustained, up to `burst` at once."""

    def __init__(self, rate_per_min: float, burst: int, clock=time.monotonic):
        self.rate, self.burst, self.clock = rate_per_min / 60.0, burst, clock
        self._buckets: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def allow(self, client: str) -> bool:
        now = self.clock()
        with self._lock:
            tokens, last = self._buckets.get(client, (float(self.burst), now))
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            ok = tokens >= 1.0
            self._buckets[client] = (tokens - 1.0 if ok else tokens, now)
            return ok
