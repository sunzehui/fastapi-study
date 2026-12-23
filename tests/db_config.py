import os

from sqlalchemy.engine import make_url


def load_test_database_url(app_url: str | None = None) -> str:
    value = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not value:
        raise RuntimeError(
            "缺少 TEST_DATABASE_URL；请提供独立的 PostgreSQL 测试库连接串，例如 "
            "postgresql+psycopg://user:pass@127.0.0.1:5432/app_test"
        )
    validate_test_database_url(value, app_url)
    return value


_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _normalized(url):
    query = url.query
    host = str(query.get("host") or url.host or "").strip().lower()
    if host in _LOOPBACK_HOSTS:
        host = "localhost"
    port = query.get("port") or url.port or 5432
    try:
        port = int(port)
    except (TypeError, ValueError):
        port = 5432
    database = query.get("dbname") or url.database or url.username or ""
    return (
        url.get_backend_name(),
        host,
        port,
        database,
    )


def validate_test_database_url(test_url: str, app_url: str | None) -> None:
    parsed = make_url(test_url)
    if parsed.drivername != "postgresql+psycopg":
        raise RuntimeError(
            "TEST_DATABASE_URL 必须是 postgresql+psycopg:// 连接串"
        )
    if app_url and _normalized(parsed) == _normalized(make_url(app_url)):
        raise RuntimeError(
            "TEST_DATABASE_URL 必须指向与应用 DATABASE_URL 独立的测试数据库"
        )
