# IncidentLens

IncidentLens is an evidence-backed incident investigation MVP. Phases 0–3 provide
a reproducible local baseline, validated versioned API contracts, repeatable
synthetic incident scenarios, redacted and access-scoped evidence ingestion,
PostgreSQL/pgvector indexing, mock synthesis, cost controls, and CI.
Phase 4 adds strict hybrid keyword and vector retrieval with reciprocal-rank
fusion, incident-filter enforcement, freshness and source-authority ranking,
filtered-candidate audit data, and retrieval-run persistence.
Phase 5 adds strict synthesis JSON validation, mock and Bedrock provider adapters,
retrieved-chunk citation validation, stale-evidence rejection, unsupported-claim
abstention, and explicit contradictory-evidence handling.

## Prerequisites

- Docker with Docker Compose
- Python 3.12 (for local tests outside Docker)

Docker is not required to run the Python unit tests, but Docker is the supported
local startup path.

## Local startup

1. Copy the environment template:
   ```powershell
   Copy-Item .env.example .env
   ```
2. Start the stack:
   ```powershell
   docker compose up --build
   ```
3. Confirm liveness:
   ```powershell
   Invoke-RestMethod http://localhost:8000/health/live
   ```
4. Confirm readiness:
   ```powershell
   Invoke-RestMethod http://localhost:8000/health/ready
   ```
5. Open API documentation at `http://localhost:8000/docs`.
6. Open Prometheus at `http://localhost:9090` and Grafana at `http://localhost:3000`
   (local credentials are `admin` / `admin`).
7. Open the sample checkout application at `http://localhost:8001/docs`.

Stop and remove the local containers and named volumes:

```powershell
docker compose down -v
```

Restart and verify again with:

```powershell
docker compose up --build -d
Invoke-RestMethod http://localhost:8000/health/live
Invoke-RestMethod http://localhost:8000/health/ready
```

## Local Python tests

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[test]"
pytest
```

When Docker Desktop is running, the PostgreSQL integration tests automatically
start and stop the Compose `postgres` service. Run them directly with:

```powershell
python -m pytest tests\test_ingestion_postgres.py -q
```

Set `INTEGRATION_DATABASE_URL` only when testing against an existing PostgreSQL
database. The database must already include the `vector` extension and the test
user must be able to create schemas. Each test creates and removes its own
uniquely named schema; use a dedicated test database, not production.
The Compose PostgreSQL host port is `55432` to avoid conflicts with a local
PostgreSQL service on port `5432`.

The mock provider works without AWS credentials or a live Bedrock endpoint.
The API accepts W3C `traceparent`, sets the request ID on its server span, and
returns `X-Request-ID`, `X-Trace-ID`, and the continued `traceparent` headers.

The GitHub Actions workflow runs the test suite and brings up the local Compose
stack to verify API/database/sample-app readiness, pgvector initialization, and
stop/restart behavior. It also runs PostgreSQL-backed ingestion and reindex tests.
Terraform format and configuration validation run in CI without applying AWS
resources. The optional budget configuration and teardown process are documented
in `docs/AWS_SPEND_GUARDRAILS.md`; actual spending is tracked in
`docs/COST_LEDGER.md`. No AWS demo or teardown has been verified by the local
workflow.

Optional kind and EKS-oriented demo manifests are documented in
`infra/kubernetes/README.md`. They are not production-ready or authenticated;
the EKS overlay requires an externally supplied database and image. The
read-only AWS inventory policy and real-plan prerequisites are documented in
`docs/AWS_SPEND_GUARDRAILS.md`. Mocked Terraform tests do not verify AWS
resources or teardown.

## Evaluation

Generate 50 labeled scenarios and run the deterministic mock evaluator:

```powershell
python -m evaluation.scenarios.generate_scenarios
python -m evaluation.evaluator
```

This creates `evaluation_report.json` and `evaluation_report.md`. The API also
exposes `GET /api/v1/evaluation/report`.
**Limitation:** the current evaluator derives outcomes from its labels rather than
running retrieval and synthesis. Its scores are not measured system performance;
the CI evaluation step only checks that the tooling runs.

## Observability and load testing

The Compose stack provides Prometheus on port `9090` and Grafana on port `3000`.
Prometheus scrapes `GET /metrics`; Grafana is provisioned with the IncidentLens
dashboard and Prometheus datasource.

Run the synthetic readiness probe and local load test:

```powershell
docker compose up --build -d
python scripts/synthetic-readiness.py
python scripts/load-test.py
docker compose down -v
```

## Synthetic incident scenarios

The sample app is served on port `8001`. It provides:

- `GET /health` — sample-app liveness
- `GET /checkout` — healthy synthetic checkout request
- `GET /checkout?scenario={scenario_id}` — inject a repeatable scenario
- `GET /scenarios` — list scenarios
- `GET /scenarios/{scenario_id}/evidence` — retrieve the scenario's evidence bundle
- `GET /telemetry/traces?scenario_id={scenario_id}` — inspect recorded OpenTelemetry spans
- `POST /scenarios/{scenario_id}/reset` — clear that scenario's in-memory trace state

Scenario IDs:

- `database_pool_exhaustion` — saturates a one-connection local SQLite pool; it does not use or alter production data.
- `failed_deployment`
- `dependency_latency`
- `configuration_drift`

Each scenario ships seven synthetic evidence records: logs, traces, alerts,
deployment metadata, runbooks, previous incidents, and postmortems. Records have
stable source IDs, UTC source and ingestion timestamps, service/environment,
access-scope, content, and an explicit synthetic-data marker.

Regenerate the deterministic fixture JSON files:

```powershell
python scripts/reset-demo-data.py
```

The scenario reset endpoint clears its runtime trace state. Fixture data is
immutable and the generator recreates the same files on every run. The sample app
does not connect to AWS or emit external telemetry.

## Environment and secrets

- Never commit `.env` or credentials.
- `.env.example` contains only local placeholders.
- The Compose database password is development-only. Use a secret manager before
  any real AWS deployment.
- No AWS resources are required for local startup or tests.
- AWS resource-region defaults use `eu-north-1`. An existing `AWS_REGION` in
  your environment or `.env` can override the application and Compose defaults;
  Terraform uses its separate `aws_region` variable.

## API endpoints

- `POST /api/v1/investigations` — validate and create an investigation
- `GET /api/v1/investigations/{investigation_id}` — retrieve its current result
- `POST /api/v1/evidence/ingest` — ingest selected allowlisted fixture scenarios
- `POST /api/v1/evidence/reindex` — idempotently reindex all fixture scenarios
- `POST /api/v1/retrieval/search` — run hybrid evidence retrieval for an investigation request
- `GET /api/v1/audit/investigations/{investigation_id}` — read an audit record; requires auditor or admin RBAC
- `GET /api/v1/health/live` — versioned liveness check
- `GET /api/v1/health/ready` — versioned dependency readiness check
- `GET /docs` — OpenAPI documentation

Ingestion accepts scenario IDs, never caller-supplied paths. It is disabled unless
`APP_ENV=local`; its trusted indexing scopes come from the server-side
`INGESTION_ACCESS_SCOPES` setting, not request data. Only redacted chunks,
metadata, and deterministic 64-dimensional mock embeddings are persisted. The
database maintains full-text search tokens and pgvector embeddings. Reindexing
replaces chunks by stable source IDs; `source_timestamp` and chunk IDs remain
stable, while `ingested_at` records the latest indexing time.

The local CLI can index fixtures or clear the evidence index (run from the API
container):

```powershell
docker compose exec api python -m app.ingestion.cli ingest database_pool_exhaustion
docker compose exec api python -m app.ingestion.cli reindex
docker compose exec api python -m app.ingestion.cli reset
```

`reset` clears sources and chunks but retains ingestion-run audit records.
Phase 1 investigation results remain in process memory, and investigations still
return `insufficient_evidence` until retrieval and grounded synthesis are
implemented. Configure `SUPPORTED_SERVICES` as a comma-separated allowlist and
`MAX_INVESTIGATION_WINDOW_HOURS` to set the incident-window bound.

- `GET /health/live` — process liveness
- `GET /health/ready` — database and provider readiness

