"""AU-03 hardening: stored tokens, refresh reuse, account enumeration, sessions and rate limits."""

import json
from datetime import timedelta

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core import rate_limit
from app.core.config import settings
from app.core.redis import RedisHealth
from app.core.security import (
    _create_token,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    hash_token,
)
from app.db.outbox import OutboxEvent
from app.modules.auth import application
from app.modules.auth.models import AuthSession, EmailVerificationToken, PasswordResetToken
from app.modules.auth.repository import AuthRepository
from test_api_security_v1 import assert_problem, auth, http_api  # noqa: F401 - shared HTTP/SQLite fixture

PASSWORD = 'correct-password'


@pytest.fixture
def api(http_api):
    """HTTP client, database and one user with a known password."""
    client, db, _, viewer, *_ = http_api
    viewer.password_hash = hash_password(PASSWORD)
    db.commit()
    return client, db, viewer


def login(client, user, password=PASSWORD):
    return client.post('/api/v1/auth/login', json={'identifier': user.email, 'password': password})


def refresh(client, token):
    return client.post('/api/v1/auth/refresh', json={'refresh_token': token})


def session_of(db, token):
    """The stored session behind a refresh token, found the way the API does it."""
    db.expire_all()
    return AuthRepository(db).find_session(token)


def emailed_token(db):
    """The token in the newest queued email link, which is the only place it exists in clear text."""
    payloads = [json.loads(event.payload) for event in db.query(OutboxEvent).all()]
    return payloads[-1]['body'].split('?token=')[1].split()[0]


def test_only_token_digests_are_stored(api):
    client, db, viewer = api
    tokens = login(client, viewer).json()
    stored = session_of(db, tokens['refresh_token'])
    assert stored.refresh_token == hash_token(tokens['refresh_token'])

    client.post('/api/v1/auth/forgot-password', json={'email': viewer.email})
    assert db.query(PasswordResetToken).one().token == hash_token(emailed_token(db))

    db.query(OutboxEvent).delete()
    viewer.is_verified = False
    db.commit()
    client.post('/api/v1/auth/resend-verification', json={'email': viewer.email})
    assert db.query(EmailVerificationToken).one().token == hash_token(emailed_token(db))


@pytest.mark.parametrize('path', ['verify-email', 'reset-password'])
def test_a_digest_read_from_the_database_is_not_a_usable_token(api, path):
    client, db, viewer = api
    viewer.is_verified = path == 'reset-password'
    db.commit()
    client.post('/api/v1/auth/' + ('forgot-password' if viewer.is_verified else 'resend-verification'),
                json={'email': viewer.email})
    digest = (db.query(PasswordResetToken).first() or db.query(EmailVerificationToken).first()).token
    body = {'token': digest} | ({'password': 'new-password'} if path == 'reset-password' else {})
    assert_problem(client.post('/api/v1/auth/' + path, json=body), 400)


def test_reused_refresh_token_revokes_the_session(api):
    client, db, viewer = api
    first = login(client, viewer).json()
    second = refresh(client, first['refresh_token']).json()
    # Move the rotation into the past, beyond the allowance for two tabs refreshing together.
    session_of(db, second['refresh_token']).expires_at -= timedelta(minutes=5)
    db.commit()

    assert_problem(refresh(client, first['refresh_token']), 401)
    assert session_of(db, second['refresh_token']) is None
    assert_problem(refresh(client, second['refresh_token']), 401)
    assert_problem(client.get('/api/v1/auth/me', headers={
        'Authorization': 'Bearer ' + second['access_token']}), 401)


def test_refresh_token_reused_right_after_rotation_keeps_the_session(api):
    client, db, viewer = api
    first = login(client, viewer).json()
    second = refresh(client, first['refresh_token']).json()
    assert_problem(refresh(client, first['refresh_token']), 401)
    assert session_of(db, second['refresh_token']) is not None


def test_forged_refresh_token_cannot_revoke_a_session(api):
    client, db, viewer = api
    tokens = login(client, viewer).json()
    session = session_of(db, tokens['refresh_token'])
    session.expires_at -= timedelta(minutes=5)
    db.commit()
    unsigned = create_refresh_token(viewer.id, session.id)[0].rsplit('.', 1)[0] + '.forged-signature'
    assert_problem(refresh(client, unsigned), 401)
    assert session_of(db, tokens['refresh_token']) is not None


def test_login_does_not_reveal_whether_an_account_exists(api, monkeypatch):
    client, db, viewer = api
    verified = []
    from app.core import security
    real = security.pwd_context.dummy_verify
    monkeypatch.setattr(security.pwd_context, 'dummy_verify', lambda: verified.append(True) or real())

    wrong = assert_problem(login(client, viewer, 'wrong-password'), 401)
    missing = assert_problem(client.post('/api/v1/auth/login', json={
        'identifier': 'nobody@example.com', 'password': 'wrong-password'}), 401)
    viewer.status = 'deleted'
    db.commit()
    deleted = assert_problem(login(client, viewer), 401)
    assert wrong['detail'] == missing['detail'] == deleted['detail']
    assert verified == [True, True]  # A missing or deleted account still costs one Argon2 check.


@pytest.mark.parametrize('state, value', [('status', 'banned'), ('status', 'inactive'), ('is_verified', False)])
def test_account_state_is_shown_only_after_the_correct_password(api, state, value):
    client, db, viewer = api
    setattr(viewer, state, value)
    db.commit()
    sessions = db.query(AuthSession).count()
    assert_problem(login(client, viewer, 'wrong-password'), 401)
    body = assert_problem(login(client, viewer), 403)
    if state == 'is_verified':
        assert body['code'] == 'EMAIL_NOT_VERIFIED'
    assert db.query(AuthSession).count() == sessions


@pytest.mark.parametrize('status', ['active', 'banned', 'inactive', 'deleted', None])
def test_forgot_password_answer_is_the_same_for_every_account(api, status):
    client, db, viewer = api
    if status:
        viewer.status = status
        db.commit()
    response = client.post('/api/v1/auth/forgot-password',
                           json={'email': viewer.email if status else 'nobody@example.com'})
    assert response.status_code == 202
    assert response.json() == {'message': 'If the email exists, a password reset email has been queued.'}
    assert db.query(OutboxEvent).count() == (1 if status == 'active' else 0)


def test_access_token_without_a_session_is_rejected(api):
    client, _, viewer = api
    token = _create_token({'sub': viewer.id, 'type': 'access'}, timedelta(minutes=5))
    assert_problem(client.get('/api/v1/auth/me', headers={'Authorization': 'Bearer ' + token}), 401)


def test_reset_token_is_consumed_once(api, monkeypatch):
    client, db, viewer = api
    client.post('/api/v1/auth/forgot-password', json={'email': viewer.email})
    body = {'token': emailed_token(db), 'password': 'new-password'}

    # Another request uses the token after this one has started, just before it is consumed.
    consume = AuthRepository.consume_reset_token

    def lose_race(self, token, now):
        assert consume(self, token, now) == viewer.id
        return consume(self, token, now)

    with monkeypatch.context() as patch:
        patch.setattr(AuthRepository, 'consume_reset_token', lose_race)
        assert_problem(client.post('/api/v1/auth/reset-password', json=body), 400)

    assert client.post('/api/v1/auth/reset-password', json=body).status_code == 200
    assert_problem(client.post('/api/v1/auth/reset-password', json=body), 400)
    assert login(client, viewer, 'new-password').status_code == 200


def test_register_verify_and_sign_in(http_api):
    client, db, *_ = http_api
    assert client.post('/api/v1/auth/register', json={
        'username': 'fresh', 'email': 'fresh@example.com', 'password': PASSWORD, 'full_name': 'Fresh User',
    }).status_code == 201
    credentials = {'identifier': 'fresh', 'password': PASSWORD}
    assert_problem(client.post('/api/v1/auth/login', json=credentials), 403)
    token = emailed_token(db)
    assert client.post('/api/v1/auth/verify-email', json={'token': token}).status_code == 200
    assert_problem(client.post('/api/v1/auth/verify-email', json={'token': token}), 400)
    assert client.post('/api/v1/auth/login', json=credentials).status_code == 200


def test_change_password_keeps_this_session_and_ends_the_others(api):
    client, db, viewer = api
    current, other = login(client, viewer).json(), login(client, viewer).json()
    headers = {'Authorization': 'Bearer ' + current['access_token']}
    url = '/api/v1/auth/change-password'

    # 400, not 401: a 401 would make the web client refresh its token and send the request again.
    assert_problem(client.post(url, headers=headers, json={
        'current_password': 'wrong-password', 'new_password': 'new-password'}), 400)
    assert client.post(url, headers=headers, json={
        'current_password': PASSWORD, 'new_password': 'new-password'}).status_code == 200

    assert client.get('/api/v1/auth/me', headers=headers).status_code == 200
    assert_problem(refresh(client, other['refresh_token']), 401)
    assert_problem(login(client, viewer), 401)
    assert login(client, viewer, 'new-password').status_code == 200


def test_ending_a_session_rechecks_open_realtime_connections(api, monkeypatch):
    client, db, viewer = api
    signals = []
    monkeypatch.setattr(application, 'access_changed', lambda db, *change: signals.append(change))

    client.post('/api/v1/auth/logout', json={'refresh_token': login(client, viewer).json()['refresh_token']})
    assert signals == [('user', viewer.id)]

    access = {'Authorization': 'Bearer ' + login(client, viewer).json()['access_token']}
    client.post('/api/v1/auth/change-password', headers=access,
                json={'current_password': PASSWORD, 'new_password': 'another-password'})
    assert signals == [('user', viewer.id)] * 2

    client.post('/api/v1/auth/forgot-password', json={'email': viewer.email})
    client.post('/api/v1/auth/reset-password', json={'token': emailed_token(db), 'password': PASSWORD})
    assert signals == [('user', viewer.id)] * 3


def test_session_ids_in_tokens_have_one_spelling():
    """SQL Server returns IDs in upper case, and is_current compares them as text."""
    token = create_access_token('user', 'user@example.com', 'Student', 'ABC')
    assert decode_token(token)['sid'] == 'abc'
    assert decode_token(create_refresh_token('user', 'ABC')[0])['sid'] == 'abc'


def test_sessions_can_be_listed_and_revoked_only_by_their_owner(api, http_api):
    client, db, viewer = api
    owner = http_api[2]
    current, other = login(client, viewer).json(), login(client, viewer).json()
    headers = {'Authorization': 'Bearer ' + current['access_token']}
    current_id = session_of(db, current['refresh_token']).id
    other_id = session_of(db, other['refresh_token']).id

    listed = client.get('/api/v1/auth/sessions', headers=headers)
    assert listed.status_code == 200
    assert {item['id']: item['is_current'] for item in listed.json()}.items() >= {
        current_id: True, other_id: False}.items()
    assert 'refresh_token' not in listed.text and listed.json()[0]['expires_at'].endswith('Z')

    url = f'/api/v1/auth/sessions/{other_id}'
    assert_problem(client.delete(url, headers=auth(owner)), 404)
    assert client.delete(url, headers=headers).status_code == 204
    assert_problem(client.get('/api/v1/auth/me', headers={
        'Authorization': 'Bearer ' + other['access_token']}), 401)
    assert_problem(client.delete('/api/v1/auth/sessions/not-a-uuid', headers=headers), 422)


def test_repeated_logins_are_limited_per_account_not_per_address(api):
    client, _, viewer = api
    for _ in range(settings.auth_rate_limit_requests):
        assert_problem(login(client, viewer, 'wrong-password'), 401)
    response = login(client, viewer)
    assert_problem(response, 429)
    assert 0 < int(response.headers['Retry-After']) <= settings.auth_rate_limit_window_seconds
    # Behind a proxy or on campus Wi-Fi many people share one address, so others can still sign in.
    assert client.post('/api/v1/auth/login', json={
        'identifier': 'someone-else', 'password': 'wrong-password'}).status_code == 401


def test_one_address_cannot_try_many_accounts(api, monkeypatch):
    client, *_ = api
    monkeypatch.setattr(rate_limit, 'settings', settings.model_copy(update={'auth_rate_limit_ip_requests': 3}))
    statuses = [client.post('/api/v1/auth/login', json={
        'identifier': f'account-{index}', 'password': 'wrong-password'}).status_code for index in range(4)]
    assert statuses == [401, 401, 401, 429]


def test_emails_to_one_address_are_limited(api):
    client, db, viewer = api
    statuses = [client.post('/api/v1/auth/forgot-password', json={'email': viewer.email}).status_code
                for _ in range(rate_limit.EMAIL_REQUESTS + 1)]
    assert statuses == [202] * rate_limit.EMAIL_REQUESTS + [429]
    assert db.query(OutboxEvent).count() == rate_limit.EMAIL_REQUESTS


class FakeRedis:
    """Counts like the Lua script; `error` makes every call fail."""

    def __init__(self, error=None):
        self.error, self.keys, self.calls = error, {}, 0

    def eval(self, script, key_count, key, window_ms):
        self.calls += 1
        if self.error:
            raise self.error
        self.keys[key] = self.keys.get(key, 0) + 1
        return [self.keys[key], window_ms]


def use_redis(client, redis):
    client.app.state.redis, client.app.state.redis_health = redis, RedisHealth()


def test_limits_are_shared_through_redis_without_personal_data(api):
    client, _, viewer = api
    redis = FakeRedis()
    use_redis(client, redis)
    for _ in range(settings.auth_rate_limit_requests):
        login(client, viewer, 'wrong-password')
    assert_problem(login(client, viewer), 429)
    assert redis.keys and all(key.startswith(f'uitconnect:{settings.app_env}:auth-rate-limit:v1:') for key in redis.keys)
    assert viewer.email not in str(redis.keys) and 'testclient' not in str(redis.keys)


def test_limits_continue_in_memory_while_redis_is_down(api):
    client, _, viewer = api
    redis = FakeRedis(RedisConnectionError('redis is down'))
    use_redis(client, redis)
    statuses = [login(client, viewer, 'wrong-password').status_code
                for _ in range(settings.auth_rate_limit_requests + 1)]
    assert statuses == [401] * settings.auth_rate_limit_requests + [429]
    assert redis.calls == 1  # The shared pause stops the other requests from waiting for a timeout.


def test_memory_limiter_forgets_old_windows_and_has_a_size_limit(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(rate_limit, 'monotonic', lambda: now[0])
    monkeypatch.setattr(rate_limit, 'MAX_KEYS', 3)
    limiter = rate_limit.InMemoryRateLimiter()
    assert limiter.hit('a', 60) == (1, 60)
    now[0] += 20
    assert limiter.hit('a', 60) == (2, 40)
    now[0] += 40
    assert limiter.hit('a', 60) == (1, 60)
    for key in 'bcdef':
        limiter.hit(key, 60)
    assert len(limiter._windows) == 3
