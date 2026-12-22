"""
Tests for the Week Insights engine, its Yahoo pickup numbers and its routes.

The engine half is the case it was built for, worked out by hand on a stub
pool: A plays Monday, Thursday and Saturday, B plays Tuesday, Thursday and
Saturday, one of them has a seat on Thursday and Saturday, and A is slightly
the better player. Dropping A on Tuesday still has to win, because his spot
can play someone that night. The route half runs on the real projections and
schedule and asserts invariants - above all that a gain here is the gain the
Free Agents tab gives the same move.

Author - Jason Druckenmiller
Created - 12/22/2026
Updated - 12/22/2026
"""

import os
import sys
from pathlib import Path

os.environ.setdefault("FLASK_SECRET_KEY", "insights-test")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import week_insights as wi                                  # noqa: E402
import week_planner as wp                                   # noqa: E402
import yahoo_ownership as yo                                # noqa: E402

FAILURES = []


def check(label, cond, detail=""):
    print(f"  [{'PASS' if cond else 'FAIL'}] {label}" + (f"  -- {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(label)


def skater(pid, name, team, goals, pos="C"):
    return {"playerId": pid, "fullName": name, "positionCode": pos, "eligiblePositions": pos,
            "teamAbbrevs": team, "projectedGames": 80, "proj_goals": goals}


STAR, A, B, X, X_MONDAY, HURT = "1", "2", "3", "4", "5", "6"
POOL = [
    skater(1, "Star", "STR", 60), skater(2, "Player A", "AAA", 22), skater(3, "Player B", "BBB", 20),
    skater(4, "Pickup X", "XXX", 18), skater(5, "Pickup Monday", "MMM", 17),
    skater(6, "Hurt", "XXX", 50),
]
# Regulars nobody can pick up this week, for the category's spread
POOL += [skater(i, f"Filler {i}", "OFF", 5 + i) for i in range(10, 40)]

MON, TUE, WED, THU, FRI, SAT, SUN = WEEK = [f"2027-02-{d:02d}" for d in range(1, 8)]
NEXT = [f"2027-02-{d:02d}" for d in range(8, 15)]
GAMES = {
    "STR": [THU, SAT], "AAA": [MON, THU, SAT], "BBB": [TUE, THU, SAT],
    "XXX": [TUE, FRI], "MMM": [TUE, FRI, NEXT[0]],
}
# Everyone plays away to a team nobody is on, so home ice is the same for all
SEASON = [(day, f"H{team}", team) for team, days in GAMES.items() for day in days]
SEASON += [(NEXT[2], "HOFF", "OFF"), (WED, "HWED", "WED")]
SLOTS = {"C": 2}
SEASON_VALUE = {STAR: {"value": 9, "rank": 1}, A: {"value": 2, "rank": 50}, B: {"value": 1, "rank": 60}}


def build(next_weight=0.0, week=None, **kwargs):
    week = week or wp.Week(POOL, ["G"], SLOTS, WEEK, SEASON)
    return wi.Insights(week, [1, 2, 3], [1, 2, 3], next_week=week.on(NEXT), season=SEASON_VALUE,
                       unavailable=[6], next_weight=next_weight, **kwargs)


# --------------------------------------------------------------------------
print("\n=== 1. who is spare, and from when ===")

state = build()
answer = wi.insights(state, [A, B], max_moves=1)
spare = {r["playerId"]: r for r in answer["spare"]}
nights_a = {n["date"]: n for n in spare[A]["nights"]}

check("the night only he fills a seat, he is needed",
      nights_a[MON]["needed"] and nights_a[MON]["status"] == "starts", nights_a[MON])
check("a night a teammate would take his seat, he is covered, by name",
      nights_a[THU]["cover"] == [B] and not nights_a[THU]["needed"], nights_a[THU])
check("so A is spare from Tuesday, once his Monday is over", spare[A]["spareFrom"] == TUE, spare[A]["spareFrom"])
check("and B from Wednesday, after his Tuesday", spare[B]["spareFrom"] == WED, spare[B]["spareFrom"])
check("the lesser of the two sits when both play",
      {n["date"]: n["status"] for n in spare[B]["nights"]}[THU] == "sits")
check("nobody dropped on a night costs what he would have done from it",
      nights_a[MON]["cost"] > nights_a[TUE]["cost"] > 0 and nights_a[SUN if SUN in nights_a else SAT]["cost"] >= 0)
summary = {n["date"]: n for n in answer["nights"]}
check("a night says how many seats are open and who has none",
      summary[TUE]["empty"] == {"C": 1} and summary[THU]["sits"] == [B] and not summary[THU]["empty"], summary)
check("a night with no NHL games is not a choice", SUN not in answer["dates"] and WED in answer["dates"])


# --------------------------------------------------------------------------
print("\n=== 2. whole weeks, not players ===")

grid = {r["playerId"]: dict(zip(answer["dates"], r["cells"])) for r in answer["grid"]}
best = answer["steps"][0]
check("dropping the better player on Tuesday wins, for the start it opens that night",
      best["moves"] == [{"add": X, "drop": A, "date": TUE}], best["moves"])
check("though the day after, the lesser one is the one to drop",
      grid[B][WED]["total"] > grid[A][WED]["total"], (grid[B][WED]["total"], grid[A][WED]["total"]))
check("and Tuesday for A beats waiting until Wednesday for B",
      grid[A][TUE]["total"] > grid[B][WED]["total"])

value = {i: float(state.week.row(state.week.by_id[i], d)["value"]) for i, d in ((A, THU), (B, THU), (X, TUE))}
expected = 2 * value[X] - 2 * (value[A] - value[B])
check("the gain is the hand sum: two starts from X, less what A had over B twice",
      abs(best["gain"] - expected) < 0.01, (best["gain"], expected))
changed = {n["date"]: (n["in"], n["out"]) for n in best["nights"]}
check("the nights say who starts instead of whom",
      changed == {TUE: ([X], []), THU: ([B], [A]), FRI: ([X], []), SAT: ([B], [A])}, changed)
check("every gain is a real re-plan of the week", all(
    abs(cell["gain"] - (wp._metric(state.week, wp._run(
        state.week, state.week.nights([1, 2, 3], (), cell["moves"]), state.week.nights([]), {}, False), False)
        - state.baseline)) < 0.001 for row in answer["grid"] for cell in row["cells"] if cell))
check("a hurt free agent is never the pickup",
      all(cell["moves"][0]["add"] != HURT for row in answer["grid"] for cell in row["cells"] if cell))
check("the season's lowest are the drops when none are chosen",
      wi.insights(state)["droppable"][0] == B)
check("everyone a plan names is described", {STAR, A, B, X} <= set(answer["players"]))


# --------------------------------------------------------------------------
print("\n=== 3. next week, and more than one move ===")

check("next week ignored, the better pickup is taken", best["moves"][0]["add"] == X)
bonus = wi.insights(build(1.0), [A], max_moves=1)["steps"][0]
check("counted, the one who plays its Monday is", bonus["moves"][0]["add"] == X_MONDAY, bonus["moves"])
check("and the score is this week plus the share of next",
      abs(bonus["total"] - bonus["gain"] - bonus["nextGain"]) < 0.002 and bonus["nextGain"] > 0, bonus)

steps = wi.insights(build(), [A, B], max_moves=4)["steps"]
check("each step adds a move and is worth it", [len(s["moves"]) for s in steps] == list(range(1, len(steps) + 1))
      and all(b["total"] - a["total"] >= wi.MIN_STEP["value"] for a, b in zip(steps, steps[1:])),
      [(s["total"], s["moves"]) for s in steps])
final = steps[-1]["moves"]
check("nobody is dropped or added twice",
      len({m["drop"] for m in final}) == len({m["add"] for m in final}) == len(final), final)
planned = build(moves=[{"add": X, "drop": A, "date": TUE}])
check("a move already planned is part of the week the rest is compared with",
      planned.baseline > state.baseline and A not in planned.final and X in planned.final
      and X not in planned.pickups())
out = build(out=[2])
check("a player marked out is never offered as the drop", A not in out.drop_candidates([A, B]))

trend = wi.trending(state, {X: {"score": 5}, HURT: {"score": 50}, STAR: {"score": 9}}, [A, B])
check("trending keeps to healthy free agents, each with his best move",
      [r["playerId"] for r in trend["rows"]] == [X]
      and trend["rows"][0]["plan"]["moves"] == best["moves"] and trend["rows"][0]["starts"] == [TUE, FRI], trend["rows"])

points = wp.Week(POOL, ["G"], SLOTS, WEEK, SEASON, points={"G": 3})
check("a points league is judged in points", wi.insights(build(week=points), [A, B])["metric"] == "points")
versus = build(opponent=[10], opponent_out=[])
check("with an opponent, in expected categories, with odds for each",
      versus.metric == "expectedWins" and versus.categories(versus.hold)[0]["odds"] is not None)


# --------------------------------------------------------------------------
print("\n=== 4. Yahoo's pickup numbers ===")


def entry(pid, name, team, owned, pos="C"):
    return {"player": {"player_id": pid, "name": {"full": name}, "editorial_team_abbr": team,
                       "display_position": pos, "percent_owned": owned}}


rows = yo.parse([entry(1, "Elias Pettersson", "VAN", {"value": 80, "delta": "-1"}),
                 entry(2, "Elias Pettersson", "VAN", {"delta": "0"}, "D"),
                 entry(3, "Riser", "TB", {"value": 34, "delta": "21"}), {"player": {}}])
check("the change is read as a number, and no percentage is nobody",
      [(r["owned"], r["change"]) for r in rows] == [(80, -1), (0, 0), (34, 21)], rows)
pool = [{"playerId": 11, "fullName": "Elias Pettersson", "teamAbbrevs": "VAN", "positionCode": "C"},
        {"playerId": 12, "fullName": "Elias Pettersson", "teamAbbrevs": "VAN", "positionCode": "D"},
        {"playerId": 13, "fullName": "Riser", "teamAbbrevs": "TBL", "positionCode": "L"}]
check("names meet NHL ids, look-alikes by position",
      yo.by_player(rows, pool) == {"11": {"owned": 80, "change": -1}, "12": {"owned": 0, "change": 0},
                                   "13": {"owned": 34, "change": 21}}, yo.by_player(rows, pool))


class Refused:
    def get(self, *_args, **_kwargs):
        raise yo.requests.ConnectionError("no")


try:
    yo.fetch(Refused())
    check("an unreachable Yahoo is an OwnershipError", False)
except yo.OwnershipError:
    check("an unreachable Yahoo is an OwnershipError", True)


# --------------------------------------------------------------------------
print("\n=== 5. the routes ===")

try:
    import app as app_module
    from db import fetch_all
    from routes import standalone_routes

    nights = [r["gameDate"] for r in fetch_all(
        'SELECT DISTINCT "gameDate" FROM nhl_schedule ORDER BY "gameDate"')]
    start = str(nights[30])[:10]
    week = [str(d)[:10] for d in nights[30:37]]
    after = [str(d)[:10] for d in nights[37:44]]
    ids = [r["playerId"] for r in fetch_all(
        'SELECT "playerId" FROM final_projections WHERE "positionCode" <> \'G\' '
        'ORDER BY proj_points DESC NULLS LAST LIMIT 200')]
    mine, theirs = ids[0:180:12], ids[1:180:12]
    body = {"roster": mine, "opponent": theirs, "rostered": ids[:180], "league_mode": "categories",
            "categories": ["proj_goals", "proj_assists", "proj_shots", "proj_hits"],
            "slots": {"C": 2, "LW": 2, "RW": 2, "D": 4, "Util": 1},
            "start": start, "end": week[-1], "next_start": after[0], "next_end": after[-1],
            "today": start, "num_teams": 12, "max_moves": 2}
    client = app_module.app.test_client()

    answer = client.post("/standalone/api/insights", json=body).get_json()
    check("it answers", answer["status"] == "success", answer.get("message"))
    check("a row per drop and a cell per night",
          len(answer["grid"]) == len(answer["droppable"]) == wi.DEFAULT_DROPS
          and all(len(r["cells"]) == len(answer["dates"]) for r in answer["grid"]))
    taken = set(map(str, ids[:180]))
    check("nobody rostered is ever the pickup",
          all(c["moves"][0]["add"] not in taken for r in answer["grid"] for c in r["cells"] if c))
    cell = next(c for r in answer["grid"] for c in r["cells"] if c)
    move = cell["moves"][0]
    same = client.post("/standalone/api/free-agents", json={
        **body, "evaluate": {"add": move["add"], "drop": move["drop"]}}).get_json()
    check("a gain here is the Free Agents tab's for the same move",
          abs(same["candidates"][0]["gains"][move["date"]] - cell["gain"]) < 0.0011,
          (same["candidates"][0]["gains"][move["date"]], cell["gain"]))

    later = client.post("/standalone/api/insights", json={**body, "today": week[2]}).get_json()
    check("nights already gone are not planned", later["dates"][0] == week[2], later["dates"])
    # Two rostered players trade lines on the Stat Sourcing: the worst on the
    # projections is the best on his season, and must stop being the one to drop
    worst = answer["order"][0]
    best = answer["order"][-1]
    real_sourced = standalone_routes._sourced

    def swapped(source, projections, schedule):
        if source != "combined":
            return real_sourced(source, projections, schedule)
        rows = {str(p["playerId"]): p for p in projections}
        lines = {i: {k: v for k, v in rows[j].items() if k.startswith("proj")}
                 for i, j in ((worst, best), (best, worst))}
        return [{**p, **lines.get(str(p["playerId"]), {})} for p in projections]
    standalone_routes._sourced = swapped
    try:
        sourced = client.post("/standalone/api/insights", json={**body, "source": "combined"}).get_json()
    finally:
        standalone_routes._sourced = real_sourced
    check("the default drops and ranks follow the Stat Sourcing",
          worst in answer["droppable"] and worst not in sourced["droppable"]
          and best in sourced["droppable"] and sourced["source"] == "combined",
          (worst, best, sourced["droppable"]))
    check("the answer says which stats it used, the projections by default",
          answer["source"] == "projected", answer["source"])

    past = client.post("/standalone/api/insights", json={**body, "today": "2099-01-01"})
    check("a week that is over is a 400 that says so",
          past.status_code == 400 and "over" in past.get_json()["message"])
    check("an empty roster is a 400",
          client.post("/standalone/api/insights", json={**body, "roster": []}).status_code == 400)
    odd = client.post("/standalone/api/insights", json={
        **body, "droppable": "x", "max_moves": "x", "next_weight": "x", "next_start": None})
    check("malformed choices fall back, and no next week is no bonus",
          odd.status_code == 200 and odd.get_json()["nextStart"] is None, odd.get_json().get("message"))

    real_fetch = yo.fetch

    def refused():
        raise yo.OwnershipError("no")
    yo.fetch = refused
    try:
        trending = client.post("/standalone/api/insights/trending", json=body).get_json()
    finally:
        yo.fetch = real_fetch
    check("trending answers without Yahoo, and says it did",
          trending["status"] == "success" and trending["ownership"] is False, trending.get("message"))
except Exception as exc:                                    # noqa: BLE001
    check("database-backed checks ran", False, f"{type(exc).__name__}: {exc}")


# --------------------------------------------------------------------------
print("\n==============================================")
if FAILURES:
    print(f"{len(FAILURES)} check(s) FAILED:")
    for label in FAILURES:
        print(f"  - {label}")
    sys.exit(1)
print("All checks passed.")
