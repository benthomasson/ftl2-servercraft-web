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


def get_secret_key() -> str:
    key = os.environ.get("SECRET_KEY", "")
    if not key:
        raise RuntimeError("SECRET_KEY environment variable is required")
    return key


def get_google_client_id() -> str:
    val = os.environ.get("GOOGLE_CLIENT_ID", "")
    if not val:
        raise RuntimeError("GOOGLE_CLIENT_ID environment variable is required")
    return val


def get_google_client_secret() -> str:
    val = os.environ.get("GOOGLE_CLIENT_SECRET", "")
    if not val:
        raise RuntimeError("GOOGLE_CLIENT_SECRET environment variable is required")
    return val


def get_admin_email() -> str:
    return os.environ.get("SERVERCRAFT_ADMIN_EMAIL", "")


def get_allowed_emails() -> set[str]:
    val = os.environ.get("ALLOWED_EMAILS", "")
    if not val:
        return set()
    return {e.strip().lower() for e in val.split(",") if e.strip()}


def is_email_allowed(email: str) -> bool:
    email = email.strip().lower()
    allowed = get_allowed_emails()
    if not allowed:
        return False
    return email in allowed
