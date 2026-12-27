"""Private FastAPI runtime shared by AI capabilities. No CoreAPI or DB imports."""
import asyncio
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from time import monotonic

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

import generation
from artifacts import MODEL, REVISION
from providers import ModelProvider, create_provider
from runtime import Capability, read_json, service_auth, setting
from embeddings import DIMENSION, MAX_BATCH, MiniLM, PassageTooLong

log = logging.getLogger("uvicorn.error")
BODY_BYTES = 32 * 1024


class Passage(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(pattern=r"^[A-Za-z0-9_.:-]{1,64}$")
    text: str = Field(min_length=1, max_length=1024)


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[Passage] = Field(min_length=1, max_length=MAX_BATCH)


async def parse_batch(request: Request, max_batch: int) -> list[Passage]:
    data = await read_json(request, BODY_BYTES)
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
        self.auth = service_auth()
        self.embeddings = Capability("AI_EMBEDDING", active=True, timeout_ms=1000, limit=1, rpm=120)
        self.generation = Capability("AI_GENERATION", active=False, timeout_ms=15000, limit=3, rpm=20)
        self.max_batch = setting("AI_MAX_BATCH", MAX_BATCH, MAX_BATCH)
        self.embedding_pool = ThreadPoolExecutor(max_workers=self.embeddings.limit)
        self.model: MiniLM | None = None
        self.max_output_tokens = setting("AI_GENERATION_MAX_OUTPUT_TOKENS", 2048, 8192, 256)
        self.provider: ModelProvider | None = None

    def start_generation(self):
        if not self.generation.enabled:
            return
        try:
            self.provider = create_provider()
            self.generation.ready = True
            log.info("Generation provider ready")
        except Exception:
            log.error("Generation initialization failed, check AI_GENERATION_PROVIDER, GEMINI_API_KEY and GEMINI_MODEL")

    async def stop_generation(self):
        self.generation.ready = False
        if self.provider is not None:
            await self.provider.close()

    async def load(self):
        if not self.embeddings.enabled:
            return
        start = monotonic()
        try:
            self.model = await asyncio.get_running_loop().run_in_executor(
                self.embedding_pool, MiniLM, setting("ORT_THREADS", 1, 4),
                setting("AI_CACHE_ENTRIES", 512, 4096, 0), setting("AI_CACHE_TTL", 300, 3600)
            )
            self.embeddings.ready = True
            log.info("Embedding model ready load_ms=%d", 1000 * (monotonic() - start))
        except Exception:
            log.error("Embedding initialization failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    runtime = Runtime()
    app.state.runtime = runtime
    runtime.start_generation()
    task = asyncio.create_task(runtime.load())
    try:
        yield
    finally:
        await task
        runtime.embedding_pool.shutdown(wait=True, cancel_futures=True)
        await runtime.stop_generation()


app = FastAPI(lifespan=lifespan, openapi_url=None)
app.include_router(generation.router)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/ready", responses={503: {"description": "No enabled capability is ready"}})
async def ready(response: Response):
    runtime: Runtime = app.state.runtime
    capabilities = {"embeddings": runtime.embeddings, "generation": runtime.generation}
    available = {name: service.available for name, service in capabilities.items()}
    disabled = [name for name, service in capabilities.items() if not service.enabled]
    if not any(available.values()):
        response.status_code = 503
        status = "unavailable"
    elif any(service.enabled and not service.ready for service in capabilities.values()):
        status = "degraded"
    else:
        status = "ready"
    return {**available, "disabled": disabled, "status": status}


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
    try:
        async with runtime.embeddings.admit(request) as slot:
            items = await parse_batch(request, runtime.max_batch)
            vectors = await slot.run_native(runtime.embedding_pool, runtime.model.embed, [item.text for item in items])
            return {"model": MODEL, "revision": REVISION, "dimension": DIMENSION,
                    "items": [{"id": item.id, "vector": vector}
                              for item, vector in zip(items, vectors, strict=True)]}
    except HTTPException:
        raise
    except PassageTooLong:
        raise HTTPException(422, "passage_too_long") from None
    except Exception:
        log.error("Embedding request failed")
        raise HTTPException(503, "inference_failed") from None


def bind_host() -> str:
    return os.getenv("AI_BIND_HOST", "").strip() or "127.0.0.1"


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=bind_host(), port=int(os.getenv("PORT", "8080")), access_log=False,
                proxy_headers=False, ws="none")
