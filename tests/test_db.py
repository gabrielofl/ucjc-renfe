"""Database setup: every service applies the schema at startup, all at once on a brand-new database."""

from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

import psycopg
import pytest

from services.common import config, db

pytestmark = pytest.mark.integration


@pytest.fixture
def empty_schema(postgres, monkeypatch):
    """A throwaway Postgres schema, so the test starts from an empty database without touching the real one."""
    name = "fresh_start_test"
    with db.connect() as c:
        c.execute(f"DROP SCHEMA IF EXISTS {name} CASCADE; CREATE SCHEMA {name}")
    sep = "&" if "?" in config.DATABASE_URL else "?"
    monkeypatch.setattr(config, "DATABASE_URL", f"{config.DATABASE_URL}{sep}options={quote(f'-csearch_path={name}')}")
    yield name
    monkeypatch.undo()
    with db.connect() as c:
        c.execute(f"DROP SCHEMA {name} CASCADE")


def test_services_starting_together_create_the_schema_once(empty_schema):
    # Without the advisory lock this fails with UniqueViolation (pg_type_typname_nsp_index), as on a first `make`.
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda _: db.wait_and_init(retries=1), range(6)))
    with psycopg.connect(config.DATABASE_URL) as c:
        tables = {r[0] for r in c.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = %s", (empty_schema,))}
    assert {"stations", "trains", "alerts", "service_status"} <= tables
