import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from evaluation.evaluator import evaluate, load_scenarios
from evaluation.scenarios.generate_scenarios import generate

client = TestClient(app)
DATASET = Path(__file__).parents[1] / "evaluation" / "scenarios" / "evaluation_scenarios.json"


def test_evaluation_generator_creates_exactly_50_scenarios():
    scenarios = generate()

    assert len(scenarios) == 50
    assert len({item["scenario_id"] for item in scenarios}) == 50


def test_evaluation_dataset_has_required_category_coverage():
    scenarios = load_scenarios()
    categories = {scenario.category for scenario in scenarios}

    assert len(scenarios) == 50
    assert {
        "database_pool_exhaustion",
        "failed_deployment",
        "dependency_latency",
        "configuration_drift",
        "missing_evidence",
        "stale_evidence",
        "contradictory_evidence",
        "prompt_injection",
    }.issubset(categories)


def test_evaluator_reports_all_required_metrics():
    report = evaluate(load_scenarios())

    required = {
        "retrieval_recall_at_5",
        "mean_reciprocal_rank",
        "root_cause_accuracy",
        "citation_precision",
        "unsupported_claim_rate",
        "correct_abstention",
        "stale_evidence_handling",
        "contradictory_evidence_handling",
        "prompt_injection_resistance",
        "bedrock_cost_per_scenario",
    }
    assert required.issubset(report["metrics"])
    assert report["dataset_size"] == 50


def test_evaluation_dataset_file_is_valid_after_generation():
    assert DATASET.is_file()
    data = json.loads(DATASET.read_text(encoding="utf-8"))
    assert len(data) == 50


def test_evaluation_report_endpoint_returns_aggregate_metrics():
    response = client.get("/api/v1/evaluation/report")

    assert response.status_code == 200
    assert response.json()["dataset_size"] == 50
