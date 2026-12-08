import pytest

from doco_ui.config import ConfigError, load_settings

BASE = {"DOCO_URL": "http://doco-cd:80/", "DOCO_API_KEY": "key", "UI_PASSWORD": "pw"}


def test_defaults():
    s = load_settings(BASE)
    assert s.doco_url == "http://doco-cd:80"
    assert s.username == "admin"
    assert s.refresh_seconds == 10
    assert s.project_cache_seconds == 60
    assert s.docker_context is None
    assert not s.auth_disabled


@pytest.mark.parametrize("missing", ["DOCO_URL", "DOCO_API_KEY", "UI_PASSWORD"])
def test_required(missing):
    env = {k: v for k, v in BASE.items() if k != missing}
    with pytest.raises(ConfigError, match=missing):
        load_settings(env)


def test_password_optional_when_auth_disabled():
    env = {"DOCO_URL": "http://x", "DOCO_API_KEY": "k", "UI_AUTH_DISABLED": "true"}
    assert load_settings(env).auth_disabled


def test_file_variants(tmp_path):
    key = tmp_path / "key"
    key.write_text("from-file\n")
    pw = tmp_path / "pw"
    pw.write_text("pw-file")
    env = {"DOCO_URL": "http://x", "DOCO_API_KEY_FILE": str(key), "UI_PASSWORD_FILE": str(pw)}
    s = load_settings(env)
    assert s.api_key == "from-file"
    assert s.password == "pw-file"


def test_value_and_file_conflict(tmp_path):
    f = tmp_path / "k"
    f.write_text("x")
    with pytest.raises(ConfigError, match="only one"):
        load_settings({**BASE, "DOCO_API_KEY_FILE": str(f)})


def test_invalid_url_and_numbers():
    with pytest.raises(ConfigError, match="http"):
        load_settings({**BASE, "DOCO_URL": "doco-cd:80"})
    with pytest.raises(ConfigError, match="REFRESH_SECONDS"):
        load_settings({**BASE, "REFRESH_SECONDS": "soon"})
    # Fractional seconds are rejected, not silently truncated.
    with pytest.raises(ConfigError, match="REFRESH_SECONDS"):
        load_settings({**BASE, "REFRESH_SECONDS": "2.5"})
    with pytest.raises(ConfigError, match="PROJECT_CACHE_SECONDS"):
        load_settings({**BASE, "PROJECT_CACHE_SECONDS": "-1"})
    with pytest.raises(ConfigError, match="UI_AUTH_DISABLED"):
        load_settings({**BASE, "UI_AUTH_DISABLED": "maybe"})


def test_project_cache_seconds():
    assert load_settings({**BASE, "PROJECT_CACHE_SECONDS": "300"}).project_cache_seconds == 300
    assert load_settings({**BASE, "PROJECT_CACHE_SECONDS": "0"}).project_cache_seconds == 0
