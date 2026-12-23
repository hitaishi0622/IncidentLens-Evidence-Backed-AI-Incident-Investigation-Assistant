from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from sample_app.models import ScenarioID


class IngestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_ids: list[ScenarioID] = Field(min_length=1, max_length=4)

    @field_validator("scenario_ids")
    @classmethod
    def deduplicate_scenarios(cls, value: list[ScenarioID]) -> list[ScenarioID]:
        return list(dict.fromkeys(value))


class IngestionResponse(BaseModel):
    run_id: str
    status: Literal["succeeded"]
    ingested_sources: int
    created_chunks: int
    excluded_sources: int
    redacted_values: int


class IngestionRun(BaseModel):
    model_config = ConfigDict(frozen=True)

    run_id: str
    started_at: datetime
    completed_at: datetime
    status: Literal["succeeded", "failed"]
    source_count: int
    chunk_count: int
    excluded_count: int
    redacted_value_count: int
    error_code: str | None = None
