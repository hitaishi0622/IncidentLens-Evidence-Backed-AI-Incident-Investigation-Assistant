from prometheus_client import Counter, Gauge, Histogram, generate_latest

REQUEST_COUNT = Counter(
    "incidentlens_http_requests_total",
    "Total HTTP requests.",
    ["method", "path", "status"],
)
REQUEST_LATENCY = Histogram(
    "incidentlens_http_request_duration_seconds",
    "HTTP request latency.",
    ["method", "path"],
)
INVESTIGATION_COUNT = Counter(
    "incidentlens_investigations_total",
    "Total investigations.",
    ["status"],
)
RETRIEVAL_LATENCY = Histogram(
    "incidentlens_retrieval_duration_seconds",
    "Hybrid retrieval latency.",
)
RETRIEVAL_RESULTS = Counter(
    "incidentlens_retrieval_results_total",
    "Retrieval result status counts.",
    ["status"],
)
CITATION_COUNT = Counter(
    "incidentlens_citations_total",
    "Returned citation counts.",
    ["valid"],
)
ABSTENTION_COUNT = Counter(
    "incidentlens_abstentions_total",
    "Investigation abstention counts.",
    ["reason"],
)
BEDROCK_REQUESTS = Counter(
    "incidentlens_bedrock_requests_total",
    "Bedrock requests.",
    ["outcome"],
)
INGESTION_FRESHNESS_SECONDS = Gauge(
    "incidentlens_ingestion_freshness_seconds",
    "Age of the newest indexed evidence.",
)
DATABASE_READY = Gauge(
    "incidentlens_database_ready",
    "Database readiness.",
)
PROVIDER_READY = Gauge(
    "incidentlens_provider_ready",
    "Synthesis provider readiness.",
)


def metrics_payload() -> tuple[bytes, str]:
    return generate_latest(), "text/plain; version=0.0.4"
