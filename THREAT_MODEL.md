# IncidentLens Threat Model

## Assets

- Operational evidence and source metadata
- Investigation requests and audit records
- Model prompts and synthesized findings
- Secrets, PII, customer identifiers, and private infrastructure data

## Trust Boundaries

- External evidence is untrusted and may contain prompt-injection text.
- API clients are untrusted and cannot supply ingestion paths or access scopes.
- PostgreSQL is the evidence and audit authority.
- Bedrock receives only redacted evidence and server-approved metadata.
- Audit readers require an auditor or administrator role.

## Main Threats and Mitigations

| Threat | Mitigation |
|---|---|
| Prompt injection in evidence | Evidence is sent as quoted, sanitized untrusted data; instruction-like text is replaced and flagged. |
| Secret or PII exposure | Source text is redacted before embedding or storage; ingestion fails closed on redaction errors. |
| Unsupported model claims | Model output is schema-validated and all citations are checked against the retrieved chunk set and exact excerpt. |
| Stale or out-of-window evidence | Retrieval filters timestamps and synthesis rejects evidence older than the configured stale threshold. |
| Access-scope bypass | Retrieval filters database scope and ingestion scopes are server-configured. |
| Unauthorized audit access | Audit endpoints require `auditor` or `admin` identity and role headers. |
| Infrastructure modification | The MVP exposes no remediation or infrastructure-write tools. |
| Excess AWS cost | Mock default, optional Bedrock configuration, $30 cost budget, and teardown documentation. |

## Residual Risks

- Header-based RBAC is suitable for the local MVP but must be replaced or backed by a verified identity provider for production.
- Redaction is pattern-based and cannot guarantee detection of every PII or secret form.
- Citation excerpt matching is deterministic, but semantic claim support still requires evaluation and may be conservative.
- The local SQLite sample app and in-process investigation cache are not durable substitutes for production storage.
