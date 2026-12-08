import base64

from doco_ui import create_app
from doco_ui.doco_client import DocoClient


def test_requires_credentials(app):
    response = app.test_client().get("/")
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"].startswith("Basic")


def test_rejects_wrong_password(app):
    token = base64.b64encode(b"admin:wrong").decode()
    response = app.test_client().get("/", headers={"Authorization": f"Basic {token}"})
    assert response.status_code == 401


def test_static_assets_are_protected(app):
    assert app.test_client().get("/static/app.css").status_code == 401


def test_accepts_valid_credentials(http):
    assert http.get("/").status_code == 200


def test_healthz_is_public(app):
    response = app.test_client().get("/healthz")
    assert response.status_code == 200
    assert response.json == {"status": "ok"}


def test_auth_can_be_disabled(settings, doco):
    from dataclasses import replace

    s = replace(settings, auth_disabled=True, password=None)
    app = create_app(s, client=DocoClient(s.doco_url, s.api_key))
    assert app.test_client().get("/").status_code == 200
