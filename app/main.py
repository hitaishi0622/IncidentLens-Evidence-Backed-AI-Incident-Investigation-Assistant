import logging
import re
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace import SpanKind, Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from app.db import check_database
from app.ingestion.router import router as evidence_router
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
from app.synthesis.provider import MockBedrockProvider

logger = logging.getLogger(__name__)
app = FastAPI(
    title="IncidentLens API",
    version="0.1.0",
    description="Evidence-backed AI incident investigation service.",
)
app.include_router(evidence_router)

investigations: dict[str, InvestigationResponse] = {}
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
api_tracer_provider = TracerProvider(
    resource=Resource.create({"service.name": "incidentlens-api"})
)
api_tracer = api_tracer_provider.get_tracer("incidentlens.api")
trace_context_propagator = TraceContextTextMapPropagator()


@app.middleware("http")
async def add_request_id(request: Request, call_next):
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


@app.get("/health/ready")
@app.get("/api/v1/health/ready", include_in_schema=False)
def readiness(response: Response) -> dict[str, object]:
    provider = MockBedrockProvider()
    database_ready = check_database()
    provider_ready = provider.is_available()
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
    investigation_id = f"inv-{uuid4().hex}"
    result = InvestigationResponse(
        investigation_id=investigation_id,
        request_id=_request_id(request),
        status=InvestigationStatus.INSUFFICIENT_EVIDENCE,
        abstention=AbstentionResult(
            reason="Evidence retrieval is not implemented yet.",
            missing_evidence=["Relevant operational evidence has not been indexed."],
        ),
    )
    investigations[investigation_id] = result
    return result


@app.get(
    "/api/v1/investigations/{investigation_id}",
    response_model=InvestigationResponse,
    responses={400: {"model": APIErrorResponse}, 404: {"model": APIErrorResponse}},
    operation_id="get_investigation",
    summary="Get an investigation result",
)
def get_investigation(investigation_id: str, request: Request) -> InvestigationResponse:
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
