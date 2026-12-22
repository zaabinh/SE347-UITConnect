"""Reproducible offline comparison. Run pytest -q -s tests/test_hybrid_feed.py.

Synthetic preferences exercise ranking and metric calculations, not production quality.
Only training likes are inserted. Future positives stay outside the database.
"""

from itertools import combinations
from math import log2
from statistics import mean

import pytest

from app.modules.feed import domain
from app.modules.feed.application import get_posts_feed
from app.modules.feed.domain import calculate_tag_similarity, hybrid_scores
from app.modules.posts.models import Post, PostLike, PostTag, Tag
from app.modules.users.models import User
from test_posts_transactions import posts_db  # noqa: F401


def metrics(ranked, relevant, tags, k):
    top = ranked[:k]
    assert len(top) == k
    assert len(set(top)) == k
    hits = [rank for rank, pid in enumerate(top, 1) if pid in relevant]
    dcg = sum(1 / log2(rank + 1) for rank in hits)
    ideal = sum(1 / log2(rank + 1) for rank in range(1, min(k, len(relevant)) + 1))
    distances = [1 - calculate_tag_similarity(tags[a], tags[b]) for a, b in combinations(top, 2)]
    return len(hits) / k, dcg / ideal if ideal else 0, mean(distances)


def test_metrics_on_hand_ranked_example():
    tags = {1: {"a"}, 2: {"a"}, 3: {"b"}}
    assert metrics([1, 2, 3], {2, 3}, tags, 3) == pytest.approx(
        (2 / 3, (1 / log2(3) + 0.5) / (1 + 1 / log2(3)), 2 / 3)
    )


def test_hybrid_falls_back_without_evidence_and_renormalizes_missing_signals(posts_db):
    db, _, _, _, post = posts_db
    baseline = {post.id: 7.5}
    assert hybrid_scores([post], baseline, [], {}, {}) is None
    assert hybrid_scores([post], baseline, [post], {post.id: 10}, {}) is None
    assert hybrid_scores([post], baseline, [], {post.id: 2}, {})[post.id] == pytest.approx(1)


def test_mmr_uses_maximum_similarity_and_breaks_ties_by_id():
    def post(pid, topic):
        return Post(id=pid, title="Same title", tags=[PostTag(tag=Tag(name=topic))])

    posts = [post(1, "Python"), post(2, "python"), post(3, "SQL"), post(4, "SQL"), post(5, "Cloud")]
    scores = {1: 1.0, 2: 0.95, 3: 0.85, 4: 0.85, 5: 0.8}
    assert domain.rank_mmr(posts, scores) == [1, 4, 5, 2, 3]
    assert domain.rank_mmr([], {}) == []


def test_mmr_uses_title_for_untagged_posts_without_dropping_similar_items():
    posts = [Post(id=i, title=title) for i, title in enumerate(["Học Python", "Học Python", "Cơ sở dữ liệu"])]
    assert domain.rank_mmr(posts, {0: 1.0, 1: 0.95, 2: 0.85}) == [0, 2, 1]


def test_compare_for_you_on_held_out_preferences(posts_db, monkeypatch):
    db, author, _, _, original = posts_db
    original.status = "pending"
    topics = ["python", "networking", "design", "security", "robotics"]
    tags = [db.query(Tag).one()] + [Tag(name=t, slug=t) for t in topics[1:]]
    users = [
        User(id=f"00000000-0000-0000-0000-{n+10:012d}", username=f"reader{n}",
             email=f"reader{n}@example.com", full_name="Reader", password_hash="hash",
             major=topics[n // 2] if n % 2 else None,
             interest_tags=topics[n // 2] if n % 3 == 0 else None)
        for n in range(10)
    ]
    db.add_all(tags + users)
    posts = [
        Post(user_id=author.id, title=f"{topic} {n}", slug=f"sample-{topic}-{n}",
             content=topic, status="active")
        for topic in topics for n in range(5)
    ]
    db.add_all(posts)
    db.flush()
    labels = {}
    for index, post in enumerate(posts):
        tag = tags[index // 5]
        labels[post.id] = {tag.name}
        db.add(PostTag(post_id=post.id, tag_id=tag.id))
    positives = {}
    for n, user in enumerate(users):
        start = n // 2 * 5
        # Pairs share one seed and differ on the second training like.
        for i in (start, start + 1 + n % 2):
            db.add(PostLike(user_id=user.id, post_id=posts[i].id))
        # Two in-topic targets plus a popular or long-tail item from the next topic.
        adjacent = (start + (5 if n % 2 else 9)) % len(posts)
        positives[user.id] = {posts[i].id for i in (start + 2 - n % 2, start + 3, adjacent)}
    db.commit()

    results = {}
    for variant, weight in (("baseline", None), ("hybrid", 1.0), ("mmr", domain.MMR_RELEVANCE_WEIGHT)):
        if weight is not None:
            monkeypatch.setattr(domain, "MMR_RELEVANCE_WEIGHT", weight)
        samples, recommended = [], set()
        for user in users:
            response = get_posts_feed(db, user, page_size=25, hybrid=weight is not None)
            ranked = [row["id"] for row in response["items"]]
            assert len(ranked) == 25
            assert set(ranked) == set(labels)
            if variant == "mmr" and user is users[0]:
                pages = [get_posts_feed(db, user, page=page, page_size=8, hybrid=True) for page in range(1, 5)]
                assert [row["id"] for page in pages for row in page["items"]] == ranked
            samples.append(metrics(ranked, positives[user.id], labels, 5))
            recommended.update(ranked[:5])
        results[variant] = tuple(map(mean, zip(*samples))) + (len(recommended) / len(labels),)
        print(variant, "Precision@5=%.3f NDCG@5=%.3f Diversity@5=%.3f Coverage@5=%.3f" % results[variant])
    assert results["hybrid"][0] > results["baseline"][0]
    assert results["hybrid"][1] > results["baseline"][1]
    assert results["mmr"][2] > results["hybrid"][2]
    assert results["mmr"][0] >= results["hybrid"][0]
    assert results["mmr"][1] >= results["hybrid"][1]
