import os
import subprocess
import sys
import traceback

import pytest
from pydantic import ValidationError

from app.core.config import DEFAULT_JWT_SECRET, PLACEHOLDER_JWT_SECRETS, Settings


@pytest.fixture
def config_env(monkeypatch):
    for name in list(os.environ):
        if name.lower() in Settings.model_fields:
            monkeypatch.delenv(name)
    monkeypatch.setenv("DATABASE_URL", "sqlite+pysqlite:///:memory:")
    monkeypatch.setenv("FRONTEND_URL", "http://localhost:3000")
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "http://localhost:3000")


def test_environment_overrides_dotenv(config_env, monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("ACCESS_TOKEN_EXPIRE_MINUTES=15\nUNRELATED_VALUE=ignored\n")
    monkeypatch.setenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30")
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", " http://localhost:3000, https://ui.example.com/ , ")
    config = Settings(_env_file=env_file)
    assert config.access_token_expire_minutes == 30
    assert config.cors_allowed_origins == ["http://localhost:3000", "https://ui.example.com"]


@pytest.mark.parametrize("name", ["DATABASE_URL", "CORS_ALLOWED_ORIGINS"])
def test_required_configuration(config_env, monkeypatch, name):
    monkeypatch.delenv(name)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_frontend_url_has_local_default(config_env, monkeypatch):
    monkeypatch.delenv('FRONTEND_URL')
    assert str(Settings(_env_file=None).frontend_url).rstrip('/') == 'http://localhost:3000'


@pytest.mark.parametrize(("name", "value"), [
    ("DATABASE_URL", "raw-odbc-string"),
    ("FRONTEND_URL", "not-a-url"),
    ("CORS_ALLOWED_ORIGINS", ""),
    ("CORS_ALLOWED_ORIGINS", "*"),
    ("CORS_ALLOWED_ORIGINS", "https://ui.example.com/path"),
    ("ACCESS_TOKEN_EXPIRE_MINUTES", "0"),
    ("REFRESH_TOKEN_EXPIRE_DAYS", "-1"),
    ("APP_PORT", "65536"),
    ("PORT", "not-an-integer"),
    ("RUN_DB_SETUP_ON_START", "maybe"),
    ("JWT_SECRET_KEY", "   "),
    ("JWT_ALGORITHM", "none"),
    ("APP_ENV", "productoin"),
    ("UPLOAD_DIR", "   "),
])
def test_invalid_environment_values(config_env, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


@pytest.mark.parametrize("secret", [None, "short", *sorted(PLACEHOLDER_JWT_SECRETS)])
def test_production_rejects_missing_default_and_weak_secrets(config_env, monkeypatch, secret):
    monkeypatch.setenv("APP_ENV", "production")
    if secret is not None:
        monkeypatch.setenv("JWT_SECRET_KEY", secret)
    with pytest.raises(ValidationError, match="Production requires"):
        Settings(_env_file=None)


def test_development_can_use_default_secret(config_env):
    assert Settings(_env_file=None).jwt_secret_key.get_secret_value() == DEFAULT_JWT_SECRET


def test_production_accepts_custom_secret_and_redacts_secrets(config_env, monkeypatch):
    secret = "e63b84e876a9b70b95f28476eb5933f911f08ed2043439c6b"
    database_url = "mssql+pyodbc://user:private-password@db/forum"
    monkeypatch.setenv("APP_ENV", " PROD ")
    monkeypatch.setenv("JWT_SECRET_KEY", secret)
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("RESEND_API_KEY", "private-resend-key")
    config = Settings(_env_file=None)
    assert config.app_env == "production"
    assert config.jwt_secret_key.get_secret_value() == secret
    assert secret not in repr(config)
    assert database_url not in repr(config)
    assert "private-resend-key" not in repr(config)
    monkeypatch.setenv("PORT", "invalid")
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)
    assert secret not in str(error.value)
    assert database_url not in str(error.value)


@pytest.mark.parametrize("entrypoint", ["app.main", "app.__main__"])
def test_production_fails_before_startup_side_effects(config_env, monkeypatch, entrypoint):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_SECRET_KEY", DEFAULT_JWT_SECRET)
    monkeypatch.setenv("RUN_DB_SETUP_ON_START", "true")
    code = (
        "from unittest.mock import patch\n"
        "with patch('sqlalchemy.create_engine', side_effect=AssertionError('DB_TOUCHED')), "
        "patch('os.execvp', side_effect=AssertionError('SERVER_STARTED')):\n"
        f"    __import__({entrypoint!r})\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode != 0
    assert "Production requires" in result.stderr
    assert "DB_TOUCHED" not in result.stderr
    assert "SERVER_STARTED" not in result.stderr


def test_redis_is_off_by_default(config_env):
    assert Settings(_env_file=None).redis_url.get_secret_value() == ""


@pytest.mark.parametrize(("environment", "url"), [
    ("development", ""), ("production", ""), ("staging", "  "),
    ("development", "redis://redis:6379/0"),
    ("development", "redis://cache.example.com:6379"),
    ("staging", "redis://red-abc123:6379"),
    ("production", "redis://red-abc123:6379"),
    ("production", "rediss://user:hidden@cache.example.com:6380/0"),
])
def test_redis_url_accepts_safe_addresses(config_env, monkeypatch, environment, url):
    monkeypatch.setenv("APP_ENV", environment)
    monkeypatch.setenv("JWT_SECRET_KEY", "e63b84e876a9b70b95f28476eb5933f911f08ed2043439c6b")
    monkeypatch.setenv("REDIS_URL", url)
    assert Settings(_env_file=None).redis_url.get_secret_value() == url.strip()


@pytest.mark.parametrize(("environment", "url"), [
    ("development", "http://:{p}@cache"),
    ("development", "cache:6379?{p}"),
    ("development", "redis://:{p}@"),
    ("development", "redis://:{p}@cache:port"),
    ("development", "redis://user:{p}/rest@cache"),  # An unescaped "/" ends the host part early.
    ("development", "redis://:{p}@cache?socket_timeout=100"),  # Would override the client's limits.
    ("development", "rediss://:{p}@cache?ssl_cert_reqs=none"),  # Would skip certificate checks.
    ("staging", "redis://:{p}@cache.example.com"),
    ("production", "redis://:{p}@10.0.0.5:6379"),
    ("production", "redis://:{p}@[2001:db8::1]:6379"),
])
def test_redis_url_rejects_unsafe_addresses_without_showing_them(config_env, monkeypatch, environment, url):
    monkeypatch.setenv("APP_ENV", environment)
    monkeypatch.setenv("JWT_SECRET_KEY", "e63b84e876a9b70b95f28476eb5933f911f08ed2043439c6b")
    monkeypatch.setenv("REDIS_URL", url.format(p="private-password"))
    with pytest.raises(ValidationError, match="REDIS_URL") as error:
        Settings(_env_file=None)
    # The printed traceback also contains chained errors, which can quote parts of a URL.
    printed = "".join(traceback.format_exception(error.value))
    assert "private-password" not in printed and "example.com" not in printed


def test_redis_password_is_hidden_in_settings(config_env, monkeypatch):
    monkeypatch.setenv("REDIS_URL", "redis://:private-password@cache")
    assert "private-password" not in repr(Settings(_env_file=None))


def test_mail_logo_url_is_empty_or_https(config_env, monkeypatch):
    assert Settings(_env_file=None).mail_logo_url == ""
    monkeypatch.setenv("MAIL_LOGO_URL", "https://cdn.example/logo.png")
    assert Settings(_env_file=None).mail_logo_url == "https://cdn.example/logo.png"
    monkeypatch.setenv("MAIL_LOGO_URL", "http://cdn.example/logo.png")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
