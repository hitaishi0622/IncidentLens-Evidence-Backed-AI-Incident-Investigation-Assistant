from fastapi import APIRouter

from app.config import get_settings
from app.db import create_db_engine
from app.models import InvestigationRequest
from app.retrieval.models import RetrievalResult
from app.retrieval.repository import PostgreSQLRetrievalRepository
from app.retrieval.service import RetrievalService

router = APIRouter(prefix="/api/v1/retrieval", tags=["retrieval"])


@router.post("/search", response_model=RetrievalResult)
def search_evidence(body: InvestigationRequest) -> RetrievalResult:
    settings = get_settings()
    engine = create_db_engine()
    try:
        service = RetrievalService(
            PostgreSQLRetrievalRepository(engine)
        )
        return service.retrieve(
            body,
            settings.ingestion_access_scope_names,
            "ret-search",
        )
    finally:
        engine.dispose()
