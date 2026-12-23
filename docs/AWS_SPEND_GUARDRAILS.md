# AWS Spend Guardrails

## Hard project limit

The project must not exceed USD $30 across Bedrock and AWS demonstration
infrastructure.

The planned allocation is:

| Area | Maximum |
|---|---:|
| Bedrock | $8 |
| Short-lived demo infrastructure | $15 |
| Networking, storage, logs, and contingency | $7 |

AWS Budgets are warnings only. They do not stop resource charges.

## Required budget alerts

The Terraform configuration creates two AWS Budgets over one fixed project
period:

- Checkpoint alerts at **$5, $10, $15, $20, and $25** (actual spend).
- Final-cap alerts at **$30 actual spend** and **$30 forecast spend**.

The checkpoint thresholds are absolute dollar values, not percentages of the
budget. AWS permits at most five alerts per budget, so the final $30 alerts are
on a second budget. Both budgets use AWS's custom period with explicit project
start/end dates, so spend does not reset monthly or annually during the project.

Before planning or applying `infra/terraform`, provide:

- `budget_notification_email` — notification recipient.
- `budget_period_start_epoch` and `budget_period_end_epoch` — UTC project
  boundaries as Unix epoch seconds. The PowerShell conversion is:

  ```powershell
  [DateTimeOffset]::Parse("2026-12-23T00:00:00Z").ToUnixTimeSeconds()
  ```

AWS removes the budget and its notifications after the configured end date.
Choose dates that fully cover the demo period; the Terraform configuration
intentionally has no guessed defaults and validates the period boundaries.

Budgets are alerting controls, **not hard spending caps**. AWS evaluates alerts
periodically, so notifications can be delayed; stop work and tear down resources
as soon as actual or forecast spend approaches $30. Review the Terraform plan and
AWS pricing before applying it.

## Mandatory pre-demo checklist

- [ ] AWS account supports the services in the demo.
- [ ] AWS budget exists and email notification is valid.
- [ ] Local Docker Compose and mock provider pass.
- [ ] Real Bedrock usage is limited to one final batch.
- [ ] EKS, RDS, NAT Gateway, backups, public load balancers, and managed observability are not enabled unless explicitly needed.
- [ ] Log retention is set to seven days or less.
- [ ] A teardown owner and deadline are recorded.
- [ ] Cost and 100-investigation estimates are recorded.

## Mandatory post-demo checklist

- [ ] Run `scripts/teardown-aws.ps1`.
- [ ] Confirm no EKS clusters or node groups remain.
- [ ] Confirm no load balancers or public IP addresses remain.
- [ ] Confirm no NAT gateways, RDS instances, or block volumes remain.
- [ ] Check Cost Explorer and budgets.
- [ ] Record the total spend and cost per 100 investigations.

## Data and retention limits

- Local Docker volumes are disposable and may be removed with `docker compose down -v`.
- Evaluation result files must be retained only until the review evidence is recorded.
- Application logs default to seven days.
- The MVP stores no raw operational secrets or PII by design.

