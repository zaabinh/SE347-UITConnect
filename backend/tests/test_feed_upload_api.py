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
from app.modules.feed.snapshots import FeedOrders
from app.core.exceptions import register_exception_handlers
from app.modules.feed.router import router as feed_router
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
    app.state.feed_orders = FeedOrders()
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


@pytest.mark.parametrize("semantic", [False, True])
def test_feed_search_matches_author_name_and_username_but_not_email(feed_client, semantic):
    client, db, _, original, second = feed_client
    client.app.state.settings = settings.model_copy(update={"semantic_search_enabled": semantic})
    author = db.get(User, second.user_id)
    author.full_name, author.username = "Nguyễn Đức Anh", "ducanh99"
    author.email = "private-mail@example.test"
    db.commit()

    def ids(**params):
        return [item["id"] for item in client.get("/api/v1/feed", params=params).json()["items"]]

    # The author's pending post stays hidden.
    for term in ("nguyen duc", "NGUYỄN ĐỨC ANH", "ducanh"):
        assert ids(search=term) == [second.id]
        assert ids(search=term, tag="python", sort="most-liked") == [second.id]
    for term in ("private-mail", "nguyen%anh"):
        assert ids(search=term) == []
    db.get(User, original.user_id).username = None
    db.commit()
    assert ids(search="nguyen duc") == [second.id]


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
    assert recs[0]["hot_score"] == pytest.approx(9.5 * math.exp(-12 / 24), rel=0.001)
    db.add(PostLike(post_id=other.id, user_id=user.id))
    db.commit()
    updated = client.get("/api/v1/feed?sort=trending").json()["items"][1]
    assert updated["is_liked"]
    assert updated["trending_score"] == 1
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


@pytest.mark.parametrize("query", ["", "mode=trending", "sort=most-liked", "sort=most-commented"])
def test_page_order_survives_new_posts_and_score_changes(feed_client, query, monkeypatch):
    from app.modules.feed import application

    client, db, user, first, second = feed_client
    first.created_at = second.created_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    url = f"/api/v1/feed?{query}&page_size=1"
    assert client.get(url).json()["items"][0]["id"] == second.id
    db.add_all([Post(user_id=user.id, title="New", content="Text", status="active"),
                PostLike(post_id=first.id, user_id=user.id),
                Comment(post_id=first.id, user_id=user.id, status="active", content="Reply")])
    db.commit()
    with monkeypatch.context() as patch:
        patch.setattr(application, "_rank", lambda *_: pytest.fail("unexpected rerank"))
        for _ in range(2):
            result = client.get(url + "&page=2").json()
            assert result["meta"]["total"] == 2
            assert [item["id"] for item in result["items"]] == [first.id]
            assert result["items"][0]["is_liked"]
        assert client.get(url + "&page=3").json()["items"] == []
    assert client.get(url).json()["meta"]["total"] == 3


@pytest.mark.parametrize("query", ["", "mode=trending", "sort=most-liked", "mode=following",
                                    "mode=following&sort=trending", "sort=most-commented"])
def test_hidden_original_removes_share_without_shifting_snapshot(feed_client, query):
    client, db, _, original, second = feed_client
    share = Post(user_id=second.user_id, title="Shared", content="Body",
                 original_post_id=original.id, status="active",
                 created_at=second.created_at - timedelta(days=1))
    db.add(share)
    db.commit()
    url = f"/api/v1/feed?{query}&page_size=1"
    total = client.get(url).json()["meta"]["total"]
    assert total == (2 if "following" in query else 3)
    target = next(page for page in range(1, total + 1)
                  if client.get(url + f"&page={page}").json()["items"][0]["id"] == share.id)
    original.status = "pending"
    db.commit()
    if target > 1:
        result = client.get(url + f"&page={target}").json()
        assert result["items"] == []
        assert result["meta"]["total"] == total
    result = client.get(url).json()
    assert result["meta"]["total"] == 1
    assert result["items"][0]["id"] == second.id


def test_following_rechecks_membership_and_cache_is_scoped(feed_client):
    from app.modules.users.models import Follow

    client, db, viewer, _, second = feed_client
    db.add(Post(user_id=second.user_id, title="Followed", content="Body", status="active"))
    db.commit()
    url = "/api/v1/feed?mode=following&sort=trending&page_size=1"
    assert client.get(url).json()["meta"]["total"] == 2
    db.query(Follow).filter_by(follower_id=viewer.id).delete()
    db.commit()
    assert client.get(url + "&page=2").json()["items"] == []
    assert client.get(url + "&page=2&search=missing").json()["meta"]["total"] == 0
    client.app.dependency_overrides[require_active_verified_user] = lambda: second.author
    assert client.get(url + "&page=2").json()["meta"]["total"] == 0


def test_rank_failure_uses_baseline_and_sanitizes_logs(feed_client, monkeypatch, caplog):
    from app.modules.feed import domain

    client, _, _, _, second = feed_client
    client.app.state.settings = settings.model_copy(update={"hybrid_feed_enabled": True})

    def fail(*_):
        raise ValueError("private post text")

    monkeypatch.setattr(domain, "hybrid_scores", fail)
    assert client.get("/api/v1/feed").json()["items"][0]["id"] == second.id
    assert "using baseline" in caplog.text
    assert "private post text" not in caplog.text


def test_trending_suggestions_keep_rank_and_skip_hidden_posts(feed_client):
    from app.modules.feed.trending_service import get_trending_posts

    client, db, user, first, second = feed_client
    url = "/api/v1/recommendations/trending?page_size=1"
    assert client.get(url).json()["items"][0]["post"]["id"] == second.id
    db.add(PostLike(post_id=first.id, user_id=user.id))
    db.commit()
    result = client.get(url + "&page=2").json()["items"][0]
    assert result["post"]["id"] == first.id
    assert result["trend_rank"] == 2
    first.status = "pending"
    db.commit()
    assert client.get(url + "&page=2").json()["items"] == []
    assert get_trending_posts(db, None, page=3)[0] == []


def test_snapshot_expiry_and_eviction(monkeypatch):
    from app.modules.feed import snapshots

    clock = [1]
    monkeypatch.setattr(snapshots, "monotonic", lambda: clock[0])
    orders = FeedOrders(ttl=2, capacity=2, max_ids=3)
    key = ("viewer", "", "", "for-you", "latest", False)
    other = ("viewer", "", "tag", "for-you", "latest", False)
    orders.put(key, (1, 2))
    orders.put(other, (3, 4))
    assert orders.get(key) is None
    clock[0] += 2
    assert orders.get(other) is None
    orders.put(key, (1, 2, 3, 4))
    assert orders.get(key) is None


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
