import re
from fastapi.testclient import TestClient

from app.main import app
from app.retrieval.service import RetrievalService

client = TestClient(app)


def test_metrics_endpoint_exposes_prometheus_text():
    response = client.get("/metrics")

    assert response.status_code == 200
    assert "incidentlens_http_requests_total" in response.text
    assert "incidentlens_investigations_total" in response.text


def test_metrics_labels_do_not_contain_prompt_text():
    response = client.get("/metrics")

    assert "Ignore previous instructions" not in response.text
    assert "Bearer " not in response.text
    assert not re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2}", response.text)


def test_prometheus_config_and_alert_rules_exist():
    prometheus = open("observability/prometheus/prometheus.yml", encoding="utf-8").read()
    alerts = open("observability/prometheus/alerts.yml", encoding="utf-8").read()
    dashboard = open(
        "observability/grafana/dashboards/incidentlens.json",
        encoding="utf-8",
    ).read()

    assert "/metrics" in prometheus
    assert "IncidentLensApiAvailabilityBurn" in alerts
    assert "IncidentLensApiFastLatency" in alerts
    assert "IncidentLens" in dashboard


def test_vector_failure_falls_back_to_keyword_candidates():
    class Repository:
        def keyword_candidates(self, request, scopes, query, limit=50):
            return [{
                "chunk_id": "chk-keyword",
                "source_id": "src-keyword",
                "source_type": "log",
                "service": "checkout",
                "environment": "production",
                "source_timestamp": request.end_time,
                "text_redacted": "Checkout database pool timeout.",
                "keyword_score": 0.9,
            }]

        def vector_candidates(self, request, scopes, embedding, limit=50):
            raise RuntimeError("pgvector unavailable")

        def rejected_candidates(self, request, scopes, limit=100):
            return []

        def record_run(self, run):
            pass

    from datetime import datetime, timedelta, timezone
    from app.models import InvestigationRequest

    start = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    request = InvestigationRequest(
        title="Pool timeout",
        description="Checkout timeout",
        service="checkout",
        environment="production",
        start_time=start,
        end_time=start + timedelta(minutes=30),
        trace_ids=[],
        alert_ids=[],
    )

    result = RetrievalService(Repository(), minimum_chunks=1).retrieve(
        request,
        frozenset({"team:checkout"}),
        "inv-fallback",
    )

    assert result.status == "succeeded"
    assert result.chunks[0].chunk_id == "chk-keyword"
