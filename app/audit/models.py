from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class AuditRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    investigation_id: str
    request_id: str
    identity: str
    role: str
    request_filters: dict[str, object]
    retrieved_chunk_ids: list[str] = Field(default_factory=list)
    source_timestamps: dict[str, datetime] = Field(default_factory=dict)
    retrieval_scores: dict[str, float] = Field(default_factory=dict)
    model_name: str
    prompt_version: str
    citation_ids: list[str] = Field(default_factory=list)
    grounding_status: str
    abstention_reason: str | None = None
    redaction_status: str
    latency_ms: int = Field(ge=0)
    token_usage: int = Field(ge=0)
    estimated_cost_usd: float = Field(ge=0)
    prompt_injection_detected: bool = False
    created_at: datetime
