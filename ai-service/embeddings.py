"""Batched MiniLM inference. Each input is one passage prepared by CoreAPI."""
from collections import OrderedDict
from hashlib import sha256
from threading import Lock
from time import monotonic

from artifacts import DIRECTORY, FILES, REVISION, WEIGHTS, verify

DIMENSION = 384
MAX_TOKENS = 128
MAX_BATCH = 8


class PassageTooLong(Exception):
    pass


class MiniLM:
    def __init__(self, threads: int, capacity: int, ttl: int):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        ort.disable_telemetry_events()
        for name in FILES:
            verify(DIRECTORY / name, name)
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        options.enable_cpu_mem_arena = False
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.session = ort.InferenceSession(
            str(DIRECTORY / WEIGHTS), options, providers=["CPUExecutionProvider"]
        )
        self.inputs = [node.name for node in self.session.get_inputs()]
        self.tokenizer = Tokenizer.from_file(str(DIRECTORY / "tokenizer.json"))
        self.tokenizer.no_truncation()
        self.tokenizer.no_padding()
        self.pad_id = self.tokenizer.token_to_id("<pad>")
        self.np = np
        self.capacity = capacity
        self.ttl = ttl
        self.cache = OrderedDict()
        self.lock = Lock()
        self._encode(["warmup"])

    def _encode(self, texts: list[str]):
        np = self.np
        batch = self.tokenizer.encode_batch(texts)
        width = max(len(chunk.ids) for chunk in batch)
        if width > MAX_TOKENS:
            raise PassageTooLong
        for chunk in batch:
            chunk.pad(width, pad_id=self.pad_id, pad_token="<pad>")
        ids = np.array([chunk.ids for chunk in batch], dtype=np.int64)
        mask = np.array([chunk.attention_mask for chunk in batch], dtype=np.int64)
        values = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        hidden = self.session.run(None, {key: values[key] for key in self.inputs})[0]
        pooled = (hidden * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
        norms = np.linalg.norm(pooled, axis=1, keepdims=True)
        if pooled.shape != (len(batch), DIMENSION) or not np.isfinite(norms).all() or (norms < 1e-9).any():
            raise ValueError("Invalid embedding")
        return (pooled / norms).astype(np.float32)

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not 1 <= len(texts) <= MAX_BATCH:
            raise ValueError("Invalid batch")
        keys = [sha256((REVISION + text).encode()).digest() for text in texts]
        found, missing = {}, {}
        with self.lock:
            now = monotonic()
            for key, text in zip(keys, texts, strict=True):
                entry = self.cache.get(key)
                if entry and entry[0] > now:
                    found[key] = entry[1]
                    self.cache.move_to_end(key)
                else:
                    missing[key] = text
        if missing:
            vectors = self._encode(list(missing.values()))
            with self.lock:
                for key, vector in zip(missing, vectors, strict=True):
                    found[key] = vector.copy()
                    self.cache[key] = monotonic() + self.ttl, found[key]
                    self.cache.move_to_end(key)
                while len(self.cache) > self.capacity:
                    self.cache.popitem(last=False)
        return [found[key].tolist() for key in keys]
