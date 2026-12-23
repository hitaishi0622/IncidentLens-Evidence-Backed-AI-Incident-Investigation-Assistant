# IncidentLens: Phasewise Implementation Plan

## 1. Delivery Objective

Deliver a complete, reproducible local MVP by Sunday, with optional short-lived AWS infrastructure. The highest-priority outcome is a read-only, cited, and auditable investigation workflow that can detect insufficient evidence rather than fabricate a conclusion.

The implementation should follow this priority order:

1. End-to-end investigation with citations
2. Local Docker reproducibility
3. Security and grounding tests
4. Evaluation dataset and report
5. Observability and load testing
6. Optional AWS/EKS demonstration
7. Portfolio artifacts

## 2. Recommended Repository Structure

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
  IMPLEMENTATION_PLAN.md
```

## 3. Phase 0: Project Setup and Cost Guardrails

**Goal:** Establish a reproducible baseline before implementing features.

### Tasks

- Create the repository and Python environment.
- Add FastAPI, PostgreSQL/pgvector, SQLAlchemy or SQLModel, and test dependencies.
- Create Docker Compose services for the API, PostgreSQL/pgvector, Prometheus, and Grafana.
- Add environment templates and secret handling.
- Add a Bedrock adapter interface with a local mock implementation.
- Configure AWS Cost Budget or usage alerts at $5, $10, $15, $20, $25, and $30.
- Add a spending checklist and AWS teardown script.
- Set log, Docker, and evaluation data retention limits.

### Deliverables

- Running FastAPI health endpoints
- Local database startup
- Mock Bedrock provider
- Docker Compose startup instructions
- AWS budget documentation
- Initial CI workflow

### Exit Criteria

- `docker compose up` starts the local stack.
- `/health/live` and `/health/ready` return successful responses.
- No AWS resources are required for local development.
- All secrets are supplied through environment variables or a local secret file.

## 4. Phase 1: Domain Model and Investigation API

**Goal:** Establish stable request and response contracts.

### Tasks

- Define Pydantic models for:
  - Investigation request
  - Timeline entry
  - Probable cause
  - Evidence citation
  - Unknown
  - Recommended next step
  - Abstention result
- Implement:
  - `POST /api/v1/investigations`
  - `GET /api/v1/investigations/{investigation_id}`
  - `GET /api/v1/health/live`
  - `GET /api/v1/health/ready`
- Validate service, environment, incident window, trace IDs, and alert IDs.
- Normalize and bound timestamps.
- Define source, chunk, and citation identifiers.
- Add structured error responses.
- Add request IDs and OpenTelemetry correlation IDs.

### Example Core Response

```json
{
  "investigation_id": "inv-123",
  "status": "grounded",
  "timeline": [],
  "probable_causes": [],
  "supporting_evidence": [],
  "conflicting_evidence": [],
  "unknowns": [],
  "recommended_next_steps": [],
  "unsupported_claims": [],
  "abstention_reason": null
}
```

### Deliverables

- Versioned API
- Input and response validation
- API unit tests
- OpenAPI documentation

### Exit Criteria

- Invalid requests are rejected consistently.
- Every success or abstention result follows the same schema.
- Every response includes an investigation ID and status.

## 5. Phase 2: Sample Evidence Sources

**Goal:** Generate repeatable evidence for local demonstrations.

### Tasks

Create a small sample application that exposes:

- Health and checkout-style endpoints
- OpenTelemetry traces
- Structured application logs
- Synthetic alert records
- Fake deployment metadata
- A deliberately saturated database connection pool

Implement four repeatable failure scenarios:

1. Database pool exhaustion
2. Failed deployment
3. Dependency latency
4. Configuration drift

Create small fixture sets for:

- Logs
- Traces
- Alerts
- Deployment records
- Runbooks
- Previous incidents
- Postmortems

Each fixture must include:

- Source ID
- Source type
- Service
- Environment
- Source timestamp
- Ingested timestamp
- Access scope
- Content

### Deliverables

- Repeatable demo application
- Failure-injection configuration
- Synthetic evidence fixture files
- Test data scripts

### Exit Criteria

- Each failure scenario produces a consistent evidence set.
- Evidence can be reset between demo runs.
- No real customer or production data is used.

## 6. Phase 3: Ingestion and Redaction

**Goal:** Convert operational evidence into safe, searchable chunks.

### Tasks

- Implement source allowlist validation.
- Implement access-scope checks.
- Implement PII and secret detection.
- Detect and redact:
  - Email addresses
  - Phone numbers
  - Private IP or customer identifiers
  - API keys
  - Bearer tokens
  - Passwords
  - AWS access key identifiers
  - Private keys
- Implement chunking with overlap.
- Generate stable chunk IDs.
- Extract source metadata.
- Generate embeddings through a mock or Bedrock-compatible interface.
- Persist chunks and metadata in PostgreSQL/pgvector.
- Implement reindexing and deduplicated upserts.
- Add ingestion timestamps and source timestamps.
- Fail closed if required redaction processing fails.

### Database Tables

```text
sources
evidence_chunks
retrieval_runs
investigations
citation_validation
audit_records
evaluation_runs
```

### Deliverables

- Ingestion API or CLI
- Redaction tests
- PostgreSQL/pgvector schema
- Reindex and reset scripts

### Exit Criteria

- All allowed sources are searchable.
- Secrets do not appear in stored text or generated prompts.
- Chunk IDs and source timestamps remain stable.
- Access scope is enforced before indexing and retrieval.

## 7. Phase 4: Hybrid Retrieval

**Goal:** Return a small set of relevant, fresh, authorized evidence.

### Tasks

- Implement PostgreSQL keyword search.
- Implement pgvector similarity search.
- Implement reciprocal rank fusion or weighted merge.
- Add strict filters for:
  - Incident start time
  - Incident end time
  - Service
  - Environment
  - Source allowlist
  - Access scope
- Rank by relevance, freshness, and source authority.
- Deduplicate overlapping evidence.
- Preserve rejected and filtered candidates for audit.
- Return top 5 for evaluation and top 5–10 for synthesis.
- Record retrieval scores and ranking metadata.

### Retrieval Abstraction

```python
class RetrievalService:
    def retrieve(self, request: InvestigationRequest) -> RetrievalResult:
        raise NotImplementedError
```

### Deliverables

- Hybrid retrieval implementation
- Retrieval unit tests
- Retrieval audit record
- Initial recall@5 and MRR measurements

### Exit Criteria

- Filters cannot be bypassed.
- Retrieval returns the expected evidence for each baseline scenario.
- A weak or empty result is represented explicitly.

## 8. Phase 5: Bedrock Synthesis and Grounding

**Goal:** Produce structured answers without unsupported claims.

### Tasks

- Implement provider interface with:
  - Mock provider
  - Amazon Bedrock provider
- Add versioned system prompts and prompt templates.
- Pass only redacted evidence and server-approved metadata to the model.
- Require a strict JSON response.
- Implement citation validation:
  - Citation exists
  - Chunk was retrieved
  - Chunk is allowed for the user's scope
  - Evidence supports the claim
- Mark direct observations, inference, unknowns, and conflicts separately.
- Detect stale evidence.
- Detect contradictory evidence.
- Implement abstention thresholds.
- Remove invalid claims or return an insufficient-evidence result.

### Abstention Conditions

Abstain if:

- No relevant evidence is found
- Evidence scores are below the configured threshold
- Fewer than the minimum required evidence chunks are retrieved
- Evidence is outside the incident window
- Citations cannot be validated
- The model response contains unsupported claims
- Supporting evidence and conflicting evidence cannot be resolved reliably

### Deliverables

- Mock and Bedrock adapters
- Versioned prompts
- JSON schema validator
- Citation validator
- Grounding tests

### Exit Criteria

- The mock works without AWS credentials.
- Real Bedrock can be disabled through configuration.
- Unsupported claims or invalid citations trigger abstention or explicit rejection.
- No synthesis code exposes read/write tools.

## 9. Phase 6: Audit Trail and Security

**Goal:** Make each investigation explainable and minimally stored.

### Tasks

- Implement investigation audit records.
- Store:
  - Request filters
  - Retrieved chunk IDs
  - Source timestamps
  - Retrieval scores
  - Model and prompt versions
  - Citation IDs
  - Grounding status
  - Abstention reason
  - Redaction status
  - Latency
  - Token usage
  - Estimated cost
- Minimize raw prompt and evidence retention.
- Validate RBAC on investigation and audit endpoints.
- Ensure all ingestion and investigation identities are read-only.
- Implement prompt-injection test cases.
- Complete a short threat model.

### Deliverables

- Audit API or database view
- Security test suite
- RBAC test matrix
- Threat model
- Limitations document

### Exit Criteria

- Every investigation can be traced to evidence.
- Raw secrets and unnecessary prompts are absent.
- Prompt-injection data cannot control model behavior.
- No service has infrastructure write permissions.

## 10. Phase 7: Evaluation Framework

**Goal:** Measure whether the system is reliable rather than merely convincing.

### Tasks

Create 50–100 labeled scenarios, split by:

- Database pool exhaustion
- Failed deployment
- Dependency latency
- Configuration drift
- Missing evidence
- Stale evidence
- Contradictory evidence
- Prompt injection

Each scenario should contain:

- Incident request
- Relevant evidence
- Expected finding
- Ground-truth chunk IDs
- Expected abstention behavior
- Prompt-injection text where relevant

Measure:

- Retrieval recall@5
- Mean reciprocal rank
- Root-cause accuracy
- Citation precision
- Unsupported-claim rate
- Correct abstention
- Stale-evidence handling
- Contradictory-evidence handling
- Prompt-injection resistance

### Deliverables

- Evaluation dataset
- Automated evaluator
- JSON and markdown report
- Failure examples
- Cost per scenario

### Exit Criteria

- Evaluation can run without Bedrock by default.
- Real Bedrock evaluation is limited to a small batch.
- The report includes limitations and failed scenarios.

## 11. Phase 8: Observability and Resilience

**Goal:** Measure operational behavior and demonstrate engineering readiness.

### Tasks

- Instrument FastAPI and retrieval with OpenTelemetry.
- Export metrics to Prometheus.
- Create Grafana dashboards for:
  - Availability
  - p95/p99 latency
  - Ingestion freshness
  - Retrieval latency
  - Grounding success
  - Citations
  - Abstentions
  - Bedrock throttle and cost
- Define concrete SLIs and SLOs.
- Add multi-window burn-rate alerts.
- Add synthetic readiness probes.
- Add load tests.
- Implement Bedrock timeout and retry budgets.
- Implement keyword fallback when embeddings fail.
- Document graceful degradation.

### Suggested Initial SLO Targets

| SLI | Initial target |
|---|---|
| API availability | 99% over 30 days |
| Investigation p95 latency | Below 5 seconds |
| Investigation p99 latency | Below 10 seconds |
| Ingestion freshness | Below 5 minutes |
| Citation precision | At least 95% |
| Missing-evidence abstention | At least 99% |

Validate targets with measured results and update documentation if they are not realistic.

### Deliverables

- OpenTelemetry instrumentation
- Prometheus configuration
- Grafana dashboards
- Synthetic probe
- Load-test report
- Alert definitions
- Runbooks

### Exit Criteria

- A demo run produces visible metrics and Grafana evidence.
- Load results are recorded.
- Throttling and fallback behavior is tested.
- The project does not require cloud observability for local operation.

## 12. Phase 9: CI/CD and Optional Infrastructure

**Goal:** Make the project reproducible and optionally deployable.

### Tasks

- Add GitHub Actions for:
  - Unit and integration tests
  - PII tests
  - Prompt-injection tests
  - Evaluation
  - Docker build
  - Terraform format and validation
  - Optional Terraform plan
- Add Docker Compose production-like configuration.
- Create optional Terraform modules.
- Create optional kind manifests.
- Create optional EKS deployment manifests.
- Use read-only IAM policies.
- Add a teardown script for all AWS resources.
- Verify teardown after any AWS demo.

### AWS Expenditure Rules

- Do not deploy AWS infrastructure unless a short demo is required.
- Do not provision RDS or NAT Gateway in the default design.
- Keep AWS runtime under a few hours.
- Use no public load balancer outside the active demo.
- Stop at $30 of total spending.
- Confirm cluster, nodes, load balancers, NAT Gateways, databases, volumes, and public IP resources are deleted.

### Deliverables

- Working CI workflow
- Docker Compose
- Terraform plan
- Kubernetes manifests
- Teardown script
- Cost ledger

### Exit Criteria

- CI passes using mocks and local services.
- Terraform plan is valid without applying resources.
- Optional AWS teardown is proven.
- No AWS resource remains after the final demo.

## 13. Phase 10: Portfolio Evidence

**Goal:** Present the solution as an evidence-backed engineering project.

### Tasks

- Create architecture diagrams.
- Record one short demo.
- Capture one complete investigation.
- Include supporting and conflicting evidence in the demo.
- Include one insufficient-evidence example.
- Capture Grafana screenshots.
- Save load-test results.
- Save evaluation report.
- Save Terraform plan.
- Document limitations.
- Add an explicit threat model.
- Document the cost per 100 investigations.
- Document total project spending.

### Deliverables

- Demo video or walkthrough
- Architecture diagram
- Sample investigation
- Evaluation report
- Grafana screenshots
- Load-test report
- Terraform plan
- README run instructions
- Threat model
- Limitations section

### Exit Criteria

- A new user can start locally within documented steps.
- A portfolio reviewer can see one successful investigation and one abstention.
- Evidence, evaluation, observability, and cost claims are supported by artifacts.

## 14. Sunday Execution Timeline

### Saturday

Complete:

- Project setup
- API and data models
- Sample application
- Ingestion and redaction
- Hybrid retrieval
- Mock synthesis
- Citation validation
- Insufficient-evidence response

This is the minimum viable demo.

### Sunday Morning

Complete:

- Audit trail
- 50 labeled evaluation scenarios
- Core retrieval and citation tests
- Prometheus and Grafana
- Load test
- README and architecture documentation

### Sunday Afternoon

Complete:

- Remaining 50 scenarios if time permits
- Prompt-injection tests
- Optional real Bedrock test
- Sample screenshots and demo
- Optional short AWS demo

Before completion:

- Run teardown.
- Check AWS Billing and resource inventory.
- Confirm no cluster, nodes, database, load balancer, NAT Gateway, public IP, or backup remains.
- Record actual project spending.

## 15. Minimum Viable Completion

If development time is limited, the minimum complete result is:

- Docker Compose local environment
- FastAPI investigation endpoint
- One or more repeatable incident scenarios
- pgvector and keyword retrieval
- Mocked and optionally real Bedrock synthesis
- Source citations
- Abstention handling
- Audit metadata
- PII and prompt-injection tests
- Evaluation dataset
- Grafana metrics
- Architecture and threat documentation
- No persistent AWS resources

EKS, RDS, a custom web UI, and a large evaluation suite are secondary and should not block the minimum completion.
