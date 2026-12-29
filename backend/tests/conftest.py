import os

import pytest

# Tests must never use a developer's or production database.
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
os.environ["APP_ENV"] = "test"
# The same goes for Redis: an empty URL turns it off.
os.environ["REDIS_URL"] = ""
# And for R2: a developer's .env may hold real buckets and keys.
os.environ["R2_ENABLED"] = "false"
os.environ.setdefault("CORS_ALLOWED_ORIGINS", "http://localhost:3000")
os.environ.setdefault("FRONTEND_URL", "http://localhost:3000")

import app.modules  # noqa: E402,F401 - register relationships across domain models
from app.core.rate_limit import memory_limiter  # noqa: E402 - settings need the values above


@pytest.fixture(autouse=True)
def fresh_rate_limits():
    """Requests made by one test must not count against the next one."""
    memory_limiter.reset()
