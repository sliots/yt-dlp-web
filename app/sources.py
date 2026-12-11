"""Parse user input into canonical YouTube channel or playlist URLs."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import parse_qs, unquote, urlparse

YOUTUBE_HOSTS = {"youtube.com", "m.youtube.com", "music.youtube.com"}
CHANNEL_ID_RE = re.compile(r"UC[A-Za-z0-9_-]{22}")
PLAYLIST_ID_RE = re.compile(r"[A-Za-z0-9_-]{10,64}")
BARE_PLAYLIST_RE = re.compile(r"(?:PL|OL|UU|FL|UL|PU)[A-Za-z0-9_-]{16,62}")
HANDLE_RE = re.compile(r"[\w.\-·]{1,100}")


@dataclass(frozen=True)
class Source:
    kind: Literal["channel", "playlist"]
    url: str
    channel_id: str | None = None
    playlist_id: str | None = None
    handle: str | None = None

    @property
    def label(self) -> str:
        if self.handle:
            return f"@{self.handle}"
        return self.playlist_id or self.channel_id or self.url

    def tab_url(self, tab: str) -> str:
        if self.kind != "channel":
            raise ValueError("播放列表没有内容类型分页")
        return f"{self.url.rstrip('/')}/{tab}"


def _playlist(playlist_id: str) -> Source:
    if not PLAYLIST_ID_RE.fullmatch(playlist_id):
        raise ValueError("播放列表 ID 无效")
    return Source(
        kind="playlist",
        url=f"https://www.youtube.com/playlist?list={playlist_id}",
        playlist_id=playlist_id,
    )


def _channel_from_uc(channel_id: str) -> Source:
    return Source(
        kind="channel",
        url=f"https://www.youtube.com/channel/{channel_id}",
        channel_id=channel_id,
    )


def _channel_from_handle(handle: str) -> Source:
    handle = handle.removeprefix("@").strip()
    if not HANDLE_RE.fullmatch(handle):
        raise ValueError("频道 Handle 只能包含文字、数字、点、下划线和连字符")
    return Source(kind="channel", url=f"https://www.youtube.com/@{handle}", handle=handle)


def canonical_source(value: str) -> Source:
    """Return the canonical source for a handle, UC ID, playlist ID or YouTube URL."""

    raw = value.strip()
    if not raw:
        raise ValueError("来源不能为空")
    if len(raw) > 2048:
        raise ValueError("来源地址过长")

    looks_like_url = "://" in raw or raw.startswith(("www.", "youtube.com/", "m.youtube.com/"))
    if not looks_like_url:
        if CHANNEL_ID_RE.fullmatch(raw):
            return _channel_from_uc(raw)
        if BARE_PLAYLIST_RE.fullmatch(raw):
            return _playlist(raw)
        return _channel_from_handle(raw)

    parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("仅支持 http 或 https 地址")
    host = (parsed.hostname or "").lower().removeprefix("www.")
    query = parse_qs(parsed.query)
    list_id = (query.get("list") or [""])[0]

    if host == "youtu.be":
        if list_id:
            return _playlist(list_id)
        raise ValueError("这是单个视频地址，请输入频道或播放列表地址")
    if host not in YOUTUBE_HOSTS:
        raise ValueError("仅支持 YouTube 频道或播放列表地址")

    parts = [unquote(part) for part in parsed.path.split("/") if part]
    if list_id and (not parts or parts[0] in {"playlist", "watch"}):
        return _playlist(list_id)
    if not parts:
        raise ValueError("地址缺少频道或播放列表标识")
    if parts[0] in {"watch", "shorts", "live"} and not list_id:
        raise ValueError("这是单个视频地址，请输入频道或播放列表地址")

    head = parts[0]
    if head.startswith("@"):
        return _channel_from_handle(head)
    if head == "channel" and len(parts) >= 2 and CHANNEL_ID_RE.fullmatch(parts[1]):
        return _channel_from_uc(parts[1])
    if head in {"c", "user"} and len(parts) >= 2 and HANDLE_RE.fullmatch(parts[1]):
        return Source(kind="channel", url=f"https://www.youtube.com/{head}/{parts[1]}")
    raise ValueError("无法识别 YouTube 频道或播放列表地址")


def suggested_name(source: Source) -> str:
    if source.handle:
        return source.handle
    if source.playlist_id:
        return source.playlist_id
    if source.channel_id:
        return source.channel_id
    return source.url.rstrip("/").rsplit("/", 1)[-1]


def safe_folder_name(value: str) -> str:
    cleaned = re.sub(r'[\\/\x00<>:"|?*]+', " ", value).strip().strip(".")
    cleaned = re.sub(r"\s+", " ", cleaned)[:200].strip()
    return cleaned or "download"
