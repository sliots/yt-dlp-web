"""Pure helpers that turn subscriptions into yt-dlp argument lists and parse its output."""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from app.models import GeneralSettings, MediaType, Rule, Subscription
from app.paths import Paths
from app.sources import canonical_source

DONE_MARKER = "[ytdlw:done]"
TITLE_BYTE_LIMIT = 160
FALLBACK_TITLE_BYTE_LIMIT = 120
TITLE_FIELD_RE = re.compile(r"%\(title\)(?:\.(\d+)B|s)")
SAFE_TITLE_SUFFIX_RE = (
    r"\s*(?:[【\[][^】\]]*(?:Ear\s*Cleaning|VTuber|for\s*Sleep|オノマトペ|心情代弁|"
    r"吐息|耳ふー|指かき|タッピング)[^】\]]*[】\]])(?:\s*[【\[][^】\]]*[】\]])*\s*$"
)
FORMATS: dict[MediaType, str] = {
    "audio": "bestaudio",
    "video": "bestvideo+bestaudio/best",
}
TAB_LABELS = {"videos": "视频", "streams": "直播", "shorts": "Shorts"}
MEDIA_LABELS = {"video": "视频", "audio": "音频"}


@dataclass(frozen=True)
class DownloadTask:
    subscription_id: str
    subscription_name: str
    rule_id: str
    rule_label: str
    media: MediaType
    url: str
    tab: str | None
    output_dir: Path
    include: str
    exclude: str
    playlist_items: str
    first_run: bool
    skip_members: bool = True
    skip_ids: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        parts = [self.subscription_name]
        if self.tab:
            parts.append(TAB_LABELS.get(self.tab, self.tab))
        parts.append(self.rule_label)
        return " · ".join(parts)


def rule_label(rule: Rule, index: int) -> str:
    if rule.name:
        return rule.name
    media = MEDIA_LABELS[rule.media]
    if not rule.include and not rule.exclude:
        return f"{media} · 全部"
    if rule.include.startswith("(?i)(ASMR|安眠|KU100") and not rule.exclude:
        return f"{media} · ASMR"
    return f"{media} · 规则 {index + 1}"


def ordered_rules(subscription: Subscription) -> list[tuple[int, Rule]]:
    """Enabled rules with video before audio; config order is kept inside each group."""

    enabled = [(i, rule) for i, rule in enumerate(subscription.rules) if rule.enabled]
    return sorted(enabled, key=lambda item: 0 if item[1].media == "video" else 1)


def playlist_items(subscription: Subscription, limit: int) -> str:
    if subscription.kind == "playlist" and subscription.playlist_newest == "end":
        return f"-{limit}:"
    return f"1:{limit}"


def build_tasks(
    subscription: Subscription,
    general: GeneralSettings,
    paths: Paths,
    known_members: Collection[str] = (),
) -> list[DownloadTask]:
    source = canonical_source(subscription.url)
    skip_members = subscription.members_only == "skip"
    skip_ids = tuple(sorted(known_members)) if skip_members else ()
    limit = general.first_run_limit if subscription.first_run else general.normal_limit
    items = playlist_items(subscription, limit)
    base_dir = paths.download_root / subscription.folder
    tasks: list[DownloadTask] = []
    for index, rule in ordered_rules(subscription):
        output_dir = base_dir / rule.subfolder if rule.subfolder else base_dir
        if subscription.kind == "channel":
            targets = [(tab, source.tab_url(tab)) for tab in (rule.tabs or subscription.tabs)]
        else:
            targets = [(None, source.url)]
        for tab, url in targets:
            tasks.append(
                DownloadTask(
                    subscription_id=subscription.id,
                    subscription_name=subscription.name,
                    rule_id=rule.id,
                    rule_label=rule_label(rule, index),
                    media=rule.media,
                    url=url,
                    tab=tab,
                    output_dir=output_dir,
                    include=rule.include,
                    exclude=rule.exclude,
                    playlist_items=items,
                    first_run=subscription.first_run,
                    skip_members=skip_members,
                    skip_ids=skip_ids,
                )
            )
    return tasks


def _quote_filter_value(pattern: str) -> str:
    # yt-dlp splits filters on unescaped "&" and unescapes \" inside quoted values.
    return '"' + pattern.replace("&", r"\&").replace('"', r"\"") + '"'


VIDEO_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}")


def match_filter(
    include: str,
    exclude: str,
    *,
    skip_members: bool = False,
    skip_ids: Collection[str] = (),
) -> str:
    parts = ["!is_live", "live_status!=is_upcoming"]
    if skip_members:
        # Channel listings mark members-only entries, so yt-dlp drops them
        # before requesting the video page.
        parts.append("availability!=subscriber_only")
        ids = sorted(vid for vid in skip_ids if VIDEO_ID_RE.fullmatch(vid))
        if ids:
            parts.append(f"id!~={_quote_filter_value('^(?:' + '|'.join(ids) + ')$')}")
    if include:
        parts.append(f"title~={_quote_filter_value(include)}")
    if exclude:
        parts.append(f"title!~={_quote_filter_value(exclude)}")
    return " & ".join(parts)


def normalize_filename_template(
    template: str,
    *,
    title_field: str = "title",
    byte_limit: int = TITLE_BYTE_LIMIT,
) -> str:
    def _replace(match: re.Match[str]) -> str:
        configured = match.group(1)
        limit = min(int(configured), byte_limit) if configured else byte_limit
        return f"%({title_field}).{limit}B"

    return TITLE_FIELD_RE.sub(_replace, template)


def template_uses_title(template: str) -> bool:
    return TITLE_FIELD_RE.search(template) is not None


def network_args(general: GeneralSettings, paths: Paths) -> list[str]:
    args: list[str] = []
    if general.cookies_source == "browser":
        spec = general.cookies_browser
        if general.cookies_browser_profile:
            spec += f":{general.cookies_browser_profile}"
        if general.cookies_browser_container:
            spec += f"::{general.cookies_browser_container}"
        args += ["--cookies-from-browser", spec]
    elif general.cookies_source == "file":
        args += ["--cookies", str(paths.cookies_file)]
    if general.youtube_player_client:
        args += ["--extractor-args", f"youtube:player_client={general.youtube_player_client}"]
    if general.po_token_enabled:
        args += [
            "--plugin-dirs",
            str(paths.plugin_dir),
            "--extractor-args",
            f"youtubepot-bgutilhttp:base_url={general.po_token_base_url.rstrip('/')}",
        ]
    if general.proxy_url:
        args += ["--proxy", general.proxy_url]
    return args


def download_command(
    task: DownloadTask,
    general: GeneralSettings,
    paths: Paths,
    *,
    fallback_short_title: bool = False,
) -> list[str]:
    if fallback_short_title:
        template = normalize_filename_template(
            general.filename_format,
            title_field="safe_title",
            byte_limit=FALLBACK_TITLE_BYTE_LIMIT,
        )
    else:
        template = normalize_filename_template(general.filename_format)

    cmd = [
        paths.ytdlp_bin,
        "--newline",
        "--no-quiet",
        "--no-abort-on-error",
        "--continue",
        *network_args(general, paths),
    ]
    if fallback_short_title:
        cmd += [
            "--parse-metadata",
            "title:safe_title",
            "--replace-in-metadata",
            "safe_title",
            SAFE_TITLE_SUFFIX_RE,
            "",
        ]
    if paths.ffmpeg_dir is not None:
        cmd += ["--ffmpeg-location", str(paths.ffmpeg_dir)]
    cmd += [
        "--dateafter",
        general.dateafter,
        "--download-archive",
        str(paths.archive_file),
        "--embed-metadata",
        "--match-filters",
        match_filter(
            task.include,
            task.exclude,
            skip_members=task.skip_members,
            skip_ids=task.skip_ids,
        ),
        "--sleep-requests",
        f"{general.sleep_requests:g}",
        "--yes-playlist",
        "--extractor-args",
        "youtubetab:skip=authcheck",
        "-I",
        task.playlist_items,
        "-f",
        FORMATS[task.media],
        "-o",
        str(task.output_dir / template),
        "--print",
        f"after_move:{DONE_MARKER} %(id)s %(filepath)s",
        "--",
        task.url,
    ]
    return cmd


def listing_command(url: str, items: str, general: GeneralSettings, paths: Paths) -> list[str]:
    """Flat metadata listing used by source resolution and rule preview."""

    return [
        paths.ytdlp_bin,
        "--dump-single-json",
        "--flat-playlist",
        "--no-warnings",
        "-I",
        items,
        "--extractor-args",
        "youtubetab:skip=authcheck",
        *network_args(general, paths),
        "--",
        url,
    ]


# ---------------------------------------------------------------- output parsing

LineKind = Literal[
    "progress",
    "done",
    "archived",
    "filtered",
    "member_only",
    "tab_missing",
    "filename_too_long",
    "error",
    "warning",
    "notice",
    "detail",
]

PROGRESS_RE = re.compile(r"^\[download\]\s+(\d+(?:\.\d+)?)%")
MEMBER_ONLY_PATTERNS = (
    "Join this channel to get access",
    "available to this channel's members",
    "members-only content",
)
LONG_FILENAME_PATTERNS = ("File name too long", "Errno 36")
BENIGN_WARNINGS = ("Cannot update utime of file", "Retrying (")
TAB_MISSING_RE = re.compile(r"does not have an? (\w+) tab")
ERROR_VIDEO_ID_RE = re.compile(r"\[youtube\] ([A-Za-z0-9_-]{11}):")


@dataclass(frozen=True)
class ParsedLine:
    kind: LineKind
    text: str
    percent: float = 0.0
    detail: str = ""


def parse_line(line: str) -> ParsedLine:
    if line.startswith(DONE_MARKER):
        rest = line[len(DONE_MARKER) :].strip()
        video_id, _, filepath = rest.partition(" ")
        return ParsedLine("done", filepath or video_id, detail=video_id)
    match = PROGRESS_RE.match(line)
    if match:
        return ParsedLine("progress", line, percent=float(match.group(1)))
    if "has already been recorded in the archive" in line:
        return ParsedLine("archived", line)
    if "does not pass filter" in line or "upload date is not in range" in line:
        return ParsedLine("filtered", line)
    if any(pattern in line for pattern in MEMBER_ONLY_PATTERNS):
        video = ERROR_VIDEO_ID_RE.search(line)
        return ParsedLine("member_only", line, detail=video.group(1) if video else "")
    if any(pattern in line for pattern in LONG_FILENAME_PATTERNS):
        return ParsedLine("filename_too_long", line)
    tab = TAB_MISSING_RE.search(line)
    if tab and line.startswith("ERROR:"):
        return ParsedLine("tab_missing", line, detail=tab.group(1))
    if line.startswith("ERROR:"):
        return ParsedLine("error", line)
    if line.startswith("WARNING:"):
        if any(pattern in line for pattern in BENIGN_WARNINGS):
            return ParsedLine("detail", line)
        return ParsedLine("warning", line)
    if (
        line.startswith("[download]")
        or line.startswith("[ExtractAudio]")
        or line.startswith("[Merger]")
    ):
        return ParsedLine("notice", line)
    return ParsedLine("detail", line)
