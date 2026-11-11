#!/usr/bin/env python3
"""DST-aware entry point for the two UTC Container Apps schedules."""
import datetime
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

LOCAL_ZONE = ZoneInfo("Europe/Stockholm")


def is_scheduled_time(now: datetime.datetime) -> bool:
    local_time = now.astimezone(LOCAL_ZONE)
    return local_time.weekday() == 0 and local_time.hour == 8


def main() -> int:
    now = datetime.datetime.now(LOCAL_ZONE)
    if not is_scheduled_time(now):
        print(f"Skipping non-target UTC trigger; Stockholm time is {now.isoformat()}")
        return 0

    run_date = now.date().isoformat()
    runner = Path(__file__).with_name("runner.py")
    return subprocess.run(
        [sys.executable, str(runner), "weekly", "--run-date", run_date],
        check=False,
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
