"""
Who on a roster is spare this week, from which night, and what to do about it.

League Home's Week Insights tab - experimental, and separate from the Lineups
tab, which it does not touch. The Free Agents search answers "who should I
add?"; this answers the question a manager streaming the end of his roster
asks: *these two are interchangeable - which one goes, and on which night?*

**It compares whole weeks, never two players.** A plays Monday, Thursday and
Saturday, B plays Tuesday, Thursday and Saturday, and there is room for one of
them on Thursday and Saturday. A may be slightly the better of the two on
those nights and still be the one to drop: his Monday is over, so his spot can
play someone on Tuesday, where dropping B has to wait for Wednesday. So every
(drop, night) is paired with the best pickups for it, the whole week is
planned again with that move made - lineups, matchup weights, goalie minimum -
and the numbers compared are the weeks'. All of it runs on `week_planner`'s
own `_run` and `_metric`, so a gain here is the gain the Free Agents tab would
show for the same move.

**What it is measured in** is `week_planner._metric`: expected categories won
against this week's opponent, projected points in a points league, or lineup
value with no opponent set.

**Next week is a bonus, sized by the caller** (`next_weight`). A pickup who
stays is on the roster on Monday, so the week after is planned both ways too.
The opponent then is not known here, so it is played against the mirror of
your own roster as it stands: an even matchup, which keeps the answer in the
same unit (expected categories) as this week's. It is only a bonus because
the spot can be streamed again by then.

**The search narrows like `free_agents` does.** Under the current plan's
weights, a night's lineup value with and without each player gives every
(drop, pickup, night) approximately and cheaply; the best few pickups for each
(drop, night) are then planned exactly. Moves after the first are found the
same way with the first already made (a greedy chain), and a player picked up
earlier in the chain can be dropped later in it - which is what streaming is.

**Hand-set lineups are not used.** The question is what the roster could do,
and a night fixed by hand could never seat a pickup.

Not modelled, as elsewhere: waiver periods, a league's weekly add limit (the
caller caps the moves instead), and what a dropped player is worth past next
week - his season rank is on the page for that. That rank, and so who is
considered spare by default, is on the page's Stat Sourcing (the route's
`season`), like the week itself.

Author - Jason Druckenmiller
Created - 12/22/2026
Updated - 12/22/2026
"""

import daily_value as dv
import goalie_starts as gs
import week_planner as wp
from lineup_utils import optimal_lineup

# How many of the roster's lowest on the season are considered spare by
# default, and the most the page can ask about.
DEFAULT_DROPS = 4
MAX_DROPS = 8

# Free agents taken into the night-by-night pass: the best over the week and
# the next, and the best few of each night - a player with one game, on the
# one night there is room, is exactly who a weekly total would miss.
SCREEN_OVERALL = 30
SCREEN_PER_NIGHT = 6

# Pickups planned exactly for each (drop, night) of the first move, and
# (drop, night, pickup) combinations for each later one.
EXACT_PER_CELL = 2
EXACT_PER_STEP = 14

MAX_MOVES = 4

# A further move has to add at least this to be suggested: below it the
# projections cannot tell the two weeks apart, and a move costs an add.
MIN_STEP = {'expectedWins': 0.03, 'points': 0.5, 'value': 0.25}

# Next week's share of a plan's score unless the page says otherwise
NEXT_WEIGHT = 0.25


class Insights:
    """
    One roster's week, and what it becomes under any set of moves.

    `week` and `next_week` are `week_planner.Week`s (next_week None at the end
    of the season). The rest is as `week_planner.free_agents` takes it.
    `unavailable` are free agents not to suggest - hurt, by ESPN's report.
    `moves` are the ones already planned; they are part of the week everything
    else is compared with.
    """

    def __init__(self, week, roster, rostered, next_week=None, out=None, opponent=None,
                 opponent_out=None, banked=None, moves=None, goalie_stats=None,
                 goalie_minimum=None, season=None, unavailable=(), next_weight=NEXT_WEIGHT):
        self.week, self.next_week = week, next_week
        # Nights with NHL games: a move on an idle one is the next night's move
        self.dates = [d for d in week.dates if week.games_on.get(d)]
        self.roster = [str(i) for i in roster]
        self.out = {str(i) for i in (out or ())}
        self.moves = list(moves or ())
        self.rostered = {str(i) for i in (rostered or ())} | set(self.roster)
        self.rostered |= {str(m.get('add')) for m in self.moves}
        self.unavailable = {str(i) for i in unavailable}
        self.banked = wp._clean_banked(banked, week.categories)
        self.goalies = goalie_stats
        self.minimum = goalie_minimum
        self.season = season or {}
        self.next_weight = max(0.0, float(next_weight or 0.0)) if next_week else 0.0

        self.their_nights = week.nights(opponent or (), opponent_out or ())
        self.has_opponent = bool(week.resolve(opponent)[0])
        self._weeks, self._next = {}, {}

        self.hold = self.plan(())
        self.weights = self.hold['weights']
        self.metric = wp._baseline_payload(week, 0.0, self.has_opponent)['metric']
        self.baseline = wp._metric(week, self.hold, self.has_opponent)
        self.final = self.roster_after(())
        self.next_baseline = self._next_metric(self.final)
        self._scored = {}

    # --- Whole weeks ------------------------------------------------------

    def plan(self, extra):
        """The whole week planned again with `extra` moves made as well."""
        key = tuple((m['add'], m['drop'], m['date']) for m in extra)
        if key not in self._weeks:
            nights = self.week.nights(self.roster, self.out, self.moves + list(extra))
            self._weeks[key] = wp._run(self.week, nights, self.their_nights, self.banked,
                                       self.has_opponent, goalies=self.goalies,
                                       minimum=self.minimum)
        return self._weeks[key]

    def roster_after(self, extra):
        """The roster the week ends with."""
        last = self.week.dates[-1]
        return wp.roster_on(self.roster, self.moves + list(extra), last)

    def _next_metric(self, ids):
        """Next week with this roster, against the one you would have holding."""
        if self.next_week is None:
            return 0.0
        key = frozenset(ids)
        if key not in self._next:
            mirror = self.next_week.nights(self.final, self.out)
            run = wp._run(self.next_week, self.next_week.nights(ids, self.out), mirror, {},
                          self.has_opponent, minimum=self.minimum)
            self._next[key] = wp._metric(self.next_week, run, self.has_opponent)
        return self._next[key]

    def gains(self, extra):
        """(this week's gain, next week's, the two together) over holding."""
        this = wp._metric(self.week, self.plan(extra), self.has_opponent) - self.baseline
        after = self._next_metric(self.roster_after(extra)) - self.next_baseline
        return this, after, this + self.next_weight * after

    # --- One night's lineups, under the current plan's weights ------------

    def _score(self, week, player, night):
        """A light copy of his line that night for seating, or None if idle."""
        key = (id(week), str(player['playerId']), night)
        if key not in self._scored:
            row = week.row(player, night)
            self._scored[key] = None if row is None else {
                'playerId': str(row['playerId']),
                'eligiblePositions': row.get('eligiblePositions'),
                'value': dv.score(row.get('perGame') or {}, self.weights),
            }
        return self._scored[key]

    def _tonight(self, week, ids, night):
        rows = [self._score(week, week.by_id[i], night) for i in ids
                if i in week.by_id and i not in self.out]
        return [r for r in rows if r is not None]

    @staticmethod
    def _seated(players, slots):
        """({playerIds seated}, their value) for the night's best lineup."""
        lineup = optimal_lineup(players, slots)
        seated = [p for seats in lineup.values() for p in seats]
        return {p['playerId'] for p in seated}, sum(p['value'] for p in seated)

    # --- Who is spare -----------------------------------------------------

    def season_order(self):
        """Everyone who could be dropped, the lowest on the season first."""
        return wp._drop_candidates(self.week, self.final, self.out, self.moves,
                                   self.season, count=len(self.final))

    def drop_candidates(self, chosen=None):
        """
        Who could be dropped: the ones the page chose, or the roster's lowest
        on the season. Never a player marked out - often a stash, and dropping
        him frees no seat - nor one a planned move just added, by default.
        """
        if chosen:
            chosen = {str(i) for i in chosen}
            picked = [i for i in self.final if i in chosen and i in self.week.by_id
                      and i not in self.out]
            if picked:
                return picked[:MAX_DROPS]
        return wp._drop_candidates(self.week, self.final, self.out, self.moves,
                                   self.season, count=DEFAULT_DROPS)

    def spare(self, player_id):
        """
        One player's week: each night, whether he starts and who would start
        instead without him; what dropping him that night, with nobody picked
        up, would cost; and the first night he is no longer needed from.

        A night he is not needed is one he sits, one his team is idle, or one
        where a teammate already on the roster would take the seat.
        """
        week, nights = self.week, []
        player = week.by_id[player_id]
        for night in self.dates:
            roster = wp.roster_on(self.roster, self.moves, night)
            facing = week.facing.get(night, {}).get(gs.primary_team(player.get('teamAbbrevs')))
            entry = {'date': night, 'status': 'idle', 'cover': [], 'needed': False}
            if facing is not None and player_id in roster:
                tonight = self._tonight(week, roster, night)
                with_him, value = self._seated(tonight, week.slots)
                entry.update(opponent=facing, home=gs.primary_team(player.get('teamAbbrevs'))
                             in week.home_teams[night], status='sits')
                if player_id in with_him:
                    without, _value = self._seated(
                        [p for p in tonight if p['playerId'] != player_id], week.slots)
                    cover = sorted(without - with_him)
                    entry.update(status='starts', cover=cover, needed=not cover)
            # What the week loses if he goes this night and nobody comes
            loss = wp._metric(week, self.plan(({'add': None, 'drop': player_id, 'date': night},)),
                              self.has_opponent) - self.baseline
            entry['cost'] = round(-loss, wp.DISPLAY_PLACES)
            nights.append(entry)

        needed = [i for i, n in enumerate(nights) if n['needed']]
        first = needed[-1] + 1 if needed else 0
        return {'playerId': player_id, 'nights': nights,
                'spareFrom': nights[first]['date'] if first < len(nights) else None}

    def night_summary(self):
        """Per night: seats left empty, and who has a game and no seat."""
        result = []
        for night in self.dates:
            lineup = self.hold['mine'].get(night) or {}
            seated = {str(p['playerId']) for seats in lineup.values() for p in seats}
            roster = wp.roster_on(self.roster, self.moves, night)
            sits = [p['playerId'] for p in self._tonight(self.week, roster, night)
                    if p['playerId'] not in seated]
            empty = {slot: n - len(lineup.get(slot, [])) for slot, n in self.week.slots.items()
                     if n > len(lineup.get(slot, []))}
            result.append({'date': night, 'starts': len(seated), 'empty': empty, 'sits': sits})
        return result

    # --- Pickups ----------------------------------------------------------

    def pickups(self):
        """
        The free agents worth a night-by-night look (see SCREEN_OVERALL): on
        unadjusted value under the week's weights, start odds applied.
        """
        week, scored = self.week, []
        for player in week.valued:
            player_id = str(player['playerId'])
            if player_id in self.rostered or player_id in self.unavailable:
                continue
            value = dv.score(player.get('perGame') or {}, self.weights)
            if wp._is_goalie(player):
                value *= week.start_share(player)
            nights = [n for n in week.dates if week.games_for(player, [n])]
            after = self.next_week.games_for(player) if self.next_week else 0
            if nights and value > 0:
                scored.append((value, value * (len(nights) + self.next_weight * after),
                               nights, player_id))
        picked = [s[3] for s in sorted(scored, key=lambda s: -s[1])[:SCREEN_OVERALL]]
        scored.sort(key=lambda s: -s[0])
        for night in self.dates:
            picked += [s[3] for s in scored if night in s[2]][:SCREEN_PER_NIGHT]
        return list(dict.fromkeys(picked))

    def _approximate(self, base, drops, adds):
        """
        {(drop, date): [(value, add)] best first} - how much each pickup adds
        to the week's lineups from each night, under fixed weights, with next
        week's share. `base` are the chain's moves so far.
        """
        moves = self.moves + list(base)
        final = self.roster_after(base)
        added_on = {m['add']: m['date'] for m in moves}

        def nightly(week, night, roster, drop):
            """{add: change in the night's value}, dropping `drop`."""
            tonight = self._tonight(week, roster, night)
            before = self._seated(tonight, week.slots)[1]
            tonight = [p for p in tonight if p['playerId'] != drop]
            without = self._seated(tonight, week.slots)[1] - before
            change = {}
            for add in adds:
                row = self._score(week, week.by_id[add], night)
                change[add] = without if row is None else (
                    self._seated(tonight + [row], week.slots)[1] - before)
            return change

        cells = {}
        for drop in drops:
            after = dict.fromkeys(adds, 0.0)
            if self.next_week is not None and self.next_weight:
                for night in self.next_week.dates:
                    for add, change in nightly(self.next_week, night, final, drop).items():
                        after[add] += change
            running = dict.fromkeys(adds, 0.0)
            for night in reversed(self.dates):
                roster = wp.roster_on(self.roster, moves, night)
                if drop not in roster or night <= added_on.get(drop, ''):
                    break
                for add, change in nightly(self.week, night, roster, drop).items():
                    running[add] += change
                cells[(drop, night)] = sorted(
                    ((running[a] + self.next_weight * after[a], a) for a in adds
                     if self.week.games_for(self.week.by_id[a],
                                            [d for d in self.dates if d >= night])),
                    reverse=True)
        return cells

    def grid(self, drops, adds):
        """{drop: {date: plan or None}} - the best move for every drop and night."""
        cells = self._approximate((), drops, adds)
        result = {}
        for drop in drops:
            result[drop] = {}
            for night in self.dates:
                options = [({'add': add, 'drop': drop, 'date': night},)
                           for _value, add in cells.get((drop, night), [])[:EXACT_PER_CELL]]
                result[drop][night] = max(options, key=lambda m: self.gains(m)[2], default=None)
        return result

    def chain(self, first, drops, adds, limit):
        """
        [moves after 1, after 2, ...]: the best first move, then the best one
        to add to it, up to `limit`, stopping when another would not be worth
        an add (MIN_STEP).
        """
        steps, moves = [], ()
        least = MIN_STEP[self.metric]
        if first is None or self.gains(first)[2] < least:
            return steps
        steps.append(first)
        moves = first
        while len(moves) < limit:
            used = {m['add'] for m in moves} | {m['drop'] for m in moves}
            gone = {m['drop'] for m in moves}
            can_drop = [d for d in drops if d not in gone]
            can_drop += [m['add'] for m in moves if m['add'] not in gone]
            can_add = [a for a in adds if a not in used]
            options = [(value, {'add': add, 'drop': drop, 'date': night})
                       for (drop, night), found in self._approximate(moves, can_drop, can_add).items()
                       for value, add in found[:EXACT_PER_CELL]]
            options.sort(key=lambda o: -o[0])
            trials = [moves + (move,) for _value, move in options[:EXACT_PER_STEP]]
            best = max(trials, key=lambda m: self.gains(m)[2], default=None)
            if best is None or self.gains(best)[2] - self.gains(moves)[2] < least:
                break
            moves = best
            steps.append(moves)
        return steps

    def best_pair(self, add, drops):
        """The best (drop, night) for one free agent, planned exactly."""
        cells = self._approximate((), drops, [add])
        options = sorted(((found[0][0], {'add': add, 'drop': drop, 'date': night})
                          for (drop, night), found in cells.items() if found),
                         key=lambda o: -o[0])[:3]
        return max((((move,)) for _value, move in options),
                   key=lambda m: self.gains(m)[2], default=None)

    # --- For the page -----------------------------------------------------

    def describe(self, extra):
        """
        A plan for the page: its moves in date order, what it gains, each
        category's projection and odds, and the nights it changes who starts.
        """
        this, after, total = self.gains(extra)
        run, places = self.plan(extra), wp.DISPLAY_PLACES
        nights = []
        for night in self.dates:
            held, planned = (self._starters(r, night) for r in (self.hold, run))
            if held != planned:
                nights.append({'date': night, 'in': sorted(planned - held),
                               'out': sorted(held - planned)})
        return {
            'moves': sorted(extra, key=lambda m: m['date']),
            'gain': round(this, places),
            'nextGain': round(after, places) if self.next_week else None,
            'total': round(total, places),
            'nights': nights,
            'categories': self.categories(run),
        }

    @staticmethod
    def _starters(run, night):
        return {str(p['playerId']) for seats in (run['mine'].get(night) or {}).values()
                for p in seats}

    def categories(self, run):
        """[{category, mine, theirs, odds}] at the week's end, the score so far
        included. Without an opponent, only what is still to come of yours."""
        if run['matchup']:
            return [{'category': row['category'], 'mine': row.get('mine'),
                     'theirs': row.get('theirs'), 'odds': row.get('winProbability')}
                    for row in run['matchup']['categories']]
        return [{'category': c, 'mine': round(v, wp.DISPLAY_PLACES), 'theirs': None, 'odds': None}
                for c, v in run['totals'].items()]

    def player(self, player_id):
        """What the page shows of anyone a plan names."""
        row = self.week.by_id[player_id]
        team = gs.primary_team(row.get('teamAbbrevs'))

        def games(week):
            return [{'date': d, 'opponent': week.facing[d][team], 'home': team in week.home_teams[d]}
                    for d in week.dates if team in week.facing.get(d, {})] if week else []
        return {**wp._public(row), 'games': games(self.week), 'nextWeek': games(self.next_week),
                'seasonRank': (self.season.get(player_id) or {}).get('rank')}


def insights(state, droppable=None, max_moves=2):
    """
    The Week Insights tab's answer, from an `Insights`.

    `spare` is each candidate's week; `grid` the best pickup for every (drop,
    night); `steps` the suggested week, one more move at a time; `hold` the
    week with nothing changed. Everyone named is in `players`.
    """
    drops = state.drop_candidates(droppable)
    adds = state.pickups()
    grid = state.grid(drops, adds)
    plans = [m for row in grid.values() for m in row.values() if m]
    first = max(plans, key=lambda m: state.gains(m)[2], default=None)
    steps = state.chain(first, drops, adds, max(1, min(MAX_MOVES, int(max_moves or 1))))

    result = {
        'metric': state.metric,
        'baseline': round(state.baseline, wp.DISPLAY_PLACES),
        'dates': state.dates,
        'nextStart': state.next_week.dates[0] if state.next_week else None,
        'nextWeight': state.next_weight,
        'hasOpponent': state.has_opponent,
        'minStep': MIN_STEP[state.metric],
        'droppable': drops,
        'order': state.season_order(),
        'nights': state.night_summary(),
        'spare': [state.spare(i) for i in drops],
        'grid': [{'playerId': drop,
                  'cells': [state.describe(m) if m else None for m in grid[drop].values()]}
                 for drop in drops],
        'hold': state.describe(()),
        'steps': [state.describe(m) for m in steps],
    }
    return result | {'players': _players(state, result, state.final)}


def trending(state, signals, droppable=None, limit=12):
    """
    The free agents other managers and their own games point to, and what
    each would do for this week. `signals` is {playerId: {'score', ...}} from
    the route; the highest `limit` with a game this week are planned exactly,
    each with his best drop and night, and come back best for the week first.

    The signals choose who is looked at. They never touch a projection: form
    carries next to nothing a projection does not already (see CLAUDE.md).
    """
    drops = state.drop_candidates(droppable)
    ranked = sorted((i for i in signals if i in state.week.by_id
                     and i not in state.rostered and i not in state.unavailable
                     and state.week.games_for(state.week.by_id[i])),
                    key=lambda i: -signals[i]['score'])[:limit]
    rows = []
    for player_id in ranked:
        move = state.best_pair(player_id, drops)
        rows.append({'playerId': player_id, 'signals': signals[player_id],
                     'starts': [n for n in state.dates if move and n >= move[0]['date']
                                and player_id in state._starters(state.plan(move), n)],
                     'plan': state.describe(move) if move else None})
    rows.sort(key=lambda r: -(r['plan']['total'] if r['plan'] else float('-inf')))
    result = {'metric': state.metric, 'dates': state.dates, 'rows': rows}
    return result | {'players': _players(state, result, ranked)}


def _players(state, result, extra):
    """{playerId: line} for everyone named anywhere in an answer."""
    ids = set(extra)

    def walk(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in ('add', 'drop', 'playerId') and item is not None:
                    ids.add(str(item))
                elif key in ('in', 'out', 'sits', 'cover', 'droppable'):
                    ids.update(str(i) for i in item)
                else:
                    walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
    walk(result)
    return {i: state.player(i) for i in ids if i in state.week.by_id}
