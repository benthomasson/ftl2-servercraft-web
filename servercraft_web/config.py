"""Environment-based configuration."""

import os


def get_api_key() -> str:
    """API key for authenticating requests."""
    key = os.environ.get("SERVERCRAFT_API_KEY", "")
    if not key:
        raise RuntimeError("SERVERCRAFT_API_KEY not set")
    return key


def get_db_path() -> str:
    """Path to SQLite database file."""
    return os.environ.get("SERVERCRAFT_DB", "servercraft.db")
