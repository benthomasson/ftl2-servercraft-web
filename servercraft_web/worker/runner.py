"""Worker job runner — polls API for pending jobs, dispatches CLI commands."""

import datetime
import json
import logging
import os
import subprocess
import time
from pathlib import Path

import httpx

LOG_DIR = Path("logs")


def _make_logger(job_id: int, server_name: str, command: str) -> logging.Logger:
    """Create a file logger for a specific job."""
    LOG_DIR.mkdir(exist_ok=True)
    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    log_path = LOG_DIR / f"job-{job_id}-{command}-{server_name}-{timestamp}.log"
    logger = logging.getLogger(f"job.{job_id}")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handler = logging.FileHandler(log_path)
    handler.setFormatter(logging.Formatter("%(asctime)s  %(message)s", datefmt="%Y-%m-%d %H:%M:%S"))
    logger.addHandler(handler)
    return logger

FTL2_SERVERCRAFT_DIR = Path.home() / "git" / "ftl2-servercraft"
FTL2_SERVERCRAFT_BIN = FTL2_SERVERCRAFT_DIR / ".venv" / "bin" / "ftl2-servercraft"

COMMAND_MAP = {
    "launch": [str(FTL2_SERVERCRAFT_BIN), "launch"],
    "stop": [str(FTL2_SERVERCRAFT_BIN), "stop"],
    "backup": [str(FTL2_SERVERCRAFT_BIN), "backup"],
    "verify": [str(FTL2_SERVERCRAFT_BIN), "verify"],
    "reconfigure": [str(FTL2_SERVERCRAFT_BIN), "reconfigure"],
}

SERVER_STATUS_ON_SUCCESS = {
    "launch": "running",
    "stop": "stopped",
    "reconfigure": "running",
}

SERVER_STATUS_ON_START = {
    "launch": "launching",
    "stop": "stopping",
}


def _get_server_ip(server_name: str) -> str | None:
    """Read the ftl2-servercraft state file to find the server's IP after provisioning."""
    for state_file in FTL2_SERVERCRAFT_DIR.glob("servers/**/.ftl2-state.json"):
        try:
            data = json.loads(state_file.read_text())
            resource = data.get("resources", {}).get(server_name, {})
            ipv4 = resource.get("ipv4", [])
            if ipv4:
                return ipv4[0]
        except (json.JSONDecodeError, OSError):
            continue
    return None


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

    log = _make_logger(job_id, server_name, command)
    log.info("Job %d started: %s %s", job_id, command, server_name)

    client.patch(f"{api_url}/jobs/{job_id}", json={"status": "running"})

    if command in SERVER_STATUS_ON_START:
        client.patch(f"{api_url}/servers/{server_name}/status",
                     json={"status": SERVER_STATUS_ON_START[command]})

    cli_args = _build_cli_args(command, server_name, params)
    log.info("CLI: %s", " ".join(cli_args))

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
            log.info("%s", line)
            print(f"  [{job_id}] {line}")
            log_buffer.append(line)

            if len(log_buffer) >= 10:
                client.post(f"{api_url}/jobs/{job_id}/logs", json={"messages": log_buffer})
                log_buffer = []

        if log_buffer:
            client.post(f"{api_url}/jobs/{job_id}/logs", json={"messages": log_buffer})

        proc.wait()

        if proc.returncode == 0:
            log.info("Job %d completed successfully", job_id)
            client.patch(f"{api_url}/jobs/{job_id}", json={
                "status": "completed",
                "result_json": json.dumps({"exit_code": 0}),
            })
            if command in SERVER_STATUS_ON_SUCCESS:
                update = {"status": SERVER_STATUS_ON_SUCCESS[command]}
                if command in ("launch", "reconfigure"):
                    ip = _get_server_ip(server_name)
                    if ip:
                        update["ip_address"] = ip
                client.patch(f"{api_url}/servers/{server_name}/status", json=update)
        else:
            log.info("Job %d failed with exit code %d", job_id, proc.returncode)
            client.patch(f"{api_url}/jobs/{job_id}", json={
                "status": "failed",
                "result_json": json.dumps({"exit_code": proc.returncode}),
            })
            if command in SERVER_STATUS_ON_START:
                client.patch(f"{api_url}/servers/{server_name}/status",
                             json={"status": "stopped"})

    except FileNotFoundError:
        log.error("Command not found: %s", cli_args[0])
        client.patch(f"{api_url}/jobs/{job_id}", json={
            "status": "failed",
            "result_json": json.dumps({"error": f"Command not found: {cli_args[0]}"}),
        })
    except Exception as e:
        log.error("Job %d error: %s", job_id, e)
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
