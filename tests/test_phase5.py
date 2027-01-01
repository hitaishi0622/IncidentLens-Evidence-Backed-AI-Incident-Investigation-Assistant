import json
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from app.models import InvestigationRequest, InvestigationStatus
from app.retrieval.models import RetrievedChunk, RetrievalMetrics, RetrievalResult
from app.synthesis.models import SynthesisResponse
from app.synthesis.provider import MockBedrockProvider
from app.synthesis.service import CitationValidationError, GroundingService


class FixedProvider:
    def __init__(self, response: str, available: bool = True):
        self.response = response
        self.available = available

    def is_available(self) -> bool:
        return self.available

    def generate(self, prompt: str) -> str:
        del prompt
        return self.response


def request() -> InvestigationRequest:
    start = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    return InvestigationRequest(
        title="Checkout database timeouts",
        description="Pool wait time exceeded.",
        service="checkout",
        environment="production",
        start_time=start,
        end_time=start + timedelta(minutes=30),
        trace_ids=[],
        alert_ids=[],
    )


def chunk(
    chunk_id: str = "chk-1",
    text: str = "Database pool exhausted and checkout requests timed out.",
    age_minutes: int = 10,
) -> RetrievedChunk:
    timestamp = datetime(2026, 12, 22, 12, 10, tzinfo=timezone.utc)
    return RetrievedChunk(
        chunk_id=chunk_id,
        source_id=f"src-{chunk_id}",
        source_type="log",
        service="checkout",
        environment="production",
        source_timestamp=timestamp - timedelta(minutes=age_minutes),
        text_redacted=text,
        final_score=0.9,
    )


def retrieval(chunks: list[RetrievedChunk]) -> RetrievalResult:
    return RetrievalResult(
        status="succeeded",
        chunks=chunks,
        metrics=RetrievalMetrics(
            merged_candidate_count=len(chunks),
            returned_chunk_count=len(chunks),
        ),
    )


def grounded_response(chunk_id: str = "chk-1") -> str:
    timestamp = "2026-12-22T12:10:00Z"
    return json.dumps(
        {
            "status": "grounded",
            "reason": None,
            "timeline": [
                {
                    "timestamp": timestamp,
                    "description": "Database pool exhaustion was observed.",
                    "citation_chunk_ids": [chunk_id],
                }
            ],
            "probable_causes": [
                {
                    "cause": "Database connection pool saturation",
                    "confidence": "high",
                    "supporting_chunk_ids": [chunk_id],
                    "conflicting_chunk_ids": [],
                }
            ],
            "supporting_evidence": [
                {
                    "source_id": f"src-{chunk_id}",
                    "chunk_id": chunk_id,
                    "source_type": "log",
                    "timestamp": timestamp,
                    "excerpt": "Database pool exhausted and checkout requests timed out.",
                }
            ],
            "conflicting_evidence": [],
            "unknowns": [],
            "recommended_next_steps": [
                {
                    "step": "Verify checkout database pool usage.",
                    "rationale": "Pool exhaustion is directly observed.",
                    "supporting_chunk_ids": [chunk_id],
                }
            ],
            "unsupported_claims": [],
        }
    )


def test_mock_provider_requires_no_credentials():
    provider = MockBedrockProvider()

    assert provider.is_available()


def test_grounding_accepts_only_retrieved_citations():
    evidence = chunk()
    service = GroundingService(
        FixedProvider(grounded_response("chk-missing")),
        stale_evidence_hours=24,
        minimum_chunks=1,
    )

    result = service.synthesize(
        "inv-1",
        "req-1",
        request(),
        retrieval([evidence]),
    )

    assert result.status == InvestigationStatus.INSUFFICIENT_EVIDENCE
    assert "unretrieved" in (result.abstention.reason if result.abstention else "")


def test_grounding_rejects_excerpt_not_supported_by_chunk():
    evidence = chunk()
    response = json.loads(grounded_response())
    response["supporting_evidence"][0]["excerpt"] = "A database outage was invented."
    service = GroundingService(
        FixedProvider(json.dumps(response)),
        stale_evidence_hours=24,
        minimum_chunks=1,
    )

    result = service.synthesize(
        "inv-2",
        "req-2",
        request(),
        retrieval([evidence]),
    )

    assert result.status == InvestigationStatus.INSUFFICIENT_EVIDENCE
    assert "unsupported" in (result.abstention.reason if result.abstention else "")


def test_stale_evidence_abstains():
    evidence = chunk(age_minutes=1500)
    service = GroundingService(
        FixedProvider(grounded_response()),
        stale_evidence_hours=24,
        minimum_chunks=1,
    )

    result = service.synthesize(
        "inv-3",
        "req-3",
        request(),
        retrieval([evidence]),
    )

    assert result.status == InvestigationStatus.INSUFFICIENT_EVIDENCE
    assert "stale" in (result.abstention.reason if result.abstention else "")


def test_weak_retrieval_abstains_before_provider_call():
    provider = FixedProvider(grounded_response())
    service = GroundingService(provider, stale_evidence_hours=24, minimum_chunks=2)

    result = service.synthesize(
        "inv-4",
        "req-4",
        request(),
        retrieval([chunk()]),
    )

    assert result.status == InvestigationStatus.INSUFFICIENT_EVIDENCE


def test_grounding_accepts_valid_retrieved_citation():
    evidence = chunk()
    service = GroundingService(
        FixedProvider(grounded_response()),
        stale_evidence_hours=24,
        minimum_chunks=1,
    )

    result = service.synthesize(
        "inv-valid",
        "req-valid",
        request(),
        retrieval([evidence]),
    )

    assert result.status == InvestigationStatus.GROUNDED
    assert len(result.probable_causes) == 1
    assert result.probable_causes[0].supporting_chunk_ids == ["chk-1"]


def test_strict_synthesis_schema_rejects_invalid_status():
    with pytest.raises(ValidationError):
        SynthesisResponse.model_validate(
            {"status": "invented", "timeline": []}
        )
