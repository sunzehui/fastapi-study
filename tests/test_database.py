import pytest

from app.core.database import validate_database_url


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
