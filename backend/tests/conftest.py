import os
from pathlib import Path

import psycopg
import pytest

from app.config import settings

TEST_DB = os.environ.get("TEST_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/tarnfield_test")
SCHEMA = Path(__file__).parents[2] / "db" / "schema.sql"


@pytest.fixture
def db(monkeypatch):
    """A fresh schema per test. Refuses to wipe any database whose name does not end in _test."""
    with psycopg.connect(TEST_DB, autocommit=True) as conn:
        assert conn.info.dbname.endswith("_test")
        conn.execute("drop schema public cascade; create schema public")
        conn.execute(SCHEMA.read_text())
    monkeypatch.setattr(settings, "database_url", TEST_DB)
    return TEST_DB
