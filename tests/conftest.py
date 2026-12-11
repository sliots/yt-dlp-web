from __future__ import annotations

from pathlib import Path

import pytest

from app.models import GeneralSettings, Rule, Subscription
from app.paths import Paths

SUB_A = "11111111-1111-4111-8111-111111111111"
SUB_B = "22222222-2222-4222-8222-222222222222"
RULE_VIDEO = "33333333-3333-4333-8333-333333333333"
RULE_AUDIO = "44444444-4444-4444-8444-444444444444"


def make_paths(root: Path, **overrides) -> Paths:
    values = {
        "config_dir": root / "config",
        "download_root": root / "downloads",
        "archive_file": root / "config" / "archive.txt",
        "cookies_file": root / "config" / "cookies.txt",
        "ytdlp_bin": "yt-dlp",
        "ffmpeg_dir": None,
        "plugin_dir": root / "plugins",
        "web_dist": root / "dist",
        "self_update_enabled": False,
    }
    values.update(overrides)
    (root / "config").mkdir(parents=True, exist_ok=True)
    return Paths(**values)


@pytest.fixture
def paths(tmp_path) -> Paths:
    return make_paths(tmp_path)


@pytest.fixture
def general() -> GeneralSettings:
    return GeneralSettings(sleep_time="0s", cookies_source="none", po_token_enabled=False)


def make_subscription(**overrides) -> Subscription:
    values = {
        "id": SUB_A,
        "name": "Alice",
        "kind": "channel",
        "url": "https://www.youtube.com/@alice",
        "folder": "Alice",
        "tabs": ["videos", "streams"],
        "first_run": False,
        "rules": [
            Rule(id=RULE_AUDIO, media="audio", include=r"(?i)asmr"),
            Rule(id=RULE_VIDEO, media="video", include="歌枠"),
        ],
    }
    values.update(overrides)
    return Subscription.model_validate(values)
