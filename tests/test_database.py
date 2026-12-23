import pytest

from app.core.database import validate_database_url
from db_config import load_test_database_url, validate_test_database_url


def test_validate_database_url_accepts_postgresql():
    validate_database_url("postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat")


@pytest.mark.parametrize(
    "url",
    [
        "mysql+pymysql://u:pass@127.0.0.1:3306/fastapi_chat",
        "postgresql://u@127.0.0.1:5432/fastapi_chat",
        "sqlite:///./app.db",
    ],
)
def test_validate_database_url_rejects_other_backends(url):
    with pytest.raises(ValueError, match="postgresql"):
        validate_database_url(url)


def test_load_test_database_url_reads_env_only(monkeypatch):
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql+psycopg://u@127.0.0.1:5432/t")

    assert load_test_database_url() == "postgresql+psycopg://u@127.0.0.1:5432/t"


def test_load_test_database_url_requires_env(monkeypatch):
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)

    with pytest.raises(RuntimeError, match="TEST_DATABASE_URL"):
        load_test_database_url()


@pytest.mark.parametrize(
    "url",
    [
        "sqlite:///test.db",
        "postgresql://u@127.0.0.1:5432/fastapi_chat",
        "postgresql+asyncpg://u@127.0.0.1:5432/fastapi_chat",
    ],
)
def test_validate_test_database_url_rejects_non_postgresql(url):
    with pytest.raises(RuntimeError, match="postgresql"):
        validate_test_database_url(url, None)


def test_validate_test_database_url_rejects_same_database_as_application():
    url = "postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat"

    with pytest.raises(RuntimeError, match="独立"):
        validate_test_database_url(url, url)


def test_validate_test_database_url_rejects_same_database_with_different_credentials():
    app = "postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat"
    test = "postgresql+psycopg://other:secret@127.0.0.1:5432/fastapi_chat"

    with pytest.raises(RuntimeError, match="独立"):
        validate_test_database_url(test, app)


@pytest.mark.parametrize("host", ["localhost", "[::1]"])
def test_validate_test_database_url_rejects_same_database_via_loopback_alias(host):
    app = "postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat"
    test = f"postgresql+psycopg://root@{host}:5432/fastapi_chat"

    with pytest.raises(RuntimeError, match="独立"):
        validate_test_database_url(test, app)


def test_validate_test_database_url_rejects_same_database_via_query_override():
    app = "postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat"
    test = "postgresql+psycopg://root@localhost:5433/other?host=127.0.0.1&port=5432&dbname=fastapi_chat"

    with pytest.raises(RuntimeError, match="独立"):
        validate_test_database_url(test, app)


def test_validate_test_database_url_rejects_same_database_defaulted_from_username():
    app = "postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat"
    test = "postgresql+psycopg://fastapi_chat@127.0.0.1:5432"

    with pytest.raises(RuntimeError, match="独立"):
        validate_test_database_url(test, app)


def test_validate_test_database_url_accepts_distinct_database():
    app = "postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat"
    test = "postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat_test"

    validate_test_database_url(test, app)


def test_validate_test_database_url_accepts_distinct_database_with_default_port():
    app = "postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat"
    test = "postgresql+psycopg://root@127.0.0.1/fastapi_chat_test"

    validate_test_database_url(test, app)
