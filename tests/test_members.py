from __future__ import annotations

import stat

from app.members import MembersOnlyStore
from tests.conftest import SUB_A, SUB_B


def test_store_persists_per_subscription(tmp_path):
    path = tmp_path / "members_only.json"
    store = MembersOnlyStore(path)
    assert store.add(SUB_A, ["a" * 11, "b" * 11, "a" * 11]) == 2
    assert store.add(SUB_A, ["a" * 11]) == 0
    store.add(SUB_B, ["c" * 11])
    assert stat.S_IMODE(path.stat().st_mode) == 0o600

    reloaded = MembersOnlyStore(path)
    assert reloaded.snapshot()[SUB_A] == frozenset({"a" * 11, "b" * 11})
    assert reloaded.counts() == {SUB_A: 2, SUB_B: 1}
    reloaded.forget([SUB_A])
    assert MembersOnlyStore(path).counts() == {SUB_B: 1}


def test_store_tolerates_bad_file(tmp_path):
    path = tmp_path / "members_only.json"
    path.write_text("not json", encoding="utf-8")
    assert MembersOnlyStore(path).snapshot() == {}
