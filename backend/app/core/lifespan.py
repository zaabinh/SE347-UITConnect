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

logger = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.ai_client = create_client(app.state.settings)
    try:
        Path(app.state.settings.upload_dir).mkdir(parents=True, exist_ok=True)
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        settings = app.state.settings
        if settings.realtime_enabled:
            await hub.start(authorize, settings.redis_url.get_secret_value(),
                            f"uitconnect:{settings.app_env}:realtime:v1")
        logger.info("Student Forum API started")
        yield
    finally:
        if hub.running:
            await hub.stop()
        if app.state.ai_client is not None:
            await app.state.ai_client.close()
        engine.dispose()
        logger.info("Student Forum API resources released")
