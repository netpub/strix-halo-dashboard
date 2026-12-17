from __future__ import annotations

import asyncio
import base64
import binascii
import json
import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from halo_dash.collector import Collector
from halo_dash.config import Config


def create_app(config: Config) -> FastAPI:
    collector = Collector(config)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = asyncio.create_task(collector.run())
        try:
            yield
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            if collector.direct is not None:
                collector.direct.close()

    app = FastAPI(title="Local AI Monitoring", lifespan=lifespan)
    app.state.collector = collector

    if config.auth_user and config.auth_password:
        expected_user = config.auth_user.encode()
        expected_password = config.auth_password.encode()

        @app.middleware("http")
        async def basic_auth(request: Request, call_next):
            if _credentials_match(request.headers.get("authorization"), expected_user, expected_password):
                return await call_next(request)
            return Response(
                "Authentication required",
                status_code=401,
                headers={"WWW-Authenticate": 'Basic realm="halo-dash", charset="UTF-8"'},
            )

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "language": config.language}

    @app.get("/api/snapshot")
    def snapshot() -> dict:
        return collector.snapshot

    @app.get("/api/requests")
    def requests() -> dict:
        rows = collector.snapshot.get("requests") or []
        return {"requests": rows}

    @app.get("/api/stream")
    async def stream() -> StreamingResponse:
        async def events():
            last = ""
            ticks = 0
            while True:
                payload = json.dumps(collector.snapshot, ensure_ascii=False)
                if payload != last:
                    yield f"data: {payload}\n\n"
                    last = payload
                elif ticks % 40 == 0:
                    yield ": ping\n\n"
                ticks += 1
                await asyncio.sleep(0.25)

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    if config.static_dir is not None:
        app.mount("/", StaticFiles(directory=config.static_dir, html=True), name="web")
    else:
        @app.get("/")
        def missing_ui() -> HTMLResponse:
            return HTMLResponse(
                "<p>The UI is not built yet. Run <code>npm run build</code> in the web directory.</p>"
            )
    return app


def _credentials_match(header: str | None, user: bytes, password: bytes) -> bool:
    if not header:
        return False
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic":
        return False
    try:
        decoded = base64.b64decode(encoded.strip(), validate=True)
    except (binascii.Error, ValueError):
        return False
    given_user, sep, given_password = decoded.partition(b":")
    if not sep:
        return False
    user_ok = secrets.compare_digest(given_user, user)
    password_ok = secrets.compare_digest(given_password, password)
    return user_ok and password_ok
