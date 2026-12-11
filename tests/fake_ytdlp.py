#!/usr/bin/env python3
"""Stand-in for yt-dlp. The scenario comes from FAKE_YTDLP_SCENARIO."""

from __future__ import annotations

import json
import os
import sys
import time

DONE = "[ytdlw:done]"
scenario = os.environ.get("FAKE_YTDLP_SCENARIO", "success")
args = sys.argv[1:]
url = args[-1]
log = os.environ.get("FAKE_YTDLP_LOG")
if log:
    with open(log, "a", encoding="utf-8") as file:
        file.write(json.dumps(args) + "\n")

if scenario == "success":
    print("[youtube:tab] Downloading page")
    print("[download]  50.0% of 1MiB")
    print("[download] 100.0% of 1MiB")
    print(f"{DONE} vid1 /downloads/a.m4a")
    print("[download] vid2: has already been recorded in the archive")
    print("[download] vid3 does not pass filter (title~=x), skipping ..")
    sys.exit(0)
if scenario == "member":
    print("ERROR: [youtube] vid00000001: Join this channel to get access to members-only content")
    sys.exit(1)
if scenario == "tab_missing":
    if url.endswith("/streams"):
        print("ERROR: [youtube:tab] @a: This channel does not have a streams tab")
        sys.exit(1)
    print(f"{DONE} vid1 /downloads/a.m4a")
    sys.exit(0)
if scenario == "error":
    print("ERROR: unable to download video data: HTTP Error 403: Forbidden")
    sys.exit(1)
if scenario == "warning":
    print("WARNING: [youtube] something odd")
    sys.exit(0)
if scenario == "long_name":
    if "safe_title" in " ".join(args):
        print(f"{DONE} vid1 /downloads/short.m4a")
        sys.exit(0)
    print("ERROR: unable to open for writing: [Errno 36] File name too long")
    sys.exit(1)
if scenario == "slow":
    print("[download]   1.0% of 1MiB", flush=True)
    time.sleep(30)
    sys.exit(0)
sys.exit(2)
