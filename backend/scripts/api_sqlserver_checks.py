"""HTTP and concurrency checks restricted to the disposable migration database."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.orm import sessionmaker


def verify_api(engine):
    assert engine.dialect.name == 'mssql'
    assert engine.url.database.startswith('UITConnect_Alembic_Verify_')
    from app.factory import create_app
    from app.core.security import create_access_token, create_refresh_token, hash_token
    from app.db.session import get_db
    from app.modules.auth.models import AuthCallbackCode, AuthSession, PasswordResetToken
    from app.modules.users.models import User
    from app.modules.posts.models import PostLike, PostShare, PostView
    from app.modules.moderation.models import AdminAuditLog, Report
    from app.modules.notifications.models import Notification, NotificationPreference

    sessions = sessionmaker(engine, expire_on_commit=False)
    accounts = [User(id=str(uuid4()), username=f'api_probe_{index}',
                     email=f'api_probe_{index}@example.test', full_name=f'API probe {index}',
                     password_hash=uuid4().hex, role='admin' if index == 0 else 'Student',
                     status='active', provider='local', is_verified=True) for index in range(3)]
    # Each account is signed in once; the session has the account's ID.
    refresh_tokens = [create_refresh_token(user.id, user.id) for user in accounts]
    reset_token = uuid4().hex + uuid4().hex[:8]
    with sessions.begin() as db:
        db.add_all(accounts)
        db.flush()
        db.add_all(AuthSession(id=user.id, user_id=user.id, refresh_token=hash_token(token),
                               expires_at=expires_at.replace(tzinfo=None))
                   for user, (token, expires_at) in zip(accounts, refresh_tokens))
        db.add(PasswordResetToken(user_id=accounts[1].id, token=hash_token(reset_token),
                                  expires_at=datetime.utcnow() + timedelta(minutes=5)))

    app = create_app()
    def get_test_db():
        with sessions() as db:
            yield db
    app.dependency_overrides[get_db] = get_test_db
    headers = [{'Authorization': 'Bearer ' + create_access_token(user.id, user.email, user.role, user.id)} for user in accounts]

    def count(model):
        with sessions() as db:
            return db.scalar(select(func.count()).select_from(model))

    # No lifespan is entered: every request session is explicitly bound to the scratch DB.
    with closing(TestClient(app, raise_server_exceptions=False)) as client:
        created = client.post('/api/v1/posts', headers=headers[1], json={
            'title': 'Bài viết kiểm tra SQL Server', 'content': 'Contract verification', 'tags': [],
        })
        assert created.status_code == 201, created.text
        post_id = created.json()['id']
        path = f'/api/v1/posts/{post_id}'
        assert client.get(path, headers=headers[2]).status_code == 403
        moderation = f'/api/v1/admin/posts/{post_id}/moderation'
        approved = client.put(moderation, headers=headers[0], json={'status': 'active'})
        assert approved.status_code == 200, approved.text
        with sessions() as db:
            notice = db.scalar(select(Notification).where(Notification.type == 'post_approved', Notification.post_id == post_id))
            assert 'Bài viết kiểm tra SQL Server' in notice.message, 'Notification text must keep Vietnamese accents.'
        audit_count, notice_count = count(AdminAuditLog), count(Notification)
        assert client.put(moderation, headers=headers[0], json={'status': 'active'}).status_code == 200
        assert count(AdminAuditLog) == audit_count and count(Notification) == notice_count
        assert client.put(moderation, headers=headers[0], json={'status': 'rejected', 'reason': 'Lạc chủ đề'}).status_code == 409
        before = count(PostView)
        detail = client.get(path, headers=headers[2])
        assert detail.status_code == 200, detail.text
        assert 'email' not in detail.json()['author']
        assert detail.json()['created_at'].endswith('Z')
        assert count(PostView) == before
        assert client.post(path + '/views', headers=headers[2]).status_code == 204
        assert count(PostView) == before + 1

        def like(_):
            with closing(TestClient(app, raise_server_exceptions=False)) as requester:
                return requester.put(path + '/likes/me', headers=headers[2])
        likes_before = count(PostLike)
        notices_before = count(Notification)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(like, range(2)))
        assert [response.status_code for response in results] == [200, 200], [response.text for response in results]
        assert count(PostLike) == likes_before + 1
        assert count(Notification) == notices_before + 1
        for _ in range(2):
            removed = client.delete(path + '/likes/me', headers=headers[2])
            assert removed.status_code == 204 and removed.content == b''

        shares_before = count(PostShare)
        shares = [client.post(path + '/shares', headers=headers[2], json={'caption': 'Probe'}) for _ in range(2)]
        assert [response.status_code for response in shares] == [201, 201], [response.text for response in shares]
        assert shares[0].json()['post_id'] != shares[1].json()['post_id']
        assert count(PostShare) == shares_before + 2

        comment = client.post(path + '/comments', headers=headers[2], json={'content': 'SQL Server comment probe'})
        assert comment.status_code == 201, comment.text
        assert 'email' not in comment.json()['author']
        assert comment.json()['created_at'].endswith('Z')

        def report(_):
            with closing(TestClient(app, raise_server_exceptions=False)) as requester:
                return requester.post(path + '/reports', headers=headers[2], json={'reason': 'spam'})
        reports_before = count(Report)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(report, range(2)))
        assert sorted(response.status_code for response in results) == [201, 409], [response.text for response in results]
        assert count(Report) == reports_before + 1

        # Two first-time updates that share a type: both succeed, and neither loses the other's choice.
        def turn_off(types):
            with closing(TestClient(app, raise_server_exceptions=False)) as requester:
                return requester.patch('/api/v1/notifications/preferences', headers=headers[1], json={
                    'items': [{'type': name, 'in_app': False} for name in types]})
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(turn_off, (['post_like', 'comment'], ['post_like', 'follow'])))
        assert [response.status_code for response in results] == [200, 200], [response.text for response in results]
        saved = client.get('/api/v1/notifications/preferences', headers=headers[1]).json()['items']
        assert {item['type'] for item in saved if not item['in_app']} == {'post_like', 'comment', 'follow'}, saved
        assert count(NotificationPreference) == 3
        notices_before = count(Notification)
        assert client.put(path + '/likes/me', headers=headers[2]).status_code == 200
        assert count(Notification) == notices_before, 'A type that is turned off must not be stored.'

        # Two requests with the same one-time token: SQL Server must let exactly one through.
        def race(url, body):
            def send(_):
                with closing(TestClient(app, raise_server_exceptions=False)) as requester:
                    return requester.post('/api/v1/auth/' + url, json=body).status_code
            with ThreadPoolExecutor(max_workers=2) as pool:
                return sorted(pool.map(send, range(2)))

        assert race('refresh', {'refresh_token': refresh_tokens[2][0]}) == [200, 401]
        listed = client.get('/api/v1/auth/sessions', headers=headers[2])
        assert [(item['id'], item['is_current']) for item in listed.json()] == [(accounts[2].id, True)], listed.text
        assert race('reset-password', {'token': reset_token, 'password': 'new-password'}) == [200, 400]
        assert client.get('/api/v1/auth/me', headers=headers[1]).status_code == 401, 'A reset ends every session.'
        assert client.delete(f'/api/v1/auth/sessions/{accounts[2].id}', headers=headers[2]).status_code == 204
        assert client.get('/api/v1/auth/me', headers=headers[2]).status_code == 401

    # A sign-in code points to both the user and the session; deleting the user must remove both,
    # and the user's notification preferences.
    user = User(username='code_probe', email='code_probe@example.test', full_name='Code probe', password_hash='x')
    with sessions.begin() as db:
        db.add(user)
        db.flush()
        session = AuthSession(user_id=user.id, refresh_token=uuid4().hex, expires_at=datetime.utcnow())
        db.add(session)
        db.flush()
        db.add(AuthCallbackCode(code_hash=uuid4().hex, session_id=session.id, user_id=user.id,
                                next_path='/feed', expires_at=datetime.utcnow()))
        db.add(NotificationPreference(user_id=user.id, notification_type='follow', channel='in_app', enabled=False))
    with sessions.begin() as db:
        db.execute(delete(User).where(User.id == user.id))
    assert count(AuthCallbackCode) == 0
    assert count(NotificationPreference) == 3
    print('PASS: concurrent notification preference updates are both kept, respected and removed with the user.')
    print('PASS: concurrent refresh and password reset have one winner; sessions list, revoke and cascade correctly.')
    print('PASS: real SQL Server HTTP contracts, private DTO filtering, read-only GET, atomic shares and concurrent idempotent likes/reports.')
