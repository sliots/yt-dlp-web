"""Fail unless VERSION, pyproject.toml, web/package*.json (and an optional tag) agree."""

from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path

root = Path(__file__).resolve().parents[2]
versions = {
    "VERSION": (root / "VERSION").read_text(encoding="utf-8").strip(),
    "pyproject.toml": tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["version"],
    "web/package.json": json.loads((root / "web/package.json").read_text(encoding="utf-8"))[
        "version"
    ],
    "web/package-lock.json": json.loads(
        (root / "web/package-lock.json").read_text(encoding="utf-8")
    )["version"],
}
if len(sys.argv) > 1 and sys.argv[1]:
    versions["git tag"] = sys.argv[1].removeprefix("refs/tags/").removeprefix("v")

for name, value in versions.items():
    print(f"{name:24} {value}")
if len(set(versions.values())) != 1:
    print("::error::Version numbers do not match", file=sys.stderr)
    sys.exit(1)
