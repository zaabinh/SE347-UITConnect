"""Offline contract, indexing and search regressions. No real tokens or external API."""
import asyncio
import json
import secrets
from io import StringIO

import httpx
import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core import config
from app.core.ai_client import AIServiceClient, AIUnavailable, MODEL, REVISION, PassageTooLong, create_client
from app.modules.feed.models import PostEmbedding
from app.modules.feed.search import Document, concept_scores, fold, fuse, pack, similarity
from app.modules.posts.models import Post
from scripts.index_embeddings import reconcile
from scripts.migrate import alembic_config
from test_feed_upload_api import feed_client  # noqa: F401
from test_posts_transactions import posts_db  # noqa: F401


def settings(**changes):
    values = dict(ai_service_enabled=True, semantic_search_enabled=True,
                  ai_service_token=config.SecretStr(secrets.token_hex(32)))
    return config.settings.model_copy(update={**values, **changes})


X = [1.0, 0.0] + [0.0] * 382
Y = [0.0, 1.0] + [0.0] * 382


def response(**changes):
    return {"model": MODEL, "revision": REVISION, "dimension": 384,
            "items": [{"id": "0", "vector": X}], **changes}


@pytest.mark.parametrize("bad", [
    {"model": "other"}, {"revision": "stale"}, {"dimension": 383}, {"items": []},
    {"items": [{"id": "1", "vector": X}]}, {"items": [{"id": "0", "vector": [1]}]},
    {"items": [{"id": "0", "vector": [0]*384}]},
    {"items": [{"id": "0", "vector": [float("nan")]*384}]},
    {"items": [{"id": "0", "vector": [float("inf")]*384}]},
    {"items": [{"id": "0", "vector": ["1"]*384}]},
])
def test_invalid_response(bad):
    async def check():
        transport = httpx.MockTransport(lambda _: httpx.Response(200, content=json.dumps(response(**bad))))
        client = AIServiceClient(settings(), transport=transport)
        with pytest.raises(AIUnavailable):
            await client.embed(["demo"])
        await client.close()
    asyncio.run(check())


def test_off_and_production_transport():
    assert create_client(settings(ai_service_enabled=False)) is None
    assert create_client(settings(app_env="production")) is None
    assert create_client(settings(app_env="staging")) is None
    assert create_client(settings(ai_service_url="http://outside.example")) is None
    assert create_client(settings(ai_service_token=config.SecretStr(""))) is None


def test_transport_deadline_and_cooldown(monkeypatch, caplog):
    calls = []
    clock = [1]
    monkeypatch.setattr("app.core.ai_client.monotonic", lambda: clock[0])
    cfg = settings(ai_timeout_ms=20, ai_failure_limit=1, app_env="production",
                   ai_service_url="https://provider.example")

    async def handler(request):
        assert request.headers["Authorization"] == "Bearer " + cfg.ai_service_token.get_secret_value()
        calls.append(request.url.path)
        if len(calls) == 1:
            await asyncio.sleep(1)
        await asyncio.sleep(0)
        return httpx.Response(200, json=response())

    async def check():
        client = AIServiceClient(cfg, transport=httpx.MockTransport(handler))
        for _ in range(2):
            with pytest.raises(AIUnavailable):
                await client.embed(["private query"])
        assert calls == ["/internal/v1/embeddings"]
        clock[0] += 31
        outcomes = await asyncio.gather(client.embed(["test"]), client.embed(["other"]),
                                        return_exceptions=True)
        assert outcomes[0] == [X]
        assert isinstance(outcomes[1], AIUnavailable)
        assert await client.embed(["normal"]) == [X]
        await client.close()
    asyncio.run(check())
    assert "private query" not in caplog.text
    assert cfg.ai_service_token.get_secret_value() not in caplog.text


class FakeClient:
    def __init__(self, db):
        self.db = db
        self.calls = []

    async def embed(self, texts):
        assert not self.db.in_transaction()
        self.calls.append(texts)
        return [X for _ in texts]


def configure(fixture):
    client, db, viewer, first, second = fixture
    first.title = "Cloud computing"
    second.title = "Điện toán đám mây"
    db.commit()
    for post, vector in ((first, X), (second, Y)):
        db.add(PostEmbedding(post_id=post.id, model_revision=REVISION, vectors=pack([vector]),
                             content_hash=Document(post.id, post.title, post.content).digest))
    db.commit()
    client.app.state.settings = settings()
    client.app.state.ai_client = FakeClient(db)
    return client.app.state.ai_client


def test_cross_language_and_pagination(feed_client):
    client, db, _, first, second = feed_client
    fake = configure(feed_client)
    url = "/api/v1/feed?search=dien%20toan&tag=python&page_size=1"
    result = client.get(url).json()
    assert result["meta"]["total"] == 2
    assert result["items"][0]["id"] == second.id
    assert client.get(url + "&page=2").json()["items"][0]["id"] == first.id
    first.content = "Changed since ranking"
    db.commit()
    assert client.get(url + "&page=2").json()["items"] == []
    assert fake.calls == [["dien toan"]]
    assert client.get("/api/v1/feed?search=unmatched").json()["items"] == []


def test_visibility_rechecked_after_inference(feed_client):
    client, db, _, first, second = feed_client
    fake = configure(feed_client)
    pid = first.id
    factory = sessionmaker(db.get_bind())

    async def hide(texts):
        assert not db.in_transaction()
        with factory.begin() as other:
            other.get(Post, pid).status = "pending"
        return [X]

    fake.embed = hide
    assert client.get("/api/v1/feed?search=semantic-only").json()["items"] == []


@pytest.mark.parametrize("status", [401, 429, 503, 504, 500, "down", "invalid"])
def test_lexical_fallback(feed_client, status):
    client, db, _, first, second = feed_client
    configure(feed_client)

    def handler(request):
        if status == "down":
            raise httpx.ConnectError("network unavailable")
        if status == "invalid":
            return httpx.Response(200, content=b"not JSON")
        return httpx.Response(status)

    service = AIServiceClient(settings(), transport=httpx.MockTransport(handler))
    client.app.state.ai_client = service
    result = client.get("/api/v1/feed", params={"search": "DIEN TOAN"}).json()
    assert [row["id"] for row in result["items"]] == [second.id]
    asyncio.run(service.close())


def test_scoped_flags_and_literal_wildcards(feed_client):
    client, db, _, first, second = feed_client
    fake = configure(feed_client)
    for extra in ("&mode=following", "&mode=trending", "&sort=most-liked", "&sort=most-commented",
                  "&sort=trending", "&tag=missing"):
        assert client.get("/api/v1/feed?search=unmatched" + extra).json()["items"] == []
    assert client.get("/api/v1/feed?search=%20").json()["meta"]["total"] == 2
    client.app.state.settings = settings(semantic_search_enabled=False)
    assert client.get("/api/v1/feed?search=unmatched").json()["items"] == []
    client.app.state.settings = settings(ai_service_enabled=False)
    for term in ["%", "_", "[a]"]:
        assert client.get("/api/v1/feed", params={"search": term}).json()["items"] == []
    assert fake.calls == []


def test_worker_reconciles_edits_hidden_shares_and_revision(feed_client):
    _, db, _, first, second = feed_client
    first_id, second_id = first.id, second.id
    second.original_post_id = first_id
    db.commit()
    factory = sessionmaker(db.get_bind())
    fake = FakeClient(db)
    assert asyncio.run(reconcile(factory, fake)) == (2, 0)
    assert asyncio.run(reconcile(factory, fake)) == (0, 0)
    assert len(fake.calls) == 1
    first.content = "Updated content"
    db.commit()
    assert asyncio.run(reconcile(factory, fake)) == (1, 0)
    db.get(PostEmbedding, second_id).model_revision = "old"
    db.commit()
    assert asyncio.run(reconcile(factory, fake)) == (1, 0)
    first.status = "deleted"
    db.commit()
    assert asyncio.run(reconcile(factory, fake)) == (0, 2)
    assert not db.scalars(select(PostEmbedding)).all()


def test_worker_skips_concurrent_change_and_splits_long_chunks(posts_db):
    db, _, _, _, post = posts_db
    pid = post.id
    factory = sessionmaker(db.get_bind())
    db.rollback()

    async def change(texts):
        with factory.begin() as other:
            other.get(Post, pid).content = "x" * 300
        return [X for _ in texts]

    fake = FakeClient(db)
    fake.embed = change
    assert asyncio.run(reconcile(factory, fake)) == (0, 0)

    async def split(texts):
        if any(len(text) > 128 for text in texts):
            raise PassageTooLong
        return [Y for _ in texts]

    fake.embed = split
    assert asyncio.run(reconcile(factory, fake)) == (1, 0)
    assert similarity(Y, db.get(PostEmbedding, pid).vectors) == pytest.approx(1)


def test_rank_and_corrupt_vectors():
    assert fold("  ĐIỆN   Toán ") == "dien toan"
    assert similarity(X, b"invalid") is None
    assert similarity(X, bytes(1536)) is None
    assert fuse([1, 2], {3: .9, 2: .8, 4: .3}, .474, 60) == [2, 1, 3]


def test_embedding_expand_offline(monkeypatch):
    monkeypatch.setattr(config, "settings", settings(
        database_url="mssql+pyodbc://offline/unused?driver=ODBC+Driver+18+for+SQL+Server"))
    cfg = alembic_config()
    cfg.output_buffer = StringIO()
    assert ScriptDirectory.from_config(cfg).get_current_head() == "20261227_08"
    command.upgrade(cfg, "20261122_03:20261227_05", sql=True)
    ddl = cfg.output_buffer.getvalue()
    assert "CREATE TABLE post_embeddings" in ddl
    assert "VARBINARY(max)" in ddl
    assert "ON DELETE CASCADE" in ddl
    assert "DROP " not in ddl


def test_old_lexical_hits_and_bounded_semantic_scope(feed_client):
    client, db, viewer, first, second = feed_client
    fake = configure(feed_client)
    db.add_all([Post(user_id=viewer.id, title=f"Recent {i}", content="Recent content",
                     status="active", slug=f"recent-{i}") for i in range(201)])
    db.commit()
    url = "/api/v1/feed?search="
    assert client.get(url + "semantic-only").json()["items"] == []
    assert fake.calls == []
    assert client.get(url + "dien%20toan").json()["items"][0]["id"] == second.id
    assert client.get(url + "Recent").json()["meta"]["total"] == 200


def test_missing_index_table_falls_back(feed_client):
    client, db, _, _, second = feed_client
    fake = configure(feed_client)
    PostEmbedding.__table__.drop(db.get_bind())
    result = client.get("/api/v1/feed?search=dien%20toan")
    assert [item["id"] for item in result.json()["items"]] == [second.id]
    assert not fake.calls


def test_concept_support_requires_whole_terms_and_current_vector():
    docs = [Document(1, "SQL Server", ""), Document(2, "NoSQL", ""),
            Document(3, "database", "")]
    scores = {1: .445, 2: .445}
    boosted = concept_scores("CƠ SỞ DỮ LIỆU", docs, scores)
    assert fuse([], boosted, .46, 60) == [1]
    assert concept_scores("piano lessons", docs, scores) == scores
    assert concept_scores("database design", docs, scores) == scores
