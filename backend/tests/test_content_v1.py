"""Frozen content routes and repeatable transitions using the production ORM."""
import json
from pathlib import Path
from uuid import uuid4
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import MetaData, Uuid, create_engine, event
from sqlalchemy.dialects.mssql import UNIQUEIDENTIFIER
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from app.core.exceptions import register_exception_handlers
from app.db.base import Base
from app.db.session import get_db
from app.db.uow import UnitOfWork
from app.modules.auth.dependencies import get_current_user
from app.modules.comments import router as comments
from app.modules.comments.models import Comment
from app.modules.moderation import router as moderation
from app.modules.moderation.models import AdminAuditLog, Report
from app.modules.notifications.models import Notification
from app.modules.posts import router as posts
from app.modules.posts.models import Post, PostLike, Bookmark, PostShare, PostView
from app.modules.posts.repository import PostRepository
from app.modules.feed.application import get_posts_feed
from app.modules.users.models import User


@pytest.fixture
def api():
    engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
    metadata = MetaData()
    for table in Base.metadata.sorted_tables:
        copied = table.to_metadata(metadata)
        for column in copied.columns:
            if isinstance(column.type, UNIQUEIDENTIFIER):
                column.type = Uuid(as_uuid=False)
            if column.server_default is not None and 'NEWSEQUENTIALID' in str(column.server_default.arg):
                column.server_default = None
    metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        def user(name, role='Student'):
            return User(id=str(uuid4()), username=name, email=f'{name}@example.test', full_name=name,
                        password_hash='hash', role=role, status='active', is_verified=True)
        owner, viewer, admin = user('owner'), user('viewer'), user('admin', 'admin')
        db.add_all([owner, viewer, admin])
        db.flush()
        post = Post(user_id=owner.id, title='Original post', slug='original-post', content='Body',
                    status='active', cover_image='https://example.test/cover.png')
        db.add(post)
        db.commit()
        selected = [viewer]
        app = FastAPI(redirect_slashes=False)
        for router in [posts.router, posts.tag_router, comments.router, moderation.router]:
            app.include_router(router, prefix='/api/v1')
        register_exception_handlers(app)
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: selected[0]
        with TestClient(app) as client:
            yield client, db, post, owner, viewer, admin, selected
    engine.dispose()


def test_frozen_content_openapi(api):
    client, *_ = api
    schema = client.get('/openapi.json').json()
    contract = json.loads((Path(__file__).parent / 'api_v1_contract.json').read_text())
    actual = {(method.upper(), path): value for path, methods in schema['paths'].items() for method, value in methods.items()}
    expected = {(e['method'], e['path']): e for e in contract['endpoints']
                if e['operation_id'].startswith(('posts_', 'comments_', 'admin_')) or e['operation_id'] in ('tags_list', 'tags_suggest')}
    assert actual.keys() == expected.keys()
    for key, endpoint in expected.items():
        operation = actual[key]
        assert operation['operationId'] == endpoint['operation_id']
        response = operation['responses'][str(endpoint['status'])]
        if endpoint['response']:
            body = response['content']['application/json']['schema']
            if endpoint['response'].endswith('[]'):
                assert body['type'] == 'array'
                body = body['items']
            assert body['$ref'].endswith('/' + endpoint['response'].removesuffix('[]'))
        else:
            assert 'content' not in response
        if endpoint['request']:
            body = operation['requestBody']['content']['application/json']['schema']
            if endpoint['request'] == 'SharePostRequest':
                body = body['anyOf'][0]
            assert body['$ref'].endswith('/' + endpoint['request'])
    assert not any(path.endswith('/') for _, path in actual)


def test_detail_read_only_and_private_safe(api):
    client, db, post, *_ = api
    commits = []
    event.listen(db, 'after_commit', lambda _: commits.append(True))
    for _ in range(2):
        response = client.get(f'/api/v1/posts/{post.id}')
        assert response.status_code == 200
        body = response.json()
        assert body['views_count'] == 0
        assert body['created_at'].endswith('Z')
        assert set(body['author']) == {'id', 'username', 'full_name', 'avatar_url', 'bio', 'role'}
    assert commits == []
    assert db.query(PostView).count() == 0
    response = client.post(f'/api/v1/posts/{post.id}/views')
    assert response.status_code == 204
    assert not response.content
    assert db.query(PostView).count() == len(commits) == 1


@pytest.mark.parametrize('membership,model,key', [('likes', PostLike, 'liked'), ('bookmarks', Bookmark, 'bookmarked')])
def test_membership_idempotency(api, membership, model, key):
    client, db, post, *_ = api
    path = f'/api/v1/posts/{post.id}/{membership}/me'
    for _ in range(2):
        assert client.put(path).json() == {key: True}
    assert db.query(model).count() == 1
    assert db.query(Notification).count() == (1 if membership == 'likes' else 0)
    for _ in range(2):
        response = client.delete(path)
        assert response.status_code == 204
        assert not response.content
    assert db.query(model).count() == 0
    assert db.query(Notification).count() == (1 if membership == 'likes' else 0)


@pytest.mark.parametrize('state,expected', [('pending', 403), ('rejected', 403), ('deleted', 404)])
@pytest.mark.parametrize('method,suffix,body', [
    ('GET', '', None), ('POST', '/views', None), ('PUT', '/likes/me', None), ('DELETE', '/likes/me', None),
    ('PUT', '/bookmarks/me', None), ('DELETE', '/bookmarks/me', None), ('POST', '/shares', {}),
    ('POST', '/reports', {'reason': 'spam'}), ('GET', '/comments', None),
    ('POST', '/comments', {'content': 'Comment'}), ('POST', '/comments/1/reports', {'reason': 'spam'}),
])
def test_interactions_require_visibility(api, state, expected, method, suffix, body):
    client, db, post, *_ = api
    post.status = state
    db.commit()
    response = client.request(method, f'/api/v1/posts/{post.id}{suffix}', json=body)
    assert response.status_code == expected, response.text
    for model in [PostLike, Bookmark, PostView, PostShare, Report, Comment, Notification]:
        assert db.query(model).count() == 0


@pytest.mark.parametrize('who', ['owner', 'admin'])
def test_owner_and_admin_pending_visibility(api, who):
    client, db, post, owner, _, admin, selected = api
    selected[0] = owner if who == 'owner' else admin
    post.status = 'pending'
    db.commit()
    assert client.get(f'/api/v1/posts/{post.id}').status_code == 200
    assert client.get(f'/api/v1/posts/{post.id}/comments').status_code == 200
    post.status = 'deleted'
    db.commit()
    assert client.get(f'/api/v1/posts/{post.id}').status_code == 404
    assert client.put(f'/api/v1/posts/{post.id}/likes/me').status_code == 404


def test_patch_omission_and_null(api):
    client, _, post, owner, _, _, selected = api
    selected[0] = owner
    path = f'/api/v1/posts/{post.id}'
    for payload in [{}, {'title': None}, {'content': None}, {'tags': None}, {'status': None}]:
        assert client.patch(path, json=payload).status_code == 422
    response = client.patch(path, json={'title': 'Updated title'})
    assert response.status_code == 200
    assert response.json()['cover_image'] == 'https://example.test/cover.png'
    assert response.json()['content'] == 'Body'
    response = client.patch(path, json={'cover_image': None})
    assert response.status_code == 200
    assert response.json()['cover_image'] is None


def test_patch_schema_matches_omission_and_null_rules(api):
    client, *_ = api
    schema = client.get('/openapi.json').json()['components']['schemas']['UpdatePostRequest']
    properties = schema['properties']
    for field, expected_type in [('title', 'string'), ('content', 'string'), ('tags', 'array'), ('status', 'string')]:
        assert field not in schema.get('required', [])
        assert properties[field]['type'] == expected_type
        assert 'anyOf' not in properties[field]
    assert 'cover_image' not in schema.get('required', [])
    assert {option['type'] for option in properties['cover_image']['anyOf']} == {'string', 'null'}


def test_patch_rejects_mixed_known_and_unknown_fields_without_persisting(api):
    client, db, post, owner, _, _, selected = api
    selected[0] = owner
    response = client.patch(f'/api/v1/posts/{post.id}', json={'title': 'Updated title', 'unknown': 'value'})
    assert response.status_code == 422
    db.expire_all()
    persisted = db.get(Post, post.id)
    assert persisted.title == 'Original post'
    assert persisted.content == 'Body'
    assert persisted.cover_image == 'https://example.test/cover.png'
    assert persisted.status == 'active'


@pytest.mark.parametrize('content', [' ', '\t\r\n'])
def test_whitespace_comment_rejected_before_writes_and_listing_stays_valid(api, content):
    client, db, post, *_ = api
    path = f'/api/v1/posts/{post.id}/comments'
    with TestClient(client.app, raise_server_exceptions=False) as http:
        response = http.post(path, json={'content': content})
    assert response.status_code == 422
    assert db.query(Comment).count() == db.query(Notification).count() == 0
    assert db.query(Post).count() == 1
    response = client.get(path)
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.parametrize('method', ['POST', 'PATCH'])
@pytest.mark.parametrize('title', ['  abc  ', '     '])
def test_short_title_after_trim_rejected_before_writes(api, method, title):
    client, db, post, owner, _, _, selected = api
    selected[0] = owner
    path = '/api/v1/posts' if method == 'POST' else f'/api/v1/posts/{post.id}'
    payload = {'title': title, 'content': 'Body'}
    with TestClient(client.app, raise_server_exceptions=False) as http:
        response = http.request(method, path, json=payload)
    assert response.status_code == 422
    db.expire_all()
    assert db.query(Post).count() == 1
    assert db.query(Comment).count() == db.query(Notification).count() == 0
    assert db.get(Post, post.id).title == 'Original post'
    assert db.get(Post, post.id).status == 'active'
    assert client.get(f'/api/v1/posts/{post.id}').status_code == 200


def test_valid_titles_and_comment_content_are_trimmed(api):
    client, _, post, _, _, admin, selected = api
    selected[0] = admin
    created = client.post('/api/v1/posts', json={'title': '  Valid title  ', 'content': 'Body'})
    assert created.status_code == 201
    assert created.json()['title'] == 'Valid title'
    updated = client.patch(f"/api/v1/posts/{created.json()['id']}", json={'title': '  Edited title  '})
    assert updated.status_code == 200
    assert updated.json()['title'] == 'Edited title'
    comment = client.post(f'/api/v1/posts/{post.id}/comments', json={'content': '  Valid comment  '})
    assert comment.status_code == 201
    assert comment.json()['content'] == 'Valid comment'


def test_repeat_share_has_unique_slug_and_bounded_title(api):
    client, db, post, *_ = api
    post.title = 'A' * 255
    db.commit()
    results = [client.post(f'/api/v1/posts/{post.id}/shares', json={'caption': 'hello'}) for _ in range(2)]
    assert [r.status_code for r in results] == [201, 201]
    ids = [r.json()['post_id'] for r in results]
    assert len(set(ids)) == 2
    for response in results:
        body = response.json()
        assert body['original_post_id'] == post.id
        assert response.headers['location'] == f"/api/v1/posts/{body['post_id']}"
        shared = db.get(Post, body['post_id'])
        assert len(shared.title) <= 255
        assert len(shared.slug) <= 255
    assert len({db.get(Post, id).slug for id in ids}) == db.query(PostShare).count() == 2


def test_comment_tree_author_privacy_and_utc(api):
    client, _, post, *_ = api
    path = f'/api/v1/posts/{post.id}/comments'
    parent = client.post(path, json={'content': 'Parent'})
    assert parent.status_code == 201
    assert client.post(path, json={'content': 'Reply', 'parent_id': parent.json()['id']}).status_code == 201
    tree = client.get(path).json()
    assert len(tree) == len(tree[0]['replies']) == 1
    for comment in [tree[0], tree[0]['replies'][0]]:
        assert comment['created_at'].endswith('Z')
        assert set(comment['author']) == {'id', 'username', 'full_name', 'avatar_url', 'bio', 'role'}


def test_deleted_ancestors_keep_only_live_descendants(api):
    client, db, post, *_ = api
    path = f'/api/v1/posts/{post.id}/comments'
    root = client.post(path, json={'content': 'Original root'}).json()['id']
    child = client.post(path, json={'content': 'Original child', 'parent_id': root}).json()['id']
    leaf = client.post(path, json={'content': 'Live reply', 'parent_id': child}).json()['id']
    assert client.put(f'{path}/{root}/likes/me').status_code == 200
    for comment_id in (root, child):
        assert client.delete(f'{path}/{comment_id}').status_code == 204
    first, = client.get(path).json()
    second, = first['replies']
    assert [first['id'], second['id']] == [root, child]
    for item in (first, second):
        assert item['status'] == 'deleted' and item['content'] == '[deleted]'
        assert item['likes_count'] == 0 and not item['is_liked']
    assert second['replies'][0]['content'] == 'Live reply'
    assert db.get(Comment, root).content == 'Original root'
    assert client.delete(f'{path}/{leaf}').status_code == 204
    assert client.get(path).json() == []


def test_comment_patch_filters_replies_and_returns_viewer_likes(api):
    client, db, post, owner, viewer, _, selected = api
    path = f'/api/v1/posts/{post.id}/comments'
    root = client.post(path, json={'content': 'Parent'}).json()['id']
    for content in ('Deleted reply', 'Hidden reply', 'Live reply'):
        reply = client.post(path, json={'content': content, 'parent_id': root}).json()
        if content == 'Deleted reply':
            assert client.delete(f"{path}/{reply['id']}").status_code == 204
        elif content == 'Hidden reply':
            db.get(Comment, reply['id']).status = 'hidden'
            db.commit()
    for user in (owner, viewer):
        selected[0] = user
        assert client.put(f'{path}/{root}/likes/me').status_code == 200
    response = client.patch(f'{path}/{root}', json={'content': ' Edited '})
    assert response.status_code == 200
    edited = response.json()
    assert edited['content'] == 'Edited'
    assert edited['likes_count'] == 2 and edited['is_liked']
    assert [item['content'] for item in edited['replies']] == ['Live reply']
    assert client.get(path).json() == [edited]
    reply_id = edited['replies'][0]['id']
    assert client.delete(f'{path}/{root}').status_code == 204
    nested = client.patch(f'{path}/{reply_id}', json={'content': 'Edited reply'}).json()
    assert nested['parent_id'] == root and nested['content'] == 'Edited reply'
    assert client.get(path).json()[0]['replies'] == [nested]


def test_comment_query_count_is_independent_of_thread_size(api):
    client, db, post, owner, viewer, _, selected = api
    path = f'/api/v1/posts/{post.id}/comments'
    root = client.post(path, json={'content': 'Root'}).json()['id']
    assert client.put(f'{path}/{root}/likes/me').status_code == 200
    selected[0] = owner
    queries = []
    event.listen(db.get_bind(), 'before_cursor_execute', lambda *args: queries.append(1))
    assert client.get(path).json()[0]['is_liked'] is False
    single = len(queries)
    db.add_all(Comment(post_id=post.id, user_id=viewer.id, parent_id=root, content=str(i)) for i in range(30))
    db.commit()
    queries.clear()
    tree = client.get(path).json()
    assert len(tree[0]['replies']) == 30
    assert tree[0]['likes_count'] == 1
    assert len(queries) == single == 2


def test_post_terminal_decision_idempotency(api):
    client, db, post, _, _, admin, selected = api
    selected[0] = admin
    post.status = 'pending'
    db.commit()
    path = f'/api/v1/admin/posts/{post.id}/moderation'
    response = client.put(path, json={'status': 'active'})
    assert response.status_code == 200
    assert response.json()['status'] == 'active'
    assert response.json()['created_at'].endswith('Z')
    notices = db.query(Notification).count()
    assert client.put(path, json={'status': 'active'}).status_code == 200
    conflict = client.put(path, json={'status': 'rejected', 'reason': 'Off topic'})
    assert conflict.status_code == 409
    assert conflict.json()['code'] == 'POST_ALREADY_MODERATED'
    assert db.query(AdminAuditLog).count() == 1
    assert db.query(Notification).count() == notices
    assert db.get(Post, post.id).status == 'active'


def test_report_terminal_decision_compares_action(api):
    client, db, post, _, _, admin, selected = api
    created = client.post(f'/api/v1/posts/{post.id}/reports', json={'reason': 'spam'})
    assert created.status_code == 201
    selected[0] = admin
    path = f"/api/v1/admin/reports/{created.json()['id']}/moderation"
    payload = {'status': 'resolved', 'action': 'hide_post'}
    assert client.put(path, json=payload).status_code == 200
    notices = db.query(Notification).count()
    assert client.put(path, json={**payload, 'notes': 'repeat'}).status_code == 200
    for payload in [{'status': 'dismissed'}, {'status': 'resolved', 'action': 'ban_author'}]:
        response = client.put(path, json=payload)
        assert response.status_code == 409
        assert response.json()['code'] == 'REPORT_ALREADY_MODERATED'
    assert db.query(AdminAuditLog).count() == 1
    assert db.query(Notification).count() == notices


def test_ban_unban_retry_and_deleted_user(api):
    client, db, _, owner, _, admin, selected = api
    selected[0] = admin
    path = f'/api/v1/admin/users/{owner.id}/ban'
    for _ in range(2):
        response = client.put(path, json={'reason': 'spam'})
        assert response.status_code == 200
        assert response.json()['status'] == 'banned'
    assert db.query(AdminAuditLog).count() == db.query(Notification).count() == 1
    for _ in range(2):
        response = client.delete(path)
        assert response.status_code == 200
        assert response.json()['status'] == 'active'
    assert db.query(AdminAuditLog).count() == db.query(Notification).count() == 2
    owner.status = 'deleted'
    db.commit()
    assert client.delete(path).status_code == 404
    assert client.put(path, json={'reason': None}).status_code == 404
    assert db.get(User, owner.id).status == 'deleted'


def test_tag_routes_and_empty_pages(api):
    client, _, _, _, _, admin, selected = api
    selected[0] = admin
    created = client.post('/api/v1/admin/tags', json={'name': 'Python'})
    assert created.status_code == 201
    assert created.json()['created_at'].endswith('Z')
    tag_id = created.json()['id']
    assert client.get('/api/v1/tags').json() == [created.json()]
    assert client.patch(f'/api/v1/admin/tags/{tag_id}', json={}).status_code == 422
    updated = client.patch(f'/api/v1/admin/tags/{tag_id}', json={'name': 'Databases'})
    assert updated.status_code == 200
    assert updated.json()['name'] == 'databases'
    deleted = client.delete(f'/api/v1/admin/tags/{tag_id}')
    assert deleted.status_code == 204
    assert not deleted.content
    assert client.get('/api/v1/tags').json() == []
    assert client.get('/api/v1/admin/posts/pending').json()['meta']['total_pages'] == 0


def test_tag_patch_rejects_mixed_known_and_unknown_fields_without_persisting(api):
    client, db, _, _, _, admin, selected = api
    selected[0] = admin
    created = client.post('/api/v1/admin/tags', json={'name': 'Python'})
    assert created.status_code == 201
    tag_id = created.json()['id']
    response = client.patch(f'/api/v1/admin/tags/{tag_id}', json={'name': 'Databases', 'unknown': 'value'})
    assert response.status_code == 422
    db.expire_all()
    assert client.get('/api/v1/admin/tags').json() == [created.json()]


def test_ranked_pagination_reports_only_servable_candidates(api):
    _, db, post, owner, viewer, *_ = api
    db.add_all([Post(user_id=owner.id, title=f'Candidate {i}', content='Body', status='active',
                     created_at=post.created_at) for i in range(310)])
    db.commit()
    for mode, limit in (("for-you", 200), ("trending", 300)):
        last = limit // 50
        result = get_posts_feed(db, viewer, page=last, page_size=50, mode=mode)
        assert result["meta"]["total"] == limit
        assert result["meta"]["total_pages"] == last
        ids = [item["id"] for item in result["items"]]
        assert len(ids) == 50
        assert ids == sorted(ids, reverse=True)
        assert get_posts_feed(db, viewer, page=last + 1, page_size=50, mode=mode)["items"] == []


def test_post_lock_is_acquired_before_membership_reads(api, monkeypatch):
    client, _, post, *_ = api
    locks = []
    original_lock, original_get = UnitOfWork.lock, PostRepository.get
    def lock(uow, resource):
        locks.append(resource)
        return original_lock(uow, resource)
    def get(repo, post_id):
        assert f'post:{post_id}' in locks
        return original_get(repo, post_id)
    monkeypatch.setattr(UnitOfWork, 'lock', lock)
    monkeypatch.setattr(PostRepository, 'get', get)
    assert client.put(f'/api/v1/posts/{post.id}/likes/me').status_code == 200
