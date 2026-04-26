"""Worker job runner — polls API for pending jobs, dispatches CLI commands."""

import json
import os
import subprocess
import time
from pathlib import Path

import httpx

FTL2_SERVERCRAFT_DIR = Path.home() / "git" / "ftl2-servercraft"
FTL2_SERVERCRAFT_BIN = FTL2_SERVERCRAFT_DIR / ".venv" / "bin" / "ftl2-servercraft"

COMMAND_MAP = {
    "launch": [str(FTL2_SERVERCRAFT_BIN), "launch"],
    "stop": [str(FTL2_SERVERCRAFT_BIN), "stop"],
    "backup": [str(FTL2_SERVERCRAFT_BIN), "backup"],
    "verify": [str(FTL2_SERVERCRAFT_BIN), "verify"],
    "reconfigure": [str(FTL2_SERVERCRAFT_BIN), "reconfigure"],
}


def _load_env() -> dict[str, str]:
    """Load environment variables from ftl2-servercraft .env file."""
    env = dict(os.environ)
    dotenv = FTL2_SERVERCRAFT_DIR / ".env"
    if dotenv.exists():
        for line in dotenv.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:]
            if "=" in line:
                key, _, value = line.partition("=")
                env[key.strip()] = value.strip().strip("'\"")
    return env


def _build_cli_args(command: str, server_name: str, params: dict | None) -> list[str]:
    """Build CLI argument list from job command and params."""
    base = list(COMMAND_MAP.get(command, ["ftl2-servercraft", command]))
    base.append(server_name)

    if params:
        if params.get("fresh"):
            base.append("--fresh")

    return base


def _run_job(client: httpx.Client, api_url: str, job: dict) -> None:
    """Execute a single job: run CLI, stream logs, update status."""
    job_id = job["id"]
    server_name = job["server_name"]
    command = job["command"]
    params = json.loads(job["params_json"]) if job.get("params_json") else None

    # Claim the job
    client.patch(f"{api_url}/jobs/{job_id}", json={"status": "running"})

    # Build CLI command
    cli_args = _build_cli_args(command, server_name, params)

    env = _load_env()

    try:
        proc = subprocess.Popen(
            cli_args,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=str(FTL2_SERVERCRAFT_DIR),
            env=env,
        )

        log_buffer = []
        for line in proc.stdout:
            line = line.rstrip("\n")
            log_buffer.append(line)

            # Flush logs in batches of 10 or after accumulation
            if len(log_buffer) >= 10:
                client.post(f"{api_url}/jobs/{job_id}/logs", json={"messages": log_buffer})
                log_buffer = []

        # Flush remaining logs
        if log_buffer:
            client.post(f"{api_url}/jobs/{job_id}/logs", json={"messages": log_buffer})

        proc.wait()

        if proc.returncode == 0:
            client.patch(f"{api_url}/jobs/{job_id}", json={
                "status": "completed",
                "result_json": json.dumps({"exit_code": 0}),
            })
        else:
            client.patch(f"{api_url}/jobs/{job_id}", json={
                "status": "failed",
                "result_json": json.dumps({"exit_code": proc.returncode}),
            })

    except FileNotFoundError:
        client.patch(f"{api_url}/jobs/{job_id}", json={
            "status": "failed",
            "result_json": json.dumps({"error": f"Command not found: {cli_args[0]}"}),
        })
    except Exception as e:
        client.patch(f"{api_url}/jobs/{job_id}", json={
            "status": "failed",
            "result_json": json.dumps({"error": str(e)}),
        })


def run_worker(api_url: str, api_key: str, poll_interval: int = 5) -> None:
    """Main worker loop — poll for jobs and execute them."""
    client = httpx.Client(
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=30.0,
    )

    print(f"Worker started, polling {api_url} every {poll_interval}s")

    while True:
        try:
            resp = client.get(f"{api_url}/jobs", params={"status": "pending"})
            resp.raise_for_status()
            pending_jobs = resp.json()

            for job in pending_jobs:
                print(f"Running job {job['id']}: {job['command']} on {job['server_name']}")
                _run_job(client, api_url, job)

        except httpx.HTTPError as e:
            print(f"API error: {e}")
        except Exception as e:
            print(f"Worker error: {e}")

        time.sleep(poll_interval)
