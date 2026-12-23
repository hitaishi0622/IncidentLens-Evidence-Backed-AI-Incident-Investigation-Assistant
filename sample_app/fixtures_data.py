from datetime import datetime, timedelta, timezone
from hashlib import sha256

from sample_app.models import (
    EvidenceRecord,
    EvidenceSourceType,
    ScenarioFixture,
    ScenarioID,
)

SOURCE_TYPES = (
    EvidenceSourceType.LOG,
    EvidenceSourceType.TRACE,
    EvidenceSourceType.ALERT,
    EvidenceSourceType.DEPLOYMENT,
    EvidenceSourceType.RUNBOOK,
    EvidenceSourceType.PREVIOUS_INCIDENT,
    EvidenceSourceType.POSTMORTEM,
)

_BASE_TIME = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)

_SCENARIO_DATA: dict[
    ScenarioID, tuple[str, int, dict[EvidenceSourceType, str]]
] = {
    ScenarioID.DATABASE_POOL_EXHAUSTION: (
        "Checkout requests time out while the synthetic database pool is saturated.",
        503,
        {
            EvidenceSourceType.LOG: (
                "Synthetic checkout request timed out waiting for a database pool connection."
            ),
            EvidenceSourceType.TRACE: "Database span waited 250 ms; pool capacity=1 and checked_out=1.",
            EvidenceSourceType.ALERT: "Synthetic alert: checkout_db_pool_wait_seconds exceeded its threshold.",
            EvidenceSourceType.DEPLOYMENT: "Synthetic deployment deploy-pool-004 is healthy; no rollout overlapped the alert.",
            EvidenceSourceType.RUNBOOK: "Verify pool saturation and request concurrency; compare wait time with the configured pool limit.",
            EvidenceSourceType.PREVIOUS_INCIDENT: "Synthetic incident INC-SYN-POOL-01 recovered after pool wait time returned below threshold.",
            EvidenceSourceType.POSTMORTEM: "Synthetic postmortem: bounded connection capacity caused checkout request timeouts under load.",
        },
    ),
    ScenarioID.FAILED_DEPLOYMENT: (
        "Checkout errors begin after a synthetic deployment fails its health check.",
        503,
        {
            EvidenceSourceType.LOG: "Synthetic release process reported that checkout build build-syn-205 failed its health check.",
            EvidenceSourceType.TRACE: "Checkout span returned an error immediately after deployment version v2.5.0 began rollout.",
            EvidenceSourceType.ALERT: "Synthetic alert: checkout_5xx_rate increased during rollout deploy-fail-205.",
            EvidenceSourceType.DEPLOYMENT: "Synthetic deployment deploy-fail-205 for version v2.5.0 failed; previous version v2.4.3 remains available.",
            EvidenceSourceType.RUNBOOK: "Compare rollout health checks with the previous deployment and verify the active version before taking action.",
            EvidenceSourceType.PREVIOUS_INCIDENT: "Synthetic incident INC-SYN-DEPLOY-02 followed a failed health check during a checkout rollout.",
            EvidenceSourceType.POSTMORTEM: "Synthetic postmortem: an unhealthy checkout build correlated with elevated 5xx responses.",
        },
    ),
    ScenarioID.DEPENDENCY_LATENCY: (
        "Checkout latency rises while the synthetic payments dependency responds slowly.",
        200,
        {
            EvidenceSourceType.LOG: "Synthetic checkout request completed slowly; payments dependency duration was 180 ms.",
            EvidenceSourceType.TRACE: "Payments client span consumed 180 ms of a 200 ms checkout trace.",
            EvidenceSourceType.ALERT: "Synthetic alert: checkout_p95_latency exceeded its threshold while payments latency increased.",
            EvidenceSourceType.DEPLOYMENT: "Synthetic deployment deploy-pay-006 completed before the latency window; no failed rollout recorded.",
            EvidenceSourceType.RUNBOOK: "Compare dependency span duration with the checkout latency budget and check for correlated service signals.",
            EvidenceSourceType.PREVIOUS_INCIDENT: "Synthetic incident INC-SYN-LATENCY-03 showed checkout latency tracking the payments dependency.",
            EvidenceSourceType.POSTMORTEM: "Synthetic postmortem: elevated dependency response time consumed most of the checkout request budget.",
        },
    ),
    ScenarioID.CONFIGURATION_DRIFT: (
        "Checkout is degraded because runtime configuration differs from the approved revision.",
        503,
        {
            EvidenceSourceType.LOG: "Synthetic configuration check found checkout runtime revision cfg-syn-18; expected cfg-syn-17.",
            EvidenceSourceType.TRACE: "Checkout span used a timeout attribute that differs from the approved synthetic configuration.",
            EvidenceSourceType.ALERT: "Synthetic alert: checkout_config_revision_mismatch detected in production fixture data.",
            EvidenceSourceType.DEPLOYMENT: "Synthetic deployment deploy-config-018 did not include the expected configuration revision.",
            EvidenceSourceType.RUNBOOK: "Compare the active configuration revision with the approved revision and identify the source of the difference.",
            EvidenceSourceType.PREVIOUS_INCIDENT: "Synthetic incident INC-SYN-CONFIG-04 involved a checkout configuration revision mismatch.",
            EvidenceSourceType.POSTMORTEM: "Synthetic postmortem: configuration drift left checkout with an inconsistent request timeout.",
        },
    ),
}


def build_fixtures(scenario_id: ScenarioID) -> ScenarioFixture:
    description, failure_status, content_by_type = _SCENARIO_DATA[scenario_id]
    token = scenario_id.value.replace("_", "-")
    evidence = []
    for index, source_type in enumerate(SOURCE_TYPES):
        source_id = f"src-{token}-{source_type.value.replace('_', '-')}"
        source_timestamp = _BASE_TIME + timedelta(
            minutes=list(ScenarioID).index(scenario_id), seconds=index * 10
        )
        content: str | dict[str, str | int | float | bool | list[str]] = content_by_type[
            source_type
        ]
        if source_type == EvidenceSourceType.TRACE:
            trace_id = sha256(f"{source_id}-trace".encode()).hexdigest()[:32]
            span_id = sha256(f"{source_id}-span".encode()).hexdigest()[:16]
            content = {
                "trace_id": trace_id,
                "span_id": span_id,
                "span_name": "checkout.process",
                "service_name": "checkout",
                "status": "ERROR" if failure_status == 503 else "OK",
                "description": str(content),
            }
        elif source_type == EvidenceSourceType.DEPLOYMENT:
            content = {
                "deployment_id": f"deploy-syn-{token}",
                "version": f"v{list(ScenarioID).index(scenario_id) + 1}.0.0",
                "status": "failed" if scenario_id == ScenarioID.FAILED_DEPLOYMENT else "completed",
                "description": str(content),
            }
        evidence.append(
            EvidenceRecord(
                source_id=source_id,
                source_type=source_type,
                service="checkout",
                environment="production",
                source_timestamp=source_timestamp,
                ingested_at=source_timestamp + timedelta(seconds=15),
                access_scope=["team:checkout"],
                content=content,
                scenario_id=scenario_id,
                synthetic=True,
            )
        )
    return ScenarioFixture(
        scenario_id=scenario_id,
        description=description,
        failure_status=failure_status,
        evidence=evidence,
    )
