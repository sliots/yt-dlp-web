from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request

from app.auth import TokenAuth, token_from_environment
from app.config_store import ConfigStore
from app.logs import LogBroadcaster, _redact, set_event_loop
from app.manager import DownloadManager
from app.paths import Paths
from app.routes.api import build_router
from app.routes.browser import build_browser_router
from app.routes.web import mount_frontend
from app.routes.ws import build_ws_router

logger = logging.getLogger("yt_dlp_web")
VERSION_FILE = Path(__file__).resolve().parent.parent / "VERSION"
VERSION = VERSION_FILE.read_text(encoding="utf-8").strip() if VERSION_FILE.exists() else "dev"

CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; "
    "script-src 'self'; connect-src 'self' ws: wss:; font-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _redact(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(_redact(v) if isinstance(v, str) else v for v in record.args)
        return True


def create_app(
    manager: DownloadManager,
    broadcaster: LogBroadcaster,
    auth: TokenAuth,
    *,
    autostart: bool = True,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI):
        set_event_loop(asyncio.get_running_loop())
        if autostart:
            await manager.auto_start()
        try:
            yield
        finally:
            await manager.shutdown()

    app = FastAPI(
        title="yt-dlp-web",
        version=VERSION,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        return response

    @app.get("/api/health")
    async def health():
        return {"status": "ok", "version": VERSION}

    app.include_router(build_router(manager, auth))
    app.include_router(build_ws_router(broadcaster, auth))
    app.include_router(build_browser_router(manager.paths.browser_vnc, auth))
    mount_frontend(app, manager.paths.web_dist)
    return app


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    for handler in logging.getLogger().handlers:
        handler.addFilter(RedactingFilter())

    auth = TokenAuth(token_from_environment())
    paths = Paths.from_env()
    paths.config_dir.mkdir(parents=True, exist_ok=True)
    store = ConfigStore(paths.config_file)
    broadcaster = LogBroadcaster(
        max_history=store.snapshot().general.log_max_history,
        log_path=paths.log_file,
    )
    broadcaster.install_log_handler("yt_dlp_web")
    manager = DownloadManager(store, paths, broadcaster)
    app = create_app(manager, broadcaster, auth)

    host = os.getenv("BIND_HOST", "0.0.0.0")  # nosec B104 - token auth is mandatory
    port = int(os.getenv("PORT", "8080"))
    logger.info("yt-dlp-web %s listening on %s:%d", VERSION, host, port)
    uvicorn.run(app, host=host, port=port, access_log=False, log_config=None)


if __name__ == "__main__":
    main()
