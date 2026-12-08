"""Configuration loaded from environment variables.

Every secret can alternatively be read from a file by appending ``_FILE`` to
the variable name (e.g. ``UI_PASSWORD_FILE=/run/secrets/ui_password``), which
works with Docker secrets.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


class ConfigError(ValueError):
    """Raised when the configuration is missing or invalid."""


@dataclass(frozen=True)
class Settings:
    doco_url: str
    api_key: str
    docker_context: str | None
    username: str
    password: str | None
    auth_disabled: bool
    refresh_seconds: int
    project_cache_seconds: int
    request_timeout: float


def _read(env: Mapping[str, str], name: str) -> str | None:
    """Return the value of ``name`` or the content of the file named by ``name_FILE``."""
    value = env.get(name)
    file_path = env.get(f"{name}_FILE")

    if value and file_path:
        raise ConfigError(f"set only one of {name} and {name}_FILE")

    if file_path:
        try:
            return Path(file_path).read_text(encoding="utf-8").strip()
        except OSError as err:
            raise ConfigError(f"cannot read {name}_FILE ({file_path}): {err}") from err

    return value.strip() if value else None


def _bool(env: Mapping[str, str], name: str, default: bool = False) -> bool:
    raw = env.get(name)
    if raw is None or raw == "":
        return default

    if raw.lower() in {"1", "true", "yes", "on"}:
        return True

    if raw.lower() in {"0", "false", "no", "off"}:
        return False

    raise ConfigError(f"{name} must be a boolean, got {raw!r}")


def _int(env: Mapping[str, str], name: str, default: int, minimum: int) -> int:
    raw = env.get(name)
    if raw is None or raw == "":
        return default

    try:
        value = int(raw)
    except ValueError as err:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from err

    if value < minimum:
        raise ConfigError(f"{name} must be at least {minimum}, got {raw!r}")

    return value


def _number(env: Mapping[str, str], name: str, default: float, minimum: float) -> float:
    raw = env.get(name)
    if raw is None or raw == "":
        return default

    try:
        value = float(raw)
    except ValueError as err:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from err

    if value < minimum:
        raise ConfigError(f"{name} must be at least {minimum}, got {raw!r}")

    return value


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env

    doco_url = (env.get("DOCO_URL") or "").strip().rstrip("/")
    if not doco_url:
        raise ConfigError("DOCO_URL is required, e.g. http://doco-cd:80")

    if not doco_url.startswith(("http://", "https://")):
        raise ConfigError("DOCO_URL must start with http:// or https://")

    api_key = _read(env, "DOCO_API_KEY")
    if not api_key:
        raise ConfigError("DOCO_API_KEY (or DOCO_API_KEY_FILE) is required")

    auth_disabled = _bool(env, "UI_AUTH_DISABLED")
    username = (env.get("UI_USERNAME") or "admin").strip()
    password = _read(env, "UI_PASSWORD")

    if not auth_disabled and not password:
        raise ConfigError(
            "UI_PASSWORD (or UI_PASSWORD_FILE) is required; "
            "set UI_AUTH_DISABLED=true to run without authentication"
        )

    return Settings(
        doco_url=doco_url,
        api_key=api_key,
        docker_context=(env.get("DOCO_CONTEXT") or "").strip() or None,
        username=username,
        password=password,
        auth_disabled=auth_disabled,
        refresh_seconds=_int(env, "REFRESH_SECONDS", 10, 0),
        project_cache_seconds=_int(env, "PROJECT_CACHE_SECONDS", 60, 0),
        request_timeout=_number(env, "DOCO_TIMEOUT_SECONDS", 10, 1),
    )
