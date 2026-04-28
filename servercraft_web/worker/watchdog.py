"""Watchdog worker — polls running servers for status and reports to the API."""

import datetime
import logging
import subprocess
import re
import time
from pathlib import Path

import httpx

LOG_DIR = Path("logs")


def _setup_logger() -> logging.Logger:
    """Create a file logger for the watchdog."""
    LOG_DIR.mkdir(exist_ok=True)
    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    log_path = LOG_DIR / f"watchdog-{timestamp}.log"
    logger = logging.getLogger("watchdog")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handler = logging.FileHandler(log_path)
    handler.setFormatter(logging.Formatter("%(asctime)s  %(message)s", datefmt="%Y-%m-%d %H:%M:%S"))
    logger.addHandler(handler)
    return logger


def _ssh_command(ip: str, cmd: str, user: str = "ben", timeout: int = 10) -> str | None:
    """Run a command on a remote server via SSH. Returns stdout or None on failure."""
    try:
        result = subprocess.run(
            ["ssh", "-o", "ConnectTimeout=5", "-o", "StrictHostKeyChecking=no",
             f"{user}@{ip}", cmd],
            capture_output=True, text=True, timeout=timeout,
        )
        if result.returncode == 0:
            return result.stdout
        return None
    except (subprocess.TimeoutExpired, Exception):
        return None


def _get_minecraft_player_count(ip: str, admin: str = "ben") -> int | None:
    """Query a Minecraft server's player count via tmux + log parsing.

    Returns player count (int), or None if the server/tmux session is down.
    """
    has_session = _ssh_command(ip, f"sudo -u {admin} tmux has-session -t minecraft 2>&1; echo $?", user=admin)
    if has_session is None or has_session.strip() != "0":
        return None

    _ssh_command(ip, f"sudo -u {admin} tmux send-keys -t minecraft:0 'list' Enter", user=admin)
    time.sleep(2)

    log_output = _ssh_command(ip, f"tail -10 /home/{admin}/logs/latest.log", user=admin)
    if log_output is None:
        return None

    match = re.search(r"There are (\d+) of a max of (\d+) players online", log_output)
    if match:
        return int(match.group(1))

    return 0


def _get_terraria_player_count(ip: str, admin: str = "ben") -> int | None:
    """Query a Terraria server's player count via tmux."""
    has_session = _ssh_command(ip, f"sudo -u {admin} tmux has-session -t terraria 2>&1; echo $?", user=admin)
    if has_session is None or has_session.strip() != "0":
        return None

    _ssh_command(ip, f"sudo -u {admin} tmux send-keys -t terraria 'playing' Enter", user=admin)
    time.sleep(2)

    output = _ssh_command(ip, f"sudo -u {admin} tmux capture-pane -t terraria -p | tail -20", user=admin)
    if output is None:
        return None

    match = re.search(r"(\d+) players? connected", output)
    if match:
        return int(match.group(1))

    return 0


SCRIPT_MAP = {
    "neoforge": _get_minecraft_player_count,
    "vanilla": _get_minecraft_player_count,
    "terraria": _get_terraria_player_count,
}


def run_watchdog(api_url: str, api_key: str, poll_interval: int = 30) -> None:
    """Main watchdog loop — check running servers and report status."""
    log = _setup_logger()
    client = httpx.Client(
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=30.0,
    )

    msg = f"Watchdog started, polling {api_url} every {poll_interval}s"
    log.info(msg)
    print(msg)

    while True:
        try:
            resp = client.get(f"{api_url}/servers")
            resp.raise_for_status()
            servers = resp.json()

            running = [s for s in servers if s.get("status") in ("running", "launching")]
            msg = f"Poll: {len(servers)} servers, {len(running)} running"
            log.info(msg)
            print(msg, flush=True)

            for server in servers:
                name = server["name"]
                status = server.get("status", "stopped")
                ip = server.get("ip_address")
                script = server.get("script", "neoforge")

                if status not in ("running", "launching"):
                    continue

                if not ip:
                    log.info("%s: no IP address, skipping", name)
                    continue

                get_count = SCRIPT_MAP.get(script, _get_minecraft_player_count)
                count = get_count(ip)

                if count is not None:
                    update = {"status": "running", "player_count": count}
                    client.patch(f"{api_url}/servers/{name}/status", json=update)
                    log.info("%s: %d players", name, count)
                    print(f"  {name}: {count} players")
                else:
                    client.patch(f"{api_url}/servers/{name}/status", json={"status": "stopped", "player_count": 0})
                    log.info("%s: unreachable, marked stopped", name)
                    print(f"  {name}: unreachable, marked stopped")

        except httpx.HTTPError as e:
            log.error("API error: %s", e)
            print(f"API error: {e}")
        except Exception as e:
            log.error("Watchdog error: %s", e)
            print(f"Watchdog error: {e}")

        time.sleep(poll_interval)
