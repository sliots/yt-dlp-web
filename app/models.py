"""Persistent configuration schema (v4) and runtime models."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.sources import canonical_source

SCHEMA_VERSION = 4
ASMR_PATTERN = r"(?i)(ASMR|安眠|KU100)"

SourceKind = Literal["channel", "playlist"]
ChannelTab = Literal["videos", "streams", "shorts"]
MediaType = Literal["video", "audio"]
PlaylistNewest = Literal["start", "end"]
MembersOnly = Literal["skip", "download"]
CHANNEL_TABS: tuple[ChannelTab, ...] = ("videos", "streams", "shorts")


def new_id() -> str:
    return str(uuid4())


def validate_uuid(value: str) -> str:
    try:
        UUID(value)
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError("必须是 UUID") from exc
    return value


UUIDStr = Annotated[str, AfterValidator(validate_uuid)]


def validate_path_segment(value: str, *, allow_empty: bool = False) -> str:
    value = value.strip()
    if not value:
        if allow_empty:
            return ""
        raise ValueError("文件夹名称不能为空")
    if value in {".", ".."} or any(char in value for char in ("/", "\\", "\x00")):
        raise ValueError("文件夹名称必须是单一目录名，不能包含 / 或 \\")
    if len(value) > 200:
        raise ValueError("文件夹名称不能超过 200 个字符")
    return value


def validate_regex(value: str) -> str:
    value = value.strip()
    if len(value) > 1000:
        raise ValueError("正则表达式不能超过 1000 个字符")
    if value:
        try:
            re.compile(value)
        except re.error as exc:
            raise ValueError(f"正则表达式无效：{exc}") from exc
    return value


def validate_filename_template(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("文件名格式不能为空")
    if any(char in value for char in ("/", "\\", "\x00")):
        raise ValueError("文件名格式不能包含目录分隔符")
    if len(value) > 500:
        raise ValueError("文件名格式不能超过 500 个字符")
    return value


class Rule(BaseModel):
    """One download strategy inside a subscription.

    Rules may overlap. Every rule shares the global download archive, and video
    rules run before audio rules, so a video matched by both is kept as video.
    """

    model_config = ConfigDict(extra="ignore")

    id: UUIDStr = Field(default_factory=new_id)
    name: str = Field(default="", max_length=100)
    enabled: bool = True
    media: MediaType = "audio"
    include: str = ""
    exclude: str = ""
    tabs: list[ChannelTab] = Field(default_factory=list)
    subfolder: str = ""

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        return value.strip()

    @field_validator("include", "exclude")
    @classmethod
    def _check_regex(cls, value: str) -> str:
        return validate_regex(value)

    @field_validator("subfolder")
    @classmethod
    def _check_subfolder(cls, value: str) -> str:
        return validate_path_segment(value, allow_empty=True)

    @field_validator("tabs")
    @classmethod
    def _unique_tabs(cls, value: list[ChannelTab]) -> list[ChannelTab]:
        return [tab for tab in CHANNEL_TABS if tab in value]


class Subscription(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: UUIDStr = Field(default_factory=new_id)
    name: str = Field(min_length=1, max_length=200)
    kind: SourceKind = "channel"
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
    rules: list[Rule] = Field(default_factory=lambda: [Rule()], min_length=1, max_length=20)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("名称不能为空")
        return value

    @field_validator("folder")
    @classmethod
    def _check_folder(cls, value: str) -> str:
        return validate_path_segment(value)

    @field_validator("tabs")
    @classmethod
    def _unique_tabs(cls, value: list[ChannelTab]) -> list[ChannelTab]:
        return [tab for tab in CHANNEL_TABS if tab in value]

    @model_validator(mode="after")
    def _check_source(self):
        source = canonical_source(self.url)
        if source.kind != self.kind:
            raise ValueError("来源地址与来源类型不一致")
        self.url = source.url
        if source.channel_id and not self.channel_id:
            self.channel_id = source.channel_id
        if self.kind == "channel":
            if not self.tabs:
                raise ValueError("频道订阅至少选择一个内容类型")
            for rule in self.rules:
                rule.tabs = [tab for tab in rule.tabs if tab in self.tabs]
        else:
            self.tabs = []
            for rule in self.rules:
                rule.tabs = []
        ids = [rule.id for rule in self.rules]
        if len(ids) != len(set(ids)):
            raise ValueError("规则 ID 不能重复")
        return self


class GeneralSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    proxy_url: str = Field(default="", max_length=2048)
    sleep_requests: float = Field(default=5, ge=0, le=120)
    sleep_time: str = "5s"
    wait_time_minutes: int = Field(default=360, ge=1, le=99999)
    autostart_loop: bool = True
    dateafter: str = Field(default="20000101", pattern=r"^\d{8}$")
    filename_format: str = "[%(upload_date>%Y-%m-%d)s]%(title).160B [%(id)s].%(ext)s"
    normal_limit: int = Field(default=20, ge=1, le=99999)
    first_run_limit: int = Field(default=99999, ge=1, le=99999)
    normal_timeout: int = Field(default=60, ge=1, le=99999)
    first_run_timeout: int = Field(default=360, ge=1, le=99999)
    cookies_source: Literal["file", "browser", "none"] = "file"
    cookies_browser: str = Field(default="firefox", pattern=r"^[a-z]+$")
    cookies_browser_profile: str = Field(default="", max_length=1024)
    cookies_browser_container: str = Field(default="", max_length=200)
    po_token_enabled: bool = True
    po_token_base_url: str = Field(
        default="http://bgutil-provider:4416",
        pattern=r"^https?://[^\s;,?#]+$",
        max_length=2048,
    )
    youtube_player_client: str = Field(default="", max_length=200, pattern=r"^[a-z_,\-]*$")
    log_max_history: int = Field(default=500, ge=10, le=9999)

    @field_validator("proxy_url", "cookies_browser_profile", "cookies_browser_container")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()

    @field_validator("filename_format")
    @classmethod
    def _check_template(cls, value: str) -> str:
        return validate_filename_template(value)

    @field_validator("sleep_time")
    @classmethod
    def _check_sleep(cls, value: str) -> str:
        value = value.strip()
        if not re.fullmatch(r"\d+(?:\.\d+)?[smh]?", value):
            raise ValueError("格式应为 5、5s、1m 或 0.5h")
        return value


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    schema_version: int = SCHEMA_VERSION
    general: GeneralSettings = Field(default_factory=GeneralSettings)
    subscriptions: list[Subscription] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_ids(self):
        ids = [item.id for item in self.subscriptions]
        if len(ids) != len(set(ids)):
            raise ValueError("订阅 ID 不能重复")
        return self


def parse_duration(value: str) -> float:
    units = {"s": 1, "m": 60, "h": 3600}
    if value and value[-1] in units:
        return float(value[:-1]) * units[value[-1]]
    return float(value)
