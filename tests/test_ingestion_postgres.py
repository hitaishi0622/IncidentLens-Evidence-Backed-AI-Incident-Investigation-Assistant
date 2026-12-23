import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, text

from app.ingestion.processing import ALLOWLIST_DIRECTORY, load_allowlisted_fixture
from app.ingestion.repository import EvidenceRepository
from app.ingestion.service import ingest_records, ingest_scenarios
from sample_app.models import ScenarioID

DATABASE_URL = os.getenv("INTEGRATION_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="PostgreSQL ingestion integration tests require INTEGRATION_DATABASE_URL.",
)


@pytest.fixture
def repository():
    admin_engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    schema_name = f"incidentlens_test_{uuid4().hex}"
    test_engine = None
    schema_created = False
    try:
        with admin_engine.begin() as connection:
            extension_schema = connection.execute(
                text(
                    "SELECT n.nspname FROM pg_extension e "
                    "JOIN pg_namespace n ON n.oid = e.extnamespace "
                    "WHERE e.extname = 'vector'"
                )
            ).scalar_one_or_none()
            if extension_schema is None:
                raise RuntimeError(
                    "The integration database must have the pgvector extension installed."
                )
            connection.execute(text(f'CREATE SCHEMA "{schema_name}"'))
        schema_created = True

        quoted_extension_schema = '"' + extension_schema.replace('"', '""') + '"'
        search_path = f'"{schema_name}", {quoted_extension_schema}'
        test_engine = create_engine(DATABASE_URL, pool_pre_ping=True)

        @event.listens_for(test_engine, "connect")
        def set_search_path(dbapi_connection, _connection_record):
            with dbapi_connection.cursor() as cursor:
                cursor.execute("SELECT set_config('search_path', %s, false)", (search_path,))

        instance = EvidenceRepository(test_engine)
        instance.initialize_schema()
        yield instance
    finally:
        if test_engine is not None:
            test_engine.dispose()
        try:
            if schema_created:
                with admin_engine.begin() as connection:
                    connection.execute(text(f'DROP SCHEMA "{schema_name}" CASCADE'))
        finally:
            admin_engine.dispose()


def test_postgres_reindex_is_idempotent_and_keeps_source_timestamps(repository):
    scenario_ids = list(ScenarioID)

    first = ingest_scenarios(scenario_ids, repository, frozenset({"team:checkout"}))
    first_chunks = repository.list_chunks()
    with repository.engine.connect() as connection:
        source_timestamps = connection.execute(
            text("SELECT source_id, source_timestamp FROM sources ORDER BY source_id")
        ).all()

    second = ingest_scenarios(scenario_ids, repository, frozenset({"team:checkout"}))
    second_chunks = repository.list_chunks()
    with repository.engine.connect() as connection:
        second_source_timestamps = connection.execute(
            text("SELECT source_id, source_timestamp FROM sources ORDER BY source_id")
        ).all()

    assert first.ingested_sources == second.ingested_sources == 28
    assert repository.counts()[0] == 28
    assert repository.counts()[1] == first.created_chunks == second.created_chunks
    assert [chunk["chunk_id"] for chunk in first_chunks] == [
        chunk["chunk_id"] for chunk in second_chunks
    ]
    assert source_timestamps == second_source_timestamps


def test_postgres_persists_only_redacted_content(repository):
    record = load_allowlisted_fixture(
        ALLOWLIST_DIRECTORY / f"{ScenarioID.DATABASE_POOL_EXHAUSTION.value}.json"
    ).evidence[0].model_copy(
        update={
            "content": (
                "api_key=secret-value-123 person@example.com "
                "customer_id=cust-12345"
            )
        }
    )

    ingest_records([record], repository, frozenset({"team:checkout"}))
    chunks = repository.list_chunks()

    assert len(chunks) == 1
    assert "secret-value-123" not in chunks[0]["text_redacted"]
    assert "person@example.com" not in chunks[0]["text_redacted"]
    assert "cust-12345" not in chunks[0]["text_redacted"]
    assert "[REDACTED_SECRET]" in chunks[0]["text_redacted"]
    assert "[REDACTED_EMAIL]" in chunks[0]["text_redacted"]
