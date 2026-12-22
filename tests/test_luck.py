"""
Tests for Luck (luck.py) and its route.

No network and no database: a four-team league in the shapes
`yahoo_league_api` produces, with every number worked out by hand below. The
route runs against a stubbed reader.

What is pinned is what a reader could be misled by: the second-best week in
the league losing to the best is bad luck, not a bad team; a week's luck adds
up to zero; ties count half; only finished regular-season weeks count towards
the season, though the others are shown; a team short of the goalie minimum
forfeits its goalie categories against everyone, but never on days that were
not read; a team with no opponent is compared with but has no luck; and a
points league is refused rather than guessed.

Author - Jason Druckenmiller
Created - 12/22/2026
Updated - 12/22/2026
"""

import os
import sys
from pathlib import Path

os.environ.setdefault("FLASK_SECRET_KEY", "luck-test")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import luck                                                 # noqa: E402

FAILURES = []


def check(label, cond, detail=""):
    print(f"  [{'PASS' if cond else 'FAIL'}] {label}" + (f"  -- {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(label)


G, A, HIT, W, GAA = "1", "2", "31", "19", "23"


def cat(stat_id, name, goalie=False, higher=True):
    return {"id": stat_id, "name": name, "full": name, "higherBetter": higher, "displayOnly": False,
            "goalie": goalie}


INFO = {"scoring": "head", "categories": [cat(G, "G"), cat(A, "A"), cat(HIT, "HIT")]}
NAMES = {"1": "Best", "2": "Robbed", "3": "Lucky", "4": "Last"}


def line(g, a, hit):
    return {G: g, A: a, HIT: hit}


def week(number, pairs, totals, status="postevent", playoffs=False, start="2026-10-05", end="2026-10-06"):
    return {"week": number, "start": start, "end": end, "status": status, "playoffs": playoffs,
            "matchups": [{"teams": list(p), "names": {t: NAMES[t] for t in p},
                          "totals": {t: totals[t] for t in p}} for p in pairs]}


# 1 beats everyone 3-0. 2 beats all but 1. 3 beats only 4. 4 beats nobody.
LADDER = {"1": line(9, 9, 9), "2": line(8, 8, 8), "3": line(2, 2, 2), "4": line(1, 1, 1)}

print("\n=== 1. a week ===")
one = luck.results(INFO, [], [week(1, [("1", "2"), ("3", "4")], LADDER)], 0)
t = one["weeks"][0]["teams"]
check("the second-best week of four, drawn against the best, lost 0-3",
      t["2"]["rank"] == 2 and t["2"]["opponentRank"] == 1 and t["2"]["record"] == [0, 3, 0], t["2"])
check("it would have beaten the other two, taking 2 categories on average: 2 unlucky",
      t["2"]["beat"] == [2, 1, 0] and t["2"]["expected"] == 2 and t["2"]["luck"] == -2, t["2"])
check("the third-best week won 3-0 on the draw: expected 1, so 2 lucky",
      t["3"]["record"] == [3, 0, 0] and t["3"]["expected"] == 1 and t["3"]["luck"] == 2, t["3"])
check("the best and the worst got what anyone would have given them",
      t["1"]["luck"] == 0 and t["4"]["luck"] == 0, (t["1"], t["4"]))
check("luck in whole matchups: 2 lost where it beat two of three", t["2"]["matchupLuck"] == -0.67, t["2"])
check("luck adds up to zero across the league",
      abs(sum(e["luck"] for e in t.values())) < 1e-9, [e["luck"] for e in t.values()])
check("each possible matchup is there, and mirrored",
      t["2"]["against"] == {"1": [0, 3, 0], "3": [3, 0, 0], "4": [3, 0, 0]} and t["3"]["against"]["2"] == [0, 3, 0])

tied = luck.results(INFO, [], [week(1, [("1", "2"), ("3", "4")], {
    "1": line(1, 1, 1), "2": line(1, 1, 0), "3": line(0, 0, 0), "4": line(0, 0, 0)})], 0)["weeks"][0]["teams"]
check("a tied category is half of one, a tied matchup half of one",
      tied["1"]["record"] == [1, 0, 2] and tied["1"]["expected"] == round((2 + 3 + 3) / 3, 2)
      and tied["3"]["beat"] == [0, 2, 1] and tied["3"]["rank"] == tied["4"]["rank"] == 3, tied)

# --------------------------------------------------------------------------
print("\n=== 2. the season ===")
# Week 2, 2 draws 4 and 3 draws 1: everyone's deserts but 2's, which gains 1
weeks = [week(1, [("1", "2"), ("3", "4")], LADDER),
         week(2, [("1", "3"), ("2", "4")], LADDER),
         week(3, [("1", "2"), ("3", "4")], LADDER, playoffs=True),
         week(4, [("1", "2"), ("3", "4")], LADDER, status="midevent")]
season = luck.results(INFO, [], weeks, 0)
s = season["season"]
check("only finished regular-season weeks count, though all four are shown",
      s["2"]["weeks"] == 2 and [w["counted"] for w in season["weeks"]] == [True, True, False, False], s["2"])
check("a season is its weeks added up: -2 and +1", s["2"]["luck"] == -1 and s["2"]["expected"] == 4
      and s["2"]["record"] == [3, 3, 0] and s["2"]["matchups"] == [1, 1, 0] and s["2"]["beat"] == [4, 2, 0], s["2"])
check("place by what it won, deserved by what it would have: 2 is level with 3 but deserves second",
      s["1"]["place"] == 1 and s["2"]["place"] == s["3"]["place"] == 2
      and s["2"]["deserved"] == 2 and s["3"]["deserved"] == 3, s)
check("the average week its opponents had", s["2"]["opponentRank"] == 2.5 and s["1"]["opponentRank"] == 2.5, s)
check("team names come from the scoreboard", season["teams"] == NAMES, season["teams"])

headone = luck.results({**INFO, "scoring": "headone"}, [], weeks[:1], 0)
check("a league where a week is one win is placed by matchups",
      headone["unit"] == "matchups" and headone["season"]["3"]["place"] == 1
      and headone["season"]["3"]["deserved"] == 3, headone["season"])

# --------------------------------------------------------------------------
print("\n=== 3. weeks that are not whole ===")
bye = week(1, [("1", "2")], LADDER)
bye["matchups"].append({"teams": ["3"], "names": {"3": "Lucky"}, "totals": {"3": LADDER["3"]}})
got = luck.results(INFO, [], [bye], 0)
check("a team with no opponent is compared with, but has no luck and no season",
      "luck" not in got["weeks"][0]["teams"]["3"] and got["weeks"][0]["teams"]["1"]["beat"] == [2, 0, 0]
      and "3" not in got["season"], got)
blank = {t_: {G: None, A: None, HIT: None} for t_ in NAMES}
check("a week nobody has played yet is left out",
      luck.results(INFO, [], [week(1, [("1", "2"), ("3", "4")], blank, "preevent")], 0)["weeks"] == [])
points = luck.results({**INFO, "scoring": "headpoint"}, [], weeks, 0)
check("a points league is said to be unsupported, not guessed at",
      not points["supported"] and points["season"] == {} and points["weeks"] == [], points)

# --------------------------------------------------------------------------
print("\n=== 4. the goalie minimum ===")
GINFO = {"scoring": "head", "categories": [cat(G, "G"), cat(W, "W", True), cat(GAA, "GAA", True, False)]}
GTOTALS = {"1": {G: 1, W: 1, GAA: 0.5}, "2": {G: 0, W: 0, GAA: 3.0},
           "3": {G: 0, W: 0, GAA: 4.0}, "4": {G: 0, W: 0, GAA: 1.0}}
start = {W: 1, GAA: 0.5}
no_game = {W: None, GAA: None}


def goalies(when, playing):
    """Teams 1 and 4 have one goalie start in the week, 2 and 3 two."""
    return {"date": when, "names": {}, "teams": {
        t_: [["9", "G", ["G"], start if t_ in playing else no_game], ["8", "BN", ["G"], start]] for t_ in NAMES}}


GDAYS = [goalies("2026-10-05", "1234"), goalies("2026-10-06", "23")]
GWEEKS = [week(1, [("1", "2"), ("3", "4")], GTOTALS)]
short = luck.results(GINFO, GDAYS, GWEEKS, 2)["weeks"][0]["teams"]
check("one start against a minimum of two: a sparkling GAA is forfeited, to everyone who reached it",
      short["1"].get("short") and short["1"]["against"]["2"] == [1, 2, 0]
      and short["1"]["against"]["3"] == [1, 2, 0], short["1"])
check("two short teams tie the goalie categories", short["1"]["against"]["4"] == [1, 0, 2], short["1"]["against"])
check("a goalie who played on the bench is no appearance", short["4"].get("short") and not short["2"].get("short"))
check("the default is Yahoo's three", luck.results(GINFO, GDAYS, GWEEKS)["weeks"][0]["teams"]["2"].get("short"))
check("a minimum of none forfeits nothing",
      luck.results(GINFO, GDAYS, GWEEKS, 0)["weeks"][0]["teams"]["1"]["against"]["2"] == [3, 0, 0])
check("a day that was not read is not a missed start",
      not luck.results(GINFO, GDAYS[:1], GWEEKS, 2)["weeks"][0]["teams"]["1"].get("short"))
check("nor is a week still in progress short of anything",
      not luck.results(GINFO, GDAYS, [{**GWEEKS[0], "status": "midevent"}], 2)["weeks"][0]["teams"]["1"].get("short"))

# --------------------------------------------------------------------------
print("\n=== 5. Yahoo's own verdict ===")
level = week(1, [("1", "2"), ("3", "4")], LADDER)
level["matchups"][0]["winners"] = {G: "2", A: None, HIT: "1"}
said = luck.results(INFO, [], [level], 0)["weeks"][0]["teams"]
check("the real matchup is what Yahoo gave, on both sides, whatever the totals look like",
      said["1"]["record"] == said["2"]["record"] == [1, 1, 1] and said["1"]["against"]["2"] == [1, 1, 1], said)
check("a matchup Yahoo said nothing about is scored from its totals", said["3"]["record"] == [3, 0, 0], said["3"])
going = luck.results(INFO, [], [{**level, "status": "midevent"}], 0)["weeks"][0]["teams"]
check("nor is a verdict taken before the week is over", going["1"]["record"] == [3, 0, 0], going["1"])
SVINFO = {"scoring": "head", "categories": [cat("26", "SV%", True)]}
sv = {"1": {"26": .911, "25": 82, "24": 90}, "2": {"26": .911, "25": 112, "24": 123},
      "3": {"26": .9, "25": 90, "24": 100}, "4": {"26": .9, "25": 90, "24": 100}}
check("save percentages level to three digits are settled by saves over shots",
      luck.results(SVINFO, [], [week(1, [("1", "3"), ("2", "4")], sv)], 0)["weeks"][0]["teams"]["1"]["against"]
      == {"2": [1, 0, 0], "3": [1, 0, 0], "4": [1, 0, 0]})
kept = [{**GWEEKS[0], "matchups": [{**GWEEKS[0]["matchups"][0], "winners": {G: "1", W: "1", GAA: "1"}},
                                   GWEEKS[0]["matchups"][1]]}]
lowered = luck.results(GINFO, GDAYS, kept, 2)["weeks"][0]["teams"]
check("a short team Yahoo did not make forfeit means a lower minimum that week, for everyone",
      not any(e.get("short") for e in lowered.values()) and lowered["1"]["against"]["3"] == [3, 0, 0], lowered)

# --------------------------------------------------------------------------
print("\n=== 6. the route ===")
try:
    import app as app_module
    from routes import standalone_routes as routes
    import yahoo_rosters

    client = app_module.app.test_client()
    real = routes.yahoo_league_api.season
    try:
        routes.yahoo_league_api.season = lambda league_id, test=False, fetched=None: (
            {**GINFO, "name": "Test", "season": "2026"}, GDAYS, GWEEKS)
        answer = client.post("/standalone/api/luck", json={"league_id": "1", "goalie_minimum": 2})
        data = answer.get_json()
        check("a public league needs only its ID, and no transactions",
              answer.status_code == 200 and data["league"]["name"] == "Test" and set(data["season"]) == set(NAMES), data)
        check("the league's goalie minimum reaches it", data["weeks"][0]["teams"]["1"].get("short"), data)

        def private(*_args, **_kwargs):
            raise yahoo_rosters.RosterPageError("private", "Private.")
        routes.yahoo_league_api.season = private
        answer = client.post("/standalone/api/luck", json={"league_id": "1"})
        check("a private league answers 403 private, for the page to send its lineups",
              answer.status_code == 403 and answer.get_json()["code"] == "private", answer.get_json())
        check("lineups that are not lineups are a 400", client.post(
            "/standalone/api/luck", json={"lineups": {"dates": {"nope": {}}}}).status_code == 400)
    finally:
        routes.yahoo_league_api.season = real
except Exception as exc:                                    # noqa: BLE001
    import traceback
    traceback.print_exc()
    check("route checks ran", False, f"{type(exc).__name__}: {exc}")


# --------------------------------------------------------------------------
print("\n==============================================")
if FAILURES:
    print(f"{len(FAILURES)} check(s) FAILED:")
    for label in FAILURES:
        print(f"  - {label}")
    sys.exit(1)
print("All checks passed.")
