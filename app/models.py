import re
from datetime import datetime, timezone
from enum import StrEnum
from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.config import get_settings


class APIModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Environment(StrEnum):
    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"


class InvestigationStatus(StrEnum):
    GROUNDED = "grounded"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class Confidence(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


SafeIdentifier = Annotated[
    str,
    StringConstraints(
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$",
        strip_whitespace=True,
    ),
]


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Timestamp must include a timezone.")
    return value.astimezone(timezone.utc)


UTCDateTime = Annotated[datetime, AfterValidator(_normalize_utc)]


class InvestigationRequest(APIModel):
    title: Annotated[str | None, Field(default=None, min_length=1, max_length=200)]
    description: Annotated[str | None, Field(default=None, min_length=1, max_length=4000)]
    service: Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9-]*$")]
    environment: Environment
    start_time: UTCDateTime
    end_time: UTCDateTime
    trace_ids: Annotated[list[SafeIdentifier], Field(default_factory=list, max_length=50)]
    alert_ids: Annotated[list[SafeIdentifier], Field(default_factory=list, max_length=50)]

    @model_validator(mode="after")
    def validate_request(self) -> "InvestigationRequest":
        if not self.title and not self.description:
            raise ValueError("At least one of title or description is required.")
        if self.service not in get_settings().supported_service_names:
            raise ValueError("Unknown service.")
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time.")
        max_window_seconds = get_settings().max_investigation_window_hours * 3600
        if (self.end_time - self.start_time).total_seconds() > max_window_seconds:
            raise ValueError(
                f"Incident window exceeds the configured maximum of "
                f"{get_settings().max_investigation_window_hours} hours."
            )
        self.trace_ids = list(dict.fromkeys(self.trace_ids))
        self.alert_ids = list(dict.fromkeys(self.alert_ids))
        return self


class EvidenceCitation(APIModel):
    source_id: SafeIdentifier
    chunk_id: SafeIdentifier
    source_type: Annotated[str, Field(min_length=1, max_length=40)]
    timestamp: UTCDateTime
    excerpt: Annotated[str, Field(min_length=1, max_length=2000)]


class TimelineEntry(APIModel):
    timestamp: UTCDateTime
    description: Annotated[str, Field(min_length=1, max_length=1000)]
    citations: list[EvidenceCitation] = Field(default_factory=list)


class ProbableCause(APIModel):
    cause: Annotated[str, Field(min_length=1, max_length=1000)]
    confidence: Confidence
    supporting_chunk_ids: list[SafeIdentifier] = Field(default_factory=list)
    conflicting_chunk_ids: list[SafeIdentifier] = Field(default_factory=list)


class Unknown(APIModel):
    question: Annotated[str, Field(min_length=1, max_length=500)]
    reason: Annotated[str, Field(min_length=1, max_length=1000)]


class RecommendedNextStep(APIModel):
    step: Annotated[str, Field(min_length=1, max_length=1000)]
    rationale: Annotated[str, Field(min_length=1, max_length=1000)]
    supporting_chunk_ids: list[SafeIdentifier] = Field(default_factory=list)


class AbstentionResult(APIModel):
    reason: Annotated[str, Field(min_length=1, max_length=1000)]
    missing_evidence: list[str] = Field(default_factory=list)


class InvestigationResponse(APIModel):
    investigation_id: str
    request_id: str
    status: InvestigationStatus
    timeline: list[TimelineEntry] = Field(default_factory=list)
    probable_causes: list[ProbableCause] = Field(default_factory=list)
    supporting_evidence: list[EvidenceCitation] = Field(default_factory=list)
    conflicting_evidence: list[EvidenceCitation] = Field(default_factory=list)
    unknowns: list[Unknown] = Field(default_factory=list)
    recommended_next_steps: list[RecommendedNextStep] = Field(default_factory=list)
    unsupported_claims: list[str] = Field(default_factory=list)
    abstention: AbstentionResult | None = None


class ErrorDetail(APIModel):
    field: str
    code: str
    message: str


class APIError(APIModel):
    code: str
    message: str
    request_id: str
    details: list[ErrorDetail] = Field(default_factory=list)


class APIErrorResponse(APIModel):
    error: APIError


INVESTIGATION_ID_PATTERN = re.compile(r"^inv-[0-9a-f]{32}$")
