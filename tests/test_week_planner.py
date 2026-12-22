"""
Tests for standalone mode's week planner and its routes.

The planner half runs on a stub pool, so it asserts exact behaviour: a
player marked out is counted but never seated, a night with no game leaves a
player off it, and a goalie's start odds come from his whole team - owning
only the backup must not make him the starter. The route half runs against
the real `final_projections` and `nhl_schedule` and asserts invariants, since
tests must not rewrite either table.

Author - Jason Druckenmiller
Created - 9/16/2026
Updated - 12/22/2026
"""

import os
import sys
from pathlib import Path

os.environ.setdefault("FLASK_SECRET_KEY", "standalone-test")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import week_planner as wp                                   # noqa: E402

FAILURES = []


def check(label, cond, detail=""):
    print(f"  [{'PASS' if cond else 'FAIL'}] {label}" + (f"  -- {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(label)


def skater(pid, name, pos, team, goals, games=80):
    return {"playerId": pid, "fullName": name, "positionCode": pos,
            "eligiblePositions": pos, "teamAbbrevs": team,
            "projectedGames": games, "proj_goals": goals, "proj_shots": goals * 8}


def goalie(pid, name, team, starts, wins):
    return {"playerId": pid, "fullName": name, "positionCode": "G",
            "eligiblePositions": "G", "teamAbbrevs": team, "projectedGames": starts,
            "proj_gamesStarted": starts, "proj_wins": wins, "proj_saves": starts * 25}


# Enough skaters and goalies for σ to have a spread.
POOL = [skater(i, f"Filler {i}", "C", "SEA", 5 + i, 60) for i in range(10, 40)]
POOL += [
    skater(1, "Star", "C", "TOR", 50),
    skater(2, "Depth", "C", "TOR", 10),
    skater(3, "Winger", "LW", "MTL", 30),
    skater(4, "Idle", "D", "EDM", 20),
    goalie(5, "Starter", "TOR", 60, 35),
    goalie(6, "Backup", "TOR", 24, 11),
    goalie(7, "Other", "MTL", 55, 30),
]
POOL += [goalie(100 + i, f"Goalie {i}", "SEA", 40 + i, 20 + i) for i in range(6)]

# A full season for the goalie balancing; the week is its first three nights.
SEASON = []
for day in range(1, 29):
    iso = f"2027-02-{day:02d}"
    SEASON.append((iso, "TOR", "MTL") if day % 2 else (iso, "SEA", "TOR"))
WEEK = ["2027-02-01", "2027-02-02", "2027-02-03"]
SLOTS = {"C": 1, "LW": 1, "D": 1, "G": 1, "BN": 4}


# --------------------------------------------------------------------------
print("\n=== 1. categories from draft prep's column names ===")

cats, unmapped = wp.categories_from_columns(
    ["proj_goals", "proj_shots", "SV", "proj_goals", "proj_gamesPlayedish"])
check("columns map to Yahoo codes, in order", cats == ["G", "SOG", "SV"], cats)
check("a Yahoo code passes straight through", "SV" in cats)
check("an unknown column is reported, not dropped silently",
      unmapped == ["proj_gamesPlayedish"], unmapped)
check("rate columns map too",
      wp.categories_from_columns(["proj_savePct"])[0] == ["SVpct"])


# --------------------------------------------------------------------------
print("\n=== 2. seating a week ===")

plan = wp.plan_week(POOL, [1, 2, 3, 4, 5], ["G", "SOG", "W", "SV"], SLOTS, WEEK, SEASON)
by_id = {p["playerId"]: p for p in plan["players"]}
first = plan["days"][0]

check("a day per date, in order", [d["date"] for d in plan["days"]] == WEEK)
check("every seat is listed, filled or not",
      [s["slot"] for s in first["slots"]] == ["C", "LW", "D", "G"], first["slots"])
check("the better centre takes the only C slot",
      first["slots"][0]["player"]["fullName"] == "Star", first["slots"][0])
check("the worse one is benched, and the bench says so",
      [p["fullName"] for p in first["bench"]] == ["Depth"] and by_id[2]["benchedGames"] == 3,
      first["bench"])
check("a player whose team is idle is never on the night",
      by_id[4]["games"] == 0 and first["slots"][2]["player"] is None, by_id[4])
check("the opponent and venue ride along",
      first["slots"][0]["player"]["opponent"] == "MTL" and first["slots"][0]["player"]["home"] is True,
      first["slots"][0]["player"])
check("no team_stats means unadjusted, and says so", plan["adjusted"] is False)
check("totals cover counting categories only",
      set(plan["totals"]) == {"G", "SOG", "W", "SV"}, plan["totals"])

unknown = wp.plan_week(POOL, [1, 999999], ["G"], SLOTS, WEEK, SEASON)
check("a pruned player is reported, not a crash",
      unknown["unknownPlayers"] == [999999], unknown["unknownPlayers"])

duplicated = wp.plan_week(POOL, [1, 1, "1"], ["G"], SLOTS, WEEK, SEASON)
check("the same player twice is one player", len(duplicated["players"]) == 1)


# --------------------------------------------------------------------------
print("\n=== 3. out ===")

out = wp.plan_week(POOL, [1, 2], ["G"], SLOTS, WEEK, SEASON, out=[1])
out_by_id = {p["playerId"]: p for p in out["players"]}
check("an out player still has his games counted",
      out_by_id[1]["games"] == 3 and out_by_id[1]["out"] is True, out_by_id[1])
check("but is never seated", out_by_id[1]["starts"] == 0)
check("and his slot goes to the next man",
      out["days"][0]["slots"][0]["player"]["fullName"] == "Depth")


# --------------------------------------------------------------------------
print("\n=== 4. goalies ===")

backup_only = wp.plan_week(POOL, [6], ["W", "SV"], SLOTS, WEEK, SEASON)
seat = backup_only["days"][0]["slots"][-1]["player"]
check("owning only the backup does not make him the starter",
      seat and 0 < seat["startProbability"] < 0.5, seat)

tandem = wp.plan_week(POOL, [5, 6], ["W", "SV"], {"G": 2}, WEEK, SEASON)
for day in tandem["days"]:
    odds = sum(s["player"]["startProbability"] for s in day["slots"] if s["player"])
    check(f"{day['date']}: both of a team's goalies seated sum to one start",
          abs(odds - 1.0) < 1e-6, odds)
expected = sum(p["starts"] for p in tandem["players"])
check("expected starts across the week equal the team's games",
      abs(expected - 3.0) < 0.01, expected)


# --------------------------------------------------------------------------
print("\n=== 5. points leagues ===")

points = wp.plan_week(POOL, [1, 2], ["G", "SOG"], SLOTS, WEEK, SEASON,
                      points={"G": 3.0, "SOG": 0.0})
check("a zero-point stat drops out of the categories", points["categories"] == ["G"])
star = points["days"][0]["slots"][0]["player"]
check("value is fantasy points per game", abs(star["value"] - 3.0 * 50 / 80) < 1e-3, star)


# --------------------------------------------------------------------------
print("\n=== 6. against an opponent ===")

check("no opponent, no matchup", plan["matchup"] is None and plan["opponent"] is None)

versus = wp.plan_week(POOL, [1], ["G", "SOG"], SLOTS, WEEK, SEASON, opponent=[2])
rows = {r["category"]: r for r in versus["matchup"]["categories"]}
check("the stronger side is favoured", rows["G"]["winProbability"] > 0.5, rows["G"])
check("expected wins is the sum of the category odds",
      abs(versus["matchup"]["expectedWins"]
          - sum(r["winProbability"] for r in rows.values())) < 0.01, versus["matchup"])
check("the opponent's lineups hold the opponent's players",
      versus["opponent"]["days"][0]["slots"][0]["player"]["fullName"] == "Depth")
check("contested is 1 at a dead heat and falls away from it",
      0 < rows["G"]["contested"] < 1, rows["G"])

swamped = wp.plan_week(POOL, [1], ["G"], SLOTS, WEEK, SEASON, opponent=[2],
                       banked={"G": {"mine": 0, "theirs": 40}})
check("a banked deficit is counted in the final margin",
      swamped["matchup"]["categories"][0]["winProbability"] < 0.01
      and swamped["matchup"]["categories"][0]["theirs"] > 40, swamped["matchup"])

inverse = wp.plan_week(POOL, [5], ["GA"], SLOTS, WEEK, SEASON, opponent=[7],
                       banked={"GA": {"mine": 0, "theirs": 30}})
check("an inverse category is won by having less of it",
      inverse["matchup"]["categories"][0]["winProbability"] > 0.99, inverse["matchup"])

benched_opp = wp.plan_week(POOL, [1], ["G"], SLOTS, WEEK, SEASON, opponent=[2], opponent_out=[2])
check("an opponent marked out projects nothing",
      benched_opp["opponent"]["totals"]["G"] == 0, benched_opp["opponent"]["totals"])

rate = wp.plan_week(POOL, [5], ["W", "SVpct"], SLOTS, WEEK, SEASON, opponent=[7])
unprojected = {r["category"]: r for r in rate["matchup"]["categories"]}["SVpct"]
check("a rate category with no shots projected to divide gets no odds, and says why",
      unprojected["rate"] and unprojected["mine"] is None and "winProbability" not in unprojected
      and "No goaltending projected" in unprojected["note"]
      and rate["matchup"]["scoredCategories"] == 1, unprojected)

points_vs = wp.plan_week(POOL, [1], ["G"], SLOTS, WEEK, SEASON, opponent=[2],
                         points={"G": 3.0})
check("a points league reports points, and the better side is favoured",
      points_vs["matchup"]["mode"] == "points"
      and points_vs["matchup"]["minePoints"] > points_vs["matchup"]["theirsPoints"]
      and points_vs["matchup"]["winProbability"] > 0.5, points_vs["matchup"])

# The point of the opponent: with goals already lost and hits in reach, the
# one C slot should go to the grinder rather than the sniper, even though the
# sniper is the better player on flat weights.
sniper = {**skater(50, "Sniper", "C", "TOR", 40), "proj_hits": 20}
grinder = {**skater(51, "Grinder", "C", "TOR", 12), "proj_hits": 80}
rival = {**skater(52, "Rival", "C", "MTL", 12), "proj_hits": 75}
hitters = [{**p, "proj_hits": p.get("proj_goals", 0) * 3} for p in POOL if p["positionCode"] != "G"] + [sniper, grinder, rival]
flat = wp.plan_week(hitters, [50, 51], ["G", "HIT"], {"C": 1}, WEEK, SEASON)
chasing = wp.plan_week(hitters, [50, 51], ["G", "HIT"], {"C": 1}, WEEK, SEASON,
                       opponent=[52], banked={"G": {"mine": 0, "theirs": 30}})
check("on flat weights the better player starts",
      flat["days"][0]["slots"][0]["player"]["fullName"] == "Sniper",
      flat["days"][0]["slots"][0])
check("against a lost category, the lineup chases the live one",
      chasing["days"][0]["slots"][0]["player"]["fullName"] == "Grinder",
      (chasing["days"][0]["slots"][0], chasing["weights"]))


# --------------------------------------------------------------------------
print("\n=== 6b. GAA and save percentage ===")


def netminder(pid, name, team, starts, goals_against, shots_against):
    return {**goalie(pid, name, team, starts, starts // 2),
            "proj_goalsAgainst": goals_against, "proj_shotsAgainst": shots_against,
            "proj_saves": shots_against - goals_against}


# Per start: the Wall concedes 2.2 on 30 shots (.927), the Sieve 3.4 on 28 (.879)
RATIO_POOL = [p for p in POOL if p["positionCode"] != "G"] + [
    netminder(5, "Wall", "TOR", 60, 132, 1800),
    netminder(6, "Wall's Backup", "TOR", 24, 70, 670),
    netminder(7, "Sieve", "MTL", 55, 187, 1540),
] + [netminder(100 + i, f"Goalie {i}", "SEA", 40 + i, (40 + i) * 3, (40 + i) * 29) for i in range(6)]
RATIOS = ["W", "GAA", "SVpct"]

versus = wp.plan_week(RATIO_POOL, [5], RATIOS, SLOTS, WEEK, SEASON, opponent=[7])
rows = {r["category"]: r for r in versus["matchup"]["categories"]}
check("GAA and save percentage are projected from each side's goalie starts",
      rows["GAA"]["mine"] < rows["GAA"]["theirs"] and rows["SVpct"]["mine"] > rows["SVpct"]["theirs"]
      and abs(rows["SVpct"]["mine"] - (1800 - 132) / 1800) < 0.002, rows)
check("the better goalie is favoured in both, GAA the lower-is-better way",
      rows["GAA"]["winProbability"] > 0.5 and rows["SVpct"]["winProbability"] > 0.5
      and 0 < rows["GAA"]["contested"] <= 1, rows)
check("both count in the expected categories won",
      versus["matchup"]["scoredCategories"] == 3
      and abs(versus["matchup"]["expectedWins"] - sum(r["winProbability"] for r in rows.values())) < 0.01,
      versus["matchup"])
check("and the matchup says what they rest on",
      versus["matchup"]["goaltending"]["mine"]["minutesFrom"] == "none"
      and versus["matchup"]["goaltending"]["mine"]["starts"] > 1, versus["matchup"].get("goaltending"))
check("the parts they are built from are carried, never shown or totalled",
      set(versus["totals"]) == {"W"} and "GA" not in versus["weights"]
      and all(set(p["perGame"]) <= set(RATIOS) for p in versus["players"]),
      (versus["totals"], versus["weights"]))

# Two blow-ups already banked: 12 goals in 120 minutes is a 6.00 GAA, .880
behind = wp.plan_week(RATIO_POOL, [5], RATIOS, SLOTS, WEEK, SEASON, opponent=[7],
                      goalie_stats={"mine": {"GA": "12", "SA": "100", "SV": "88", "GAA": "6.00"}})
late = {r["category"]: r for r in behind["matchup"]["categories"]}
check("the week so far is built in, and shown",
      late["GAA"]["soFarMine"] == 6.0 and late["SVpct"]["soFarMine"] == 0.88
      and late["GAA"]["mine"] > rows["GAA"]["mine"] + 1, late["GAA"])
check("and turns the odds",
      late["GAA"]["winProbability"] < 0.5 < rows["GAA"]["winProbability"], (late["GAA"], rows["GAA"]))

flat_seats = wp.plan_week(RATIO_POOL, [5, 6], ["W"], {"G": 1}, WEEK, SEASON, opponent=[7])
ratio_seats = wp.plan_week(RATIO_POOL, [5, 6], RATIOS, {"G": 1}, WEEK, SEASON, opponent=[7],
                           goalie_stats={"mine": {"GA": "12", "SA": "100", "SV": "88", "GAA": "6.00"}})
check("they do not set lineups yet: the same goalies start with or without them",
      [[s["player"] and s["player"]["fullName"] for s in d["slots"]] for d in flat_seats["days"]]
      == [[s["player"] and s["player"]["fullName"] for s in d["slots"]] for d in ratio_seats["days"]])

in_points = wp.plan_week(RATIO_POOL, [5], ["W", "GAA"], SLOTS, WEEK, SEASON, opponent=[7],
                         points={"W": 5.0, "GAA": -1.0})
check("a points league lists a ratio but does not project it",
      {"category": "GAA", "rate": True} in in_points["matchup"]["categories"]
      and "goaltending" not in in_points["matchup"], in_points["matchup"])

ratio_week = wp.Week(RATIO_POOL + [skater(60, "Free C", "C", "TOR", 30)], ["G", "GAA", "SVpct"],
                     {"C": 1, "G": 1}, WEEK, SEASON)
banked_goalies = {"theirs": {"GA": 3, "SA": 70, "SV": 67, "GAA": 1.5}}
search = wp.free_agents(ratio_week, [2, 5], [2, 5, 7], opponent=[7], goalie_stats=banked_goalies,
                        evaluate={"add": 60, "drop": 2})
plain = wp.plan_week(None, [2, 5], None, None, None, None, week=ratio_week, opponent=[7],
                     goalie_stats=banked_goalies)
unbanked = wp.plan_week(None, [2, 5], None, None, None, None, week=ratio_week, opponent=[7])
check("the free-agent search counts them the way the plan does, week so far included",
      abs(search["baseline"] - plain["matchup"]["expectedWins"]) < 0.01
      and abs(search["baseline"] - unbanked["matchup"]["expectedWins"]) > 0.05,
      (search["baseline"], plain["matchup"]["expectedWins"], unbanked["matchup"]["expectedWins"]))


# --------------------------------------------------------------------------
print("\n=== 6c. the goalie minimum ===")

# TOR plays all three nights, MTL two: the Sieve cannot reach 3 from nothing
short = wp.plan_week(RATIO_POOL, [1, 5], ["G"] + RATIOS, SLOTS, WEEK, SEASON, opponent=[2, 7],
                     goalie_minimum=3, goalie_stats={"mine": {"GP": 3}})
odds = {r["category"]: r["winProbability"] for r in short["matchup"]["categories"]}
plain_odds = {r["category"]: r["winProbability"] for r in wp.plan_week(
    RATIO_POOL, [1, 5], ["G"] + RATIOS, SLOTS, WEEK, SEASON, opponent=[2, 7])["matchup"]["categories"]}
reach = short["matchup"]["goalieMinimum"]
check("an opponent who cannot reach the minimum forfeits every goalie category",
      reach["theirs"]["chance"] == 0 and reach["mine"]["chance"] == 1
      and all(odds[c] == 1.0 for c in RATIOS), (odds, reach))
check("and nothing else changes",
      odds["G"] == plain_odds["G"], (odds["G"], plain_odds["G"]))

unsure = wp.plan_week(RATIO_POOL, [1, 5], ["G"] + RATIOS, SLOTS, WEEK, SEASON, opponent=[2, 7],
                      goalie_minimum=3)
unsure_reach = unsure["matchup"]["goalieMinimum"]
unsure_odds = {r["category"]: r["winProbability"] for r in unsure["matchup"]["categories"]}
check("the matchup says where each side stands",
      unsure_reach["minimum"] == 3 and unsure_reach["mine"]["soFar"] == 0
      and unsure_reach["mine"]["soFarFrom"] == "none"
      and 0 < unsure_reach["mine"]["toCome"] <= 3 and 0 < unsure_reach["mine"]["chance"] < 1, unsure_reach)
check("and when you might fall short too, both sides' chances are weighed",
      abs(unsure_odds["W"] - (unsure_reach["mine"]["chance"]
                              + 0.5 * (1 - unsure_reach["mine"]["chance"]))) < 0.002,
      (unsure_odds, unsure_reach))

through = wp.plan_week(RATIO_POOL, [1, 5], ["G"] + RATIOS, SLOTS, WEEK, SEASON, opponent=[2, 7],
                       goalie_minimum=3, goalie_stats={"mine": {"GP": 3}, "theirs": {"GP": "2"}})
through_reach = through["matchup"]["goalieMinimum"]
check("appearances so far count toward it",
      through_reach["mine"]["chance"] == 1.0 and through_reach["mine"]["soFarFrom"] == "yahoo"
      and through_reach["theirs"]["chance"] > 0.5, through_reach)
both_short = wp.plan_week(RATIO_POOL, [1, 5], ["G"] + RATIOS, SLOTS, WEEK, SEASON, opponent=[2, 7],
                          goalie_minimum=5)
check("both sides short is a tie in every goalie category",
      all(r["winProbability"] == 0.5 for r in both_short["matchup"]["categories"] if r["category"] in RATIOS),
      both_short["matchup"]["categories"])
check("with no minimum, no forfeit and nothing said",
      wp.plan_week(RATIO_POOL, [1, 5], ["G"] + RATIOS, SLOTS, WEEK, SEASON, opponent=[2, 7],
                   goalie_minimum=0)["matchup"].get("goalieMinimum") is None)
check("without an opponent, your own standing is still reported",
      wp.plan_week(RATIO_POOL, [5], RATIOS, SLOTS, WEEK, SEASON, goalie_minimum=3)["goalieMinimum"]["mine"]["chance"] > 0)

POINTS = {"G": 3.0, "W": 4.0, "GA": -2.0, "SV": 0.2}
counted = wp.plan_week(RATIO_POOL, [1, 5], list(POINTS), SLOTS, WEEK, SEASON, opponent=[2, 7],
                       points=POINTS)
zeroed = wp.plan_week(RATIO_POOL, [1, 5], list(POINTS), SLOTS, WEEK, SEASON, opponent=[2, 7],
                      points=POINTS, goalie_minimum=5)
goalie_points = zeroed["matchup"]["goaliePoints"]
check("a points league short of the minimum scores no goalie points",
      abs(zeroed["matchup"]["minePoints"] - (counted["matchup"]["minePoints"] - goalie_points["mine"])) < 0.02
      and abs(zeroed["matchup"]["theirsPoints"] - (counted["matchup"]["theirsPoints"] - goalie_points["theirs"])) < 0.02
      and goalie_points["mine"] != 0, (zeroed["matchup"], counted["matchup"]))

# A free goalie who gets you to the minimum is worth the categories it saves
minimum_week = wp.Week(RATIO_POOL, ["G"] + RATIOS, SLOTS, WEEK, SEASON)
needs_goalie = wp.free_agents(minimum_week, [1, 6], [1, 6, 2, 7], opponent=[2, 7], goalie_minimum=3,
                              goalie_stats={"theirs": {"GP": 2}}, evaluate={"add": 5, "drop": None})
no_minimum = wp.free_agents(minimum_week, [1, 6], [1, 6, 2, 7], opponent=[2, 7],
                            goalie_stats={"theirs": {"GP": 2}}, evaluate={"add": 5, "drop": None})
check("the free-agent search values a goalie for getting you to the minimum",
      needs_goalie["candidates"][0]["gain"] > no_minimum["candidates"][0]["gain"] + 0.1,
      (needs_goalie["candidates"][0]["gains"], no_minimum["candidates"][0]["gains"]))


# --------------------------------------------------------------------------
print("\n=== 7. planned moves ===")

check("a move applies from its date, not before",
      wp.roster_on([1, 2], [{"add": 3, "drop": 2, "date": "2027-02-02"}], "2027-02-01") == ["1", "2"]
      and wp.roster_on([1, 2], [{"add": 3, "drop": 2, "date": "2027-02-02"}], "2027-02-02") == ["1", "3"])
check("moves chain in date order, whatever order they arrive in",
      wp.roster_on([1], [{"add": 3, "drop": 2, "date": "2027-02-03"},
                         {"add": 2, "drop": 1, "date": "2027-02-01"}], "2027-02-03") == ["3"])
check("an add with no drop just grows the roster",
      wp.roster_on([1], [{"add": 2, "drop": None, "date": "2027-02-01"}], "2027-02-01") == ["1", "2"])

# Star (TOR) plays every night; swap him for Winger (MTL) from the second night.
moved = wp.plan_week(POOL, [1], ["G"], {"C": 1, "LW": 1}, WEEK, SEASON,
                     moves=[{"add": 3, "drop": 1, "date": "2027-02-02"}])
moved_by_id = {p["playerId"]: p for p in moved["players"]}
check("the dropped player plays until the night before the move",
      moved_by_id[1]["games"] == 1 and moved_by_id[1]["dropped"], moved_by_id[1])
check("the added player counts from the move's night on",
      moved_by_id[3]["games"] == 1 and moved_by_id[3]["added"], moved_by_id[3])
check("and the lineups follow",
      moved["days"][0]["slots"][0]["player"]["fullName"] == "Star"
      and moved["days"][1]["slots"][0]["player"] is None
      and moved["days"][2]["slots"][1]["player"]["fullName"] == "Winger",
      [d["slots"] for d in moved["days"]])


# --------------------------------------------------------------------------
print("\n=== 8. free agents ===")

# A league of three: mine, the opponent's, and one other holding the star.
FA_POOL = POOL + [
    skater(60, "Hot Winger", "LW", "TOR", 45),       # free, plays every night
    skater(61, "Cold Winger", "LW", "EDM", 60),      # free, never plays this week
    skater(62, "Owned Winger", "LW", "TOR", 55),     # on the third team
    skater(63, "My Weak LW", "LW", "TOR", 6),
    skater(64, "My Injured C", "C", "TOR", 2),
]
SMALL = {"C": 1, "LW": 1}
week = wp.Week(FA_POOL, ["G", "SOG"], SMALL, WEEK, SEASON)
mine, theirs, third = [1, 63, 64], [2, 3], [62]
rostered = mine + theirs + third
season = {"1": {"value": 9, "rank": 1}, "63": {"value": 1, "rank": 90},
          "64": {"value": 0.5, "rank": 95}}

found = wp.free_agents(week, mine, rostered, out=[64], opponent=theirs, season=season)
names = [c["player"]["fullName"] for c in found["candidates"]]
check("the best add is the free agent who plays and produces", names[0] == "Hot Winger", names)
check("nobody on any roster is suggested", "Owned Winger" not in names and "Star" not in names, names)
check("a free agent with no games this week is not suggested", "Cold Winger" not in names, names)
check("the metric is expected categories won against an opponent",
      found["metric"] == "expectedWins", found["metric"])
check("the suggested drop is the weakest on the season - never the one marked out",
      found["dropCandidates"][0] == "63" and "64" not in found["dropCandidates"],
      found["dropCandidates"])

best = found["candidates"][0]
check("a gain is given for every night of the week", set(best["gains"]) == set(WEEK), best["gains"])
check("the recommended date is the best of them",
      best["gain"] == max(best["gains"].values())
      and best["gains"][best["recommendedDate"]] == best["gain"], best)
check("the season rank rides along for both sides of the move",
      best["drop"]["seasonRank"] == 90, best["drop"])

# The gain has to be the real difference a plan would show, not an estimate.
before = wp.plan_week(None, mine, None, None, None, None, week=week, out=[64], opponent=theirs)
after = wp.plan_week(None, mine, None, None, None, None, week=week, out=[64], opponent=theirs,
                     moves=[{"add": 60, "drop": int(best["drop"]["playerId"]),
                             "date": best["recommendedDate"]}])
real = after["matchup"]["expectedWins"] - before["matchup"]["expectedWins"]
check("the gain shown matches re-planning the week with the move made",
      abs(real - best["gain"]) < 0.02, (real, best["gain"]))

chosen = wp.free_agents(week, mine, rostered, out=[64], opponent=theirs, season=season,
                        evaluate={"add": 60, "drop": 1})
check("a user's own drop is scored instead of the suggestion",
      len(chosen["candidates"]) == 1 and chosen["candidates"][0]["drop"]["fullName"] == "Star",
      chosen["candidates"])
check("and dropping the star for him is worse than dropping the weak winger",
      chosen["candidates"][0]["gain"] < best["gain"], (chosen["candidates"][0]["gain"], best["gain"]))

for label, bad in [("an add already on a roster", {"add": 62, "drop": 63}),
                   ("a drop not on your roster", {"add": 60, "drop": 2}),
                   ("an add not in the projections", {"add": 999999, "drop": 63})]:
    try:
        wp.free_agents(week, mine, rostered, opponent=theirs, evaluate=bad)
        check(f"{label} is refused", False)
    except ValueError:
        check(f"{label} is refused", True)

planned = wp.free_agents(week, mine, rostered, out=[64], opponent=theirs, season=season,
                         moves=[{"add": 60, "drop": 63, "date": WEEK[0]}])
check("a free agent already added by a planned move is not suggested again",
      "Hot Winger" not in [c["player"]["fullName"] for c in planned["candidates"]],
      planned["candidates"])

solo = wp.free_agents(week, mine, rostered, out=[64], season=season)
check("without an opponent the search still runs, on lineup value",
      solo["metric"] == "value" and solo["candidates"]
      and solo["candidates"][0]["player"]["fullName"] == "Hot Winger", solo)

points_week = wp.Week(FA_POOL, ["G"], SMALL, WEEK, SEASON, points={"G": 3.0})
in_points = wp.free_agents(points_week, mine, rostered, out=[64], opponent=theirs, season=season)
check("a points league judges moves in points",
      in_points["metric"] == "points" and in_points["candidates"][0]["gain"] > 0, in_points)


# --------------------------------------------------------------------------
print("\n=== 8b. manual lineups and the roster view ===")

check("seats are listed specific positions first, goalies last",
      wp.seat_order({"G": 1, "D": 1, "LW": 1, "C": 2}) == ["C", "C", "LW", "D", "G"])

# Seat order for SLOTS is C, LW, D, G. Star is the better centre; set Depth instead.
optimal = wp.plan_week(POOL, [1, 2, 3, 5], ["G", "SOG"], SLOTS, WEEK, SEASON)
hand = wp.plan_week(POOL, [1, 2, 3, 5], ["G", "SOG"], SLOTS, WEEK, SEASON,
                    lineups={WEEK[0]: [2, 3, None, 5]})
night = hand["days"][0]
check("a night set by hand keeps the player chosen, over the better one",
      night["slots"][0]["player"]["fullName"] == "Depth"
      and "Star" in [p["fullName"] for p in night["bench"]], night["slots"])
check("and says it was set by hand, with nothing it could not keep",
      night.get("manual") is True and night["problems"] == [], night)
check("the other nights are still the optimiser's",
      "manual" not in hand["days"][1] and hand["days"][1]["slots"][0]["player"]["fullName"] == "Star")
check("the totals follow the lineup that was set",
      hand["totals"]["G"] < optimal["totals"]["G"], (hand["totals"], optimal["totals"]))

broken = wp.plan_week(POOL, [1, 2, 3, 4, 5], ["G"], SLOTS, WEEK, SEASON,
                      lineups={WEEK[0]: [3, 2, 4, 999]})
reasons = {p["seat"]: p["reason"] for p in broken["days"][0]["problems"]}
check("a seat that cannot be kept is left empty and reported, never refilled",
      reasons == {0: "ineligible", 1: "ineligible", 2: "unavailable", 3: "unavailable"}
      and all(s["player"] is None for s in broken["days"][0]["slots"]), reasons)
twice = wp.manual_lineup([{"playerId": 1, "eligiblePositions": "C"}], {"C": 1, "F": 1}, [1, 1])
check("the same player in two seats keeps the first",
      twice[1] == [{"seat": 1, "playerId": "1", "reason": "twice"}], twice)
gap = wp.plan_week(POOL, [1, 2], ["G"], {"C": 2}, WEEK, SEASON, lineups={WEEK[0]: [None, 2]})
check("an empty seat stays where it was set - the next one does not slide into it",
      [s["player"] and s["player"]["fullName"] for s in gap["days"][0]["slots"]] == [None, "Depth"],
      gap["days"][0]["slots"])

against = wp.plan_week(POOL, [1, 2, 3, 5], ["G", "SOG"], SLOTS, WEEK, SEASON, opponent=[7],
                       lineups={WEEK[0]: [2, 3, None, 5]})
check("against an opponent the matchup weighting never re-seats a manual night",
      against["days"][0]["slots"][0]["player"]["fullName"] == "Depth" and against["matchup"])

star = {p["playerId"]: p for p in hand["players"]}[1]
check("each player's nights say whether he starts or sits, and against whom",
      [(n["date"], n["status"], n["opponent"], n["home"]) for n in star["nights"]]
      == [(WEEK[0], "bench", "MTL", True), (WEEK[1], "start", "SEA", False),
          (WEEK[2], "start", "MTL", True)], star["nights"])
out_star = {p["playerId"]: p for p in out["players"]}[1]
check("a player marked out shows as out on his nights", {n["status"] for n in out_star["nights"]} == {"out"})

following = wp.plan_week(POOL, [1], ["G"], SLOTS, WEEK, SEASON,
                         next_dates=["2027-02-04", "2027-02-05"])
check("next week's games are listed per player",
      [(g["date"], g["opponent"], g["home"]) for g in following["players"][0]["nextWeek"]]
      == [("2027-02-04", "SEA", False), ("2027-02-05", "MTL", True)],
      following["players"][0]["nextWeek"])

heat = {p["playerId"]: p["heat"] for p in hand["players"]}
check("the per-game line is shaded against the pool, better players hotter",
      heat[1]["G"] > heat[2]["G"] and 0 <= heat[2]["G"] <= 1, heat)
check("and each player carries his unadjusted per-game line for the league's categories",
      set(star["perGame"]) == {"G", "SOG"}, star["perGame"])

# Every night set by hand: a free agent nobody seats is worth nothing.
all_hand = {night: [1, 63] for night in WEEK}
fixed = wp.free_agents(week, mine, rostered, out=[64], opponent=theirs, season=season,
                       evaluate={"add": 60, "drop": None}, lineups=all_hand)
check("the free-agent search holds manual nights as the plan does",
      all(abs(g) < 1e-9 for g in fixed["candidates"][0]["gains"].values()),
      fixed["candidates"][0]["gains"])


# --------------------------------------------------------------------------
print("\n=== 8c. the free agent pool ===")

pool = wp.available(week, rostered, next_games=wp.games_by_team(SEASON, ["2027-02-04"]))
by_name = {p["fullName"]: p for p in pool}
check("everyone on a roster in the league is left out",
      not {"Star", "My Weak LW", "Depth", "Owned Winger"} & set(by_name), sorted(by_name))
check("a free agent who plays this week carries his nights and opponents",
      by_name["Hot Winger"]["games"] == 3
      and by_name["Hot Winger"]["nights"][0]["opponent"] == "MTL", by_name["Hot Winger"]["nights"])
check("one who does not is still listed, with no games",
      by_name["Cold Winger"]["games"] == 0 and by_name["Cold Winger"]["nights"] == [])
check("each carries his per-game line, its shading and next week's games",
      set(by_name["Hot Winger"]["perGame"]) == {"G", "SOG"}
      and 0 <= by_name["Hot Winger"]["heat"]["G"] <= 1
      and by_name["Hot Winger"]["nextWeek"][0]["date"] == "2027-02-04",
      by_name["Hot Winger"])
goalie_pool = wp.available(wp.Week(FA_POOL, ["W"], SMALL, WEEK, SEASON), [])
free_goalie = {p["fullName"]: p for p in goalie_pool}["Starter"]
check("a goalie carries his share of his team's starts, so a per-start line reads honestly",
      0 < free_goalie["startShare"] <= 1, free_goalie.get("startShare"))


# --------------------------------------------------------------------------
print("\n=== 9. routes on real data ===")

try:
    import app as app_module
    from db import fetch_all

    client = app_module.app.test_client()

    page = client.get("/standalone/")
    check("the page renders signed out", page.status_code == 200
          and b"League Home" in page.data, page.status_code)
    # One unclosed <div> nests every later tab inside a hidden one, and the
    # page still renders - the tab is simply blank. It happened once.
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(page.data, "html.parser")
    panels = soup.select(".tab-panel")
    check("every League Home tab panel sits directly in <main>, none inside another",
          [p.get("id") for p in panels] == ["tab-league", "tab-matchup", "tab-lineups",
                                            "tab-free-agents", "tab-goalies", "tab-insights",
                                            "tab-history"]
          and all(p.parent.name == "main" for p in panels),
          [(p.get("id"), p.parent.name) for p in panels])
    check("the old stub URL still lands there",
          client.get("/standalone").status_code in (301, 308))

    setup = client.get("/standalone/api/setup").get_json()
    check("setup lists players and scorable categories",
          setup["status"] == "success" and setup["players"]
          and any(c["code"] == "SOG" for c in setup["categories"]),
          setup.get("message"))

    week = fetch_all('SELECT min("gameDate") AS lo FROM nhl_schedule')[0]["lo"]
    if not week:
        check("nhl_schedule has games to plan against", False, "empty table")
    else:
        ids = [p["playerId"] for p in setup["players"][:25]]
        body = {"roster": ids, "categories": ["proj_goals", "proj_shots", "proj_wins"],
                "slots": {"C": 2, "LW": 2, "RW": 2, "D": 4, "Util": 1, "G": 2, "BN": 4},
                "start": week, "end": week}
        response = client.post("/standalone/api/week", json=body)
        data = response.get_json()
        check("a real roster plans", response.status_code == 200
              and data["status"] == "success", data.get("message"))
        if response.status_code == 200:
            day = data["days"][0]
            seated = [s["player"] for s in day["slots"] if s["player"]]
            check("nobody is seated twice in a night",
                  len({p["playerId"] for p in seated}) == len(seated))
            check("every seated player has a game that night",
                  all(p.get("opponent") for p in seated), seated[:3])
            check("every player carries a season rank and his form for the roster view",
                  all("seasonRank" in p and "form" in p for p in data["players"])
                  and any(p["seasonRank"] for p in data["players"]), data["players"][:1])

            seats = [s["player"] and s["player"]["playerId"] for s in day["slots"]]
            manual = client.post("/standalone/api/week", json={
                **body, "lineups": {day["date"]: [None] + seats[1:], "not-a-date": [1], "2027-01-01": "x"},
            }).get_json()
            check("a manual night comes back as set; malformed ones are dropped, not refused",
                  manual["status"] == "success" and manual["days"][0].get("manual")
                  and manual["days"][0]["slots"][0]["player"] is None, manual.get("message"))

        # GAA and save percentage on real goalies, over a real week: odds for
        # both, and the same projection the Goalie Planning tab shows
        from datetime import date as _date, timedelta as _timedelta
        starters = [r["playerId"] for r in fetch_all(
            'SELECT "playerId" FROM final_projections WHERE "positionCode" = \'G\''
            ' ORDER BY "proj_gamesStarted" DESC NULLS LAST LIMIT 4')]
        seven = (_date.fromisoformat(str(week)) + _timedelta(days=6)).isoformat()
        ratio_body = {**body, "roster": ids[:12] + starters[:2], "opponent": ids[12:24] + starters[2:],
                      "categories": ["proj_wins", "proj_goalsAgainstAverage", "proj_savePct"],
                      "start": str(week), "end": seven,
                      "goalie_stats": {"mine": {"GA": 4, "SA": 61, "SV": 57, "GAA": 2.05},
                                       "theirs": {"GA": 0, "SA": 33, "SV": 33, "GAA": 0}}}
        ratio_plan = client.post("/standalone/api/week", json=ratio_body).get_json()
        ratio_rows = {r["category"]: r for r in (ratio_plan.get("matchup") or {}).get("categories", [])}
        check("real goalies over a real week get odds for GAA and save percentage",
              all(0 < (ratio_rows.get(c) or {}).get("winProbability", 0) < 1 for c in ("GAA", "SVpct"))
              and 1.0 < ratio_rows["GAA"]["mine"] < 5.0 and 0.85 < ratio_rows["SVpct"]["mine"] < 0.95,
              ratio_rows or ratio_plan.get("message"))
        goalie_tab = client.post("/standalone/api/goalies", json=ratio_body).get_json()
        if ratio_rows and goalie_tab.get("status") == "success":
            check("the Matchup tab and Goalie Planning project the same GAA and save percentage",
                  all(abs(ratio_rows["GAA"][who] - goalie_tab[side]["projected"]["GAA"]) < 1e-3
                      and abs(ratio_rows["SVpct"][who] - goalie_tab[side]["projected"]["SVpct"]) < 2e-4
                      for who, side in (("mine", "mine"), ("theirs", "theirs"))),
                  (ratio_rows["GAA"], ratio_rows["SVpct"],
                   goalie_tab["mine"]["projected"], goalie_tab["theirs"]["projected"]))
            check("a week of shutouts so far is measured by its shots on both",
                  goalie_tab["theirs"]["minutesFrom"] == "shots"
                  and ratio_plan["matchup"]["goaltending"]["theirs"]["minutesFrom"] == "shots")

        pool_response = client.post("/standalone/api/free-agents/pool",
                                    json={**body, "rostered": ids})
        pool_data = pool_response.get_json()
        check("the free agent pool comes back as player lines the table can show",
              pool_response.status_code == 200 and pool_data["players"]
              and all("seasonRank" in p and "form" in p and "heat" in p
                      for p in pool_data["players"][:5]), pool_data.get("message"))
        check("and nobody rostered is in it",
              not ({str(i) for i in ids}
                   & {str(p["playerId"]) for p in pool_data.get("players", [])}))
        check("an empty roster is a 400 there too, not a 500",
              client.post("/standalone/api/free-agents/pool",
                          json={**body, "roster": []}).status_code == 400)

        # Render has neither player_game_stats nor team_stats until its
        # nightly job first runs - it creates both. Three routes read them -
        # for form, the venue peripherals and the opponent adjustment - and a
        # deployment that has never scraped a game must still plan.
        import player_form
        import routes.standalone_routes as standalone_routes

        def missing_table(*_args, **_kwargs):
            raise RuntimeError('relation "player_game_stats" does not exist')

        real_form_fetch = player_form.fetch_all
        real_peripheral = standalone_routes._peripheral_cache['value']
        player_form.fetch_all = missing_table
        standalone_routes._peripheral_cache.update(at=0.0, value=None)
        real_route_fetch = standalone_routes.fetch_all

        def fetch_without_games(sql, params=None):
            if 'player_game_stats' in str(sql) or 'team_stats' in str(sql):
                return missing_table()
            return real_route_fetch(sql, params)

        standalone_routes.fetch_all = fetch_without_games
        try:
            for path, extra in [("/standalone/api/week", {}),
                                ("/standalone/api/free-agents/pool", {"rostered": ids}),
                                ("/standalone/api/goalies", {})]:
                answer = client.post(path, json={**body, **extra})
                check(f"{path} still answers with no games scraped yet",
                      answer.status_code == 200, (answer.status_code,
                                                  answer.get_json().get("message")))
                if path == "/standalone/api/week":
                    check("and says it is unadjusted, with no team strength to adjust by",
                          answer.get_json().get("adjusted") is False)
                    check("but home ice still applies, at its long-run size",
                          answer.get_json().get("homeIce") is True)
        finally:
            player_form.fetch_all = real_form_fetch
            standalone_routes.fetch_all = real_route_fetch
            standalone_routes._peripheral_cache.update(at=0.0, value=real_peripheral)

        bad = [
            ({**body, "roster": []}, "an empty roster"),
            ({**body, "categories": ["nope"]}, "no usable categories"),
            ({**body, "slots": {"BN": 5}}, "no starting slots"),
            ({**body, "end": "2000-01-01"}, "an end before the start"),
            ({**body, "league_mode": "points", "points": {}}, "points with no values"),
        ]
        for payload, label in bad:
            check(f"{label} is a 400, not a 500",
                  client.post("/standalone/api/week", json=payload).status_code == 400)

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
