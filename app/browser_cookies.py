"""Give yt-dlp a consistent snapshot of a live Firefox cookie database.

yt-dlp copies only ``cookies.sqlite``. While Firefox is running, recent cookies (for
example a fresh YouTube login) can still sit in ``cookies.sqlite-wal``. We copy the
database together with its WAL into a private temp profile, fold the WAL into the
main file, and point yt-dlp at that copy. The original profile is never written.
"""

from __future__ import annotations

import logging
import shutil
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.models import GeneralSettings

logger = logging.getLogger("yt_dlp_web")


def find_cookie_db(profile: Path) -> Path | None:
    direct = profile / "cookies.sqlite"
    if direct.is_file():
        return direct
    try:
        candidates = [path for path in profile.glob("*/cookies.sqlite") if path.is_file()]
    except OSError:
        return None
    return max(candidates, key=lambda path: path.stat().st_mtime, default=None)


def snapshot_profile(source_db: Path, target_dir: Path) -> Path:
    target = target_dir / "cookies.sqlite"
    shutil.copyfile(source_db, target)
    wal = source_db.with_name("cookies.sqlite-wal")
    if wal.is_file():
        shutil.copyfile(wal, target_dir / "cookies.sqlite-wal")
    containers = source_db.with_name("containers.json")
    if containers.is_file():
        shutil.copyfile(containers, target_dir / "containers.json")
    conn = sqlite3.connect(target)
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("SELECT count(*) FROM moz_cookies").fetchone()
    finally:
        conn.close()
    return target


@contextmanager
def effective_cookie_settings(general: GeneralSettings) -> Iterator[GeneralSettings]:
    """Yield settings whose Firefox profile points at a fresh, WAL-merged snapshot."""

    profile = general.cookies_browser_profile
    if general.cookies_source != "browser" or general.cookies_browser != "firefox" or not profile:
        yield general
        return
    source_db = find_cookie_db(Path(profile))
    if source_db is None:
        yield general
        return

    temp_dir = Path(tempfile.mkdtemp(prefix="ytdlw-firefox-"))
    try:
        try:
            snapshot_profile(source_db, temp_dir)
        except (OSError, sqlite3.Error) as exc:
            logger.warning("复制 Firefox Cookie 失败，改为直接读取原配置：%s", exc)
            yield general
            return
        yield general.model_copy(update={"cookies_browser_profile": str(temp_dir)})
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
