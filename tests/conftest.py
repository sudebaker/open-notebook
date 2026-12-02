"""
Pytest configuration file.

This file ensures that the project root is in the Python path,
allowing tests to import from the api and open_notebook modules.
"""

import sys
from pathlib import Path

# Load environment variables from .env file
# This must be done BEFORE any imports that depend on environment variables
from dotenv import load_dotenv

# Load .env file from project root
dotenv_path = Path(__file__).parent.parent / ".env"
if dotenv_path.exists():
    load_dotenv(dotenv_path)
    print(f"Loaded environment variables from {dotenv_path}")
else:
    print(f"Warning: .env file not found at {dotenv_path}")

# Add the project root to the Python path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

import pytest  # noqa: E402

from open_notebook.domain.user import User  # noqa: E402


@pytest.fixture
def default_user() -> User:
    return User(
        id="user:test",
        username="test-user",
        password_hash="pbkdf2v1$1$00$00",
        role="admin",
        status="active",
    )


@pytest.fixture
def member_user() -> User:
    return User(
        id="user:member",
        username="test-member",
        password_hash="pbkdf2v1$1$00$00",
        role="member",
        status="active",
    )


@pytest.fixture(autouse=True)
def authenticate_default_user(default_user):
    """Keep the API tests focused on their own subject, not on signing in.

    Tests that exercise the real dependency request ``no_auth_override`` or
    ``auth_as`` instead of relying on this synthetic session.
    """
    from api.auth import clear_session_cache, get_current_user
    from api.main import app

    clear_session_cache()
    app.dependency_overrides[get_current_user] = lambda: default_user
    yield
    app.dependency_overrides.pop(get_current_user, None)
    clear_session_cache()


@pytest.fixture
def no_auth_override():
    """Remove the synthetic session so the real dependency runs."""
    from api.auth import get_current_user
    from api.main import app

    previous = app.dependency_overrides.pop(get_current_user, None)
    yield
    if previous is not None:
        app.dependency_overrides[get_current_user] = previous


@pytest.fixture
def auth_as():
    """Authenticate a test as an explicit user instead of the default admin."""
    from api.auth import get_current_user
    from api.main import app

    def _as(user):
        app.dependency_overrides[get_current_user] = lambda: user

    return _as
