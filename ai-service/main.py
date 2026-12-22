"""Private FastAPI runtime shared by AI capabilities. No CoreAPI or DB imports."""
import asyncio
import hmac
import logging
import os
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from time import monotonic

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from artifacts import MODEL, REVISION
from embeddings import DIMENSION, MAX_BATCH, MiniLM, PassageTooLong

log = logging.getLogger("uvicorn.error")
BODY_BYTES = 32 * 1024


def setting(name: str, default: int, upper: int, lower: int = 1) -> int:
    value = int(os.getenv(name, str(default)))
    if not lower <= value <= upper:
        raise ValueError(f"Invalid {name}")
    return value


class Passage(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(pattern=r"^[A-Za-z0-9_.:-]{1,64}$")
    text: str = Field(min_length=1, max_length=1024)


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[Passage] = Field(min_length=1, max_length=MAX_BATCH)


async def parse_batch(request: Request, max_batch: int) -> list[Passage]:
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "json_required")
    data = bytearray()
    async for part in request.stream():
        if len(data) + len(part) > BODY_BYTES:
            raise HTTPException(413, "payload_too_large")
        data.extend(part)
    try:
        items = Batch.model_validate_json(data).items
    except ValidationError:
        raise HTTPException(422, "invalid_batch") from None
    if len(items) > max_batch:
        raise HTTPException(422, "batch_too_large")
    if len({item.id for item in items}) != len(items):
        raise HTTPException(422, "duplicate_id")
    return items


class Runtime:
    def __init__(self):
        token = os.getenv("AI_SERVICE_TOKEN", "")
        if not token.isascii() or len(token.strip()) < 32 or any(c.isspace() for c in token):
            raise RuntimeError("AI_SERVICE_TOKEN must be configured")
        self.auth = b"Bearer " + token.encode()
        self.limit = setting("AI_CONCURRENCY", 1, 4)
        self.max_batch = setting("AI_MAX_BATCH", MAX_BATCH, MAX_BATCH)
        self.timeout = setting("AI_TIMEOUT_MS", 1000, 30000) / 1000
        self.rpm = setting("AI_REQUESTS_PER_MINUTE", 120, 10000)
        self.requests = deque()
        self.pool = ThreadPoolExecutor(max_workers=self.limit)
        self.model: MiniLM | None = None
        self.busy = 0

    async def load(self):
        start = monotonic()
        try:
            self.model = await asyncio.get_running_loop().run_in_executor(
                self.pool, MiniLM, setting("ORT_THREADS", 1, 4),
                setting("AI_CACHE_ENTRIES", 512, 4096, 0), setting("AI_CACHE_TTL", 300, 3600)
            )
            log.info("Embedding model ready load_ms=%d", 1000 * (monotonic() - start))
        except Exception:
            log.error("Embedding initialization failed")

    def admit(self, request: Request):
        auth = request.headers.get("authorization", "").encode()
        if not hmac.compare_digest(auth, self.auth):
            raise HTTPException(401, "unauthorized")
        if self.model is None:
            raise HTTPException(503, "not_ready")
        now = monotonic()
        while self.requests and self.requests[0] <= now - 60:
            self.requests.popleft()
        if self.busy >= self.limit or len(self.requests) >= self.rpm:
            raise HTTPException(429, "busy")
        self.requests.append(now)
        self.busy += 1

    def release(self, future):
        self.busy -= 1
        if not future.cancelled():
            future.exception()  # Consume late errors after an HTTP timeout.


@asynccontextmanager
async def lifespan(app: FastAPI):
    runtime = Runtime()
    app.state.runtime = runtime
    task = asyncio.create_task(runtime.load())
    try:
        yield
    finally:
        await task
        runtime.pool.shutdown(wait=True, cancel_futures=True)


app = FastAPI(lifespan=lifespan, openapi_url=None)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/ready", responses={503: {"description": "Embedding model not ready"}})
async def ready(response: Response):
    if app.state.runtime.model is None:
        response.status_code = 503
        return {"embeddings": False}
    return {"embeddings": True}


@app.post(
    "/internal/v1/embeddings",
    responses={
        401: {"description": "Missing or invalid service token"},
        413: {"description": "Request body exceeds 32 KiB"},
        415: {"description": "Expected application/json"},
        422: {"description": "Invalid batch, duplicate ID or passage exceeds the token limit"},
        429: {"description": "Concurrency or rate limit reached"},
        503: {"description": "Embedding model not ready or inference failed"},
        504: {"description": "Embedding deadline exceeded"},
    },
)
async def embeddings(request: Request):
    runtime: Runtime = request.app.state.runtime
    runtime.admit(request)
    future = None
    try:
        async with asyncio.timeout(runtime.timeout):
            items = await parse_batch(request, runtime.max_batch)
            future = asyncio.get_running_loop().run_in_executor(
                runtime.pool, runtime.model.embed, [item.text for item in items]
            )
            # Native inference may outlive a client. Keep the slot until it actually stops.
            future.add_done_callback(runtime.release)
            vectors = await asyncio.shield(future)
            return {"model": MODEL, "revision": REVISION, "dimension": DIMENSION,
                    "items": [{"id": item.id, "vector": vector}
                              for item, vector in zip(items, vectors, strict=True)]}
    except HTTPException:
        raise
    except TimeoutError:
        raise HTTPException(504, "deadline_exceeded") from None
    except PassageTooLong:
        raise HTTPException(422, "passage_too_long") from None
    except Exception:
        log.error("Embedding request failed")
        raise HTTPException(503, "inference_failed") from None
    finally:
        if future is None:
            runtime.busy -= 1


def bind_host() -> str:
    return os.getenv("AI_BIND_HOST", "").strip() or "127.0.0.1"


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=bind_host(), port=int(os.getenv("PORT", "8080")), access_log=False,
                proxy_headers=False, ws="none")
