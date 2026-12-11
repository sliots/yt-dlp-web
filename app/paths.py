"""Filesystem locations and binaries, fixed by environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _env_flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_addr(value: str) -> tuple[str, int] | None:
    host, sep, port = value.strip().rpartition(":")
    if not sep or not host or not port.isdigit() or not 0 < int(port) < 65536:
        return None
    return host, int(port)


@dataclass(frozen=True)
class Paths:
    config_dir: Path
    download_root: Path
    archive_file: Path
    cookies_file: Path
    ytdlp_bin: str
    ffmpeg_dir: Path | None
    plugin_dir: Path
    web_dist: Path
    self_update_enabled: bool
    browser_vnc: tuple[str, int] | None = None
    browser_profile: str = ""

    @property
    def config_file(self) -> Path:
        return self.config_dir / "config.toml"

    @property
    def last_run_file(self) -> Path:
        return self.config_dir / "last_run.json"

    @property
    def loop_state_file(self) -> Path:
        return self.config_dir / "loop_state.json"

    @property
    def members_file(self) -> Path:
        return self.config_dir / "members_only.json"

    @property
    def log_file(self) -> Path:
        return self.config_dir / "download.log"

    @classmethod
    def from_env(cls) -> Paths:
        config_dir = Path(os.getenv("CONFIG_ROOT", "config"))
        archive = Path(os.getenv("DOWNLOAD_ARCHIVE", "archive.txt"))
        ffmpeg_dir = os.getenv("FFMPEG_WRAPPER_DIR", "").strip()
        return cls(
            config_dir=config_dir,
            download_root=Path(os.getenv("DOWNLOAD_ROOT", "/downloads")),
            archive_file=archive if archive.is_absolute() else config_dir / archive.name,
            cookies_file=Path(os.getenv("COOKIES_FILE", str(config_dir / "cookies.txt"))),
            ytdlp_bin=os.getenv("YTDLP_BIN", "yt-dlp"),
            ffmpeg_dir=Path(ffmpeg_dir) if ffmpeg_dir else None,
            plugin_dir=Path(os.getenv("YTDLP_PLUGIN_DIR", "/opt/yt-dlp-plugins")),
            web_dist=Path(os.getenv("WEB_DIST", "web/dist")),
            self_update_enabled=_env_flag("ENABLE_SELF_UPDATE"),
            browser_vnc=_parse_addr(os.getenv("BROWSER_VNC_ADDR", "")),
            browser_profile=os.getenv("BROWSER_PROFILE_DIR", "").strip(),
        )
