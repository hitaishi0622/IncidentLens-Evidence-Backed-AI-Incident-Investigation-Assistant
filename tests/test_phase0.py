import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app import db
from app.main import app
from app.synthesis.provider import MockBedrockProvider

client = TestClient(app)


def test_liveness_returns_alive() -> None:
    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "alive"}


def test_mock_provider_requires_no_credentials() -> None:
    provider = MockBedrockProvider()

    assert provider.is_available() is True
    assert '"status":"insufficient_evidence"' in provider.generate("test")


def test_ready_endpoint_reports_database_and_provider(monkeypatch) -> None:
    monkeypatch.setattr("app.main.check_database", lambda: True)

    response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "database": "ready",
        "provider": "ready",
    }


def test_ready_endpoint_is_not_ready_when_database_is_unavailable(monkeypatch) -> None:
    monkeypatch.setattr("app.main.check_database", lambda: False)

    response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json()["status"] == "not_ready"
    assert response.json()["database"] == "not_ready"


def test_secret_template_contains_no_real_secret() -> None:
    template = open(".env.example", encoding="utf-8").read()

    assert "incidentlens" in template
    assert "AKIA" not in template
    assert "Bearer " not in template


def test_database_readiness_logs_sqlalchemy_failure_and_disposes_engine(
    monkeypatch, caplog
) -> None:
    class FailingEngine:
        disposed = False

        def connect(self):
            raise OperationalError("SELECT 1", {}, RuntimeError("unavailable"))

        def dispose(self) -> None:
            self.disposed = True

    engine = FailingEngine()
    monkeypatch.setattr(db, "create_db_engine", lambda: engine)

    with caplog.at_level(logging.WARNING, logger="app.db"):
        assert db.check_database() is False

    assert engine.disposed is True
    assert "OperationalError" in caplog.text


def test_database_readiness_does_not_hide_unexpected_errors(monkeypatch) -> None:
    class FailingEngine:
        def dispose(self) -> None:
            pass

        def connect(self):
            raise RuntimeError("unexpected failure")

    monkeypatch.setattr(db, "create_db_engine", FailingEngine)

    with pytest.raises(RuntimeError, match="unexpected failure"):
        db.check_database()
