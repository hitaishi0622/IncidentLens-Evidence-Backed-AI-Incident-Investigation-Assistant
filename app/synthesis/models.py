from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SynthesisCitation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str
    chunk_id: str
    source_type: str
    timestamp: datetime
    excerpt: str = Field(min_length=1, max_length=2000)


class SynthesisTimeline(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp: datetime
    description: str = Field(min_length=1, max_length=1000)
    citation_chunk_ids: list[str] = Field(default_factory=list)


class SynthesisCause(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cause: str = Field(min_length=1, max_length=1000)
    confidence: Literal["low", "medium", "high"]
    supporting_chunk_ids: list[str] = Field(default_factory=list)
    conflicting_chunk_ids: list[str] = Field(default_factory=list)


class SynthesisUnknown(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=500)
    reason: str = Field(min_length=1, max_length=1000)
    citation_chunk_ids: list[str] = Field(default_factory=list)


class SynthesisNextStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step: str = Field(min_length=1, max_length=1000)
    rationale: str = Field(min_length=1, max_length=1000)
    supporting_chunk_ids: list[str] = Field(default_factory=list)


class SynthesisResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["grounded", "insufficient_evidence"]
    reason: str | None = None
    timeline: list[SynthesisTimeline] = Field(default_factory=list)
    probable_causes: list[SynthesisCause] = Field(default_factory=list)
    supporting_evidence: list[SynthesisCitation] = Field(default_factory=list)
    conflicting_evidence: list[SynthesisCitation] = Field(default_factory=list)
    unknowns: list[SynthesisUnknown] = Field(default_factory=list)
    recommended_next_steps: list[SynthesisNextStep] = Field(default_factory=list)
    unsupported_claims: list[str] = Field(default_factory=list)
