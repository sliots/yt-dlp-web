"""Serve the built single-page frontend from web/dist."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

MISSING_BUILD = """<!doctype html><meta charset="utf-8"><title>yt-dlp-web</title>
<p>前端尚未构建。请在 <code>web/</code> 目录运行
<code>npm ci &amp;&amp; npm run build</code>。</p>"""


class SpaFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope):
        response = await super().get_response(path, scope)
        if path.startswith("assets/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "no-cache"
        return response


def mount_frontend(app: FastAPI, dist: Path) -> None:
    if (dist / "index.html").is_file():
        app.mount("/", SpaFiles(directory=dist, html=True), name="web")
        return

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    async def missing_build():
        return MISSING_BUILD
