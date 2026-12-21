"""Local MiniLM retrieval for the opt-in development feed. No runtime downloads."""

import logging
import re
import unicodedata
from collections import OrderedDict
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from threading import Lock

from app.modules.posts.models import Post


logger = logging.getLogger(__name__)
THRESHOLD = 0.474
MAX_CHUNKS = 64
_lock = Lock()


def fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return "".join(c for c in text if not unicodedata.combining(c))


def passages(text: str) -> list[str]:
    sentences = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    if len(sentences) <= 2:
        return [text]
    return [" ".join(pair) for pair in zip(sentences, sentences[1:])]


class MiniLM:
    def __init__(self, directory: Path):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.np = np
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        self.session = ort.InferenceSession(
            str(directory / "model_qint8_avx512_vnni.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self.inputs = [node.name for node in self.session.get_inputs()]
        self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=128, stride=16)
        self.tokenizer.no_padding()
        self.pad_id = self.tokenizer.token_to_id("<pad>")
        self.cache = OrderedDict()

    def encode(self, batch):
        np = self.np
        width = max(len(chunk.ids) for chunk in batch)
        for chunk in batch:
            chunk.pad(width, pad_id=self.pad_id, pad_token="<pad>")
        ids = np.array([chunk.ids for chunk in batch], dtype=np.int64)
        mask = np.array([chunk.attention_mask for chunk in batch], dtype=np.int64)
        inputs = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        hidden = self.session.run(None, {key: inputs[key] for key in self.inputs})[0]
        pooled = (hidden * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
        vectors = pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-9)
        if vectors.shape != (len(batch), 384) or not np.isfinite(vectors).all():
            raise ValueError("Invalid MiniLM output")
        return vectors.astype(np.float32)

    def document(self, pid: int, text: str):
        digest = sha256(text.encode()).digest()
        cached = self.cache.get(pid)
        if cached and cached[0] == digest:
            self.cache.move_to_end(pid)
            return cached[1]
        chunks = []
        # Bound inference work while retaining both ends of unusually long posts.
        if len(text) > 24000:
            text = text[:12000] + "\n" + text[-12000:]
        pieces = list(dict.fromkeys(passages(text)))
        if len(pieces) > MAX_CHUNKS:
            pieces = pieces[:MAX_CHUNKS//2] + pieces[-MAX_CHUNKS//2:]
        for first in self.tokenizer.encode_batch(pieces):
            chunks.extend([first, *first.overflowing])
        if len(chunks) > MAX_CHUNKS:
            chunks = chunks[:MAX_CHUNKS//2] + chunks[-MAX_CHUNKS//2:]
        vectors = self.np.vstack([self.encode(chunks[i:i+8]) for i in range(0, len(chunks), 8)])
        self.cache[pid] = digest, vectors
        self.cache.move_to_end(pid)
        if len(self.cache) > 400:
            self.cache.popitem(last=False)
        return vectors

    def scores(self, query: str, documents: dict[int, str]) -> dict[int, float]:
        vector = self.encode([self.tokenizer.encode(query)])[0]
        return {pid: float((self.document(pid, text) @ vector).max()) for pid, text in documents.items()}


@lru_cache(maxsize=1)
def _model(directory: Path) -> MiniLM:
    return MiniLM(directory)


def rank_search(query: str, directory: Path, posts: list[Post]) -> list[int] | None:
    """Fuse accent-insensitive lexical and semantic ranks. None requests the SQL fallback."""
    query = unicodedata.normalize("NFC", query.strip())
    term = fold(query)
    if not term or len(query) > 512:
        return None
    lexical = {}
    documents = {}
    for post in posts:
        title = fold(post.title)
        tags = sorted(link.tag.name for link in post.tags if link.tag)
        if term == title:
            lexical[post.id] = 3
        elif term in title or any(term == fold(tag) for tag in tags):
            lexical[post.id] = 2
        elif term in fold(post.content):
            lexical[post.id] = 1
        documents[post.id] = ". ".join([post.title, post.content, *tags])

    try:
        # One inference at a time per worker. Do not pile up requests behind a cold index.
        if not _lock.acquire(timeout=2):
            return None
        try:
            scores = _model(directory).scores(query, documents)
        finally:
            _lock.release()
    except Exception as exc:
        # Optional runtime, missing weights or inference failure. Never log user text.
        logger.warning("Semantic search unavailable (%s), using SQL", type(exc).__name__)
        return None

    semantic = [pid for pid in scores if scores[pid] >= THRESHOLD]
    fused = {}
    for source in (sorted(lexical, key=lambda p: (lexical[p], p), reverse=True),
                   sorted(semantic, key=lambda p: (scores[p], p), reverse=True)):
        for rank, pid in enumerate(source, 1):
            fused[pid] = fused.get(pid, 0.0) + 1 / (60 + rank)
    return sorted(fused, key=lambda p: (lexical.get(p) == 3, fused[p], lexical.get(p, 0), p), reverse=True)
