"""CLI entry point for the worker."""

import argparse


def cli():
    parser = argparse.ArgumentParser(description="ftl2-servercraft worker")
    parser.add_argument("--api-url", required=True, help="API base URL (e.g. https://servercraft2.com/api)")
    parser.add_argument("--api-key", required=True, help="API authentication key")
    parser.add_argument("--poll-interval", type=int, default=5, help="Seconds between job polls")
    args = parser.parse_args()

    from .runner import run_worker
    run_worker(api_url=args.api_url, api_key=args.api_key, poll_interval=args.poll_interval)
