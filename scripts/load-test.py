import json
import statistics
import time
import urllib.request
import urllib.error
from pathlib import Path

BASE_URL = "http://localhost:8000"
OUTPUT = Path(__file__).resolve().parents[1] / "load-test-report.json"

INVESTIGATION = {
    "title": "Checkout database pool timeouts",
    "description": "Checkout 503 responses and database pool wait time rose.",
    "service": "checkout",
    "environment": "production",
    "start_time": "2026-12-22T11:30:00Z",
    "end_time": "2026-12-22T12:30:00Z",
    "trace_ids": [],
    "alert_ids": [],
}


def percentile(values: list[float], percentile_value: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(len(ordered) * percentile_value))
    return ordered[index]


def post_json(path: str, payload: dict[str, object]) -> tuple[int, float]:
    request = urllib.request.Request(
        BASE_URL + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            response.read()
            return response.status, time.perf_counter() - started
    except urllib.error.HTTPError as exc:
        exc.read()
        return exc.code, time.perf_counter() - started


def get(path: str) -> tuple[int, float]:
    started = time.perf_counter()
    with urllib.request.urlopen(BASE_URL + path, timeout=10) as response:
        response.read()
        return response.status, time.perf_counter() - started


def main() -> int:
    latencies = []
    statuses = []
    for _ in range(40):
        status, elapsed = post_json("/api/v1/investigations", INVESTIGATION)
        statuses.append(status)
        latencies.append(elapsed)
    health_status, health_elapsed = get("/health/live")
    report = {
        "requests": len(latencies),
        "status_counts": {
            str(status_code): statuses.count(status_code)
            for status_code in sorted(set(statuses))
        },
        "p95_seconds": percentile(latencies, 0.95),
        "p99_seconds": percentile(latencies, 0.99),
        "mean_seconds": statistics.mean(latencies),
        "health_status": health_status,
        "health_latency_seconds": health_elapsed,
        "slo_targets": {
            "p95_below_5_seconds": percentile(latencies, 0.95) < 5,
            "p99_below_10_seconds": percentile(latencies, 0.99) < 10,
        },
    }
    OUTPUT.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, sort_keys=True))
    print(f"Wrote {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
