"""Remember which videos turned out to be members-only, per subscription.

Channel tabs already mark members-only entries (``availability=subscriber_only``),
so those are skipped by the match filter without any request. Playlists and other
listings may not carry the marker; such videos fail once with "Join this channel",
get recorded here, and are excluded by ID on later runs.
"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path

from app.config_store import write_private_file


class MembersOnlyStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._data: dict[str, dict[str, str]] = {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except OSError, json.JSONDecodeError:
            raw = {}
        subscriptions = raw.get("subscriptions") if isinstance(raw, dict) else None
        if isinstance(subscriptions, dict):
            for sub_id, videos in subscriptions.items():
                if isinstance(videos, dict):
                    self._data[str(sub_id)] = {str(k): str(v) for k, v in videos.items()}

    def snapshot(self) -> dict[str, frozenset[str]]:
        with self._lock:
            return {sub_id: frozenset(videos) for sub_id, videos in self._data.items()}

    def counts(self) -> dict[str, int]:
        with self._lock:
            return {sub_id: len(videos) for sub_id, videos in self._data.items()}

    def add(self, subscription_id: str, video_ids: list[str]) -> int:
        now = datetime.now(UTC).isoformat()
        with self._lock:
            known = self._data.setdefault(subscription_id, {})
            new = [vid for vid in dict.fromkeys(video_ids) if vid not in known]
            for vid in new:
                known[vid] = now
            if new:
                self._save()
            return len(new)

    def forget(self, subscription_ids: list[str]) -> None:
        with self._lock:
            removed = [sub_id for sub_id in subscription_ids if self._data.pop(sub_id, None)]
            if removed:
                self._save()

    def clear(self, subscription_id: str) -> None:
        self.forget([subscription_id])

    def _save(self) -> None:
        payload = {"subscriptions": self._data}
        write_private_file(self.path, json.dumps(payload, ensure_ascii=False, indent=1).encode())
