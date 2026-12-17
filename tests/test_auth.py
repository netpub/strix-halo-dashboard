import base64
from pathlib import Path

import anyio
import pytest
from fastapi.testclient import TestClient

from halo_dash.app import create_app
from halo_dash.config import Config, load_config


def _config(tmp_path: Path, **extra) -> Config:
    return Config(
        fixtures=True,
        direct_history_path=tmp_path / "direct.sqlite",
        static_dir=None,
        poll_interval_s=60,
        **extra,
    )


def test_open_without_auth(tmp_path: Path):
    with TestClient(create_app(_config(tmp_path))) as client:
        assert client.get("/api/snapshot").status_code == 200
        assert client.get("/").status_code == 200


def test_basic_auth_required(tmp_path: Path):
    app = create_app(_config(tmp_path, auth_user="admin", auth_password="s3cret:pw"))
    with TestClient(app) as client:
        for path in ("/", "/api/health", "/api/snapshot", "/api/requests", "/api/stream"):
            response = client.get(path)
            assert response.status_code == 401, path
            assert response.headers["www-authenticate"].startswith("Basic ")

        assert client.get("/api/snapshot", auth=("admin", "wrong")).status_code == 401
        assert client.get("/api/snapshot", auth=("other", "s3cret:pw")).status_code == 401
        assert client.get("/api/snapshot", headers={"Authorization": "Basic !!!"}).status_code == 401
        assert client.get("/api/snapshot", headers={"Authorization": "Bearer s3cret:pw"}).status_code == 401

        assert client.get("/api/snapshot", auth=("admin", "s3cret:pw")).status_code == 200
        assert client.get("/", auth=("admin", "s3cret:pw")).status_code == 200


def test_stream_with_basic_auth(tmp_path: Path):
    app = create_app(_config(tmp_path, auth_user="admin", auth_password="s3cret:pw"))
    good = "Basic " + base64.b64encode(b"admin:s3cret:pw").decode()
    assert anyio.run(_stream_status, app, good) == 200
    assert anyio.run(_stream_status, app, None) == 401


async def _stream_status(app, authorization: str | None) -> int:
    headers = [(b"authorization", authorization.encode())] if authorization else []
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/api/stream",
        "raw_path": b"/api/stream",
        "root_path": "",
        "query_string": b"",
        "headers": headers,
        "client": ("127.0.0.1", 1234),
        "server": ("testserver", 80),
    }
    status: list[int] = []

    async def receive():
        await anyio.sleep_forever()

    async with anyio.create_task_group() as tg:
        async def send(message):
            if message["type"] == "http.response.start":
                status.append(message["status"])
                tg.cancel_scope.cancel()

        tg.start_soon(app, scope, receive, send)
    return status[0]


def test_auth_from_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HALO_CONFIG", str(tmp_path / "missing.yaml"))
    monkeypatch.setenv("HALO_AUTH_USER", "admin")
    monkeypatch.setenv("HALO_AUTH_PASSWORD", "pw")
    config = load_config()
    assert (config.auth_user, config.auth_password) == ("admin", "pw")


def test_auth_from_yaml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    path = tmp_path / "config.yaml"
    path.write_text("auth:\n  user: admin\n  password: pw\n", encoding="utf-8")
    monkeypatch.delenv("HALO_AUTH_USER", raising=False)
    monkeypatch.delenv("HALO_AUTH_PASSWORD", raising=False)
    config = load_config(path)
    assert (config.auth_user, config.auth_password) == ("admin", "pw")


def test_auth_needs_both_values(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HALO_CONFIG", str(tmp_path / "missing.yaml"))
    monkeypatch.setenv("HALO_AUTH_USER", "admin")
    monkeypatch.delenv("HALO_AUTH_PASSWORD", raising=False)
    with pytest.raises(SystemExit):
        load_config()
