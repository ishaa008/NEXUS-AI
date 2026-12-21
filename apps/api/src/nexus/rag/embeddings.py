import hashlib
import math
import re
from functools import lru_cache
from typing import Protocol

from nexus.core.config import get_settings

_TOKEN = re.compile(r"[a-z0-9]+")
STOPWORDS = frozenset(
    "a an and are as at be by for from has have how i in is it its of on or that the this "
    "to was what when where which who why will with you your do does can".split()
)


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in STOPWORDS]


class Embedder(Protocol):
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class HashEmbedder:
    """Deterministic feature-hashing embedder (unigrams + bigrams, signed, L2-normalised).

    No network, no model download: good for dev, tests and CI eval gates. Replace with a
    real embedding model for production quality (see docs/RAG_DESIGN.md).
    """

    def __init__(self, dim: int = 384):
        self.dim = dim

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        toks = tokenize(text)
        feats = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:], strict=False)]
        for f in feats:
            h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "big")
            v[h % self.dim] += 1.0 if (h >> 63) & 1 else -1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]


@lru_cache
def get_embedder() -> Embedder:
    return HashEmbedder(get_settings().embedding_dim)


def cosine(a: list[float], b: list[float]) -> float:
    # vectors are pre-normalised
    return sum(x * y for x, y in zip(a, b, strict=False))
