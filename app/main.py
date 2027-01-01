import logging
import re
import time
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response as MetricsResponse
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace import SpanKind, Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from app.db import check_database
from app.config import get_settings
from app.ingestion.router import router as evidence_router
from app.db import create_db_engine
from app.retrieval.repository import PostgreSQLRetrievalRepository
from app.retrieval.router import router as retrieval_router
from app.retrieval.service import RetrievalService
from app.models import (
    APIError,
    APIErrorResponse,
    ErrorDetail,
    InvestigationRequest,
    InvestigationResponse,
    InvestigationStatus,
    AbstentionResult,
    INVESTIGATION_ID_PATTERN,
)
from app.synthesis.provider import (
    AmazonBedrockProvider,
    MockBedrockProvider,
    ResilientBedrockProvider,
)
from app.synthesis.service import GroundingService
from app.audit.models import AuditRecord
from app.audit.repository import AuditRepository
from app.audit.security import detect_prompt_injection, principal_from_request
from app.audit.router import router as audit_router
from app.evaluation.router import router as evaluation_router
from app.observability.metrics import (
    REQUEST_COUNT,
    REQUEST_LATENCY,
    INVESTIGATION_COUNT,
    CITATION_COUNT,
    ABSTENTION_COUNT,
    DATABASE_READY,
    PROVIDER_READY,
    metrics_payload,
)

logger = logging.getLogger(__name__)
app = FastAPI(
    title="IncidentLens API",
    version="0.1.0",
    description="Evidence-backed AI incident investigation service.",
)
app.include_router(evidence_router)
app.include_router(retrieval_router)
app.include_router(audit_router)
app.include_router(evaluation_router)

investigations: dict[str, InvestigationResponse] = {}
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
api_tracer_provider = TracerProvider(
    resource=Resource.create({"service.name": "incidentlens-api"})
)
api_tracer = api_tracer_provider.get_tracer("incidentlens.api")
trace_context_propagator = TraceContextTextMapPropagator()


@app.middleware("http")
async def add_request_id(request: Request, call_next):
    started = time.perf_counter()
    supplied_id = request.headers.get("X-Request-ID", "")
    request_id = supplied_id if REQUEST_ID_PATTERN.fullmatch(supplied_id) else uuid4().hex
    request.state.request_id = request_id
    parent_context = trace_context_propagator.extract(request.headers)
    with api_tracer.start_as_current_span(
        f"{request.method} {request.url.path}",
        context=parent_context,
        kind=SpanKind.SERVER,
    ) as span:
        span.set_attribute("incidentlens.request_id", request_id)
        span.set_attribute("http.request.method", request.method)
        span.set_attribute("url.path", request.url.path)
        response = await call_next(request)
        duration = time.perf_counter() - started
        REQUEST_LATENCY.labels(request.method, request.url.path).observe(duration)
        REQUEST_COUNT.labels(
            request.method,
            request.url.path,
            str(response.status_code),
        ).inc()
        span.set_attribute("http.response.status_code", response.status_code)
        if response.status_code >= 500:
            span.set_status(Status(StatusCode.ERROR))
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Trace-ID"] = f"{span.get_span_context().trace_id:032x}"
        response_trace_context: dict[str, str] = {}
        trace_context_propagator.inject(response_trace_context)
        response.headers["traceparent"] = response_trace_context["traceparent"]
        return response


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", uuid4().hex)


def _record_audit(
    engine,
    investigation_id: str,
    request_id: str,
    identity: str,
    role: str,
    body: InvestigationRequest,
    retrieval,
    result: InvestigationResponse,
    started_at: datetime,
) -> None:
    settings = get_settings()
    chunks = retrieval.chunks if retrieval is not None else []
    citation_ids = []
    for citation in result.supporting_evidence + result.conflicting_evidence:
        citation_ids.append(citation.chunk_id)
    for cause in result.probable_causes:
        citation_ids.extend(cause.supporting_chunk_ids)
        citation_ids.extend(cause.conflicting_chunk_ids)

    injection_detected = any(
        detect_prompt_injection(
            f"{body.title or ''}\n{body.description or ''}"
        )
        for _ in [0]
    ) or any(
        detect_prompt_injection(chunk.text_redacted)
        for chunk in chunks
    )
    prompt_text = ""
    if retrieval is not None:
        prompt_text = GroundingService.build_prompt(body, retrieval)
    token_usage = max(0, (len(prompt_text) + 200) // 4)
    model_name = (
        "mock"
        if settings.bedrock_mode == "mock"
        else (settings.bedrock_model_id or "bedrock-unconfigured")
    )
    record = AuditRecord(
        investigation_id=investigation_id,
        request_id=request_id,
        identity=identity,
        role=role,
        request_filters={
            "service": body.service,
            "environment": body.environment.value,
            "start_time": body.start_time.isoformat(),
            "end_time": body.end_time.isoformat(),
            "trace_ids": body.trace_ids,
            "alert_ids": body.alert_ids,
        },
        retrieved_chunk_ids=[chunk.chunk_id for chunk in chunks],
        source_timestamps={
            chunk.chunk_id: chunk.source_timestamp for chunk in chunks
        },
        retrieval_scores={
            chunk.chunk_id: chunk.final_score for chunk in chunks
        },
        model_name=model_name,
        prompt_version="incidentlens-synthesis-v1",
        citation_ids=list(dict.fromkeys(citation_ids)),
        grounding_status=result.status.value,
        abstention_reason=(
            result.abstention.reason if result.abstention is not None else None
        ),
        redaction_status="passed",
        latency_ms=max(
            0,
            int((datetime.now(timezone.utc) - started_at).total_seconds() * 1000),
        ),
        token_usage=token_usage,
        estimated_cost_usd=0.0 if settings.bedrock_mode == "mock" else 0.0001,
        prompt_injection_detected=injection_detected,
        created_at=datetime.now(timezone.utc),
    )
    valid_citations = {
        chunk_id: chunk_id in {chunk.chunk_id for chunk in chunks}
        for chunk_id in record.citation_ids
    }
    try:
        AuditRepository(engine).initialize_schema()
        AuditRepository(engine).record(record, valid_citations)
    except Exception:
        logger.exception(
            "Failed to persist investigation audit for %s",
            investigation_id,
        )


def _record_investigation_metrics(result: InvestigationResponse) -> None:
    INVESTIGATION_COUNT.labels(result.status.value).inc()
    for citation in result.supporting_evidence + result.conflicting_evidence:
        CITATION_COUNT.labels(valid="true").inc()
    if result.abstention is not None:
        ABSTENTION_COUNT.labels(reason="insufficient_evidence").inc()


@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    details = []
    model_error_fields = {
        "At least one of title or description is required.": (
            "title",
            "required",
            "Provide a title or description.",
        ),
        "Unknown service.": ("service", "unknown_service", "Service is not supported."),
        "end_time must be after start_time.": (
            "end_time",
            "invalid_time_range",
            "End time must be after start time.",
        ),
    }
    for error in exc.errors():
        field = ".".join(str(part) for part in error["loc"] if part != "body") or "request"
        error_code = str(error["type"])
        message = "This field is missing." if error_code == "missing" else "Invalid value."
        original_error = str(error.get("ctx", {}).get("error", ""))
        mapped = model_error_fields.get(original_error)
        if mapped:
            field, error_code, message = mapped
        elif original_error.startswith("Incident window exceeds the configured maximum"):
            field, error_code = "end_time", "time_window_too_large"
            message = "Incident window exceeds the configured maximum."
        details.append(
            ErrorDetail(field=field, code=error_code, message=message)
        )
    payload = APIErrorResponse(
        error=APIError(
            code="INVALID_REQUEST",
            message="Request validation failed.",
            request_id=_request_id(request),
            details=details,
        )
    )
    return JSONResponse(status_code=400, content=payload.model_dump(mode="json"))


@app.exception_handler(HTTPException)
async def http_error_handler(request: Request, exc: HTTPException) -> JSONResponse:
    known_codes = {
        "INVESTIGATION_NOT_FOUND",
        "INVALID_INVESTIGATION_ID",
        "EVIDENCE_INGESTION_DISABLED",
        "EVIDENCE_SOURCE_NOT_ALLOWED",
        "EVIDENCE_SOURCE_INVALID",
        "EVIDENCE_REDACTION_FAILED",
        "RBAC_IDENTITY_REQUIRED",
        "RBAC_ROLE_NOT_ALLOWED",
        "INVALID_RBAC_IDENTITY",
        "RBAC_AUDIT_ACCESS_REQUIRED",
        "AUDIT_RECORD_NOT_FOUND",
        "AUDIT_STORE_UNAVAILABLE",
    }
    code = exc.detail if isinstance(exc.detail, str) and exc.detail in known_codes else "HTTP_ERROR"
    payload = APIErrorResponse(
        error=APIError(
            code=code,
            message={
                "INVESTIGATION_NOT_FOUND": "Investigation was not found.",
                "INVALID_INVESTIGATION_ID": "Investigation ID is invalid.",
                "EVIDENCE_INGESTION_DISABLED": "Evidence ingestion is disabled outside local mode.",
                "EVIDENCE_SOURCE_NOT_ALLOWED": "Evidence source is not allowlisted.",
                "EVIDENCE_SOURCE_INVALID": "Evidence source does not match the expected schema.",
                "EVIDENCE_REDACTION_FAILED": "Evidence could not be safely redacted.",
                "RBAC_IDENTITY_REQUIRED": "An identity and role are required.",
                "RBAC_ROLE_NOT_ALLOWED": "The supplied role is not allowed.",
                "INVALID_RBAC_IDENTITY": "The supplied identity is invalid.",
                "RBAC_AUDIT_ACCESS_REQUIRED": "Auditor or administrator access is required.",
                "AUDIT_RECORD_NOT_FOUND": "Audit record was not found.",
                "AUDIT_STORE_UNAVAILABLE": "The audit store is unavailable.",
            }.get(code, "Request could not be completed."),
            request_id=_request_id(request),
        )
    )
    return JSONResponse(status_code=exc.status_code, content=payload.model_dump(mode="json"))


@app.exception_handler(Exception)
async def unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled API error request_id=%s", _request_id(request))
    payload = APIErrorResponse(
        error=APIError(
            code="INTERNAL_ERROR",
            message="An internal error occurred.",
            request_id=_request_id(request),
        )
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=payload.model_dump(mode="json"),
    )


@app.get("/health/live")
@app.get("/api/v1/health/live", include_in_schema=False)
def liveness() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/metrics")
def metrics() -> MetricsResponse:
    payload, content_type = metrics_payload()
    return MetricsResponse(content=payload, media_type=content_type)


@app.get("/health/ready")
@app.get("/api/v1/health/ready", include_in_schema=False)
def readiness(response: Response) -> dict[str, object]:
    settings = get_settings()
    provider = (
        MockBedrockProvider()
        if settings.bedrock_mode == "mock"
        else ResilientBedrockProvider(
            region=settings.aws_region,
            model_id=settings.bedrock_model_id,
        )
    )
    database_ready = check_database()
    provider_ready = provider.is_available()
    DATABASE_READY.set(1 if database_ready else 0)
    PROVIDER_READY.set(1 if provider_ready else 0)
    ready = database_ready and provider_ready
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "status": "ready" if ready else "not_ready",
        "database": "ready" if database_ready else "not_ready",
        "provider": "ready" if provider_ready else "not_ready",
    }


@app.post(
    "/api/v1/investigations",
    response_model=InvestigationResponse,
    status_code=status.HTTP_201_CREATED,
    responses={400: {"model": APIErrorResponse}},
    operation_id="create_investigation",
    summary="Create an incident investigation",
)
def create_investigation(
    body: InvestigationRequest, request: Request
) -> InvestigationResponse:
    identity, role = principal_from_request(request)
    investigation_id = f"inv-{uuid4().hex}"
    started_at = datetime.now(timezone.utc)
    engine = create_db_engine()
    try:
        retrieval = RetrievalService(
            PostgreSQLRetrievalRepository(engine)
        ).retrieve(
            body,
            get_settings().ingestion_access_scope_names,
            investigation_id,
        )
    except Exception as exc:
        logger.exception(
            "Retrieval setup failed for investigation %s",
            investigation_id,
        )
        retrieval = None
        retrieval_reason = (
            f"Evidence retrieval unavailable: {type(exc).__name__}."
        )
    if retrieval is not None and retrieval.status == "succeeded":
        settings = get_settings()
        provider = (
            MockBedrockProvider()
            if settings.bedrock_mode == "mock"
            else ResilientBedrockProvider(
                region=settings.aws_region,
                model_id=settings.bedrock_model_id,
            )
        )
        grounding = GroundingService(
            provider,
            stale_evidence_hours=settings.stale_evidence_hours,
            minimum_chunks=settings.synthesis_minimum_chunks,
        )
        result = grounding.synthesize(
            investigation_id,
            _request_id(request),
            body,
            retrieval,
        )
        _record_audit(
            engine,
            investigation_id,
            _request_id(request),
            identity,
            role,
            body,
            retrieval,
            result,
            started_at,
        )
        investigations[investigation_id] = result
        _record_investigation_metrics(result)
        engine.dispose()
        return result
    elif retrieval is not None:
        abstention_reason = retrieval.abstention_reason or "Insufficient evidence."
        missing_evidence = [
            candidate.source_id
            for candidate in retrieval.filtered_candidates
        ]
    else:
        abstention_reason = retrieval_reason
        missing_evidence = ["Retrieval service status could not be evaluated."]

    result = InvestigationResponse(
        investigation_id=investigation_id,
        request_id=_request_id(request),
        status=InvestigationStatus.INSUFFICIENT_EVIDENCE,
        abstention=AbstentionResult(
            reason=abstention_reason,
            missing_evidence=missing_evidence,
        ),
    )
    investigations[investigation_id] = result
    _record_investigation_metrics(result)
    _record_audit(
        engine,
        investigation_id,
        _request_id(request),
        identity,
        role,
        body,
        retrieval,
        result,
        started_at,
    )
    engine.dispose()
    return result


@app.get(
    "/api/v1/investigations/{investigation_id}",
    response_model=InvestigationResponse,
    responses={400: {"model": APIErrorResponse}, 404: {"model": APIErrorResponse}},
    operation_id="get_investigation",
    summary="Get an investigation result",
)
def get_investigation(investigation_id: str, request: Request) -> InvestigationResponse:
    principal_from_request(request)
    if not INVESTIGATION_ID_PATTERN.fullmatch(investigation_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="INVALID_INVESTIGATION_ID",
        )
    result = investigations.get(investigation_id)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="INVESTIGATION_NOT_FOUND",
        )
    return result.model_copy(update={"request_id": _request_id(request)})
