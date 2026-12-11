"""Load, migrate, validate and atomically persist config.toml."""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import threading
import tomllib
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import tomli_w
from pydantic import ValidationError

from app.migration import migrate, needs_migration
from app.models import SCHEMA_VERSION, AppConfig

logger = logging.getLogger("yt_dlp_web")


def write_private_file(path: Path, data: bytes) -> None:
    """Atomically replace ``path`` with ``data`` using 0600 permissions."""

    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        try:
            os.chmod(temp_name, 0o600)
        except OSError:
            pass
        os.replace(temp_name, path)
        try:
            directory_fd = os.open(path.parent, os.O_RDONLY)
        except OSError:
            return
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except BaseException:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _strip_none(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip_none(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_strip_none(item) for item in value]
    return value


def dump_config(config: AppConfig) -> bytes:
    value = _strip_none(config.model_dump(mode="json"))
    value["schema_version"] = SCHEMA_VERSION
    return tomli_w.dumps(value).encode("utf-8")


def backup_file(path: Path, label: str) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = path.with_name(f"{path.name}.{label}-{stamp}.bak")
    shutil.copyfile(path, target)
    try:
        target.chmod(0o600)
    except OSError:
        pass
    return target


def load_config_file(path: Path) -> AppConfig:
    if not path.exists():
        config = AppConfig()
        write_private_file(path, dump_config(config))
        return config

    try:
        with open(path, "rb") as file:
            raw = tomllib.load(file)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        backup = backup_file(path, "corrupt")
        logger.error("配置读取失败，已备份到 %s：%s", backup, exc)
        config = AppConfig()
        write_private_file(path, dump_config(config))
        return config

    migrated = needs_migration(raw)
    value = migrate(raw) if migrated else raw
    try:
        config = AppConfig.model_validate(value)
    except ValidationError as exc:
        backup = backup_file(path, "invalid")
        logger.error("配置校验失败，已备份到 %s：%s", backup, exc)
        config = AppConfig()
        write_private_file(path, dump_config(config))
        return config

    if migrated:
        backup = backup_file(path, f"pre-v{SCHEMA_VERSION}")
        write_private_file(path, dump_config(config))
        logger.warning(
            "配置已迁移到 v%d：%d 个订阅，原文件备份为 %s",
            SCHEMA_VERSION,
            len(config.subscriptions),
            backup.name,
        )
    return config


class ConfigStore:
    """Thread-safe owner of the live configuration.

    Readers get deep copies. Writers stage a copy, mutate it, revalidate the whole
    document and only then persist and publish it, so a failed edit changes nothing.
    """

    def __init__(self, path: Path, config: AppConfig | None = None) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._config = config if config is not None else load_config_file(path)

    def snapshot(self) -> AppConfig:
        with self._lock:
            return self._config.model_copy(deep=True)

    def update(self, mutate: Callable[[AppConfig], Any]) -> AppConfig:
        with self._lock:
            staged = self._config.model_copy(deep=True)
            mutate(staged)
            validated = AppConfig.model_validate(staged.model_dump(mode="python"))
            write_private_file(self.path, dump_config(validated))
            self._config = validated
            return validated.model_copy(deep=True)
