from __future__ import annotations

import asyncio
import json
import time

import pytest

from app import manager as manager_module
from app.config_store import ConfigStore
from app.logs import LogBroadcaster
from app.manager import DownloadManager, select_subscriptions
from app.models import Rule
from app.runner import Counters, SubscriptionResult, TaskResult
from tests.conftest import SUB_A, SUB_B, make_subscription

OUTCOMES: dict[str, str] = {}


class FakeRunner:
    instances: list[FakeRunner] = []

    def __init__(
        self, general, paths, log, on_progress=None, on_subscription_done=None, known_members=None
    ):
        self.known_members = known_members or {}
        self.on_progress = on_progress
        self.on_done = on_subscription_done
        self.stopped = False
        self.ran: list[str] = []
        FakeRunner.instances.append(self)

    def request_stop(self):
        self.stopped = True

    def run(self, subscriptions):
        results = []
        for index, sub in enumerate(subscriptions):
            self.ran.append(sub.id)
            self.on_progress(
                {
                    "subscription_id": sub.id,
                    "subscription_index": index,
                    "subscription_total": len(subscriptions),
                    "percent": 50.0,
                }
            )
            outcome = OUTCOMES.get(sub.id, "success")
            result = SubscriptionResult(
                subscription_id=sub.id,
                name=sub.name,
                started_at="2026-01-01T00:00:00+00:00",
                finished_at="2026-01-01T00:00:01+00:00",
                outcome=outcome,  # type: ignore[arg-type]
                counters=Counters(downloaded=1),
                tasks=[
                    TaskResult(
                        rule_id="r",
                        rule_label="r",
                        tab="videos",
                        media="audio",
                        outcome=outcome,  # type: ignore[arg-type]
                        message="",
                        counters=Counters(downloaded=1),
                        duration_seconds=1,
                    )
                ],
                member_ids=["m0000000001"] if sub.id == SUB_A else [],
            )
            self.on_done(result)
            results.append(result)
        return results


@pytest.fixture(autouse=True)
def fake_runner(monkeypatch):
    FakeRunner.instances.clear()
    OUTCOMES.clear()
    monkeypatch.setattr(manager_module, "Runner", FakeRunner)


@pytest.fixture
def store(paths):
    store = ConfigStore(paths.config_file)

    def seed(config):
        config.general.cookies_source = "none"
        config.subscriptions = [
            make_subscription(id=SUB_A, first_run=True),
            make_subscription(id=SUB_B, name="Bob", folder="Bob", first_run=True),
        ]

    store.update(seed)
    return store


@pytest.fixture
def manager(store, paths):
    return DownloadManager(store, paths, LogBroadcaster())


async def wait_idle(manager: DownloadManager) -> None:
    task = manager._task
    if task is not None:
        await asyncio.wait_for(asyncio.shield(task), 5)
    assert not manager.active


def test_select_subscriptions(store):
    def mutate(config):
        config.subscriptions[1].enabled = False
        config.subscriptions[0].rules = [Rule(enabled=False)]

    config = store.update(mutate)
    assert select_subscriptions(config, "once") == []
    config = store.update(lambda c: setattr(c.subscriptions[1], "enabled", True))
    assert [s.id for s in select_subscriptions(config, "first")] == [SUB_B]
    assert [s.id for s in select_subscriptions(config, "selected", [SUB_B])] == [SUB_B]


async def test_once_records_summary_and_clears_first_run(manager, store, paths):
    OUTCOMES[SUB_B] = "warning"
    assert (await manager.start("once"))["ok"] is True
    assert (await manager.start("once"))["ok"] is False
    await wait_idle(manager)

    status = manager.status()
    assert status["state"] == "idle"
    summary = status["last_run"]
    assert summary["outcome"] == "partial"
    assert (summary["total"], summary["succeeded"], summary["warned"]) == (2, 1, 1)
    assert summary["downloaded"] == 2

    config = store.snapshot()
    assert [s.first_run for s in config.subscriptions] == [False, True]
    assert manager.runtimes()[SUB_B]["state"] == "warning"

    saved = json.loads(paths.last_run_file.read_text(encoding="utf-8"))
    assert saved["schema"] == 4
    reloaded = DownloadManager(store, paths, LogBroadcaster())
    assert reloaded.runtimes()[SUB_A]["state"] == "success"
    assert reloaded.status()["last_run"]["outcome"] == "partial"


async def test_selected_runs_only_selected(manager):
    await manager.start("selected", [SUB_B])
    await wait_idle(manager)
    assert FakeRunner.instances[0].ran == [SUB_B]
    assert (await manager.start("selected", []))["ok"] is False


async def test_missing_cookie_file_fails_run(manager, store):
    store.update(lambda c: setattr(c.general, "cookies_source", "file"))
    await manager.start("once")
    await wait_idle(manager)
    assert manager.status()["last_run"]["outcome"] == "failed"
    assert FakeRunner.instances == []


async def test_loop_waits_and_stop_ends_wait(manager, store, paths):
    store.update(lambda c: setattr(c.general, "wait_time_minutes", 60))
    await manager.start("loop")
    deadline = time.monotonic() + 5
    while manager.status()["state"] != "waiting":
        assert time.monotonic() < deadline
        await asyncio.sleep(0.01)
    status = manager.status()
    assert 3500 < status["next_run_seconds"] <= 3600
    assert paths.loop_state_file.exists()
    await manager.stop()
    await wait_idle(manager)
    assert not paths.loop_state_file.exists()


async def test_autostart_resumes_saved_deadline(manager, paths):
    manager._save_loop_deadline(time.time() + 120)
    await manager.auto_start()
    assert manager.status()["state"] == "waiting"
    assert FakeRunner.instances == []
    await manager.shutdown()
    await wait_idle(manager)
    assert paths.loop_state_file.exists()


async def test_autostart_can_be_disabled(manager, store):
    store.update(lambda c: setattr(c.general, "autostart_loop", False))
    await manager.auto_start()
    assert manager.active is False


async def test_member_only_videos_are_remembered(manager, paths):
    await manager.start("once")
    await wait_idle(manager)
    assert manager.members.snapshot()[SUB_A] == frozenset({"m0000000001"})
    assert paths.members_file.exists()
    await manager.start("once")
    await wait_idle(manager)
    assert FakeRunner.instances[1].known_members[SUB_A] == frozenset({"m0000000001"})
    manager.forget([SUB_A])
    assert SUB_A not in manager.members.snapshot()
