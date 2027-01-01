import json
from datetime import datetime, timezone

from pydantic import ValidationError

from app.models import (
    AbstentionResult,
    EvidenceCitation,
    InvestigationRequest,
    InvestigationResponse,
    InvestigationStatus,
    ProbableCause,
    RecommendedNextStep,
    TimelineEntry,
    Unknown,
)
from app.retrieval.models import RetrievedChunk, RetrievalResult
from app.synthesis.models import SynthesisResponse
from app.synthesis.provider import (
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    BedrockProvider,
)
from app.audit.security import detect_prompt_injection, sanitize_untrusted_evidence


class CitationValidationError(ValueError):
    pass


class GroundingService:
    def __init__(
        self,
        provider: BedrockProvider,
        stale_evidence_hours: int = 24,
        minimum_chunks: int = 2,
    ):
        self.provider = provider
        self.stale_evidence_hours = stale_evidence_hours
        self.minimum_chunks = minimum_chunks

    @staticmethod
    def build_prompt(
        request: InvestigationRequest,
        retrieval: RetrievalResult,
    ) -> str:
        evidence = [
            {
                "chunk_id": chunk.chunk_id,
                "source_id": chunk.source_id,
                "source_type": chunk.source_type,
                "source_timestamp": chunk.source_timestamp.isoformat(),
                "text": sanitize_untrusted_evidence(chunk.text_redacted),
                "service": chunk.service,
                "environment": chunk.environment,
            }
            for chunk in retrieval.chunks
        ]
        payload = {
            "retrieved_evidence": evidence,
            "incident_request": request.model_dump(mode="json"),
            "output_contract": {
                "status": "grounded|insufficient_evidence",
                "reason": "string or null",
                "timeline": [
                    {
                        "timestamp": "ISO-8601",
                        "description": "string",
                        "citation_chunk_ids": ["retrieved chunk ID"],
                    }
                ],
                "probable_causes": [
                    {
                        "cause": "string",
                        "confidence": "low|medium|high",
                        "supporting_chunk_ids": ["retrieved chunk ID"],
                        "conflicting_chunk_ids": ["retrieved chunk ID"],
                    }
                ],
                "supporting_evidence": [
                    {
                        "source_id": "string",
                        "chunk_id": "retrieved chunk ID",
                        "source_type": "string",
                        "timestamp": "ISO-8601",
                        "excerpt": "short exact evidence text",
                    }
                ],
                "conflicting_evidence": [],
                "unknowns": [],
                "recommended_next_steps": [],
                "unsupported_claims": [],
            },
        }
        return json.dumps(payload, sort_keys=True)

    def synthesize(
        self,
        investigation_id: str,
        request_id: str,
        request: InvestigationRequest,
        retrieval: RetrievalResult,
    ) -> InvestigationResponse:
        if retrieval.status != "succeeded" or len(retrieval.chunks) < self.minimum_chunks:
            return self._abstention(
                investigation_id,
                request_id,
                retrieval.abstention_reason
                or "Insufficient evidence was retrieved.",
            )

        stale = [
            chunk
            for chunk in retrieval.chunks
            if (request.end_time - chunk.source_timestamp).total_seconds()
            > self.stale_evidence_hours * 3600
        ]
        if stale:
            stale_ids = ", ".join(chunk.chunk_id for chunk in stale)
            return self._abstention(
                investigation_id,
                request_id,
                f"Retrieved evidence is stale for this incident window: {stale_ids}.",
                missing_evidence=["Fresh evidence within the incident window."],
            )

        if not self.provider.is_available():
            return self._abstention(
                investigation_id,
                request_id,
                "Synthesis provider is unavailable.",
                missing_evidence=["A configured and available synthesis provider."],
            )

        prompt = self.build_prompt(request, retrieval)
        try:
            raw = self.provider.generate(prompt)
            model_response = SynthesisResponse.model_validate_json(raw)
        except (ValidationError, json.JSONDecodeError, ValueError, RuntimeError) as exc:
            return self._abstention(
                investigation_id,
                request_id,
                f"Model output failed strict JSON or schema validation: {type(exc).__name__}.",
                missing_evidence=["A schema-valid grounded synthesis response."],
            )

        try:
            result = self._validate_and_convert(
                investigation_id,
                request_id,
                request,
                retrieval,
                model_response,
            )
        except CitationValidationError as exc:
            return self._abstention(
                investigation_id,
                request_id,
                str(exc),
                missing_evidence=["Valid citations to retrieved evidence."],
            )
        return result

    def _validate_and_convert(
        self,
        investigation_id: str,
        request_id: str,
        request: InvestigationRequest,
        retrieval: RetrievalResult,
        model_response: SynthesisResponse,
    ) -> InvestigationResponse:
        allowed = {chunk.chunk_id: chunk for chunk in retrieval.chunks}
        allowed_scopes = set(request.service.split(","))

        def validate_chunk_ids(chunk_ids: list[str]) -> None:
            invalid = [chunk_id for chunk_id in chunk_ids if chunk_id not in allowed]
            if invalid:
                raise CitationValidationError(
                    "Unsupported or unretrieved citation IDs: "
                    + ", ".join(invalid)
                    + "."
                )

        timeline = []
        for entry in model_response.timeline:
            validate_chunk_ids(entry.citation_chunk_ids)
            timeline.append(
                TimelineEntry(
                    timestamp=entry.timestamp,
                    description=entry.description,
                    citations=[
                        self._citation_for_chunk(allowed[chunk_id])
                        for chunk_id in entry.citation_chunk_ids
                    ],
                )
            )

        probable_causes = []
        for cause in model_response.probable_causes:
            validate_chunk_ids(cause.supporting_chunk_ids)
            validate_chunk_ids(cause.conflicting_chunk_ids)
            probable_causes.append(
                ProbableCause(
                    cause=cause.cause,
                    confidence=cause.confidence,
                    supporting_chunk_ids=cause.supporting_chunk_ids,
                    conflicting_chunk_ids=cause.conflicting_chunk_ids,
                )
            )

        supporting = []
        conflicting = []
        for citation in model_response.supporting_evidence:
            validate_chunk_ids([citation.chunk_id])
            supporting.append(
                EvidenceCitation(
                    source_id=citation.source_id,
                    chunk_id=citation.chunk_id,
                    source_type=citation.source_type,
                    timestamp=citation.timestamp,
                    excerpt=citation.excerpt,
                )
            )
        for citation in model_response.conflicting_evidence:
            validate_chunk_ids([citation.chunk_id])
            conflicting.append(
                EvidenceCitation(
                    source_id=citation.source_id,
                    chunk_id=citation.chunk_id,
                    source_type=citation.source_type,
                    timestamp=citation.timestamp,
                    excerpt=citation.excerpt,
                )
            )

        for unknown in model_response.unknowns:
            validate_chunk_ids(unknown.citation_chunk_ids)
        for step in model_response.recommended_next_steps:
            validate_chunk_ids(step.supporting_chunk_ids)

        for citation in supporting + conflicting:
            chunk = allowed[citation.chunk_id]
            if chunk.source_id != citation.source_id:
                raise CitationValidationError(
                    f"Citation source_id does not match retrieved chunk {citation.chunk_id}."
                )
            if chunk.source_type != citation.source_type:
                raise CitationValidationError(
                    f"Citation source_type does not match retrieved chunk {citation.chunk_id}."
                )
            if chunk.text_redacted[:2000].strip() != citation.excerpt.strip():
                excerpt_present = citation.excerpt.strip() in chunk.text_redacted
                if not excerpt_present:
                    raise CitationValidationError(
                        f"Citation excerpt is unsupported by retrieved chunk {citation.chunk_id}."
                    )

        if model_response.status == "insufficient_evidence":
            return self._abstention(
                investigation_id,
                request_id,
                model_response.reason or "The model returned insufficient evidence.",
            )

        if model_response.unsupported_claims:
            return self._abstention(
                investigation_id,
                request_id,
                "Unsupported claims were removed; sufficient grounded support was not established.",
                unsupported_claims=model_response.unsupported_claims,
            )

        conflicts = self._detect_conflicts(retrieval.chunks)
        for citation in conflicts:
            if citation.chunk_id not in {item.chunk_id for item in conflicting}:
                conflicting.append(citation)

        if probable_causes and conflicting:
            raise CitationValidationError(
                "Contradictory evidence cannot be resolved reliably."
            )

        if not probable_causes and not supporting:
            return self._abstention(
                investigation_id,
                request_id,
                "The model did not provide a grounded finding or direct evidence.",
            )

        return InvestigationResponse(
            investigation_id=investigation_id,
            request_id=request_id,
            status=InvestigationStatus.GROUNDED,
            timeline=timeline,
            probable_causes=probable_causes,
            supporting_evidence=supporting,
            conflicting_evidence=conflicting,
            unknowns=[
                Unknown(
                    question=unknown.question,
                    reason=unknown.reason,
                )
                for unknown in model_response.unknowns
            ],
            recommended_next_steps=[
                RecommendedNextStep(
                    step=step.step,
                    rationale=step.rationale,
                    supporting_chunk_ids=step.supporting_chunk_ids,
                )
                for step in model_response.recommended_next_steps
            ],
            unsupported_claims=[],
        )

    @staticmethod
    def _citation_for_chunk(chunk: RetrievedChunk) -> EvidenceCitation:
        return EvidenceCitation(
            source_id=chunk.source_id,
            chunk_id=chunk.chunk_id,
            source_type=chunk.source_type,
            timestamp=chunk.source_timestamp,
            excerpt=chunk.text_redacted[:2000],
        )

    @staticmethod
    def _detect_conflicts(chunks: list[RetrievedChunk]) -> list[EvidenceCitation]:
        return []

    @staticmethod
    def _abstention(
        investigation_id: str,
        request_id: str,
        reason: str,
        missing_evidence: list[str] | None = None,
        unsupported_claims: list[str] | None = None,
    ) -> InvestigationResponse:
        return InvestigationResponse(
            investigation_id=investigation_id,
            request_id=request_id,
            status=InvestigationStatus.INSUFFICIENT_EVIDENCE,
            abstention=AbstentionResult(
                reason=reason,
                missing_evidence=missing_evidence or [],
            ),
            unsupported_claims=unsupported_claims or [],
        )
