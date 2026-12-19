"""
The query shapes `api.nhle.com/stats/rest` still accepts.

**From 12/18/2026 the stats API answers only queries written the way
nhl.com's own stats pages write them.** Anything else is a 400 with a reason -
`Unsupported request (GAME_DATE)`, `(SEASON)`, `(SORT)`, `(CANONICAL_ORDER)` -
including queries that had worked all season, and for past seasons too. The
data behind it is unchanged. Worked out by replaying nhl.com's requests and
changing one thing at a time (12/19/2026):

- **The sort is compact JSON**: `[{"property":"playerId","direction":"ASC"}]`.
  `json.dumps`'s default `", "` and `": "` separators are refused.
- **Some sort is required**, and which tiebreakers are allowed depends on the
  query: a team's season (or home/road) report sorts on `teamId`, a team's
  date-range aggregate on `franchiseId` (`teamId` is refused there, and
  `franchiseId` refused for a season). Player reports take `playerId` and
  `gameId` either way.
- **A date range is `gameDate<="END 23:59:59" and gameDate>="START" and
  gameTypeId=2`**, in that order. `gameDate>="START" and gameDate<="END"`,
  or the end without its time, is refused.
- **A season is `gameTypeId=2 and seasonId<=S and seasonId>=S`**, a venue
  split going after the game type (`gameTypeId=2 and homeRoad="H" and ...`).
  `seasonId=S` is refused.
- Parameter order does not matter, and `factCayenneExp` is optional.

Every caller builds its query here, so the next change is made once.
Shift charts (`cayenneExp=gameId=N`) were unaffected.

Author - Jason Druckenmiller
Created - 12/19/2026
Updated - 12/19/2026
"""

import json


def sort(*properties, direction='ASC'):
    """The compact sort JSON the API accepts, ascending on each property."""
    return json.dumps([{'property': p, 'direction': direction} for p in properties],
                      separators=(',', ':'))


def date_range(start, end, game_type=2):
    """Games from `start` through `end` (ISO dates), inclusive."""
    return (f'gameDate<="{end} 23:59:59" and gameDate>="{start}" '
            f'and gameTypeId={game_type}')


def season(season_id, home_road=None, game_type=2):
    """One season, optionally home ('H') or road ('R') games only."""
    venue = f' and homeRoad="{home_road}"' if home_road else ''
    return (f'gameTypeId={game_type}{venue} '
            f'and seasonId<={season_id} and seasonId>={season_id}')
