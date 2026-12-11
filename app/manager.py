"""Run scheduling, loop timing, runtime state and persisted run summaries."""

from __future__ import annotations

import asyncio
import copy
import json
import subprocess
import threading
import time
from datetime import UTC, datetime
from typing import Any, Literal

from app.browser_cookies import effective_cookie_settings
from app.config_store import ConfigStore, write_private_file
from app.discovery import preview_subscription, resolve_source
from app.logs import LogBroadcaster
from app.members import MembersOnlyStore
from app.models import AppConfig, Subscription
from app.paths import Paths
from app.runner import COUNTERS, Runner, SubscriptionResult

RunMode = Literal["once", "loop", "first", "selected"]
MODE_LABELS = {"once": "运行一次", "loop": "循环运行", "first": "首次下载", "selected": "运行所选"}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def select_subscriptions(
    config: AppConfig,
    mode: RunMode,
    ids: list[str] | None = None,
) -> list[Subscription]:
    runnable = [
        sub for sub in config.subscriptions if sub.enabled and any(r.enabled for r in sub.rules)
    ]
    if mode == "first":
        return [sub for sub in runnable if sub.first_run]
    if mode == "selected":
        wanted = set(ids or [])
        return [sub for sub in runnable if sub.id in wanted]
    return runnable


def empty_summary(mode: str, total: int) -> dict[str, Any]:
    return {
        "started_at": _now(),
        "finished_at": None,
        "duration_seconds": 0.0,
        "mode": mode,
        "outcome": None,
        "total": total,
        "processed": 0,
        "succeeded": 0,
        "warned": 0,
        "failed": 0,
        **{name: 0 for name in COUNTERS},
    }


class DownloadManager:
    def __init__(self, store: ConfigStore, paths: Paths, log: LogBroadcaster) -> None:
        self.store = store
        self.paths = paths
        self._log = log
        self._lock = threading.Lock()
        self._state: Literal["idle", "running", "waiting", "stopping"] = "idle"
        self._mode: RunMode | None = None
        self._task: asyncio.Task | None = None
        self._stop_event: asyncio.Event | None = None
        self._runner: Runner | None = None
        self._progress: dict[str, Any] | None = None
        self._next_run_at: float | None = None
        self._current_run: dict[str, Any] | None = None
        self._run_started = 0.0
        self._last_run: dict[str, Any] | None = None
        self._runtimes: dict[str, dict[str, Any]] = {}
        self.members = MembersOnlyStore(paths.members_file)
        self._load_last_run()

    # ------------------------------------------------------------ persistence

    def _load_last_run(self) -> None:
        try:
            value = json.loads(self.paths.last_run_file.read_text(encoding="utf-8"))
        except OSError, json.JSONDecodeError:
            return
        if not isinstance(value, dict) or value.get("schema") != 4:
            return
        self._last_run = value.get("summary")
        for item in value.get("results") or []:
            if isinstance(item, dict) and item.get("subscription_id"):
                self._runtimes[item["subscription_id"]] = {**item, "state": item.get("outcome")}

    def _save_last_run(self, summary: dict[str, Any]) -> None:
        payload = {"schema": 4, "summary": summary, "results": list(self._runtimes.values())}
        try:
            write_private_file(
                self.paths.last_run_file,
                json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"),
            )
        except OSError as exc:
            self._log.broadcast_sync("WARNING", f"运行摘要保存失败：{exc}")

    def _load_loop_deadline(self) -> float | None:
        try:
            value = json.loads(self.paths.loop_state_file.read_text(encoding="utf-8"))
            deadline = datetime.fromisoformat(value["next_run_at"])
        except FileNotFoundError:
            return None
        except OSError, KeyError, TypeError, ValueError, json.JSONDecodeError:
            return None
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=UTC)
        return deadline.timestamp()

    def _save_loop_deadline(self, deadline: float) -> None:
        value = {"next_run_at": datetime.fromtimestamp(deadline, UTC).isoformat()}
        try:
            write_private_file(self.paths.loop_state_file, json.dumps(value).encode("utf-8"))
        except OSError as exc:
            self._log.broadcast_sync("WARNING", f"循环状态保存失败：{exc}")

    def _clear_loop_deadline(self) -> None:
        try:
            self.paths.loop_state_file.unlink(missing_ok=True)
        except OSError:
            pass

    # ----------------------------------------------------------------- status

    @property
    def active(self) -> bool:
        with self._lock:
            return self._state != "idle"

    def status(self) -> dict[str, Any]:
        with self._lock:
            current = copy.deepcopy(self._current_run)
            if current is not None and self._run_started:
                current["duration_seconds"] = round(time.monotonic() - self._run_started, 1)
            next_run_at = self._next_run_at if self._state == "waiting" else None
            return {
                "state": self._state,
                "active": self._state != "idle",
                "mode": self._mode,
                "progress": copy.deepcopy(self._progress),
                "next_run_at": (
                    datetime.fromtimestamp(next_run_at, UTC).isoformat() if next_run_at else None
                ),
                "next_run_seconds": int(max(0, next_run_at - time.time())) if next_run_at else 0,
                "current_run": current,
                "last_run": copy.deepcopy(self._last_run),
                "self_update_enabled": self.paths.self_update_enabled,
                "browser_available": self.paths.browser_vnc is not None,
                "browser_profile": self.paths.browser_profile,
            }

    def runtimes(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._runtimes)

    def forget(self, subscription_ids: list[str]) -> None:
        with self._lock:
            for sub_id in subscription_ids:
                self._runtimes.pop(sub_id, None)
        self.members.forget(subscription_ids)

    # -------------------------------------------------------------- callbacks

    def _on_progress(self, info: dict[str, Any]) -> None:
        with self._lock:
            self._progress = info
            runtime = self._runtimes.setdefault(info["subscription_id"], {})
            if runtime.get("state") != "running":
                runtime["state"] = "running"
                runtime["last_started_at"] = _now()

    def _on_subscription_done(self, result: SubscriptionResult) -> None:
        if result.member_ids:
            try:
                added = self.members.add(result.subscription_id, result.member_ids)
            except OSError as exc:
                self._log.broadcast_sync("WARNING", f"会员视频记录保存失败：{exc}")
            else:
                if added:
                    self._log.broadcast_sync(
                        "INFO", f"[{result.name}] 记录 {added} 个会员限定视频，之后不再请求"
                    )
        value = result.to_dict()
        with self._lock:
            self._runtimes[result.subscription_id] = {
                **value,
                "state": result.outcome,
                "last_started_at": result.started_at,
                "last_finished_at": result.finished_at,
            }
            run = self._current_run
            if run is not None:
                run["processed"] += 1
                key = {"success": "succeeded", "warning": "warned", "error": "failed"}.get(
                    result.outcome
                )
                if key:
                    run[key] += 1
                for name in COUNTERS:
                    run[name] += value[name]

    # ------------------------------------------------------------- run cycle

    def _begin_run(self, mode: RunMode, subscriptions: list[Subscription]) -> None:
        with self._lock:
            self._state = "running"
            self._next_run_at = None
            self._current_run = empty_summary(mode, len(subscriptions))
            self._run_started = time.monotonic()
            for sub in subscriptions:
                runtime = self._runtimes.setdefault(sub.id, {})
                runtime["state"] = "queued"

    def _finish_run(self, outcome: str) -> None:
        with self._lock:
            summary = self._current_run
            if summary is None:
                return
            summary["outcome"] = outcome
            summary["finished_at"] = _now()
            summary["duration_seconds"] = round(time.monotonic() - self._run_started, 1)
            for runtime in self._runtimes.values():
                if runtime.get("state") in {"queued", "running"}:
                    runtime["state"] = runtime.get("outcome") or "idle"
            self._last_run = summary
            self._current_run = None
            self._run_started = 0.0
            self._progress = None
        self._save_last_run(summary)

    def _clear_first_run(self, snapshot: list[Subscription], results: list[SubscriptionResult]):
        done = {
            r.subscription_id
            for r in results
            if r.outcome == "success" and all(t.outcome in {"success", "skipped"} for t in r.tasks)
        }
        targets = {sub.id for sub in snapshot if sub.first_run and sub.id in done}
        if not targets:
            return

        def mutate(config: AppConfig) -> None:
            for sub in config.subscriptions:
                if sub.id in targets:
                    sub.first_run = False

        try:
            self.store.update(mutate)
            self._log.broadcast_sync("INFO", f"{len(targets)} 个订阅已完成首次下载")
        except Exception as exc:
            self._log.broadcast_sync("WARNING", f"首次下载标记更新失败：{exc}")

    @staticmethod
    def _round_outcome(results: list[SubscriptionResult], stopped: bool) -> str:
        if stopped:
            return "stopped"
        if any(r.outcome == "error" for r in results):
            return "failed" if all(r.outcome == "error" for r in results) else "partial"
        if any(r.outcome == "warning" for r in results):
            return "partial"
        return "success"

    async def _wait_until(self, deadline: float) -> bool:
        """Wait for the deadline. Returns True when stopped first."""

        with self._lock:
            self._state = "waiting"
            self._next_run_at = deadline
            self._progress = None
        stop_event = self._stop_event
        remaining = max(0.0, deadline - time.time())
        if stop_event is None:
            return True
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=remaining)
            return True
        except TimeoutError:
            return False

    async def _run(
        self,
        mode: RunMode,
        ids: list[str] | None,
        resume_at: float | None,
    ) -> None:
        outcome = "success"
        self._log.broadcast_sync("INFO", f"启动：{MODE_LABELS[mode]}")
        try:
            if resume_at is not None:
                minutes = int(max(0, resume_at - time.time()) // 60)
                self._log.broadcast_sync("INFO", f"恢复循环等待，约 {minutes} 分钟后开始下一轮")
                if await self._wait_until(resume_at):
                    outcome = "stopped"
                    return
            while self._stop_event is not None and not self._stop_event.is_set():
                self._clear_loop_deadline()
                config = self.store.snapshot()
                subscriptions = select_subscriptions(config, mode, ids)
                self._begin_run(mode, subscriptions)
                general = config.general

                results: list[SubscriptionResult] = []
                if general.cookies_source == "file" and not self.paths.cookies_file.is_file():
                    self._log.broadcast_sync(
                        "ERROR", "Cookie 文件不存在，请在设置中上传 cookies.txt 或改用浏览器 Cookie"
                    )
                    outcome = "failed"
                elif not subscriptions:
                    self._log.broadcast_sync("WARNING", "没有可运行的订阅")
                    outcome = "success"
                else:
                    with effective_cookie_settings(general) as effective:
                        runner = Runner(
                            effective,
                            self.paths,
                            self._log,
                            on_progress=self._on_progress,
                            on_subscription_done=self._on_subscription_done,
                            known_members=self.members.snapshot(),
                        )
                        with self._lock:
                            self._runner = runner
                        try:
                            results = await asyncio.to_thread(runner.run, subscriptions)
                        finally:
                            with self._lock:
                                self._runner = None
                    self._clear_first_run(subscriptions, results)
                    outcome = self._round_outcome(results, runner.stopped)
                self._finish_run(outcome)

                if outcome == "stopped" or mode != "loop" or self._stop_event.is_set():
                    break
                deadline = time.time() + general.wait_time_minutes * 60
                self._save_loop_deadline(deadline)
                self._log.broadcast_sync(
                    "INFO", f"下一轮将在 {general.wait_time_minutes} 分钟后开始"
                )
                if await self._wait_until(deadline):
                    break
            if self._stop_event is not None and self._stop_event.is_set():
                outcome = "stopped"
        except Exception as exc:  # keep the service alive and report the failure
            outcome = "failed"
            self._log.broadcast_sync("ERROR", f"任务异常结束：{exc}")
            self._finish_run("failed")
        finally:
            level, message = {
                "success": ("SUCCESS", "任务完成"),
                "partial": ("WARNING", "任务完成，部分订阅有警告或错误"),
                "failed": ("ERROR", "任务失败"),
                "stopped": ("WARNING", "任务已停止"),
            }.get(outcome, ("INFO", "任务结束"))
            self._log.broadcast_sync(level, message)
            with self._lock:
                self._state = "idle"
                self._mode = None
                self._task = None
                self._stop_event = None
                self._runner = None
                self._progress = None
                self._next_run_at = None

    # ---------------------------------------------------------------- control

    async def start(
        self,
        mode: RunMode,
        ids: list[str] | None = None,
        *,
        resume_at: float | None = None,
    ) -> dict[str, Any]:
        if mode == "selected" and not ids:
            return {"ok": False, "reason": "没有选择订阅"}
        with self._lock:
            if self._state != "idle":
                return {"ok": False, "reason": "已有任务在运行"}
            self._state = "waiting" if resume_at else "running"
            self._next_run_at = resume_at
            self._mode = mode
            self._stop_event = asyncio.Event()
            self._task = asyncio.create_task(self._run(mode, ids, resume_at))
        return {"ok": True}

    async def auto_start(self) -> None:
        config = self.store.snapshot()
        if not config.general.autostart_loop:
            self._log.broadcast_sync("INFO", "自动循环已关闭，等待手动启动")
            return
        deadline = self._load_loop_deadline()
        if deadline is not None and deadline > time.time():
            await self.start("loop", resume_at=deadline)
        else:
            self._log.broadcast_sync("INFO", "应用启动，自动开始循环运行")
            await self.start("loop")

    async def stop(self) -> dict[str, Any]:
        with self._lock:
            if self._state == "idle":
                return {"ok": True}
            self._state = "stopping"
            stop_event = self._stop_event
            runner = self._runner
        self._clear_loop_deadline()
        if stop_event is not None:
            stop_event.set()
        if runner is not None:
            runner.request_stop()
        return {"ok": True}

    async def shutdown(self) -> None:
        with self._lock:
            task = self._task
            stop_event = self._stop_event
            runner = self._runner
        # Keep the loop deadline so a restart resumes the countdown.
        if stop_event is not None:
            stop_event.set()
        if runner is not None:
            runner.request_stop()
        if task is not None:
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=15)
            except TimeoutError:
                pass

    # ----------------------------------------------------------------- tools

    async def update_ytdlp(self) -> dict[str, Any]:
        if self.active:
            return {"ok": False, "reason": "任务运行中，无法更新"}
        if not self.paths.self_update_enabled:
            return {"ok": False, "reason": "网页自更新已禁用，请更新容器镜像"}
        try:
            process = await asyncio.create_subprocess_exec(
                self.paths.ytdlp_bin,
                "-U",
                "--update-to",
                "nightly",
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            try:
                stdout, _ = await asyncio.wait_for(process.communicate(), timeout=120)
            except TimeoutError:
                process.kill()
                await process.wait()
                return {"ok": False, "reason": "更新超时"}
        except OSError as exc:
            return {"ok": False, "reason": str(exc)}
        output = stdout.decode("utf-8", errors="replace").strip()
        self._log.broadcast_sync("INFO", f"yt-dlp 更新：{output}")
        if process.returncode != 0:
            return {"ok": False, "reason": output or "更新失败"}
        return {"ok": True, "reason": output}

    async def resolve(self, value: str) -> dict[str, Any]:
        general = self.store.snapshot().general

        def work() -> dict[str, Any]:
            with effective_cookie_settings(general) as effective:
                return resolve_source(value, effective, self.paths)

        return await asyncio.to_thread(work)

    async def preview(self, subscription: Subscription, limit: int) -> dict[str, Any]:
        general = self.store.snapshot().general

        def work() -> dict[str, Any]:
            with effective_cookie_settings(general) as effective:
                return preview_subscription(
                    subscription,
                    effective,
                    self.paths,
                    limit,
                    self.members.snapshot().get(subscription.id, frozenset()),
                )

        return await asyncio.to_thread(work)
