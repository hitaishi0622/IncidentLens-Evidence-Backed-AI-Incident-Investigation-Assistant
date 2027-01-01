from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.main import app
from app.models import InvestigationRequest
from app.retrieval.models import RetrievedChunk
from app.retrieval.service import RetrievalService

client = TestClient(app)


class MemoryRetrievalRepository:
    def __init__(self, keyword=None, vector=None, rejected=None):
        self.keyword = keyword or []
        self.vector = vector or []
        self.rejected = rejected or []
        self.runs = []

    def keyword_candidates(self, request, access_scopes, query, limit=50):
        return self.keyword

    def vector_candidates(self, request, access_scopes, embedding, limit=50):
        return self.vector

    def rejected_candidates(self, request, access_scopes, limit=100):
        return self.rejected

    def record_run(self, run):
        self.runs.append(run)


def request() -> InvestigationRequest:
    start = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    return InvestigationRequest(
        title="Checkout database timeouts",
        description="Pool wait time exceeded and 503 responses rose.",
        service="checkout",
        environment="production",
        start_time=start,
        end_time=start + timedelta(minutes=30),
        trace_ids=["trace-123"],
        alert_ids=["alert-456"],
    )


def candidate(chunk_id, source_id, timestamp, source_type="log"):
    return {
        "chunk_id": chunk_id,
        "source_id": source_id,
        "source_type": source_type,
        "service": "checkout",
        "environment": "production",
        "source_timestamp": timestamp,
        "text_redacted": f"Evidence text for {chunk_id}",
        "keyword_score": 0.8,
        "vector_score": 0.7,
    }


def test_hybrid_retrieval_deduplicates_ranks_and_records_audit_run():
    timestamp = datetime(2026, 12, 22, 12, 10, tzinfo=timezone.utc)
    one = candidate("chk-1", "src-log", timestamp)
    two = candidate("chk-2", "src-trace", timestamp, "trace")
    repository = MemoryRetrievalRepository(
        keyword=[one, two],
        vector=[two, one],
    )

    result = RetrievalService(repository, minimum_chunks=2).retrieve(
        request(), frozenset({"team:checkout"}), "inv-test"
    )

    assert result.status == "succeeded"
    assert {chunk.chunk_id for chunk in result.chunks} == {"chk-1", "chk-2"}
    assert result.metrics.keyword_candidate_count == 2
    assert result.metrics.vector_candidate_count == 2
    assert result.metrics.merged_candidate_count == 2
    assert result.metrics.returned_chunk_count == 2
    assert all(chunk.reciprocal_rank_score > 0 for chunk in result.chunks)
    assert len(repository.runs) == 1
    assert repository.runs[0]["investigation_id"] == "inv-test"


def test_empty_retrieval_returns_explicit_abstention():
    repository = MemoryRetrievalRepository()

    result = RetrievalService(repository, minimum_chunks=2).retrieve(
        request(), frozenset({"team:checkout"}), "inv-empty"
    )

    assert result.status == "empty"
    assert result.chunks == []
    assert "No relevant evidence" in (result.abstention_reason or "")


def test_weak_retrieval_requires_the_configured_minimum():
    timestamp = datetime(2026, 12, 22, 12, 10, tzinfo=timezone.utc)
    repository = MemoryRetrievalRepository(
        keyword=[candidate("chk-1", "src-log", timestamp)]
    )

    result = RetrievalService(repository, minimum_chunks=2).retrieve(
        request(), frozenset({"team:checkout"}), "inv-weak"
    )

    assert result.status == "weak"
    assert len(result.chunks) == 1
    assert "at least 2" in (result.abstention_reason or "")


def test_filtered_candidates_are_preserved_in_retrieval_result():
    repository = MemoryRetrievalRepository(
        rejected=[
            {
                "chunk_id": "chk-rejected",
                "source_id": "src-payments",
                "rejection_reasons": [
                    "service mismatch",
                    "access scope denied",
                ],
            }
        ]
    )

    result = RetrievalService(repository).retrieve(
        request(), frozenset({"team:checkout"}), "inv-filtered"
    )

    assert result.metrics.filtered_candidate_count == 1
    assert result.filtered_candidates[0].chunk_id == "chk-rejected"
    assert "service mismatch" in result.filtered_candidates[0].rejection_reasons


def test_retrieval_search_endpoint_returns_typed_result():
    body = {
        "title": "Checkout database timeouts",
        "description": "Pool wait time exceeded.",
        "service": "checkout",
        "environment": "production",
        "start_time": "2026-12-22T12:00:00Z",
        "end_time": "2026-12-22T12:30:00Z",
        "trace_ids": [],
        "alert_ids": [],
    }

    response = client.post("/api/v1/retrieval/search", json=body)

    assert response.status_code == 200
    assert response.json()["status"] in {
        "succeeded",
        "weak",
        "empty",
        "unavailable",
    }
