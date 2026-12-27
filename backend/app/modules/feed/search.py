"""Bounded multilingual retrieval and fusion rules. No database or network I/O."""
import hashlib
import math
import re
import struct
import unicodedata
from dataclasses import dataclass

from app.core.ai_client import DIMENSION, validate_vector

VECTOR = struct.Struct(f"<{DIMENSION}f")
MAX_CHUNKS = 8
CHUNK_SIZE = 256


def fold(text: str) -> str:
    normalized = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return " ".join("".join(c for c in normalized if not unicodedata.combining(c)).split())


@dataclass(frozen=True)
class Document:
    id: int
    title: str
    content: str
    # Matched by name only; not part of the digest or the embedded text.
    author_name: str = ""
    username: str | None = None

    @property
    def digest(self) -> str:
        return hashlib.sha256(f"v1\0{self.title}\0{self.content}".encode()).hexdigest()

    def passages(self) -> list[str]:
        text = " ".join(f"{self.title} {self.content}".split())
        if len(text) > MAX_CHUNKS * CHUNK_SIZE:
            half = MAX_CHUNKS * CHUNK_SIZE // 2
            text = text[:half] + text[-half:]
        return list(dict.fromkeys(text[i:i + CHUNK_SIZE].strip() for i in range(0, len(text), CHUNK_SIZE)))


def pack(vectors: list[list[float]]) -> bytes:
    if not 1 <= len(vectors) <= MAX_CHUNKS:
        raise ValueError("invalid passage count")
    for vector in vectors:
        validate_vector(vector)
    return b"".join(VECTOR.pack(*vector) for vector in vectors)


def similarity(query: list[float], blob: bytes) -> float | None:
    if not 0 < len(blob) <= MAX_CHUNKS * VECTOR.size or len(blob) % VECTOR.size:
        return None
    scores = []
    for vector in VECTOR.iter_unpack(blob):
        if not math.isclose(math.hypot(*vector), 1.0, abs_tol=1e-4):
            return None
        scores.append(math.sumprod(query, vector))
    return max(scores)


def lexical_rank(query: str, documents: list[Document]) -> list[int]:
    term = fold(query)
    if not term:
        return []
    hits = {}
    for doc in documents:
        title = fold(doc.title)
        if term in title:
            hits[doc.id] = 3 if title == term else 2
        elif term in fold(doc.author_name) or term in fold(doc.username or ""):
            hits[doc.id] = 2
        elif term in fold(doc.content):
            hits[doc.id] = 1
    # Stable sort preserves retrieval recency, then descending ID, within each tier.
    return sorted(hits, key=hits.get, reverse=True)


def fuse(lexical: list[int], similarities: dict[int, float], threshold: float, k: int) -> list[int]:
    semantic = sorted((pid for pid, score in similarities.items() if score >= threshold),
                      key=lambda pid: (similarities[pid], pid), reverse=True)
    scores = {}
    for ranking in (lexical, semantic):
        for rank, pid in enumerate(ranking, 1):
            scores[pid] = scores.get(pid, 0.0) + 1 / (k + rank)
    # Equal fusion scores prefer lexical matches and then their original order.
    return sorted(scores, key=scores.get, reverse=True)


# Short bilingual concepts. Only complete expressions qualify, never substrings.
_CONCEPTS = (
    ("co so du lieu", "csdl", "database", "sql", "postgresql", "mongodb"),
    ("lam viec nhom", "teamwork", "team work", "do an nhom", "chia task"),
    ("hoc may", "machine learning", "ml"),
    ("thuc tap", "intern", "internship"),
    ("container", "containers", "docker", "dockerize"),
    ("hoc thuat toan", "thuat toan", "giai thuat", "algorithms"),
    ("bao mat dang nhap", "authentication", "xac thuc", "jwt"),
)


def concept_scores(text: str, docs: list[Document], scores: dict[int, float]) -> dict[int, float]:
    """Reward explicit topic evidence without changing the cached embeddings."""
    term = fold(text)
    aliases = next((group for group in _CONCEPTS if term in group), ())
    if not aliases:
        return scores
    adjusted = scores.copy()
    for doc in docs:
        if doc.id in scores:
            words = " " + " ".join(re.findall(r"\w+", fold(doc.title + " " + doc.content))) + " "
            if any(f" {alias} " in words for alias in aliases):
                adjusted[doc.id] += 0.15
    return adjusted
