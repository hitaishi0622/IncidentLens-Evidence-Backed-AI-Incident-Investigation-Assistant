import json
import logging
import sqlite3
import threading
import time
from datetime import datetime, timezone
from typing import Sequence

from fastapi import FastAPI, Query
from fastapi.responses import JSONResponse
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult
from sqlalchemy import create_engine
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.pool import QueuePool

from sample_app.fixture_store import load_fixture
from sample_app.models import ScenarioID


class DemoSpanExporter(SpanExporter):
    def __init__(self) -> None:
        self._spans: list[ReadableSpan] = []
        self._lock = threading.Lock()

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        with self._lock:
            self._spans.extend(spans)
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        return None

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        del timeout_millis
        return True

    def snapshot(self, scenario_id: ScenarioID | None = None) -> list[dict[str, object]]:
        with self._lock:
            spans = list(self._spans)
        if scenario_id is not None:
            spans = [
                span
                for span in spans
                if span.attributes.get("incidentlens.scenario") == scenario_id.value
            ]
        return [
            {
                "trace_id": f"{span.context.trace_id:032x}",
                "span_id": f"{span.context.span_id:016x}",
                "parent_span_id": (
                    f"{span.parent.span_id:016x}" if span.parent is not None else None
                ),
                "name": span.name,
                "start_time": datetime.fromtimestamp(
                    (span.start_time or 0) / 1_000_000_000, timezone.utc
                ).isoformat(),
                "end_time": datetime.fromtimestamp(
                    (span.end_time or 0) / 1_000_000_000, timezone.utc
                ).isoformat(),
                "status": span.status.status_code.name,
                "attributes": dict(span.attributes),
            }
            for span in spans
        ]

    def reset_scenario(self, scenario_id: ScenarioID) -> int:
        with self._lock:
            before = len(self._spans)
            self._spans = [
                span
                for span in self._spans
                if span.attributes.get("incidentlens.scenario") != scenario_id.value
            ]
            return before - len(self._spans)


class StructuredFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(
            {
                "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
                "level": record.levelname,
                "message": record.getMessage(),
                "event": getattr(record, "event", "application"),
                "scenario_id": getattr(record, "scenario_id", None),
                "service": "checkout",
                "environment": "development",
                "synthetic": True,
            },
            sort_keys=True,
        )


logger = logging.getLogger("incidentlens.sample")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(StructuredFormatter())
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False

span_exporter = DemoSpanExporter()
tracer_provider = TracerProvider(
    resource=Resource.create({"service.name": "incidentlens-sample-app"})
)
tracer_provider.add_span_processor(SimpleSpanProcessor(span_exporter))
tracer = tracer_provider.get_tracer("incidentlens.sample")

pool_engine = create_engine(
    "sqlite://",
    poolclass=QueuePool,
    creator=lambda: sqlite3.connect(":memory:"),
    pool_size=1,
    max_overflow=0,
    pool_timeout=0.05,
)

app = FastAPI(
    title="IncidentLens Synthetic Sample App",
    version="0.2.0",
    description="Local-only checkout demo with repeatable synthetic failures and evidence.",
)


@app.get("/health")
@app.get("/health/live", include_in_schema=False)
def health() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/scenarios")
def list_scenarios() -> list[dict[str, object]]:
    scenarios = []
    for scenario_id in ScenarioID:
        fixture = load_fixture(scenario_id)
        scenarios.append(
            {
                "scenario_id": scenario_id.value,
                "description": fixture.description,
                "failure_status": fixture.failure_status,
                "evidence_count": len(fixture.evidence),
            }
        )
    return scenarios


@app.get("/scenarios/{scenario_id}/evidence")
def get_scenario_evidence(scenario_id: ScenarioID) -> dict[str, object]:
    fixture = load_fixture(scenario_id)
    return fixture.model_dump(mode="json")


@app.post("/scenarios/{scenario_id}/reset")
def reset_scenario(scenario_id: ScenarioID) -> dict[str, object]:
    removed_spans = span_exporter.reset_scenario(scenario_id)
    fixture = load_fixture(scenario_id)
    return {
        "scenario_id": scenario_id.value,
        "status": "reset",
        "removed_spans": removed_spans,
        "fixture_records": len(fixture.evidence),
    }


@app.get("/telemetry/traces")
def get_traces(
    scenario_id: ScenarioID | None = Query(default=None),
) -> list[dict[str, object]]:
    return span_exporter.snapshot(scenario_id)


@app.get("/checkout")
def checkout(
    scenario: ScenarioID | None = Query(default=None),
) -> JSONResponse:
    scenario_label = scenario.value if scenario else "healthy"
    logger.info(
        "Synthetic checkout request received",
        extra={"event": "checkout.request", "scenario_id": scenario_label},
    )
    with tracer.start_as_current_span("checkout.process") as span:
        span.set_attribute("service.name", "checkout")
        span.set_attribute("deployment.environment", "development")
        span.set_attribute("incidentlens.scenario", scenario_label)
        span.set_attribute("incidentlens.synthetic", True)

        if scenario is None:
            span.set_attribute("http.response.status_code", 200)
            return JSONResponse({"status": "ok", "synthetic": True})

        scenario_id = scenario
        if scenario_id == ScenarioID.DATABASE_POOL_EXHAUSTION:
            connection = pool_engine.connect()
            try:
                extra_connection = None
                try:
                    extra_connection = pool_engine.connect()
                except PoolTimeout:
                    span.set_attribute("db.pool.max", 1)
                    span.set_attribute("db.pool.checked_out", 1)
                    span.set_attribute("http.response.status_code", 503)
                    span.set_status(trace.Status(trace.StatusCode.ERROR, "pool exhausted"))
                    logger.warning(
                        "Synthetic database pool exhausted",
                        extra={
                            "event": "db.pool.exhausted",
                            "scenario_id": scenario_id.value,
                        },
                    )
                    return JSONResponse(
                        {"status": "degraded", "scenario_id": scenario_id.value},
                        status_code=503,
                    )
                finally:
                    if extra_connection is not None:
                        extra_connection.close()
            finally:
                connection.close()

        if scenario_id == ScenarioID.DEPENDENCY_LATENCY:
            span.set_attribute("dependency.name", "payments")
            span.set_attribute("dependency.duration_ms", 180)
            logger.warning(
                "Synthetic payments dependency latency",
                extra={
                    "event": "dependency.synthetic_latency",
                    "scenario_id": scenario_id.value,
                },
            )
            time.sleep(0.1)

        if scenario_id in {
            ScenarioID.FAILED_DEPLOYMENT,
            ScenarioID.CONFIGURATION_DRIFT,
        }:
            span.set_attribute("http.response.status_code", 503)
            span.set_status(trace.Status(trace.StatusCode.ERROR, "synthetic failure"))
            logger.error(
                "Synthetic checkout failure",
                extra={
                    "event": "checkout.synthetic_failure",
                    "scenario_id": scenario_id.value,
                },
            )
            return JSONResponse(
                {"status": "degraded", "scenario_id": scenario_id.value},
                status_code=503,
            )

        span.set_attribute("http.response.status_code", 200)
        return JSONResponse(
            {"status": "slow", "scenario_id": scenario_id.value, "synthetic": True}
        )


@app.get("/scenarios/{scenario_id}/run")
def run_scenario(scenario_id: ScenarioID) -> JSONResponse:
    return checkout(scenario=scenario_id)
