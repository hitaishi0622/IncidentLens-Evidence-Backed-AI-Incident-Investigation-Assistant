from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models import Environment, UTCDateTime


class ScenarioID(StrEnum):
    DATABASE_POOL_EXHAUSTION = "database_pool_exhaustion"
    FAILED_DEPLOYMENT = "failed_deployment"
    DEPENDENCY_LATENCY = "dependency_latency"
    CONFIGURATION_DRIFT = "configuration_drift"


class EvidenceSourceType(StrEnum):
    LOG = "log"
    TRACE = "trace"
    ALERT = "alert"
    DEPLOYMENT = "deployment"
    RUNBOOK = "runbook"
    PREVIOUS_INCIDENT = "previous_incident"
    POSTMORTEM = "postmortem"


class EvidenceRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: Annotated[
        str,
        StringConstraints(
            min_length=1,
            max_length=128,
            pattern=r"^src-[a-z0-9-]+$",
        ),
    ]
    source_type: EvidenceSourceType
    service: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    environment: Environment
    source_timestamp: UTCDateTime
    ingested_at: UTCDateTime
    access_scope: Annotated[
        list[Annotated[str, StringConstraints(pattern=r"^team:[a-z0-9-]+$")]],
        Field(min_length=1),
    ]
    content: str | dict[str, str | int | float | bool | list[str]]
    scenario_id: ScenarioID
    synthetic: Literal[True]


class ScenarioFixture(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: ScenarioID
    description: str
    failure_status: int
    evidence: list[EvidenceRecord]
