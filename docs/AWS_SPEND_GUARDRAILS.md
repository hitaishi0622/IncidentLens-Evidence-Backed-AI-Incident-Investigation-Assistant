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

## Read-only plan and inventory

`infra/aws/read-only-inventory-policy.json` is an optional IAM policy for
inventory, budget inspection, and reading the existing CloudFormation stack.
It grants account-wide metadata and cost visibility; review it before attaching
it to a dedicated principal. `Resource: "*"` is needed for the listed
account-wide describe/list operations. It grants no Bedrock invocation,
resource creation, or deletion. Terraform planning may require additional
read permissions for a changed configuration or existing state. Destroying
resources requires a separate, explicitly authorized principal.

With AWS credentials configured locally and the AWS CLI installed, verify the
account and region first. Do not paste credentials into chat or source files.
The Terraform resource region defaults to `eu-north-1` and can be overridden
with its `aws_region` variable. The IAM Identity Center `sso_region` is a
separate profile setting and does not determine the Terraform resource region.

```powershell
aws configure list-profiles
$env:AWS_PROFILE = "<your-profile>"
aws sts get-caller-identity
terraform -chdir=infra\terraform init -backend=false -input=false
terraform -chdir=infra\terraform validate
terraform -chdir=infra\terraform test
terraform -chdir=infra\terraform plan
```

Provide the requested budget email and period values at the plan prompts.
Review the state and target account first: a plan only describes resources
known to that Terraform state and does not rule out conflicting resources
outside it. For an Identity Center profile, run `aws sso login --profile
<your-profile>` if the login has expired. Do not apply a plan containing
placeholder values. `terraform test` uses a mocked AWS provider and verifies the budget
configuration offline; it is not an AWS plan or proof that anything exists or
was deleted.

Run the inventory script with `-Region eu-north-1` only in an environment whose
PowerShell execution policy permits it. The script and policy are region- and
account-scoped checks, not an exhaustive audit. AWS Backup, other regions,
additional resource types, and billing require separate review.

On 2027-01-01, a read-only AWS plan using placeholder budget values succeeded.
Account-wide counts for the script's regional resource categories, the named
budget stack, AWS Backup, and the two named AWS Budgets were zero. Budgets are
account-wide and their API uses `us-east-1`. No demo or deletion was performed;
these checks do not prove teardown or establish actual cost. AWS IAM Access
Analyzer reported no findings for the example policy; the policy was not
attached to a principal.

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

- [ ] Run `scripts/teardown-aws.ps1` for account-wide regional inventory.
- [ ] If Terraform resources were applied, review the state and run
  `scripts/teardown-aws.ps1 -DestroyManagedResources -ExpectedAccount <12-digit-account-id>`.
  The command prompts before destroying resources in the current state; it does
  not delete resources created outside that state.
- [ ] Confirm no EKS clusters or node groups remain.
- [ ] Confirm no load balancers or public IP addresses remain.
- [ ] Confirm no NAT gateways, RDS instances, or block volumes remain.
- [ ] Check Cost Explorer and budgets.
- [ ] Record the total spend and cost per 100 investigations.
- [ ] Record the billing check in `docs/COST_LEDGER.md`.

The inventory script checks one region and is read-only unless the explicit
destroy switch is given. It lists resources belonging to the whole account, not
just this project. A successful command is not teardown verification: inspect
EKS node groups, backups, other regions, the AWS Console, and billing manually.

## Data and retention limits

- Local Docker volumes are disposable and may be removed with `docker compose down -v`.
- Evaluation result files must be retained only until the review evidence is recorded.
- Application logs default to seven days.
- The MVP stores no raw operational secrets or PII by design.

