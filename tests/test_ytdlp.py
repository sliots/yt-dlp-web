from __future__ import annotations

import pytest
from yt_dlp.utils import match_str

from app.models import Rule
from app.ytdlp import (
    DONE_MARKER,
    build_tasks,
    download_command,
    match_filter,
    network_args,
    parse_line,
)
from tests.conftest import RULE_AUDIO, RULE_VIDEO, make_subscription

PL = "PL" + "x" * 32


def test_video_rules_run_before_audio_rules(general, paths):
    tasks = build_tasks(make_subscription(), general, paths)
    assert [(t.rule_id, t.tab) for t in tasks] == [
        (RULE_VIDEO, "videos"),
        (RULE_VIDEO, "streams"),
        (RULE_AUDIO, "videos"),
        (RULE_AUDIO, "streams"),
    ]
    assert tasks[0].url == "https://www.youtube.com/@alice/videos"
    assert tasks[0].playlist_items == "1:20"


def test_rule_tabs_subfolder_and_disabled_rules(general, paths):
    sub = make_subscription(
        rules=[
            Rule(media="audio", tabs=["streams"], subfolder="live"),
            Rule(media="video", enabled=False),
        ]
    )
    tasks = build_tasks(sub, general, paths)
    assert len(tasks) == 1
    assert tasks[0].tab == "streams"
    assert tasks[0].output_dir == paths.download_root / "Alice" / "live"


def test_first_run_and_playlist_limits(general, paths):
    sub = make_subscription(first_run=True)
    assert build_tasks(sub, general, paths)[0].playlist_items == "1:99999"

    playlist = make_subscription(kind="playlist", url=PL, tabs=[], rules=[Rule()])
    task = build_tasks(playlist, general, paths)[0]
    assert task.tab is None
    assert task.url == f"https://www.youtube.com/playlist?list={PL}"
    assert task.playlist_items == "-20:"

    newest_first = make_subscription(
        kind="playlist", url=PL, tabs=[], playlist_newest="start", rules=[Rule()]
    )
    assert build_tasks(newest_first, general, paths)[0].playlist_items == "1:20"


@pytest.mark.parametrize(
    ("include", "exclude", "title", "expected"),
    [
        ("", "", "anything", True),
        (r"(?i)asmr", "", "My ASMR", True),
        (r"(?i)asmr", "", "Singing", False),
        (r"(?i)asmr", "実写", "ASMR 実写", False),
        (r"A & B", "", "A & B night", True),
        (r'"quoted"', "", 'a "quoted" title', True),
        (r"(?i)(ASMR|安眠|KU100)", r"切り抜き|clip", "【KU100】安眠 clip", False),
    ],
)
def test_match_filter_is_understood_by_yt_dlp(include, exclude, title, expected):
    info = {"title": title, "is_live": False, "live_status": "not_live"}
    assert match_str(match_filter(include, exclude), info) is expected


def test_match_filter_skips_live_and_upcoming():
    expr = match_filter("", "")
    assert match_str(expr, {"title": "x", "is_live": True, "live_status": "is_live"}) is False
    assert match_str(expr, {"title": "x", "is_live": False, "live_status": "is_upcoming"}) is False


def test_download_command(general, paths):
    task = build_tasks(make_subscription(), general, paths)[0]
    cmd = download_command(task, general, paths)
    assert cmd[0] == "yt-dlp"
    assert cmd[-2:] == ["--", "https://www.youtube.com/@alice/videos"]
    assert cmd[cmd.index("-f") + 1] == "bestvideo+bestaudio/best"
    assert cmd[cmd.index("--download-archive") + 1] == str(paths.archive_file)
    assert cmd[cmd.index("-o") + 1].startswith(str(paths.download_root / "Alice"))
    assert f"after_move:{DONE_MARKER} %(id)s %(filepath)s" in cmd
    assert "--cookies" not in cmd and "--ffmpeg-location" not in cmd

    fallback = download_command(task, general, paths, fallback_short_title=True)
    assert "safe_title" in fallback[fallback.index("-o") + 1]


def test_network_args(general, paths):
    browser = general.model_copy(
        update={
            "cookies_source": "browser",
            "cookies_browser_profile": "/p",
            "po_token_enabled": True,
            "proxy_url": "http://proxy",
        }
    )
    args = network_args(browser, paths)
    assert args[:2] == ["--cookies-from-browser", "firefox:/p"]
    assert "youtubepot-bgutilhttp:base_url=http://bgutil-provider:4416" in args
    assert not any(a.startswith("youtube:player_client") for a in args)
    pinned = network_args(browser.model_copy(update={"youtube_player_client": "tv,web"}), paths)
    assert "youtube:player_client=tv,web" in pinned
    assert args[-2:] == ["--proxy", "http://proxy"]
    file_args = network_args(general.model_copy(update={"cookies_source": "file"}), paths)
    assert file_args == ["--cookies", str(paths.cookies_file)]


@pytest.mark.parametrize(
    ("line", "kind"),
    [
        (f"{DONE_MARKER} abc /downloads/a.m4a", "done"),
        ("[download]  42.5% of 10MiB", "progress"),
        ("[download] abc: has already been recorded in the archive", "archived"),
        ("[download] x does not pass filter (title~=a), skipping ..", "filtered"),
        ("[download] 20200101 upload date is not in range 20210101 to 99991231", "filtered"),
        (
            "ERROR: [youtube] abc: Join this channel to get access to members-only content",
            "member_only",
        ),
        ("ERROR: [youtube:tab] @a: This channel does not have a streams tab", "tab_missing"),
        ("ERROR: unable to download video data: HTTP Error 403: Forbidden", "error"),
        ("WARNING: [youtube] n challenge solving failed. Error solving", "warning"),
        ("WARNING: Cannot update utime of file", "detail"),
        ("[youtube] abc: Downloading webpage", "detail"),
        ("[Merger] Merging formats into x.mkv", "notice"),
    ],
)
def test_parse_line(line, kind):
    assert parse_line(line).kind == kind


def test_parse_line_details():
    done = parse_line(f"{DONE_MARKER} abc /d/a b.m4a")
    assert (done.detail, done.text) == ("abc", "/d/a b.m4a")
    assert parse_line("[download]  42.5% of 1MiB").percent == 42.5
    assert parse_line("ERROR: x: This channel does not have a shorts tab").detail == "shorts"


def test_members_only_filter_skips_flat_entries_without_requests():
    expr = match_filter("", "", skip_members=True, skip_ids=["abcdefghijk", "bad id"])
    assert "bad id" not in expr
    flat_member = {"id": "x1234567890", "title": "t", "availability": "subscriber_only"}
    flat_public = {"id": "x1234567891", "title": "t"}
    known = {"id": "abcdefghijk", "title": "t"}
    assert match_str(expr, flat_member, incomplete=True) is False
    assert match_str(expr, flat_public, incomplete=True) is True
    assert match_str(expr, known, incomplete=True) is False
    full = {**flat_public, "availability": "public", "is_live": False, "live_status": "not_live"}
    assert match_str(expr, full) is True
    assert "availability" not in match_filter("", "")


def test_members_only_setting_controls_tasks(general, paths):
    skip = build_tasks(make_subscription(), general, paths, {"abcdefghijk"})[0]
    assert skip.skip_members is True and skip.skip_ids == ("abcdefghijk",)
    cmd = download_command(skip, general, paths)
    assert "availability!=subscriber_only" in cmd[cmd.index("--match-filters") + 1]

    download = make_subscription(members_only="download")
    task = build_tasks(download, general, paths, {"abcdefghijk"})[0]
    assert task.skip_members is False and task.skip_ids == ()
    cmd = download_command(task, general, paths)
    assert "availability" not in cmd[cmd.index("--match-filters") + 1]


def test_member_only_line_keeps_video_id():
    line = "ERROR: [youtube] DSJNosQwrBc: Join this channel to get access to members-only content"
    assert parse_line(line).detail == "DSJNosQwrBc"
