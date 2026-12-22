"""
A signed-in user's Yahoo leagues, read live from the Fantasy API.

The authenticated counterpart of `yahoo_league_api`, for the Yahoo page
(`routes/yahoo_live_routes.py`). It works for private leagues, which the
public API refuses. By design:

- **Read-only.** Only GETs; nothing here can add, drop or set a lineup.
- **Nothing is kept.** What Yahoo sends goes to the page that asked and is
  then gone: no table, no cache, no session. Do not route these reads through
  `yahoo_public_cache` or the per-league tables to save requests.

Both APIs answer `format=json_f` with the same flat JSON, so settings are read
by `yahoo_league_api.parse_settings`. That the signed-in API matches in every
field is an assumption until a real sign-in completes.

Author - Jason Druckenmiller
Created - 12/22/2026
Updated - 12/22/2026
"""

import re

import yahoo_auth
from yahoo_auth import YahooAuthError
from yahoo_league_api import number, parse_settings
from yahoo_rosters import OUT_STATUSES

LEAGUE_KEY = re.compile(r"^\d+\.l\.\d+$")
NOT_PLAYING_SLOTS = frozenset({"BN", "IR", "IR+", "NA"})


def _league(guid, path):
    """The `league` object of an API answer."""
    data = yahoo_auth.api_get(guid, path, {"format": "json_f"})
    try:
        league = data["fantasy_content"]["league"]
    except (KeyError, TypeError) as exc:
        raise YahooAuthError("Yahoo sent something other than league data.") from exc
    if not isinstance(league, dict):
        raise YahooAuthError("Yahoo sent league data in a shape this page does not read.")
    return league


def leagues(guid):
    """The user's NHL leagues this season."""
    return yahoo_auth.fetch_nhl_leagues(guid)


def league(guid, key):
    """
    {settings, teams}: the league's settings and every team's current roster.
    A player is {id, name, team, positions, slot, starting, status, statusFull,
    out}; `mine` marks the signed-in user's own team.
    """
    settings = parse_settings(_league(guid, f"/league/{key}/settings"), key)
    teams = []
    for wrapper in _league(guid, f"/league/{key}/teams/roster").get("teams") or []:
        team = wrapper.get("team") or {}
        players = [_player(entry.get("player") or {})
                   for entry in (team.get("roster") or {}).get("players") or []]
        teams.append({
            "key": team.get("team_key"),
            "name": team.get("name"),
            "mine": _is_mine(team),
            "players": players,
        })
    return {"settings": settings, "teams": teams}


def _is_mine(team):
    return str(team.get("is_owned_by_current_login") or "0") == "1"


def _player(raw):
    slot = (raw.get("selected_position") or {}).get("position")
    status = raw.get("status") or None
    return {
        "id": str(raw.get("player_id") or ""),
        "name": (raw.get("name") or {}).get("full") or "",
        "team": raw.get("editorial_team_abbr") or "",
        "positions": raw.get("display_position") or "",
        "slot": slot,
        "starting": bool(slot) and slot not in NOT_PLAYING_SLOTS,
        "status": status,
        "statusFull": raw.get("status_full") or None,
        "out": status in OUT_STATUSES,
    }


def scoreboard(guid, key, week=None):
    """
    {week, start, end, weekStatus, matchups: [{teams: [{key, name, mine, points,
    projected, stats}], winners}]} for a week, or the current one. `stats` are Yahoo's
    values as it writes them, by stat id. `winners` is Yahoo's own verdict per
    stat id - a team key, or None for a tie: it is decided on unrounded ratios
    and after any goalie-minimum forfeit, which the values do not show.
    """
    path = f"/league/{key}/scoreboard" + (f";week={int(week)}" if week else "")
    board = _league(guid, path).get("scoreboard") or {}
    matchups, start, end, status = [], None, None, None
    for wrapper in board.get("matchups") or []:
        matchup = wrapper.get("matchup") or {}
        start = start or matchup.get("week_start")
        end = end or matchup.get("week_end")
        status = status or matchup.get("status")
        verdicts = [w.get("stat_winner") or {} for w in matchup.get("stat_winners") or []]
        matchups.append({
            "teams": [_side(side.get("team") or {}) for side in matchup.get("teams") or []],
            "winners": {str(v["stat_id"]): v.get("winner_team_key") for v in verdicts
                        if v.get("stat_id") is not None},
        })
    return {"week": int(board.get("week") or week or 0) or None, "start": start, "end": end,
            "weekStatus": status, "matchups": matchups}


def _side(team):
    return {
        "key": team.get("team_key"),
        "name": team.get("name"),
        "mine": _is_mine(team),
        "points": number((team.get("team_points") or {}).get("total")),
        "projected": number((team.get("team_projected_points") or {}).get("total")),
        "stats": {str(s["stat"]["stat_id"]): s["stat"].get("value")
                  for s in (team.get("team_stats") or {}).get("stats", []) if s.get("stat")},
    }
