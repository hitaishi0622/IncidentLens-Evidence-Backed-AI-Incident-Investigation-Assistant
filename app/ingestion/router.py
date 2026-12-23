from fastapi import APIRouter, HTTPException, status

from app.config import get_settings
from app.db import create_db_engine
from app.ingestion.models import IngestionRequest, IngestionResponse
from app.ingestion.processing import InvalidEvidenceSource, SourceNotAllowed
from app.ingestion.redaction import RedactionFailure
from app.ingestion.repository import EvidenceRepository
from app.ingestion.service import ingest_scenarios
from sample_app.models import ScenarioID

router = APIRouter(prefix="/api/v1/evidence", tags=["evidence"])


def _run_ingestion(scenario_ids: list[ScenarioID]) -> IngestionResponse:
    settings = get_settings()
    if settings.app_env != "local":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="EVIDENCE_INGESTION_DISABLED",
        )
    engine = create_db_engine()
    repository = EvidenceRepository(engine)
    try:
        repository.initialize_schema()
        return ingest_scenarios(
            scenario_ids,
            repository,
            settings.ingestion_access_scope_names,
        )
    except SourceNotAllowed as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="EVIDENCE_SOURCE_NOT_ALLOWED",
        ) from exc
    except InvalidEvidenceSource as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="EVIDENCE_SOURCE_INVALID",
        ) from exc
    except RedactionFailure as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="EVIDENCE_REDACTION_FAILED",
        ) from exc
    finally:
        engine.dispose()


@router.post(
    "/ingest",
    response_model=IngestionResponse,
    status_code=status.HTTP_200_OK,
    responses={
        400: {"description": "Invalid source fixture."},
        403: {"description": "Ingestion is disabled or source is not allowlisted."},
        500: {"description": "Redaction failed."},
    },
    summary="Ingest allowlisted synthetic evidence",
)
def ingest_evidence(body: IngestionRequest) -> IngestionResponse:
    return _run_ingestion(body.scenario_ids)


@router.post(
    "/reindex",
    response_model=IngestionResponse,
    status_code=status.HTTP_200_OK,
    responses={
        403: {"description": "Ingestion is disabled or source is not allowlisted."},
        500: {"description": "Redaction failed."},
    },
    summary="Idempotently reindex all synthetic evidence",
)
def reindex_evidence() -> IngestionResponse:
    return _run_ingestion(list(ScenarioID))
