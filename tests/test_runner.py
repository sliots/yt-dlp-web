from __future__ import annotations

import json
import shutil
import stat
import threading
import time
from pathlib import Path

import pytest

from app.models import Rule
from app.runner import Runner
from tests.conftest import make_paths, make_subscription


class Sink:
    def __init__(self) -> None:
        self.entries: list[tuple[str, str]] = []

    def broadcast_sync(self, level: str, message: str) -> None:
        self.entries.append((level, message))


@pytest.fixture
def fake_paths(tmp_path):
    script = tmp_path / "fake-yt-dlp"
    shutil.copy(Path(__file__).with_name("fake_ytdlp.py"), script)
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return make_paths(tmp_path, ytdlp_bin=str(script))


def run(fake_paths, general, monkeypatch, scenario, **sub_overrides):
    monkeypatch.setenv("FAKE_YTDLP_SCENARIO", scenario)
    progress: list[dict] = []
    runner = Runner(general, fake_paths, Sink(), on_progress=progress.append)
    sub = make_subscription(**sub_overrides)
    return runner.run_subscription(sub, 0, 1), progress


def test_success_counts_and_progress(fake_paths, general, monkeypatch, tmp_path):
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_YTDLP_LOG", str(log))
    result, progress = run(fake_paths, general, monkeypatch, "success")
    assert result.outcome == "success"
    assert len(result.tasks) == 4
    assert result.counters.downloaded == 4
    assert result.counters.archived == 4
    assert result.counters.filtered == 4
    assert any(p["percent"] == 100.0 for p in progress)
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert [c[c.index("-f") + 1] for c in calls] == ["bestvideo+bestaudio/best"] * 2 + [
        "bestaudio"
    ] * 2
    assert (fake_paths.download_root / "Alice").is_dir()


def test_member_only_is_success(fake_paths, general, monkeypatch):
    result, _ = run(fake_paths, general, monkeypatch, "member", rules=[Rule()])
    assert result.outcome == "success"
    assert result.counters.member_only == 2


def test_missing_tab_is_skipped_not_failed(fake_paths, general, monkeypatch):
    result, _ = run(fake_paths, general, monkeypatch, "tab_missing", rules=[Rule()])
    assert result.outcome == "success"
    assert [t.outcome for t in result.tasks] == ["success", "skipped"]
    assert "streams" in result.message


def test_error_and_warning(fake_paths, general, monkeypatch):
    error, _ = run(fake_paths, general, monkeypatch, "error", rules=[Rule()])
    assert error.outcome == "error"
    assert "403" in error.message
    warning, _ = run(fake_paths, general, monkeypatch, "warning", rules=[Rule()])
    assert warning.outcome == "warning"


def test_long_filename_retries_with_short_title(fake_paths, general, monkeypatch):
    result, _ = run(fake_paths, general, monkeypatch, "long_name", rules=[Rule()], tabs=["videos"])
    assert result.outcome == "warning"
    assert result.counters.downloaded == 1


def test_missing_binary(tmp_path, general):
    paths = make_paths(tmp_path, ytdlp_bin=str(tmp_path / "missing"))
    runner = Runner(general, paths, Sink())
    result = runner.run_subscription(make_subscription(rules=[Rule()], tabs=["videos"]), 0, 1)
    assert result.outcome == "error"
    assert "找不到 yt-dlp" in result.message


def test_stop_terminates_process(fake_paths, general, monkeypatch):
    monkeypatch.setenv("FAKE_YTDLP_SCENARIO", "slow")
    runner = Runner(general, fake_paths, Sink())
    sub = make_subscription(rules=[Rule()])
    threading.Timer(0.5, runner.request_stop).start()
    started = time.monotonic()
    results = runner.run([sub, make_subscription(id="22222222-2222-4222-8222-222222222222")])
    assert time.monotonic() - started < 10
    assert len(results) == 1
    assert results[0].outcome == "stopped"


def test_member_only_ids_are_collected(fake_paths, general, monkeypatch):
    result, _ = run(fake_paths, general, monkeypatch, "member", rules=[Rule()])
    assert result.member_ids == ["vid00000001"]
