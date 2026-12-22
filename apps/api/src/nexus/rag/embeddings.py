import hashlib
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from nexus.core.config import get_settings
from nexus.core.logging import get_logger

log = get_logger(__name__)

_TOKEN = re.compile(r"[a-z0-9]+")
STOPWORDS = frozenset(
    "a an and are as at be by for from has have how i in is it its of on or that the this "
    "to was what when where which who why will with you your do does can".split()
)


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in STOPWORDS]


class Embedder(Protocol):
    dim: int
    model_id: str  # stored with every vector; vectors are only compared within one model
    semantic: bool  # True when similarity reflects meaning, not just shared words

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Embed document passages."""
        ...

    def embed_query(self, text: str) -> list[float]:
        """Embed a search question (some models encode questions differently)."""
        ...


HASH_MODEL_ID = "hash-v1"  # chunks with no recorded model were made by this embedder


class HashEmbedder:
    """Deterministic feature-hashing embedder (unigrams + bigrams, signed, L2-normalised).

    No network, no model download: good for dev, tests and CI eval gates. Replace with a
    real embedding model for production quality (see docs/RAG_DESIGN.md).
    """

    model_id = HASH_MODEL_ID
    semantic = False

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

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


class EmbedderUnavailable(RuntimeError):
    pass


class BGEEmbedder:
    """BAAI bge-small-en-v1.5, run locally with ONNX Runtime (via fastembed).

    The model files (~67 MB) are downloaded once into `cache_dir` and loaded from there
    afterwards. Text never leaves the machine: there is no embeddings API call.
    """

    model_id = "bge-small-en-v1.5"
    semantic = True
    dim = 384
    _HF_NAME = "BAAI/bge-small-en-v1.5"
    # BGE v1.5 retrieves best when questions (not passages) carry this instruction.
    QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "

    def __init__(self, cache_dir: str, allow_download: bool = True):
        try:
            from fastembed import TextEmbedding
        except ImportError as exc:
            raise EmbedderUnavailable("fastembed is not installed") from exc
        path = str(Path(cache_dir).expanduser())
        try:  # cached copy first: no network needed
            self._model = TextEmbedding(self._HF_NAME, cache_dir=path, local_files_only=True)
        except Exception as cached_exc:
            if not allow_download:
                raise EmbedderUnavailable(
                    f"model not in cache ({path}) and downloads are disabled"
                ) from cached_exc
            log.info(
                "downloading embedding model",
                extra={"data": {"model": self._HF_NAME, "cache_dir": path}},
            )
            try:
                self._model = TextEmbedding(self._HF_NAME, cache_dir=path)
            except Exception as exc:
                raise EmbedderUnavailable(f"could not download {self._HF_NAME}: {exc}") from exc
        if len(self.embed_query("dimension check")) != self.dim:
            raise EmbedderUnavailable("model returned vectors of an unexpected size")

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [v.tolist() for v in self._model.embed(texts, batch_size=32)]

    def embed_query(self, text: str) -> list[float]:
        return next(iter(self._model.embed([self.QUERY_INSTRUCTION + text]))).tolist()


def build_embedder(name: str) -> Embedder:
    s = get_settings()
    if name == "hash":
        return HashEmbedder(s.embedding_dim)
    if name == BGEEmbedder.model_id:
        return BGEEmbedder(s.embedding_cache_dir, s.embedding_allow_download)
    raise EmbedderUnavailable(f"unknown embedding model {name!r}")


@lru_cache
def get_embedder() -> Embedder:
    """The configured embedder, or the hash embedder if it cannot be loaded.

    Falling back keeps search and chat working (keyword search is unaffected, and vectors are
    only compared within one model, so nothing is mixed). `embedder_status()` reports it.
    """
    name = get_settings().embedding_model
    try:
        return build_embedder(name)
    except EmbedderUnavailable as exc:
        log.error(
            "embedding model unavailable, using hash embedder",
            extra={"data": {"model": name, "error": str(exc)}},
        )
        return HashEmbedder(get_settings().embedding_dim)


def embedder_status() -> dict:
    configured = get_settings().embedding_model
    active = get_embedder().model_id
    wanted = HASH_MODEL_ID if configured == "hash" else configured
    return {"configured": configured, "active": active, "degraded": active != wanted}


def cosine(a: list[float], b: list[float]) -> float:
    # vectors are pre-normalised
    return sum(x * y for x, y in zip(a, b, strict=False))
