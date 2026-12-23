"""Manage resources once per server worker; schema changes run separately."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from sqlalchemy import text

from app.db.session import engine
from app.modules.notifications.realtime import RealtimeHub, configure_hub

logger = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(app: FastAPI):
    hub = RealtimeHub(app.state.settings.redis_url)
    app.state.realtime_hub = hub
    try:
        await hub.start()
        configure_hub(hub)
        Path(app.state.settings.upload_dir).mkdir(parents=True, exist_ok=True)
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        logger.info("Student Forum API started")
        yield
    finally:
        configure_hub(None)
        await hub.stop()
        engine.dispose()
        logger.info("Student Forum API resources released")
