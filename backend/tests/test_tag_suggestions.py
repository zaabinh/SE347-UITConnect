import asyncio
import secrets

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core.ai_client import AIServiceClient, AIUnavailable, REVISION
from app.core.config import SecretStr, settings
from app.db.session import get_db
from app.modules.auth.dependencies import get_current_user
from app.modules.posts.models import Tag
from app.modules.posts.router import tag_router
from app.modules.posts.tag_suggestions import TagEmbeddings, draft_parts
from test_posts_transactions import posts_db  # noqa: F401

URL = "/api/v1/tags/suggestions"


@pytest.fixture
def editor(posts_db):
    db, author, *_ = posts_db
    db.add_all([Tag(name=name, slug=name) for name in ("redis", "docker", "fastapi")])
    author.interest_tags = "docker"
    db.commit()
    app = FastAPI()
    app.include_router(tag_router, prefix="/api/v1")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: author
    with TestClient(app) as http:
        yield http, db


def suggest(http, **changes):
    payload = {"title": "Tối ưu Redis Cache", "content": "FastAPI", **changes}
    result = http.post(URL, json=payload)
    assert result.status_code == 200
    return result.json()["items"]


def test_fallback_selection_limits_and_auth(editor):
    http, _ = editor
    assert suggest(http, title="  ", content="") == []
    items = suggest(http, selected_tags=["PYTHON", "redis", "Redis"])
    assert [item["name"] for item in items] == ["fastapi", "docker"]
    assert items == suggest(http, selected_tags=["python", "REDIS"])
    assert suggest(http, limit=1)[0]["name"] == "redis"
    for bad in ({"title": "x"*256}, {"content": "x"*1501}, {"limit": 11}, {"limit": 0},
                {"interest_tags": ["docker"]}):
        assert http.post(URL, json={"title": "", "content": "", **bad}).status_code == 422
    author = http.app.dependency_overrides[get_current_user]()
    author.is_verified = False
    assert http.post(URL, json={"title": "", "content": ""}).status_code == 403
    del http.app.dependency_overrides[get_current_user]
    assert http.post(URL, json={"title": "", "content": ""}).status_code == 401


class Fake:
    def __init__(self, db):
        self.db = db
        self.calls = []

    async def embed(self, texts):
        assert not self.db.in_transaction()
        self.calls.append(texts)
        return [[1., 0.] if x in {"redis", "in memory"} else [0., 1.] for x in texts]


def test_cache_invalidation_and_long_draft(editor):
    http, db = editor
    fake = Fake(db)
    runtime = TagEmbeddings(fake)
    http.app.state.tag_embeddings = runtime
    items = suggest(http, title="in memory", content="")
    assert items[0]["name"] == "redis" and items[0]["reason"] == "semantic_match"
    suggest(http, title="x"*255, content="y"*1500)
    assert len(fake.calls) == 3
    assert len(fake.calls[-1]) == 8 and max(map(len, fake.calls[-1])) <= 96
    assert len(draft_parts("z"*1500)) == 5
    tag = db.query(Tag).filter_by(name="redis").one()
    tag.name = tag.slug = "cache"
    db.add(Tag(name="sql", slug="sql"))
    db.commit()
    suggest(http)
    assert set(fake.calls[-2]) == {"cache", "sql"}
    assert all(key[0] == REVISION and key[2] != "redis" for key in runtime.cache)
    db.delete(tag)
    db.commit()
    assert "cache" not in [i["name"] for i in suggest(http)]
    assert all(key[2] != "cache" for key in runtime.cache)


def test_delete_in_flight(editor):
    http, db = editor
    factory = sessionmaker(db.get_bind())
    fake = Fake(db)
    embed = fake.embed

    async def remove(texts):
        if "redis" in texts:
            with factory.begin() as other:
                other.delete(other.query(Tag).filter_by(name="redis").one())
        return await embed(texts)

    fake.embed = remove
    http.app.state.tag_embeddings = TagEmbeddings(fake)
    assert "redis" not in [i["name"] for i in suggest(http)]


@pytest.mark.parametrize("slow", [True, False])
def test_timeout_or_unavailable(editor, slow, caplog):
    http, db = editor

    async def failure(texts):
        if slow:
            await asyncio.sleep(2)
        raise AIUnavailable

    fake = Fake(db)
    fake.embed = failure
    http.app.state.tag_embeddings = TagEmbeddings(fake)
    assert suggest(http, content="private draft")[0]["name"] == "redis"
    assert "private draft" not in caplog.text


def test_429_does_not_open_search_circuit(editor):
    http, _ = editor
    cfg = settings.model_copy(update={"ai_service_url": "http://ai-service:8080",
                                      "ai_service_token": SecretStr(secrets.token_hex(32))})
    transport = httpx.MockTransport(lambda _: httpx.Response(429))
    search = AIServiceClient(cfg, transport=transport)
    tags = AIServiceClient(cfg, transport=transport)
    http.app.state.ai_client = search
    http.app.state.tag_embeddings = TagEmbeddings(tags)
    try:
        for _ in range(4):
            assert suggest(http)[0]["name"] == "redis"
        assert tags.retry_at > 0 and not search.retry_at
    finally:
        http.portal.call(tags.close)
        http.portal.call(search.close)


def test_runtime_isolates_clients_and_quota(tmp_path):
    from app.core.lifespan import lifespan

    app = FastAPI(lifespan=lifespan)
    app.state.settings = settings.model_copy(update={
        "ai_service_enabled": True, "semantic_tag_suggestions_enabled": True,
        "ai_service_url": "http://ai-service:8080", "upload_dir": str(tmp_path),
        "ai_service_token": SecretStr(secrets.token_hex(32)),
    })
    with TestClient(app):
        runtime = app.state.tag_embeddings
        assert runtime.client is not app.state.ai_client
        assert runtime.client.http is not app.state.ai_client.http
        from time import monotonic
        runtime.calls.extend([monotonic()] * 30)
        assert asyncio.run(runtime.scores([], "title", "")) is None
        assert not runtime.busy
    assert runtime.client.http.is_closed


def test_feature_off_and_busy(editor):
    http, db = editor
    assert not getattr(http.app.state, "tag_embeddings", None)
    expected = suggest(http)
    fake = Fake(db)
    runtime = TagEmbeddings(fake)
    runtime.busy = True
    http.app.state.tag_embeddings = runtime
    assert suggest(http) == expected
    assert fake.calls == []


@pytest.mark.parametrize("draft", ["Công thức làm bánh mì", "Mất thẻ sinh viên ở nhà xe"])
def test_successful_ai_can_abstain(editor, draft):
    http, db = editor

    class WeakMatches:
        async def scores(self, catalog, title, content):
            assert not db.in_transaction()
            return {tag.id: .12 for tag in catalog}

    http.app.state.tag_embeddings = WeakMatches()
    assert suggest(http, title=draft, content="") == []
    items = suggest(http, title="Redis", content="")
    assert [(item["name"], item["reason"]) for item in items] == [("redis", "keyword_match")]


def test_cutoff_before_bonuses_and_no_padding(editor):
    from app.modules.posts.tag_suggestions import MIN_SEMANTIC_SCORE, rank
    from app.modules.posts.repository import suggestion_catalog
    from app.modules.posts.tag_schemas import TagSuggestionRequest

    _, db = editor
    catalog = suggestion_catalog(db)
    draft = TagSuggestionRequest(title="test", content="")
    scores = {tag.id: MIN_SEMANTIC_SCORE - .001 for tag in catalog}
    assert rank(catalog, draft, "docker", scores) == []
    assert rank(catalog, draft, "docker", {}) == []
    assert rank(catalog, draft, "docker", None)
    scores[catalog[0].id] = MIN_SEMANTIC_SCORE
    items = rank(catalog, draft, "docker", scores)
    assert [(item["id"], item["reason"]) for item in items] == [(catalog[0].id, "semantic_match")]
