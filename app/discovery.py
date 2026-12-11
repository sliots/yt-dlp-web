"""Network lookups that do not download media: source resolution and rule preview."""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Collection
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.models import CHANNEL_TABS, GeneralSettings, Subscription
from app.paths import Paths
from app.sources import CHANNEL_ID_RE, canonical_source, safe_folder_name, suggested_name
from app.ytdlp import listing_command, ordered_rules, playlist_items

LISTING_TIMEOUT = 120
TAB_URL_RE = re.compile(r"/(videos|streams|shorts)/?$")
TAB_TITLE_RE = re.compile(r"\s-\s(Videos|Live|Shorts)$")
TAB_TITLES = {"Videos": "videos", "Live": "streams", "Shorts": "shorts"}


def _entry_tab(entry: dict[str, Any]) -> str | None:
    for key in ("url", "webpage_url", "original_url"):
        match = TAB_URL_RE.search(str(entry.get(key) or ""))
        if match:
            return match.group(1)
    match = TAB_TITLE_RE.search(str(entry.get("title") or ""))
    return TAB_TITLES[match.group(1)] if match else None


class ListingError(RuntimeError):
    pass


def run_listing(cmd: list[str], timeout: int = LISTING_TIMEOUT) -> dict[str, Any]:
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as exc:
        raise ListingError(f"yt-dlp 超过 {timeout} 秒未响应") from exc
    except FileNotFoundError as exc:
        raise ListingError(f"找不到 yt-dlp：{cmd[0]}") from exc
    except OSError as exc:
        raise ListingError(str(exc)) from exc
    if result.returncode != 0:
        lines = [line for line in (result.stderr or result.stdout).splitlines() if line.strip()]
        errors = [line for line in lines if line.startswith("ERROR:")]
        raise ListingError((errors or lines or ["yt-dlp 执行失败"])[-1][:1000])
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise ListingError("yt-dlp 没有返回可解析的 JSON") from exc
    if not isinstance(payload, dict):
        raise ListingError("yt-dlp 返回了意外的数据")
    return payload


def resolve_source(value: str, general: GeneralSettings, paths: Paths) -> dict[str, Any]:
    source = canonical_source(value)
    items = "1:1" if source.kind == "playlist" else "1:10"
    payload = run_listing(listing_command(source.url, items, general, paths))

    channel_id = payload.get("channel_id")
    if not isinstance(channel_id, str) or not CHANNEL_ID_RE.fullmatch(channel_id):
        channel_id = source.channel_id
    if source.kind == "channel":
        title = payload.get("channel") or payload.get("uploader") or payload.get("title")
    else:
        title = payload.get("title")
    title = str(title).strip() if title else None
    if source.kind == "channel" and title:
        title = re.sub(r"\s+-\s+(Videos|Live|Shorts|Home)$", "", title)

    tabs: list[str] | None = None
    if source.kind == "channel":
        found = []
        for entry in payload.get("entries") or []:
            if isinstance(entry, dict) and (tab := _entry_tab(entry)):
                found.append(tab)
        tabs = [tab for tab in CHANNEL_TABS if tab in found] or None

    name = title or suggested_name(source)
    return {
        "ok": True,
        "kind": source.kind,
        "url": source.url,
        "channel_id": channel_id,
        "title": title,
        "uploader": payload.get("uploader") or payload.get("channel"),
        "playlist_count": payload.get("playlist_count") if source.kind == "playlist" else None,
        "available_tabs": tabs,
        "suggested_name": name,
        "suggested_folder": safe_folder_name(name),
        "resolved_at": datetime.now(UTC).isoformat(),
    }


def load_archive_ids(path: Path) -> set[str]:
    ids: set[str] = set()
    try:
        with open(path, encoding="utf-8", errors="replace") as file:
            for line in file:
                parts = line.split()
                if len(parts) == 2 and parts[0] == "youtube":
                    ids.add(parts[1])
    except FileNotFoundError:
        pass
    return ids


def _compile(pattern: str) -> re.Pattern[str] | None:
    return re.compile(pattern) if pattern else None


def preview_subscription(
    subscription: Subscription,
    general: GeneralSettings,
    paths: Paths,
    limit: int,
    known_members: Collection[str] = (),
) -> dict[str, Any]:
    source = canonical_source(subscription.url)
    skip_members = subscription.members_only == "skip"
    known = set(known_members)
    rules = [
        (rule, _compile(rule.include), _compile(rule.exclude))
        for _, rule in ordered_rules(subscription)
    ]
    archived = load_archive_ids(paths.archive_file)
    items = playlist_items(subscription, limit)
    if subscription.kind == "channel":
        targets = [(tab, source.tab_url(tab)) for tab in subscription.tabs]
    else:
        targets = [(None, source.url)]

    def evaluate(target: tuple[str | None, str]) -> dict[str, Any]:
        tab, url = target
        try:
            payload = run_listing(listing_command(url, items, general, paths))
        except ListingError as exc:
            return {"tab": tab, "url": url, "ok": False, "error": str(exc), "items": []}
        rows = []
        for entry in payload.get("entries") or []:
            if not isinstance(entry, dict) or not entry.get("id"):
                continue
            title = str(entry.get("title") or "")
            matched = []
            for rule, include, exclude in rules:
                if rule.tabs and tab not in rule.tabs:
                    continue
                if include is not None and not include.search(title):
                    continue
                if exclude is not None and exclude.search(title):
                    continue
                matched.append(rule.id)
            live_status = entry.get("live_status")
            members = entry.get("availability") == "subscriber_only" or entry["id"] in known
            rows.append(
                {
                    "id": entry["id"],
                    "title": title,
                    "url": entry.get("url") or f"https://www.youtube.com/watch?v={entry['id']}",
                    "matched_rule_ids": matched,
                    "winner_rule_id": matched[0] if matched else None,
                    "archived": entry["id"] in archived,
                    "live": live_status in {"is_live", "is_upcoming"},
                    "members_only": members,
                    "skipped_members": members and skip_members,
                }
            )
        return {"tab": tab, "url": url, "ok": True, "error": "", "items": rows}

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(evaluate, targets))
    return {"ok": all(item["ok"] for item in results), "items_spec": items, "targets": results}
