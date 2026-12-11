"""Run download tasks through yt-dlp subprocesses and aggregate their results."""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from app.models import GeneralSettings, Subscription, parse_duration
from app.paths import Paths
from app.ytdlp import (
    DownloadTask,
    build_tasks,
    download_command,
    parse_line,
    template_uses_title,
)

TaskOutcome = Literal["success", "warning", "error", "stopped", "skipped"]
COUNTERS = ("downloaded", "archived", "filtered", "member_only", "errors", "warnings")


class LogSink(Protocol):
    def broadcast_sync(self, level: str, message: str) -> None: ...


@dataclass
class Counters:
    downloaded: int = 0
    archived: int = 0
    filtered: int = 0
    member_only: int = 0
    errors: int = 0
    warnings: int = 0

    def add(self, other: Counters) -> None:
        for name in COUNTERS:
            setattr(self, name, getattr(self, name) + getattr(other, name))


@dataclass
class AttemptResult:
    counters: Counters = field(default_factory=Counters)
    returncode: int | None = None
    stopped: bool = False
    timed_out: bool = False
    filename_too_long: bool = False
    tab_missing: str = ""
    last_error: str = ""
    last_warning: str = ""


@dataclass
class TaskResult:
    rule_id: str
    rule_label: str
    tab: str | None
    media: str
    outcome: TaskOutcome
    message: str
    counters: Counters
    duration_seconds: float

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value.update(value.pop("counters"))
        return value


@dataclass
class SubscriptionResult:
    subscription_id: str
    name: str
    started_at: str
    finished_at: str = ""
    outcome: TaskOutcome = "success"
    message: str = ""
    duration_seconds: float = 0.0
    counters: Counters = field(default_factory=Counters)
    tasks: list[TaskResult] = field(default_factory=list)
    member_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        value = {
            "subscription_id": self.subscription_id,
            "name": self.name,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "outcome": self.outcome,
            "message": self.message,
            "duration_seconds": self.duration_seconds,
            "tasks": [task.to_dict() for task in self.tasks],
        }
        value.update(asdict(self.counters))
        return value


def classify_attempt(attempt: AttemptResult) -> tuple[TaskOutcome, str]:
    if attempt.stopped:
        return "stopped", "已停止"
    if attempt.timed_out:
        return "error", "下载超时，已终止 yt-dlp"
    if attempt.tab_missing and attempt.counters.errors == 0:
        return "skipped", f"频道没有 {attempt.tab_missing} 分页，可在订阅中取消该内容类型"
    if attempt.counters.errors:
        return "error", attempt.last_error or f"yt-dlp 返回码 {attempt.returncode}"
    if attempt.returncode not in (0, None) and attempt.counters.member_only == 0:
        return "error", f"yt-dlp 返回码 {attempt.returncode}"
    if attempt.counters.warnings:
        return "warning", attempt.last_warning
    return "success", ""


def combine_outcomes(outcomes: list[TaskOutcome]) -> TaskOutcome:
    candidates: tuple[TaskOutcome, ...] = ("stopped", "error", "warning")
    for candidate in candidates:
        if candidate in outcomes:
            return candidate
    return "success"


ProgressCallback = Callable[[dict[str, Any]], None]


class Runner:
    """Executes one download round. Runs in a worker thread; ``request_stop`` is thread-safe."""

    def __init__(
        self,
        general: GeneralSettings,
        paths: Paths,
        log: LogSink,
        on_progress: ProgressCallback | None = None,
        on_subscription_done: Callable[[SubscriptionResult], None] | None = None,
        known_members: Mapping[str, frozenset[str]] | None = None,
    ) -> None:
        self.general = general
        self._known_members = known_members or {}
        self._member_ids: list[str] = []
        self.paths = paths
        self._log = log
        self._on_progress = on_progress
        self._on_subscription_done = on_subscription_done
        self._stop = threading.Event()
        self._process_lock = threading.Lock()
        self._process: subprocess.Popen[str] | None = None

    # ------------------------------------------------------------------ control

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def request_stop(self) -> None:
        self._stop.set()
        with self._process_lock:
            process = self._process
        if process is not None:
            threading.Thread(
                target=terminate_process, args=(process, 10), daemon=True, name="yt-dlp-stop"
            ).start()

    def _emit(self, level: str, message: str) -> None:
        self._log.broadcast_sync(level, message)

    def _progress(self, **info: Any) -> None:
        if self._on_progress is not None:
            self._on_progress(info)

    # --------------------------------------------------------------------- run

    def run(self, subscriptions: list[Subscription]) -> list[SubscriptionResult]:
        results: list[SubscriptionResult] = []
        total = len(subscriptions)
        self._emit("INFO", f"开始下载轮次，共 {total} 个订阅")
        for index, subscription in enumerate(subscriptions):
            if self.stopped:
                break
            result = self.run_subscription(subscription, index, total)
            results.append(result)
            if self._on_subscription_done is not None:
                self._on_subscription_done(result)
            if result.outcome == "stopped":
                break
        return results

    def run_subscription(
        self, subscription: Subscription, index: int, total: int
    ) -> SubscriptionResult:
        started = time.monotonic()
        result = SubscriptionResult(
            subscription_id=subscription.id,
            name=subscription.name,
            started_at=datetime.now(UTC).isoformat(),
        )
        tasks = build_tasks(
            subscription,
            self.general,
            self.paths,
            self._known_members.get(subscription.id, frozenset()),
        )
        self._member_ids = []
        self._emit("INFO", f"[{index + 1}/{total}] {subscription.name}：{len(tasks)} 个任务")
        for task_index, task in enumerate(tasks):
            if self.stopped:
                break
            self._progress(
                subscription_id=subscription.id,
                subscription_name=subscription.name,
                subscription_index=index,
                subscription_total=total,
                task_index=task_index,
                task_total=len(tasks),
                task_label=task.label,
                percent=0.0,
            )
            task_result = self.run_task(
                task, task_index=task_index, task_total=len(tasks), index=index, total=total
            )
            result.tasks.append(task_result)
            result.counters.add(task_result.counters)
            if task_result.outcome == "stopped":
                break
            self._sleep_between_tasks()

        outcomes: list[TaskOutcome] = [task.outcome for task in result.tasks]
        if self.stopped and len(result.tasks) < len(tasks):
            outcomes.append("stopped")
        result.outcome = combine_outcomes(outcomes)
        messages = [
            f"{task.rule_label}{'/' + task.tab if task.tab else ''}：{task.message}"
            for task in result.tasks
            if task.message and task.outcome != "success"
        ]
        result.message = "；".join(messages)[:1000]
        result.member_ids = list(dict.fromkeys(self._member_ids))
        result.finished_at = datetime.now(UTC).isoformat()
        result.duration_seconds = round(time.monotonic() - started, 1)
        level = {"success": "SUCCESS", "warning": "WARNING", "error": "ERROR"}.get(
            result.outcome, "WARNING"
        )
        summary = {
            "success": "完成",
            "warning": "完成但有警告",
            "error": "失败",
            "stopped": "已停止",
        }[result.outcome]
        self._emit(
            level,
            f"[{subscription.name}] {summary}：下载 {result.counters.downloaded}，"
            f"已归档 {result.counters.archived}，跳过 {result.counters.filtered}",
        )
        return result

    def run_task(
        self,
        task: DownloadTask,
        *,
        task_index: int = 0,
        task_total: int = 1,
        index: int = 0,
        total: int = 1,
    ) -> TaskResult:
        started = time.monotonic()
        self._emit("INFO", f"开始：{task.label}")

        def progress(percent: float) -> None:
            self._progress(
                subscription_id=task.subscription_id,
                subscription_name=task.subscription_name,
                subscription_index=index,
                subscription_total=total,
                task_index=task_index,
                task_total=task_total,
                task_label=task.label,
                percent=percent,
            )

        attempt = self._attempt(task, download_command(task, self.general, self.paths), progress)
        if attempt.filename_too_long and template_uses_title(self.general.filename_format):
            self._emit("WARNING", f"[{task.subscription_name}] 文件名过长，使用短标题重试")
            retry = self._attempt(
                task,
                download_command(task, self.general, self.paths, fallback_short_title=True),
                progress,
            )
            retry.counters.warnings += attempt.counters.warnings
            retry.counters.downloaded += attempt.counters.downloaded
            retry.last_warning = retry.last_warning or attempt.last_warning
            attempt = retry
        outcome, message = classify_attempt(attempt)
        return TaskResult(
            rule_id=task.rule_id,
            rule_label=task.rule_label,
            tab=task.tab,
            media=task.media,
            outcome=outcome,
            message=message[:500],
            counters=attempt.counters,
            duration_seconds=round(time.monotonic() - started, 1),
        )

    def _sleep_between_tasks(self) -> None:
        seconds = parse_duration(self.general.sleep_time)
        if seconds > 0 and not self.stopped:
            self._stop.wait(seconds)

    def _attempt(
        self,
        task: DownloadTask,
        cmd: list[str],
        on_percent: Callable[[float], None],
    ) -> AttemptResult:
        result = AttemptResult()
        counters = result.counters
        prefix = f"[{task.subscription_name}]"
        timeout_minutes = (
            self.general.first_run_timeout if task.first_run else self.general.normal_timeout
        )
        timed_out = threading.Event()
        process: subprocess.Popen[str] | None = None
        timer: threading.Timer | None = None
        last_percent_at = 0.0
        try:
            task.output_dir.mkdir(parents=True, exist_ok=True)
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                start_new_session=os.name != "nt",
            )
            with self._process_lock:
                self._process = process
            if self.stopped:
                terminate_process(process, 5)

            def on_timeout() -> None:
                if process is not None and process.poll() is None:
                    timed_out.set()
                    terminate_process(process, 10)

            timer = threading.Timer(timeout_minutes * 60, on_timeout)
            timer.daemon = True
            timer.start()

            assert process.stdout is not None
            for raw in iter(process.stdout.readline, ""):
                line = raw.strip()
                if not line:
                    continue
                parsed = parse_line(line)
                match parsed.kind:
                    case "progress":
                        now = time.monotonic()
                        if now - last_percent_at >= 0.5 or parsed.percent >= 100:
                            last_percent_at = now
                            on_percent(parsed.percent)
                    case "done":
                        counters.downloaded += 1
                        self._emit("SUCCESS", f"{prefix} 已保存：{parsed.text}")
                    case "archived":
                        counters.archived += 1
                        self._emit("DETAIL", line)
                    case "filtered":
                        counters.filtered += 1
                        self._emit("DETAIL", line)
                    case "member_only":
                        counters.member_only += 1
                        if parsed.detail:
                            self._member_ids.append(parsed.detail)
                        self._emit("SKIP", f"{prefix} {line}")
                    case "tab_missing":
                        result.tab_missing = parsed.detail
                        self._emit("WARNING", f"{prefix} {line}")
                    case "filename_too_long":
                        result.filename_too_long = True
                        counters.warnings += 1
                        result.last_warning = line
                        self._emit("WARNING", f"{prefix} {line}")
                    case "error":
                        counters.errors += 1
                        result.last_error = line
                        self._emit("ERROR", f"{prefix} {line}")
                    case "warning":
                        counters.warnings += 1
                        result.last_warning = line
                        self._emit("WARNING", f"{prefix} {line}")
                    case "notice":
                        self._emit("INFO", line)
                    case _:
                        self._emit("DETAIL", line)
            process.wait()
            result.returncode = process.returncode
        except FileNotFoundError:
            counters.errors += 1
            result.last_error = f"找不到 yt-dlp：{self.paths.ytdlp_bin}"
            self._emit("ERROR", f"{prefix} {result.last_error}")
        except OSError as exc:
            counters.errors += 1
            result.last_error = f"启动 yt-dlp 失败：{exc}"
            self._emit("ERROR", f"{prefix} {result.last_error}")
        finally:
            if timer is not None:
                timer.cancel()
            with self._process_lock:
                if self._process is process:
                    self._process = None
            if process is not None:
                if process.poll() is None:
                    terminate_process(process, 2)
                if process.stdout is not None:
                    process.stdout.close()

        if timed_out.is_set():
            result.timed_out = True
            counters.errors += 1
            self._emit("ERROR", f"{prefix} 超过 {timeout_minutes} 分钟，已终止 yt-dlp")
        if self.stopped:
            result.stopped = True
        return result


# ------------------------------------------------------------- process helpers


def _signal_group(process: subprocess.Popen, sig: int) -> None:
    try:
        if os.name != "nt":
            os.killpg(os.getpgid(process.pid), sig)
        else:
            process.terminate()
    except ProcessLookupError, PermissionError, OSError:
        pass


def terminate_process(process: subprocess.Popen, grace_seconds: float = 10) -> None:
    if process.poll() is not None:
        return
    _signal_group(process, signal.SIGTERM)
    try:
        process.wait(timeout=grace_seconds)
        return
    except subprocess.TimeoutExpired:
        pass
    _signal_group(process, getattr(signal, "SIGKILL", signal.SIGTERM))
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
