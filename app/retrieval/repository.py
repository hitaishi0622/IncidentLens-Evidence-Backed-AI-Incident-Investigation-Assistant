import json
from datetime import datetime
from typing import Sequence

from sqlalchemy import Engine, text

from app.ingestion.processing import EMBEDDING_DIMENSION, format_vector
from app.models import Environment, InvestigationRequest


KEYWORD_QUERY = text(
    """
    SELECT ec.chunk_id, ec.source_id, ec.text_redacted, ec.metadata,
           s.source_type, s.service, s.environment, s.source_timestamp,
           ts_rank_cd(ec.search_vector, plainto_tsquery('simple', :query)) AS keyword_score
    FROM evidence_chunks ec
    JOIN sources s ON s.source_id = ec.source_id
    WHERE s.service = :service
      AND s.environment = :environment
      AND s.source_timestamp >= :start_time
      AND s.source_timestamp <= :end_time
      AND s.access_scope ?| CAST(:access_scopes AS text[])
      AND ec.search_vector @@ plainto_tsquery('simple', :query)
    ORDER BY keyword_score DESC
    LIMIT :limit
    """
)

VECTOR_QUERY = text(
    """
    SELECT ec.chunk_id, ec.source_id, ec.text_redacted, ec.metadata,
           s.source_type, s.service, s.environment, s.source_timestamp,
           1 - (ec.embedding <=> CAST(:embedding AS vector)) AS vector_score
    FROM evidence_chunks ec
    JOIN sources s ON s.source_id = ec.source_id
    WHERE s.service = :service
      AND s.environment = :environment
      AND s.source_timestamp >= :start_time
      AND s.source_timestamp <= :end_time
      AND s.access_scope ?| CAST(:access_scopes AS text[])
    ORDER BY ec.embedding <=> CAST(:embedding AS vector)
    LIMIT :limit
    """
)

REJECTED_QUERY = text(
    """
    SELECT ec.chunk_id, ec.source_id, s.service, s.environment,
           s.source_timestamp, s.access_scope
    FROM evidence_chunks ec
    JOIN sources s ON s.source_id = ec.source_id
    LIMIT :limit
    """
)

RECORD_RETRIEVAL_RUN = text(
    """
    INSERT INTO retrieval_runs (
        run_id, started_at, completed_at, status, investigation_id,
        filters, keyword_candidate_count, vector_candidate_count,
        merged_candidate_count, returned_chunk_ids, filtered_candidates,
        retrieval_scores, latency_ms, error_code
    ) VALUES (
        :run_id, :started_at, :completed_at, :status, :investigation_id,
        CAST(:filters AS jsonb), :keyword_candidate_count,
        :vector_candidate_count, :merged_candidate_count,
        CAST(:returned_chunk_ids AS jsonb), CAST(:filtered_candidates AS jsonb),
        CAST(:retrieval_scores AS jsonb), :latency_ms, :error_code
    )
    """
)


class PostgreSQLRetrievalRepository:
    def __init__(self, engine: Engine):
        self.engine = engine

    @staticmethod
    def _params(
        request: InvestigationRequest,
        access_scopes: Sequence[str],
        query: str,
        embedding: str,
        limit: int,
    ) -> dict[str, object]:
        return {
            "query": query,
            "embedding": embedding,
            "service": request.service,
            "environment": request.environment.value,
            "start_time": request.start_time,
            "end_time": request.end_time,
            "access_scopes": list(access_scopes),
            "limit": limit,
        }

    def keyword_candidates(
        self,
        request: InvestigationRequest,
        access_scopes: Sequence[str],
        query: str,
        limit: int = 50,
    ) -> list[dict[str, object]]:
        params = self._params(request, access_scopes, query, "[0.0]", limit)
        with self.engine.connect() as connection:
            return [dict(row) for row in connection.execute(KEYWORD_QUERY, params).mappings()]

    def vector_candidates(
        self,
        request: InvestigationRequest,
        access_scopes: Sequence[str],
        embedding: Sequence[float],
        limit: int = 50,
    ) -> list[dict[str, object]]:
        if len(embedding) != EMBEDDING_DIMENSION:
            raise ValueError("Retrieval embedding dimension is invalid.")
        params = self._params(request, access_scopes, "", format_vector(embedding), limit)
        with self.engine.connect() as connection:
            return [dict(row) for row in connection.execute(VECTOR_QUERY, params).mappings()]

    def rejected_candidates(
        self,
        request: InvestigationRequest,
        access_scopes: Sequence[str],
        limit: int = 100,
    ) -> list[dict[str, object]]:
        with self.engine.connect() as connection:
            rows = connection.execute(REJECTED_QUERY, {"limit": limit}).mappings()
            allowed_scopes = set(access_scopes)
            rejected = []
            for row in rows:
                reasons = []
                if row["service"] != request.service:
                    reasons.append("service mismatch")
                if row["environment"] != request.environment.value:
                    reasons.append("environment mismatch")
                source_timestamp = row["source_timestamp"]
                if source_timestamp < request.start_time or source_timestamp > request.end_time:
                    reasons.append("outside incident window")
                scopes = row["access_scope"] if isinstance(row["access_scope"], list) else []
                if not allowed_scopes.intersection(scopes):
                    reasons.append("access scope denied")
                if reasons:
                    rejected.append(
                        {
                            "chunk_id": row["chunk_id"],
                            "source_id": row["source_id"],
                            "rejection_reasons": reasons,
                        }
                    )
            return rejected

    def record_run(self, run: dict[str, object]) -> None:
        with self.engine.begin() as connection:
            connection.execute(RECORD_RETRIEVAL_RUN, run)
