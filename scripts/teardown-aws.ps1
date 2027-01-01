[CmdletBinding()]
param(
    [string]$Region = $env:AWS_REGION,
    [string]$ExpectedAccount,
    [switch]$DestroyManagedResources
)

$ErrorActionPreference = "Stop"
if ([string]::IsNullOrWhiteSpace($Region)) {
    $Region = "eu-north-1"
}

$terraformDir = Join-Path (Split-Path $PSScriptRoot -Parent) "infra\terraform"

function Invoke-AwsInventory {
    param([string]$Label, [string[]]$Arguments)

    Write-Host "`n${Label}:"
    & aws @Arguments --region $Region --output json
    if ($LASTEXITCODE -ne 0) {
        throw "AWS inventory failed for $Label (exit $LASTEXITCODE)."
    }
}

$account = (& aws sts get-caller-identity --query Account --output text)
if ($LASTEXITCODE -ne 0 -or $account -notmatch '^\d{12}$') {
    throw "Unable to verify the current AWS account."
}
Write-Host "AWS account: $account; inventory region: $Region"
Write-Host "Inventory is account-wide in this region; it is not limited to IncidentLens."

if ($DestroyManagedResources) {
    if ($ExpectedAccount -notmatch '^\d{12}$' -or $ExpectedAccount -ne $account) {
        throw "Specify -ExpectedAccount matching the current 12-digit AWS account."
    }
    Write-Host "Terraform directory: $terraformDir"
    Write-Warning "Only resources in the current Terraform state can be destroyed."
    & terraform "-chdir=$terraformDir" state list
    if ($LASTEXITCODE -ne 0) {
        throw "Cannot inspect Terraform state; refusing to destroy."
    }
    $confirmation = Read-Host "Type DESTROY $account to destroy the current Terraform state"
    if ($confirmation -cne "DESTROY $account") {
        throw "Confirmation did not match; no resources were destroyed."
    }
    & terraform "-chdir=$terraformDir" destroy "-var=aws_region=$Region"
    if ($LASTEXITCODE -ne 0) {
        throw "Terraform destroy failed (exit $LASTEXITCODE); teardown is not verified."
    }
}

Invoke-AwsInventory "EKS clusters" @("eks", "list-clusters")
Invoke-AwsInventory "EC2 instances" @("ec2", "describe-instances", "--filters", "Name=instance-state-name,Values=pending,running,stopping,stopped")
Invoke-AwsInventory "Load balancers" @("elbv2", "describe-load-balancers")
Invoke-AwsInventory "Classic load balancers" @("elb", "describe-load-balancers")
Invoke-AwsInventory "NAT gateways" @("ec2", "describe-nat-gateways", "--filter", "Name=state,Values=pending,available,deleting")
Invoke-AwsInventory "RDS instances" @("rds", "describe-db-instances")
Invoke-AwsInventory "RDS clusters" @("rds", "describe-db-clusters")
Invoke-AwsInventory "RDS snapshots" @("rds", "describe-db-snapshots", "--snapshot-type", "manual")
Invoke-AwsInventory "RDS cluster snapshots" @("rds", "describe-db-cluster-snapshots", "--snapshot-type", "manual")
Invoke-AwsInventory "EBS volumes" @("ec2", "describe-volumes")
Invoke-AwsInventory "Owned EBS snapshots" @("ec2", "describe-snapshots", "--owner-ids", "self")
Invoke-AwsInventory "Elastic IP addresses" @("ec2", "describe-addresses")

Write-Warning "Inventory is not proof of teardown. Inspect EKS node groups, backups, other regions and billing manually."
Write-Host "Complete docs/AWS_SPEND_GUARDRAILS.md and record actual spend in docs/COST_LEDGER.md."
