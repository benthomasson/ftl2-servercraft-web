"""CLI entry points for the worker and watchdog."""

import argparse


def cli():
    parser = argparse.ArgumentParser(description="ftl2-servercraft worker")
    parser.add_argument("--api-url", required=True, help="API base URL (e.g. https://servercraft2.com/api)")
    parser.add_argument("--api-key", required=True, help="API authentication key")
    parser.add_argument("--poll-interval", type=int, default=5, help="Seconds between job polls")
    args = parser.parse_args()

    from .runner import run_worker
    run_worker(api_url=args.api_url, api_key=args.api_key, poll_interval=args.poll_interval)


def watchdog_cli():
    parser = argparse.ArgumentParser(description="ftl2-servercraft watchdog — monitor running servers")
    parser.add_argument("--api-url", required=True, help="API base URL (e.g. https://servercraft2.com/api)")
    parser.add_argument("--api-key", required=True, help="API authentication key")
    parser.add_argument("--poll-interval", type=int, default=30, help="Seconds between status checks")
    parser.add_argument("--grace-period", type=int, default=1800, help="Seconds to wait before auto-stop (default: 1800)")
    args = parser.parse_args()

    from .watchdog import run_watchdog
    run_watchdog(api_url=args.api_url, api_key=args.api_key, poll_interval=args.poll_interval,
                 grace_period=args.grace_period)
