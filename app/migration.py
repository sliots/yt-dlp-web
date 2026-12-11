"""Convert v2/v3 channel lists into v4 subscriptions with rules."""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID, uuid4

from app.models import ASMR_PATTERN, CHANNEL_TABS, SCHEMA_VERSION
from app.sources import canonical_source

GENERAL_KEYS = {
    "proxy_url",
    "sleep_requests",
    "sleep_time",
    "wait_time_minutes",
    "dateafter",
    "filename_format",
    "normal_timeout",
    "first_run_timeout",
    "cookies_source",
    "cookies_browser",
    "cookies_browser_profile",
    "cookies_browser_container",
    "po_token_enabled",
    "po_token_base_url",
    "log_max_history",
    "youtube_player_client",
    "autostart_loop",
    "normal_limit",
    "first_run_limit",
}


def needs_migration(raw: dict[str, Any]) -> bool:
    return "channels" in raw or int(raw.get("schema_version") or 0) < SCHEMA_VERSION


def _valid_uuid(value: Any) -> bool:
    try:
        UUID(str(value))
        return True
    except TypeError, ValueError, AttributeError:
        return False


def _legacy_source_url(channel: dict[str, Any]) -> str:
    for key in ("source_url", "youtube_channel_id", "youtube_id", "folder_name"):
        value = str(channel.get(key) or "").strip()
        if not value:
            continue
        try:
            return canonical_source(value).url
        except ValueError:
            continue
    slug = re.sub(r"[^\w.-]+", "-", str(channel.get("youtube_id") or "")).strip(".-")
    return canonical_source(slug or f"channel-{uuid4().hex[:8]}").url


def _identity(channel: dict[str, Any], url: str) -> str:
    uc = str(channel.get("youtube_channel_id") or "").strip()
    return f"uc:{uc.casefold()}" if uc else f"url:{url.casefold()}"


def _legacy_filter(channel: dict[str, Any]) -> str:
    if channel.get("is_regex"):
        return str(channel.get("title_filter") or ASMR_PATTERN)
    if channel.get("filter_enabled"):
        return str(channel.get("title_filter") or ASMR_PATTERN).strip()
    return ""


def migrate_general(raw: dict[str, Any]) -> dict[str, Any]:
    general = {k: v for k, v in dict(raw.get("general") or {}).items() if k in GENERAL_KEYS}
    limits = raw.get("download_limits") or {}
    for key in ("normal_limit", "first_run_limit"):
        if key in limits and key not in general:
            general[key] = limits[key]
    return general


def migrate_channels(channels: list[Any]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for channel in channels:
        if not isinstance(channel, dict):
            continue
        url = _legacy_source_url(channel)
        folder = str(channel.get("folder_name") or channel.get("youtube_id") or "download").strip()
        key = (_identity(channel, url), folder.casefold())
        tab = channel.get("vid_type") if channel.get("vid_type") in CHANNEL_TABS else "videos"
        enabled = bool(channel.get("enabled", True))
        group = groups.get(key)
        if group is None:
            channel_id = channel.get("channel_id")
            group = groups[key] = {
                "id": str(channel_id) if _valid_uuid(channel_id) else str(uuid4()),
                "name": str(channel.get("channel_title") or folder),
                "kind": "channel",
                "url": url,
                "channel_id": channel.get("youtube_channel_id") or None,
                "title": channel.get("channel_title") or None,
                "resolved_at": channel.get("resolved_at") or None,
                "folder": folder,
                "tabs": [],
                "enabled": False,
                "first_run": False,
                "rules": [],
            }
        if tab not in group["tabs"]:
            group["tabs"].append(tab)
        group["enabled"] = group["enabled"] or enabled
        group["first_run"] = group["first_run"] or bool(channel.get("is_first", False))

        media = "video" if channel.get("dl_type") == "video" else "audio"
        include = _legacy_filter(channel)
        for rule in group["rules"]:
            if (rule["media"], rule["include"], rule["enabled"]) == (media, include, enabled):
                if tab not in rule["tabs"]:
                    rule["tabs"].append(tab)
                break
        else:
            group["rules"].append(
                {
                    "id": str(uuid4()),
                    "media": media,
                    "include": include,
                    "exclude": "",
                    "enabled": enabled,
                    "tabs": [tab],
                }
            )

    result = []
    for group in groups.values():
        group["tabs"] = [tab for tab in CHANNEL_TABS if tab in group["tabs"]]
        for rule in group["rules"]:
            rule["tabs"] = [tab for tab in CHANNEL_TABS if tab in rule["tabs"]]
            if rule["tabs"] == group["tabs"]:
                rule["tabs"] = []
        result.append({k: v for k, v in group.items() if v is not None})
    return result


def migrate(raw: dict[str, Any]) -> dict[str, Any]:
    """Return a v4 config dict. Unknown or obsolete keys are dropped."""

    subscriptions = list(raw.get("subscriptions") or [])
    subscriptions.extend(migrate_channels(list(raw.get("channels") or [])))
    return {
        "schema_version": SCHEMA_VERSION,
        "general": migrate_general(raw),
        "subscriptions": subscriptions,
    }
