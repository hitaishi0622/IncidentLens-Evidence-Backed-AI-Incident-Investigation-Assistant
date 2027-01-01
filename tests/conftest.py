import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
LOCAL_DATABASE_URL = (
    "postgresql+psycopg://incidentlens:incidentlens@127.0.0.1:55432/incidentlens"
)


@pytest.fixture(scope="session")
def integration_database_url():
    configured = os.getenv("INTEGRATION_DATABASE_URL")
    if configured:
        yield configured
        return

    if shutil.which("docker") is None:
        pytest.skip("PostgreSQL integration tests require Docker or INTEGRATION_DATABASE_URL.")

    docker_info = subprocess.run(
        ["docker", "info", "--format", "{{.ServerVersion}}"],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if docker_info.returncode != 0:
        pytest.skip("PostgreSQL integration tests require a running Docker daemon.")

    started = subprocess.run(
        ["docker", "compose", "up", "-d", "postgres"],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if started.returncode != 0:
        pytest.fail(
            "Could not start PostgreSQL integration service:\n"
            + (started.stderr.strip() or started.stdout.strip())
        )

    try:
        for _ in range(60):
            ready = subprocess.run(
                [
                    "docker",
                    "compose",
                    "exec",
                    "-T",
                    "postgres",
                    "pg_isready",
                    "-U",
                    "incidentlens",
                    "-d",
                    "incidentlens",
                ],
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            if ready.returncode == 0:
                break
            time.sleep(1)
        else:
            pytest.fail("PostgreSQL integration service did not become ready.")

        yield LOCAL_DATABASE_URL
    finally:
        subprocess.run(
            ["docker", "compose", "stop", "postgres"],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
