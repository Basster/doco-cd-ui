"""HTTP Basic Auth for the whole UI (except the liveness endpoint)."""

from __future__ import annotations

import hmac

from flask import Flask, Response, request

from .config import Settings

PUBLIC_ENDPOINTS = {"ui.healthz"}


def _equal(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def init_auth(app: Flask, settings: Settings) -> None:
    if settings.auth_disabled:
        app.logger.warning("UI authentication is disabled (UI_AUTH_DISABLED=true)")
        return

    assert settings.password is not None  # noqa: S101 - guaranteed by load_settings

    @app.before_request
    def require_basic_auth() -> Response | None:
        if request.endpoint in PUBLIC_ENDPOINTS:
            return None

        auth = request.authorization
        if (
            auth is not None
            and auth.type == "basic"
            and _equal(auth.username or "", settings.username)
            and _equal(auth.password or "", settings.password)
        ):
            return None

        return Response(
            "Authentication required",
            status=401,
            headers={"WWW-Authenticate": 'Basic realm="doco-cd UI", charset="UTF-8"'},
        )
