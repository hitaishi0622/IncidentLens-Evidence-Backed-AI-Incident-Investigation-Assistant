from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class RetrievedChunk(BaseModel):
    model_config = ConfigDict(frozen=True)

    chunk_id: str
    source_id: str
    source_type: str
    service: str
    environment: str
    source_timestamp: datetime
    text_redacted: str
    keyword_score: float = 0.0
    vector_score: float = 0.0
    reciprocal_rank_score: float = 0.0
    freshness_score: float = 0.0
    authority_score: float = 0.0
    final_score: float = 0.0


class FilteredCandidate(BaseModel):
    chunk_id: str
    source_id: str
    rejection_reasons: list[str]


class RetrievalMetrics(BaseModel):
    keyword_candidate_count: int = 0
    vector_candidate_count: int = 0
    merged_candidate_count: int = 0
    filtered_candidate_count: int = 0
    returned_chunk_count: int = 0


class RetrievalResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: Literal["succeeded", "weak", "empty", "unavailable"]
    chunks: list[RetrievedChunk] = Field(default_factory=list)
    filtered_candidates: list[FilteredCandidate] = Field(default_factory=list)
    metrics: RetrievalMetrics = Field(default_factory=RetrievalMetrics)
    abstention_reason: str | None = None
