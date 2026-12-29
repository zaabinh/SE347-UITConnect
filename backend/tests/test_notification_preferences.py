"""Notification preferences through the production routes, with real triggers."""

from uuid import uuid4

import pytest
from sqlalchemy import event

from app.core import realtime
from app.db.uow import UnitOfWork
from app.modules.comments.models import Comment
from app.modules.notifications.domain import OPTIONAL_TYPES
from app.modules.notifications.models import Notification, NotificationPreference
from app.modules.notifications.service import create_notification, notify_admins, notify_followers
from app.modules.users.models import Follow
from tests.test_realtime import client, data, headers, sessions  # noqa: F401 - shared fixtures

URL = '/api/v1/notifications/preferences'
ALWAYS_ON = ('post_approved', 'post_rejected', 'post_moderation', 'comment_moderation', 'post_reported',
             'comment_reported', 'report_update', 'account_status', 'post_pending', 'post_report', 'comment_report')


def choices(response):
    assert response.status_code == 200, response.text
    return {item['type']: item['in_app'] for item in response.json()['items']}


def turn(client, user_id, enabled, *types):  # noqa: F811
    return choices(client.patch(URL, headers=headers(user_id), json={
        'items': [{'type': name, 'in_app': enabled} for name in types]}))


def received(sessions, user_id):  # noqa: F811
    with sessions() as db:
        return [row.type for row in db.query(Notification).filter(Notification.user_id == user_id).order_by(Notification.id)]


@pytest.fixture
def signals(monkeypatch):
    """(user_id, notification type) of every notification.created signal that was sent."""
    sent = []
    publish = realtime.hub.publish

    def record(scope, key, event_type, payload):
        if event_type == 'notification.created':
            sent.append((key, payload['notification_type']))
        return publish(scope, key, event_type, payload)

    monkeypatch.setattr(realtime.hub, 'publish', record)
    return sent


@pytest.fixture
def trigger(client, sessions, data):  # noqa: F811
    """Make `viewer` do what notifies `owner` about each optional type. Every action must succeed."""
    viewer, post = headers(data['viewer']), data['post']
    with sessions() as db:
        db.add(Follow(follower_id=data['owner'], following_id=data['admin']))
        comment_by_owner = Comment(post_id=post, user_id=data['owner'], content='Parent')
        db.add(comment_by_owner)
        db.commit()
        parent = comment_by_owner.id
    admin = headers(data['admin'])

    def comment(**extra):
        return client.post(f'/api/v1/posts/{post}/comments', headers=viewer, json={'content': 'Hello', **extra})

    def again(path):
        client.delete(path, headers=viewer)
        return client.put(path, headers=viewer)

    actions = {
        'post_like': lambda: again(f'/api/v1/posts/{post}/likes/me'),
        'comment': comment,
        'reply': lambda: comment(parent_id=parent),
        'follow': lambda: again(f"/api/v1/users/{data['owner']}/followers/me"),
        'post_share': lambda: client.post(f'/api/v1/posts/{post}/shares', headers=admin, json={}),
        'new_post': lambda: client.post('/api/v1/posts', headers=admin, json={
            'title': f'Followed author {uuid4()}', 'content': 'Body', 'tags': []}),
    }

    def run(name):
        response = actions[name]()
        assert response.status_code in (200, 201), (name, response.text)
    return run


def test_defaults_apply_without_rows(client, data, sessions):  # noqa: F811
    assert choices(client.get(URL, headers=headers(data['owner']))) == OPTIONAL_TYPES
    with sessions() as db:
        assert db.query(NotificationPreference).count() == 0


@pytest.mark.parametrize('name', OPTIONAL_TYPES)
def test_turning_a_type_off_and_on(client, data, sessions, signals, trigger, name):  # noqa: F811
    owner = data['owner']
    turn(client, owner, False, name)
    trigger(name)
    # Nothing arrives instead of it either: no `comment` for a reply, no `new_post` for a share.
    assert received(sessions, owner) == []
    assert [item for item in signals if item[0] == owner] == []

    turn(client, owner, True, name)
    assert received(sessions, owner) == []  # skipped notifications are not created later
    trigger(name)
    assert received(sessions, owner) == [name]
    assert [item for item in signals if item[0] == owner] == [(owner, name)]


def test_turning_off_keeps_existing_notifications_unread(client, data, sessions, trigger):  # noqa: F811
    trigger('post_like')
    turn(client, data['owner'], False, 'post_like')

    assert received(sessions, data['owner']) == ['post_like']
    count = client.get('/api/v1/notifications/unread-count', headers=headers(data['owner']))
    assert count.json() == {'unread_count': 1}


def test_update_changes_only_the_given_types_of_the_caller(client, data, sessions):  # noqa: F811
    assert turn(client, data['owner'], False, 'reply') == {**OPTIONAL_TYPES, 'reply': False}
    expected = {**OPTIONAL_TYPES, 'reply': False, 'follow': False}
    assert turn(client, data['owner'], False, 'follow') == expected
    assert turn(client, data['owner'], False, 'follow') == expected  # repeating is harmless
    assert choices(client.get(URL, headers=headers(data['owner']))) == expected
    assert choices(client.get(URL, headers=headers(data['viewer']))) == OPTIONAL_TYPES
    with sessions() as db:
        assert db.query(NotificationPreference).count() == 2


GOOD = {'type': 'follow', 'in_app': False}


@pytest.mark.parametrize('body', [
    {'items': [GOOD, {'type': 'missing', 'in_app': False}]},
    *({'items': [GOOD, {'type': name, 'in_app': False}]} for name in ALWAYS_ON),
    {'items': [GOOD, GOOD]},
    {'items': [GOOD, {'type': 'reply', 'in_app': False, 'email': True}]},
    {'items': [GOOD, {'type': 'reply', 'in_app': 'no'}]},
    {'items': [GOOD, {'type': 'reply'}]},
    {'items': [GOOD], 'user_id': 'someone-else'},
    {'items': []},
])
def test_invalid_update_saves_nothing(client, data, sessions, body):  # noqa: F811
    assert client.patch(URL, headers=headers(data['owner']), json=body).status_code == 422
    with sessions() as db:
        assert db.query(NotificationPreference).count() == 0


def test_sign_in_is_required(client, data):  # noqa: F811
    assert client.get(URL).status_code == 401
    assert client.patch(URL, json={'items': [GOOD]}).status_code == 401


def test_other_types_ignore_stored_choices(sessions, data):  # noqa: F811
    with sessions() as db:
        db.add_all(NotificationPreference(user_id=data['admin'], notification_type=name, channel='in_app', enabled=False)
                   for name in ALWAYS_ON)
        db.commit()
        with UnitOfWork(db):
            for name in ALWAYS_ON:
                assert create_notification(db, user_id=data['admin'], actor_id=None, notification_type=name, title=name)
            assert len(notify_admins(db, actor_id=None, notification_type='post_report', title='Report')) == 1
    assert received(sessions, data['admin']) == [*ALWAYS_ON, 'post_report']


def test_followers_are_filtered_with_a_constant_number_of_queries(sessions, data):  # noqa: F811
    def publish(db):
        statements = []

        def count(conn, cursor, statement, *args):
            if statement.lstrip().upper().startswith('SELECT'):
                statements.append(statement)

        event.listen(db.get_bind(), 'before_cursor_execute', count)
        try:
            with UnitOfWork(db):
                created = notify_followers(db, author_id=data['owner'], notification_type='new_post', title='New')
                recipients = {item.user_id for item in created}
        finally:
            event.remove(db.get_bind(), 'before_cursor_execute', count)
        return recipients, len(statements)

    with sessions() as db:
        db.add(Follow(follower_id=data['viewer'], following_id=data['owner']))
        db.commit()
        one, queries_for_one = publish(db)
        db.add_all(Follow(follower_id=data[name], following_id=data['owner']) for name in ('other', 'admin'))
        db.add_all([
            NotificationPreference(user_id=data['other'], notification_type='new_post', channel='in_app', enabled=False),
            NotificationPreference(user_id=data['admin'], notification_type='new_post', channel='in_app', enabled=True),
            NotificationPreference(user_id=data['viewer'], notification_type='follow', channel='in_app', enabled=False),
        ])
        db.commit()
        several, queries_for_several = publish(db)

    assert one == {data['viewer']}
    assert several == {data['viewer'], data['admin']}
    assert queries_for_several == queries_for_one == 1
