"""Reconcile the disposable semantic index in bounded pages outside user requests."""
import argparse
import asyncio
import logging

from app.core.ai_client import AIServiceClient, AIUnavailable, PassageTooLong, REVISION, create_client
from app.core.config import settings
from app.db.session import SessionLocal
from app.db.uow import UnitOfWork
from app.modules.feed import repository
from app.modules.feed.search import Document, MAX_CHUNKS, pack

log = logging.getLogger(__name__)


async def encode(client: AIServiceClient, passages: list[str]) -> bytes:
    # MiniLM counts subword tokens. Only split on the explicit 422 token-budget signal.
    for _ in range(4):
        try:
            return pack(await client.embed(passages))
        except PassageTooLong:
            shorter = []
            for text in passages:
                mid = len(text) // 2
                shorter.extend(piece.strip() for piece in (text[:mid], text[mid:]) if piece.strip())
            passages = shorter if len(shorter) <= MAX_CHUNKS else shorter[:4] + shorter[-4:]
    raise PassageTooLong


async def encode_documents(client: AIServiceClient, docs: list[Document]) -> dict[int, bytes]:
    chunks = {doc.id: doc.passages() for doc in docs}
    groups = []
    pending = []
    for pid, pieces in chunks.items():
        if not pieces:
            continue
        if sum(len(chunks[key]) for key in pending) + len(pieces) > MAX_CHUNKS:
            groups.append(pending)
            pending = []
        pending.append(pid)
    if pending:
        groups.append(pending)
    results = {}
    for group in groups:
        texts = [text for pid in group for text in chunks[pid]]
        try:
            vectors = iter(await client.embed(texts))
            for pid in group:
                results[pid] = pack([next(vectors) for _ in chunks[pid]])
        except PassageTooLong:
            for pid in group:
                results[pid] = await encode(client, chunks[pid])
    return results


def store(factory, pid: int, digest: str | None = None, blob: bytes | None = None) -> bool:
    with factory() as db, UnitOfWork(db) as uow:
        uow.lock(f"post:{pid}")
        return repository.apply_index(db, pid, REVISION, digest, blob)


async def reconcile(factory, client: AIServiceClient) -> tuple[int, int]:
    after = written = removed = 0
    while True:
        with factory() as db:
            after, changed, stale = repository.index_page(db, after, REVISION)
        if after is None:
            return written, removed
        for pid in stale:
            removed += store(factory, pid)
        # No open session or transaction during remote inference.
        blobs = await encode_documents(client, changed)
        for doc in changed:
            if doc.id in blobs:
                written += store(factory, doc.id, doc.digest, blobs[doc.id])


async def run(interval: int) -> int:
    if not (settings.ai_service_enabled and settings.embedding_precompute_enabled):
        log.warning("Embedding precompute disabled")
        return 0
    client = create_client(settings)
    if client is None:
        return 1
    try:
        while True:
            try:
                written, removed = await reconcile(SessionLocal, client)
                log.info("Index updated=%d removed=%d", written, removed)
            except AIUnavailable:
                log.warning("Index refresh deferred")
                if not interval:
                    return 1
            if not interval:
                return 0
            await asyncio.sleep(interval)
    finally:
        await client.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--interval", type=int, default=0, help="Seconds between scans, 0 for one pass")
    args = parser.parse_args()
    if args.interval < 0:
        parser.error("interval must be nonnegative")
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(asyncio.run(run(args.interval)))
