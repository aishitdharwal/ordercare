"""
Semantic cache in front of retrieval (Session 7, Assignment 3 S2.9).
Hand-rolled deliberately (same reasoning as cost/ledger.py) — the teaching
point is semantic vs. exact-match caching, not a specific library.

Cache key is embedding-similarity above SIMILARITY_THRESHOLD, not exact
string match — "How many days do I have to request a refund?" and "What's
your refund window?" should hit the same cache entry even though they
share almost no tokens. An exact-match (dict-keyed-by-string) cache would
miss both misses this is built to demonstrate before/after.

Wraps a retriever (anything with a .retrieve(question, k) -> list[dict]
method — retriever.py's PolicyRetriever or deploy/rds_retriever.py's
RDSPolicyRetriever/Bedrock-KB-backed retriever both qualify, so this sits
in front of whichever one Session 6's migration made current, per the
brief's explicit instruction not to leave a leftover reference to the old
retriever). Reuses the SAME embedding model as whatever it wraps, passed
in as embed_fn, so a cache hit/miss reflects the actual retrieval
semantics rather than a second, possibly-inconsistent embedding space.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np

SIMILARITY_THRESHOLD = 0.85


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12))


@dataclass
class _Entry:
    embedding: np.ndarray
    question: str
    result: list
    created_at: float = field(default_factory=time.time)


class SemanticCache:
    def __init__(self, embed_fn, threshold: float = SIMILARITY_THRESHOLD):
        self._embed_fn = embed_fn
        self._threshold = threshold
        self._entries: list[_Entry] = []
        self.hits = 0
        self.misses = 0

    def get(self, question: str) -> tuple[list | None, float]:
        """Returns (cached_result_or_None, best_similarity_seen)."""
        if not self._entries:
            self.misses += 1
            return None, 0.0

        query_emb = np.asarray(self._embed_fn(question))
        best_entry, best_sim = None, 0.0
        for entry in self._entries:
            sim = _cosine(query_emb, entry.embedding)
            if sim > best_sim:
                best_entry, best_sim = entry, sim

        if best_sim >= self._threshold:
            self.hits += 1
            return best_entry.result, best_sim

        self.misses += 1
        return None, best_sim

    def set(self, question: str, result: list) -> None:
        embedding = np.asarray(self._embed_fn(question))
        self._entries.append(_Entry(embedding=embedding, question=question, result=result))

    def stats(self) -> dict:
        total = self.hits + self.misses
        return {
            "hits": self.hits, "misses": self.misses,
            "hit_rate": round(100 * self.hits / total, 1) if total else 0.0,
            "entries": len(self._entries),
        }


class CachedRetriever:
    """Drop-in wrapper: same .retrieve(question, k) interface as the
    retrievers it wraps, so callers (harnessed_agent.TicketSession) don't
    need to know caching is happening. Timing is recorded on both paths so
    the before/after latency number the brief asks for is real, not
    estimated."""

    def __init__(self, retriever, embed_fn):
        self._retriever = retriever
        self.cache = SemanticCache(embed_fn)
        self.last_latency_ms: float = 0.0
        self.last_was_hit: bool = False

    def retrieve(self, question: str, k: int = 2) -> list[dict]:
        # Matches retriever.py/rds_retriever.py/kb_retriever.py's own
        # TOP_K=2 default — a mismatched default here silently changed how
        # many chunks got attached whenever a caller (harnessed_agent.py)
        # omits k, found by noticing 3 docs attached where 2 were expected
        # during KB migration verification.
        start = time.perf_counter()
        cached, similarity = self.cache.get(question)
        if cached is not None:
            self.last_latency_ms = (time.perf_counter() - start) * 1000
            self.last_was_hit = True
            return cached

        result = self._retriever.retrieve(question, k)
        self.cache.set(question, result)
        self.last_latency_ms = (time.perf_counter() - start) * 1000
        self.last_was_hit = False
        return result
