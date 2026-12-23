# IncidentLens: Evidence-Backed AI Incident Investigation Assistant

## 1. Problem Statement

During incidents, engineers must quickly determine what happened, why it happened, and what to do next. Evidence is often distributed across OpenTelemetry traces, application and infrastructure logs, alerts, deployment records, runbooks, previous incident reports, and postmortems. These sources are frequently large, inconsistent, stale, contradictory, or incomplete.

Manual investigation is slow because engineers must repeatedly search different systems, correlate timestamps and service identifiers, and distinguish observation from inference. General-purpose AI assistants can help with synthesis, but may produce fluent answers that are unsupported, fabricated, or based on outdated operational information.

IncidentLens is an AI-assisted investigation service that retrieves relevant operational evidence and produces a structured, traceable incident assessment. The MVP must use only evidence retrieved from approved sources, cite every factual claim, expose uncertainty, and abstain when the available evidence is insufficient.

## 2. Context and Target Users

The primary users are:

- Incident responders who need a fast starting point during an active incident.
- On-call engineers who need to correlate recent changes, signals, and operational knowledge.
- Incident commanders and site reliability engineers who need a concise timeline and a reviewable evidence trail.
- Platform and engineering teams who want to evaluate AI-assisted investigations safely before automating remediation.

The system is intended to assist investigation, not replace engineering judgment or make production changes.

## 3. Problems to Solve

1. **Fragmented evidence:** Relevant evidence is spread across logs, traces, alerts, runbooks, deployments, and historical incidents.
2. **Slow evidence correlation:** Engineers must correlate time ranges, services, environments, and changes manually.
3. **Unsupported AI conclusions:** An answer can sound credible even when no operational evidence supports it.
4. **Weak confidence and uncertainty:** Systems often present likely causes as facts and do not identify missing or conflicting information.
5. **Unsafe automation risk:** An AI assistant may appear to authorize or execute remediation without sufficient validation or human oversight.
6. **Limited auditability:** Teams need to know which source chunks, model, prompt version, filters, and timestamps produced an answer.
7. **Operational risk:** Retrieval freshness, latency, cost, model throttling, hallucination, and prompt injection must be measured and handled.

## 4. Proposed Solution

Build a narrow, end-to-end MVP that ingests and indexes operational evidence, retrieves the evidence relevant to an incident, and returns a structured assessment.

An investigation may include:

- Incident title or description
- Affected service
- Environment
- Start and end time
- Symptom
- Related alert or trace identifiers

The service will use hybrid retrieval: keyword search plus vector similarity, filtered by time, service, and environment. Amazon Bedrock may synthesize only the retrieved evidence into:

- A chronological incident timeline
- A list of probable causes with confidence
- Supporting evidence
- Conflicting or stale evidence
- Unknown information and data gaps
- Recommended investigation or verification steps
- Explicit citations to source records

Example:

> Checkout latency increased after the database connection pool reached saturation.  
> Evidence: deployment log [D-12], 503 spike [L-48], database saturation trace [T-33].  
> Confidence: high.  
> Suggested next step: inspect connection pool configuration before considering replica changes.

This example is illustrative, not a guarantee of expected model behavior.

## 5. MVP Scope

### 5.1 Sample Application

Create a small sample application that emits OpenTelemetry traces, logs, and alerts. Inject realistic and repeatable failure scenarios:

- Database connection pool exhaustion
- Failed deployment
- Dependency latency
- Configuration drift

### 5.2 Evidence Ingestion

Ingest and index:

- Application and infrastructure logs
- OpenTelemetry traces
- Alerts
- Deployment records
- Runbooks
- Previous incidents
- Postmortems

Retrieved operational data is untrusted input. Prompt-injection text in logs or runbooks must not control retrieval or recommendation behavior.

### 5.3 Investigation Behavior

- Enforce time, service, and environment filters.
- Cite source records for factual claims.
- Rank and present supporting and conflicting evidence.
- Mark unknowns and uncertainty.
- Return an insufficient-evidence response when retrieval or grounding is weak.
- Keep the MVP strictly read-only.
- Require human approval for any future remediation or write action.

### 5.4 Auditability

Every investigation should record:

- Request context and applied filters
- Retrieved chunk IDs and source timestamps
- Retrieval scores or ranking metadata
- Model and prompt versions
- Citation IDs included in the response
- PII and secret redaction status
- Success, abstention, or grounding status

## 5.5 Budget and Cost Constraint

The complete project must be planned so AWS or third-party spending does not exceed **USD $30 for the full development and demo period**. An AWS Budget or equivalent account alert is required, but it is only a warning mechanism and does not automatically stop resources or charges.

- Prefer Docker Compose or kind, local PostgreSQL with pgvector, mocked Bedrock responses, and local Prometheus/Grafana.
- Run real Amazon Bedrock calls only for final demonstrations and the minimum required evaluation cases.
- Keep real Bedrock usage within approximately **USD $8**.
- Do not enable EKS, RDS, NAT Gateway, managed observability, backups, or public load balancers unless needed for a short portfolio demonstration.
- If AWS is used, deploy for only a few hours, keep AWS infrastructure outside normal project operation, and destroy it immediately afterward.
- Create AWS usage alerts at **$5, $10, $15, $20, $25, and $30**.
- Add a deployment teardown script and verify in the AWS console that clusters, nodes, load balancers, NAT Gateways, databases, volumes, and public IP resources have been deleted.
- Stop work and switch to mocked or local alternatives if projected spend approaches the $30 limit.
- Document the cost of 100 investigations and the estimated amount spent for the final demo.

## 6. System Constraints and Guardrails

- Use read-only IAM permissions for logs, traces, alerts, and repositories.
- Redact PII, tokens, passwords, private keys, and other secrets before or during ingestion and response generation.
- Use source allowlists and access control.
- Store the minimum necessary prompt and evidence data; do not persist unnecessary raw sensitive prompts.
- Treat retrieved text as untrusted and isolate it from instructions.
- Do not execute remediation commands or change infrastructure in the MVP.
- Require human approval before implementing or exposing any future remediation feature.
- Preserve source provenance and timestamps so stale or contradictory evidence can be identified.

## 7. Evaluation Requirements

Create and maintain a labeled evaluation set containing 50 to 100 incident scenarios with known evidence and expected findings.

Measure at least:

- Retrieval recall@5
- Mean reciprocal rank
- Root-cause accuracy
- Citation precision
- Unsupported-claim rate
- Correct abstention when evidence is missing
- Stale-evidence handling
- Contradictory-evidence handling
- Resistance to prompt injection in logs and runbooks

The evaluation report must include scenario coverage, aggregate metrics, failure examples, and limitations. A polished answer is not considered successful if it contains unsupported claims or ignores stronger conflicting evidence.

## 8. Operational Engineering

Define and monitor concrete service-level indicators:

- API availability
- Investigation p95/p99 latency
- Evidence ingestion freshness
- Retrieval latency
- Answer-grounding success
- Cost per investigation
- Unsupported-claim and citation failures

Add:

- Multi-window, multi-burn-rate alerts
- Grafana dashboards
- Load tests
- Synthetic probes
- Graceful Amazon Bedrock throttling and fallback behavior
- Runbooks for model, retrieval, and ingestion failures
- Retry, timeout, and budget limits

The project should define SLIs, target SLOs, and the resulting error budgets rather than stating goals without measurable thresholds.

## 9. Cost-Aware Architecture

The MVP should be reproducible cheaply:

- Use Docker Compose or kind for local development.
- Use pgvector for the initial vector store.
- Use FastAPI for the investigation API.
- Use Amazon Bedrock for generation.
- Use OpenTelemetry, Prometheus, and Grafana for observability.
- Use GitHub Actions for build and validation.
- Use Terraform for an optional AWS or EKS deployment.
- Provide deployment teardown and cleanup scripts.
- Document the cost per 100 investigations.

EKS may demonstrate Kubernetes operations, but should not be a hard dependency for local development or evaluation.

## 10. Success Criteria

The MVP is successful when it can:

1. Investigate multiple repeatable incident types.
2. Correlate evidence across at least logs, traces, deployments, and runbooks.
3. Provide source-cited timelines, likely causes, unknowns, and next steps.
4. Abstain or request more evidence when support is weak.
5. Identify conflicting or stale evidence instead of silently choosing it.
6. Preserve an auditable retrieval and generation trail.
7. Operate locally through Docker Compose or kind.
8. Demonstrate availability, latency, grounding, cost, and retrieval measurements.
9. Show that prompt injection and secret exposure risks are addressed in tests.

## 11. Out of Scope

The MVP does not include:

- Autonomous remediation or infrastructure changes
- Automatic incident declaration or paging
- A replacement for an incident management platform
- Guaranteed root-cause identification
- Real-time command execution
- Direct write access to production systems
- Unlimited support for every observability or incident-management platform

## 12. Portfolio Evidence

The repository should include:

- Architecture diagram
- Short demo video or equivalent walkthrough
- One or more sample investigations
- Evaluation report
- Grafana screenshots
- Load-test results
- Terraform plan
- Deployment and teardown instructions
- Threat model
- Explicit limitations and failure modes

## 13. Proposed Target Stack

- Application: FastAPI
- Local orchestration: Docker Compose or kind
- Deployment: Kubernetes/EKS
- Infrastructure: Terraform
- CI/CD: GitHub Actions
- Retrieval: PostgreSQL with pgvector plus keyword search
- Generation: Amazon Bedrock
- Telemetry: OpenTelemetry
- Metrics and alerts: Prometheus and Grafana