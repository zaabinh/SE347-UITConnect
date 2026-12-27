"""Short-lived shared results in Redis. The database always stays the source of truth."""

import json
import logging
from collections.abc import Callable
from hashlib import sha256
from typing import Any

from redis.exceptions import RedisError, ResponseError
from starlette.datastructures import State

from app.core.redis import redis_key

logger = logging.getLogger(__name__)


def cached_json(state: State | None, area: str, parts: tuple, load: Callable[[], Any], *, seconds: int = 60) -> Any:
    """Return the stored JSON value, or run `load` and store its result for `seconds`.

    `state` is `app.state`; None skips the cache. Redis problems never reach the caller: `load`
    runs instead. The result is shared by all users, so it must not depend on the viewer.
    `parts` is hashed into the key because it can contain text typed by a user.
    """
    client = getattr(state, "redis", None)
    if client is None:
        return load()
    digest = sha256(json.dumps(parts).encode()).hexdigest()
    key = redis_key(state.settings, area, digest)
    stored = _call(state.redis_health, lambda: client.get(key))
    if stored is not None:
        try:
            return json.loads(stored)
        except ValueError:
            logger.warning("Ignoring a broken cache value in %s", area)
    value = load()
    _call(state.redis_health, lambda: client.set(key, json.dumps(value), ex=seconds))
    return value


def _call(health, command: Callable[[], Any]) -> Any:
    """Run one Redis command, or return None if Redis is paused or the command fails."""
    if not health.available():
        return None
    try:
        result = command()
    except ResponseError as error:
        # Redis answered, for example that its memory is full. That is not an outage, so
        # other features that share this health state keep using Redis.
        health.success()
        logger.warning("Redis rejected a cache command: %s", type(error).__name__)
        return None
    except RedisError as error:
        health.failure(error)
        return None
    health.success()
    return result
