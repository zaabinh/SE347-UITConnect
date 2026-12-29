"""Offline AI moderation regressions. No real provider, token or external request."""
import asyncio
import json
import logging

import httpx
import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.orm import sessionmaker

from app.core.ai_client import AIServiceClient
from app.core.config import Settings
from app.db.session import get_db
from app.factory import create_app
from app.modules.ai.application import MAX_REVIEW_CHARS
from app.modules.ai.limits import FakeUsageLimiter, LimiterUnavailable, QuotaExceeded, create_limiter
from app.modules.auth.dependencies import require_active_verified_user
from app.modules.moderation.models import AdminAuditLog
from app.modules.notifications.models import Notification
from app.modules.posts import application as posts
from app.modules.posts.models import Post
from app.modules.posts.schemas import SharePostRequest
from test_ai_draft import draft, redis_quota, reply, settings, stub_limiter
from test_api_security_v1 import assert_problem, auth, http_api  # noqa: F401
from test_posts_transactions import posts_db  # noqa: F401

SENT = {"title": "Bán đề thi", "content": "Mua  NGAY\nđề thi cuối kỳ", "tags": [], "language": "vi"}


def url(post_id):
    return f"/api/v1/ai/posts/{post_id}/moderation-suggestions"


def flag(**changes):
    return {"category": "other", "quote": "mua ngay đề thi", "explanation": "Mua bán đề thi", **changes}


def review(**changes):
    return {"summary": "Bài rao bán đề thi", "flags": [], "prompt_version": "moderation.v1", "model": "fake-model",
            "usage": {"input_tokens": 10, "output_tokens": 20}, **changes}


def answer(**changes):
    return lambda _: httpx.Response(200, json=review(**changes))


def attach(app, handler, *, limiter=None, **changes):
    app.state.settings = settings(**{"ai_moderation_enabled": True, "ai_draft_enabled": False, **changes})
    app.state.ai_client = AIServiceClient(app.state.settings, transport=httpx.MockTransport(handler))
    app.state.ai_limiter = limiter or FakeUsageLimiter({"moderation": 20, "draft": 5}, 50)
    return app.state.ai_client


def pending(db, author, **changes):
    post = Post(**{"user_id": author.id, "title": SENT["title"], "content": SENT["content"],
                   "status": "pending", **changes})
    db.add(post)
    db.commit()
    return post.id


@pytest.fixture
def api(posts_db):
    db, author, admin, *_ = posts_db
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[require_active_verified_user] = lambda: admin
    client = TestClient(app, raise_server_exceptions=False)
    yield client, db, author, pending(db, author)
    client.close()


# Access and data sent


def test_real_admin_gets_advice_and_nothing_is_decided(http_api):
    client, db, owner, viewer, admin, *_ = http_api
    post_id = pending(db, owner, requested_new_tags=json.dumps(["đề thi"]))
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=review(flags=[flag()]))

    attach(client.app, handler)
    assert_problem(client.post(url(post_id), json={}), 401)
    for user in (owner, viewer):
        assert_problem(client.post(url(post_id), headers=auth(user), json={}), 403)
    assert seen == []
    before = [db.query(model).count() for model in (Post, Notification, AdminAuditLog)]
    response = client.post(url(post_id), headers=auth(admin), json={"language": "en"})
    assert response.status_code == 200, response.text
    assert response.json() == {"summary": "Bài rao bán đề thi", "flags": [flag()], "truncated": False,
                               "prompt_version": "moderation.v1"}
    request, = seen
    assert request.url.path == "/internal/v1/moderation"
    token = client.app.state.settings.ai_service_token.get_secret_value()
    assert request.headers["authorization"] == f"Bearer {token}"
    assert json.loads(request.content) == {**SENT, "tags": ["đề thi"], "language": "en"}
    assert [db.query(model).count() for model in (Post, Notification, AdminAuditLog)] == before
    assert db.get(Post, post_id).status == "pending"


@pytest.mark.parametrize("status,expected,code", [
    ("active", 409, "POST_ALREADY_MODERATED"), ("rejected", 409, "POST_ALREADY_MODERATED"),
    ("deleted", 404, "NOT_FOUND"), (None, 404, "NOT_FOUND"),
])
def test_only_pending_posts_are_sent(api, status, expected, code):
    client, db, author, post_id = api
    calls = []
    limiter = FakeUsageLimiter({"moderation": 20}, 50)
    attach(client.app, lambda request: calls.append(request) or httpx.Response(200, json=review()), limiter=limiter)
    if status:
        db.get(Post, post_id).status = status
        db.commit()
    else:
        post_id += 1000
    assert assert_problem(client.post(url(post_id), json={}), expected)["code"] == code
    assert calls == [] and not limiter.used


@pytest.mark.parametrize("body", [{"language": "fr"}, {"language": None}, {"content": "x"}, []])
def test_invalid_input_costs_nothing(api, body):
    client, _, _, post_id = api
    limiter = FakeUsageLimiter({"moderation": 20}, 50)
    attach(client.app, answer(), limiter=limiter)
    assert assert_problem(client.post(url(post_id), json=body), 422)["code"] == "VALIDATION_ERROR"
    assert_problem(client.post(url("abc"), json={}), 422)
    assert not limiter.used


def review_share(posts_db, caption, edit=lambda content: content, rename=None):
    """Share the original post, optionally edit the share, and return what the AI Service receives."""
    db, author, admin, follower, original = posts_db
    post = db.get(Post, posts.share_post(db, follower, original.id, SharePostRequest(caption=caption)).post_id)
    assert post.status == "pending" and f"@author • Original post #{original.id}" in post.content
    post.content = edit(post.content)
    author.username = rename or author.username
    db.commit()
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[require_active_verified_user] = lambda: admin
    sent = []
    attach(app, lambda request: sent.append(json.loads(request.content)) or httpx.Response(200, json=review()))
    client = TestClient(app, raise_server_exceptions=False)
    response = client.post(url(post.id), json={})
    client.close()
    assert response.status_code == 200, response.text
    assert response.json()["truncated"] is False
    body, = sent
    return body


@pytest.mark.parametrize("edit", [
    lambda content: content, lambda content: content.replace("\n", "\r\n"),
], ids=["as-shared", "windows-newlines"])
def test_shared_post_does_not_reveal_the_original_author(posts_db, edit):
    body = review_share(posts_db, "Đọc thử nhé", edit)
    assert body["title"] == "Shared: Original post" and body["tags"] == ["python"]
    assert body["content"].split() == ["Đọc", "thử", "nhé", "Original", "body"]


@pytest.mark.parametrize("line", [
    "Shared from @x BAN DE THI zalo 0900 • Original post #1",
    "Shared from @BAN_DE_THI_zalo_0900 • Original post #{id}",
    "Shared from @author • Original post #0900123456",
    "Shared from @author • Original post #{id} BAN DE THI",
    "BAN DE THI Shared from @author • Original post #{id}",
    "shared from @AUTHOR • Original post #{id}",
])
@pytest.mark.parametrize("edited", [False, True], ids=["caption", "edited-content"])
def test_author_cannot_hide_text_in_a_fake_credit_line(posts_db, line, edited):
    line = line.format(id=posts_db[4].id)
    text = f"Hay lam\n{line}\nhet"
    body = (review_share(posts_db, "Đọc thử", lambda content: f"{content}\n{text}") if edited
            else review_share(posts_db, text))
    assert text in body["content"]
    assert body["content"].count("Original post #") == 1


def test_share_of_a_share_drops_every_credit_line_but_no_other_text(posts_db):
    db, _, admin, follower, original = posts_db
    first = posts.share_post(db, follower, original.id, SharePostRequest(caption="Lần một")).post_id
    db.get(Post, first).status = "active"
    db.commit()
    fake = f"Shared from @{follower.username} • Original post #{original.id}"
    second = posts.share_post(db, follower, first, SharePostRequest(caption=f"Lần hai\n{fake}")).post_id
    assert db.get(Post, second).content.count("Shared from @") == 3
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[require_active_verified_user] = lambda: admin
    sent = []
    attach(app, lambda request: sent.append(json.loads(request.content)) or httpx.Response(200, json=review()))
    client = TestClient(app, raise_server_exceptions=False)
    assert client.post(url(second), json={}).status_code == 200
    client.close()
    assert [line for line in sent[0]["content"].split("\n") if line] == ["Lần hai", fake, "Lần một", "Original body"]


def test_credit_line_is_sent_when_the_original_author_was_renamed(posts_db):
    # The stored line no longer matches, and sending too much is safer than hiding text from the AI.
    body = review_share(posts_db, "Đọc thử", rename="author_new")
    assert "Shared from @author • Original post" in body["content"]


def test_credit_line_in_an_ordinary_post_is_sent(api):
    client, db, author, _ = api
    line = f"Shared from @{author.username} • Original post #1"
    sent = []
    attach(client.app, lambda request: sent.append(json.loads(request.content)) or httpx.Response(200, json=review()))
    assert client.post(url(pending(db, author, content=line)), json={}).status_code == 200
    assert sent[0]["content"] == line

def test_long_post_is_cut_and_reported(api):
    client, db, author, _ = api
    sent = []
    attach(client.app, lambda request: sent.append(json.loads(request.content)) or httpx.Response(200, json=review()))
    exact = pending(db, author, content="ộ" * MAX_REVIEW_CHARS)
    longer = pending(db, author, content="ộ" * MAX_REVIEW_CHARS + "x")
    many_tags = pending(db, author, requested_new_tags=json.dumps([f"t{number:02}" for number in range(21)]))
    long_tag = pending(db, author, requested_new_tags=json.dumps(["t" * 101, " "]))
    results = [client.post(url(post_id), json={}).json()["truncated"] for post_id in (exact, longer, many_tags, long_tag)]
    assert results == [False, True, True, True]
    assert len(sent[1]["content"]) == MAX_REVIEW_CHARS
    assert len(sent[2]["tags"]) == 20 and sent[3]["tags"] == ["t" * 100]


# Quotes


def test_quotes_must_come_from_the_text_that_was_sent(api):
    client, db, author, _ = api
    post_id = pending(db, author, content="Mua  NGAY\nđề thi" + " " * MAX_REVIEW_CHARS + "phần bị cắt",
                      requested_new_tags=json.dumps(["đề cương"]))
    quotes = ["mua ngay đề thi", "Bán đề thi", "đề cương", "", "không có trong bài", "phần bị cắt"]
    attach(client.app, answer(flags=[flag(quote=quote) for quote in quotes]))
    flags = client.post(url(post_id), json={}).json()["flags"]
    assert [item["quote"] for item in flags] == ["mua ngay đề thi", "Bán đề thi", "đề cương", None, None, None]
    assert all(item["explanation"] == "Mua bán đề thi" for item in flags)


# Changes during the call


@pytest.mark.parametrize("change,status,code", [
    ({"content": "Nội dung đã sửa"}, 409, "AI_CONTEXT_CHANGED"),
    ({"title": "Tiêu đề đã sửa"}, 409, "AI_CONTEXT_CHANGED"),
    ({"requested_new_tags": '["mới"]'}, 409, "AI_CONTEXT_CHANGED"),
    ({"status": "active"}, 409, "POST_ALREADY_MODERATED"),
    ({"status": "deleted"}, 404, "NOT_FOUND"),
    ({"cover_image": "https://example.test/new.png"}, 200, None),
])
def test_advice_about_an_outdated_post_is_dropped(api, change, status, code):
    client, db, _, post_id = api
    other_session = sessionmaker(db.get_bind())

    def handler(_):
        with other_session() as other:
            for name, value in change.items():
                setattr(other.get(Post, post_id), name, value)
            other.commit()
        return httpx.Response(200, json=review())

    limiter = FakeUsageLimiter({"moderation": 20}, 50)
    attach(client.app, handler, limiter=limiter)
    response = client.post(url(post_id), json={})
    assert response.status_code == status, response.text
    assert response.json().get("code") == code
    assert limiter.used.total() == 1


def test_database_connection_is_released_before_the_call(api):
    client, db, _, post_id = api
    states = []

    def handler(_):
        states.append((db.in_transaction(), db.get_bind().pool.checkedout()))
        return httpx.Response(200, json=review())

    attach(client.app, handler)
    assert client.post(url(post_id), json={}).status_code == 200
    assert states == [(False, 0)]


# Switches, quota and failures


def test_disabled_by_default_and_outside_local(api):
    client, _, _, post_id = api
    assert Settings.model_fields["ai_moderation_enabled"].default is False
    assert assert_problem(client.post(url(post_id), json={}), 503)["code"] == "AI_UNAVAILABLE"
    calls = []
    attach(client.app, lambda request: calls.append(request) or httpx.Response(200, json=review()),
           ai_moderation_enabled=False, ai_draft_enabled=True)
    assert_problem(client.post(url(post_id), json={}), 503)
    client.app.state.settings = settings(ai_moderation_enabled=True)
    client.app.state.ai_limiter = create_limiter(settings(app_env="production", ai_moderation_enabled=True))
    assert_problem(client.post(url(post_id), json={}), 503)
    client.app.state.ai_limiter = FakeUsageLimiter({"moderation": 20}, 50)
    client.app.state.ai_client = None
    assert_problem(client.post(url(post_id), json={}), 503)
    assert calls == []


def test_missing_shared_limiter_is_reported(caplog):
    assert create_limiter(settings()).limits == {"draft": 5, "moderation": 20}
    with caplog.at_level(logging.WARNING, logger="uvicorn.error"):
        assert create_limiter(settings(app_env="staging", ai_draft_enabled=False, ai_moderation_enabled=True)) is None
    assert "no shared usage limiter" in caplog.text


def test_production_moderation_counts_in_redis(api):
    client, db, _, post_id = api
    limiter = stub_limiter("ok", ai_moderation_daily_limit=7)
    calls = []
    attach(client.app, lambda request: calls.append(request) or httpx.Response(200, json=review()), limiter=limiter)
    assert client.post(url(post_id), json={}).status_code == 200
    _, _, user_key, total_key, user_limit, *_ = limiter.state.redis_async.calls[0]
    assert ":moderation:" in user_key and total_key.endswith(":total") and user_limit == 7
    limiter.state.redis_async.reply = "user"
    assert assert_problem(client.post(url(post_id), json={}), 429)["code"] == "AI_QUOTA_EXCEEDED"
    limiter.state.redis_async.reply = RedisConnectionError("redis://secret-host")
    response = client.post(url(post_id), json={})
    assert assert_problem(response, 503)["code"] == "AI_UNAVAILABLE"
    assert "secret" not in response.text and len(calls) == 1
    assert db.get(Post, post_id).status == "pending"


def test_real_redis_keeps_feature_quotas_apart_and_shares_the_budget():
    async def check():
        async with redis_quota(1, 3) as (make, _, counts):
            limiter = make()
            limiter.limits["moderation"] = 2
            await limiter.consume("admin", "draft")
            with pytest.raises(QuotaExceeded):
                await limiter.consume("admin", "draft")
            await limiter.consume("admin", "moderation")
            charge = await limiter.consume("admin", "moderation")
            with pytest.raises(LimiterUnavailable):
                await limiter.consume("student", "draft")
            await limiter.refund(charge)
            await limiter.consume("student", "draft")
            assert await counts() == {"2026-12-31:total": 3, "2026-12-31:draft:admin": 1,
                                      "2026-12-31:moderation:admin": 1, "2026-12-31:draft:student": 1}

    asyncio.run(check())


def test_moderation_and_draft_have_separate_quotas_but_one_budget(api):
    client, _, _, post_id = api

    def handler(request):
        return httpx.Response(200, json=draft() if request.url.path.endswith("draft") else review())

    def status(path, body):
        return client.post(path, json=body).status_code

    topic = {"topic": "Kinh nghiệm học Python"}
    attach(client.app, handler, ai_draft_enabled=True, limiter=FakeUsageLimiter({"moderation": 1, "draft": 5}, 50))
    assert status(url(post_id), {}) == 200
    response = client.post(url(post_id), json={})
    assert assert_problem(response, 429)["code"] == "AI_QUOTA_EXCEEDED"
    assert int(response.headers["retry-after"]) > 0
    assert status("/api/v1/ai/drafts", topic) == 200
    client.app.state.ai_limiter = FakeUsageLimiter({"moderation": 5, "draft": 5}, 1)
    assert status("/api/v1/ai/drafts", topic) == 200
    assert assert_problem(client.post(url(post_id), json={}), 503)["code"] == "AI_UNAVAILABLE"


@pytest.mark.parametrize("outcome,status,code,used", [
    (httpx.ConnectError, 503, "AI_UNAVAILABLE", 0), (429, 503, "AI_UNAVAILABLE", 0),
    (503, 503, "AI_UNAVAILABLE", 0), (404, 503, "AI_UNAVAILABLE", 0),
    (httpx.ReadTimeout, 503, "AI_UNAVAILABLE", 1), ("deadline", 503, "AI_UNAVAILABLE", 1),
    (502, 503, "AI_UNAVAILABLE", 1), (504, 503, "AI_UNAVAILABLE", 1),
    (httpx.Response(422, json={"detail": "content_blocked"}), 422, "AI_CONTENT_BLOCKED", 1),
    (httpx.Response(200, content=b"<html>"), 503, "AI_UNAVAILABLE", 1),
    (httpx.Response(200, json=draft()), 503, "AI_UNAVAILABLE", 1),
    (httpx.Response(200, json=review(flags=[flag(category="approve")])), 503, "AI_UNAVAILABLE", 1),
    (httpx.Response(200, json=review(flags=[flag()] * 11)), 503, "AI_UNAVAILABLE", 1),
    (httpx.Response(200, json=review(flags=[flag(explanation=" ")])), 503, "AI_UNAVAILABLE", 1),
    (httpx.Response(200, json=review(summary=" ")), 503, "AI_UNAVAILABLE", 1),
])
def test_failures_leave_the_queue_usable(api, outcome, status, code, used):
    client, db, _, post_id = api
    limiter = FakeUsageLimiter({"moderation": 5}, 50)
    attach(client.app, reply(outcome), limiter=limiter, ai_generation_timeout_ms=200)
    response = client.post(url(post_id), json={})
    assert assert_problem(response, status)["code"] == code
    assert "PRIVATE" not in response.text
    assert limiter.used.total() == used
    decision = client.put(f"/api/v1/admin/posts/{post_id}/moderation", json={"status": "active"})
    assert decision.status_code == 200, decision.text


def test_logs_have_metadata_but_no_post_text(api, caplog):
    client, db, author, _ = api
    post_id = pending(db, author, title="SECRET title", content="SECRET content")
    replies = [httpx.Response(200, json=review(summary="SECRET summary", flags=[flag(quote="SECRET title")])),
               httpx.Response(200, json=review(summary=["SECRET summary"])),
               httpx.Response(502, json={"detail": "SECRET detail"})]
    attach(client.app, lambda _: replies.pop(0))
    with caplog.at_level(logging.DEBUG, logger="uvicorn.error"), caplog.at_level(logging.DEBUG, logger="app"):
        assert [client.post(url(post_id), json={}).status_code for _ in range(3)] == [200, 503, 503]
    assert "AI moderation completed prompt=moderation.v1 model=fake-model input_tokens=10" in caplog.text
    assert "Moderation generation unavailable: HTTP 502" in caplog.text
    assert "SECRET" not in caplog.text
