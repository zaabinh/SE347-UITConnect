"""Supported-flow smoke tests on an isolated real DB session and production routers."""

from uuid import uuid4

import pytest
from sqlalchemy import text

from app.modules.users.models import User
from scripts.deployment_smoke import request_json, run_smoke
from test_api_security_v1 import auth, http_api  # noqa: F401 - reuse isolated HTTP/SQLite fixture


def test_post_and_notification_writes(http_api):
    client, _, owner, viewer, admin, post, notification, _ = http_api
    author = auth(owner)
    reader = auth(viewer)
    path = f'/api/v1/posts/{post.id}'
    edited = client.patch(path, headers=author, json={'title': 'Edited smoke post'})
    assert edited.status_code == 200
    assert edited.json()['status'] == 'pending'
    assert client.get(path, headers=reader).status_code == 403
    approved = client.put(f'/api/v1/admin/posts/{post.id}/moderation', headers=auth(admin),
                          json={'status': 'active'})
    assert approved.status_code == 200
    assert client.get(path, headers=reader).json()['title'] == 'Edited smoke post'

    actions = [f'{path}/likes/me', f'{path}/bookmarks/me', f'/api/v1/users/{owner.id}/followers/me']
    for url in actions:
        assert client.put(url, headers=reader).status_code == 200
    detail = client.get(path, headers=reader).json()
    assert detail['is_liked'] and detail['is_bookmarked']
    comment = client.post(f'{path}/comments', headers=reader, json={'content': 'Smoke comment'})
    assert comment.status_code == 201
    comments = client.get(f'{path}/comments', headers=author).json()
    assert any(item['id'] == comment.json()['id'] for item in comments)
    for url in actions:
        assert client.delete(url, headers=reader).status_code == 204

    notification_id = notification.id
    item = f'/api/v1/notifications/{notification_id}'
    assert client.put(f'{item}/read', headers=author).json()['is_read']
    assert client.delete(item, headers=author).status_code == 204
    remaining = client.get('/api/v1/notifications', headers=author).json()
    assert all(entry['id'] != notification_id for entry in remaining)
    # Only an admin can delete a post with active comments.
    blocked = client.delete(path, headers=author)
    assert blocked.status_code == 400
    removed = client.delete(path, headers=auth(admin))
    assert removed.status_code == 204
    assert client.get(path, headers=reader).status_code == 404


def test_supported_auth_posts_feed_tags_and_interactions(http_api):
    client, db, owner, viewer, admin, *_ = http_api
    assert db.execute(text('SELECT 1')).scalar_one() == 1
    username = 'smoke_' + uuid4().hex[:12]
    password = 'Smoke-Test-Password-2026!'
    registered = client.post('/api/v1/auth/register', json={
        'username': username, 'email': f'{username}@example.com',
        'password': password, 'full_name': 'Smoke Test',
    })
    assert registered.status_code == 201, registered.text
    registered_user = db.query(User).filter(User.username == username).one()
    registered_user.is_verified = True
    db.commit()
    login = client.post('/api/v1/auth/login', json={'identifier': username, 'password': password})
    assert login.status_code == 200, login.text
    tokens = login.json()
    headers = {'Authorization': 'Bearer ' + tokens['access_token']}
    me = client.get('/api/v1/auth/me', headers=headers)
    assert me.status_code == 200
    assert me.json()['username'] == username
    completed = client.put('/api/v1/users/me/profile-completion', headers=headers,
                           json={'username': username, 'full_name': 'Smoke Test', 'interest_tags': ['python']})
    assert completed.status_code == 200
    assert completed.json()['profile_completed'] is True
    tag_name = 'smoke-' + uuid4().hex[:12]
    tag = client.post('/api/v1/admin/tags', headers=auth(admin), json={'name': tag_name})
    assert tag.status_code == 201, tag.text
    created = client.post('/api/v1/posts', headers=headers, json={
        'title': 'Smoke compatibility post', 'content': 'Created in the disposable test database.', 'tags': [tag_name],
    })
    assert created.status_code == 201, created.text
    assert created.json()['status'] == 'pending', created.text
    post_id = created.json()['id']
    approved = client.put(f'/api/v1/admin/posts/{post_id}/moderation', headers=auth(admin), json={'status': 'active'})
    assert approved.status_code == 200, approved.text
    feed = client.get('/api/v1/feed', params={'tag': tag_name}, headers=headers)
    assert feed.status_code == 200
    assert [item['id'] for item in feed.json()['items']] == [post_id]
    liked = client.put(f'/api/v1/posts/{post_id}/likes/me', headers=headers)
    assert liked.status_code == 200, liked.text
    # Run the same read-only checks used against a deployed target through real HTTP routers.
    def request_json(url, request_headers):
        response = client.get(url.removeprefix('http://testserver'), headers=request_headers)
        return response.status_code, response.json()
    run_smoke('http://testserver', tokens['access_token'], request_json)
    removed = client.delete(f'/api/v1/posts/{post_id}', headers=headers)
    assert removed.status_code == 204
    refreshed = client.post('/api/v1/auth/refresh', json={'refresh_token': tokens['refresh_token']})
    assert refreshed.status_code == 200, refreshed.text
    logout = client.post('/api/v1/auth/logout', json={'refresh_token': refreshed.json()['refresh_token']})
    assert logout.status_code == 204
    assert logout.content == b''


def test_deployed_smoke_requires_authentication_without_sending_requests():
    with pytest.raises(ValueError, match='SMOKE_ACCESS_TOKEN'):
        run_smoke('https://api.example.test', '', lambda *_: pytest.fail('must not send requests'))


@pytest.mark.parametrize('transition', ['edit', 'hide', 'delete'])
def test_post_visibility_across_feed_search_profile_and_bookmarks(http_api, transition):
    """Exercise one post through real routers using isolated local test data."""
    client, _, owner, viewer, admin, *_ = http_api
    author, reader, moderator = auth(owner), auth(viewer), auth(admin)
    marker = 'visibility-' + uuid4().hex
    created = client.post('/api/v1/posts', headers=author, json={
        'title': marker, 'content': 'Local visibility smoke test', 'tags': [],
    })
    assert created.status_code == 201, created.text
    post_id = created.json()['id']
    path = f'/api/v1/posts/{post_id}'
    profile = f'/api/v1/users/by-username/{owner.username}'

    def visible_in_lists(expected, bookmarked=False):
        for params in ({'sort': 'latest'}, {'search': marker}, {'sort': 'most-liked'},
                       {'mode': 'trending'}):
            response = client.get('/api/v1/feed', headers=reader, params=params)
            assert response.status_code == 200, response.text
            assert (post_id in {row['id'] for row in response.json()['items']}) is expected
        response = client.get(profile + '/posts', headers=reader)
        assert response.status_code == 200, response.text
        assert (post_id in {row['id'] for row in response.json()}) is expected
        response = client.get('/api/v1/users/me/bookmarks', headers=reader)
        assert response.status_code == 200, response.text
        assert (post_id in {row['id'] for row in response.json()}) is bookmarked

    assert created.json()['status'] == 'pending'
    visible_in_lists(False)
    assert client.get(path, headers=reader).status_code == 403
    own_posts = client.get(profile + '/posts', headers=author).json()
    assert any(row['id'] == post_id and row['status'] == 'pending' for row in own_posts)
    assert client.put(f'/api/v1/admin/posts/{post_id}/moderation', headers=moderator,
                      json={'status': 'active'}).status_code == 200
    assert client.put(path + '/bookmarks/me', headers=reader).status_code == 200
    visible_in_lists(True, bookmarked=True)

    if transition == 'edit':
        response = client.patch(path, headers=author, json={'content': 'Edited for review'})
        assert response.status_code == 200, response.text
        assert response.json()['status'] == 'pending'
    elif transition == 'hide':
        report = client.post(path + '/reports', headers=reader, json={'reason': 'other'})
        assert report.status_code == 201, report.text
        response = client.put(f"/api/v1/admin/reports/{report.json()['id']}/moderation",
                              headers=moderator, json={'status': 'resolved', 'action': 'hide_post'})
        assert response.status_code == 200, response.text
    else:
        assert client.delete(path, headers=author).status_code == 204

    visible_in_lists(False)
    assert client.get(path, headers=reader).status_code == (404 if transition == 'delete' else 403)
    own_posts = client.get(profile + '/posts', headers=author).json()
    assert (post_id in {row['id'] for row in own_posts}) is (transition != 'delete')

    if transition == 'edit':
        rejected = client.put(f'/api/v1/admin/posts/{post_id}/moderation', headers=moderator,
                              json={'status': 'rejected', 'reason': 'Off topic'})
        assert rejected.status_code == 200, rejected.text
        visible_in_lists(False)
        assert client.get(path, headers=reader).status_code == 403


def test_deployed_smoke_fails_on_database_backed_read_without_leaking_token(capsys):
    def failed_read(url, headers):
        return (200, {'status': 'healthy'}) if url.endswith('/health') else (500, {'detail': 'secret'})
    with pytest.raises(RuntimeError, match='HTTP 500'):
        run_smoke('https://api.example.test', 'private-token', failed_read)
    assert 'private-token' not in capsys.readouterr().out


@pytest.mark.parametrize('origin', ['https://user:password@example.com', 'https://example.com/api/v1',
                                  'https://example.com?token=secret'])
def test_deployed_smoke_rejects_non_origin_urls_before_sending_requests(origin):
    with pytest.raises(ValueError, match='API origin'):
        run_smoke(origin, 'private-token', lambda *_: pytest.fail('must not send requests'))


@pytest.mark.parametrize('status', [302, 307])
def test_transport_does_not_follow_redirects_or_forward_token(status):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    paths = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            paths.append(self.path)
            self.send_response(status)
            self.send_header('Location', '/capture')
            self.end_headers()
        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        result = request_json(f'http://127.0.0.1:{server.server_port}/redirect', {'Authorization': 'Bearer private-token'})
        assert result == (status, None)
        assert paths == ['/redirect']
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
