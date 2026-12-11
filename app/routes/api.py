"""REST API under /api/v1. Every route requires the bearer token."""

from __future__ import annotations

import os
import signal
import threading
import time
from collections import defaultdict
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field, ValidationError

from app.auth import TokenAuth
from app.config_store import write_private_file
from app.discovery import ListingError
from app.models import (
    AppConfig,
    ChannelTab,
    GeneralSettings,
    MediaType,
    MembersOnly,
    PlaylistNewest,
    Subscription,
    new_id,
)
from app.sources import canonical_source

if TYPE_CHECKING:
    from app.manager import DownloadManager

MAX_COOKIE_SIZE = 1024 * 1024


class RuleIn(BaseModel):
    id: str | None = None
    name: str = ""
    enabled: bool = True
    media: MediaType = "audio"
    include: str = ""
    exclude: str = ""
    tabs: list[ChannelTab] = Field(default_factory=list)
    subfolder: str = ""


class SubscriptionIn(BaseModel):
    name: str
    url: str
    channel_id: str | None = None
    title: str | None = None
    resolved_at: datetime | None = None
    folder: str
    tabs: list[ChannelTab] = Field(default_factory=lambda: ["videos"])
    playlist_newest: PlaylistNewest = "end"
    enabled: bool = True
    first_run: bool = True
    members_only: MembersOnly = "skip"
    rules: list[RuleIn] = Field(min_length=1, max_length=20)


class RunRequest(BaseModel):
    mode: Literal["once", "loop", "first", "selected"]
    subscription_ids: list[str] = Field(default_factory=list)


class OrderRequest(BaseModel):
    ids: list[str]


class BulkRequest(BaseModel):
    action: Literal["enable", "disable", "first_run_on", "first_run_off", "delete"]
    ids: list[str] = Field(min_length=1)


class ResolveRequest(BaseModel):
    input: str = Field(min_length=1, max_length=2048)


class PreviewRequest(BaseModel):
    subscription: SubscriptionIn
    limit: int = Field(default=20, ge=1, le=100)


class SettingsPatch(BaseModel):
    proxy_url: str | None = None
    sleep_requests: float | None = None
    sleep_time: str | None = None
    wait_time_minutes: int | None = None
    autostart_loop: bool | None = None
    dateafter: str | None = None
    filename_format: str | None = None
    normal_limit: int | None = None
    first_run_limit: int | None = None
    normal_timeout: int | None = None
    first_run_timeout: int | None = None
    cookies_source: Literal["file", "browser", "none"] | None = None
    cookies_browser: str | None = None
    cookies_browser_profile: str | None = None
    cookies_browser_container: str | None = None
    po_token_enabled: bool | None = None
    po_token_base_url: str | None = None
    log_max_history: int | None = None
    youtube_player_client: str | None = None


class CookiesText(BaseModel):
    content: str = Field(min_length=1, max_length=MAX_COOKIE_SIZE)


def _validation_error(
    exc: ValidationError, prefix: tuple[str | int, ...]
) -> RequestValidationError:
    errors = []
    for error in exc.errors(include_url=False, include_context=False, include_input=False):
        errors.append({**error, "loc": (*prefix, *error["loc"])})
    return RequestValidationError(errors)


def build_subscription(body: SubscriptionIn, subscription_id: str | None = None) -> Subscription:
    try:
        source = canonical_source(body.url)
    except ValueError as exc:
        raise RequestValidationError(
            [{"type": "value_error", "loc": ("body", "url"), "msg": str(exc), "input": None}]
        ) from exc
    data: dict[str, Any] = body.model_dump()
    data.update(
        id=subscription_id or new_id(),
        kind=source.kind,
        url=source.url,
        rules=[{**rule, "id": rule.get("id") or new_id()} for rule in data["rules"]],
    )
    if source.kind == "playlist":
        data["tabs"] = []
    try:
        return Subscription.model_validate(data)
    except ValidationError as exc:
        raise _validation_error(exc, ("body",)) from exc


def _cookie_content_valid(content: bytes) -> bool:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return False
    lines = [line for line in text.splitlines() if line.strip() and not line.startswith("#")]
    return bool(lines) and any(len(line.split("\t")) >= 7 for line in lines)


def _delayed_exit() -> None:
    time.sleep(0.5)
    os.kill(os.getpid(), signal.SIGTERM)


def build_router(manager: DownloadManager, auth: TokenAuth) -> APIRouter:
    router = APIRouter(prefix="/api/v1", dependencies=[Depends(auth.require_header)])
    store = manager.store
    paths = manager.paths

    def subscriptions_response(config: AppConfig | None = None) -> dict[str, Any]:
        config = config or store.snapshot()
        runtimes = manager.runtimes()
        member_counts = manager.members.counts()
        by_source: dict[str, list[str]] = defaultdict(list)
        by_folder: dict[str, list[str]] = defaultdict(list)
        for sub in config.subscriptions:
            by_source[sub.channel_id or sub.url.casefold()].append(sub.id)
            by_folder[sub.folder.casefold()].append(sub.id)
        items = []
        for sub in config.subscriptions:
            source_peers = by_source[sub.channel_id or sub.url.casefold()]
            folder_peers = by_folder[sub.folder.casefold()]
            items.append(
                {
                    **sub.model_dump(mode="json"),
                    "output_path": str(paths.download_root / sub.folder),
                    "runtime": runtimes.get(sub.id) or {"state": "idle"},
                    "same_source": [i for i in source_peers if i != sub.id],
                    "same_folder": [i for i in folder_peers if i != sub.id],
                    "known_members": member_counts.get(sub.id, 0),
                }
            )
        return {"items": items}

    def find(config: AppConfig, subscription_id: str) -> int:
        for index, sub in enumerate(config.subscriptions):
            if sub.id == subscription_id:
                return index
        raise HTTPException(status_code=404, detail="订阅不存在")

    def update(mutate) -> AppConfig:
        try:
            return store.update(mutate)
        except ValidationError as exc:
            raise _validation_error(exc, ("body",)) from exc

    # ------------------------------------------------------------- general

    @router.get("/auth/check")
    def auth_check():
        return {"ok": True}

    @router.get("/status")
    def get_status():
        return manager.status()

    @router.post("/runs")
    async def start_run(body: RunRequest):
        if body.mode == "selected":
            config = store.snapshot()
            known = {sub.id: sub for sub in config.subscriptions}
            missing = [i for i in body.subscription_ids if i not in known]
            if missing:
                raise HTTPException(status_code=404, detail="订阅不存在")
            if any(not known[i].enabled for i in body.subscription_ids):
                raise HTTPException(status_code=409, detail="不能运行已停用的订阅")
        return await manager.start(body.mode, body.subscription_ids or None)

    @router.post("/runs/stop")
    async def stop_run():
        return await manager.stop()

    @router.post("/system/update-ytdlp")
    async def update_ytdlp():
        return await manager.update_ytdlp()

    @router.post("/system/restart")
    def restart():
        threading.Thread(target=_delayed_exit, daemon=True).start()
        return {"ok": True}

    # ------------------------------------------------------- subscriptions

    @router.get("/subscriptions")
    def list_subscriptions():
        return subscriptions_response()

    @router.post("/subscriptions", status_code=201)
    def create_subscription(body: SubscriptionIn):
        subscription = build_subscription(body)
        config = update(lambda c: c.subscriptions.append(subscription))
        return {"id": subscription.id, **subscriptions_response(config)}

    @router.put("/subscriptions/order")
    def reorder(body: OrderRequest):
        def mutate(config: AppConfig) -> None:
            by_id = {sub.id: sub for sub in config.subscriptions}
            if len(body.ids) != len(set(body.ids)) or set(body.ids) != set(by_id):
                raise HTTPException(status_code=409, detail="排序必须完整包含所有订阅且不能重复")
            config.subscriptions = [by_id[i] for i in body.ids]

        return subscriptions_response(update(mutate))

    @router.post("/subscriptions/bulk")
    def bulk(body: BulkRequest):
        wanted = set(body.ids)

        def mutate(config: AppConfig) -> None:
            known = {sub.id for sub in config.subscriptions}
            if not wanted <= known:
                raise HTTPException(status_code=404, detail="订阅不存在")
            if body.action == "delete":
                config.subscriptions = [s for s in config.subscriptions if s.id not in wanted]
                return
            for sub in config.subscriptions:
                if sub.id not in wanted:
                    continue
                if body.action in {"enable", "disable"}:
                    sub.enabled = body.action == "enable"
                else:
                    sub.first_run = body.action == "first_run_on"

        config = update(mutate)
        if body.action == "delete":
            manager.forget(body.ids)
        return subscriptions_response(config)

    @router.put("/subscriptions/{subscription_id}")
    def replace_subscription(subscription_id: str, body: SubscriptionIn):
        find(store.snapshot(), subscription_id)
        subscription = build_subscription(body, subscription_id)

        def mutate(config: AppConfig) -> None:
            config.subscriptions[find(config, subscription_id)] = subscription

        return subscriptions_response(update(mutate))

    @router.delete("/subscriptions/{subscription_id}")
    def delete_subscription(subscription_id: str):
        def mutate(config: AppConfig) -> None:
            config.subscriptions.pop(find(config, subscription_id))

        config = update(mutate)
        manager.forget([subscription_id])
        return subscriptions_response(config)

    @router.post("/sources/resolve")
    async def resolve(body: ResolveRequest):
        try:
            return await manager.resolve(body.input)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except ListingError as exc:
            return {"ok": False, "message": str(exc)}

    @router.post("/preview")
    async def preview(body: PreviewRequest):
        subscription = build_subscription(body.subscription)
        return await manager.preview(subscription, body.limit)

    # ------------------------------------------------------------ settings

    def settings_response(config: AppConfig | None = None) -> dict[str, Any]:
        config = config or store.snapshot()
        return {
            "general": config.general.model_dump(mode="json"),
            "paths": {
                "download_root": str(paths.download_root),
                "config_dir": str(paths.config_dir),
                "archive_file": str(paths.archive_file),
                "cookies_file": str(paths.cookies_file),
            },
            "cookies_file_exists": paths.cookies_file.is_file(),
            "self_update_enabled": paths.self_update_enabled,
        }

    @router.get("/settings")
    def get_settings():
        return settings_response()

    @router.patch("/settings")
    def patch_settings(body: SettingsPatch):
        changes = body.model_dump(exclude_unset=True, exclude_none=True)

        def mutate(config: AppConfig) -> None:
            merged = {**config.general.model_dump(), **changes}
            try:
                config.general = GeneralSettings.model_validate(merged)
            except ValidationError as exc:
                raise _validation_error(exc, ("body",)) from exc

        return settings_response(update(mutate))

    # ------------------------------------------------------------- cookies

    def store_cookies(content: bytes) -> dict[str, Any]:
        if len(content) > MAX_COOKIE_SIZE:
            raise HTTPException(status_code=413, detail="Cookie 文件不能超过 1 MiB")
        if not _cookie_content_valid(content):
            raise HTTPException(status_code=422, detail="不是有效的 Netscape 格式 Cookie")
        write_private_file(paths.cookies_file, content)
        return settings_response()

    @router.post("/cookies")
    async def upload_cookies(file: UploadFile = File(...)):
        content = bytearray()
        while chunk := await file.read(64 * 1024):
            content.extend(chunk)
            if len(content) > MAX_COOKIE_SIZE:
                raise HTTPException(status_code=413, detail="Cookie 文件不能超过 1 MiB")
        return store_cookies(bytes(content))

    @router.post("/cookies/text")
    def save_cookie_text(body: CookiesText):
        return store_cookies(body.content.encode("utf-8"))

    return router
