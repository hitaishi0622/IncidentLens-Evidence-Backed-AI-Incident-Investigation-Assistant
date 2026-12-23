import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Protocol, Sequence

from app.ingestion.models import IngestionResponse, IngestionRun
from app.ingestion.processing import (
    ALLOWLIST_DIRECTORY,
    PreparedSource,
    load_allowlisted_fixture,
    paths_for_scenarios,
    prepare_records,
)
from app.ingestion.redaction import RedactionFailure, RedactionResult, redact_text
from sample_app.models import EvidenceRecord, ScenarioID

logger = logging.getLogger(__name__)


class IngestionRepository(Protocol):
    def replace_sources(
        self, sources: list[PreparedSource], run: IngestionRun
    ) -> None:
        ...

    def record_run(self, run: IngestionRun) -> None:
        ...


def _new_run_id() -> str:
    return f"ing-{uuid.uuid4().hex}"


def ingest_records(
    records: Sequence[EvidenceRecord],
    repository: IngestionRepository,
    access_scopes: frozenset[str],
    redactor: Callable[[str], RedactionResult] = redact_text,
    embedder: Callable[[str], list[float]] | None = None,
) -> IngestionResponse:
    run_id = _new_run_id()
    started_at = datetime.now(timezone.utc)
    try:
        if embedder is None:
            sources, excluded_count = prepare_records(
                records, access_scopes, redactor=redactor
            )
        else:
            sources, excluded_count = prepare_records(
                records, access_scopes, redactor=redactor, embedder=embedder
            )
    except RedactionFailure:
        completed_at = datetime.now(timezone.utc)
        failed_run = IngestionRun(
            run_id=run_id,
            started_at=started_at,
            completed_at=completed_at,
            status="failed",
            source_count=0,
            chunk_count=0,
            excluded_count=0,
            redacted_value_count=0,
            error_code="EVIDENCE_REDACTION_FAILED",
        )
        repository.record_run(failed_run)
        logger.error("Evidence redaction failed for ingestion run %s", run_id)
        raise

    chunk_count = sum(len(source.chunks) for source in sources)
    redacted_count = sum(source.redaction_count for source in sources)
    run = IngestionRun(
        run_id=run_id,
        started_at=started_at,
        completed_at=datetime.now(timezone.utc),
        status="succeeded",
        source_count=len(sources),
        chunk_count=chunk_count,
        excluded_count=excluded_count,
        redacted_value_count=redacted_count,
    )
    repository.replace_sources(sources, run)
    return IngestionResponse(
        run_id=run_id,
        status="succeeded",
        ingested_sources=len(sources),
        created_chunks=chunk_count,
        excluded_sources=excluded_count,
        redacted_values=redacted_count,
    )


def ingest_scenarios(
    scenario_ids: Sequence[ScenarioID],
    repository: IngestionRepository,
    access_scopes: frozenset[str],
    allowlist_directory: Path = ALLOWLIST_DIRECTORY,
) -> IngestionResponse:
    records = []
    for path in paths_for_scenarios(scenario_ids, allowlist_directory):
        fixture = load_allowlisted_fixture(path, allowlist_directory)
        records.extend(fixture.evidence)
    return ingest_records(records, repository, access_scopes)
