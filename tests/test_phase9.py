import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml


POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")
ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "teardown-aws.ps1"
KUBECTL = shutil.which("kubectl")


def run_script(preamble: str, arguments: str) -> subprocess.CompletedProcess[str]:
    if POWERSHELL is None:
        pytest.skip("PowerShell is required")
    path = str(SCRIPT).replace("'", "''")
    command = f"""
$ErrorActionPreference = 'Stop'
{preamble}
try {{
    & '{path}' {arguments}
    exit 0
}} catch {{
    Write-Error $_
    exit 1
}}
"""
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if "running scripts is disabled" in result.stderr:
        pytest.skip("PowerShell execution policy prevents running the teardown script")
    return result


AWS_MOCK = """
function aws {
    $global:LASTEXITCODE = 0
    if ($args[0] -eq 'sts') { '123456789012' } else { '[]' }
}
"""


def test_default_teardown_is_inventory_only():
    result = run_script(
        AWS_MOCK + "\nfunction terraform { throw 'Unexpected Terraform command' }",
        "-Region us-east-1",
    )
    assert result.returncode == 0, result.stderr
    assert "EKS clusters" in result.stdout
    assert "Elastic IP addresses" in result.stdout


def test_destroy_requires_matching_account_before_terraform():
    result = run_script(
        AWS_MOCK + "\nfunction terraform { throw 'Unexpected Terraform command' }",
        "-Region us-east-1 -DestroyManagedResources -ExpectedAccount 999999999999",
    )
    assert result.returncode != 0
    assert "matching the current" in result.stderr
    assert "Unexpected Terraform command" not in result.stderr


def test_inventory_failure_stops_the_script():
    result = run_script(
        """
function aws {
    if ($args[0] -eq 'sts') {
        $global:LASTEXITCODE = 0
        '123456789012'
    } else {
        $global:LASTEXITCODE = 1
    }
}
""",
        "-Region us-east-1",
    )
    assert result.returncode != 0
    assert "AWS inventory failed" in result.stderr


def test_destroy_requires_exact_confirmation():
    result = run_script(
        AWS_MOCK
        + """
function terraform {
    if ($args -contains 'destroy') { throw 'Unexpected destroy' }
    $global:LASTEXITCODE = 0
}
function Read-Host { 'incorrect confirmation' }
""",
        "-Region us-east-1 -DestroyManagedResources -ExpectedAccount 123456789012",
    )
    assert result.returncode != 0
    assert "Confirmation did not match" in result.stderr
    assert "Unexpected destroy" not in result.stderr


def test_destroy_runs_only_after_confirmation():
    result = run_script(
        AWS_MOCK
        + """
function terraform {
    $global:LASTEXITCODE = 0
    if ($args -contains 'destroy') {
        if ($args -notcontains '-var=aws_region=ap-south-1') {
            throw 'Destroy region was not forwarded'
        }
        'mock destroy invoked'
    }
}
function Read-Host { 'DESTROY 123456789012' }
""",
        "-Region ap-south-1 -DestroyManagedResources -ExpectedAccount 123456789012",
    )
    assert result.returncode == 0, result.stderr
    assert "mock destroy invoked" in result.stdout
    assert "Elastic IP addresses" in result.stdout


def test_inventory_policy_covers_script_without_write_permissions():
    path = ROOT / "infra" / "aws" / "read-only-inventory-policy.json"
    policy = json.loads(path.read_text(encoding="utf-8"))
    statements = policy["Statement"]
    assert len(statements) == 1
    assert statements[0]["Effect"] == "Allow"
    actions = set(statements[0]["Action"])
    assert {
        "sts:GetCallerIdentity",
        "eks:ListClusters",
        "ec2:DescribeInstances",
        "elasticloadbalancing:DescribeLoadBalancers",
        "ec2:DescribeNatGateways",
        "rds:DescribeDBInstances",
        "rds:DescribeDBClusters",
        "rds:DescribeDBSnapshots",
        "rds:DescribeDBClusterSnapshots",
        "ec2:DescribeVolumes",
        "ec2:DescribeSnapshots",
        "ec2:DescribeAddresses",
    } <= actions
    assert all(
        "*" not in action
        and action.split(":", 1)[1].startswith(("Describe", "Get", "List", "View"))
        for action in actions
    )


@pytest.mark.skipif(KUBECTL is None, reason="kubectl is required to render overlays")
@pytest.mark.parametrize("overlay", ["kind", "eks"])
def test_kubernetes_overlays_are_private_mock_demos(overlay):
    result = subprocess.run(
        [KUBECTL, "kustomize", str(ROOT / "infra" / "kubernetes" / overlay)],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    resources = list(yaml.safe_load_all(result.stdout))
    by_name = {(item["kind"], item["metadata"]["name"]): item for item in resources}
    api = by_name[("Deployment", "incidentlens-api")]["spec"]
    pod = api["template"]["spec"]
    container = pod["containers"][0]
    env = {item["name"]: item for item in container["env"]}
    assert api["replicas"] == 1
    assert pod["automountServiceAccountToken"] is False
    assert env["BEDROCK_MODE"]["value"] == "mock"
    assert env["APP_ENV"]["value"] == ("local" if overlay == "kind" else "demo")
    assert env["DATABASE_URL"]["valueFrom"]["secretKeyRef"]["name"] == "incidentlens-db"
    assert container["readinessProbe"]["httpGet"]["path"] == "/health/ready"
    assert container["livenessProbe"]["httpGet"]["path"] == "/health/live"
    assert all(
        item["spec"]["type"] == "ClusterIP"
        for item in resources
        if item["kind"] == "Service"
    )
    assert all(item["kind"] not in {"Ingress", "Secret"} for item in resources)
    if overlay == "kind":
        postgres = by_name[("Deployment", "postgres")]["spec"]["template"]["spec"]
        volumes = {volume["name"]: volume for volume in postgres["volumes"]}
        assert volumes["data"]["emptyDir"] == {}
        assert volumes["init"]["configMap"]["name"] == "incidentlens-postgres-init"
    else:
        assert ("Deployment", "postgres") not in by_name
