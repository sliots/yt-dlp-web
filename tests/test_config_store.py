from __future__ import annotations

import stat
import tomllib

import pytest
from pydantic import ValidationError

from app.config_store import ConfigStore, load_config_file
from app.migration import migrate
from app.models import ASMR_PATTERN, AppConfig, Rule, Subscription

LEGACY_ASMR = "(?i)(ASMR|安眠|KU100|asmr|Asmr)"
OLD_ID = "a82f1ec8-6f51-49ca-b313-870e2769421b"

V3 = f'''
schema_version = 3

[general]
proxy_url = "http://proxy:7890"
quiet_mode = true
filename_format = "%(title)s.%(ext)s"
cookies_source = "browser"
download_archive = "ignored.txt"

[download_limits]
normal_limit = 15
first_run_limit = 500

[[channels]]
channel_id = "{OLD_ID}"
folder_name = "Nene"
youtube_id = "kohakunene"
vid_type = "streams"
dl_type = "audio"
enabled = true
is_first = false
filter_enabled = false
title_filter = ""

[[channels]]
channel_id = "b42938e8-96fb-4328-ab7e-5a7753b5eca6"
folder_name = "Nene"
youtube_id = "kohakunene"
vid_type = "videos"
dl_type = "audio"
enabled = true
is_first = true
filter_enabled = true
title_filter = "{LEGACY_ASMR}"

[[channels]]
channel_id = "c42938e8-96fb-4328-ab7e-5a7753b5eca6"
folder_name = "Same"
youtube_id = "same"
vid_type = "videos"
dl_type = "video"
enabled = true
is_first = false

[[channels]]
channel_id = "d42938e8-96fb-4328-ab7e-5a7753b5eca6"
folder_name = "Same"
youtube_id = "@same"
vid_type = "streams"
dl_type = "video"
enabled = true
is_first = false

[[channels]]
channel_id = "e42938e8-96fb-4328-ab7e-5a7753b5eca6"
folder_name = "Other folder"
youtube_id = "same"
vid_type = "shorts"
dl_type = "audio"
enabled = false
is_first = false
'''


def test_migrates_v3_channels_into_subscriptions(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(V3, encoding="utf-8")

    config = load_config_file(path)

    assert config.general.proxy_url == "http://proxy:7890"
    assert config.general.normal_limit == 15
    assert config.general.first_run_limit == 500
    assert config.general.cookies_source == "browser"
    names = [(s.name, s.folder) for s in config.subscriptions]
    assert names == [("Nene", "Nene"), ("Same", "Same"), ("Other folder", "Other folder")]

    nene, same, other = config.subscriptions
    assert nene.id == OLD_ID
    assert nene.tabs == ["videos", "streams"]
    assert nene.first_run is True
    assert [(r.media, r.include, r.tabs) for r in nene.rules] == [
        ("audio", "", ["streams"]),
        ("audio", LEGACY_ASMR, ["videos"]),
    ]
    assert same.tabs == ["videos", "streams"]
    assert [(r.media, r.include, r.tabs) for r in same.rules] == [("video", "", [])]
    assert other.enabled is False
    assert other.rules[0].enabled is False

    saved = tomllib.loads(path.read_text(encoding="utf-8"))
    assert saved["schema_version"] == 4
    assert "channels" not in saved and "download_limits" not in saved
    assert "quiet_mode" not in saved["general"]
    assert list(tmp_path.glob("config.toml.pre-v4-*.bak"))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_v2_is_regex_becomes_asmr_rule():
    result = migrate({"channels": [{"folder_name": "A", "youtube_id": "a", "is_regex": True}]})
    sub = AppConfig.model_validate(result).subscriptions[0]
    assert sub.rules[0].include == ASMR_PATTERN


def test_invalid_config_is_backed_up_and_reset(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("schema_version = 4\n[general]\nnormal_limit = -1\n", encoding="utf-8")
    config = load_config_file(path)
    assert config.general.normal_limit == 20
    assert list(tmp_path.glob("config.toml.invalid-*.bak"))


def test_corrupt_config_is_backed_up(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("not = [valid", encoding="utf-8")
    load_config_file(path)
    assert list(tmp_path.glob("config.toml.corrupt-*.bak"))


def test_store_update_is_atomic_on_validation_error(tmp_path):
    store = ConfigStore(tmp_path / "config.toml")
    before = (tmp_path / "config.toml").read_bytes()

    def bad(config: AppConfig) -> None:
        config.general.normal_limit = 0

    with pytest.raises(ValidationError):
        store.update(bad)
    assert store.snapshot().general.normal_limit == 20
    assert (tmp_path / "config.toml").read_bytes() == before


def test_store_round_trip_keeps_subscriptions(tmp_path):
    store = ConfigStore(tmp_path / "config.toml")
    sub = Subscription(
        name="P",
        kind="playlist",
        url="PL" + "x" * 32,
        folder="P",
        rules=[Rule(media="video")],
    )
    store.update(lambda c: c.subscriptions.append(sub))
    reloaded = ConfigStore(tmp_path / "config.toml").snapshot()
    assert reloaded.subscriptions[0].url == "https://www.youtube.com/playlist?list=PL" + "x" * 32
    assert reloaded.subscriptions[0].tabs == []


def test_rule_validation():
    with pytest.raises(ValidationError):
        Rule(include="(")
    with pytest.raises(ValidationError):
        Rule(subfolder="../x")
    with pytest.raises(ValidationError):
        Subscription(name="A", url="@a", folder="A", tabs=[])
    with pytest.raises(ValidationError):
        Subscription(name="A", kind="channel", url="PL" + "x" * 32, folder="A")


def test_rule_tabs_are_limited_to_subscription_tabs():
    sub = Subscription(
        name="A", url="@a", folder="A", tabs=["videos"], rules=[Rule(tabs=["streams", "videos"])]
    )
    assert sub.rules[0].tabs == ["videos"]
