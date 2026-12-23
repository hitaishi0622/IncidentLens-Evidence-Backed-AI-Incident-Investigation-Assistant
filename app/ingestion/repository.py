import json
from pathlib import Path

from sqlalchemy import Engine, text

from app.ingestion.models import IngestionRun
from app.ingestion.processing import PreparedSource, format_vector

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "infra" / "postgres" / "init.sql"

UPSERT_SOURCE = text(
    """
    INSERT INTO sources (
        source_id, source_type, service, environment, source_timestamp,
        ingested_at, access_scope, redaction_count, scenario_id
    ) VALUES (
        :source_id, :source_type, :service, :environment, :source_timestamp,
        :ingested_at, CAST(:access_scope AS jsonb), :redaction_count, :scenario_id
    )
    ON CONFLICT (source_id) DO UPDATE SET
        source_type = EXCLUDED.source_type,
        service = EXCLUDED.service,
        environment = EXCLUDED.environment,
        source_timestamp = EXCLUDED.source_timestamp,
        ingested_at = EXCLUDED.ingested_at,
        access_scope = EXCLUDED.access_scope,
        redaction_count = EXCLUDED.redaction_count,
        scenario_id = EXCLUDED.scenario_id
    """
)

INSERT_CHUNK = text(
    """
    INSERT INTO evidence_chunks (
        chunk_id, source_id, chunk_index, text_redacted, embedding, metadata
    ) VALUES (
        :chunk_id, :source_id, :chunk_index, :text_redacted,
        CAST(:embedding AS vector), CAST(:metadata AS jsonb)
    )
    """
)

INSERT_RUN = text(
    """
    INSERT INTO ingestion_runs (
        run_id, started_at, completed_at, status, source_count, chunk_count,
        excluded_count, redacted_value_count, error_code
    ) VALUES (
        :run_id, :started_at, :completed_at, :status, :source_count, :chunk_count,
        :excluded_count, :redacted_value_count, :error_code
    )
    """
)


class EvidenceRepository:
    def __init__(self, engine: Engine):
        self.engine = engine

    def initialize_schema(self) -> None:
        schema = SCHEMA_PATH.read_text(encoding="utf-8")
        statements = [statement.strip() for statement in schema.split(";") if statement.strip()]
        with self.engine.begin() as connection:
            for statement in statements:
                connection.exec_driver_sql(statement)

    def replace_sources(
        self, sources: list[PreparedSource], run: IngestionRun
    ) -> None:
        with self.engine.begin() as connection:
            for source in sources:
                connection.execute(
                    UPSERT_SOURCE,
                    {
                        "source_id": source.source_id,
                        "source_type": source.source_type.value,
                        "service": source.service,
                        "environment": source.environment.value,
                        "source_timestamp": source.source_timestamp,
                        "ingested_at": source.ingested_at,
                        "access_scope": json.dumps(source.access_scope),
                        "redaction_count": source.redaction_count,
                        "scenario_id": source.scenario_id.value,
                    },
                )
                connection.execute(
                    text("DELETE FROM evidence_chunks WHERE source_id = :source_id"),
                    {"source_id": source.source_id},
                )
                for chunk in source.chunks:
                    connection.execute(
                        INSERT_CHUNK,
                        {
                            "chunk_id": chunk.chunk_id,
                            "source_id": source.source_id,
                            "chunk_index": chunk.index,
                            "text_redacted": chunk.text,
                            "embedding": format_vector(chunk.embedding),
                            "metadata": json.dumps(chunk.metadata),
                        },
                    )
            connection.execute(INSERT_RUN, run.model_dump())

    def record_run(self, run: IngestionRun) -> None:
        with self.engine.begin() as connection:
            connection.execute(INSERT_RUN, run.model_dump())

    def reset_index(self) -> None:
        with self.engine.begin() as connection:
            connection.execute(text("TRUNCATE TABLE sources CASCADE"))

    def counts(self) -> tuple[int, int]:
        with self.engine.connect() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT
                        (SELECT count(*) FROM sources) AS source_count,
                        (SELECT count(*) FROM evidence_chunks) AS chunk_count
                    """
                )
            ).one()
        return int(row.source_count), int(row.chunk_count)

    def list_chunks(self) -> list[dict[str, object]]:
        with self.engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT chunk_id, source_id, text_redacted, metadata::text AS metadata
                    FROM evidence_chunks
                    ORDER BY source_id, chunk_index
                    """
                )
            ).mappings()
            return [dict(row) for row in rows]
