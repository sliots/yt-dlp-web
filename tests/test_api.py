from __future__ import annotations

import stat
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.auth import TokenAuth
from app.config_store import ConfigStore
from app.logs import LogBroadcaster
from app.main import create_app
from app.manager import DownloadManager

TOKEN = "t" * 32
HEADERS = {"Authorization": f"Bearer {TOKEN}"}
PL = "PL" + "p" * 32
COOKIES = "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tvalue\n"


def draft(**overrides):
    value = {
        "name": "Alice",
        "url": "https://www.youtube.com/@alice/videos",
        "folder": "Alice",
        "tabs": ["videos", "streams"],
        "rules": [
            {"media": "audio", "include": "(?i)asmr"},
            {"media": "video", "include": "歌枠"},
        ],
    }
    value.update(overrides)
    return value


@pytest.fixture
def manager(paths):
    store = ConfigStore(paths.config_file)
    value = DownloadManager(store, paths, LogBroadcaster())
    value.start = AsyncMock(return_value={"ok": True})
    value.stop = AsyncMock(return_value={"ok": True})
    return value


@pytest.fixture
def client(manager):
    app = create_app(manager, LogBroadcaster(), TokenAuth(TOKEN), autostart=False)
    with TestClient(app) as test_client:
        test_client.headers.update(HEADERS)
        yield test_client


def create(client, **overrides) -> str:
    response = client.post("/api/v1/subscriptions", json=draft(**overrides))
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_auth_required(client):
    assert client.get("/api/health").status_code == 200
    response = client.get("/api/v1/status", headers={"Authorization": "Bearer wrong"})
    assert response.status_code == 401
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/logs?token=wrong") as ws:
            ws.receive_json()


def test_security_headers_and_missing_frontend(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "script-src 'self'" in response.headers["content-security-policy"]
    assert "npm run build" in response.text


def test_create_and_list_subscription(client, manager):
    sub_id = create(client)
    items = client.get("/api/v1/subscriptions").json()["items"]
    assert len(items) == 1
    item = items[0]
    assert item["id"] == sub_id
    assert item["kind"] == "channel"
    assert item["url"] == "https://www.youtube.com/@alice"
    assert [r["media"] for r in item["rules"]] == ["audio", "video"]
    assert all(r["id"] for r in item["rules"])
    assert item["runtime"] == {"state": "idle"}
    assert item["members_only"] == "skip"
    assert item["known_members"] == 0
    assert item["output_path"].endswith("/downloads/Alice")
    assert stat.S_IMODE(manager.paths.config_file.stat().st_mode) == 0o600


def test_same_source_with_different_rules_is_allowed(client):
    first = create(client)
    second = create(client, name="Alice video", folder="Alice", rules=[{"media": "video"}])
    items = {item["id"]: item for item in client.get("/api/v1/subscriptions").json()["items"]}
    assert items[first]["same_source"] == [second]
    assert items[second]["same_folder"] == [first]


def test_playlist_subscription(client):
    sub_id = create(
        client, name="Mix", url=f"https://www.youtube.com/watch?v=x&list={PL}", folder="Mix"
    )
    item = client.get("/api/v1/subscriptions").json()["items"][0]
    assert item["id"] == sub_id
    assert item["kind"] == "playlist"
    assert item["tabs"] == []
    assert item["playlist_newest"] == "end"


def test_validation_errors_point_at_fields(client):
    bad_regex = draft(rules=[{"media": "audio"}, {"media": "video", "include": "("}])
    response = client.post("/api/v1/subscriptions", json=bad_regex)
    assert response.status_code == 422
    locs = [error["loc"] for error in response.json()["detail"]]
    assert ["body", "rules", 1, "include"] in locs

    response = client.post("/api/v1/subscriptions", json=draft(url="https://example.com/x"))
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "url"]

    response = client.post("/api/v1/subscriptions", json=draft(folder="../etc"))
    assert response.json()["detail"][0]["loc"] == ["body", "folder"]

    response = client.post("/api/v1/subscriptions", json=draft(rules=[]))
    assert response.status_code == 422


def test_update_keeps_rule_ids(client):
    sub_id = create(client)
    item = client.get("/api/v1/subscriptions").json()["items"][0]
    rules = item["rules"]
    rules[0]["include"] = "(?i)sleep"
    body = draft(rules=rules, enabled=False, members_only="download")
    response = client.put(f"/api/v1/subscriptions/{sub_id}", json=body)
    assert response.status_code == 200, response.text
    updated = response.json()["items"][0]
    assert updated["enabled"] is False
    assert updated["members_only"] == "download"
    assert [r["id"] for r in updated["rules"]] == [r["id"] for r in rules]
    assert updated["rules"][0]["include"] == "(?i)sleep"
    assert client.put("/api/v1/subscriptions/nope", json=body).status_code == 404


def test_order_bulk_and_delete(client):
    a = create(client, name="A", folder="A")
    b = create(client, name="B", folder="B")
    c = create(client, name="C", folder="C")
    response = client.put("/api/v1/subscriptions/order", json={"ids": [c, a, b]})
    assert [i["id"] for i in response.json()["items"]] == [c, a, b]
    assert client.put("/api/v1/subscriptions/order", json={"ids": [c, a]}).status_code == 409
    assert client.put("/api/v1/subscriptions/order", json={"ids": [c, a, a]}).status_code == 409

    response = client.post("/api/v1/subscriptions/bulk", json={"action": "disable", "ids": [a, b]})
    assert [i["enabled"] for i in response.json()["items"]] == [True, False, False]
    response = client.post(
        "/api/v1/subscriptions/bulk", json={"action": "first_run_off", "ids": [c]}
    )
    assert response.json()["items"][0]["first_run"] is False
    response = client.post("/api/v1/subscriptions/bulk", json={"action": "delete", "ids": [a, c]})
    assert [i["id"] for i in response.json()["items"]] == [b]
    bad = client.post("/api/v1/subscriptions/bulk", json={"action": "delete", "ids": ["x"]})
    assert bad.status_code == 404

    assert client.delete(f"/api/v1/subscriptions/{b}").json()["items"] == []
    assert client.delete(f"/api/v1/subscriptions/{b}").status_code == 404


def test_runs(client, manager):
    a = create(client)
    assert client.post("/api/v1/runs", json={"mode": "once"}).json() == {"ok": True}
    manager.start.assert_awaited_with("once", None)
    client.post("/api/v1/runs", json={"mode": "selected", "subscription_ids": [a]})
    manager.start.assert_awaited_with("selected", [a])
    missing = client.post("/api/v1/runs", json={"mode": "selected", "subscription_ids": ["x"]})
    assert missing.status_code == 404
    client.post("/api/v1/subscriptions/bulk", json={"action": "disable", "ids": [a]})
    disabled = client.post("/api/v1/runs", json={"mode": "selected", "subscription_ids": [a]})
    assert disabled.status_code == 409
    assert client.post("/api/v1/runs/stop").json() == {"ok": True}
    assert client.post("/api/v1/runs", json={"mode": "bad"}).status_code == 422


def test_status_shape(client):
    status = client.get("/api/v1/status").json()
    assert status["state"] == "idle"
    assert {"progress", "next_run_at", "current_run", "last_run"} <= set(status)


def test_settings_patch(client):
    response = client.patch("/api/v1/settings", json={"normal_limit": 5, "proxy_url": " http://p "})
    assert response.status_code == 200
    general = response.json()["general"]
    assert general["normal_limit"] == 5
    assert general["proxy_url"] == "http://p"
    assert general["wait_time_minutes"] == 360
    bad = client.patch("/api/v1/settings", json={"sleep_time": "soon"})
    assert bad.status_code == 422
    assert bad.json()["detail"][0]["loc"][-1] == "sleep_time"
    settings = client.get("/api/v1/settings").json()
    assert settings["general"]["normal_limit"] == 5
    assert settings["paths"]["download_root"].endswith("downloads")


def test_cookies(client, manager):
    assert client.get("/api/v1/settings").json()["cookies_file_exists"] is False
    assert client.post("/api/v1/cookies/text", json={"content": "nope"}).status_code == 422
    response = client.post("/api/v1/cookies/text", json={"content": COOKIES})
    assert response.json()["cookies_file_exists"] is True
    assert stat.S_IMODE(manager.paths.cookies_file.stat().st_mode) == 0o600
    upload = client.post(
        "/api/v1/cookies", files={"file": ("c.txt", COOKIES.encode(), "text/plain")}
    )
    assert upload.status_code == 200


def test_resolve_and_preview(client, manager):
    manager.resolve = AsyncMock(return_value={"ok": True, "kind": "channel"})
    assert client.post("/api/v1/sources/resolve", json={"input": "@a"}).json()["ok"] is True

    async def bad(value):
        raise ValueError("仅支持 YouTube")

    manager.resolve = bad
    response = client.post("/api/v1/sources/resolve", json={"input": "https://x.com"})
    assert response.status_code == 422

    manager.preview = AsyncMock(return_value={"ok": True, "targets": []})
    response = client.post("/api/v1/preview", json={"subscription": draft(), "limit": 5})
    assert response.json() == {"ok": True, "targets": []}
    sub, limit = manager.preview.await_args.args
    assert sub.url == "https://www.youtube.com/@alice"
    assert limit == 5
