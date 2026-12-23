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


def test_validate_test_database_url_rejects_non_postgresql():
    with pytest.raises(RuntimeError, match="postgresql"):
        validate_test_database_url("sqlite:///test.db", None)


def test_validate_test_database_url_rejects_same_database_as_application():
    url = "postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat"

    with pytest.raises(RuntimeError, match="独立"):
        validate_test_database_url(url, url)


def test_validate_test_database_url_accepts_distinct_database():
    app = "postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat"
    test = "postgresql+psycopg://root@127.0.0.1:5432/fastapi_chat_test"

    validate_test_database_url(test, app)
