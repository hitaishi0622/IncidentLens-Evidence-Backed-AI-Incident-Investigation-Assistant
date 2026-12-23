from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.ingestion.models import IngestionRequest
from app.ingestion.processing import (
    ALLOWLIST_DIRECTORY,
    InvalidEvidenceSource,
    SourceNotAllowed,
    chunk_text,
    load_allowlisted_fixture,
    prepare_records,
)
from app.ingestion.redaction import RedactionFailure, redact_text
from app.ingestion.service import ingest_records
from app.main import app
from sample_app.models import ScenarioID

client = TestClient(app)


class MemoryRepository:
    def __init__(self) -> None:
        self.sources = {}
        self.runs = []

    def replace_sources(self, sources, run) -> None:
        self.sources.update({source.source_id: source for source in sources})
        self.runs.append(run)

    def record_run(self, run) -> None:
        self.runs.append(run)


def _records():
    return load_allowlisted_fixture(
        ALLOWLIST_DIRECTORY / f"{ScenarioID.DATABASE_POOL_EXHAUSTION.value}.json"
    ).evidence


def test_redaction_removes_secrets_pii_and_customer_identifiers() -> None:
    private_key = (
        "-----BEGIN PRIVATE KEY-----\n"
        "private-key-material\n"
        "-----END PRIVATE KEY-----"
    )
    raw = (
        "api_key=prod-secret-123 "
        "aws_secret_access_key=another-secret-456 "
        "Authorization: Bearer abc.def.token "
        "password=hunter2 "
        "AKIAIOSFODNN7EXAMPLE "
        "person@example.com "
        "+1-202-555-0101 "
        "10.1.2.3 "
        "customer_id=cust-123456 "
        f"{private_key}"
    )

    result = redact_text(raw)

    assert raw not in result.text
    assert result.redacted_values == 10
    assert "[REDACTED_EMAIL]" in result.text
    assert "[REDACTED_PRIVATE_KEY]" in result.text
    assert "[REDACTED_CUSTOMER_ID]" in result.text
    for sensitive_value in (
        "prod-secret-123",
        "another-secret-456",
        "abc.def.token",
        "hunter2",
        "AKIAIOSFODNN7EXAMPLE",
        "person@example.com",
        "+1-202-555-0101",
        "10.1.2.3",
        "cust-123456",
        "private-key-material",
    ):
        assert sensitive_value not in result.text


def test_allowlist_rejects_path_traversal_and_invalid_json(tmp_path: Path) -> None:
    outside_path = ALLOWLIST_DIRECTORY.parents[1] / ".env.example"
    with pytest.raises(SourceNotAllowed):
        load_allowlisted_fixture(outside_path)

    invalid_fixture = tmp_path / "database_pool_exhaustion.json"
    invalid_fixture.write_text("{}", encoding="utf-8")
    with pytest.raises(SourceNotAllowed):
        load_allowlisted_fixture(invalid_fixture)

    with pytest.raises(InvalidEvidenceSource):
        load_allowlisted_fixture(invalid_fixture, tmp_path)


def test_chunks_are_overlapping_and_stable_and_duplicate_lines_are_removed() -> None:
    text = " ".join(f"entry-{index}" for index in range(80))
    chunks = chunk_text(text, chunk_size=80, overlap=12)
    record = _records()[0]
    duplicate_record = record.model_copy(
        update={
            "content": (
                "repeated log entry\n" * 100
                + "Repeated log entry!\n"
            )
        }
    )
    first, _ = prepare_records([record], frozenset({"team:checkout"}))
    second, _ = prepare_records([record], frozenset({"team:checkout"}))
    deduplicated, _ = prepare_records(
        [duplicate_record], frozenset({"team:checkout"})
    )

    assert len(chunks) > 1
    assert any(left[-12:] == right[:12] for left, right in zip(chunks, chunks[1:]))
    assert [chunk.chunk_id for chunk in first[0].chunks] == [
        chunk.chunk_id for chunk in second[0].chunks
    ]
    assert len(deduplicated[0].chunks) == 1


def test_access_scope_is_checked_before_redaction_and_embedding() -> None:
    record = _records()[0].model_copy(update={"access_scope": ["team:payments"]})
    redactor_calls = []
    embedder_calls = []

    def redactor(text: str):
        redactor_calls.append(text)
        return redact_text(text)

    def embedder(text: str):
        embedder_calls.append(text)
        return [0.0] * 64

    sources, excluded_count = prepare_records(
        [record],
        frozenset({"team:checkout"}),
        redactor=redactor,
        embedder=embedder,
    )

    assert sources == []
    assert excluded_count == 1
    assert redactor_calls == []
    assert embedder_calls == []


def test_embeddings_are_created_from_redacted_text_only() -> None:
    record = _records()[0].model_copy(
        update={"content": "api_key=secret-value-123 person@example.com"}
    )
    embedded_text = []

    def embedder(text: str):
        embedded_text.append(text)
        return [0.0] * 64

    sources, _ = prepare_records(
        [record],
        frozenset({"team:checkout"}),
        embedder=embedder,
    )

    assert len(embedded_text) == 1
    assert "secret-value-123" not in embedded_text[0]
    assert "person@example.com" not in embedded_text[0]
    assert "[REDACTED_SECRET]" in embedded_text[0]
    assert "[REDACTED_EMAIL]" in embedded_text[0]
    assert not hasattr(sources[0], "record")


def test_ingestion_fails_closed_when_redaction_fails() -> None:
    repository = MemoryRepository()
    embedder_calls = []

    def failing_redactor(_text: str):
        del _text
        raise RedactionFailure("simulated redaction failure")

    def embedder(text: str):
        embedder_calls.append(text)
        return [0.0] * 64

    with pytest.raises(RedactionFailure):
        ingest_records(
            _records(),
            repository,
            frozenset({"team:checkout"}),
            redactor=failing_redactor,
            embedder=embedder,
        )

    assert repository.sources == {}
    assert len(repository.runs) == 1
    assert repository.runs[0].status == "failed"
    assert repository.runs[0].error_code == "EVIDENCE_REDACTION_FAILED"
    assert embedder_calls == []


def test_reindex_is_idempotent_and_preserves_source_timestamps() -> None:
    repository = MemoryRepository()
    records = _records()

    first = ingest_records(records, repository, frozenset({"team:checkout"}))
    first_chunk_ids = {
        source_id: [chunk.chunk_id for chunk in source.chunks]
        for source_id, source in repository.sources.items()
    }
    source_timestamps = {
        source_id: source.source_timestamp
        for source_id, source in repository.sources.items()
    }
    second = ingest_records(records, repository, frozenset({"team:checkout"}))

    assert first.ingested_sources == second.ingested_sources == len(records)
    assert len(repository.sources) == len(records)
    assert {
        source_id: [chunk.chunk_id for chunk in source.chunks]
        for source_id, source in repository.sources.items()
    } == first_chunk_ids
    assert {
        source_id: source.source_timestamp
        for source_id, source in repository.sources.items()
    } == source_timestamps


def test_ingestion_request_only_accepts_known_scenario_ids() -> None:
    parsed = IngestionRequest(
        scenario_ids=[
            ScenarioID.DATABASE_POOL_EXHAUSTION,
            ScenarioID.DATABASE_POOL_EXHAUSTION,
        ]
    )

    assert parsed.scenario_ids == [ScenarioID.DATABASE_POOL_EXHAUSTION]
    with pytest.raises(ValueError):
        IngestionRequest.model_validate(
            {"scenario_ids": ["../../.env.example"]}
        )


def test_ingestion_endpoint_is_disabled_outside_local_mode(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.ingestion.router.get_settings",
        lambda: Settings(app_env="production"),
    )

    response = client.post(
        "/api/v1/evidence/ingest",
        json={"scenario_ids": [ScenarioID.DATABASE_POOL_EXHAUSTION.value]},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "EVIDENCE_INGESTION_DISABLED"


def test_ingestion_request_rejects_caller_supplied_scope_and_paths() -> None:
    response = client.post(
        "/api/v1/evidence/ingest",
        json={
            "scenario_ids": [ScenarioID.DATABASE_POOL_EXHAUSTION.value],
            "access_scope": ["team:payments"],
            "path": "../../.env",
        },
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
    assert "team:payments" not in response.text
    assert "../../.env" not in response.text
