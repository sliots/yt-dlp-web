from __future__ import annotations

import pytest

from app import discovery
from app.models import Rule
from tests.conftest import RULE_AUDIO, RULE_VIDEO, make_subscription

UC = "UC" + "c" * 22


def test_resolve_channel_detects_tabs(monkeypatch, general, paths):
    payload = {
        "channel": "Alice Ch",
        "channel_id": UC,
        "title": "Alice Ch",
        "entries": [
            {"url": "https://www.youtube.com/@alice/videos"},
            {"url": None, "title": "Alice Ch - Live", "_type": "playlist"},
            {"url": None, "title": "Alice Ch - Shorts", "_type": "playlist"},
        ],
    }
    calls = []
    monkeypatch.setattr(discovery, "run_listing", lambda cmd: calls.append(cmd) or payload)
    result = discovery.resolve_source("https://www.youtube.com/@alice/videos", general, paths)
    assert calls[0][-1] == "https://www.youtube.com/@alice"
    assert result["kind"] == "channel"
    assert result["channel_id"] == UC
    assert result["available_tabs"] == ["videos", "streams", "shorts"]
    assert result["suggested_folder"] == "Alice Ch"


def test_resolve_playlist(monkeypatch, general, paths):
    payload = {"title": "Sleep / Mix", "playlist_count": 42, "uploader": "Bob", "entries": []}
    monkeypatch.setattr(discovery, "run_listing", lambda cmd: payload)
    result = discovery.resolve_source("PL" + "a" * 32, general, paths)
    assert result["kind"] == "playlist"
    assert result["playlist_count"] == 42
    assert result["available_tabs"] is None
    assert result["suggested_folder"] == "Sleep Mix"


def test_preview_marks_overlap_with_video_priority(monkeypatch, general, paths):
    paths.archive_file.write_text("youtube v2\n", encoding="utf-8")
    entries = {
        "videos": [
            {"id": "v1", "title": "ASMR 歌枠"},
            {"id": "v2", "title": "ASMR only"},
            {"id": "v3", "title": "talk"},
        ],
        "streams": [{"id": "s1", "title": "歌枠 live", "live_status": "is_upcoming"}],
    }
    monkeypatch.setattr(
        discovery,
        "run_listing",
        lambda cmd: {"entries": entries[cmd[-1].rsplit("/", 1)[-1]]},
    )
    result = discovery.preview_subscription(make_subscription(), general, paths, 10)
    videos, streams = result["targets"]
    rows = {row["id"]: row for row in videos["items"]}
    assert rows["v1"]["matched_rule_ids"] == [RULE_VIDEO, RULE_AUDIO]
    assert rows["v1"]["winner_rule_id"] == RULE_VIDEO
    assert rows["v2"]["winner_rule_id"] == RULE_AUDIO
    assert rows["v2"]["archived"] is True
    assert rows["v3"]["winner_rule_id"] is None
    assert streams["items"][0]["live"] is True


def test_preview_respects_rule_tabs_and_reports_errors(monkeypatch, general, paths):
    def listing(cmd):
        if cmd[-1].endswith("/streams"):
            raise discovery.ListingError("no streams tab")
        return {"entries": [{"id": "v1", "title": "x"}]}

    monkeypatch.setattr(discovery, "run_listing", listing)
    sub = make_subscription(rules=[Rule(id=RULE_AUDIO, tabs=["streams"])])
    result = discovery.preview_subscription(sub, general, paths, 5)
    videos, streams = result["targets"]
    assert videos["items"][0]["matched_rule_ids"] == []
    assert streams["ok"] is False and streams["error"] == "no streams tab"
    assert result["ok"] is False


def test_run_listing_reports_last_error(tmp_path):
    script = tmp_path / "fail"
    script.write_text("#!/bin/sh\necho 'WARNING: x' >&2\necho 'ERROR: boom' >&2\nexit 1\n")
    script.chmod(0o755)
    with pytest.raises(discovery.ListingError, match="ERROR: boom"):
        discovery.run_listing([str(script)])
