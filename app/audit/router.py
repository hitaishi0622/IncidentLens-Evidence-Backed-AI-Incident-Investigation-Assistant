from fastapi import APIRouter, HTTPException, Request, status

from app.audit.models import AuditRecord
from app.audit.repository import AuditRepository
from app.audit.security import require_audit_access
from app.db import create_db_engine
from app.models import INVESTIGATION_ID_PATTERN
from sqlalchemy.exc import SQLAlchemyError

router = APIRouter(prefix="/api/v1/audit", tags=["audit"])


@router.get("/investigations/{investigation_id}", response_model=AuditRecord)
def get_investigation_audit(investigation_id: str, request: Request) -> AuditRecord:
    require_audit_access(request)
    if not INVESTIGATION_ID_PATTERN.fullmatch(investigation_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="INVALID_INVESTIGATION_ID",
        )
    engine = create_db_engine()
    try:
        try:
            row = AuditRepository(engine).get(investigation_id)
            if row is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="AUDIT_RECORD_NOT_FOUND",
                )
            return AuditRecord.model_validate(row)
        except SQLAlchemyError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AUDIT_STORE_UNAVAILABLE",
            ) from exc
    finally:
        engine.dispose()
