"""Run only against an explicitly supplied test database, inside a disposable schema."""

import os
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from .test_operations import exercise_transactions


@pytest.mark.postgres
def test_postgres_atomic_revisions(settings, source):
    url = os.getenv("GRID_TEST_DATABASE_URL")
    if not url:
        pytest.skip("PostgreSQL contract runs in CI or with GRID_TEST_DATABASE_URL")
    assert make_url(url).get_backend_name() == "postgresql"
    schema = "grid_test_" + uuid.uuid4().hex
    admin = create_engine(url)
    try:
        with admin.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        isolated = make_url(url).update_query_dict({"options": f"-csearch_path={schema}"})
        exercise_transactions(settings, source, isolated)
    finally:
        with admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        admin.dispose()
