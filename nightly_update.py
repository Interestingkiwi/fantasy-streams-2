"""
The nightly NHL update: last night's results, then every team-strength window.

    python nightly_update.py               # yesterday
    python nightly_update.py --date 2026-10-05
    python nightly_update.py --force       # ignore the season gate
    python nightly_update.py --catch-up    # every night since the last one scraped

Runs `scrape_game_results` for one date and then `scrape_team_stats` for all
six windows, in that order - the team windows are rolled up from games that
have to be in already. Then `game_lines` works out lines and power-play units
from the shift charts of every game in the look-back that has none - last, so
a shift chart that is not posted yet costs nothing but the lines, which the
next night picks up. Finally ESPN's injury report replaces yesterday's
(`injury_report`); that step never fails the night.

**It waits for the season, so it can be scheduled now.** Before the season's
first game the job exits cleanly having done nothing, so the cron can be
created today rather than remembered in October. The first real run is
therefore the morning after opening night: the season opens 2026-09-29, the
job runs on the 30th and scrapes the 29th. The gate reads the first game date
out of `nhl_schedule` rather than hardcoding it, the same way
`season_config.season_game_count()` reads the season length rather than
assuming 82.

`--force` overrides the gate, which is what backfills and the tests use.

**No Redis and no worker.** This is a plain script, not an `enqueue()` job:
it runs on a wall clock rather than in response to anything, needs no dedup
across processes, and asking for an always-on worker to run one command a day
would be the wrong trade. Deployed as a Render cron service - see
`render.yaml`. The RQ path in `jobs.py` stays for the Phase 2 league sync,
which really is triggered by users and really does need dedup.

**`--catch-up` is for a machine that is not always on** (self-hosting, see
`docs/SELF_HOST.md`). Render's cron never missed a night; a desktop asleep at
08:30 UTC does, and a missed night is never scraped again - `fill_missing`
only re-scrapes rows that exist. With `--catch-up` the results are scraped from
the night after the latest one in `player_game_stats` through the target, in
one range, then team stats, lines and injuries once as usual. Nothing missed
means exactly the one night. `selfhost/scheduler.py` always runs this way.

Exit codes: 0 on success or a deliberate no-op, 1 on failure - so a cron
alerting on non-zero does not fire every night before the season starts.

Author - Jason Druckenmiller
Created - 9/8/2026
Updated - 12/11/2026
"""

import argparse
import logging
import sys
from datetime import date, timedelta

import game_lines
import injury_report
import scrape_game_results
import scrape_team_stats
from db import engine, text

log = logging.getLogger("nightly")

# How far back each night looks for games missing a late-added column, or lines
LOOKBACK_DAYS = 14


def season_first_game():
    """
    The season's first game date, as a `date`, or None if no schedule loaded.

    Read rather than hardcoded: the preseason pipeline fills `nhl_schedule`
    from the API, so this follows whatever season it holds.
    """
    with engine.connect() as conn:
        row = conn.execute(text(
            'SELECT min("gameDate") AS opening FROM nhl_schedule')).fetchone()

    if not row or not row.opening:
        return None
    try:
        return date.fromisoformat(row.opening)
    except (TypeError, ValueError):
        return None


def should_run(target, opening):
    """
    Whether there is anything to scrape for `target`.

    False before opening night, when the previous day has no games and every
    endpoint would return nothing. Also false when no schedule is loaded at
    all - better a clean no-op than a nightly failure against an empty table.
    """
    if opening is None:
        return False
    return target >= opening


def latest_scraped():
    """The latest night in player_game_stats, as a `date`, or None if empty."""
    with engine.connect() as conn:
        row = conn.execute(text(
            'SELECT max("gameDate") AS latest FROM player_game_stats')).fetchone()
    if not row or not row.latest:
        return None
    try:
        return date.fromisoformat(str(row.latest)[:10])
    except (TypeError, ValueError):
        return None


def catch_up_start(target, latest, opening):
    """
    The first night `--catch-up` scrapes when the job runs for `target`.

    The night after the latest one already scraped, never before opening night
    and never after `target` itself - so a job that missed nothing scrapes just
    `target`, as a plain run does. With nothing scraped yet it starts at
    opening night; with no schedule, at `target` (the gate decides the rest).
    """
    if latest is None:
        start = opening or target
    else:
        start = latest + timedelta(days=1)
    if opening is not None:
        start = max(start, opening)
    return min(start, target)


def run(target, force=False, catch_up=False):
    """
    Scrape one night, or with `catch_up` every night missed through it.
    Returns True if it did work, False if it stood down.
    """
    opening = season_first_game()

    if not force and not should_run(target, opening):
        if opening is None:
            log.info("No schedule in nhl_schedule - standing down. "
                     "Run the preseason pipeline first.")
        else:
            days = (opening - target).days
            log.info("Season opens %s, %d day(s) after %s - nothing to scrape yet.",
                     opening, days, target)
        return False

    stamp = target.isoformat()
    first = catch_up_start(target, latest_scraped(), opening) if catch_up else target
    if first < target:
        log.info("Nightly update for %s, catching up from %s", stamp, first)
    else:
        log.info("Nightly update for %s", stamp)

    games = scrape_game_results.run(first.isoformat(), stamp)
    log.info("Game results: %d rows.", games)

    # Columns collected after a deployment went live (faceoffs from 9/30/2026,
    # ice time by strength and shot attempts from 10/1/2026) are filled in
    # over a short look-back, so a deployment catches up without a manual
    # backfill.
    since = target - timedelta(days=LOOKBACK_DAYS)
    filled = scrape_game_results.fill_missing(since, target)
    if filled:
        log.info("Re-scraped %d earlier rows missing a column.", filled)

    # Team windows are rolled up from games, so they follow rather than lead.
    # week_end is the night just scraped, which keeps the trailing windows
    # aligned with the data behind them.
    teams = scrape_team_stats.run(week_end=target)
    log.info("Team stats: %d rows.", teams)

    lines = game_lines.fill_missing(since, target)
    log.info("Lines: %d rows.", lines)

    # ESPN's injury report, refreshed rather than left at the preseason
    # scrape. Never fatal: a failure keeps yesterday's report, which the page
    # dates, and an ESPN outage must not make the games look failed too.
    try:
        hurt, unmatched = injury_report.refresh()
        log.info("Injuries: %d players, %d not matched.", hurt, len(unmatched))
    except Exception:                                       # noqa: BLE001
        log.exception("Injury report not refreshed - keeping the last one.")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", help="Night to scrape (YYYY-MM-DD). "
                                       "Defaults to yesterday.")
    parser.add_argument("--force", action="store_true",
                        help="Run even before the season has started.")
    parser.add_argument("--catch-up", action="store_true",
                        help="Also scrape every night missed since the latest "
                             "one in player_game_stats.")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")

    target = (date.fromisoformat(args.date) if args.date
              else date.today() - timedelta(days=1))

    try:
        run(target, force=args.force, catch_up=args.catch_up)
    except Exception:                                       # noqa: BLE001
        # Non-zero so a cron alert fires on a real failure - and only then,
        # since standing down before the season is a success.
        log.exception("Nightly update failed for %s.", target)
        sys.exit(1)


if __name__ == "__main__":
    main()
