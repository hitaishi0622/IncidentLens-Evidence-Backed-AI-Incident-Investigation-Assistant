import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Protocol, Sequence

from app.ingestion.processing import mock_embedding
from app.models import InvestigationRequest
from app.retrieval.models import (
    FilteredCandidate,
    RetrievedChunk,
    RetrievalMetrics,
    RetrievalResult,
)
from app.observability.metrics import RETRIEVAL_LATENCY, RETRIEVAL_RESULTS

logger = logging.getLogger(__name__)

AUTHORITY_SCORES = {
    "postmortem": 1.0,
    "runbook": 0.95,
    "alert": 0.90,
    "trace": 0.85,
    "deployment": 0.80,
    "log": 0.75,
    "previous_incident": 0.70,
}


class RetrievalRepository(Protocol):
    def keyword_candidates(
        self,
        request: InvestigationRequest,
        access_scopes: Sequence[str],
        query: str,
        limit: int = 50,
    ) -> list[dict[str, object]]:
        ...

    def vector_candidates(
        self,
        request: InvestigationRequest,
        access_scopes: Sequence[str],
        embedding: Sequence[float],
        limit: int = 50,
    ) -> list[dict[str, object]]:
        ...

    def rejected_candidates(
        self,
        request: InvestigationRequest,
        access_scopes: Sequence[str],
        limit: int = 100,
    ) -> list[dict[str, object]]:
        ...

    def record_run(self, run: dict[str, object]) -> None:
        ...


class RetrievalService:
    def __init__(self, repository: RetrievalRepository, minimum_chunks: int = 2):
        self.repository = repository
        self.minimum_chunks = minimum_chunks

    @staticmethod
    def build_query(request: InvestigationRequest) -> str:
        return " ".join(
            part
            for part in (
                request.title,
                request.description,
                " ".join(request.trace_ids),
                " ".join(request.alert_ids),
            )
            if part
        )

    @staticmethod
    def _normal_text(value: object) -> str:
        if isinstance(value, str):
            return value
        return str(value)

    def retrieve(
        self,
        request: InvestigationRequest,
        access_scopes: frozenset[str],
        investigation_id: str,
    ) -> RetrievalResult:
        started = datetime.now(timezone.utc)
        perf_started = __import__("time").perf_counter()
        query = self.build_query(request)
        try:
            keyword_rows = self.repository.keyword_candidates(
                request, access_scopes, query, 50
            )
            try:
                vector_rows = self.repository.vector_candidates(
                    request, access_scopes, mock_embedding(query), 50
                )
            except Exception:
                logger.warning(
                    "Vector retrieval unavailable; falling back to keyword retrieval"
                )
                vector_rows = []
            rejected_rows = self.repository.rejected_candidates(
                request, access_scopes, 100
            )
        except Exception as exc:
            logger.exception("Evidence retrieval failed for investigation %s", investigation_id)
            result = RetrievalResult(
                status="unavailable",
                abstention_reason=f"Evidence retrieval unavailable: {type(exc).__name__}.",
            )
            RETRIEVAL_RESULTS.labels(result.status).inc()
            RETRIEVAL_LATENCY.observe(__import__("time").perf_counter() - perf_started)
            self._record_run(
                investigation_id,
                started,
                request,
                0,
                0,
                0,
                [],
                [],
                result.status,
                type(exc).__name__,
            )
            return result

        keyword_rank = {
            str(row["chunk_id"]): rank
            for rank, row in enumerate(keyword_rows, start=1)
        }
        vector_rank = {
            str(row["chunk_id"]): rank
            for rank, row in enumerate(vector_rows, start=1)
        }
        rows_by_id: dict[str, dict[str, object]] = {}
        for row in keyword_rows + vector_rows:
            chunk_id = str(row["chunk_id"])
            existing = rows_by_id.setdefault(chunk_id, dict(row))
            if float(row.get("keyword_score", 0.0) or 0.0) > float(
                existing.get("keyword_score", 0.0) or 0.0
            ):
                existing["keyword_score"] = row["keyword_score"]
            if float(row.get("vector_score", 0.0) or 0.0) > float(
                existing.get("vector_score", 0.0) or 0.0
            ):
                existing["vector_score"] = row["vector_score"]

        chunks = []
        window_seconds = max(
            1,
            int((request.end_time - request.start_time).total_seconds()),
        )
        for chunk_id, row in rows_by_id.items():
            rrf = 0.0
            if chunk_id in keyword_rank:
                rrf += 1.0 / (60 + keyword_rank[chunk_id])
            if chunk_id in vector_rank:
                rrf += 1.0 / (60 + vector_rank[chunk_id])
            source_timestamp = row["source_timestamp"]
            if hasattr(source_timestamp, "astimezone"):
                age_seconds = abs(
                    (request.end_time - source_timestamp).total_seconds()
                )
                freshness = max(0.0, 1.0 - age_seconds / window_seconds)
            else:
                freshness = 0.0
            source_type = str(row["source_type"])
            authority = AUTHORITY_SCORES.get(source_type, 0.5)
            final_score = rrf + 0.15 * freshness + 0.10 * authority
            chunks.append(
                RetrievedChunk(
                    chunk_id=chunk_id,
                    source_id=str(row["source_id"]),
                    source_type=source_type,
                    service=str(row["service"]),
                    environment=str(row["environment"]),
                    source_timestamp=source_timestamp,
                    text_redacted=self._normal_text(row["text_redacted"]),
                    keyword_score=float(row.get("keyword_score", 0.0) or 0.0),
                    vector_score=float(row.get("vector_score", 0.0) or 0.0),
                    reciprocal_rank_score=rrf,
                    freshness_score=freshness,
                    authority_score=authority,
                    final_score=final_score,
                )
            )

        chunks.sort(key=lambda chunk: chunk.final_score, reverse=True)
        chunks = chunks[:10]
        filtered = [
            FilteredCandidate(
                chunk_id=str(row["chunk_id"]),
                source_id=str(row["source_id"]),
                rejection_reasons=list(row["rejection_reasons"]),
            )
            for row in rejected_rows
        ]
        metrics = RetrievalMetrics(
            keyword_candidate_count=len(keyword_rows),
            vector_candidate_count=len(vector_rows),
            merged_candidate_count=len(rows_by_id),
            filtered_candidate_count=len(filtered),
            returned_chunk_count=len(chunks),
        )
        if not chunks:
            result = RetrievalResult(
                status="empty",
                filtered_candidates=filtered,
                metrics=metrics,
                abstention_reason="No relevant evidence was found for the incident filters.",
            )
        elif len(chunks) < self.minimum_chunks:
            result = RetrievalResult(
                status="weak",
                chunks=chunks,
                filtered_candidates=filtered,
                metrics=metrics,
                abstention_reason=(
                    f"Only {len(chunks)} relevant evidence chunks were retrieved; "
                    f"at least {self.minimum_chunks} are required."
                ),
            )
        else:
            result = RetrievalResult(
                status="succeeded",
                chunks=chunks,
                filtered_candidates=filtered,
                metrics=metrics,
            )

        RETRIEVAL_RESULTS.labels(result.status).inc()
        RETRIEVAL_LATENCY.observe(__import__("time").perf_counter() - perf_started)
        self._record_run(
            investigation_id,
            started,
            request,
            len(keyword_rows),
            len(vector_rows),
            len(rows_by_id),
            chunks,
            filtered,
            result.status,
            None,
        )
        return result

    def _record_run(
        self,
        investigation_id: str,
        started: datetime,
        request: InvestigationRequest,
        keyword_count: int,
        vector_count: int,
        merged_count: int,
        chunks: Sequence[RetrievedChunk],
        filtered: Sequence[FilteredCandidate],
        status: str,
        error_code: str | None,
    ) -> None:
        completed = datetime.now(timezone.utc)
        run = {
            "run_id": f"ret-{uuid.uuid4().hex}",
            "started_at": started,
            "completed_at": completed,
            "status": status,
            "investigation_id": investigation_id,
            "filters": __import__("json").dumps(
                {
                    "service": request.service,
                    "environment": request.environment.value,
                    "start_time": request.start_time.isoformat(),
                    "end_time": request.end_time.isoformat(),
                },
                sort_keys=True,
            ),
            "keyword_candidate_count": keyword_count,
            "vector_candidate_count": vector_count,
            "merged_candidate_count": merged_count,
            "returned_chunk_ids": __import__("json").dumps(
                [chunk.chunk_id for chunk in chunks]
            ),
            "filtered_candidates": __import__("json").dumps(
                [candidate.model_dump(mode="json") for candidate in filtered],
                sort_keys=True,
            ),
            "retrieval_scores": __import__("json").dumps(
                [
                    {
                        "chunk_id": chunk.chunk_id,
                        "keyword_score": chunk.keyword_score,
                        "vector_score": chunk.vector_score,
                        "reciprocal_rank_score": chunk.reciprocal_rank_score,
                        "freshness_score": chunk.freshness_score,
                        "authority_score": chunk.authority_score,
                        "final_score": chunk.final_score,
                    }
                    for chunk in chunks
                ],
                sort_keys=True,
            ),
            "latency_ms": max(
                0, int((completed - started).total_seconds() * 1000)
            ),
            "error_code": error_code,
        }
        try:
            self.repository.record_run(run)
        except Exception:
            logger.exception(
                "Failed to persist retrieval audit run for investigation %s",
                investigation_id,
            )
