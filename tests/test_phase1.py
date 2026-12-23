from copy import deepcopy

from fastapi.testclient import TestClient

from app.main import app
from app.models import InvestigationRequest

client = TestClient(app)
VALID_REQUEST = {
    "title": "Checkout latency increase",
    "description": "P95 latency increased and 503 responses rose.",
    "service": "checkout",
    "environment": "production",
    "start_time": "2026-12-22T12:00:00+05:30",
    "end_time": "2026-12-22T12:30:00+05:30",
    "trace_ids": ["trace-123"],
    "alert_ids": ["alert-456"],
}


def test_create_investigation_returns_typed_abstention_and_correlations() -> None:
    response = client.post(
        "/api/v1/investigations",
        json=VALID_REQUEST,
        headers={"X-Request-ID": "req-phase1-123"},
    )

    assert response.status_code == 201
    result = response.json()
    assert result["investigation_id"].startswith("inv-")
    assert result["request_id"] == "req-phase1-123"
    assert response.headers["X-Request-ID"] == "req-phase1-123"
    assert result["status"] == "insufficient_evidence"
    assert result["abstention"]["reason"]
    assert result["timeline"] == []


def test_open_telemetry_traceparent_is_correlated_with_request_id() -> None:
    parent_trace_id = "1234567890abcdef1234567890abcdef"
    parent_span_id = "1234567890abcdef"
    response = client.get(
        "/api/v1/health/live",
        headers={
            "X-Request-ID": "req-trace-test",
            "traceparent": f"00-{parent_trace_id}-{parent_span_id}-01",
        },
    )

    response_traceparent = response.headers["traceparent"].split("-")
    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "req-trace-test"
    assert response.headers["X-Trace-ID"] == parent_trace_id
    assert response_traceparent[1] == parent_trace_id
    assert response_traceparent[2] != parent_span_id


def test_timestamps_are_normalized_to_utc() -> None:
    parsed = InvestigationRequest.model_validate(VALID_REQUEST)

    assert parsed.start_time.isoformat() == "2026-12-22T06:30:00+00:00"
    assert parsed.end_time.isoformat() == "2026-12-22T07:00:00+00:00"


def test_get_investigation_returns_saved_result() -> None:
    created = client.post("/api/v1/investigations", json=VALID_REQUEST).json()

    response = client.get(f"/api/v1/investigations/{created['investigation_id']}")

    assert response.status_code == 200
    assert response.json()["investigation_id"] == created["investigation_id"]
    assert response.json()["request_id"] == response.headers["X-Request-ID"]


def test_get_unknown_investigation_has_structured_error_and_request_id() -> None:
    response = client.get(f"/api/v1/investigations/inv-{'0' * 32}")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "INVESTIGATION_NOT_FOUND"
    assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]


def test_invalid_investigation_id_is_rejected() -> None:
    response = client.get("/api/v1/investigations/not-an-investigation-id")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_INVESTIGATION_ID"
    assert response.json()["error"]["request_id"]


def test_missing_title_and_description_are_rejected() -> None:
    body = deepcopy(VALID_REQUEST)
    body.pop("title")
    body.pop("description")

    response = client.post("/api/v1/investigations", json=body)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
    assert response.json()["error"]["request_id"]


def test_missing_time_window_is_rejected() -> None:
    body = deepcopy(VALID_REQUEST)
    body.pop("start_time")

    response = client.post("/api/v1/investigations", json=body)

    assert response.status_code == 400
    assert response.json()["error"]["details"]


def test_reversed_time_window_is_rejected() -> None:
    body = deepcopy(VALID_REQUEST)
    body["start_time"], body["end_time"] = body["end_time"], body["start_time"]

    response = client.post("/api/v1/investigations", json=body)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


def test_time_window_over_configured_limit_is_rejected() -> None:
    body = deepcopy(VALID_REQUEST)
    body["end_time"] = "2026-12-23T12:00:00Z"

    response = client.post("/api/v1/investigations", json=body)

    assert response.status_code == 400


def test_unknown_service_and_environment_are_rejected() -> None:
    body = deepcopy(VALID_REQUEST)
    body["service"] = "unknown-service"
    unknown_service = client.post("/api/v1/investigations", json=body)
    body["service"] = "checkout"
    body["environment"] = "prod"
    unknown_environment = client.post("/api/v1/investigations", json=body)

    assert unknown_service.status_code == 400
    assert unknown_environment.status_code == 400


def test_malformed_and_oversized_identifier_lists_are_rejected() -> None:
    malformed = deepcopy(VALID_REQUEST)
    malformed["trace_ids"] = ["bad trace id"]
    oversized = deepcopy(VALID_REQUEST)
    oversized["alert_ids"] = [f"alert-{n}" for n in range(51)]

    assert client.post("/api/v1/investigations", json=malformed).status_code == 400
    assert client.post("/api/v1/investigations", json=oversized).status_code == 400


def test_duplicate_ids_are_deduplicated() -> None:
    body = deepcopy(VALID_REQUEST)
    body["trace_ids"] = ["trace-123", "trace-123"]
    parsed = InvestigationRequest.model_validate(body)

    assert parsed.trace_ids == ["trace-123"]


def test_unknown_service_error_names_the_field_without_echoing_input() -> None:
    body = deepcopy(VALID_REQUEST)
    body["service"] = "unknown-service"

    response = client.post("/api/v1/investigations", json=body)

    assert response.status_code == 400
    detail = response.json()["error"]["details"][0]
    assert detail["field"] == "service"
    assert detail["code"] == "unknown_service"
    assert "unknown-service" not in response.text


def test_openapi_documents_investigation_contract() -> None:
    schema = client.get("/openapi.json").json()

    assert "/api/v1/investigations" in schema["paths"]
    assert "/api/v1/investigations/{investigation_id}" in schema["paths"]
    assert "InvestigationRequest" in schema["components"]["schemas"]
    assert "InvestigationResponse" in schema["components"]["schemas"]


def test_naive_timestamps_are_rejected() -> None:
    body = deepcopy(VALID_REQUEST)
    body["start_time"] = "2026-12-22T12:00:00"

    response = client.post("/api/v1/investigations", json=body)

    assert response.status_code == 400


def test_validation_error_does_not_echo_input() -> None:
    body = deepcopy(VALID_REQUEST)
    body["trace_ids"] = ["secret-value-must-not-be-echoed"]
    body["service"] = "unknown-service"

    response = client.post("/api/v1/investigations", json=body)

    assert response.status_code == 400
    assert "secret-value-must-not-be-echoed" not in response.text
