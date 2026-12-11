"""
The nightly NHL update on a self-hosted machine - the stand-in for Render's
cron service (see docs/SELF_HOST.md).

    python selfhost/scheduler.py            # runs forever; Docker's `nightly` service

Runs `nightly_update.py --catch-up` once at start, then every day at
NIGHTLY_AT (UTC cron, default 08:30 as on Render). A desktop sleeps, and a
plain `time.sleep` until 08:30 would simply wake late, or a night would be
missed for good - so it checks the clock once a minute and runs as soon as a
due time has passed, and `--catch-up` scrapes every night missed since the
latest one held. Restarting the container (or the machine) therefore catches
up by itself.

A failed run is logged and tried again RETRY_AFTER later (a database still
recovering after Docker restarted is the usual cause), never fatal: the
container must keep running for the night after.

Author - Jason Druckenmiller
Created - 12/11/2026
Updated - 12/11/2026
"""

import logging
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

from croniter import croniter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

SCHEDULE = os.getenv("NIGHTLY_AT", "30 8 * * *")    # UTC, as render.yaml had it
CHECK_EVERY = 60                                     # seconds
RETRY_AFTER = timedelta(minutes=10)                  # after a failed run

log = logging.getLogger("scheduler")


def run_nightly():
    """
    One catch-up run in a child process, so a crash in it costs one night.
    Returns True if it succeeded.
    """
    log.info("Running the nightly update (catch-up).")
    result = subprocess.run([sys.executable, "nightly_update.py", "--catch-up"], cwd=ROOT)
    if result.returncode:
        log.error("Nightly update exited %d - trying again in %d minutes.",
                  result.returncode, RETRY_AFTER.seconds // 60)
        return False
    log.info("Nightly update done.")
    return True


def after_run(ok, now):
    """When to run next: soon after a failure, else the next scheduled time."""
    return now + RETRY_AFTER if not ok else next_due(now)


def next_due(after):
    return croniter(SCHEDULE, after).get_next(datetime)


def main():
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    due = after_run(run_nightly(), datetime.now(timezone.utc))
    log.info("Next nightly update at %s UTC.", due.strftime("%Y-%m-%d %H:%M"))
    while True:
        time.sleep(CHECK_EVERY)
        now = datetime.now(timezone.utc)
        if now >= due:
            due = after_run(run_nightly(), now)
            log.info("Next nightly update at %s UTC.", due.strftime("%Y-%m-%d %H:%M"))


if __name__ == "__main__":
    main()
