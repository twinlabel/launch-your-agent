#!/usr/bin/env python3
"""DST-aware entry point for the two UTC Container Apps schedules."""
import datetime
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

LOCAL_ZONE = ZoneInfo("Europe/Stockholm")


def is_scheduled_time(now: datetime.datetime, weekday: int = 0) -> bool:
    local_time = now.astimezone(LOCAL_ZONE)
    return local_time.weekday() == weekday and local_time.hour == 8


def main(argv: list[str]) -> int:
    # Split whitespace so a single job arg like "curator --manual" behaves like two tokens.
    tokens = " ".join(argv[1:]).split()
    kind = tokens[0] if tokens else "weekly"
    manual = "--manual" in tokens
    # Weekly watch runs Monday 08:00 Stockholm; the source curator runs Friday 08:00.
    target_weekday = 4 if kind == "curator" else 0
    now = datetime.datetime.now(LOCAL_ZONE)
    if not manual and not is_scheduled_time(now, target_weekday):
        print(f"Skipping non-target UTC trigger for {kind}; Stockholm time is {now.isoformat()}")
        return 0

    run_date = now.date().isoformat()
    runner = Path(__file__).with_name("runner.py")
    code = subprocess.run(
        [sys.executable, str(runner), kind, "--run-date", run_date],
        check=False,
    ).returncode
    # Email the run report after every weekly run (succeeded, partial or failed). send_outbox logs a
    # send failure to the run status report and always exits 0, so the run's own result is returned.
    if kind == "weekly":
        subprocess.run(
            [sys.executable, str(Path(__file__).with_name("send_outbox.py")), "--run-date", run_date, "--send"],
            check=False,
        )
    # Refresh the single overview report after every run; a failure here must not hide the run result.
    subprocess.run([sys.executable, str(Path(__file__).with_name("overview.py"))], check=False)
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
