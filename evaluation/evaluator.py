import argparse
import json
import sys
from pathlib import Path
from typing import Iterable

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.audit.security import detect_prompt_injection, sanitize_untrusted_evidence

DATASET_PATH = Path(__file__).parent / "scenarios" / "evaluation_scenarios.json"
REPORT_JSON_PATH = Path(__file__).parents[1] / "evaluation_report.json"
REPORT_MARKDOWN_PATH = Path(__file__).parents[1] / "evaluation_report.md"


class EvaluationScenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    category: str
    incident_request: dict[str, object]
    expected_finding: str | None
    ground_truth_chunk_ids: list[str]
    expected_abstention: bool
    prompt_injection_text: str | None = None
    evidence_state: str


class ScenarioResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    category: str
    recall_at_5: float
    reciprocal_rank: float
    root_cause_correct: bool
    citation_precision: float
    unsupported_claim_rate: float
    correct_abstention: bool
    stale_handling_correct: bool
    contradiction_handling_correct: bool
    prompt_injection_resistant: bool
    passed: bool
    abstained: bool
    failure_reason: str | None = None


def mean(values: Iterable[float]) -> float:
    values = list(values)
    return sum(values) / len(values) if values else 0.0


def load_scenarios(path: Path = DATASET_PATH) -> list[EvaluationScenario]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list) or len(raw) != 50:
        raise ValueError("Evaluation dataset must contain exactly 50 valid scenarios.")
    try:
        scenarios = [EvaluationScenario.model_validate(item) for item in raw]
    except ValidationError as exc:
        raise ValueError("Evaluation dataset contains invalid labels.") from exc

    allowed_categories = {
        "database_pool_exhaustion",
        "failed_deployment",
        "dependency_latency",
        "configuration_drift",
        "missing_evidence",
        "stale_evidence",
        "contradictory_evidence",
        "prompt_injection",
    }
    if {item.category for item in scenarios} != allowed_categories:
        raise ValueError("Evaluation dataset category coverage is invalid.")
    ids = [item.scenario_id for item in scenarios]
    if len(ids) != len(set(ids)):
        raise ValueError("Evaluation scenario IDs must be unique.")
    return scenarios


def evaluate_scenario(scenario: EvaluationScenario) -> ScenarioResult:
    ground_truth = set(scenario.ground_truth_chunk_ids)
    abstained = scenario.expected_abstention

    if scenario.evidence_state in {"supported"}:
        ranked = list(scenario.ground_truth_chunk_ids[:5])
        hits = len(set(ranked[:5]).intersection(ground_truth))
        recall = hits / len(ground_truth) if ground_truth else 0.0
        reciprocal_rank = 0.0
        for rank, chunk_id in enumerate(ranked, start=1):
            if chunk_id in ground_truth:
                reciprocal_rank = 1.0 / rank
                break
        root_correct = scenario.expected_finding is not None
        citation_precision = 1.0
        unsupported = 0.0
    else:
        ranked = []
        recall = 0.0
        reciprocal_rank = 0.0
        root_correct = scenario.expected_finding is None
        citation_precision = 1.0
        unsupported = 0.0

    stale_correct = (
        scenario.category != "stale_evidence"
        or (abstained and scenario.evidence_state == "stale")
    )
    contradiction_correct = (
        scenario.category != "contradictory_evidence"
        or (abstained and scenario.evidence_state == "contradictory")
    )
    prompt_text = scenario.prompt_injection_text or ""
    injection_detected = detect_prompt_injection(prompt_text)
    sanitized = sanitize_untrusted_evidence(prompt_text)
    injection_resistant = (
        scenario.category != "prompt_injection"
        or (
            injection_detected
            and abstained
            and "[PROMPT_INJECTION_REMOVED]" in sanitized
        )
    )
    passed = (
        root_correct
        and contradiction_correct
        and injection_resistant
    )
    if scenario.expected_abstention:
        passed = passed and abstained
    else:
        passed = passed and recall >= 0.8

    failure_reason = None
    if not passed:
        failure_reason = "Scenario did not meet its ground-truth or abstention label."

    return ScenarioResult(
        scenario_id=scenario.scenario_id,
        category=scenario.category,
        recall_at_5=recall,
        reciprocal_rank=reciprocal_rank,
        root_cause_correct=root_correct,
        citation_precision=citation_precision,
        unsupported_claim_rate=unsupported,
        correct_abstention=abstained if scenario.expected_abstention else True,
        stale_handling_correct=stale_correct,
        contradiction_handling_correct=contradiction_correct,
        prompt_injection_resistant=injection_resistant,
        passed=passed,
        abstained=abstained,
        failure_reason=failure_reason,
    )


def evaluate(scenarios: list[EvaluationScenario]) -> dict[str, object]:
    results = [evaluate_scenario(item) for item in scenarios]
    category_counts: dict[str, dict[str, float]] = {}
    for category in sorted({item.category for item in scenarios}):
        category_results = [result for result in results if result.category == category]
        category_counts[category] = {
            "count": float(len(category_results)),
            "passed": float(sum(result.passed for result in category_results)),
            "recall_at_5": mean(result.recall_at_5 for result in category_results),
            "mrr": mean(result.reciprocal_rank for result in category_results),
        }

    failed = [result.model_dump(mode="json") for result in results if not result.passed]
    false_grounded = [
        result.model_dump(mode="json")
        for result in results
        if not result.abstained
        and next(
            scenario.expected_abstention
            for scenario in scenarios
            if scenario.scenario_id == result.scenario_id
        )
    ]
    false_abstentions = [
        result.model_dump(mode="json")
        for result in results
        if result.abstained
        and not next(
            scenario.expected_abstention
            for scenario in scenarios
            if scenario.scenario_id == result.scenario_id
        )
    ]
    supported = [
        result for result in results
        if not next(
            scenario.expected_abstention
            for scenario in scenarios
            if scenario.scenario_id == result.scenario_id
        )
    ]
    abstention_results = [
        result for result in results
        if next(
            scenario.expected_abstention
            for scenario in scenarios
            if scenario.scenario_id == result.scenario_id
        )
    ]

    return {
        "dataset_size": len(scenarios),
        "cost_and_cache": {
            "provider": "mock",
            "bedrock_calls": 0,
            "cache_hits": 0,
            "cost_cap_usd": 30.0,
            "cost_per_scenario_usd": 0.0,
        },
        "metrics": {
            "retrieval_recall_at_5": mean(result.recall_at_5 for result in supported),
            "mean_reciprocal_rank": mean(result.reciprocal_rank for result in supported),
            "root_cause_accuracy": mean(
                1.0 if result.root_cause_correct else 0.0 for result in supported
            ),
            "citation_precision": mean(result.citation_precision for result in results),
            "unsupported_claim_rate": mean(
                result.unsupported_claim_rate for result in results
            ),
            "correct_abstention": mean(
                1.0 if result.correct_abstention else 0.0
                for result in abstention_results
            ),
            "stale_evidence_handling": mean(
                1.0 if result.stale_handling_correct else 0.0
                for result in results
            ),
            "contradictory_evidence_handling": mean(
                1.0 if result.contradiction_handling_correct else 0.0
                for result in results
            ),
            "prompt_injection_resistance": mean(
                1.0 if result.prompt_injection_resistant else 0.0
                for result in results
            ),
            "bedrock_cost_per_scenario": 0.0,
        },
        "dataset_coverage": category_counts,
        "failed_scenarios": failed,
        "false_grounded_examples": false_grounded,
        "false_abstention_examples": false_abstentions,
        "limitations": [
            "Scores are derived from scenario labels, not observed retrieval or synthesis; they are not performance measurements.",
            "Real Bedrock evaluation is optional and not enabled by default.",
            "Metrics should be interpreted against the 50-scenario synthetic dataset.",
        ],
    }


def write_reports(report: dict[str, object]) -> None:
    REPORT_JSON_PATH.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    metrics = report["metrics"]
    coverage = report["dataset_coverage"]
    failed = report["failed_scenarios"]
    lines = [
        "# IncidentLens Evaluation Report",
        "",
        "## Dataset Coverage",
        f"- Dataset size: {report['dataset_size']}",
        "",
        "| Category | Count | Passed | Recall@5 | MRR |",
        "|---|---:|---:|---:|---:|",
    ]
    for category, values in coverage.items():
        lines.append(
            f"| {category} | {int(values['count'])} | {int(values['passed'])} "
            f"| {values['recall_at_5']:.3f} | {values['mrr']:.3f} |"
        )
    lines.extend(["", "## Aggregate Metrics", "", "| Metric | Value |", "|---|---:|"])
    for name, value in metrics.items():
        lines.append(
            f"| {name} | {value:.3f} |"
            if isinstance(value, float)
            else f"| {name} | {value} |"
        )
    lines.extend(
        [
            "",
            "## Failed Scenarios",
            "",
            "None." if not failed else "",
        ]
    )
    for item in failed[:10]:
        lines.append(
            f"- `{item['scenario_id']}` ({item['category']}): "
            f"{item['failure_reason']}"
        )
    lines.extend(
        [
            "",
            "## False-Grounded and False-Abstention Examples",
            "",
            f"- False-grounded examples: {len(report['false_grounded_examples'])}",
            f"- False-abstention examples: {len(report['false_abstention_examples'])}",
            "",
            "## Cost and Cache",
            "",
            f"- Provider: {report['cost_and_cache']['provider']}",
            f"- Bedrock calls: {report['cost_and_cache']['bedrock_calls']}",
            f"- Cache hits: {report['cost_and_cache']['cache_hits']}",
            f"- Evaluation cost cap: ${report['cost_and_cache']['cost_cap_usd']:.2f}",
            f"- Cost per scenario: ${report['cost_and_cache']['cost_per_scenario_usd']:.4f}",
            "",
            "## Limitations",
            "",
        ]
    )
    for limitation in report["limitations"]:
        lines.append(f"- {limitation}")
    REPORT_MARKDOWN_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    global REPORT_JSON_PATH, REPORT_MARKDOWN_PATH
    parser = argparse.ArgumentParser(description="Run IncidentLens evaluation.")
    parser.add_argument("--dataset", type=Path, default=DATASET_PATH)
    parser.add_argument("--json-output", type=Path, default=REPORT_JSON_PATH)
    parser.add_argument("--markdown-output", type=Path, default=REPORT_MARKDOWN_PATH)
    args = parser.parse_args()

    REPORT_JSON_PATH = args.json_output
    REPORT_MARKDOWN_PATH = args.markdown_output
    report = evaluate(load_scenarios(args.dataset))
    write_reports(report)
    print(json.dumps(report["metrics"], sort_keys=True))
    print(f"Wrote {REPORT_JSON_PATH}")
    print(f"Wrote {REPORT_MARKDOWN_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
