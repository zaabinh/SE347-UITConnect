"""Manage resources once per server worker; schema changes run separately."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from sqlalchemy import text

from app.db.session import engine
from app.api.v1.realtime import authorize
from app.core.ai_client import create_client
from app.core.realtime import hub
from app.core.redis import RedisHealth, create_async_redis, create_redis, redis_key
from app.modules.posts.tag_suggestions import TagEmbeddings

logger = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Code before `yield` runs at startup and code after it at shutdown.

    The database is required, so startup fails without it. Redis and the AI Service are
    optional: their clients are only created here and connect on first use.
    """
    app.state.ai_client = create_client(app.state.settings)
    tag_client = (create_client(app.state.settings)
                  if app.state.settings.semantic_tag_suggestions_enabled else None)
    app.state.tag_embeddings = TagEmbeddings(tag_client) if tag_client else None
    app.state.redis = create_redis(app.state.settings)
    app.state.redis_async = create_async_redis(app.state.settings)
    app.state.redis_health = RedisHealth()
    try:
        Path(app.state.settings.upload_dir).mkdir(parents=True, exist_ok=True)
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        settings = app.state.settings
        if settings.realtime_enabled:
            await hub.start(authorize, settings.redis_url.get_secret_value(),
                            redis_key(settings, "realtime"))
        logger.info("Student Forum API started")
        yield
    finally:
        if hub.running:
            await hub.stop()
        # Also runs when startup fails above, so no connection is leaked.
        if tag_client is not None:
            await tag_client.close()
        if app.state.ai_client is not None:
            await app.state.ai_client.close()
        if app.state.redis is not None:
            app.state.redis.close()
            await app.state.redis_async.aclose()
        engine.dispose()
        logger.info("Student Forum API resources released")
