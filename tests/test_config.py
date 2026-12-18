import subprocess
import sys
from pathlib import Path

import pytest

from ainegmcp.config import ConfigError, Settings, load_settings

TOKEN = "t" * 64
URL = "http://localhost:8000"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Isolate every test from the developer's shell and .env file."""
    for name in list(__import__("os").environ):
        if name.startswith("AINEG_"):
            monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)


def test_defaults_match_deployment_doc(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AINEG_PUBLIC_URL", URL)
    s = load_settings()
    assert s.db_path == Path("/data/ainegmcp.db")
    assert s.files_dir == Path("/data/files")
    assert (s.default_max_turns, s.rate_per_min, s.wait_max_s) == (50, 20, 60)
    assert (s.max_file_mb, s.room_quota_mb, s.total_quota_gb) == (20, 1024, 20)
    assert (s.ticket_ttl_s, s.file_ttl_days, s.closed_room_ttl_days) == (600, 7, 7)
    assert (s.turn_timeout_s, s.idle_timeout_s, s.max_rejected_proposals) == (600, 1800, 3)
    assert s.polite_hint is True
    assert s.max_turns_warning == 5
    assert s.log_level == "info"
    assert (s.host, s.port) == ("127.0.0.1", 8000)


def test_protocol_settings_reach_service_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    from ainegmcp.service import Limits

    monkeypatch.setenv("AINEG_PUBLIC_URL", URL)
    monkeypatch.setenv("AINEG_TURN_TIMEOUT_S", "120")
    monkeypatch.setenv("AINEG_IDLE_TIMEOUT_S", "900")
    monkeypatch.setenv("AINEG_MAX_REJECTED_PROPOSALS", "2")
    monkeypatch.setenv("AINEG_POLITE_HINT", "false")
    monkeypatch.setenv("AINEG_MAX_TURNS_WARNING", "0")
    p = Limits.from_settings(load_settings()).protocol
    assert (p.turn_timeout_s, p.idle_timeout_s, p.max_rejected_proposals) == (120, 900, 2)
    assert p.polite_hint is False
    assert p.max_turns_warning == 0


def test_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AINEG_PUBLIC_URL", "https://mcp.example.test/")
    monkeypatch.setenv("AINEG_WAIT_MAX_S", "30")
    monkeypatch.setenv("AINEG_LOG_LEVEL", "DEBUG")
    s = load_settings()
    assert s.wait_max_s == 30
    assert s.log_level == "debug"
    assert s.public_base_url == "https://mcp.example.test"


def test_reads_dotenv_file(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(f"AINEG_PUBLIC_URL={URL}\nAINEG_WAIT_MAX_S=30\n")
    assert load_settings().wait_max_s == 30


@pytest.mark.parametrize("value", [TOKEN, "short-secret-value", ""])
def test_old_access_token_stops_the_start(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    """ADR-012: a shared token left in the environment must not stay silently."""
    monkeypatch.setenv("AINEG_PUBLIC_URL", URL)
    monkeypatch.setenv("AINEG_ACCESS_TOKEN", value)
    with pytest.raises(ConfigError) as info:
        load_settings()
    assert "AINEG_ACCESS_TOKEN" in str(info.value)
    assert "adr-012" in str(info.value)
    if value:
        assert value not in str(info.value)


def test_old_access_token_in_dotenv_stops_the_start(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(f"AINEG_ACCESS_TOKEN={TOKEN}\nAINEG_PUBLIC_URL={URL}\n")
    with pytest.raises(ConfigError, match="AINEG_ACCESS_TOKEN"):
        load_settings()


@pytest.mark.parametrize(
    ("name", "value"),
    [("AINEG_PUBLIC_URL", "not-a-url"), ("AINEG_WAIT_MAX_S", "0"), ("AINEG_LOG_LEVEL", "loud")],
)
def test_invalid_values_fail(monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    monkeypatch.setenv("AINEG_PUBLIC_URL", URL)
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigError, match=name):
        load_settings()


def test_process_exits_with_old_access_token(tmp_path: Path) -> None:
    env = {"PATH": "/usr/bin:/bin", "AINEG_PUBLIC_URL": URL, "AINEG_ACCESS_TOKEN": TOKEN}
    result = subprocess.run(
        [sys.executable, "-m", "ainegmcp"], cwd=tmp_path, env=env, capture_output=True, text=True
    )
    assert result.returncode == 2
    assert "AINEG_ACCESS_TOKEN" in result.stderr and "adr-012" in result.stderr
    assert TOKEN not in result.stderr


def test_process_exits_without_public_url(tmp_path: Path) -> None:
    env = {"PATH": "/usr/bin:/bin"}
    result = subprocess.run(
        [sys.executable, "-m", "ainegmcp"], cwd=tmp_path, env=env, capture_output=True, text=True
    )
    assert result.returncode == 2
    assert "AINEG_PUBLIC_URL" in result.stderr


def test_settings_class_is_importable() -> None:
    assert Settings.model_config["env_prefix"] == "AINEG_"


def test_admin_token_is_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AINEG_PUBLIC_URL", URL)
    monkeypatch.setenv("AINEG_ADMIN_TOKEN", "")
    assert load_settings().admin_token is None


def test_admin_token_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    admin = "b" * 40
    monkeypatch.setenv("AINEG_PUBLIC_URL", URL)
    monkeypatch.setenv("AINEG_ADMIN_TOKEN", admin)
    s = load_settings()
    assert s.admin_token is not None and s.admin_token.get_secret_value() == admin
    assert admin not in repr(s)


@pytest.mark.parametrize("admin", ["short-admin-value", "  " + "x" * 30])
def test_bad_admin_token_fails_without_leaking_it(
    monkeypatch: pytest.MonkeyPatch, admin: str
) -> None:
    monkeypatch.setenv("AINEG_PUBLIC_URL", URL)
    monkeypatch.setenv("AINEG_ADMIN_TOKEN", admin)
    with pytest.raises(ConfigError) as info:
        load_settings()
    assert "AINEG_ADMIN_TOKEN" in str(info.value)
    assert admin not in str(info.value)


def test_forwarded_allow_ips_default_and_cidr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AINEG_PUBLIC_URL", URL)
    assert load_settings().forwarded_allow_ips == "127.0.0.1"
    monkeypatch.setenv("AINEG_FORWARDED_ALLOW_IPS", " 127.0.0.1 , 172.16.0.0/12 ")
    assert load_settings().forwarded_allow_ips == "127.0.0.1,172.16.0.0/12"


@pytest.mark.parametrize("value", ["*", "", "proxy.local", "127.0.0.1,10.0.0.0/33"])
def test_forwarded_allow_ips_rejects_bad_values(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("AINEG_PUBLIC_URL", URL)
    monkeypatch.setenv("AINEG_FORWARDED_ALLOW_IPS", value)
    with pytest.raises(ConfigError) as exc:
        load_settings()
    assert "AINEG_FORWARDED_ALLOW_IPS" in str(exc.value)


def test_main_passes_forwarded_allow_ips(monkeypatch: pytest.MonkeyPatch) -> None:
    import uvicorn

    from ainegmcp import __main__ as entry

    monkeypatch.setenv("AINEG_PUBLIC_URL", URL)
    monkeypatch.setenv("AINEG_FORWARDED_ALLOW_IPS", "172.16.0.0/12")
    monkeypatch.setenv("AINEG_DB_PATH", "test.db")
    monkeypatch.setenv("AINEG_FILES_DIR", "files")
    monkeypatch.setattr("sys.argv", ["ainegmcp"])
    seen: dict[str, object] = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: seen.update(kw))
    entry.main()
    assert seen["forwarded_allow_ips"] == "172.16.0.0/12"
    assert seen["proxy_headers"] is True
