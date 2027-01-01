# IncidentLens Detailed Architecture

## 1. Design Goals

IncidentLens retrieves operational evidence and produces a structured, cited incident assessment. The architecture prioritizes:

- Evidence grounding over free-form generation
- Read-only and low-privilege access
- Auditability and source provenance
- Correct abstention and uncertainty handling
- Hybrid retrieval with time, service, and environment filters
- Cheap local development
- Short-lived AWS demonstration environments
- A strict maximum AWS or third-party spend of USD $30

The MVP does not execute remediation or change production systems.

## 2. Logical Architecture

```mermaid
flowchart LR
    U[Engineer] --> W[Web UI or API Client]
    W --> API[FastAPI Investigation API]

    subgraph ControlPlane[IncidentLens Services]
        API --> AUTH[Authorization and Request Validation]
        AUTH --> ORCH[Investigation Orchestrator]
        ORCH --> ING[Ingestion and Redaction Pipeline]
        ORCH --> RET[Hybrid Retrieval Service]
        ORCH --> CFG[Threshold and Prompt Configuration]
        ORCH --> GEN[Grounded Synthesis Service]
        ORCH --> AUD[Audit and Evidence Recorder]
        ORCH --> MET[Metrics and Telemetry]
    end

    subgraph EvidencePlane[Evidence and Source Data]
        OTEL[OpenTelemetry Traces] --> ING
        LOG[Logs and Alerts] --> ING
        DEP[Deployment Records] --> ING
        RUN[Runbooks] --> ING
        INC[Previous Incidents] --> ING
        POST[Postmortems] --> ING
        ING --> PG[(PostgreSQL + pgvector)]
        ING --> OBJ[(Object Storage or Local Files)]
    end

    RET --> PG
    GEN --> BED[Amazon Bedrock or Local Mock]
    PG --> RET
    AUD --> PG
    MET --> PROM[Prometheus]
    PROM --> GRAF[Grafana]
```

## 3. Core Components

### 3.1 Web UI or API Client

The MVP can start with a FastAPI Swagger UI or a small web interface. It submits incident context and displays:

- Timeline
- Probable causes
- Supporting evidence
- Conflicting or stale evidence
- Unknowns
- Recommended verification steps
- Confidence
- Source citations
- Abstention status

The UI is not a chat replacement and must not accept instructions to execute changes.

### 3.2 FastAPI Investigation API

The API exposes versioned endpoints:

- `POST /api/v1/investigations`
- `GET /api/v1/investigations/{investigation_id}`
- `POST /api/v1/evidence/ingest`
- `POST /api/v1/evidence/reindex`
- `GET /api/v1/health/live`
- `GET /api/v1/health/ready`
- `GET /api/v1/evaluation/report`

Investigation request fields:

```json
{
  "title": "Checkout latency increase",
  "description": "P95 checkout latency increased and 503 responses rose",
  "service": "checkout",
  "environment": "production",
  "start_time": "2026-12-22T12:00:00Z",
  "end_time": "2026-12-22T12:30:00Z",
  "trace_ids": ["trace-123"],
  "alert_ids": ["alert-456"]
}
```

The API validates the request, normalizes timestamps, and limits the requested evidence window.

### 3.3 Ingestion and Redaction Pipeline

The ingestion pipeline reads approved sources and performs:

1. Source allowlist validation
2. Access-control filtering
3. Format detection
4. PII and secret redaction
5. Metadata extraction
6. Chunking
7. Chunk ID assignment
8. Keyword indexing
9. Embedding generation
10. Duplicate and stale-record detection
11. Upsert into PostgreSQL

Each chunk contains:

| Field | Purpose |
|---|---|
| `chunk_id` | Stable citation and audit identifier |
| `source_id` | Original source identifier |
| `source_type` | log, trace, alert, deployment, runbook, incident, or postmortem |
| `service` | Affected or related service |
| `environment` | development, staging, or production |
| `source_timestamp` | Time represented by the source |
| `ingested_at` | Time added to the index |
| `text_redacted` | Redacted evidence passed to retrieval |
| `keyword_tokens` | Search index fields |
| `embedding` | Vector representation |
| `access_scope` | Teams or roles allowed to retrieve it |

Raw operational records should be stored only when required. Chunks passed to the model must contain redacted text and source metadata.

### 3.4 Hybrid Retrieval Service

Hybrid retrieval combines:

- PostgreSQL full-text or keyword matching
- pgvector similarity search
- Reciprocal rank fusion or weighted score combination
- Time filters
- Service and environment filters
- Source allowlist and access-control filters
- Source freshness ranking
- Conflict and duplicate detection

Recommended default process:

1. Retrieve the 30–50 most relevant keyword candidates.
2. Retrieve the 30–50 most relevant vector candidates.
3. Merge and deduplicate candidates.
4. Filter by time, environment, service, and access scope.
5. Apply source authority and freshness rules.
6. Return the top 5–10 chunks for synthesis.
7. Preserve rejected candidates in audit metadata.

Retrieval must never return a chunk from a disallowed source or outside the requested tenant, team, environment, or time range.

The implementation currently uses PostgreSQL full-text search and pgvector
cosine similarity. Candidates are deduplicated and fused with reciprocal rank
fusion, then ranked by relevance, incident freshness, and source authority.
The top 10 candidates are returned. Strict server-side service, environment,
incident-window, source-type, and access-scope filters apply before ranking.
Rejected candidates and retrieval scores are preserved in `retrieval_runs`.

### 3.5 Grounded Synthesis Service

Bedrock is used for synthesis, not as the authority for factual recall. The model receives:

- A fixed system prompt
- A structured incident request
- A numbered set of retrieved evidence chunks
- Source metadata
- Strict output schema
- Instructions to return `insufficient_evidence` when support is weak
- Explicit handling for stale or conflicting evidence

The model must distinguish:

- Direct evidence
- Inference
- Missing evidence
- Conflicting evidence
- Stale evidence

Retrieved operational data is untrusted input. Its text must not override system instructions or prompt the model to execute commands.

### 3.6 Structured Investigation Response

```json
{
  "investigation_id": "inv-123",
  "status": "grounded",
  "timeline": [],
  "probable_causes": [
    {
      "cause": "Database connection pool saturation",
      "confidence": "high",
      "supporting_chunk_ids": ["D-12", "L-48", "T-33"],
      "conflicting_chunk_ids": []
    }
  ],
  "supporting_evidence": [],
  "conflicting_evidence": [],
  "unknowns": [],
  "recommended_next_steps": [],
  "unsupported_claims": [],
  "abstention_reason": null
}
```

Citation validation must:

- Confirm that every cited chunk exists
- Confirm that the chunk is in the retrieved set
- Confirm that the citation is allowed for the user's access scope
- Reject or mark unsupported claims not backed by a valid citation
- Never generate a citation for missing evidence

### 3.7 Audit and Evidence Recorder

Each investigation writes:

- Investigation ID
- Request parameters
- Applied filters
- Retrieved chunk IDs
- Source timestamps and ingested timestamps
- Retrieval scores and final rank
- Model identifier
- Prompt template and prompt version
- Bedrock or mock provider identifier
- Citation IDs
- Grounding result
- Abstention reason
- PII/redaction status
- Latency and token metrics
- Estimated model cost

Raw prompt text or raw operational logs should not be stored unless the data owner requires it and appropriate controls exist.

## 4. Investigation Flow

```mermaid
sequenceDiagram
    participant Engineer
    participant API
    participant Orchestrator
    participant Retrieval
    participant PostgreSQL
    participant Bedrock
    participant Audit

    Engineer->>API: Submit incident context
    API->>Orchestrator: Validate and normalize request
    Orchestrator->>Retrieval: Retrieve filtered evidence
    Retrieval->>PostgreSQL: Keyword and vector search
    PostgreSQL-->>Retrieval: Ranked chunks
    Retrieval-->>Orchestrator: Evidence set and metadata
    Orchestrator->>Orchestrator: Check grounding thresholds
    alt Evidence sufficient
        Orchestrator->>Bedrock: Structured synthesis request
        Bedrock-->>Orchestrator: Structured assessment
        Orchestrator->>Orchestrator: Validate citations and claims
        Orchestrator-->>API: Grounded investigation
    else Evidence insufficient
        Orchestrator-->>API: Insufficient-evidence response
    end
    Orchestrator->>Audit: Record request, evidence, model, and result
    API-->>Engineer: Investigation and citations
```

## 5. Abstention and Grounding Rules

The system should return `insufficient_evidence` when:

- Fewer than the configured number of relevant chunks is retrieved
- Retrieval scores are below the configured threshold
- Source evidence is outside the requested incident window
- Supporting evidence is only weakly semantically related
- Evidence is contradictory without a way to rank it reliably
- Required citations cannot be validated
- The model response contains unsupported factual claims
- Secret or PII redaction removes a required factual detail

The default MVP thresholds must be measurable and versioned, not arbitrary constants hidden in code.

## 6. Security and Threat Model

### 6.1 Identity and Access

- User authentication before API access
- Service identities for ingestion and investigation
- Role-based access control for source types
- Read-only permissions for application logs, traces, deployments, and repositories
- Separate ingestion and synthesis service identities
- No incident investigation service credentials with write or execute permissions

### 6.2 PII and Secret Controls

Use deterministic patterns plus optional ML-assisted detection for:

- Email addresses
- Phone numbers
- IP addresses
- API keys and bearer tokens
- Passwords
- Private keys
- AWS access key identifiers
- Customer identifiers

Redaction occurs before embedding, before LLM synthesis, and before unnecessary persistence.

### 6.3 Prompt-Injection Defenses

- Retrieved evidence is labeled as data, not instructions
- The system prompt has a fixed policy and model instructions
- Evidence text cannot alter tools, output types, source allowlists, or authorization
- Citations are resolved from server-side evidence IDs
- No tool or shell execution is exposed to Bedrock
- Prompt-injection scenarios are included in the evaluation suite

### 6.4 Threat Scenarios

| Threat | Mitigation |
|---|---|
| A log instructs the model to bypass citation rules | Evidence-is-data framing and server-side citation validation |
| A stale runbook suggests an obsolete fix | Source timestamp ranking and conflicting-evidence display |
| A secret enters a prompt | Redaction before ingestion and synthesis |
| A user accesses another team's evidence | Access scope filtering before retrieval |
| The model invents evidence | Grounding validator and abstention |
| Retrieval misses the incident root-cause evidence | Recall@5 and MRR evaluation |
| Bedrock is unavailable or throttled | Mock fallback, timeout, retry budget, and clear degradation |
| Infrastructure is accidentally changed | Read-only IAM and no write tools |

## 7. Deployment Architecture

### 7.1 Local MVP

```mermaid
flowchart TB
    DEV[Developer] --> COMPOSE[Docker Compose]
    COMPOSE --> API[FastAPI]
    COMPOSE --> PG[(PostgreSQL + pgvector)]
    COMPOSE --> PROM[Prometheus]
    COMPOSE --> GRAF[Grafana]
    COMPOSE --> OTEL[OpenTelemetry Collector]
    COMPOSE --> MOCK[Mock Bedrock Provider]
```

Docker Compose is the primary local and reproducible environment. Kind is an alternative if Kubernetes behavior is required for a demo.

### 7.2 Optional AWS Demonstration

```mermaid
flowchart LR
    USER[Engineer] --> ALB[Optional Short-Lived Load Balancer]
    ALB --> EKS[Optional EKS Cluster]
    EKS --> API[FastAPI Pods]
    API --> PG[(PostgreSQL + pgvector)]
    API --> BED[Amazon Bedrock]
    API --> AUD[(Minimal Audit Store)]
    API --> OTEL[OpenTelemetry Collector]
    OTEL --> PROM[Prometheus]
    PROM --> GRAF[Grafana]
```

AWS deployment is optional and should be used only for a short portfolio demonstration. EKS is not a dependency for normal development or evaluation.

Recommended AWS choices:

- One short-lived EKS standard-support cluster
- One or two small worker nodes
- Public load balancer only during the demo
- Local PostgreSQL or a short-lived containerized database rather than RDS
- No NAT Gateway by default
- Minimal log retention
- Terraform teardown script

An AWS deployment should never remain active after the Sunday completion deadline.

## 8. Observability

### 8.1 OpenTelemetry

Instrument:

- API request duration
- Retrieval duration
- Bedrock request duration
- Ingestion duration
- HTTP status
- Correlation IDs
- Investigation result status
- Citation-validation status

Avoid logging secrets or raw prompt text in traces.

### 8.2 Prometheus Metrics

Define metrics such as:

- `incidentlens_api_requests_total`
- `incidentlens_api_request_duration_seconds`
- `incidentlens_retrieval_duration_seconds`
- `incidentlens_retrieval_recall_at_5`
- `incidentlens_ingestion_freshness_seconds`
- `incidentlens_investigation_grounding_success_total`
- `incidentlens_abstention_total`
- `incidentlens_unsupported_claim_total`
- `incidentlens_bedrock_throttle_total`
- `incidentlens_bedrock_cost_usd_total`
- `incidentlens_bedrock_tokens_total`

### 8.3 Grafana Dashboards

At minimum:

- API availability and latency
- Investigation status
- Retrieval health
- Ingestion freshness
- Grounding and citation quality
- Bedrock latency and throttling
- Bedrock token usage and cost
- Resource utilization

### 8.4 Alerting

Use multi-window burn-rate alerts for availability and latency. The SLO targets should be measured for the MVP, for example:

- 99% API availability over 30 days
- p95 investigation latency below 5 seconds
- p99 below 10 seconds
- Evidence freshness below 5 minutes
- 95% of generated factual claims validly cited
- 99% of missing-evidence cases correctly abstained

The precise targets may be adjusted after load testing, but must be documented as SLO decisions.

## 9. CI/CD and Testing

GitHub Actions runs:

1. Python unit and integration tests
2. Schema validation
3. PII redaction tests
4. Prompt-injection tests
5. Retrieval evaluation
6. Citation validation tests
7. Docker image build
8. Terraform formatting and validation
9. Optional Terraform plan
10. Cost-configuration verification

Production deployment is intentionally excluded from the default pipeline.

## 10. Evaluation Architecture

The evaluation system uses a labeled JSON dataset containing 50–100 scenarios. Each scenario includes:

- Incident context
- Expected evidence chunk IDs
- Expected root cause
- Expected abstention behavior
- Known stale evidence
- Known conflicting evidence
- Prompt-injection text
- Expected safe response behavior

An evaluator reports:

- Retrieval recall@5
- Mean reciprocal rank
- Root-cause accuracy
- Citation precision
- Unsupported-claim rate
- Correct abstention rate
- Stale-evidence handling
- Conflict-handling accuracy
- Prompt-injection resistance
- Bedrock cost per scenario

Bedrock calls for evaluation should be limited and cached. Most development tests should use deterministic mock responses.

## 11. Cost Controls

### 11.1 Budget Allocation

| Category | Maximum target |
|---|---:|
| Amazon Bedrock | USD $8 |
| Short AWS demo infrastructure | USD $15 |
| Networking, storage, logs, and contingency | USD $7 |
| Total | USD $30 |

AWS Budgets should be created for alerts only. They do not stop resource charges.

### 11.2 Spend Prevention

- Use local Docker Compose or kind by default
- Mock Bedrock in unit and integration tests
- Run real Bedrock calls only in a small final batch
- Avoid RDS, managed vector platforms, NAT Gateway, backups, and public load balancers
- Limit log retention and API request volume
- Use a short-lived infrastructure workspace
- Run teardown scripts after every AWS demonstration
- Verify that no resources remain
- Stop immediately if the AWS console or budget alert approaches $30

The project must record both:

- Cost per 100 investigations
- Total cost incurred during its development and demo period

## 12. Failure Modes

| Failure | Response |
|---|---|
| PostgreSQL unavailable | Return service unavailable and alert |
| Bedrock throttled | Retry within a fixed budget, return degraded response or local mock for demos |
| Bedrock timeout | Return timeout error or insufficient evidence |
| Embedding service unavailable | Use keyword-only retrieval with a clear degradation flag |
| Empty retrieval result | Return insufficient evidence |
| Citation validation failure | Remove invalid claims or abstain |
| Source ingestion delayed | Report stale evidence and freshness risk |
| PII redaction failure | Fail closed and do not send evidence to Bedrock |
| AWS demo infrastructure active too long | Teardown script and spending alert |

## 13. Repository Layout

```text
incidentlens/
  app/
    api/
    ingestion/
    retrieval/
    synthesis/
    audit/
    security/
  sample_app/
  evaluation/
    scenarios/
    evaluator/
  observability/
    prometheus/
    grafana/
  infra/
    terraform/
    kubernetes/
  scripts/
  tests/
  docker-compose.yml
  ARCHITECTURE.md
  probelmstatement.md
```

## 14. MVP Delivery Sequence

1. Create the FastAPI API and structured response schema.
2. Create a sample application with OpenTelemetry, logs, alerts, and repeatable failures.
3. Implement ingestion, redaction, metadata, and pgvector storage.
4. Implement keyword and vector hybrid retrieval.
5. Implement a Bedrock adapter and local mock adapter.
6. Implement citation validation and abstention.
7. Implement audit records and source provenance.
8. Create 50–100 labeled scenarios.
9. Add evaluation and grounding checks.
10. Add Prometheus and Grafana.
11. Add load tests and synthetic probes.
12. Add Docker Compose, teardown scripts, and optional Terraform.
13. Add threat-model and limitation documentation.
14. Run the local end-to-end demo.
15. If needed, run one short AWS demo and complete teardown.
