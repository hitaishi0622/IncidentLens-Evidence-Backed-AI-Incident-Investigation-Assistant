param(
    [string]$Region = $env:AWS_REGION
)

if ([string]::IsNullOrWhiteSpace($Region)) {
    $Region = "us-east-1"
}

Write-Host "IncidentLens AWS teardown for region: $Region"
Write-Host "Run this only with an account and region that belong to the demo."

$confirmed = Read-Host "Type DELETE to verify teardown"
if ($confirmed -ne "DELETE") {
    Write-Host "Teardown cancelled."
    exit 2
}

$account = aws sts get-caller-identity --query Account --output text
Write-Host "Account: $account"

Write-Host "Destroying Terraform resources, if present..."
terraform -chdir="infra/terraform" destroy -auto-approve

$eksClusters = aws eks list-clusters --region $Region --query "clusters" --output text
if ($eksClusters) {
    Write-Warning "Remaining EKS clusters: $eksClusters"
}

$lbArns = aws elbv2 describe-load-balancers --region $Region --query "LoadBalancers[].LoadBalancerArn" --output text
if ($lbArns) {
    Write-Warning "Remaining load balancers: $lbArns"
}

$natIds = aws ec2 describe-nat-gateways --region $Region --filter Name=state,Values=pending,available --query "NatGateways[].NatGatewayId" --output text
if ($natIds) {
    Write-Warning "Remaining NAT gateways: $natIds"
}

$volumeIds = aws ec2 describe-volumes --region $Region --filters Name=status,Values=in-use,available --query "Volumes[].VolumeId" --output text
if ($volumeIds) {
    Write-Warning "Remaining EBS volumes: $volumeIds"
}

$publicIps = aws ec2 describe-addresses --region $Region --query "Addresses[].AllocationId" --output text
if ($publicIps) {
    Write-Warning "Remaining Elastic IP allocations: $publicIps"
}

Write-Host "Complete the AWS Console checklist in docs/AWS_SPEND_GUARDRAILS.md."
