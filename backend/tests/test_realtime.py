"""Realtime behavior through production routes, JWTs, transactions and a running hub."""

import asyncio
import json
import time
from datetime import datetime, timedelta
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import MetaData, Uuid, create_engine
from sqlalchemy.dialects.mssql import UNIQUEIDENTIFIER
from sqlalchemy.orm import sessionmaker
from starlette.websockets import WebSocketDisconnect

from app import factory
from app.api.v1 import realtime as endpoint
from app.core import lifespan as lifecycle
from app.core import realtime
from app.core.config import Settings, settings
from app.core.realtime import Connection, RealtimeHub, RedisRelay
from app.core.security import _create_token, create_access_token, create_refresh_token
from app.db.base import Base
from app.db.session import get_db
from app.db.uow import UnitOfWork
from app.modules.auth.models import AuthSession
from app.modules.moderation.models import Report
from app.modules.notifications.models import Notification
from app.modules.notifications.repository import NotificationRepository
from app.modules.posts.models import Post
from app.modules.users.models import Follow, User

ORIGIN = {'origin': 'http://localhost:3000'}
URL = '/api/v1/ws'


@pytest.fixture
def sessions(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path / "realtime.db"}', connect_args={'check_same_thread': False, 'timeout': 10})
    metadata = MetaData()
    for table in Base.metadata.sorted_tables:
        copied = table.to_metadata(metadata)
        for column in copied.columns:
            if isinstance(column.type, UNIQUEIDENTIFIER):
                column.type = Uuid(as_uuid=False)
            if column.server_default is not None and 'NEWSEQUENTIALID' in str(column.server_default.arg):
                column.server_default = None
    metadata.create_all(engine)
    yield sessionmaker(bind=engine, autoflush=False)
    engine.dispose()


@pytest.fixture
def data(sessions):
    with sessions() as db:
        def user(name, role='Student', **values):
            return User(id=str(uuid4()), username=name, full_name=name, email=f'{name}@example.test',
                        password_hash='hash', provider='local', role=role, is_verified=True,
                        **{'status': 'active', **values})
        people = {name: user(name) for name in ('owner', 'viewer', 'other')}
        people['admin'] = user('admin', 'admin')
        db.add_all(people.values())
        db.flush()
        # Each person has one signed-in session, whose ID equals the user ID (see bearer).
        db.add_all(AuthSession(id=item.id, user_id=item.id, refresh_token=f'digest-{name}',
                               expires_at=datetime.utcnow() + timedelta(days=1)) for name, item in people.items())
        post = Post(user_id=people['owner'].id, title='Realtime post', content='Body', status='active')
        db.add(post)
        db.commit()
        yield {**{name: item.id for name, item in people.items()}, 'post': post.id}


@pytest.fixture
def client(sessions, tmp_path, monkeypatch):
    monkeypatch.setattr(factory, 'settings', settings.model_copy(update={
        'realtime_enabled': True, 'upload_dir': str(tmp_path / 'uploads')}))
    monkeypatch.setattr(lifecycle, 'engine', MagicMock())
    monkeypatch.setattr(endpoint, 'SessionLocal', sessions)
    # Short heartbeats bound every wait below, so a missing event fails instead of hanging.
    monkeypatch.setattr(realtime, 'HEARTBEAT_SECONDS', 0.25)
    app = factory.create_app()

    def database():
        with sessions() as db:
            yield db
    app.dependency_overrides[get_db] = database
    with TestClient(app) as running:
        yield running
    assert not realtime.hub.running


def bearer(user_id, role='Student'):
    """Access token of the session that the `data` fixture created for this user."""
    return create_access_token(user_id, 'user@example.test', role, user_id)


def headers(user_id):
    return {'Authorization': f'Bearer {bearer(user_id)}'}


def wait_for(ws, *types, seen=None):
    for _ in range(40):
        message = ws.receive_json()
        if message['type'] in types:
            return message
        if message['type'] != 'heartbeat' and seen is not None:
            seen.append(message)
    pytest.fail(f'No {types} received')


def closed_with(ws):
    for _ in range(40):
        try:
            ws.receive_json()
        except WebSocketDisconnect as error:
            return error.code
    pytest.fail('Socket stayed open')


class Socket:
    """An authenticated socket, optionally subscribed to topics."""

    def __init__(self, client, user_id, *topics):
        self.context = client.websocket_connect(URL, headers=ORIGIN)
        self.user_id, self.topics = user_id, topics

    def __enter__(self):
        ws = self.context.__enter__()
        ws.send_json({'type': 'auth', 'token': bearer(self.user_id)})
        wait_for(ws, 'ready')
        for topic in self.topics:
            ws.send_json({'type': 'subscribe', 'topic': topic})
            wait_for(ws, 'subscribed')
        return ws

    def __exit__(self, *error):
        return self.context.__exit__(*error)


# Handshake

@pytest.mark.parametrize('origin', [{}, {'origin': 'https://evil.example'}])
def test_unknown_origins_are_rejected_before_accept(client, origin):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(URL, headers=origin):
            pytest.fail('Accepted')


@pytest.mark.parametrize('message, code', [
    ({'type': 'subscribe', 'topic': 'post:1'}, 4401), ({'type': 'auth'}, 4400),
    ({'type': 'auth', 'token': 'invalid'}, 4401), ([], 4400),
])
def test_first_message_must_authenticate(client, message, code):
    with client.websocket_connect(URL, headers=ORIGIN) as ws:
        ws.send_json(message)
        assert closed_with(ws) == code


def test_refresh_and_expired_tokens_and_silence_are_rejected(client, data, monkeypatch):
    expired = _create_token({'sub': data['owner'], 'type': 'access', 'sid': data['owner']}, timedelta(seconds=-5))
    without_session = _create_token({'sub': data['owner'], 'type': 'access'}, timedelta(minutes=5))
    for token in (create_refresh_token(data['owner'], data['owner'])[0], expired, without_session):
        with client.websocket_connect(URL, headers=ORIGIN) as ws:
            ws.send_json({'type': 'auth', 'token': token})
            assert closed_with(ws) == 4401
    monkeypatch.setattr(endpoint, 'AUTH_TIMEOUT_SECONDS', 0.05)
    with client.websocket_connect(URL, headers=ORIGIN) as ws:
        assert closed_with(ws) == 4408


@pytest.mark.parametrize('change', [
    {'status': 'banned'}, {'status': 'deleted'}, {'username': None}, {'is_verified': False},
])
def test_accounts_refused_by_rest_cannot_connect(client, sessions, data, change):
    with sessions() as db:
        for field, value in change.items():
            setattr(db.get(User, data['viewer']), field, value)
        db.commit()
    with client.websocket_connect(URL, headers=ORIGIN) as ws:
        ws.send_json({'type': 'auth', 'token': bearer(data['viewer'])})
        assert closed_with(ws) == 4403


def test_disabled_realtime_tells_clients_to_stop(client, data, monkeypatch):
    monkeypatch.setattr(realtime.hub, 'loop', None)
    with client.websocket_connect(URL, headers=ORIGIN) as ws:
        assert closed_with(ws) == 4404


# Session lifetime

def test_expiry_is_enforced_while_the_client_keeps_sending(client, data):
    token = _create_token({'sub': data['viewer'], 'type': 'access', 'sid': data['viewer']}, timedelta(seconds=2))
    with client.websocket_connect(URL, headers=ORIGIN) as ws:
        ws.send_json({'type': 'auth', 'token': token})
        wait_for(ws, 'ready')
        started = time.monotonic()
        with pytest.raises(WebSocketDisconnect) as closed:
            while time.monotonic() - started < 6:
                ws.send_json({'type': 'unsubscribe', 'topic': 'post:1'})
                ws.receive_json()
        assert closed.value.code == 4401


def test_new_token_extends_the_session_and_must_match_the_user(client, data):
    token = _create_token({'sub': data['viewer'], 'type': 'access', 'sid': data['viewer']}, timedelta(seconds=2))
    with client.websocket_connect(URL, headers=ORIGIN) as ws:
        ws.send_json({'type': 'auth', 'token': token})
        wait_for(ws, 'auth.expiring')
        ws.send_json({'type': 'auth', 'token': bearer(data['viewer'])})
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline:
            assert ws.receive_json()['type'] == 'heartbeat'
        ws.send_json({'type': 'auth', 'token': bearer(data['other'])})
        assert closed_with(ws) == 4401


def end_session(sessions, user_id):
    """Remove the session directly in the database, without any realtime signal."""
    with sessions() as db:
        db.delete(db.get(AuthSession, user_id))
        db.commit()


def test_a_token_of_an_ended_session_cannot_connect(client, sessions, data):
    end_session(sessions, data['viewer'])
    with client.websocket_connect(URL, headers=ORIGIN) as ws:
        ws.send_json({'type': 'auth', 'token': bearer(data['viewer'])})
        assert closed_with(ws) == 4401


def test_signing_out_a_device_closes_only_its_connections(client, sessions, data):
    phone = str(uuid4())
    with sessions() as db:
        db.add(AuthSession(id=phone, user_id=data['viewer'], refresh_token='digest-phone',
                           expires_at=datetime.utcnow() + timedelta(days=1)))
        db.commit()
    with Socket(client, data['viewer']) as laptop, client.websocket_connect(URL, headers=ORIGIN) as ws:
        ws.send_json({'type': 'auth', 'token': create_access_token(data['viewer'], 'user@example.test', 'Student', phone)})
        wait_for(ws, 'ready')
        response = client.delete(f'/api/v1/auth/sessions/{phone}', headers=headers(data['viewer']))
        assert response.status_code == 204, response.text
        assert closed_with(ws) == 4401
        laptop.send_json({'type': 'subscribe', 'topic': f"post:{data['post']}"})
        wait_for(laptop, 'subscribed')


def test_a_renewed_token_must_belong_to_an_active_session(client, data):
    with Socket(client, data['viewer']) as ws:
        ws.send_json({'type': 'auth', 'token': create_access_token(
            data['viewer'], 'user@example.test', 'Student', str(uuid4()))})
        assert closed_with(ws) == 4401


def test_ban_closes_open_connections(client, data):
    with Socket(client, data['viewer']) as ws:
        response = client.put(f"/api/v1/admin/users/{data['viewer']}/ban", json={'reason': 'spam'}, headers=headers(data['admin']))
        assert response.status_code == 200, response.text
        assert closed_with(ws) == 4403


@pytest.fixture
def fast_recheck(monkeypatch):
    monkeypatch.setattr(realtime, 'RECHECK_SECONDS', 0.3)


def test_periodic_check_catches_changes_without_a_signal(fast_recheck, client, sessions, data):
    with Socket(client, data['viewer'], f"post:{data['post']}") as ws:
        with sessions() as db:
            db.get(Post, data['post']).status = 'rejected'
            db.commit()
        assert wait_for(ws, 'subscription.revoked')['topic'] == f"post:{data['post']}"
        with sessions() as db:
            db.get(User, data['viewer']).status = 'banned'
            db.commit()
        assert closed_with(ws) == 4403


def test_periodic_check_notices_an_ended_session(fast_recheck, client, sessions, data):
    with Socket(client, data['viewer']) as ws:
        end_session(sessions, data['viewer'])
        assert closed_with(ws) == 4401


def test_message_rate_and_protocol_errors_close_only_that_socket(client, data):
    with Socket(client, data['owner']) as healthy:
        with Socket(client, data['viewer']) as ws:
            for _ in range(endpoint.MAX_MESSAGES + 1):
                ws.send_json({'type': 'unsubscribe', 'topic': 'post:1'})
            assert closed_with(ws) == 4429
        for text in ('{', 'x' * 9000, '{"type": "unknown"}'):
            with Socket(client, data['viewer']) as ws:
                ws.send_text(text)
                assert closed_with(ws) == 4400
        healthy.send_json({'type': 'subscribe', 'topic': f"post:{data['post']}"})
        wait_for(healthy, 'subscribed')


# Notifications

def test_like_reaches_every_tab_of_the_recipient_only(client, data):
    with Socket(client, data['owner']) as first, Socket(client, data['owner']) as second, \
            Socket(client, data['other']) as stranger:
        assert client.put(f"/api/v1/posts/{data['post']}/likes/me", headers=headers(data['viewer'])).status_code < 300
        events = [wait_for(ws, 'notification.created') for ws in (first, second)]
        stored = client.get('/api/v1/notifications', headers=headers(data['owner'])).json()
        assert [event['data'] for event in events] == [
            {'notification_id': stored[0]['id'], 'notification_type': 'post_like'}] * 2
        assert events[0]['v'] == 1 and events[0]['topic'] is None
        assert client.put(f"/api/v1/notifications/{stored[0]['id']}/read", headers=headers(data['owner'])).status_code == 200
        assert wait_for(second, 'notification.changed')['data'] == {'change': 'read'}
        seen = []
        stranger.send_json({'type': 'subscribe', 'topic': f"post:{data['post']}"})
        wait_for(stranger, 'subscribed', seen=seen)
        assert seen == []


def test_rollback_and_failed_commit_emit_nothing_and_callback_errors_are_contained(sessions, monkeypatch):
    calls = []
    with sessions() as db:
        with pytest.raises(ValueError):
            with UnitOfWork(db) as uow:
                uow.after_commit(lambda: calls.append('rolled back'))
                raise ValueError
        monkeypatch.setattr(db, 'commit', MagicMock(side_effect=RuntimeError))
        with pytest.raises(RuntimeError):
            with UnitOfWork(db) as uow:
                uow.after_commit(lambda: calls.append('commit failed'))
        monkeypatch.undo()
        with UnitOfWork(db) as uow:
            uow.after_commit(lambda: 1 / 0)
            uow.after_commit(lambda: calls.append('committed'))
    assert calls == ['committed']


def test_pagination_unread_count_and_read_all_are_owner_scoped(client, sessions, data):
    with sessions() as db:
        db.add_all([Notification(user_id=data['owner'], type='follow', title=str(i)) for i in range(5)])
        db.add(Notification(user_id=data['other'], type='follow', title='Private'))
        db.commit()
    owner = headers(data['owner'])
    page = client.get('/api/v1/notifications?limit=2', headers=owner).json()
    rest = client.get(f"/api/v1/notifications?limit=100&before_id={page[-1]['id']}", headers=owner).json()
    assert [item['title'] for item in page + rest] == ['4', '3', '2', '1', '0']
    assert len(client.get('/api/v1/notifications', headers=owner).json()) == 5
    assert client.get('/api/v1/notifications?limit=0', headers=owner).status_code == 422
    assert client.get('/api/v1/notifications/unread-count', headers=owner).json() == {'unread_count': 5}
    assert client.put('/api/v1/notifications/read-all', headers=owner).json() == {'updated_count': 5}
    assert client.put('/api/v1/notifications/read-all', headers=owner).json() == {'updated_count': 0}
    assert client.get('/api/v1/notifications/unread-count', headers=headers(data['other'])).json() == {'unread_count': 1}


def test_unread_filters_use_sql_server_syntax():
    from sqlalchemy.dialects import mssql
    from sqlalchemy.orm import Session

    statements = []

    class Recorder(Session):
        def execute(self, statement, *args, **kwargs):
            statements.append(str(statement.compile(dialect=mssql.dialect())))
            raise InterruptedError

    repository = NotificationRepository(Recorder())
    for call in (lambda: repository.for_user('id', unread_only=True), lambda: repository.unread_count('id'),
                 lambda: repository.mark_all_read('id')):
        with pytest.raises(InterruptedError):
            call()
    assert len(statements) == 3
    for statement in statements:
        # T-SQL has no boolean literals: `IS 0` is a syntax error there but works on SQLite.
        assert 'is_read = 0' in statement and 'IS 0' not in statement


# Topics

def test_subscription_policy_matches_rest(client, sessions, data):
    with sessions() as db:
        db.get(Post, data['post']).status = 'pending'
        db.commit()
    topic = f"post:{data['post']}"
    for name, allowed in (('owner', True), ('admin', True), ('viewer', False)):
        status = client.get(f"/api/v1/posts/{data['post']}", headers=headers(data[name])).status_code
        assert (status == 200) == allowed
        with Socket(client, data[name]) as ws:
            ws.send_json({'type': 'subscribe', 'topic': topic})
            message = wait_for(ws, 'subscribed', 'subscription.error')
            assert (message['type'] == 'subscribed') == allowed
            assert allowed or message['data'] == {'code': 'FORBIDDEN'}


def test_subscription_errors_keep_the_connection_open(client, data):
    with Socket(client, data['viewer']) as ws:
        for topic, code in (('post:999', 'NOT_FOUND'), ('admin:moderation', 'FORBIDDEN'), ('post:01', 'INVALID_TOPIC'),
                            ('post:99999999999', 'INVALID_TOPIC'), ('post:9999999999', 'INVALID_TOPIC'),
                            ('user:1', 'INVALID_TOPIC'), (None, 'INVALID_TOPIC')):
            ws.send_json({'type': 'subscribe', 'topic': topic})
            assert wait_for(ws, 'subscription.error')['data'] == {'code': code}
        ws.send_json({'type': 'subscribe', 'topic': f"post:{data['post']}"})
        wait_for(ws, 'subscribed')


def test_comments_and_engagement_reach_subscribers_without_content(client, data):
    topic = f"post:{data['post']}"
    with Socket(client, data['other'], topic) as ws:
        created = client.post(f"/api/v1/posts/{data['post']}/comments", json={'content': 'Secret text'}, headers=headers(data['viewer']))
        assert created.status_code == 201
        event = wait_for(ws, 'comment.created')
        assert event['topic'] == topic
        assert event['data'] == {'post_id': data['post'], 'comment_id': created.json()['id']}
        assert 'Secret text' not in json.dumps(event)
        assert wait_for(ws, 'post.engagement')['data'] == {
            'post_id': data['post'], 'likes_count': 0, 'comments_count': 1, 'shares_count': 0}
        client.put(f"/api/v1/posts/{data['post']}/likes/me", headers=headers(data['viewer']))
        assert wait_for(ws, 'post.engagement')['data']['likes_count'] == 1
        client.delete(f"/api/v1/posts/{data['post']}/likes/me", headers=headers(data['viewer']))
        assert wait_for(ws, 'post.engagement')['data']['likes_count'] == 0


@pytest.mark.parametrize('how', ['edit', 'delete'])
def test_losing_visibility_revokes_viewers_but_not_author_or_admin(client, data, how):
    topic = f"post:{data['post']}"
    path = f"/api/v1/posts/{data['post']}"
    with Socket(client, data['viewer'], topic) as viewer, Socket(client, data['owner'], topic) as owner:
        if how == 'edit':
            assert client.patch(path, json={'title': 'Edited'}, headers=headers(data['owner'])).status_code == 200
        else:
            assert client.delete(path, headers=headers(data['owner'])).status_code == 204
        assert wait_for(viewer, 'subscription.revoked')['topic'] == topic
        if how == 'delete':
            assert wait_for(owner, 'subscription.revoked')['topic'] == topic
            return
        client.put(f'{path}/likes/me', headers=headers(data['admin']))
        assert wait_for(owner, 'post.engagement')['data']['likes_count'] == 1
        seen = []
        viewer.send_json({'type': 'subscribe', 'topic': topic})
        wait_for(viewer, 'subscription.error', seen=seen)
        assert 'post.engagement' not in [event['type'] for event in seen]


def test_moderation_topic_follows_submissions_and_reports(client, data):
    with Socket(client, data['admin'], 'admin:moderation') as ws:
        created = client.post('/api/v1/posts', json={'title': 'New post', 'content': 'Body'}, headers=headers(data['viewer'])).json()
        assert wait_for(ws, 'moderation.queue_changed')['data'] == {'kind': 'post', 'id': created['id']}
        report = client.post(f"/api/v1/posts/{data['post']}/reports", json={'reason': 'spam'}, headers=headers(data['viewer'])).json()
        assert wait_for(ws, 'moderation.queue_changed')['data'] == {'kind': 'report', 'id': report['id']}


def test_hidden_comment_signals_viewers(client, sessions, data):
    with Socket(client, data['other'], f"post:{data['post']}") as ws:
        comment = client.post(f"/api/v1/posts/{data['post']}/comments", json={'content': 'Bad'}, headers=headers(data['viewer'])).json()
        client.post(f"/api/v1/posts/{data['post']}/comments/{comment['id']}/reports", json={'reason': 'spam'}, headers=headers(data['owner']))
        with sessions() as db:
            report = db.query(Report).one().id
        from app.modules.moderation import application
        from app.modules.moderation.schemas import ReportModerate
        with sessions() as db:
            application.moderate_report(db, db.get(User, data['admin']), report, ReportModerate(status='resolved', action='hide_comment'))
        assert wait_for(ws, 'comment.removed')['data'] == {'post_id': data['post'], 'comment_id': comment['id']}
        assert wait_for(ws, 'post.engagement')['data']['comments_count'] == 0


def test_editing_and_deleting_a_comment_signal_viewers(client, data):
    path = f"/api/v1/posts/{data['post']}/comments"
    comment = client.post(path, json={'content': 'First'}, headers=headers(data['viewer'])).json()['id']
    expected = {'post_id': data['post'], 'comment_id': comment}
    with Socket(client, data['other'], f"post:{data['post']}") as ws:
        assert client.patch(f'{path}/{comment}', json={'content': 'Private edit'}, headers=headers(data['viewer'])).status_code == 200
        event = wait_for(ws, 'comment.updated')
        assert event['data'] == expected and 'Private edit' not in json.dumps(event)
        assert client.delete(f'{path}/{comment}', headers=headers(data['viewer'])).status_code == 204
        assert wait_for(ws, 'comment.removed')['data'] == expected
        assert wait_for(ws, 'post.engagement')['data']['comments_count'] == 0


# Trigger rules

def notices(sessions):
    with sessions() as db:
        return [(row.user_id, row.type, row.post_id, row.comment_id) for row in db.query(Notification).order_by(Notification.id)]


def test_reply_to_the_post_author_creates_one_notification_for_the_new_comment(client, sessions, data):
    path = f"/api/v1/posts/{data['post']}/comments"
    parent = client.post(path, json={'content': 'Parent'}, headers=headers(data['owner'])).json()
    reply = client.post(path, json={'content': 'Reply', 'parent_id': parent['id']}, headers=headers(data['viewer'])).json()
    assert notices(sessions) == [(data['owner'], 'reply', data['post'], reply['id'])]


def test_pending_share_notifies_admins_then_the_original_author_on_approval(client, sessions, data):
    with sessions() as db:
        # The original author also follows the sharer and must still receive one notification.
        db.add_all([Follow(follower_id=data['owner'], following_id=data['viewer']),
                    Follow(follower_id=data['other'], following_id=data['viewer'])])
        db.commit()
    shared = client.post(f"/api/v1/posts/{data['post']}/shares", headers=headers(data['viewer'])).json()['post_id']
    assert notices(sessions) == [(data['admin'], 'post_pending', shared, None)]
    from app.modules.moderation import application
    with sessions() as db:
        application.approve_post(db, db.get(User, data['admin']), shared)
    assert set(notices(sessions)[1:]) == {
        (data['viewer'], 'post_approved', shared, None), (data['owner'], 'post_share', shared, None),
        (data['other'], 'new_post', shared, None)}
    assert len(notices(sessions)) == 4


@pytest.mark.parametrize('author', ['viewer', 'admin'])
def test_approving_an_edited_share_again_announces_it_only_once(client, sessions, data, author):
    from app.modules.moderation import application

    def approve():
        with sessions() as db:
            assert application.approve_post(db, db.get(User, data['admin']), shared)['status'] == 'active'

    def announced():
        return sorted((kind, user) for user, kind, *_ in notices(sessions) if kind in ('post_share', 'new_post'))

    with sessions() as db:
        db.add(Follow(follower_id=data['other'], following_id=data[author]))
        db.commit()
    shared = client.post(f"/api/v1/posts/{data['post']}/shares", headers=headers(data[author])).json()['post_id']
    if author == 'viewer':
        assert announced() == []
        # A rejection is not a publication: the approval that follows is still the first one.
        with sessions() as db:
            application.reject_post(db, db.get(User, data['admin']), shared)
        assert client.patch(f'/api/v1/posts/{shared}', json={'title': 'Fixed'}, headers=headers(data[author])).status_code == 200
        approve()
    expected = [('new_post', data['other']), ('post_share', data['owner'])]
    assert announced() == expected
    edit = {'title': 'Edited'} | ({'status': 'pending'} if author == 'admin' else {})
    assert client.patch(f'/api/v1/posts/{shared}', json=edit, headers=headers(data[author])).json()['status'] == 'pending'
    approve()
    assert announced() == expected


def test_resubmission_notifies_admins_once_and_inactive_followers_are_skipped(client, sessions, data):
    path = f"/api/v1/posts/{data['post']}"
    for title in ('First edit', 'Second edit'):
        assert client.patch(path, json={'title': title}, headers=headers(data['owner'])).status_code == 200
    assert notices(sessions) == [(data['admin'], 'post_pending', data['post'], None)]
    with sessions() as db:
        db.get(User, data['viewer']).status = 'banned'
        db.add(Follow(follower_id=data['viewer'], following_id=data['admin']))
        db.commit()
    assert client.post('/api/v1/posts', json={'title': 'Announcement', 'content': 'Body'}, headers=headers(data['admin'])).status_code == 201
    assert len(notices(sessions)) == 1


# Hub and relay

async def eventually(condition, timeout=5):
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.01)


async def allow(connections):
    return {connection: {topic: None for topic in connection.topics} for connection in connections}


def types(connection):
    return [json.loads(connection.outbox.get_nowait())['type'] for _ in range(connection.outbox.qsize())]


def test_slow_client_is_closed_without_affecting_others_and_users_are_capped():
    async def scenario():
        hub = RealtimeHub()
        await hub.start(allow)
        slow, fast = Connection('A', time.time() + 60), Connection('a', time.time() + 60)
        assert hub.add(slow) and hub.add(fast)
        for _ in range(realtime.QUEUE_SIZE + 1):
            hub.publish('user', 'a', 'notification.created', {})
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            types(fast)
        assert slow.close_code == realtime.CLOSE_OVERLOADED and slow.closed.is_set()
        assert not fast.closed.is_set()
        for _ in range(realtime.MAX_CONNECTIONS_PER_USER - 2):
            assert hub.add(Connection('a', 0))
        assert not hub.add(Connection('a', 0))
        await hub.stop()
        assert fast.closed.is_set()
    asyncio.run(scenario())


def test_failed_check_after_a_known_change_closes_affected_connections_only():
    async def fail(connections):
        raise RuntimeError('database unavailable')

    async def scenario():
        hub = RealtimeHub()
        await hub.start(fail)
        affected, unrelated = Connection('a', 0), Connection('b', 0)
        hub.add(affected), hub.add(unrelated)
        hub.publish('access', 'user:a', '', {})
        await eventually(affected.closed.is_set)
        assert affected.close_code == realtime.CLOSE_OVERLOADED and not unrelated.closed.is_set()
        await hub.stop()
    asyncio.run(scenario())


class FakeRedis:
    """In-memory Pub/Sub with a switchable outage."""

    def __init__(self):
        self.up, self.listeners = True, []

    async def publish(self, channel, payload):
        if not self.up:
            raise ConnectionError
        for queue in self.listeners:
            queue.put_nowait({'type': 'message', 'data': payload})

    def pubsub(self):
        server, queue = self, asyncio.Queue()

        class PubSub:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *error):
                if queue in server.listeners:
                    server.listeners.remove(queue)

            async def subscribe(self, channel):
                if not server.up:
                    raise ConnectionError
                server.listeners.append(queue)
                queue.put_nowait({'type': 'subscribe', 'data': 1})

            async def get_message(self, timeout):
                if not server.up:
                    raise ConnectionError
                try:
                    return await asyncio.wait_for(queue.get(), 0.02)
                except TimeoutError:
                    return None
        return PubSub()

    async def aclose(self):
        pass


def test_relay_reaches_other_instances_once_and_resyncs_after_an_outage(monkeypatch):
    async def scenario():
        server = FakeRedis()
        monkeypatch.setattr(realtime.Redis, 'from_url', lambda *args, **kwargs: server)
        first, second = RealtimeHub(), RealtimeHub()
        for hub in (first, second):
            await hub.start(allow, 'redis://unused', 'test')
        here, there = Connection('u', 0), Connection('u', 0)
        first.add(here), second.add(there)
        await eventually(lambda: len(server.listeners) == 2)
        first.publish('user', 'U', 'notification.created', {})
        await eventually(lambda: there.outbox.qsize() == 1)
        await asyncio.sleep(0.05)
        assert types(here) == types(there) == ['notification.created']

        server.up = False
        started = time.monotonic()
        first.publish('user', 'u', 'notification.created', {})
        await eventually(lambda: here.outbox.qsize() == 1)
        assert time.monotonic() - started < 0.5, 'Local delivery must not wait for Redis'
        await asyncio.sleep(0.1)
        types(here)
        server.up = True
        await eventually(lambda: here.outbox.qsize() and there.outbox.qsize())
        assert set(types(there)) == {'resync'} and set(types(here)) == {'resync'}
        await first.stop()
        await second.stop()
    asyncio.run(scenario())


def test_unreachable_redis_does_not_block_startup_or_shutdown():
    async def scenario():
        hub = RealtimeHub()
        started = time.monotonic()
        await hub.start(allow, 'redis://127.0.0.1:1/0', 'test')
        connection = Connection('u', 0)
        hub.add(connection)
        hub.publish('user', 'u', 'notification.created', {})
        await eventually(lambda: connection.outbox.qsize() == 1)
        await hub.stop()
        assert time.monotonic() - started < 2
    asyncio.run(scenario())


def test_relay_ignores_malformed_messages():
    async def scenario():
        received = []
        relay = RedisRelay('', 'test', received.append, client=FakeRedis())
        for payload in ('{', '[]', '{}', json.dumps({'origin': relay.origin})):
            relay._receive(payload)
        assert received == []
    asyncio.run(scenario())


def test_redis_url_requires_tls_outside_local_and_stays_secret():
    values = settings.model_dump() | {'jwt_secret_key': 'x' * 40}
    with pytest.raises(ValueError, match='rediss'):
        Settings(**values | {'app_env': 'staging', 'redis_url': 'redis://cache.example.test'})
    with pytest.raises(ValueError, match='REDIS_URL'):
        Settings(**values | {'redis_url': 'http://cache'})
    config = Settings(**values | {'app_env': 'staging', 'redis_url': 'rediss://user:hidden@cache'})
    assert 'hidden' not in repr(config)
