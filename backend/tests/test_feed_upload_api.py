"""HTTP checks backed by SQLite and real temporary upload files."""

import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event

from app.db.session import get_db
from app.core.config import settings
from app.core.exceptions import register_exception_handlers
from app.modules.feed.router import router as feed_router
from app.modules.feed import semantic_search
from app.modules.media.router import router as media_router
from app.modules.notifications.router import router as notifications_router
from app.modules.auth.dependencies import require_active_user, require_active_verified_user
from app.modules.media import application as upload_application
from app.modules.comments.models import Comment
from app.modules.posts.models import Post, PostLike, PostShare, PostTag, PostView
from app.modules.users.models import User
from test_posts_transactions import posts_db  # noqa: F401 - reuse the real database fixture


PNG = b'\x89PNG\r\n\x1a\nimage bytes'
JPEG = b'\xff\xd8\xffimage bytes'


def create_discovery_app():
    app = FastAPI(redirect_slashes=False)
    app.state.settings = settings
    register_exception_handlers(app)
    for router in (feed_router, media_router, notifications_router):
        app.include_router(router, prefix='/api/v1')
    return app


@pytest.fixture
def feed_client(posts_db):
    db, _, sharer, follower, original = posts_db
    second = Post(user_id=sharer.id, title="Python followup", slug="python-followup",
                  content="Original body", status="active")
    hidden = Post(user_id=sharer.id, title="Pending python", slug="pending-python",
                  content="Original body", status="pending")
    db.add_all([second, hidden])
    db.flush()
    db.add(PostTag(post_id=second.id, tag_id=original.tags[0].tag_id))
    db.commit()
    app = create_discovery_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[require_active_verified_user] = lambda: follower
    client = TestClient(app)
    yield client, db, follower, original, second
    client.close()


@pytest.mark.parametrize("query", ["", "?sort=most-liked", "?sort=most-commented", "?mode=trending"])
def test_feed_returns_only_active_posts_with_pagination_without_commit(feed_client, query):
    client, db, _, original, second = feed_client
    commits = []
    event.listen(db, "after_commit", lambda _: commits.append(True))
    response = client.get(f"/api/v1/feed{query}")
    assert response.status_code == 200
    body = response.json()
    assert {item["id"] for item in body["items"]} == {original.id, second.id}
    assert body["meta"] == {"page": 1, "page_size": 10, "total": 2, "total_pages": 1}
    assert commits == []


def test_feed_search_following_and_empty_tag_filters(feed_client):
    client, _, _, _, second = feed_client
    for query in ["search=followup", "mode=following", "tag=python&search=followup"]:
        response = client.get(f"/api/v1/feed?{query}")
        assert response.status_code == 200
        assert [item["id"] for item in response.json()["items"]] == [second.id]
    missing = client.get("/api/v1/feed?tag=missing").json()
    assert missing["items"] == []
    assert missing["meta"]["total"] == 0


def test_feed_pagination_with_search_tags_following_and_ten_voters(feed_client):
    client, db, viewer, original, second = feed_client
    voters = db.query(User).all() + [
        User(id=f"00000000-0000-0000-0000-{n:012d}", username=f"voter{n}",
             email=f"voter{n}@example.com", full_name="Voter", password_hash="hash")
        for n in range(4, 11)
    ]
    posts = [original, second] + [
        Post(user_id=second.user_id, title=f"Topic {n}", slug=f"topic-{n}",
             content="Pagination", status="active")
        for n in range(23)
    ]
    db.add_all(voters + posts)
    db.flush()
    created = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=2)
    for n, post in enumerate(posts):
        post.created_at = created
        if n >= 2 and n % 2 == 0:
            db.add(PostTag(post_id=post.id, tag_id=original.tags[0].tag_id))
        db.add_all(PostLike(post_id=post.id, user_id=u.id) for u in voters[:n % 11])
    db.commit()
    ranked = sorted(range(25), key=lambda n: (n % 11, posts[n].id), reverse=True)
    for query, expected in [
        ("mode=trending", ranked),
        ("mode=following", list(range(24, 0, -1))),
        ("search=Topic&sort=most-liked", [n for n in ranked if n >= 2]),
        ("tag=python&sort=trending", [n for n in ranked if n == 1 or n % 2 == 0]),
        ("tag=python&search=Topic&sort=most-commented", list(range(24, 1, -2))),
    ]:
        ids = []
        for page in range(1, math.ceil(len(expected) / 8) + 1):
            result = client.get(f"/api/v1/feed?{query}&page_size=8&page={page}").json()
            assert result["meta"]["total"] == len(expected)
            ids.extend(item["id"] for item in result["items"])
        assert ids == [posts[n].id for n in expected], query


def test_trending_weights_decay_and_like_updates(feed_client):
    client, db, user, post, other = feed_client
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    post.created_at = now - timedelta(hours=12)
    other.created_at = now - timedelta(hours=72)
    db.add_all([
        PostLike(post_id=post.id, user_id=user.id),
        Comment(post_id=post.id, user_id=user.id, content="visible", status="active"),
        Comment(post_id=post.id, user_id=user.id, content="hidden", status="deleted"),
        PostShare(post_id=post.id, user_id=user.id),
        PostView(post_id=post.id, user_id=user.id),
    ])
    db.commit()
    feed = client.get("/api/v1/feed?mode=trending").json()["items"]
    assert [item["trending_score"] for item in feed] == [int(13 * math.exp(-12 / 72)), 0]
    recs = client.get("/api/v1/recommendations/trending").json()["items"]
    assert [item["post"]["id"] for item in recs] == [post.id]
    assert recs[0]["hot_score"] == pytest.approx(12.5 * math.exp(-12 / 24), rel=0.001)
    db.add(PostLike(post_id=other.id, user_id=user.id))
    db.commit()
    updated = client.get("/api/v1/feed?sort=trending").json()["items"][1]
    assert updated["is_liked"] and updated["trending_score"] == 1
    extended = client.get("/api/v1/recommendations/trending?hours=168").json()["items"]
    assert extended[1]["hot_score"] == pytest.approx(0.4)


def test_trending_equal_scores_use_descending_id_across_pages(feed_client):
    client, db, user, first, second = feed_client
    first.created_at = second.created_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=1)
    for post in (first, second):
        db.add(PostLike(post_id=post.id, user_id=user.id))
    db.commit()
    for path in ("feed?mode=trending", "recommendations/trending?hours=24"):
        pages = [client.get(f"/api/v1/{path}&page_size=1&page={n}").json()["items"][0] for n in (1, 2)]
        assert [item.get("post", item)["id"] for item in pages] == [second.id, first.id]
        if "hot_score" in pages[0]:
            same_request = client.get(f"/api/v1/{path}").json()["items"]
            assert same_request[0]["hot_score"] == same_request[1]["hot_score"]


@pytest.mark.parametrize("profile", [{}, {"major": "Software", "bio": "Python"}, {"interest_tags": "unmatched"}])
def test_cold_start_uses_popularity_then_id_without_widening_filters(feed_client, profile):
    client, db, viewer, first, second = feed_client
    newcomer = User(id="00000000-0000-0000-0000-000000000004", username="newcomer",
                    email="newcomer@example.com", full_name="New", password_hash="hash", **profile)
    db.add(newcomer)
    db.commit()
    client.app.dependency_overrides[require_active_verified_user] = lambda: newcomer
    assert [i["id"] for i in client.get("/api/v1/feed").json()["items"]] == [second.id, first.id]
    db.add(PostLike(post_id=first.id, user_id=viewer.id))
    db.commit()
    assert [i["id"] for i in client.get("/api/v1/feed").json()["items"]] == [first.id, second.id]
    for query in ("mode=following", "search=missing", "tag=missing"):
        assert client.get(f"/api/v1/feed?{query}").json()["items"] == []


def test_hybrid_is_opt_in_and_only_changes_for_you_latest(feed_client):
    client, db, viewer, first, second = feed_client
    viewer.major = "Databases"
    first.title = "Databases"
    db.commit()

    def ids(query=""):
        return [row["id"] for row in client.get(f"/api/v1/feed?{query}").json()["items"]]

    baseline = [second.id, first.id]
    client.app.state.settings = settings.model_copy(update={"hybrid_feed_enabled": False})
    assert ids() == baseline
    client.app.state.settings = settings.model_copy(update={"hybrid_feed_enabled": True})
    assert ids() == [first.id, second.id]
    assert ids("page_size=1&page=2") == [second.id]
    assert ids("search=followup&tag=python") == [second.id]
    assert ids("tag=missing") == []
    assert ids("mode=following") == [second.id]
    assert ids("sort=trending") == baseline
    assert ids("sort=most-liked") == baseline
    client.app.state.settings = settings.model_copy(update={"app_env": "production", "hybrid_feed_enabled": True})
    assert ids() == baseline


def test_hybrid_uses_active_history_and_peers_only(feed_client):
    client, db, viewer, first, second = feed_client
    client.app.state.settings = settings.model_copy(update={"hybrid_feed_enabled": True})
    peer = first.author
    seed = Post(user_id=peer.id, title="Unrelated", slug="seed", content="Different", status="pending")
    db.add(seed)
    db.flush()
    db.add_all([PostLike(post_id=seed.id, user_id=viewer.id), PostLike(post_id=seed.id, user_id=peer.id),
                PostLike(post_id=first.id, user_id=peer.id)])
    db.commit()

    def ids():
        return [row["id"] for row in client.get("/api/v1/feed?tag=python").json()["items"]]

    assert ids() == [second.id, first.id]
    seed.status = "active"
    db.commit()
    assert ids() == [first.id, second.id]
    peer.status = "banned"
    db.commit()
    assert ids() == [second.id, first.id]
    seed.title = first.title
    db.commit()
    assert ids() == [first.id, second.id]


def test_semantic_search_fuses_ranks_and_preserves_visibility(feed_client, monkeypatch):
    client, db, _, first, second = feed_client
    client.app.state.settings = settings.model_copy(update={"semantic_search_enabled": True})
    first.title = "Học máy"
    second.title = "Machine learning"
    hidden = db.query(Post).filter_by(status="pending").one()
    db.add(Post(user_id=first.user_id, title="Học máy", content="hidden snapshot", status="active",
                original_post_id=hidden.id, slug="hidden-snapshot"))
    db.add(Post(user_id=first.user_id, title="Học máy", content="different tag", status="active",
                slug="different-tag"))
    db.flush()
    snapshot = db.query(Post).filter_by(slug="hidden-snapshot").one()
    db.add(PostTag(post_id=snapshot.id, tag_id=first.tags[0].tag_id))
    db.commit()

    class Model:
        def scores(self, query, documents):
            assert set(documents) == {first.id, second.id}
            return {first.id: 0.6, second.id: 0.9}

    monkeypatch.setattr(semantic_search, "_model", lambda _: Model())
    pages = []
    for n in (1, 2, 3):
        result = client.get("/api/v1/feed", params={
            "search": "hoc may", "tag": "python", "page": n, "page_size": 1,
        }).json()
        assert result["meta"]["total"] == 2
        pages.extend(row["id"] for row in result["items"])
    assert pages == [first.id, second.id]


def test_semantic_missing_model_and_other_modes_keep_sql_search(feed_client, monkeypatch):
    client, _, _, first, second = feed_client
    attempts = []

    def unavailable(_):
        attempts.append(True)
        raise FileNotFoundError()

    monkeypatch.setattr(semantic_search, "_model", unavailable)
    client.app.state.settings = settings.model_copy(update={"semantic_search_enabled": True})
    for suffix in ("&mode=following", "&sort=most-liked", "&mode=trending", "&sort=trending"):
        rows = client.get("/api/v1/feed?search=followup" + suffix).json()["items"]
        assert [row["id"] for row in rows] == [second.id]
    assert not attempts
    rows = client.get("/api/v1/feed?search=original%20post").json()["items"]
    assert [row["id"] for row in rows] == [first.id]
    assert len(attempts) == 1
    for env in ("staging", "production"):
        client.app.state.settings = settings.model_copy(update={"semantic_search_enabled": True, "app_env": env})
        assert client.get("/api/v1/feed?search=missing").json()["items"] == []
    assert len(attempts) == 1


def test_semantic_rechecks_status_and_excludes_low_scores(feed_client, monkeypatch):
    client, db, _, first, second = feed_client
    client.app.state.settings = settings.model_copy(update={"semantic_search_enabled": True})

    class Model:
        def scores(self, query, documents):
            first.status = "pending"
            db.flush()
            return {first.id: 0.99, second.id: 0.473}

    monkeypatch.setattr(semantic_search, "_model", lambda _: Model())
    result = client.get("/api/v1/feed?search=unrelated").json()
    assert result["items"] == [] and result["meta"]["total"] == 0
    assert first.status == "pending"


def test_trending_and_similar_responses_preserve_scores_flags_and_vietnamese_reasons(feed_client):
    client, db, user, original, second = feed_client
    db.add(PostLike(post_id=original.id, user_id=user.id))
    db.commit()
    trending = client.get("/api/v1/recommendations/trending?tag=python")
    assert trending.status_code == 200
    top = trending.json()["items"][0]
    assert top["post"]["id"] == original.id
    assert top["post"]["is_liked"] is True
    assert top["trend_rank"] == 1
    assert top["hot_score"] > 0
    assert top["trending_reason"] == "Nổi bật do yêu thích"
    similar = client.get(f"/api/v1/recommendations/posts/{original.id}/similar")
    assert similar.status_code == 200
    item = similar.json()["items"][0]
    assert item["post"]["id"] == second.id
    assert 0 < item["similarity_score"] <= 1
    assert item["similarity_reason"] == "Cùng chủ đề"


def test_profile_recommendations_summary_and_analysis_use_existing_rules(feed_client):
    client, db, user, original, second = feed_client
    user.interest_tags = "python"
    user.major = "software engineering"
    db.commit()
    recommendations = client.get("/api/v1/recommendations/profile")
    assert recommendations.status_code == 200
    assert {item["post"]["id"] for item in recommendations.json()["items"]} == {original.id, second.id}
    assert all(item["recommendation_reason"] == "Liên quan đến sở thích của bạn" for item in recommendations.json()["items"])
    summary = client.get("/api/v1/recommendations/profile-summary")
    assert summary.status_code == 200
    assert summary.json()["interest_tags"] == ["python"]
    assert summary.json()["profile_strength"] == 0.4
    assert summary.json()["recommendations_count"] == 2
    analysis = client.get("/api/v1/recommendations/profile-analysis")
    assert analysis.status_code == 200
    assert analysis.json()["recommendation_message"] == "Hoàn thành profile bằng cách cập nhật: mục tiêu sự nghiệp để nhận được gợi ý chính xác hơn."


def test_collaborative_endpoint_handles_no_similar_users(feed_client):
    client, _, _, _, _ = feed_client
    response = client.get("/api/v1/recommendations/collaborative?min_similarity=1")
    assert response.status_code == 200
    assert response.json() == {"items": [], "meta": {"page": 1, "page_size": 10, "total": 0, "total_pages": 0}}


@pytest.mark.parametrize("query", ["page=0", "page_size=51", "mode=unknown", "sort=unknown"])
def test_feed_keeps_query_validation(feed_client, query):
    client, _, _, _, _ = feed_client
    assert client.get(f"/api/v1/feed?{query}").status_code == 422


def test_feed_still_requires_authentication():
    client = TestClient(create_discovery_app())
    response = client.get("/api/v1/feed")
    assert response.status_code == 401
    client.close()


@pytest.fixture
def upload_client(tmp_path, monkeypatch):
    destination = tmp_path / "images"
    monkeypatch.setattr(upload_application, "UPLOAD_DIR", str(destination))
    monkeypatch.setattr(upload_application, "PUBLIC_API_URL", "")
    app = create_discovery_app()
    app.dependency_overrides[require_active_user] = lambda: object()
    client = TestClient(app)
    yield client, destination
    client.close()


@pytest.mark.parametrize("public_url", ["", "https://cdn.example.com"])
def test_image_upload_saves_bytes_and_uses_configured_public_url(upload_client, monkeypatch, public_url):
    client, destination = upload_client
    monkeypatch.setattr(upload_application, "PUBLIC_API_URL", public_url)
    response = client.post("/api/v1/media/images", files={"file": ("untrusted.exe", PNG, "image/png")})
    assert response.status_code == 201
    url = response.json()["url"]
    assert url.startswith(f"{public_url or 'http://testserver'}/uploads/")
    assert url.endswith(".png")
    assert (destination / Path(url).name).read_bytes() == PNG


def test_upload_rejects_other_content_types_without_writing(upload_client):
    client, destination = upload_client
    response = client.post("/api/v1/media/images", files={"file": ("image.gif", b"bytes", "image/gif")})
    assert response.status_code == 400
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "BAD_REQUEST"
    assert not destination.exists()


def test_upload_hides_filesystem_failures_and_cleans_partial_file(upload_client, monkeypatch):
    client, destination = upload_client
    from io import BytesIO

    class FailingStream(BytesIO):
        def read(self, size):
            if self.tell():
                raise OSError("private filesystem path")
            return super().read(size)

    # Fail after the initial chunk has been written to disk.
    def failing_upload(file, base_url):
        file.file = FailingStream(JPEG)
        return original_upload(file, base_url)

    original_upload = upload_application.upload_image
    monkeypatch.setattr(upload_application, "upload_image", failing_upload)
    response = client.post("/api/v1/media/images", files={"file": ("image.jpg", JPEG, "image/jpeg")})
    assert response.status_code == 500
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["detail"] == "Internal server error."
    assert "filesystem" not in response.text
    assert list(destination.iterdir()) == []
