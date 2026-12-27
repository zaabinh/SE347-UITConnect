"""Offline AI draft regressions. No real provider, token or external request."""
import ast
import asyncio
import json
import logging
import os
import secrets
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError, OutOfMemoryError
from sqlalchemy.orm import sessionmaker
from starlette.datastructures import State

from app.core import config
from app.core.ai_client import (
    DIMENSION, GENERATION_CONCURRENCY, GENERATION_FAILURE_LIMIT, MODEL, REVISION,
    AINotProcessed, AIServiceClient, AIUnavailable, create_client,
)
from app.core.config import Settings
from app.core.redis import RedisHealth, create_async_redis
from app.db.session import get_db
from app.factory import create_app
from app.modules.ai.application import choose_tags
from app.modules.ai.limits import (
    FakeUsageLimiter, LimiterUnavailable, QuotaExceeded, RedisUsageLimiter, create_limiter, seconds_until_reset,
)
from app.modules.ai.schemas import AIDraftRequest, SuggestedTag
from app.modules.auth.dependencies import require_active_verified_user
from app.modules.posts.models import Post, Tag
from test_api_security_v1 import assert_problem, auth, http_api  # noqa: F401
from test_posts_transactions import posts_db  # noqa: F401

URL = "/api/v1/ai/drafts"
BODY = {"topic": "Kinh nghiệm học Python"}
PAYLOAD = {"topic": "Private topic", "key_points": [], "tone": "neutral", "language": "vi", "allowed_tags": []}


def settings(**changes):
    values = dict(ai_service_enabled=True, ai_draft_enabled=True, app_env="test",
                  ai_service_token=config.SecretStr(secrets.token_hex(32)))
    return config.settings.model_copy(update={**values, **changes})


def draft(**changes):
    return {"title": "Học Python", "content": "Nội dung nháp", "tags": ["python"],
            "prompt_version": "draft.v1", "model": "fake-model",
            "usage": {"input_tokens": 10, "output_tokens": 20}, **changes}


def make_client(handler, **changes):
    return AIServiceClient(settings(**changes), transport=httpx.MockTransport(handler))


def attach(app, handler, *, limiter=None, **changes):
    app.state.settings = settings(**changes)
    app.state.ai_client = AIServiceClient(app.state.settings, transport=httpx.MockTransport(handler))
    app.state.ai_limiter = limiter or FakeUsageLimiter({"draft": 5}, 50)
    return app.state.ai_client


async def call(client, payload=PAYLOAD):
    with client.generation.admit():
        return await client.draft(payload)


async def fail(client, times):
    for _ in range(times):
        with pytest.raises(AIUnavailable):
            await call(client)


@pytest.fixture
def api(posts_db):
    db, _, _, follower, _ = posts_db
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[require_active_verified_user] = lambda: follower
    client = TestClient(app, raise_server_exceptions=False)
    yield client, db, follower
    client.close()


# Public endpoint


def test_real_jwt_draft_maps_tags_and_sends_no_user_data(http_api):
    client, db, owner, *_ = http_api
    db.add_all([Tag(name="python", slug="python"), Tag(name="học tập", slug="hoc-tap")])
    db.commit()
    posts = db.query(Post).count()
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=draft(tags=["học tập", "invented", "python", "python"]))

    attach(client.app, handler)
    response = client.post(URL, headers=auth(owner), json={
        "topic": "  Kinh nghiệm học Python  ", "key_points": [" Làm đồ án "], "tone": "friendly"})
    assert response.status_code == 200, response.text
    tags = {tag.name: tag.id for tag in db.query(Tag)}
    assert response.json() == {
        "title": "Học Python", "content": "Nội dung nháp",
        "suggested_tags": [{"id": tags["học tập"], "name": "học tập", "slug": "hoc-tap"},
                           {"id": tags["python"], "name": "python", "slug": "python"}],
        "prompt_version": "draft.v1",
    }
    request, = seen
    assert request.url.path == "/internal/v1/draft"
    token = client.app.state.settings.ai_service_token.get_secret_value()
    assert request.headers["authorization"] == f"Bearer {token}"
    assert json.loads(request.content) == {
        "topic": "Kinh nghiệm học Python", "key_points": ["Làm đồ án"], "tone": "friendly",
        "language": "vi", "allowed_tags": ["python", "học tập"]}
    assert db.query(Post).count() == posts


def test_requires_completed_active_user(http_api):
    client, db, owner, *_ = http_api
    calls = []
    attach(client.app, lambda request: calls.append(request) or httpx.Response(200, json=draft()))
    assert_problem(client.post(URL, json=BODY), 401)
    headers = auth(owner)
    owner.username = None
    db.commit()
    assert_problem(client.post(URL, headers=headers, json=BODY), 403)
    assert calls == []


@pytest.mark.parametrize("body", [
    {}, {"topic": " abcd "}, {"topic": "x" * 201}, {"topic": None}, {"topic": 12345},
    {**BODY, "key_points": ["x"] * 9}, {**BODY, "key_points": [" "]}, {**BODY, "key_points": ["x" * 301]},
    {**BODY, "key_points": None}, {**BODY, "tone": "angry"}, {**BODY, "language": "fr"}, {**BODY, "model": "other"},
])
def test_invalid_input_costs_nothing(api, body):
    client, _, _ = api
    limiter = FakeUsageLimiter({"draft": 5}, 50)
    calls = []
    attach(client.app, lambda request: calls.append(request) or httpx.Response(200, json=draft()), limiter=limiter)
    assert assert_problem(client.post(URL, json=body), 422)["code"] == "VALIDATION_ERROR"
    assert calls == [] and not limiter.used


def test_unpaired_surrogate_is_a_validation_error(api):
    client, _, _ = api
    attach(client.app, lambda _: httpx.Response(200, json=draft()))
    response = client.post(URL, content=b'{"topic": "hello \\ud800"}', headers={"Content-Type": "application/json"})
    assert_problem(response, 422)


def test_boundary_input_is_accepted(api):
    client, _, _ = api
    attach(client.app, lambda _: httpx.Response(200, json=draft(tags=[])))
    body = {"topic": "ộ" * 200, "key_points": ["ộ" * 300] * 8, "tone": "academic", "language": "en"}
    response = client.post(URL, json=body)
    assert response.status_code == 200 and response.json()["suggested_tags"] == []


def test_disabled_by_default_and_outside_local(api):
    client, _, _ = api
    assert Settings.model_fields["ai_draft_enabled"].default is False
    assert assert_problem(client.post(URL, json=BODY), 503)["code"] == "AI_UNAVAILABLE"
    calls = []
    attach(client.app, lambda request: calls.append(request) or httpx.Response(200, json=draft()),
           ai_draft_enabled=False)
    assert_problem(client.post(URL, json=BODY), 503)
    client.app.state.settings = settings()
    client.app.state.ai_limiter = create_limiter(settings(app_env="production"))
    assert_problem(client.post(URL, json=BODY), 503)
    client.app.state.ai_limiter = FakeUsageLimiter({"draft": 5}, 50)
    client.app.state.ai_client = create_client(settings(ai_service_enabled=False))
    assert_problem(client.post(URL, json=BODY), 503)
    assert calls == []


@pytest.mark.parametrize("failure", [
    401, 413, 429, 500, 502, 503, 504, 302, "invalid_request", "down", "slow", "not_json", "list", "too_large",
    {"title": "abc"}, {"title": None}, {"content": " "}, {"content": "x" * 3001}, {"tags": ["a"] * 6},
    {"usage": {"input_tokens": -1, "output_tokens": 1}}, {"model": "bad\nmodel"}, {"prompt_version": ""},
])
def test_ai_failure_is_503_and_core_keeps_working(api, failure):
    client, _, _ = api

    async def handler(request):
        if isinstance(failure, int):
            return httpx.Response(failure, json={"detail": "PRIVATE provider detail"}, headers={"Location": "/other"})
        if failure == "invalid_request":
            return httpx.Response(422, json={"detail": failure})
        if failure == "down":
            raise httpx.ConnectError("PRIVATE network detail")
        if failure == "slow":
            await asyncio.sleep(5)
        if failure == "not_json":
            return httpx.Response(200, content=b"<html>")
        if failure == "list":
            return httpx.Response(422, json=["content_blocked"])
        if failure == "too_large":
            return httpx.Response(200, json=draft(padding="x" * 130 * 1024))
        return httpx.Response(200, json=draft(**failure))

    attach(client.app, handler, ai_generation_timeout_ms=200)
    response = client.post(URL, json=BODY)
    problem = assert_problem(response, 503)
    assert problem["code"] == "AI_UNAVAILABLE"
    assert "PRIVATE" not in response.text
    assert client.get("/health").status_code == 200
    created = client.post("/api/v1/posts", json={"title": "Đăng bài bình thường", "content": "Nội dung"})
    assert created.status_code == 201, created.text


def test_blocked_content_is_422_and_not_an_outage(api):
    client, _, _ = api
    service = attach(client.app, lambda _: httpx.Response(422, json={"detail": "content_blocked"}))
    service.generation.failures = GENERATION_FAILURE_LIMIT - 1
    problem = assert_problem(client.post(URL, json=BODY), 422)
    assert problem["code"] == "AI_CONTENT_BLOCKED" and "errors" not in problem
    assert service.generation.failures == 0


def test_database_connection_is_released_before_the_call(api):
    client, db, _ = api
    states = []

    def handler(request):
        states.append((db.in_transaction(), db.get_bind().pool.checkedout()))
        return httpx.Response(200, json=draft())

    attach(client.app, handler)
    assert client.post(URL, json=BODY).status_code == 200
    assert states == [(False, 0)]


# Quota


def test_user_quota_returns_429_with_readable_retry_after(api):
    client, _, _ = api
    calls = []
    limiter = FakeUsageLimiter({"draft": 1}, 50, now=lambda: datetime(2026, 12, 25, 23, 59, 30, tzinfo=UTC))
    attach(client.app, lambda request: calls.append(request) or httpx.Response(200, json=draft()), limiter=limiter)
    assert client.post(URL, json=BODY).status_code == 200
    response = client.post(URL, json=BODY, headers={"Origin": "http://localhost:3000"})
    assert assert_problem(response, 429)["code"] == "AI_QUOTA_EXCEEDED"
    assert response.headers["retry-after"] == "30"
    assert "Retry-After" in response.headers["access-control-expose-headers"]
    assert len(calls) == 1


def test_shared_budget_is_503(api):
    client, _, _ = api
    attach(client.app, lambda _: httpx.Response(200, json=draft()), limiter=FakeUsageLimiter({"draft": 5}, 1))
    assert client.post(URL, json=BODY).status_code == 200
    response = client.post(URL, json=BODY)
    assert assert_problem(response, 503)["code"] == "AI_UNAVAILABLE"
    assert "retry-after" not in response.headers


def test_concurrent_requests_cannot_exceed_quota(posts_db):
    db, _, _, follower, _ = posts_db
    user = follower.id
    bind = db.get_bind()
    db.close()
    calls = []

    async def handler(request):
        calls.append(request)
        await asyncio.sleep(0.02)
        return httpx.Response(200, json=draft())

    def session():
        with sessionmaker(bind)() as separate:
            yield separate

    async def check():
        app = create_app()
        app.dependency_overrides[get_db] = session
        app.dependency_overrides[require_active_verified_user] = lambda: type("U", (), {"id": user})()
        attach(app, handler, limiter=FakeUsageLimiter({"draft": 2}, 50))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
            responses = await asyncio.gather(*(client.post(URL, json=BODY) for _ in range(6)))
        assert sorted(response.status_code for response in responses) == [200, 200, 429, 429, 429, 429]

    asyncio.run(check())
    assert len(calls) == 2


def reply(outcome):
    async def handler(request):
        if isinstance(outcome, type):
            raise outcome("PRIVATE network detail")
        if outcome == "deadline":
            await asyncio.sleep(5)
        return outcome if isinstance(outcome, httpx.Response) else httpx.Response(outcome)
    return handler


@pytest.mark.parametrize("outcome", [
    httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout, 401, 413, 415, 429, 503,
    httpx.Response(422, json={"detail": "invalid_request"}),
])
def test_use_is_returned_when_the_ai_service_never_processed_it(api, outcome):
    client, _, _ = api
    limiter = FakeUsageLimiter({"draft": 1}, 1)
    attach(client.app, reply(outcome), limiter=limiter)
    assert assert_problem(client.post(URL, json=BODY), 503)["code"] == "AI_UNAVAILABLE"
    assert limiter.used.total() == 0
    attach(client.app, reply(httpx.Response(200, json=draft())), limiter=limiter)
    assert client.post(URL, json=BODY).status_code == 200
    assert assert_problem(client.post(URL, json=BODY), 429)["code"] == "AI_QUOTA_EXCEEDED"


@pytest.mark.parametrize("outcome", [
    httpx.ReadTimeout, httpx.WriteTimeout, httpx.ReadError, httpx.WriteError, httpx.RemoteProtocolError,
    "deadline", 500, 502, 504,
    httpx.Response(200, content=b"<html>"), httpx.Response(200, json=draft(title="abc")),
    httpx.Response(422, json={"detail": "content_blocked"}),
])
def test_use_is_kept_when_tokens_may_have_been_spent(api, outcome):
    client, _, _ = api
    limiter = FakeUsageLimiter({"draft": 1}, 50)
    attach(client.app, reply(outcome), limiter=limiter, ai_generation_timeout_ms=200)
    assert client.post(URL, json=BODY).status_code in {422, 503}
    assert limiter.used.total() == 1
    assert assert_problem(client.post(URL, json=BODY), 429)["code"] == "AI_QUOTA_EXCEEDED"


def test_users_refused_by_a_busy_ai_service_keep_their_use(posts_db):
    db, *_ = posts_db
    bind = db.get_bind()
    db.close()
    running = 0

    async def handler(request):
        nonlocal running
        if running >= 3:
            return httpx.Response(429, json={"detail": "busy"})
        running += 1
        await asyncio.sleep(0.05)
        running -= 1
        return httpx.Response(200, json=draft())

    def session():
        with sessionmaker(bind)() as separate:
            yield separate

    def current_user(request: Request):
        return type("U", (), {"id": request.headers["x-user"]})()

    async def check():
        app = create_app()
        app.dependency_overrides[get_db] = session
        app.dependency_overrides[require_active_verified_user] = current_user
        limiter = FakeUsageLimiter({"draft": 5}, 50)
        attach(app, handler, limiter=limiter)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
            responses = await asyncio.gather(*(
                client.post(URL, json=BODY, headers={"X-User": str(user)}) for user in range(8)))
        for user, response in enumerate(responses):
            assert limiter.used["draft", str(user)] == (1 if response.status_code == 200 else 0)
        assert sorted(response.status_code for response in responses) == [200] * 3 + [503] * 5
        assert limiter.used.total() == 3

    asyncio.run(check())


def test_refused_connection_on_a_real_socket_costs_nothing():
    async def check():
        server = await asyncio.start_server(lambda *_: None, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        server.close()
        await server.wait_closed()
        client = AIServiceClient(settings(ai_service_url=f"http://127.0.0.1:{port}"))
        with pytest.raises(AINotProcessed):
            await call(client)
        await client.close()

    asyncio.run(check())


def test_failed_refund_is_still_503(api):
    class BrokenRefund(FakeUsageLimiter):
        async def refund(self, charge):
            raise LimiterUnavailable

    client, _, _ = api
    attach(client.app, reply(429), limiter=BrokenRefund({"draft": 5}, 50))
    assert assert_problem(client.post(URL, json=BODY), 503)["code"] == "AI_UNAVAILABLE"


def test_refund_returns_both_counters_but_never_credits_a_new_day():
    clock = [datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC)]
    limiter = FakeUsageLimiter({"draft": 1}, 1, now=lambda: clock[0])

    async def check():
        await limiter.refund(await limiter.consume("a", "draft"))
        charge = await limiter.consume("b", "draft")
        clock[0] = datetime(2027, 1, 1, tzinfo=UTC)
        await limiter.consume("b", "draft")
        await limiter.refund(charge)
        assert limiter.used.total() == 1
        with pytest.raises(QuotaExceeded):
            await limiter.consume("b", "draft")

    asyncio.run(check())


def test_limiter_counts_per_user_and_resets_at_utc_midnight():
    clock = [datetime(2026, 12, 31, 12, tzinfo=UTC)]
    limiter = FakeUsageLimiter({"draft": 2}, 3, now=lambda: clock[0])

    async def check():
        await limiter.consume("a", "draft")
        await limiter.consume("a", "draft")
        with pytest.raises(QuotaExceeded) as error:
            await limiter.consume("a", "draft")
        assert error.value.retry_after == 12 * 3600
        await limiter.consume("b", "draft")
        with pytest.raises(LimiterUnavailable):
            await limiter.consume("c", "draft")
        assert limiter.used.total() == 3
        clock[0] = datetime(2027, 1, 1, tzinfo=UTC)
        await limiter.consume("a", "draft")
        assert limiter.used.total() == 1

    asyncio.run(check())
    assert seconds_until_reset(datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=UTC)) == 1
    assert seconds_until_reset(datetime(2026, 12, 31, tzinfo=UTC)) == 86400


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_in_memory_limiter_is_local_only(environment, caplog):
    assert isinstance(create_limiter(settings(app_env="development")), FakeUsageLimiter)
    assert create_limiter(settings(app_env=environment, ai_draft_enabled=False)) is None
    assert caplog.records == []
    with caplog.at_level(logging.WARNING, logger="uvicorn.error"):
        assert create_limiter(settings(app_env=environment)) is None
    assert "no shared usage limiter" in caplog.text


# Shared client


# Shared Redis limiter


@asynccontextmanager
async def redis_quota(user_limit, global_limit):
    """Build limiters on a real, empty Redis namespace; each call to `make` is another API instance.

    Counting happens in Lua inside Redis, so a Python fake would not test it.
    """
    url = os.getenv("TEST_REDIS_URL")
    if not url:
        pytest.skip("TEST_REDIS_URL is not set")
    values = settings(app_env=f"test-{uuid4()}", redis_url=config.SecretStr(url))
    clock = [datetime(2026, 12, 31, 12, tzinfo=UTC)]
    clients = []

    def make():
        # A longer timeout than in production keeps a slow CI runner from failing the test.
        clients.append(create_async_redis(values, socket_timeout=5))
        state = State({"redis_async": clients[-1], "redis_health": RedisHealth()})
        return RedisUsageLimiter({"draft": user_limit}, global_limit, values, state, now=lambda: clock[0])

    async def counts():
        return {key.split(":v1:")[1]: int(await clients[0].get(key))
                async for key in clients[0].scan_iter(f"uitconnect:{values.app_env}:*")}

    try:
        yield make, clock, counts
    finally:
        async for key in clients[0].scan_iter(f"uitconnect:{values.app_env}:*"):
            await clients[0].delete(key)
        for client in clients:
            await client.aclose()


def test_redis_counts_per_user_and_shared_budget_and_resets_at_utc_midnight():
    async def check():
        async with redis_quota(2, 3) as (make, clock, counts):
            limiter = make()
            await limiter.consume("a", "draft")
            await limiter.consume("a", "draft")
            with pytest.raises(QuotaExceeded) as error:
                await limiter.consume("a", "draft")
            assert error.value.retry_after == 12 * 3600
            await make().consume("b", "draft")
            with pytest.raises(LimiterUnavailable):
                await limiter.consume("c", "draft")
            # A refused use changes neither counter.
            assert await counts() == {"2026-12-31:total": 3, "2026-12-31:draft:a": 2, "2026-12-31:draft:b": 1}
            clock[0] = datetime(2027, 1, 1, tzinfo=UTC)
            await limiter.consume("a", "draft")
            assert (await counts())["2027-01-01:total"] == 1

    asyncio.run(check())


@pytest.mark.parametrize("user_limit,global_limit,users,expected", [
    (5, 50, ["same"] * 20, 5), (5, 7, [f"user-{n}" for n in range(20)], 7),
], ids=["one-user", "shared-budget"])
def test_redis_limits_hold_across_concurrent_api_instances(user_limit, global_limit, users, expected):
    async def check():
        async with redis_quota(user_limit, global_limit) as (make, _, counts):
            instances = [make(), make()]
            results = await asyncio.gather(*(instances[n % 2].consume(user, "draft") for n, user in enumerate(users)),
                                           return_exceptions=True)
            assert sum(not isinstance(result, Exception) for result in results) == expected
            assert {type(result) for result in results if isinstance(result, Exception)} <= {
                QuotaExceeded, LimiterUnavailable}
            assert (await counts())["2026-12-31:total"] == expected

    asyncio.run(check())


def test_redis_refund_returns_both_counters_to_their_own_day():
    async def check():
        async with redis_quota(1, 1) as (make, clock, counts):
            limiter = make()
            await limiter.refund(await limiter.consume("a", "draft"))
            charge = await limiter.consume("b", "draft")
            clock[0] += timedelta(days=1)
            await limiter.consume("b", "draft")
            await limiter.refund(charge)
            assert await counts() == {"2026-12-31:total": 0, "2026-12-31:draft:a": 0, "2026-12-31:draft:b": 0,
                                      "2027-01-01:total": 1, "2027-01-01:draft:b": 1}

    asyncio.run(check())


def test_redis_counters_expire_and_never_become_negative():
    async def check():
        async with redis_quota(5, 50) as (make, _, counts):
            limiter = make()
            charge = await limiter.consume("a", "draft")
            client = limiter.state.redis_async
            keys = [key async for key in client.scan_iter(f"uitconnect:{limiter.settings.app_env}:*")]
            assert len(keys) == 2
            for key in keys:
                assert 86400 < await client.ttl(key) <= 2 * 86400
            # Redis restarted between the charge and the refund, so the counters are gone.
            await client.delete(*keys)
            await limiter.refund(charge)
            assert await counts() == {}

    asyncio.run(check())


class StubRedis:
    """Answer every script with one reply, or raise it."""

    def __init__(self, reply):
        self.reply, self.calls = reply, []

    async def eval(self, *args):
        self.calls.append(args)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def stub_limiter(reply, **changes):
    values = settings(app_env="production", redis_url=config.SecretStr("redis://redis:6379/0"), **changes)
    state = State({"redis_async": StubRedis(reply), "redis_health": RedisHealth()})
    limiter = create_limiter(values, state)
    assert isinstance(limiter, RedisUsageLimiter)
    return limiter


def test_production_draft_works_with_the_redis_limiter(api):
    client, _, follower = api
    limiter = stub_limiter("ok")
    attach(client.app, lambda _: httpx.Response(200, json=draft()), limiter=limiter)
    assert client.post(URL, json=BODY).status_code == 200
    script, key_count, *keys = limiter.state.redis_async.calls[0][:4]
    assert key_count == 2 and all(key.startswith("uitconnect:production:ai-quota:v1:") for key in keys)
    assert keys[0].endswith(f":draft:{follower.id}") and follower.email not in str(keys)

    limiter.state.redis_async.reply = "user"
    response = client.post(URL, json=BODY)
    assert assert_problem(response, 429)["code"] == "AI_QUOTA_EXCEEDED"
    assert 1 <= int(response.headers["Retry-After"]) <= 86400


@pytest.mark.parametrize("reply,pauses", [
    (RedisConnectionError("redis://secret-host"), True), (OutOfMemoryError("secret detail"), False),
], ids=["down", "memory-full"])
def test_redis_problem_stops_generation_but_not_the_api(api, caplog, reply, pauses):
    client, *_ = api
    calls = []
    limiter = stub_limiter(reply)
    attach(client.app, lambda request: calls.append(request) or httpx.Response(200, json=draft()), limiter=limiter)
    for _ in range(2):
        assert assert_problem(client.post(URL, json=BODY), 503)["code"] == "AI_UNAVAILABLE"
    assert calls == [] and client.get("/health").status_code == 200
    # An outage is not retried by every request. A full Redis still serves its other users.
    assert len(limiter.state.redis_async.calls) == (1 if pauses else 2)
    assert limiter.state.redis_health.available() is not pauses
    assert "secret" not in caplog.text


def test_failed_redis_refund_is_reported_as_unavailable():
    async def check():
        limiter = stub_limiter("ok")
        charge = await limiter.consume("a", "draft")
        limiter.state.redis_async.reply = RedisConnectionError("down")
        with pytest.raises(LimiterUnavailable):
            await limiter.refund(charge)

    asyncio.run(check())


def test_app_uses_the_redis_limiter_in_production(monkeypatch):
    monkeypatch.setattr("app.factory.settings", settings(
        app_env="production", redis_url=config.SecretStr("redis://redis:6379/0")))
    app = create_app()
    assert isinstance(app.state.ai_limiter, RedisUsageLimiter)
    # Startup has not created the Redis client yet: refuse, do not crash.
    with pytest.raises(LimiterUnavailable):
        asyncio.run(app.state.ai_limiter.consume("a", "draft"))


def test_generation_cooldown_then_single_probe(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr("app.core.ai_client.monotonic", lambda: clock[0])
    healthy = False
    calls = []

    async def handler(request):
        calls.append(request)
        await asyncio.sleep(0.01)
        return httpx.Response(200, json=draft()) if healthy else httpx.Response(502)

    async def check():
        nonlocal healthy
        client = make_client(handler)
        await fail(client, GENERATION_FAILURE_LIMIT)
        assert len(calls) == GENERATION_FAILURE_LIMIT
        await fail(client, 1)
        assert len(calls) == GENERATION_FAILURE_LIMIT
        clock[0] += client.cooldown
        await fail(client, 1)
        assert len(calls) == GENERATION_FAILURE_LIMIT + 1
        await fail(client, 1)
        assert len(calls) == GENERATION_FAILURE_LIMIT + 1
        clock[0] += client.cooldown
        healthy = True
        results = await asyncio.gather(call(client), call(client), return_exceptions=True)
        assert [type(result) for result in results].count(AIUnavailable) == 1
        assert len(calls) == GENERATION_FAILURE_LIMIT + 2
        await asyncio.gather(*(call(client) for _ in range(GENERATION_CONCURRENCY)))
        await client.close()

    asyncio.run(check())


def test_cooldown_and_full_service_cost_no_quota(api):
    client, _, _ = api
    limiter = FakeUsageLimiter({"draft": 50}, 50)
    service = attach(client.app, lambda _: httpx.Response(502), limiter=limiter)
    for _ in range(GENERATION_FAILURE_LIMIT + 3):
        assert client.post(URL, json=BODY).status_code == 503
    assert limiter.used.total() == GENERATION_FAILURE_LIMIT
    service.generation.succeeded()
    service.generation.active = GENERATION_CONCURRENCY
    assert client.post(URL, json=BODY).status_code == 503
    assert limiter.used.total() == GENERATION_FAILURE_LIMIT


def test_generation_and_embedding_fail_independently():
    down = "/internal/v1/draft"
    vector = [1.0] + [0.0] * (DIMENSION - 1)

    def handler(request):
        if request.url.path == down:
            return httpx.Response(503)
        if request.url.path == "/internal/v1/draft":
            return httpx.Response(200, json=draft())
        return httpx.Response(200, json={"model": MODEL, "revision": REVISION, "dimension": DIMENSION,
                                         "items": [{"id": "0", "vector": vector}]})

    async def check():
        nonlocal down
        client = make_client(handler)
        await fail(client, GENERATION_FAILURE_LIMIT)
        assert await client.embed(["demo"]) == [vector]
        await client.close()
        down = "/internal/v1/embeddings"
        client = make_client(handler)
        for _ in range(client.failure_limit + 1):
            with pytest.raises(AIUnavailable):
                await client.embed(["demo"])
        assert (await call(client)).title == "Học Python"
        await client.close()

    asyncio.run(check())


def test_slow_drafts_fill_only_generation_slots():
    vector = [1.0] + [0.0] * (DIMENSION - 1)

    async def check():
        release = asyncio.Event()

        async def handler(request):
            if request.url.path == "/internal/v1/draft":
                await release.wait()
                return httpx.Response(200, json=draft())
            return httpx.Response(200, json={"model": MODEL, "revision": REVISION, "dimension": DIMENSION,
                                             "items": [{"id": "0", "vector": vector}]})

        client = make_client(handler)
        running = [asyncio.create_task(call(client)) for _ in range(GENERATION_CONCURRENCY)]
        await asyncio.sleep(0.01)
        await fail(client, 1)
        assert client.generation.failures == 0
        assert await client.embed(["demo"]) == [vector]
        cancelled = running.pop()
        cancelled.cancel()
        with pytest.raises(asyncio.CancelledError):
            await cancelled
        assert client.generation.active == GENERATION_CONCURRENCY - 1 and client.generation.failures == 0
        release.set()
        assert len(await asyncio.gather(*running)) == GENERATION_CONCURRENCY - 1
        assert client.generation.active == 0
        await client.close()
        assert client.http.is_closed and client.generation_http.is_closed

    asyncio.run(check())


def test_slow_drafts_leave_real_connections_for_embeddings():
    """Uses a loopback socket because MockTransport has no connection pool."""
    vector = [1.0] + [0.0] * (DIMENSION - 1)

    async def check():
        release = asyncio.Event()
        waiting = 0

        async def serve(reader, writer):
            nonlocal waiting
            head = (await reader.readuntil(b"\r\n\r\n")).decode().lower()
            await reader.readexactly(int(head.split("content-length: ")[1].split("\r\n")[0]))
            if head.startswith("post /internal/v1/draft "):
                waiting += 1
                await release.wait()
                body = draft()
            else:
                body = {"model": MODEL, "revision": REVISION, "dimension": DIMENSION,
                        "items": [{"id": "0", "vector": vector}]}
            data = json.dumps(body).encode()
            writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: %d\r\n\r\n" % len(data) + data)
            await writer.drain()
            writer.close()

        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        client = AIServiceClient(settings(ai_service_url=f"http://127.0.0.1:{port}"))
        running = [asyncio.create_task(call(client)) for _ in range(GENERATION_CONCURRENCY)]
        async with asyncio.timeout(5):
            while waiting < GENERATION_CONCURRENCY:
                await asyncio.sleep(0.01)
        assert await client.embed(["demo"]) == [vector]
        release.set()
        assert len(await asyncio.gather(*running)) == GENERATION_CONCURRENCY
        await client.close()
        server.close()

    asyncio.run(check())


def test_generation_has_its_own_deadline():
    async def handler(request):
        await asyncio.sleep(0.05)
        return httpx.Response(200, json=draft())

    async def check():
        client = make_client(handler, ai_timeout_ms=1)
        assert (await call(client)).content == "Nội dung nháp"
        await client.close()

    asyncio.run(check())


def test_logs_have_metadata_but_no_content_or_token(api, caplog):
    client, _, _ = api
    replies = [httpx.Response(200, json=draft(title="SECRET title", content="SECRET content")),
               httpx.Response(200, json=draft(title="SECRET title", content=["SECRET content"])),
               httpx.Response(422, json={"detail": "content_blocked"}),
               httpx.Response(502, json={"detail": "SECRET detail"})]
    attach(client.app, lambda _: replies.pop(0))
    token = client.app.state.settings.ai_service_token.get_secret_value()
    with caplog.at_level(logging.DEBUG):
        for _ in range(4):
            client.post(URL, json={"topic": "SECRET topic", "key_points": ["SECRET point"]})
    text = "\n".join(record.getMessage() + str(record.exc_info or "") for record in caplog.records)
    assert replies == []
    assert "prompt=draft.v1 model=fake-model input_tokens=10 output_tokens=20" in text
    assert "Draft generation unavailable: HTTP 502" in text
    assert "SECRET" not in text and token not in text


# Tags and module boundary


def test_large_catalog_sends_named_tags_first():
    tags = [SuggestedTag(id=number, name=f"tag {number:03}", slug=f"tag-{number:03}") for number in range(150)]
    tags += [SuggestedTag(id=900, name="web", slug="web"), SuggestedTag(id=901, name="học máy", slug="hoc-may"),
             SuggestedTag(id=902, name=" ", slug="blank")]
    request = AIDraftRequest(topic="Đồ án Web cuối kỳ", key_points=["Dùng học máy"])
    chosen = choose_tags(tags, request)
    assert len(chosen) == 100
    assert list(chosen)[:3] == ["web", "học máy", "tag 000"]
    assert chosen["học máy"].id == 901


def test_no_other_module_imports_ai():
    modules = Path(__file__).resolve().parents[1] / "app" / "modules"
    violations = []
    for path in modules.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [node.module or ""] if isinstance(node, ast.ImportFrom) else (
                [alias.name for alias in node.names] if isinstance(node, ast.Import) else [])
            inside = path.is_relative_to(modules / "ai")
            if not inside and any(name.startswith("app.modules.ai") for name in names):
                violations.append(str(path))
            if inside and any(name.endswith((".repository", ".service")) for name in names):
                violations.append(str(path))
    assert violations == []
