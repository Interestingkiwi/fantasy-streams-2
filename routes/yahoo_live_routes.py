"""
Routes for the Yahoo page: a signed-in user's own leagues, live from Yahoo.

    GET  /yahoo/                 the page, connected or not
    POST /yahoo/connect          off to Yahoo's consent screen
    POST /yahoo/disconnect       forget the tokens
    GET  /yahoo/api/leagues
    GET  /yahoo/api/league/<key>             settings and rosters
    GET  /yahoo/api/league/<key>/scoreboard  ?week=N, or the current week

Built beside Standalone mode rather than into it: nothing here reads or writes
League Home's leagues, its localStorage keys or its accounts, so League Home
works the same whether Yahoo is connected, refusing or down.

The sign-in is `yahoo_auth`'s, kept under its own session key so connecting
here does not sign the home page in. Tokens are stored in `users` like any
other sign-in. Yahoo's fantasy data is not stored anywhere (see `yahoo_live`),
and every answer is marked `no-store` so the browser keeps none either.

Author - Jason Druckenmiller
Created - 12/22/2026
Updated - 12/22/2026
"""

import hmac
import logging

from flask import Blueprint, current_app, jsonify, redirect, render_template, request, session, url_for

import yahoo_auth
import yahoo_live
from yahoo_auth import SESSION_FLOW, SESSION_STATE, YahooAuthError

log = logging.getLogger(__name__)

yahoo_live_bp = Blueprint('yahoo_live', __name__, url_prefix='/yahoo')

SESSION_LIVE_GUID = 'yahoo_live_guid'
SESSION_LIVE_ERROR = 'yahoo_live_error'
LIVE_FLOW = 'live'

NOT_APPROVED = (
    "Yahoo signed you in but refused the fantasy data. This is what it does when the app "
    "is not approved yet: the keys must come from a new Yahoo app "
    "with the Fantasy Sports permission, and its Client ID must have been sent "
    "to Yahoo. If that is done, Yahoo may still be switching it on."
)


@yahoo_live_bp.after_request
def _no_store(response):
    response.headers['Cache-Control'] = 'no-store'
    return response


def _explain(exc):
    """What to tell the user about a failed Yahoo call."""
    if exc.status == 403:
        return NOT_APPROVED
    if exc.status == 401:
        return "Yahoo no longer accepts this sign-in. Disconnect, then connect again."
    if exc.status in yahoo_auth.RATE_LIMITED:
        return "Yahoo is limiting requests right now. Try again in a few minutes."
    return str(exc)


def _error(message, status, **extra):
    return jsonify({"status": "error", "message": message, **extra}), status


@yahoo_live_bp.route('/')
def page():
    return render_template(
        'pages/yahoo-live.html',
        configured=yahoo_auth.is_configured(),
        connected=bool(session.get(SESSION_LIVE_GUID)),
        connect_error=session.pop(SESSION_LIVE_ERROR, None),
    )


@yahoo_live_bp.route('/connect', methods=['POST'])
def connect():
    if not yahoo_auth.is_configured():
        session[SESSION_LIVE_ERROR] = "This server has no Yahoo keys yet."
        return redirect(url_for('yahoo_live.page'))
    auth_url, state = yahoo_auth.build_authorization_url()
    session.permanent = True
    session[SESSION_STATE] = state
    session[SESSION_FLOW] = LIVE_FLOW
    return redirect(auth_url)


def finish_connect():
    """
    /callback for a sign-in this page started. The tokens are stored as soon as
    Yahoo issues them; whether the fantasy data is allowed shows when the page
    asks for the leagues, so a refusal there does not mean signing in again.
    """
    session.pop(SESSION_FLOW, None)
    expected = session.pop(SESSION_STATE, None)
    try:
        if not expected or not hmac.compare_digest(
                expected.encode(), request.args.get('state', '').encode()):
            raise YahooAuthError("The sign-in expired or was not started here. Please try again.")
        if request.args.get('error'):
            reason = request.args.get('error_description') or request.args['error']
            raise YahooAuthError(f"Yahoo declined the sign-in: {reason}")
        if not request.args.get('code'):
            raise YahooAuthError("Yahoo did not return an authorization code.")
        token = yahoo_auth.exchange_code_for_token(request.args['code'])
        guid = yahoo_auth.resolve_guid(token)
        yahoo_auth.save_user_credentials(guid, token)
        yahoo_auth.record_terms_acceptance(guid, current_app.config["TOS_VERSION"])
        session[SESSION_LIVE_GUID] = guid
    except YahooAuthError as exc:
        log.warning("Connecting to Yahoo failed: %s", exc)
        session[SESSION_LIVE_ERROR] = _explain(exc)
    except Exception:                             # noqa: BLE001 - shown on the page
        log.exception("Unexpected failure connecting to Yahoo.")
        session[SESSION_LIVE_ERROR] = "Something went wrong finishing the sign-in. Please try again."
    return redirect(url_for('yahoo_live.page'))


@yahoo_live_bp.route('/disconnect', methods=['POST'])
def disconnect():
    guid = session.pop(SESSION_LIVE_GUID, None)
    if guid:
        yahoo_auth.forget_tokens(guid)
    return redirect(url_for('yahoo_live.page'))


def _answer(read):
    """`read(guid)` as the repo's JSON shape, with Yahoo's refusals explained."""
    guid = session.get(SESSION_LIVE_GUID)
    if not guid:
        return _error("Not connected to Yahoo.", 401)
    try:
        return jsonify({**read(guid), "status": "success"})
    except YahooAuthError as exc:
        log.warning("Yahoo read failed: %s", exc)
        return _error(_explain(exc), 502, yahooStatus=exc.status)
    except Exception as exc:                      # noqa: BLE001 - the repo's 500 shape
        log.exception("Reading Yahoo failed.")
        return _error(str(exc), 500)


@yahoo_live_bp.route('/api/leagues')
def api_leagues():
    return _answer(lambda guid: {"leagues": yahoo_live.leagues(guid)})


@yahoo_live_bp.route('/api/league/<key>')
def api_league(key):
    if not yahoo_live.LEAGUE_KEY.match(key):
        return _error("That is not a Yahoo league key.", 400)
    return _answer(lambda guid: yahoo_live.league(guid, key))


@yahoo_live_bp.route('/api/league/<key>/scoreboard')
def api_scoreboard(key):
    week = request.args.get('week')
    if not yahoo_live.LEAGUE_KEY.match(key):
        return _error("That is not a Yahoo league key.", 400)
    if week is not None and not (week.isascii() and week.isdigit() and 1 <= int(week) <= 60):
        return _error("That is not a week number.", 400)
    return _answer(lambda guid: yahoo_live.scoreboard(guid, key, week))
