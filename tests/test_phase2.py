import io
import json
import logging
import re

from fastapi.testclient import TestClient

from sample_app.fixture_store import load_fixture, write_fixture_files
from sample_app.main import app, logger, StructuredFormatter
from sample_app.models import EvidenceSourceType, ScenarioID

client = TestClient(app)
EXPECTED_SOURCE_TYPES = {source_type.value for source_type in EvidenceSourceType}
EXPECTED_STATUS = {
    ScenarioID.DATABASE_POOL_EXHAUSTION: 503,
    ScenarioID.FAILED_DEPLOYMENT: 503,
    ScenarioID.DEPENDENCY_LATENCY: 200,
    ScenarioID.CONFIGURATION_DRIFT: 503,
}


def test_fixture_files_have_complete_synthetic_provenance() -> None:
    for scenario_id in ScenarioID:
        fixture = load_fixture(scenario_id)
        assert len(fixture.evidence) == 7
        assert {record.source_type.value for record in fixture.evidence} == EXPECTED_SOURCE_TYPES
        for record in fixture.evidence:
            assert record.source_id.startswith("src-")
            assert record.service == "checkout"
            assert record.environment.value == "production"
            assert record.source_timestamp.tzinfo is not None
            assert record.ingested_at.tzinfo is not None
            assert record.access_scope == ["team:checkout"]
            assert record.scenario_id == scenario_id
            assert record.synthetic is True


def test_fixture_identifiers_and_contents_are_stable_across_resets(tmp_path) -> None:
    first_paths = write_fixture_files(tmp_path)
    first_contents = [path.read_text(encoding="utf-8") for path in first_paths]
    second_paths = write_fixture_files(tmp_path)

    assert first_paths == second_paths
    assert first_contents == [path.read_text(encoding="utf-8") for path in second_paths]


def test_synthetic_fixtures_contain_no_real_secrets_or_personal_data() -> None:
    serialized = "\n".join(
        fixture.model_dump_json() for fixture in (load_fixture(sid) for sid in ScenarioID)
    )

    assert "AKIA" not in serialized
    assert "Bearer " not in serialized
    assert "-----BEGIN" not in serialized
    assert not re.search(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", serialized)
    assert '"synthetic":true' in serialized


def test_scenario_evidence_endpoint_returns_all_source_types() -> None:
    for scenario_id in ScenarioID:
        response = client.get(f"/scenarios/{scenario_id.value}/evidence")

        assert response.status_code == 200
        evidence = response.json()["evidence"]
        assert {record["source_type"] for record in evidence} == EXPECTED_SOURCE_TYPES


def test_all_failure_scenarios_are_repeatable_and_emit_otel_spans() -> None:
    for scenario_id, expected_status in EXPECTED_STATUS.items():
        client.post(f"/scenarios/{scenario_id.value}/reset")
        first = client.get(f"/scenarios/{scenario_id.value}/run")
        second = client.get(f"/scenarios/{scenario_id.value}/run")
        traces = client.get(
            "/telemetry/traces", params={"scenario_id": scenario_id.value}
        ).json()

        assert first.status_code == expected_status
        assert second.status_code == expected_status
        assert len(traces) == 2
        assert all(trace["name"] == "checkout.process" for trace in traces)
        assert all(trace["attributes"]["incidentlens.synthetic"] for trace in traces)
        assert all(len(trace["trace_id"]) == 32 for trace in traces)


def test_database_scenario_really_exhausts_its_local_pool() -> None:
    response = client.get(
        "/checkout", params={"scenario": ScenarioID.DATABASE_POOL_EXHAUSTION.value}
    )
    trace = client.get(
        "/telemetry/traces",
        params={"scenario_id": ScenarioID.DATABASE_POOL_EXHAUSTION.value},
    ).json()[-1]

    assert response.status_code == 503
    assert trace["attributes"]["db.pool.max"] == 1
    assert trace["attributes"]["db.pool.checked_out"] == 1


def test_reset_clears_runtime_traces_without_changing_fixture_ids() -> None:
    scenario_id = ScenarioID.FAILED_DEPLOYMENT
    ids_before = [
        record.source_id for record in load_fixture(scenario_id).evidence
    ]
    client.get(f"/scenarios/{scenario_id.value}/run")

    response = client.post(f"/scenarios/{scenario_id.value}/reset")

    assert response.status_code == 200
    assert response.json()["status"] == "reset"
    assert client.get(
        "/telemetry/traces", params={"scenario_id": scenario_id.value}
    ).json() == []
    assert [record.source_id for record in load_fixture(scenario_id).evidence] == ids_before


def test_checkout_logs_are_structured_json() -> None:
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    handler.setFormatter(StructuredFormatter())
    logger.addHandler(handler)
    try:
        client.get("/checkout", params={"scenario": ScenarioID.DEPENDENCY_LATENCY.value})
    finally:
        logger.removeHandler(handler)
    events = [json.loads(line) for line in output.getvalue().splitlines()]

    assert any(event["event"] == "checkout.request" for event in events)
    assert all(event["synthetic"] is True for event in events)
