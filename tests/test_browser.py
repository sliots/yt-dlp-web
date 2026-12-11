from __future__ import annotations

import socket
import sqlite3
import threading
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.auth import TokenAuth
from app.browser_cookies import effective_cookie_settings, find_cookie_db
from app.models import GeneralSettings
from app.routes.browser import build_browser_router

TOKEN = "t" * 32


def make_live_firefox_db(profile: Path) -> sqlite3.Connection:
    profile.mkdir(parents=True)
    conn = sqlite3.connect(profile / "cookies.sqlite")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute("CREATE TABLE moz_cookies (name TEXT, value TEXT)")
    conn.commit()
    conn.execute("INSERT INTO moz_cookies VALUES ('SID', 'fresh-login')")
    conn.commit()
    return conn  # kept open so the row stays only in the WAL


def test_snapshot_includes_cookies_still_in_wal(tmp_path):
    profile = tmp_path / "profile"
    live = make_live_firefox_db(profile)
    try:
        assert (profile / "cookies.sqlite-wal").stat().st_size > 0
        general = GeneralSettings(
            cookies_source="browser",
            cookies_browser="firefox",
            cookies_browser_profile=str(profile),
        )
        with effective_cookie_settings(general) as effective:
            snapshot = Path(effective.cookies_browser_profile)
            assert snapshot != profile
            db = snapshot / "cookies.sqlite"
            assert not (snapshot / "cookies.sqlite-wal").exists()
            copy = sqlite3.connect(db)
            assert copy.execute("SELECT value FROM moz_cookies").fetchall() == [("fresh-login",)]
            copy.close()
        assert not snapshot.exists()
        assert live.execute("SELECT count(*) FROM moz_cookies").fetchone() == (1,)
    finally:
        live.close()


def test_snapshot_is_skipped_when_not_applicable(tmp_path):
    for general in (
        GeneralSettings(cookies_source="file"),
        GeneralSettings(
            cookies_source="browser", cookies_browser="chrome", cookies_browser_profile="/x"
        ),
        GeneralSettings(
            cookies_source="browser", cookies_browser_profile=str(tmp_path / "missing")
        ),
    ):
        with effective_cookie_settings(general) as effective:
            assert effective is general


def test_find_cookie_db_in_profiles_dir(tmp_path):
    (tmp_path / "abc.default").mkdir()
    (tmp_path / "abc.default" / "cookies.sqlite").write_bytes(b"")
    assert find_cookie_db(tmp_path) == tmp_path / "abc.default" / "cookies.sqlite"


@pytest.fixture
def echo_server():
    server = socket.create_server(("127.0.0.1", 0))
    port = server.getsockname()[1]

    def serve():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            conn.sendall(b"RFB 003.008\n")
            while data := conn.recv(1024):
                conn.sendall(data.upper())
            conn.close()

    threading.Thread(target=serve, daemon=True).start()
    yield port
    server.close()


def client_for(target):
    app = FastAPI()
    app.include_router(build_browser_router(target, TokenAuth(TOKEN)))
    return TestClient(app)


def test_bridge_relays_bytes(echo_server):
    client = client_for(("127.0.0.1", echo_server))
    with client.websocket_connect(f"/ws/browser?token={TOKEN}", subprotocols=["binary"]) as ws:
        assert ws.accepted_subprotocol == "binary"
        assert ws.receive_bytes() == b"RFB 003.008\n"
        ws.send_bytes(b"hello")
        assert ws.receive_bytes() == b"HELLO"


def test_bridge_requires_token_and_target(echo_server):
    with pytest.raises(WebSocketDisconnect):
        with client_for(("127.0.0.1", echo_server)).websocket_connect(
            "/ws/browser?token=bad"
        ) as ws:
            ws.receive_bytes()
    with pytest.raises(WebSocketDisconnect):
        with client_for(None).websocket_connect(f"/ws/browser?token={TOKEN}") as ws:
            ws.receive_bytes()


def test_bridge_unreachable_target():
    free = socket.create_server(("127.0.0.1", 0))
    port = free.getsockname()[1]
    free.close()
    with pytest.raises(WebSocketDisconnect):
        with client_for(("127.0.0.1", port)).websocket_connect(f"/ws/browser?token={TOKEN}") as ws:
            ws.receive_bytes()
