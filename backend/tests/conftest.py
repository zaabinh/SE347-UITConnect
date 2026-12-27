import os

# Tests must never use a developer's or production database.
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
os.environ["APP_ENV"] = "test"
# The same goes for Redis: an empty URL turns it off.
os.environ["REDIS_URL"] = ""
os.environ.setdefault("CORS_ALLOWED_ORIGINS", "http://localhost:3000")
os.environ.setdefault("FRONTEND_URL", "http://localhost:3000")

import app.modules  # noqa: E402,F401 - register relationships across domain models
