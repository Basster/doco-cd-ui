"""doco-cd UI: a small, read-only web UI for doco-cd."""

from __future__ import annotations

from flask import Flask, Response

from .auth import init_auth
from .config import ConfigError, Settings, load_settings
from .doco_client import DocoClient
from .formatting import register_filters
from .managed import ManagedProjectDetector
from .views import bp

__all__ = ["create_app"]

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)


def create_app(settings: Settings | None = None, client: DocoClient | None = None) -> Flask:
    if settings is None:
        try:
            settings = load_settings()
        except ConfigError as err:
            # Exit with a readable message instead of a traceback.
            raise SystemExit(f"doco-cd-ui configuration error: {err}") from None

    app = Flask(__name__)
    client = client or DocoClient(
        base_url=settings.doco_url,
        api_key=settings.api_key,
        docker_context=settings.docker_context,
        timeout=settings.request_timeout,
    )
    app.extensions["doco_client"] = client
    app.extensions["managed_detector"] = ManagedProjectDetector(
        client.project, ttl=settings.project_cache_seconds
    )

    init_auth(app, settings)
    register_filters(app)
    app.register_blueprint(bp)

    @app.context_processor
    def inject_settings() -> dict:
        return {
            "refresh_seconds": settings.refresh_seconds,
            "docker_context": settings.docker_context,
            "doco_url": settings.doco_url,
        }

    @app.after_request
    def security_headers(response: Response) -> Response:
        response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        if response.mimetype == "text/html":
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    return app
