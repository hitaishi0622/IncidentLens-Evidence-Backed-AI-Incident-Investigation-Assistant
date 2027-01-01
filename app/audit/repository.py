import json
from pathlib import Path

from sqlalchemy import Engine, text

from app.audit.models import AuditRecord

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "infra" / "postgres" / "init.sql"

INSERT_AUDIT = text(
    """
    INSERT INTO audit_records (
        investigation_id, request_id, identity, role, request_filters,
        retrieved_chunk_ids, source_timestamps, retrieval_scores, model_name,
        prompt_version, citation_ids, grounding_status, abstention_reason,
        redaction_status, latency_ms, token_usage, estimated_cost_usd,
        prompt_injection_detected, created_at
    ) VALUES (
        :investigation_id, :request_id, :identity, :role,
        CAST(:request_filters AS jsonb),
        CAST(:retrieved_chunk_ids AS jsonb),
        CAST(:source_timestamps AS jsonb),
        CAST(:retrieval_scores AS jsonb),
        :model_name, :prompt_version,
        CAST(:citation_ids AS jsonb),
        :grounding_status, :abstention_reason, :redaction_status,
        :latency_ms, :token_usage, :estimated_cost_usd,
        :prompt_injection_detected, :created_at
    )
    ON CONFLICT (investigation_id) DO UPDATE SET
        request_id = EXCLUDED.request_id,
        identity = EXCLUDED.identity,
        role = EXCLUDED.role,
        request_filters = EXCLUDED.request_filters,
        retrieved_chunk_ids = EXCLUDED.retrieved_chunk_ids,
        source_timestamps = EXCLUDED.source_timestamps,
        retrieval_scores = EXCLUDED.retrieval_scores,
        model_name = EXCLUDED.model_name,
        prompt_version = EXCLUDED.prompt_version,
        citation_ids = EXCLUDED.citation_ids,
        grounding_status = EXCLUDED.grounding_status,
        abstention_reason = EXCLUDED.abstention_reason,
        redaction_status = EXCLUDED.redaction_status,
        latency_ms = EXCLUDED.latency_ms,
        token_usage = EXCLUDED.token_usage,
        estimated_cost_usd = EXCLUDED.estimated_cost_usd,
        prompt_injection_detected = EXCLUDED.prompt_injection_detected,
        created_at = EXCLUDED.created_at
    """
)

INSERT_CITATION = text(
    """
    INSERT INTO citation_validation (
        investigation_id, chunk_id, valid, reason
    ) VALUES (
        :investigation_id, :chunk_id, :valid, :reason
    )
    ON CONFLICT (investigation_id, chunk_id) DO UPDATE SET
        valid = EXCLUDED.valid,
        reason = EXCLUDED.reason
    """
)

SELECT_AUDIT = text(
    """
    SELECT * FROM audit_records WHERE investigation_id = :investigation_id
    """
)


class AuditRepository:
    def __init__(self, engine: Engine):
        self.engine = engine

    def initialize_schema(self) -> None:
        schema = SCHEMA_PATH.read_text(encoding="utf-8")
        with self.engine.begin() as connection:
            for statement in [
                item.strip() for item in schema.split(";") if item.strip()
            ]:
                connection.exec_driver_sql(statement)

    def record(self, record: AuditRecord, valid_citations: dict[str, bool] | None = None) -> None:
        payload = record.model_dump(mode="json")
        payload.update(
            {
                "request_filters": json.dumps(payload["request_filters"]),
                "retrieved_chunk_ids": json.dumps(payload["retrieved_chunk_ids"]),
                "source_timestamps": json.dumps(payload["source_timestamps"]),
                "retrieval_scores": json.dumps(payload["retrieval_scores"]),
                "citation_ids": json.dumps(payload["citation_ids"]),
            }
        )
        with self.engine.begin() as connection:
            connection.execute(INSERT_AUDIT, payload)
            for chunk_id, valid in (valid_citations or {}).items():
                connection.execute(
                    INSERT_CITATION,
                    {
                        "investigation_id": record.investigation_id,
                        "chunk_id": chunk_id,
                        "valid": valid,
                        "reason": None if valid else "Citation could not be grounded.",
                    },
                )

    def get(self, investigation_id: str) -> dict[str, object] | None:
        with self.engine.connect() as connection:
            row = connection.execute(
                SELECT_AUDIT,
                {"investigation_id": investigation_id},
            ).mappings().first()
            return dict(row) if row is not None else None
