"""
The Yahoo page: connecting, reading a league live, and staying apart.

Runs the real app against a stub Yahoo. Covers the sign-in it shares /callback
for (state, a declined consent, the home page's own sign-in unaffected), the
leagues, rosters and scoreboard it reads, each refusal explained, rate limits
waited out, tokens dropped on disconnect - and that no fantasy data is kept:
nothing in the public cache, nothing in the session, `no-store` on answers.

`--serve` leaves the app and stub running on :5055, for looking at the page.

Author - Jason Druckenmiller
Created - 12/22/2026
Updated - 12/22/2026
"""

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

STUB = 8741
GUID = "TESTGUIDLIVE00000000000001"
os.environ.update({
    "YAHOO_CONSUMER_KEY": "test-key", "YAHOO_CONSUMER_SECRET": "test-secret",
    "FLASK_SECRET_KEY": "test-secret-yahoo-live", "YAHOO_SCOPE": "",
    "YAHOO_TOKEN_URL": f"http://127.0.0.1:{STUB}/token",
    "YAHOO_API_BASE": f"http://127.0.0.1:{STUB}/fantasy/v2",
})
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

KEY = "477.l.5848"
CALLS, FAIL = [], []


def _team(number, name, mine=False, **extra):
    team = {"team_key": f"{KEY}.t.{number}", "team_id": str(number), "name": name, **extra}
    if mine:
        team["is_owned_by_current_login"] = 1
    return {"team": team}


def _player(pid, name, nhl, pos, slot, **extra):
    return {"player": {"player_id": str(pid), "name": {"full": name}, "editorial_team_abbr": nhl,
                       "display_position": pos, "selected_position": {"position": slot}, **extra}}


def _stats(*pairs):
    return {"stats": [{"stat": {"stat_id": i, "value": v}} for i, v in pairs]}


LEAGUES = {"users": [{"user": {"guid": GUID, "games": [{"game": {"leagues": [
    {"league": {"league_key": KEY, "league_id": "5848", "name": "Hooligans <b>",
                "season": "2026", "num_teams": 2, "scoring_type": "head"}}]}}]}}]}
SETTINGS = {"league": {"league_key": KEY, "name": "Hooligans", "season": "2026", "scoring_type": "head",
                       "start_week": "1", "current_week": "12", "end_week": "24", "settings": {
    "roster_positions": [{"roster_position": {"position": "C", "count": 2}}],
    "stat_categories": {"stats": [
        {"stat": {"stat_id": 1, "display_name": "G", "enabled": "1", "sort_order": "1"}},
        {"stat": {"stat_id": 23, "display_name": "GAA", "enabled": "1", "sort_order": "0", "position_type": "G"}},
        {"stat": {"stat_id": 22, "display_name": "GA", "enabled": "1", "sort_order": "0", "is_only_display_stat": "1"}},
    ]}}}}
ROSTERS = {"league": {"teams": [
    _team(1, "Rivals", roster={"players": [_player(9, "Other Guy", "BOS", "D", "D")]}),
    _team(2, "Kiwis", mine=True, roster={"players": [
        _player(1, "Connor McDavid", "EDM", "C", "C"),
        _player(2, "Day Today", "NYR", "LW,RW", "BN", status="DTD", status_full="Day-to-Day"),
        _player(3, "Hurt Man", "BUF", "G", "IR+", status="O", status_full="Out")]}),
]}}


def _board(week):
    return {"league": {"scoreboard": {"week": str(week), "matchups": [{"matchup": {
        "week_start": "2026-12-21", "week_end": "2026-12-27", "status": "midevent",
        "teams": [
            _team(1, "Rivals", team_points={"total": "1"}, team_stats=_stats((1, "7"), (23, "2.50"), (22, "-"))),
            _team(2, "Kiwis", mine=True, team_points={"total": "1"},
                  team_stats=_stats((1, "9"), (23, "2.50"), (22, "5")))],
        "stat_winners": [{"stat_winner": {"stat_id": "1", "winner_team_key": f"{KEY}.t.2"}},
                         {"stat_winner": {"stat_id": "23", "is_tied": 1}}]}}]}}}


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, payload, headers=()):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        CALLS.append(("POST", self.path))
        self._send(200, {"access_token": "live-access", "refresh_token": "live-refresh",
                         "token_type": "bearer", "expires_in": 3600, "xoauth_yahoo_guid": GUID})

    def do_GET(self):
        CALLS.append(("GET", self.path))
        if FAIL:
            return self._send(FAIL.pop(0), {"error": "forced"}, [("Retry-After", "0")])
        path = self.path.partition("?")[0]
        if path.endswith("/leagues"):
            content = LEAGUES
        elif path.endswith("/settings"):
            content = SETTINGS
        elif path.endswith("/teams/roster"):
            content = ROSTERS
        elif "/scoreboard" in path:
            content = _board(path.partition("week=")[2] or 12)
        else:
            return self._send(404, {})
        self._send(200, {"fantasy_content": content})


server = ThreadingHTTPServer(("127.0.0.1", STUB), Stub)
threading.Thread(target=server.serve_forever, daemon=True).start()

from app import app                              # noqa: E402
from db import execute, fetch_one                # noqa: E402

FAILURES = []


def check(label, condition, detail=""):
    print(f"  [{'PASS' if condition else 'FAIL'}] {label}"
          + (f"  -- {detail}" if detail and not condition else ""))
    if not condition:
        FAILURES.append(label)


def cleanup():
    execute("DELETE FROM users WHERE guid = :g", {"g": GUID})


def cached_rows():
    return fetch_one("SELECT count(*) AS n FROM yahoo_public_cache")["n"]


def connect(client):
    sent = client.post("/yahoo/connect")
    state = parse_qs(urlparse(sent.headers["Location"]).query)["state"][0]
    return client.get(f"/callback?code=GOOD&state={state}")


if "--serve" in sys.argv:
    # The consent screen is Yahoo's own, so sign straight in for looking around
    app.config["SESSION_COOKIE_SECURE"] = False

    @app.route("/__connect")
    def _signed_in():
        import yahoo_auth
        from flask import redirect, session
        yahoo_auth.save_user_credentials(GUID, {"access_token": "a", "refresh_token": "r", "expires_in": 3600})
        session["yahoo_live_guid"] = GUID
        return redirect("/yahoo/")

    app.run(port=5055, debug=False)
    sys.exit()

cleanup()
before = cached_rows()
try:
    client = app.test_client()

    print("\nconnecting")
    page = client.get("/yahoo/").get_data(as_text=True)
    check("the page offers to connect", "Connect Yahoo" in page)
    check("and credits Yahoo", "Fantasy data provided by Yahoo Fantasy" in page)
    check("the API needs a connection", client.get("/yahoo/api/leagues").status_code == 401)
    check("connecting is a POST", client.get("/yahoo/connect").status_code == 405)

    client.post("/yahoo/connect")
    client.get("/callback?code=GOOD&state=forged")
    check("a forged state is refused", "expired or was not started here" in client.get("/yahoo/").get_data(as_text=True))
    client.post("/yahoo/connect")
    with client.session_transaction() as s:
        state = s["oauth_state"]
    client.get(f"/callback?error=access_denied&state={state}")
    check("a declined consent is reported", "Yahoo declined the sign-in" in client.get("/yahoo/").get_data(as_text=True))
    check("neither stored a user", not fetch_one("SELECT 1 FROM users WHERE guid = :g", {"g": GUID}))

    back = connect(client)
    check("the callback returns to the Yahoo page", back.headers["Location"].endswith("/yahoo/"))
    check("connected", "league-select" in client.get("/yahoo/").get_data(as_text=True))
    check("the home page is not signed in by it", client.get("/api/session").get_json()["authenticated"] is False)

    print("\nreading")
    answer = client.get("/yahoo/api/leagues")
    check("leagues listed", [l["league_key"] for l in answer.get_json()["leagues"]] == [KEY])
    check("answers are not to be stored", answer.headers["Cache-Control"] == "no-store")

    league = client.get(f"/yahoo/api/league/{KEY}").get_json()
    mine = [t for t in league["teams"] if t["mine"]]
    check("your own team is marked", [t["name"] for t in mine] == ["Kiwis"])
    players = {p["name"]: p for p in mine[0]["players"]}
    check("a starter starts", players["Connor McDavid"]["starting"] and players["Connor McDavid"]["slot"] == "C")
    check("day-to-day is a doubt, not out", players["Day Today"]["status"] == "DTD" and not players["Day Today"]["out"])
    check("out is out", players["Hurt Man"]["out"] and not players["Hurt Man"]["starting"])
    check("display-only categories are marked",
          [c["displayOnly"] for c in league["settings"]["categories"]] == [False, False, True])
    check("asked for the flat JSON", all("format=json_f" in p for m, p in CALLS if f"/league/{KEY}" in p))

    board = client.get(f"/yahoo/api/league/{KEY}/scoreboard").get_json()
    match = board["matchups"][0]
    check("the answer is a success, whatever state the week is in",
          board["status"] == "success" and board["weekStatus"] == "midevent")
    check("the current week by default", board["week"] == 12)
    check("Yahoo's own verdicts, a tie as nobody", match["winners"] == {"1": f"{KEY}.t.2", "23": None})
    check("values as Yahoo writes them", match["teams"][0]["stats"] == {"1": "7", "23": "2.50", "22": "-"})
    check("another week", client.get(f"/yahoo/api/league/{KEY}/scoreboard?week=3").get_json()["week"] == 3)
    check("a bad week is a 400", client.get(f"/yahoo/api/league/{KEY}/scoreboard?week=0").status_code == 400)
    check("a bad league key is a 400", client.get("/yahoo/api/league/477.l.1;x=1").status_code == 400)

    print("\nrefusals")
    FAIL.append(403)
    refused = client.get("/yahoo/api/leagues")
    check("a 403 says the app is not approved", refused.status_code == 502
          and "not approved" in refused.get_json()["message"])
    check("and you stay connected for a retry", client.get("/yahoo/api/leagues").status_code == 200)
    FAIL.append(429)
    began = time.time()
    check("one rate limit is waited out", client.get("/yahoo/api/leagues").status_code == 200)
    check("honouring Retry-After", time.time() - began < 1)
    FAIL.extend([999, 999, 999])
    limited = client.get("/yahoo/api/leagues")
    check("a lasting one is explained", "limiting requests" in limited.get_json()["message"])
    check("without hammering", not FAIL)
    FAIL.append(401)
    check("a revoked token is refreshed once", client.get("/yahoo/api/leagues").status_code == 200)

    print("\nnothing kept")
    check("no fantasy data in the public cache", cached_rows() == before)
    with client.session_transaction() as s:
        check("none in the session", "leagues" not in s and "Hooligans" not in str(dict(s)))
    client.post("/yahoo/disconnect")
    row = fetch_one("SELECT access_token, refresh_token FROM users WHERE guid = :g", {"g": GUID})
    check("disconnecting drops the tokens", row["access_token"] is None and row["refresh_token"] is None)
    check("and the page", "Connect Yahoo" in client.get("/yahoo/").get_data(as_text=True))
finally:
    cleanup()
    server.shutdown()

print(f"\n{'FAILED: ' + ', '.join(FAILURES) if FAILURES else 'All checks passed.'}")
sys.exit(1 if FAILURES else 0)
