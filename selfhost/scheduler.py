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

A failed run is logged and retried at the next due time, never fatal: the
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
from datetime import datetime, timezone

from croniter import croniter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

SCHEDULE = os.getenv("NIGHTLY_AT", "30 8 * * *")    # UTC, as render.yaml had it
CHECK_EVERY = 60                                     # seconds

log = logging.getLogger("scheduler")


def run_nightly():
    """One catch-up run in a child process, so a crash in it costs one night."""
    log.info("Running the nightly update (catch-up).")
    result = subprocess.run([sys.executable, "nightly_update.py", "--catch-up"], cwd=ROOT)
    if result.returncode:
        log.error("Nightly update exited %d - will try again at the next run.",
                  result.returncode)
    else:
        log.info("Nightly update done.")


def next_due(after):
    return croniter(SCHEDULE, after).get_next(datetime)


def main():
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    run_nightly()
    due = next_due(datetime.now(timezone.utc))
    log.info("Next nightly update at %s UTC.", due.strftime("%Y-%m-%d %H:%M"))
    while True:
        time.sleep(CHECK_EVERY)
        now = datetime.now(timezone.utc)
        if now >= due:
            run_nightly()
            due = next_due(now)
            log.info("Next nightly update at %s UTC.", due.strftime("%Y-%m-%d %H:%M"))


if __name__ == "__main__":
    main()
