"""Shared trending cache: fewer ranking queries, never another viewer's data or a failed request."""

import json

import pytest
from redis.exceptions import ConnectionError as RedisDown, OutOfMemoryError

from app.core.redis import RedisHealth
from app.modules.auth.dependencies import require_active_verified_user
from app.modules.feed import application, repository
from app.modules.feed.snapshots import FeedOrders
from app.modules.posts.models import Bookmark, Post, PostLike
from test_feed_upload_api import feed_client  # noqa: F401
from test_posts_transactions import posts_db  # noqa: F401

FEED = '/api/v1/feed?mode=trending'
POSTS = '/api/v1/recommendations/trending'
TAGS = '/api/v1/tags/trending'


class FakeRedis:
    """Dictionary with the two commands the cache uses. `error` makes a command fail."""

    def __init__(self):
        self.values, self.expiry, self.calls = {}, {}, 0
        self.get_error = self.set_error = None

    def get(self, key):
        self.calls += 1
        if self.get_error:
            raise self.get_error
        return self.values.get(key)

    def set(self, key, value, ex):
        self.calls += 1
        if self.set_error:
            raise self.set_error
        self.values[key], self.expiry[key] = value, ex


@pytest.fixture
def cached(feed_client, monkeypatch):  # noqa: F811
    """The feed client with a cache, plus a list that grows with every ranking."""
    client, db, viewer, first, second = feed_client
    client.app.state.redis = redis = FakeRedis()
    client.app.state.redis_health = RedisHealth()
    ranked = []

    def count(module, name):
        original = getattr(module, name)
        monkeypatch.setattr(module, name, lambda *args, **values: ranked.append(name) or original(*args, **values))
    count(application, '_rank')
    count(application, 'get_trending_tags')
    ranking_inputs = repository.ranking_inputs

    def inputs(session, ids):
        # A query object means the full suggestions ranking; a list is one page or the feed ranking.
        if not isinstance(ids, list):
            ranked.append('suggestions')
        return ranking_inputs(session, ids)
    monkeypatch.setattr(repository, 'ranking_inputs', inputs)
    return client, db, viewer, first, second, redis, ranked


def get(client, url):
    response = client.get(url)
    assert response.status_code == 200, response.text
    return response.json()


def posts(body):
    """Posts of either trending response."""
    return [item.get('post', item) for item in body['items']]


@pytest.mark.parametrize('url', [FEED, FEED + '&tag=python', POSTS, POSTS + '?hours=7&tag=python', TAGS])
def test_second_request_reuses_the_ranking_for_a_minute(cached, url):
    client, _, _, _, _, redis, ranked = cached
    first = get(client, url)
    assert first['items']
    assert get(client, url) == first
    assert len(ranked) == 1
    assert list(redis.expiry.values()) == [60]


@pytest.mark.parametrize('url', [FEED, POSTS])
def test_viewers_share_the_order_but_not_likes_and_bookmarks(cached, url):
    client, db, viewer, first, second, redis, ranked = cached
    db.add_all([PostLike(post_id=second.id, user_id=viewer.id), Bookmark(post_id=second.id, user_id=viewer.id)])
    db.commit()
    mine = posts(get(client, url))
    other = db.get(Post, first.id).author
    assert other.id != viewer.id
    client.app.dependency_overrides[require_active_verified_user] = lambda: other
    theirs = posts(get(client, url))
    assert len(ranked) == 1
    assert [post['id'] for post in mine] == [post['id'] for post in theirs]
    assert [(post['is_liked'], post['is_bookmarked']) for post in mine if post['id'] == second.id] == [(True, True)]
    assert not any(post['is_liked'] or post['is_bookmarked'] for post in theirs)
    # Only post IDs are stored: no text, authors or flags.
    assert [sorted(json.loads(value)) for value in redis.values.values()] == [sorted([first.id, second.id])]


@pytest.mark.parametrize('url', [FEED, POSTS])
def test_post_hidden_after_caching_is_not_returned(cached, url):
    client, db, _, first, second, _, ranked = cached
    assert len(posts(get(client, url))) == 2
    second.status = 'pending'
    db.commit()
    assert [post['id'] for post in posts(get(client, url))] == [first.id]
    assert len(ranked) == 1


@pytest.mark.parametrize('url', [FEED + '&page_size=1', POSTS + '?page_size=1'])
def test_page_two_continues_a_page_one_that_came_from_the_cache(cached, url):
    client, db, viewer, first, second, redis, ranked = cached
    get(client, url)
    client.app.state.feed_orders = FeedOrders()  # Another process, which has no local order yet.
    top, = posts(get(client, url))
    redis.values.clear()  # The shared order expires before the viewer opens page 2.
    db.add_all(PostLike(post_id=first.id, user_id=user) for user in (viewer.id, second.user_id))
    db.commit()
    below, = posts(get(client, url + '&page=2'))
    assert {top['id'], below['id']} == {first.id, second.id}
    assert len(ranked) == 1


def test_different_filters_do_not_share_a_result(cached):
    client, _, _, _, _, redis, ranked = cached
    urls = [FEED, FEED + '&tag=python', FEED + '&tag=private-tag', POSTS, POSTS + '?hours=7', POSTS + '?tag=python',
            POSTS + '?hours=7&tag=python', TAGS, TAGS + '?hours=7', TAGS + '?limit=7']
    for url in urls:
        get(client, url)
    assert len(redis.values) == len(ranked) == len(urls)
    assert posts(get(client, FEED + '&tag=private-tag')) == []
    assert all(key.startswith('uitconnect:test:trending-') and 'python' not in key and 'private' not in key
               for key in redis.values)


@pytest.mark.parametrize('query', ['', '?mode=following&sort=trending', '?mode=trending&search=python',
                                   '?sort=most-liked'])
def test_personal_and_search_feeds_never_reach_redis(cached, query):
    client, _, _, _, _, redis, _ = cached
    get(client, '/api/v1/feed' + query)
    assert redis.calls == 0


@pytest.mark.parametrize('url', [FEED, POSTS, TAGS])
@pytest.mark.parametrize('problem', ['off', 'down', 'full', 'broken'])
def test_redis_problems_only_cost_a_ranking(cached, url, problem, caplog):
    client, _, _, _, _, redis, ranked = cached
    expected = get(client, url)['items']
    if problem == 'off':
        client.app.state.redis = None
    elif problem == 'down':
        redis.get_error = RedisDown('private address')
    elif problem == 'full':
        redis.values.clear()
        redis.set_error = OutOfMemoryError('private address')
    else:
        redis.values = dict.fromkeys(redis.values, '{"items": [')
    calls = redis.calls
    assert get(client, url)['items'] == expected
    assert len(ranked) == 2
    assert 'private address' not in caplog.text
    if problem == 'down':
        # The failed read starts the pause, so the write is skipped as well.
        assert redis.calls == calls + 1
        assert not client.app.state.redis_health.available()
    else:
        # A full Redis still answers, so rate limits and other features must not pause.
        assert client.app.state.redis_health.available()
    if problem == 'broken':
        assert get(client, url)['items'] == expected
        assert len(ranked) == 2  # The broken value was replaced.


def test_errors_of_the_ranking_itself_are_not_hidden(cached, monkeypatch):
    client, _, _, _, _, redis, _ = cached

    def fail(*_args, **_values):
        raise RuntimeError('database failed')
    monkeypatch.setattr(application, 'get_trending_tags', fail)
    with pytest.raises(RuntimeError, match='database failed'):
        client.get(TAGS)
    assert redis.values == {} and client.app.state.redis_health.available()
