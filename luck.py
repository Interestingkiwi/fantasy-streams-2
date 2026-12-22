"""
Luck: how each team would have done against the whole league every week, beside
how it did against the one opponent it drew.

Season History's Luck view. A head-to-head schedule hands each team one
opponent a week, so a team can have the second-best week in the league and
lose, if it met the best. Pure: the route reads the league's days and weeks
(the shapes `yahoo_league_api.season` and `bench_lineups` give) and this works
out the rest.

**Every team against every other, every week.** A team's week totals are
scored against each other team's exactly as its real matchup was, category by
category. In a category league there is no single weekly score to rank teams
by, and this needs none:

- `expected` is the categories it would have taken on average, over every
  opponent it could have drawn (a tied category is half of one);
- `luck` is what it really took, less that. +2 is two categories it owes to
  the draw;
- `beat` is the matchups it would have won, lost and tied against the rest of
  the league, and `rank` its place that week by `expected`;
- `matchupLuck` is the same thing in whole matchups: its real result (a win 1,
  a tie half) less its share of the league beaten.

Across a week with every team paired, luck adds up to zero: what one team
gains from the draw, others lose.

**What a season adds up.** Finished regular-season weeks only: a week in
progress can still turn, and a playoff week is not in the standings (nor is
the whole league in it). Both are still worked out and shown, marked. A
private league's lineups do not say which weeks are playoffs, so there every
finished week counts. `place` is the team's place by what it really took and
`deserved` by what it would have expected to: categories where the league
counts them (Yahoo's `head`), matchups where a week is one win (`headone`).

**The goalie minimum is applied.** A team short of the league's minimum goalie
appearances forfeits every goalie category, which Yahoo's totals do not show;
scored on the totals alone, one good start would look like a stolen GAA. An
appearance is a goalie in a starting slot who played, counted from the daily
lineups, and only when every day of the week was read. Against a team that
reached it, a short one loses them all; two short ones tie (an assumption, as
in `goalie_minimum`). Yahoo lowers the minimum in some short weeks (Christmas
2025), so where its own verdict shows a short team was not made to forfeit,
nobody is that week. Falling short is the team's own doing rather than its
luck, so it counts against every opponent alike.

**The real matchup is Yahoo's own verdict** where the scoreboard carries it
(`winners`), not the totals compared again: Yahoo settles a GAA or save
percentage that looks level on the digits it does not show. The matchups that
never happened have only the totals, so save percentage is rebuilt from saves
over shots against; two GAAs level to the hundredth stay a tie.

Points leagues are not covered: they are decided on fantasy points, which the
stored weeks do not carry.

Author - Jason Druckenmiller
Created - 12/22/2026
Updated - 12/22/2026
"""

from collections import defaultdict
from datetime import date, timedelta

import bench_points as bp
from goalie_minimum import DEFAULT_MINIMUM

# Yahoo's scoring types this covers, and what the standings count in each
UNITS = {"head": "categories", "headone": "matchups"}


def _points(record):
    """[won, lost, tied] as wins, a tie counting half."""
    return record[0] + record[2] / 2.0


def _result(record):
    """A week's matchup from its category record: 1 won, 0 tied, -1 lost."""
    return (record[0] > record[1]) - (record[0] < record[1])


def _add(into, record):
    for n in range(3):
        into[n] += record[n]


def _places(values):
    """{team: place}, the largest value first; equal values share a place."""
    return {team: 1 + sum(1 for other in values.values() if other > value + 1e-9)
            for team, value in values.items()}


def short_of_minimum(week, days, minimum):
    """
    The teams that finished `week` short of `minimum` goalie appearances.
    None of them unless the week is over and every one of its days was read:
    a missing day would read as a missing start.
    """
    if not minimum or week.get("status") != "postevent":
        return set()
    by_date = {d["date"]: d for d in days if week["start"] <= d["date"] <= week["end"]}
    first, last = date.fromisoformat(week["start"]), date.fromisoformat(week["end"])
    if len(by_date) < (last - first).days + 1:
        return set()
    counts = defaultdict(int)
    for d in by_date.values():
        for team, rows in (d.get("teams") or {}).items():
            counts[team] += sum(1 for r in rows if r[1] == "G" and bp.played(r[3]))
    return {team for team, count in counts.items() if count < minimum}


def versus(mine, theirs, categories, mine_short=False, theirs_short=False):
    """[won, lost, tied] in categories, `mine` against `theirs`."""
    record, results = bp.record(mine, theirs, categories)
    if not (mine_short or theirs_short):
        return record
    for c in categories:
        if c.get("goalie"):
            results[c["id"]] = int(theirs_short) - int(mine_short)
    counted = [r for r in results.values() if r is not None]
    return [counted.count(1), counted.count(-1), counted.count(0)]


def _exact(line):
    """A week's totals with save percentage unrounded, where its parts are there."""
    if line.get(bp.SV) is not None and line.get(bp.SA):
        return {**line, bp.SV_PCT: line[bp.SV] / line[bp.SA]}
    return line


def _verdict(matchup, team, categories):
    """[won, lost, tied] for `team` as Yahoo scored it, or None if it did not say."""
    winners = matchup.get("winners") or {}
    decided = [winners[c["id"]] for c in categories if c["id"] in winners]
    if not decided:
        return None
    tied = decided.count(None)
    won = decided.count(team)
    return [won, len(decided) - won - tied, tied]


def _forfeits_applied(week, short, categories):
    """False when Yahoo let a short team keep a goalie category against one
    that was not short: the minimum was lower that week."""
    goalie = [c["id"] for c in categories if c.get("goalie")]
    for matchup in week["matchups"]:
        winners = matchup.get("winners") or {}
        if len(matchup["teams"]) != 2 or len(short.intersection(matchup["teams"])) != 1:
            continue
        through = next(t for t in matchup["teams"] if t not in short)
        if any(winners[c] != through for c in goalie if c in winners):
            return False
    return True


def _week(week, days, categories, minimum):
    """{team: entry} for one week - see the module docstring for the fields."""
    totals, opponent, verdicts = {}, {}, {}
    for matchup in week["matchups"]:
        for team, line in (matchup.get("totals") or {}).items():
            # A team nothing is recorded for yet has no week to compare
            if bp.played(line):
                totals[team] = _exact(line)
        if len(matchup["teams"]) == 2:
            a, b = matchup["teams"]
            opponent[a], opponent[b] = b, a
            if week.get("status") == "postevent":
                verdicts[a], verdicts[b] = (_verdict(matchup, t, categories) for t in (a, b))
    if len(totals) < 3:
        return {}                       # no opponent but the one it had

    short = short_of_minimum(week, days, minimum)
    if not _forfeits_applied(week, short, categories):
        short = set()
    against = {team: {other: versus(totals[team], totals[other], categories, team in short, other in short)
                      for other in totals if other != team}
               for team in totals}
    for team, record in verdicts.items():
        if record and opponent[team] in against.get(team, {}):
            against[team][opponent[team]] = record
    expected = {team: sum(_points(r) for r in records.values()) / len(records)
                for team, records in against.items()}
    ranks = _places(expected)

    out = {}
    for team, records in against.items():
        outcomes = [_result(r) for r in records.values()]
        beat = [outcomes.count(1), outcomes.count(-1), outcomes.count(0)]
        entry = {"rank": ranks[team], "expected": expected[team], "beat": beat, "against": records}
        if team in short:
            entry["short"] = True
        rival = opponent.get(team)
        if rival in records:
            record = records[rival]
            entry.update({
                "opponent": rival, "opponentRank": ranks[rival], "record": record,
                "luck": _points(record) - expected[team],
                "matchupLuck": (_result(record) + 1) / 2.0 - _points(beat) / len(records),
            })
        out[team] = entry
    return out


def _tally():
    """
    One team's season: `weeks` counted, its real `record` in categories and in
    `matchups`, the same against the whole league every week (`beat`), what it
    would have `expected`, and the luck between them. `opponentRank` is the
    average place, that week, of the opponents it drew.
    """
    return {"weeks": 0, "record": [0, 0, 0], "matchups": [0, 0, 0], "beat": [0, 0, 0],
            "expected": 0.0, "luck": 0.0, "matchupLuck": 0.0, "opponentRank": 0.0}


def results(info, days, weeks, minimum=None):
    """
    {supported, unit, teams, weeks, season}. `weeks` are {week, start, end,
    status, playoffs, counted, teams: {team: entry}}; `season` a `_tally` per
    team with its `place` and `deserved` place. `minimum` is the league's
    goalie minimum, Yahoo's default when not known; 0 for none.
    """
    unit = UNITS.get(info.get("scoring"))
    names = {}
    for d in days:
        names.update(d.get("names") or {})
    for week in weeks:
        for matchup in week["matchups"]:
            names.update({k: v for k, v in (matchup.get("names") or {}).items() if v})
    out = {"supported": bool(unit), "unit": unit, "teams": names, "weeks": [], "season": {}}
    if not unit:
        return out

    minimum = DEFAULT_MINIMUM if minimum is None else minimum
    categories = bp.scored_categories(info)
    season = defaultdict(_tally)
    for week in weeks:
        if not (week.get("start") and week.get("end")):
            continue
        teams = _week(week, days, categories, minimum)
        if not teams:
            continue
        counted = week.get("status") == "postevent" and not week.get("playoffs")
        if counted:
            for team, entry in teams.items():
                if "record" not in entry:
                    continue            # no opponent: nothing to be lucky about
                tally = season[team]
                tally["weeks"] += 1
                _add(tally["record"], entry["record"])
                result = _result(entry["record"])
                _add(tally["matchups"], [int(result > 0), int(result < 0), int(result == 0)])
                _add(tally["beat"], entry["beat"])
                for key in ("expected", "luck", "matchupLuck", "opponentRank"):
                    tally[key] += entry[key]
        out["weeks"].append({
            "week": week["week"], "start": week["start"], "end": week["end"],
            "status": week.get("status"), "playoffs": bool(week.get("playoffs")), "counted": counted,
            "teams": {team: {k: round(v, 2) if isinstance(v, float) else v for k, v in entry.items()}
                      for team, entry in teams.items()},
        })

    if unit == "categories":
        real = {t: _points(s["record"]) for t, s in season.items()}
        fair = {t: s["expected"] for t, s in season.items()}
    else:
        real = {t: _points(s["matchups"]) for t, s in season.items()}
        fair = {t: _points(s["matchups"]) - s["matchupLuck"] for t, s in season.items()}
    place, deserved = _places(real), _places(fair)
    out["season"] = {team: {**s, "expected": round(s["expected"], 1), "luck": round(s["luck"], 1),
                            "matchupLuck": round(s["matchupLuck"], 1),
                            "opponentRank": round(s["opponentRank"] / s["weeks"], 1),
                            "place": place[team], "deserved": deserved[team]}
                     for team, s in season.items()}
    return out
