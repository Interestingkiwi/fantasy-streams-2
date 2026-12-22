"""
Who managers across Yahoo are picking up this week.

Yahoo's public player list - `pub-api-ro`, the anonymous read-only API its own
signed-out pages use and the ADP and public-league scrapes already read -
gives every player's percentage of leagues rostered and how much that moved in
the last week. League Home's Week Insights uses the risers as a signal of who
is worth a look: a call-up, a new role, a starter hurt in front of a backup
shows up there before it shows in anyone's stats.

**Asked for fresh and never stored.** Three requests side by side, under a
second, cover the 900 best-ranked players; anyone past that is on nobody's
mind. A failed read costs this signal and nothing else - the route says so and
goes on with each player's own form.

Yahoo keys players by its own ids, so names are settled with Yahoo's team and
position by `yahoo_rosters.match`, as every other Yahoo name here is.

Author - Jason Druckenmiller
Created - 12/22/2026
Updated - 12/22/2026
"""

import logging
from concurrent.futures import ThreadPoolExecutor

import requests

import yahoo_rosters

log = logging.getLogger(__name__)

URL = ("https://pub-api-ro.fantasysports.yahoo.com/fantasy/v2/league/nhl.l.public/"
       "players;sort=AR;start={start};count={count};out=percent_owned?format=json_f")
PAGE_SIZE = 300
PAGES = 3
TIMEOUT_SECONDS = 8


class OwnershipError(Exception):
    """Yahoo's player list could not be read."""


def fetch(session=None):
    """[{yahooId, name, team, positions, owned, change}] for Yahoo's top players."""
    get = (session or requests).get

    def page(number):
        try:
            response = get(URL.format(start=number * PAGE_SIZE, count=PAGE_SIZE),
                           headers=yahoo_rosters.HEADERS, timeout=TIMEOUT_SECONDS)
            response.raise_for_status()
            return response.json()['fantasy_content']['league'].get('players') or []
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            raise OwnershipError(f"Yahoo's player list could not be read: {exc}") from exc

    with ThreadPoolExecutor(PAGES) as pool:
        pages = list(pool.map(page, range(PAGES)))
    return parse([entry for entries in pages for entry in entries])


def parse(entries):
    """Yahoo's player entries as flat rows, each player once."""
    rows = {}
    for entry in entries:
        player = entry.get('player') or {}
        name = (player.get('name') or {}).get('full')
        if not name:
            continue
        team = str(player.get('editorial_team_abbr') or '').upper()
        # Yahoo leaves the percentage out for a player nobody owns
        owned = player.get('percent_owned') or {}
        rows[str(player.get('player_id'))] = {
            'yahooId': str(player.get('player_id')),
            'name': name,
            'team': yahoo_rosters.TEAM_FIXES.get(team, team),
            'positions': [p for p in str(player.get('display_position') or '').split(',') if p],
            'owned': _whole(owned.get('value')),
            'change': _whole(owned.get('delta')),
        }
    return list(rows.values())


def by_player(rows, pool, aliases=None):
    """{playerId: {owned, change}} for everyone who can be matched to `pool`."""
    details = {r['yahooId']: r for r in rows}
    matched = yahoo_rosters.match(
        {'teams': [{'players': [{'yahooId': r['yahooId'], 'name': r['name']} for r in rows]}]},
        pool, aliases, lookup=lambda ids: {i: details[i] for i in ids})
    return {str(p['playerId']): {k: details[p['yahooId']][k] for k in ('owned', 'change')}
            for p in matched['teams'][0]['players'] if p['playerId'] is not None}


def _whole(value):
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0
