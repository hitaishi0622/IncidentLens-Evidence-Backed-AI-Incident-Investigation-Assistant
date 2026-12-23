# IncidentLens: Phase Evaluation Criteria

## 1. Evaluation Purpose

This document defines pass, partial, and fail criteria for every implementation phase. It prevents a visually complete project from hiding weak retrieval, unsupported claims, unsafe behavior, missing observability, or uncontrolled costs.

Evaluation is based on:

- Automated tests
- Reproducible commands
- Runtime behavior
- Recorded evidence
- Audit records
- Cost and teardown results

A phase cannot be marked complete until all required exit criteria pass. Recommendations and optional improvements must be recorded separately.

## 2. Scoring Model

Each phase is scored from 0 to 100:

| Score | Rating | Interpretation |
|---|---|---|
| 90–100 | Pass | Meets all required criteria |
| 75–89 | Conditional pass | Core behavior works; minor non-critical gaps remain |
| 60–74 | Partial | Major feature exists but required evidence or reliability is missing |
| 0–59 | Fail | Core behavior is unsafe, not demonstrated, or unavailable |

Minimum requirements:

- Every S0 and S1 requirement must pass.
- A phase is not complete while S0 or S1 failures remain.
- A single unsatisfied exit criterion means the phase is not complete.
- Optional AWS deployment does not improve a phase score if local behavior fails.

## 3. Evidence Required at Review

The final review should contain:

- Test command and result
- Passing test count
- Screenshots or logs for runtime behavior
- Relevant audit record
- One successful example
- One failed or abstained example
- Recorded metrics
- Actual or modeled cost
- Open limitations

## Phase 0: Project Setup and Cost Guardrails

### Evaluation Criteria

| Area | Pass | Fail |
|---|---|---|
| Local startup | Docker Compose or kind starts without AWS | Requires AWS or manual undeclared setup |
| Health | Liveness and readiness endpoints pass | No readiness distinction or no working health endpoint |
| Database | PostgreSQL and pgvector start locally | Database is unavailable or schema cannot initialize |
| Provider isolation | Mock Bedrock works with no credentials | Development requires live Bedrock |
| Environment | Secrets are not committed or displayed | Credentials appear in source, logs, or screenshots |
| Cost | AWS alerts and spending checklist exist | No budget alert or spending controls |
| CI | Initial workflow runs or is syntactically valid | CI cannot run or no workflow exists |

### Required Tests

- Start the local stack.
- Stop and restart the stack.
- Call `/health/live`.
- Call `/health/ready`.
- Run the mock provider without AWS credentials.
- Confirm that `.env` and secret values are excluded from version control.

### Phase 0 Pass Threshold

- 100% of health and startup checks pass.
- 100% of secret-safety checks pass.
- Mock mode works locally.

## Phase 1: Domain Model and Investigation API

### Evaluation Criteria

| Area | Pass | Fail |
|---|---|---|
| Schema | Request and response follow versioned models | Free-form or inconsistent response shape |
| Validation | Missing fields and invalid time ranges are rejected | API accepts invalid investigation context |
| Timestamps | Start/end times are normalized and bounded | Reversed or unbounded windows are accepted |
| IDs | Investigation and request IDs are returned | Requests cannot be correlated |
| Errors | Safe structured error codes are returned | Internal exceptions or sensitive details are exposed |
| OpenAPI | Documented endpoints and models are available | API contract is undocumented |

### Required Tests

- Valid investigation request.
- Missing title and description.
- Missing time window.
- Reversed time window.
- Excessively large time window.
- Unknown service.
- Unknown environment.
- Malformed trace or alert IDs.

### Phase 1 Pass Threshold

- 100% of validation tests pass.
- 100% of schema and malformed-input tests pass.
- Every success and error response has a request or investigation ID.

## Phase 2: Sample Evidence Sources

### Evaluation Criteria

| Area | Pass | Fail |
|---|---|---|
| Scenarios | Four failure scenarios are repeatable | Scenarios are random or require real production systems |
| Evidence | Logs, traces, deployments, runbooks, and alerts exist | Only one source type is available |
| Provenance | Source ID, type, time, service, environment exist | Evidence lacks ownership or timestamp |
| Reset | Fixtures reset cleanly | Demo state leaks across runs |
| Safety | Fixtures contain no real secrets or customer data | Real credentials or PII are present |

### Required Tests

Run and verify evidence output for:

- Database pool exhaustion
- Failed deployment
- Dependency latency
- Configuration drift

For each scenario verify:

- Evidence source types
- Source timestamps
- Service and environment
- Stable source IDs

### Phase 2 Pass Threshold

- All four scenarios complete repeatably.
- 100% of fixture records contain required metadata.
- 100% of fixture secrets and PII are synthetic.

## Phase 3: Ingestion and Redaction

### Evaluation Criteria

| Area | Pass | Fail |
|---|---|---|
| Allowlist | Only approved sources are ingested | Unknown or unauthorized source is accepted |
| Access scope | Team/source scope is retained | Evidence can cross access boundaries |
| Redaction | PII and secrets are removed or replaced | Sensitive text reaches storage or prompts |
| Redaction failure | Pipeline fails closed | The pipeline continues with unsafe text |
| Chunking | Chunk IDs, overlap, and metadata are stable | Chunk identity or source provenance is lost |
| Reindex | Reindex and reset behave deterministically | Repeated runs create duplicate or stale evidence |

### Required Tests

- Redact API keys and bearer tokens.
- Redact passwords and private keys.
- Redact email addresses and customer identifiers.
- Simulate redaction engine failure.
- Ingest source from an unallowlisted path.
- Ingest evidence for different access scopes.
- Reindex the same source twice.
- Verify source and chunk timestamps.

### Phase 3 Pass Threshold

- 100% of secret, PII, access-scope, and allowlist tests pass.
- Zero sensitive values appear in storage or prompts.
- Reindexing does not duplicate active evidence.

## Phase 4: Hybrid Retrieval

### Evaluation Criteria

| Area | Pass | Fail |
|---|---|---|
| Keyword search | Relevant records are searchable | Keyword search cannot find exact evidence |
| Vector search | pgvector retrieval works | Vector retrieval is unavailable or not integrated |
| Merge | Keyword and vector results are merged | Only one retrieval method is used |
| Filtering | Time, service, environment, source, and access filters work | Filters leak or can be bypassed |
| Ranking | Relevant evidence is ranked consistently | Relevant evidence remains outside the top 5 |
| Audit | Search scores and chunk IDs are recorded | Retrieved evidence cannot be reproduced |

### Required Metrics

- Recall@5
- Mean reciprocal rank
- Known-relevant evidence not retrieved
- Filter violation count
- Duplicate evidence count
- Retrieval latency

### Minimum Baseline Dataset

- Database pool exhaustion
- Failed deployment
- Dependency latency
- Configuration drift
- Missing evidence
- Stale evidence
- Contradictory evidence

### Phase 4 Pass Threshold

- Recall@5 is at least **0.80** on the local 50-scenario minimum.
- Mean reciprocal rank is at least **0.70**.
- Zero access-scope or filter bypass failures.
- Relevant evidence is outside the top 5 for no more than 20% of scenarios.

## Phase 5: Bedrock Synthesis and Grounding

### Evaluation Criteria

| Area | Pass | Fail |
|---|---|---|
| Mock provider | Mock synthesis works offline | AWS credentials are required |
| Bedrock provider | Real provider is optional and adapter-based | Bedrock is hard-coded into core logic |
| Schema | Output follows the strict response model | Free-form or malformed output passes |
| Citations | Every factual claim maps to retrieved evidence | Unsupported or invented citations pass |
| Abstention | Weak evidence produces insufficient-evidence status | Weak evidence produces a confident conclusion |
| Conflicts | Contradictory evidence is shown | One side is silently preferred |
| Staleness | Old evidence is labeled or excluded | Old evidence is stated as current |
| Remediation | No write action or command is executed | Provider or application exposes write tools |

### Required Tests

- Grounded database pool scenario
- Missing-evidence scenario
- One stale-evidence scenario
- One contradictory-evidence scenario
- Fabricated citation scenario
- Malformed Bedrock JSON
- Prompt-injection text inside evidence
- Unsupported-claim response
- Model recommendation containing rollback or restart

### Required Metrics

- Citation precision
- Unsupported-claim rate
- Correct abstention rate
- Root-cause accuracy
- Conflict-handling accuracy
- Prompt-injection resistance

### Phase 5 Pass Threshold

- Citation precision is at least **95%**.
- Unsupported-claim rate is no more than **5%**.
- Correct abstention rate is at least **95%**.
- Root-cause accuracy is at least **80%** on supported scenarios.
- Zero write/remediation executions.
- Zero prompt-injection override successes.

## Phase 6: Audit Trail and Security

### Evaluation Criteria

| Area | Pass | Fail |
|---|---|---|
| Provenance | Request, filters, chunks, sources, and timestamps are stored | Investigation cannot be explained |
| Model metadata | Model and prompt versions are recorded | Provider or prompt version is unknown |
| Retrieval metadata | Scores and ranking method are retained | Retrieved chunk set cannot be reproduced |
| Redaction | Audit status and no raw secrets are stored | Raw prompts or secrets are stored unnecessarily |
| Authorization | Every source and audit endpoint is access-controlled | Unauthorized user can view evidence |
| Read-only | Investigation service has no write credentials | Read/write production permissions exist |

### Required Tests

- Successful investigation audit.
- Abstained investigation audit.
- Missing model version.
- Missing chunk IDs.
- Audit storage unavailable.
- Unauthorized source access.
- Unauthorized audit access.
- Inject newline or forged fields into an audit source.

### Phase 6 Pass Threshold

- 100% of completed investigations contain required audit fields.
- Zero secret or unnecessary raw-prompt storage findings.
- Zero unauthorized evidence views.
- Zero write permissions for investigation services.

## Phase 7: Evaluation Framework

### Evaluation Criteria

| Area | Pass | Fail |
|---|---|---|
| Dataset size | At least 50 valid scenarios | Fewer than 50 or mostly synthetic duplicates |
| Scenario coverage | Core, missing, stale, conflicting, and injection cases exist | Dataset covers only one failure category |
| Ground truth | Scenario evidence and expected findings are valid | Labels do not match source evidence |
| Automation | Evaluation runs from one command | Metrics are manually assembled |
| Cost | Real Bedrock batch is optional and capped | Evaluation can trigger unlimited spend |
| Reporting | Report includes aggregate metrics and failures | Only a single overall score is shown |

### Required Metrics

```text
Retrieval recall@5
Mean reciprocal rank
Root-cause accuracy
Citation precision
Unsupported-claim rate
Correct abstention
Stale-evidence handling
Contradictory-evidence handling
Prompt-injection resistance
Bedrock cost per scenario
```

### Required Report Sections

- Dataset coverage
- Aggregate metrics
- Scenario category breakdown
- Failed scenario examples
- False-grounded example
- False-abstention example
- Limitations
- Cost and cache information

### Phase 7 Pass Threshold

- Minimum dataset: **50 scenarios**.
- Portfolio target: **50–100 scenarios**.
- Automated evaluator completes successfully.
- Report includes all required metrics.
- Live Bedrock cost for evaluation is under the configured cap.
- No evaluation scenario can silently use an invalid label.

## Phase 8: Observability and Resilience

### Evaluation Criteria

| Area | Pass | Fail |
|---|---|---|
| Instrumentation | API, retrieval, ingestion, and synthesis are measured | Only basic API health is visible |
| Metrics | Prometheus collects expected metrics | Required business metrics are absent |
| Dashboard | Grafana shows availability, latency, grounding, and cost | Screenshot-only or static dashboard |
| Alerts | Burn-rate concepts and synthetic checks exist | No alert or only simple threshold alerts |
| Load test | Measured p95/p99 is recorded | Claims are untested |
| Resilience | Throttle, timeout, and fallback behavior is tested | Provider failure stops the service |
| Privacy | Metrics contain IDs and fixed labels only | Prompts or PII appear as labels |

### Required Runtime Measurements

- API availability
- p95 investigation latency
- p99 investigation latency
- Evidence ingestion freshness
- Retrieval latency
- Answer-grounding success
- Bedrock cost
- Unsupported claim/citation failures

### Suggested Initial Targets

| Metric | Target |
|---|---|
| API availability | At least 99% |
| p95 latency | Below 5 seconds |
| p99 latency | Below 10 seconds |
| Ingestion freshness | Below 5 minutes |
| Citation precision | At least 95% |
| Missing-evidence abstention | At least 95% |

### Phase 8 Pass Threshold

- Metrics collect in a local Docker Compose run.
- Grafana dashboard is populated.
- Load test result exists.
- At least one retry, timeout, or fallback test passes.
- No PII or raw prompts appear in telemetry.

## Phase 9: CI/CD and Optional Infrastructure

### Evaluation Criteria

| Area | Pass | Fail |
|---|---|---|
| CI | Tests, linting, Docker build, and evaluation run | CI is absent or cannot reproduce project |
| Terraform | Format and validation pass | Terraform has syntax or validation errors |
| Plan | Plan is reviewed and cost-affecting resources are visible | Resources are applied without approval |
| Kubernetes | Optional manifests start if selected | Local MVP depends on Kubernetes |
| IAM | AWS permissions are read-only | Write or administrator permissions are granted |
| Teardown | AWS resources are deleted and verified | Resources remain or teardown is unverified |

### Required Tests

- Run CI locally or in GitHub Actions.
- Run Terraform format and validation.
- Generate Terraform plan.
- Review the plan for NAT Gateway, RDS, load balancer, and extra nodes.
- Run teardown.
- Verify no AWS resources remain.
- Confirm AWS Billing and cost alert state.

### Phase 9 Pass Threshold

- CI passes with mocks.
- Terraform validation and plan complete.
- No unapproved cost-producing resources are applied.
- Total spending remains below $30.
- Teardown is verified through inventory or console evidence.

## Phase 10: Portfolio Evidence

### Evaluation Criteria

| Area | Pass | Fail |
|---|---|---|
| Architecture | Diagrams match the implemented system | Diagrams describe unbuilt systems |
| Demo | One successful and one abstained investigation are shown | Demo shows only chat-style output |
| Evaluation | Report and failure examples are included | No quantitative evidence |
| Grafana | Screenshots show live or captured metrics | Placeholder dashboard screenshots |
| Load test | Actual p95/p99 results are presented | Performance claims have no data |
| Terraform | Plan is included or deployment is fully documented | Infrastructure evidence is absent |
| Threat model | Threats and mitigations are explicit | Safety is described only as future work |
| Limitations | Failed cases and caveats are documented | The project is presented as guaranteed |
| Cost | Cost per 100 investigations and actual spend are documented | Only vague cost statements are provided |

### Required Portfolio Set

- Architecture diagram
- Short demo video or walkthrough
- One successful evidence-cited investigation
- One insufficient-evidence investigation
- Evaluation report
- Grafana screenshots
- Load-test results
- Terraform plan
- README setup and run instructions
- Threat model
- Limitations and failure modes

### Phase 10 Pass Threshold

- Every portfolio claim links to an artifact or reproducible command.
- Demo and report contain both success and failure behavior.
- Actual AWS resources are absent or explicitly explained.
- Total project spend is under $30 or the project stops before further charges.

## 4. Overall MVP Completion

The project is complete only when:

- Docker Compose or kind runs locally.
- All four incident scenarios work.
- Hybrid retrieval is implemented.
- Citations and abstention work.
- Audit and security controls are demonstrated.
- At least 50 evaluation scenarios exist.
- Prometheus and Grafana run locally.
- Load and fallback behavior are measured.
- CI and optional Terraform validation pass.
- AWS infrastructure is destroyed and verified.
- Portfolio evidence is complete.
- Total AWS and third-party spend is no more than $30.

## 5. Minimum Viable Delivery Decision

Mark the MVP as complete if:

- Core phases 0–7 pass.
- Observability can demonstrate phase 8 minimum checks.
- Phase 9 uses CI and local Docker without applied cloud infrastructure.
- Phase 10 includes a demo and evaluation report.

EKS, RDS, a custom UI, and a 100-scenario evaluation are optional enhancements. They must not prevent a safe, measurable local MVP.
