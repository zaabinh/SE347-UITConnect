"""Opt-in SQLite benchmark. Run pytest -s -q tests/benchmark_feed.py."""
from concurrent.futures import ThreadPoolExecutor
from math import ceil
from statistics import median
from threading import local
from time import perf_counter

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.modules.feed import domain, repository
from app.modules.feed.application import get_posts_feed
from app.modules.feed.snapshots import FeedOrders
from app.modules.posts.models import Post, PostLike, PostTag, Tag
from app.modules.users.models import User
from test_posts_transactions import posts_db  # noqa: F401


def test_feed_latency(posts_db):
    db, author, _, reader, original = posts_db
    engine = db.get_bind()
    reader_id = reader.id
    tags = [Tag(name=f"topic{i}", slug=f"topic{i}") for i in range(10)]
    posts = [Post(title=f"Topic {i}", content="Demo body", user_id=author.id, status="active")
             for i in range(400)]
    db.add_all(posts + tags)
    db.flush()
    db.add_all(PostTag(post_id=p.id, tag_id=tags[i % 10].id) for i, p in enumerate(posts))
    db.add(PostLike(user_id=reader_id, post_id=original.id))
    reader.interest_tags = "topic1"
    db.commit()
    query = repository.feed_ids(db, reader_id, "", "", "for-you")
    for size in (50, 200):
        ids = repository.ordered_ids(db, query, "latest", size)
        candidates = repository.load_posts(db, query, ids, hydrate=False)
        scores = {pid: 1 - n / size for n, pid in enumerate(ids)}
        times = []
        for _ in range(40):
            start = perf_counter()
            order = domain.rank_mmr(candidates, scores)
            times.append((perf_counter() - start) * 1000)
            assert len(order) == size
        print(f"MMR {size=} p50={median(times):.2f}ms p95={sorted(times)[37]:.2f}ms")
    db.rollback()
    counters = local()

    @event.listens_for(engine, "before_cursor_execute")
    def count(*_):
        counters.sql += 1

    def request(index):
        with Session(engine) as session:
            counters.sql = 0
            viewer = session.get(User, reader_id)
            counters.sql = 0
            start = perf_counter()
            result = get_posts_feed(session, viewer, page=page, page_size=16,
                                    hybrid=hybrid, orders=orders)
            elapsed = (perf_counter() - start) * 1000
            assert result["meta"]["total"] == 200
            assert len(result["items"]) == 16
            return elapsed, counters.sql

    try:
        for workers in (1, 4):
            for hybrid, page in ((False, 1), (True, 1), (True, 2)):
                if page == 1:
                    orders = FeedOrders()
                request(0)
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    start = perf_counter()
                    samples = list(pool.map(request, range(40)))
                    rate = len(samples) / (perf_counter() - start)
                times = sorted(ms for ms, _ in samples)
                print(f"{workers=} {hybrid=} {page=} sql={set(n for _, n in samples)} "
                      f"p50={median(times):.1f}ms p95={times[ceil(.95 * len(times))-1]:.1f}ms "
                      f"throughput={rate:.1f}/s")
    finally:
        event.remove(engine, "before_cursor_execute", count)
