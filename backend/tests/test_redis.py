"""Shared Redis client, health pause and status endpoint. No real Redis is used.

FakeServer is a local socket: it can answer like Redis, or accept a connection and stay silent.
"""

import asyncio
import logging
import socketserver
import threading
from time import monotonic
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redis.exceptions import RedisError

from app import factory
from app.core import lifespan as lifecycle
from app.core.config import settings
from app.core.redis import RedisHealth, create_async_redis, create_redis, redis_key

PASSWORD = 'private-redis-password'
# Port 1 is reserved and has no listener, so connecting to it always fails.
REFUSED = f'redis://:{PASSWORD}@127.0.0.1:1/0'


class FakeServer:
    """Count commands on a random local port and answer +PONG to each, unless silent."""

    def __init__(self, silent=False):
        self.silent = silent
        self.commands = 0
        self.release = threading.Event()
        owner = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                if owner.silent:
                    # Keep the connection open without answering until the test ends.
                    owner.release.wait(10)
                    return
                for line in self.rfile:
                    # Every Redis command starts with an array header such as "*1".
                    if line.startswith(b'*'):
                        owner.commands += 1
                        self.wfile.write(b'+PONG\r\n')

        class Server(socketserver.ThreadingTCPServer):
            daemon_threads = True
            block_on_close = False

        self.server = Server(('127.0.0.1', 0), Handler)
        self.url = f'redis://127.0.0.1:{self.server.server_address[1]}/0'

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.release.set()
        self.server.shutdown()
        self.server.server_close()


class Clock:
    """Time that moves only when a test says so."""

    now = 100.0

    def __call__(self):
        return self.now


def config(url, **values):
    """Test settings with another Redis URL."""
    return settings.model_copy(update={'redis_url': SecretStr(url), **values})


@pytest.fixture
def build(monkeypatch, tmp_path):
    """Build the real app for a Redis URL, with a fake database."""
    def create(url):
        monkeypatch.setattr(factory, 'settings', config(url, upload_dir=str(tmp_path)))
        monkeypatch.setattr(lifecycle, 'engine', MagicMock())
        return factory.create_app()
    return create


def status(client):
    """Read the dependency status and require the documented response shape."""
    response = client.get('/health/dependencies')
    assert response.status_code == 200
    assert list(response.json()) == ['redis']
    return response.json()['redis']


def test_empty_url_turns_redis_off(build):
    assert create_redis(config('')) is None
    assert create_async_redis(config('')) is None
    with TestClient(build('')) as client:
        assert client.app.state.redis is None and client.app.state.redis_async is None
        assert status(client) == 'disabled'


def test_clients_have_bounded_pools_and_timeouts():
    """The redis-py defaults can wait forever, so every limit is checked here."""
    clients = [(create_redis(config(REFUSED)), 20, 0.3),
               (create_async_redis(config(REFUSED)), 10, 0.3),
               (create_async_redis(config(REFUSED), socket_timeout=5), 10, 5)]
    for client, size, socket_timeout in clients:
        pool = client.connection_pool
        assert pool.max_connections == size
        assert pool.timeout == 0.3
        connection = pool.make_connection()
        assert connection.socket_connect_timeout == 0.2
        assert connection.socket_timeout == socket_timeout
        assert connection.retry.get_retries() == 0


def test_silent_server_cannot_hold_a_caller():
    with FakeServer(silent=True) as server:
        client = create_redis(config(server.url))
        started = monotonic()
        with pytest.raises(RedisError):
            client.ping()
        assert monotonic() - started < 1
        client.close()

        async def ping():
            async_client = create_async_redis(config(server.url))
            try:
                await async_client.ping()
            finally:
                await async_client.aclose()
        started = monotonic()
        with pytest.raises(RedisError):
            asyncio.run(ping())
        assert monotonic() - started < 1


def test_silent_server_does_not_hold_the_status_endpoint(build):
    with FakeServer(silent=True) as server, TestClient(build(server.url)) as client:
        started = monotonic()
        assert status(client) == 'degraded'
        assert monotonic() - started < 1


def test_api_works_while_redis_refuses_connections(build, caplog):
    with TestClient(build(REFUSED)) as client:
        assert client.get('/health').json()['status'] == 'healthy'
        response = client.get('/health/dependencies')
        assert response.json() == {'redis': 'degraded'}
        assert '127.0.0.1' not in response.text
        assert client.get('/health').status_code == 200
    assert 'Redis unavailable' in caplog.text
    assert PASSWORD not in caplog.text and '127.0.0.1' not in caplog.text


def test_startup_does_not_contact_redis(build):
    with FakeServer() as server, TestClient(build(server.url)) as client:
        assert client.get('/health').status_code == 200
        assert server.commands == 0


def test_status_pauses_after_a_failure_then_recovers(build):
    with FakeServer() as server, TestClient(build(server.url)) as client:
        clock = Clock()
        client.app.state.redis_health = RedisHealth(clock)
        assert status(client) == 'ok'
        client.app.state.redis_health.failure(RedisError())
        before = server.commands
        clock.now += 4.9
        assert status(client) == 'degraded'
        assert server.commands == before  # Redis was not called during the pause.
        clock.now += 0.2
        assert status(client) == 'ok'
        assert server.commands > before


def test_health_lets_one_probe_through_after_each_pause():
    """Otherwise every waiting request would hang on a dead Redis at the same moment."""
    clock = Clock()
    health = RedisHealth(clock)
    assert health.available() and health.available()
    health.failure(RedisError())
    assert not health.available()
    clock.now += 5
    assert [health.available() for _ in range(3)] == [True, False, False]
    # A probe that was cancelled reports nothing; the next pause still ends.
    clock.now += 5
    assert health.available()
    health.success()
    assert health.available() and health.available()


def test_health_gives_one_probe_to_racing_threads():
    clock = Clock()
    health = RedisHealth(clock)
    health.failure(RedisError())
    clock.now += 5
    start = threading.Barrier(8)
    results = []

    def probe():
        start.wait()
        results.append(health.available())
    threads = [threading.Thread(target=probe) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) == [False] * 7 + [True]


def test_health_logs_only_state_changes_without_error_text(caplog):
    caplog.set_level(logging.INFO, logger='uvicorn.error')
    health = RedisHealth()
    health.success()
    for _ in range(3):
        health.failure(RedisError(PASSWORD))
    for _ in range(3):
        health.success()
    assert [record.getMessage() for record in caplog.records] == [
        'Redis unavailable: RedisError', 'Redis available again']


def test_key_separates_environments():
    assert redis_key(config('', app_env='staging'), 'trending', 'tags', 24) == 'uitconnect:staging:trending:v1:tags:24'
    assert redis_key(config('', app_env='production'), 'a', 'b') != redis_key(config('', app_env='staging'), 'a', 'b')


@pytest.mark.parametrize('startup_fails', [False, True])
def test_both_clients_are_closed(build, monkeypatch, startup_fails):
    """Startup can fail after the clients exist, for example when SQL Server is down."""
    application = build(REFUSED)
    if startup_fails:
        lifecycle.engine.connect.side_effect = RuntimeError('Database unavailable')
    closed = []
    for name in ('create_redis', 'create_async_redis'):
        def wrapped(config, create=getattr(lifecycle, name), name=name):
            client = create(config)
            disconnect = client.connection_pool.disconnect

            # Watch the pool, because closing a client that does not own its pool does nothing.
            def record(*args, **kwargs):
                closed.append(name)
                return disconnect(*args, **kwargs)
            client.connection_pool.disconnect = record
            return client
        monkeypatch.setattr(lifecycle, name, wrapped)
    if startup_fails:
        with pytest.raises(RuntimeError, match='Database unavailable'), TestClient(application):
            pytest.fail('Application accepted requests after failed startup')
    else:
        with TestClient(application):
            assert closed == []
    assert closed == ['create_redis', 'create_async_redis']
    lifecycle.engine.dispose.assert_called_once_with()


def test_status_route_stays_out_of_the_public_contract(build):
    application = build('')
    assert '/health/dependencies' not in application.openapi()['paths']
    route, = [route for route in application.routes if route.path == '/health/dependencies']
    assert route.operation_id == 'system_dependencies'
