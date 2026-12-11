"""Authenticated WebSocket bridge from the web UI (noVNC) to the browser container's VNC port.

The browser container publishes no ports. Only yt-dlp-web can reach it on a private
Docker network, and every viewer must present APP_TOKEN.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status

from app.auth import TokenAuth

logger = logging.getLogger("yt_dlp_web")
MAX_VIEWERS = 2
CONNECT_TIMEOUT = 5
CHUNK = 64 * 1024


def build_browser_router(target: tuple[str, int] | None, auth: TokenAuth) -> APIRouter:
    router = APIRouter()
    viewers = 0

    @router.websocket("/ws/browser")
    async def browser_bridge(ws: WebSocket, token: str | None = None):
        nonlocal viewers
        if not await auth.require_websocket(ws, token):
            return
        if target is None:
            await ws.close(code=status.WS_1008_POLICY_VIOLATION, reason="browser not configured")
            return
        if viewers >= MAX_VIEWERS:
            await ws.close(code=status.WS_1013_TRY_AGAIN_LATER, reason="too many viewers")
            return

        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(*target), timeout=CONNECT_TIMEOUT
            )
        except (OSError, TimeoutError) as exc:
            logger.warning("无法连接浏览器容器 %s:%d：%s", target[0], target[1], exc)
            await ws.close(code=status.WS_1011_INTERNAL_ERROR, reason="browser unreachable")
            return

        subprotocol = "binary" if "binary" in ws.scope.get("subprotocols", []) else None
        await ws.accept(subprotocol=subprotocol)
        viewers += 1

        async def client_to_vnc() -> None:
            while True:
                message = await ws.receive()
                if message["type"] == "websocket.disconnect":
                    return
                data = message.get("bytes")
                if data is None:
                    text = message.get("text")
                    data = text.encode("latin-1", errors="ignore") if text else b""
                if data:
                    writer.write(data)
                    await writer.drain()

        async def vnc_to_client() -> None:
            while chunk := await reader.read(CHUNK):
                await ws.send_bytes(chunk)

        tasks = [asyncio.create_task(client_to_vnc()), asyncio.create_task(vnc_to_client())]
        try:
            _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(
                    asyncio.CancelledError, WebSocketDisconnect, OSError, RuntimeError
                ):
                    await task
        finally:
            viewers -= 1
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()
            with contextlib.suppress(RuntimeError, OSError):
                await ws.close()

    return router
