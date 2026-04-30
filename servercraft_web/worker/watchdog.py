"""Watchdog worker — polls running servers for status and auto-teardown when empty."""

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


def run_watchdog(api_url: str, api_key: str, poll_interval: int = 30,
                 grace_period: int = 1800) -> None:
    """Main watchdog loop — check running servers, report status, auto-teardown when empty."""
    log = _setup_logger()
    client = httpx.Client(
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=30.0,
    )

    empty_since: dict[str, float] = {}
    unreachable_count: dict[str, int] = {}
    first_seen: dict[str, float] = {}
    startup_window = 600

    msg = f"Watchdog started, polling {api_url} every {poll_interval}s (grace={grace_period}s, startup={startup_window}s)"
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

            active_names = set()

            for server in servers:
                name = server["name"]
                status = server.get("status", "stopped")
                ip = server.get("ip_address")
                script = server.get("script", "neoforge")

                if status not in ("running", "launching"):
                    continue

                active_names.add(name)

                if not ip:
                    log.info("%s: no IP address, skipping", name)
                    continue

                if name not in first_seen:
                    first_seen[name] = time.time()
                    log.info("%s: first seen, startup window %ds", name, startup_window)
                    print(f"  {name}: first seen, startup window {startup_window}s")

                age = time.time() - first_seen[name]
                if age < startup_window:
                    remaining = startup_window - age
                    log.info("%s: in startup window (%.0fs remaining)", name, remaining)
                    print(f"  {name}: in startup window ({remaining:.0f}s remaining)")
                    continue

                get_count = SCRIPT_MAP.get(script, _get_minecraft_player_count)
                count = get_count(ip)

                if count is not None and count > 0:
                    unreachable_count.pop(name, None)
                    if name in empty_since:
                        log.info("%s: player joined, grace period cancelled", name)
                        print(f"  {name}: player joined, grace period cancelled")
                        empty_since.pop(name)
                    client.patch(f"{api_url}/servers/{name}/status",
                                 json={"status": "running", "player_count": count})
                    log.info("%s: %d players", name, count)
                    print(f"  {name}: {count} players")

                elif count is not None and count == 0:
                    unreachable_count.pop(name, None)
                    client.patch(f"{api_url}/servers/{name}/status",
                                 json={"status": "running", "player_count": 0})

                    if name not in empty_since:
                        empty_since[name] = time.time()
                        log.info("%s: server empty, grace period started (%ds)", name, grace_period)
                        print(f"  {name}: server empty, grace period started ({grace_period}s)")
                    else:
                        elapsed = time.time() - empty_since[name]
                        remaining = grace_period - elapsed
                        if remaining <= 0:
                            log.info("%s: grace period expired, posting stop job", name)
                            print(f"  {name}: grace period expired, posting stop job")
                            client.post(f"{api_url}/jobs",
                                        json={"server_name": name, "command": "stop"})
                            client.patch(f"{api_url}/servers/{name}/status",
                                         json={"status": "stopping"})
                            empty_since.pop(name, None)
                        else:
                            log.info("%s: empty for %.0fs (%.0fs until shutdown)", name, elapsed, remaining)
                            print(f"  {name}: empty for {elapsed:.0f}s ({remaining:.0f}s until shutdown)")

                else:
                    uc = unreachable_count.get(name, 0) + 1
                    unreachable_count[name] = uc
                    log.info("%s: unreachable (%d consecutive)", name, uc)
                    print(f"  {name}: unreachable ({uc} consecutive)")

                    if uc >= 20:
                        log.info("%s: unreachable 20 times, posting stop job", name)
                        print(f"  {name}: unreachable 20 times, posting stop job")
                        client.post(f"{api_url}/jobs",
                                    json={"server_name": name, "command": "stop"})
                        client.patch(f"{api_url}/servers/{name}/status",
                                     json={"status": "stopping", "player_count": 0})
                        unreachable_count.pop(name, None)
                        empty_since.pop(name, None)

            for stale in list(empty_since.keys()):
                if stale not in active_names:
                    empty_since.pop(stale)
            for stale in list(unreachable_count.keys()):
                if stale not in active_names:
                    unreachable_count.pop(stale)
            for stale in list(first_seen.keys()):
                if stale not in active_names:
                    first_seen.pop(stale)

        except httpx.HTTPError as e:
            log.error("API error: %s", e)
            print(f"API error: {e}")
        except Exception as e:
            log.error("Watchdog error: %s", e)
            print(f"Watchdog error: {e}")

        time.sleep(poll_interval)
