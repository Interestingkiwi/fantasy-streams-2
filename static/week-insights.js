/*
 * League Home's Week Insights tab (experimental).
 *
 * Who on the roster is spare this week, from which night, and which drop on
 * which night does the most for the week - from /standalone/api/insights
 * (week_insights.py) - then the free agents trending up and what each would
 * do. It reads the league the page already holds and changes nothing on the
 * other tabs; the one thing it writes to the league is a planned move, when
 * asked to, in the same list the Free Agents tab uses.
 *
 * Kept out of standalone.html because it is an experiment: this file, the
 * tab's markup and one init call are all there is of it on the page.
 *
 * Author - Jason Druckenmiller
 * Created - 12/22/2026
 * Updated - 12/22/2026
 */
window.WeekInsights = (() => {
    const STORE = 'fs_weekInsights';     // this tab's own settings, per device
    const MAX_DROPS = 8;                 // as week_insights.MAX_DROPS
    const $ = id => document.getElementById(id);

    let page = null;         // what standalone.html hands over (see init)
    let data = null;         // the last answer
    let trends = null;
    let shown = '';          // the request the answer is for
    let request = 0;
    let picked = null;       // the grid cell opened: {row, cell}
    let timer = null;

    const settings = (() => {
        const fresh = { moves: 2, next: 0.25, drops: [] };
        try {
            return { ...fresh, ...JSON.parse(localStorage.getItem(STORE) || '{}') };
        } catch (error) {
            return fresh;
        }
    })();

    function saveSettings() {
        try {
            localStorage.setItem(STORE, JSON.stringify(settings));
        } catch (error) { /* a full browser store costs only these choices */ }
    }

    const visible = () => !$('tab-insights').classList.contains('hidden');
    const esc = s => page.esc(s);
    const day = iso => page.fmt(iso, { weekday: 'short' });
    const longDay = iso => page.fmt(iso, { weekday: 'long' });
    const dated = iso => `${day(iso)} ${Number(iso.slice(8))}`;

    // Trending names come with their own answer
    const player = id => data?.players?.[id] || trends?.players?.[id] || {};
    const name = id => page.playerLink(id, esc(player(id).fullName || `Player ${id}`));
    const plain = id => esc(player(id).fullName || `Player ${id}`);
    const surname = id => esc(String(player(id).fullName || id).split(' ').slice(1).join(' ') || player(id).fullName);
    const listed = ids => ids.map(plain).join(', ');

    const UNITS = { expectedWins: ['cats', 2], points: ['pts', 1], value: ['value', 1] };
    function gain(value, unit = true) {
        const [label, places] = UNITS[data?.metric] || UNITS.value;
        const n = Number(value) || 0;
        const text = Math.abs(n).toFixed(places);
        const sign = Number(text) === 0 ? '±' : n > 0 ? '+' : '−';
        return `${sign}${text}${unit ? ` ${label}` : ''}`;
    }
    const amount = value => gain(Math.abs(value)).replace(/^[+±]/, '');
    const tone = n => (n >= (data?.minStep ?? 0.03) ? 'text-emerald-400' : n < 0 ? 'text-red-400' : 'text-gray-400');

    const rank = id => (player(id).seasonRank ? `season #${esc(player(id).seasonRank)}` : 'unranked');
    const where = id => `${esc(player(id).eligiblePositions || '')} · ${esc(player(id).teamAbbrevs || '')}`;

    // His games next week, the opening night picked out: a pickup who stays
    // is already on the roster for it
    function nextGames(id) {
        const games = player(id).nextWeek || [];
        if (!games.length) return '<span class="text-gray-600">&mdash;</span>';
        return games.map(g => (g.date === data.nextStart
            ? `<span class="text-emerald-400 font-semibold" title="Plays the first night of next week">${esc(day(g.date))}</span>`
            : esc(day(g.date)))).join(', ');
    }

    // --- Requests ---------------------------------------------------------
    const SOURCES = { projected: 'preseason projections', combined: 'Combined stats', todate: 'season-to-date stats' };

    function body() {
        const base = page.planBody();
        if (!base) return null;
        // The tab plans what the roster could do, so nights set by hand are left out
        delete base.lineups;
        const mine = new Set(base.roster.map(String));
        return {
            ...base,
            rostered: page.rostered(),
            today: page.today(),
            max_moves: settings.moves,
            next_weight: settings.next,
            droppable: settings.drops.filter(id => mine.has(String(id))),
        };
    }

    async function post(url, payload) {
        const response = await fetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        const answer = await response.json();
        if (!response.ok) throw new Error(answer.message || 'Week insights failed.');
        return answer;
    }

    function message(text) {
        ['insights-plan', 'insights-spare', 'insights-grid', 'insights-detail', 'insights-trending'].forEach(id => { $(id).innerHTML = ''; });
        $('insights-plan').innerHTML = `<p class="text-gray-400 text-sm p-4">${esc(text)}</p>`;
        data = trends = null;
    }

    async function load() {
        const payload = body();
        if (!payload) {
            shown = '';
            request += 1;
            message('Add your players, choose categories and set starting slots on the League tab first.');
            return;
        }
        const key = JSON.stringify(payload);
        if (key === shown) return;
        shown = key;
        const id = ++request;
        $('insights-status').textContent = 'Working out the week…';
        try {
            const answer = await post('/standalone/api/insights', payload);
            if (id !== request) return;
            data = answer;
            trends = null;
            picked = null;
            render();
            $('insights-status').textContent = '';
        } catch (error) {
            if (id !== request) return;
            shown = '';
            $('insights-status').textContent = '';
            message(error.message);
            return;
        }
        // Second, so that a slow answer from Yahoo never holds up the plan
        $('insights-trending').innerHTML = '<p class="text-gray-400 text-sm p-4">Checking who is trending…</p>';
        try {
            const answer = await post('/standalone/api/insights/trending', payload);
            if (id !== request) return;
            trends = answer;
            renderTrending();
        } catch (error) {
            if (id === request) $('insights-trending').innerHTML = `<p class="text-gray-400 text-sm p-4">${esc(error.message)}</p>`;
        }
    }

    // Anything the plan depends on changed: work it out again if the tab is
    // open, otherwise when it is next opened
    function changed() {
        if (!page || !visible()) return;
        clearTimeout(timer);
        timer = setTimeout(load, 250);
    }

    // --- The suggested week -----------------------------------------------
    function moveLine(move, extra = '') {
        return `
            <div class="flex-1 min-w-[14rem]">
                <div class="text-sm font-semibold text-white">${esc(longDay(move.date))} ${esc(page.fmt(move.date, { month: 'short', day: 'numeric' }))}</div>
                <div class="text-sm"><span class="text-red-400 font-semibold">Drop</span> ${name(move.drop)} <span class="text-xs text-gray-500">${where(move.drop)} · ${rank(move.drop)}</span></div>
                <div class="text-sm"><span class="text-emerald-400 font-semibold">Add</span> ${name(move.add)} <span class="text-xs text-gray-500">${where(move.add)} · ${rank(move.add)}</span></div>
                <div class="text-xs text-gray-400 mt-0.5">Next week he plays ${nextGames(move.add)}</div>
                ${extra}
            </div>`;
    }

    // Each player's best cell, best first
    function rowBests() {
        return data.grid.map((row, index) => {
            const cells = row.cells.map((cell, at) => ({ cell, at })).filter(c => c.cell);
            cells.sort((a, b) => b.cell.total - a.cell.total || a.at - b.at);
            return { index, playerId: row.playerId, at: cells[0]?.at, best: cells[0]?.cell };
        }).filter(r => r.best).sort((a, b) => b.best.total - a.best.total);
    }

    // The two likeliest drops against each other, week against week
    function verdict() {
        const [first, second] = rowBests();
        if (!first || !second || first.best.total < data.minStep) return '';
        const a = first.best.moves[0];
        const b = second.best.moves[0];
        const gap = first.best.total - second.best.total;
        const small = gap < data.minStep;
        return `<p class="text-sm text-gray-300">
            <span class="text-white font-semibold">For one move: drop ${plain(a.drop)} on ${esc(longDay(a.date))}</span> for ${plain(a.add)} (${esc(gain(first.best.total))}).
            Keeping him and dropping ${plain(b.drop)} on ${esc(longDay(b.date))} for ${plain(b.add)} instead comes to ${esc(gain(second.best.total))},
            ${small ? 'too close to separate, so keep whichever you rate higher.' : `${esc(amount(gap))} less.`}</p>`;
    }

    function renderPlan() {
        const steps = data.steps;
        if (!steps.length) {
            $('insights-plan').innerHTML = `<p class="text-gray-300 text-sm p-3 sm:p-4">No move is worth making with the players below as the drops: the best adds less than ${esc(amount(data.minStep))}.</p>`;
            return;
        }
        const last = steps[steps.length - 1];
        // What each move added, in the order they were found, shown by night
        const seen = new Set();
        const moves = steps.map((step, index) => {
            const move = step.moves.find(m => !seen.has(`${m.add}|${m.date}`));
            seen.add(`${move.add}|${move.date}`);
            return { move, added: step.total - (index ? steps[index - 1].total : 0) };
        }).sort((a, b) => a.move.date.localeCompare(b.move.date));
        $('insights-plan').innerHTML = `
            <div class="p-3 sm:p-4 flex flex-col gap-3">
                ${verdict()}
                <ul class="divide-y divide-gray-700 border-t border-gray-700">
                    ${moves.map(({ move, added }) => `
                        <li class="py-3 flex flex-wrap items-center gap-3">
                            ${moveLine(move)}
                            <span class="font-semibold whitespace-nowrap ${tone(added)}">${esc(gain(added))}</span>
                        </li>`).join('')}
                </ul>
                <div class="flex flex-wrap items-center gap-x-4 gap-y-2">
                    <span class="text-sm text-gray-300">${steps.length > 2 ? `All ${steps.length} moves` : steps.length > 1 ? 'Both moves' : 'In all'}:
                        <span class="font-semibold ${tone(last.gain)}">${esc(gain(last.gain))}</span> this week${last.nextGain != null
                            ? `, <span class="${tone(last.nextGain)}">${esc(gain(last.nextGain))}</span> next week if you keep them` : ''}.</span>
                    <button type="button" id="insights-use" class="btn-primary rounded-md text-sm font-medium px-3 py-2">Plan ${steps.length > 1 ? 'these moves' : 'this move'}</button>
                </div>
                ${changesHtml(last)}
            </div>`;
        $('insights-use').addEventListener('click', () => page.addMoves(last.moves));
    }

    // --- Who is spare -----------------------------------------------------
    const CELL = 'px-3 py-2 whitespace-nowrap';
    function spareCell(night) {
        const versus = night.opponent ? `<span class="text-xs text-gray-500">${night.home ? '' : '@'}${esc(night.opponent)}</span>` : '';
        if (night.status === 'idle') return `<td class="${CELL} text-gray-600">&mdash;</td>`;
        if (night.status === 'sits') return `<td class="${CELL}"><span class="text-gray-400">Sits</span> ${versus}</td>`;
        if (night.cover.length) {
            return `<td class="${CELL}"><span class="text-amber-300">Covered</span> ${versus}<div class="text-xs text-gray-400">by ${night.cover.map(surname).join(', ')}</div></td>`;
        }
        return `<td class="${CELL}"><span class="text-emerald-400 font-semibold">Needed</span> ${versus}</td>`;
    }

    function renderSpare() {
        const head = data.nights.map(n => `<th class="${CELL} font-medium">${esc(dated(n.date))}</th>`).join('');
        const empty = n => Object.entries(n.empty).filter(([, count]) => count > 0);
        $('insights-spare').innerHTML = `
            <table class="data-table w-full text-left text-sm">
                <thead class="bg-gray-900 text-gray-400 uppercase text-xs">
                    <tr><th class="col-sticky px-3 py-2 font-medium">Player</th>${head}<th class="${CELL} font-medium">Spare from</th><th class="${CELL} font-medium">Next wk</th></tr>
                </thead>
                <tbody class="divide-y divide-gray-700">
                    ${data.spare.map(row => `
                        <tr>
                            <td class="col-sticky px-3 py-2 whitespace-nowrap"><div class="text-white font-medium">${name(row.playerId)}</div>
                                <div class="text-xs text-gray-500">${where(row.playerId)} · ${rank(row.playerId)}</div></td>
                            ${row.nights.map(spareCell).join('')}
                            <td class="${CELL} ${row.spareFrom ? 'text-white font-semibold' : 'text-gray-500'}">${row.spareFrom ? esc(dated(row.spareFrom)) : 'Needed all week'}</td>
                            <td class="${CELL} text-gray-400">${nextGames(row.playerId)}</td>
                        </tr>`).join('')}
                    <tr>
                        <td class="col-sticky px-3 py-2 text-gray-400">Open seats</td>
                        ${data.nights.map(n => `<td class="${CELL} text-xs text-gray-300">${empty(n).map(([slot, count]) => `${count} ${esc(slot)}`).join(', ') || '<span class="text-gray-600">Full</span>'}</td>`).join('')}
                        <td></td><td></td>
                    </tr>
                    <tr>
                        <td class="col-sticky px-3 py-2 text-gray-400">No seat for</td>
                        ${data.nights.map(n => `<td class="${CELL} text-xs text-gray-300">${n.sits.map(surname).join('<br>') || '<span class="text-gray-600">&mdash;</span>'}</td>`).join('')}
                        <td></td><td></td>
                    </tr>
                </tbody>
            </table>`;
    }

    // --- Every drop on every night ----------------------------------------
    function renderGrid() {
        const top = rowBests()[0];
        $('insights-grid').innerHTML = `
            <table class="data-table w-full text-left text-sm">
                <thead class="bg-gray-900 text-gray-400 uppercase text-xs">
                    <tr><th class="col-sticky px-3 py-2 font-medium">Drop</th>${data.dates.map(d => `<th class="${CELL} font-medium">${esc(dated(d))}</th>`).join('')}</tr>
                </thead>
                <tbody class="divide-y divide-gray-700">
                    ${data.grid.map((row, r) => `
                        <tr>
                            <td class="col-sticky px-3 py-2 text-white font-medium whitespace-nowrap">${name(row.playerId)}</td>
                            ${row.cells.map((cell, c) => {
                                if (!cell) return `<td class="${CELL} text-gray-600">&mdash;</td>`;
                                const open = picked && picked.row === r && picked.cell === c;
                                const best = top && top.index === r && top.at === c && cell.total >= data.minStep;
                                return `<td class="p-1"><button type="button" class="insight-cell" data-row="${r}" data-cell="${c}" aria-pressed="${open}">
                                    <span class="font-semibold ${tone(cell.total)}">${esc(gain(cell.total, false))}</span>${best ? ' <span class="text-[10px] font-semibold uppercase px-1 rounded bg-emerald-700 text-white">Best</span>' : ''}
                                    <span class="block text-xs text-gray-400">${surname(cell.moves[0].add)}</span></button></td>`;
                            }).join('')}
                        </tr>`).join('')}
                </tbody>
            </table>`;
    }

    function changesHtml(plan) {
        const nights = plan.nights.length
            ? `<ul class="text-sm text-gray-300 flex flex-col gap-1">${plan.nights.map(n => `
                <li><span class="text-gray-400 inline-block w-16">${esc(dated(n.date))}</span>
                    ${[n.in.length ? `<span class="text-emerald-400">${listed(n.in)}</span> ${n.in.length > 1 ? 'start' : 'starts'}` : '',
                       n.out.length ? `<span class="text-red-400">${listed(n.out)}</span> ${n.out.length > 1 ? 'do' : 'does'} not` : ''].filter(Boolean).join(', ')}</li>`).join('')}</ul>`
            : '<p class="text-sm text-gray-400">Nobody different starts this week.</p>';
        return `
            <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <div><h4 class="text-xs text-gray-400 uppercase mb-2">Who starts, against no moves</h4>${nights}</div>
                <div><h4 class="text-xs text-gray-400 uppercase mb-2">${data.hasOpponent ? 'Your week against your opponent' : 'Your week'}</h4>${categoriesHtml(plan)}</div>
            </div>`;
    }

    function stat(code, value) {
        if (value == null) return '&mdash;';
        const n = Number(value);
        return code === 'SVpct' ? n.toFixed(3).replace(/^0/, '') : n.toFixed(code === 'GAA' ? 2 : 1);
    }

    function categoriesHtml(plan) {
        const held = new Map(data.hold.categories.map(c => [c.category, c]));
        const odds = plan.categories.some(c => c.odds != null);
        return `<div class="overflow-x-auto"><table class="data-table w-full text-left text-sm">
            <thead class="text-gray-500 text-xs uppercase"><tr><th class="px-2 py-1 font-medium">Stat</th>
                ${data.hasOpponent ? '<th class="px-2 py-1 font-medium text-right">Opp</th>' : ''}
                <th class="px-2 py-1 font-medium text-right">No moves</th><th class="px-2 py-1 font-medium text-right">With</th>
                ${odds ? '<th class="px-2 py-1 font-medium text-right">Odds</th>' : ''}</tr></thead>
            <tbody class="divide-y divide-gray-700">${plan.categories.map(c => {
                const before = held.get(c.category) || {};
                const shift = c.odds != null && before.odds != null ? Math.round(c.odds * 100) - Math.round(before.odds * 100) : 0;
                return `<tr><td class="px-2 py-1 text-gray-300">${esc(c.category)}</td>
                    ${data.hasOpponent ? `<td class="px-2 py-1 text-right text-gray-400">${stat(c.category, c.theirs)}</td>` : ''}
                    <td class="px-2 py-1 text-right text-gray-400">${stat(c.category, before.mine)}</td>
                    <td class="px-2 py-1 text-right text-white">${stat(c.category, c.mine)}</td>
                    ${odds ? `<td class="px-2 py-1 text-right whitespace-nowrap">${c.odds == null ? '&mdash;' : `${before.odds != null ? `<span class="text-gray-500">${Math.round(before.odds * 100)}% &rarr;</span> ` : ''}<span class="${shift > 0 ? 'text-emerald-400' : shift < 0 ? 'text-red-400' : 'text-gray-300'}">${Math.round(c.odds * 100)}%</span>`}</td>` : ''}</tr>`;
            }).join('')}</tbody></table></div>`;
    }

    function renderDetail() {
        const cell = picked && data.grid[picked.row]?.cells[picked.cell];
        if (!cell) {
            $('insights-detail').innerHTML = '';
            return;
        }
        const best = rowBests()[0].best;
        const short = best.total - cell.total;
        $('insights-detail').innerHTML = `
            <div class="p-3 sm:p-4 border-t border-gray-700 flex flex-col gap-3">
                <div class="flex flex-wrap items-center gap-3">
                    ${moveLine(cell.moves[0])}
                    <div class="text-sm text-gray-300">
                        <div><span class="font-semibold ${tone(cell.gain)}">${esc(gain(cell.gain))}</span> this week</div>
                        ${cell.nextGain != null ? `<div><span class="font-semibold ${tone(cell.nextGain)}">${esc(gain(cell.nextGain))}</span> next week if you keep him</div>` : ''}
                        <div class="text-xs text-gray-500">${short > 0.0005 ? `${esc(amount(short))} behind the best single move` : 'The best single move'}</div>
                    </div>
                    <button type="button" id="insights-use-cell" class="btn-primary rounded-md text-sm font-medium px-3 py-2">Plan this move</button>
                </div>
                ${changesHtml(cell)}
            </div>`;
        $('insights-use-cell').addEventListener('click', () => page.addMoves(cell.moves));
    }

    // --- Trending ---------------------------------------------------------
    function renderTrending() {
        const note = trends.ownership ? '' : '<p class="px-3 sm:px-4 pt-3 text-xs text-amber-300">Yahoo’s pickup numbers could not be read just now, so this is recent play only.</p>';
        if (!trends.rows.length) {
            $('insights-trending').innerHTML = `${note}<p class="text-gray-400 text-sm p-4">Nobody available with a game left is clearly on the way up.</p>`;
            return;
        }
        $('insights-trending').innerHTML = `${note}
            <div class="overflow-x-auto"><table class="data-table w-full text-left text-sm">
                <thead class="bg-gray-900 text-gray-400 uppercase text-xs"><tr>
                    <th class="col-sticky px-3 py-2 font-medium">Player</th>
                    <th class="${CELL} font-medium" title="Share of Yahoo leagues he is rostered in, and its change this week">Rostered</th>
                    <th class="${CELL} font-medium text-center" title="Last 20, 10 and 5 games against his season">L20 L10 L5</th>
                    <th class="${CELL} font-medium">Plays</th>
                    <th class="${CELL} font-medium">Next wk</th>
                    <th class="${CELL} font-medium">Best as</th>
                    <th class="${CELL} font-medium text-right">Adds</th>
                    <th class="px-3 py-2" aria-label="Plan"></th></tr></thead>
                <tbody class="divide-y divide-gray-700">${trends.rows.map((row, index) => {
                    const s = row.signals;
                    const starts = new Set(row.starts);
                    const move = row.plan?.moves[0];
                    const helps = row.plan && row.plan.total >= data.minStep;
                    return `<tr>
                        <td class="col-sticky px-3 py-2 whitespace-nowrap"><div class="text-white font-medium">${name(row.playerId)}${page.lineBadge({ playerId: row.playerId, line: s.line })}</div>
                            <div class="text-xs text-gray-500">${where(row.playerId)} · ${rank(row.playerId)}</div></td>
                        <td class="${CELL} text-gray-300">${s.owned != null ? `${esc(s.owned)}%` : '&mdash;'}${s.change ? ` <span class="${s.change > 0 ? 'text-emerald-400' : 'text-red-400'}">${s.change > 0 ? '+' : '−'}${esc(Math.abs(s.change))}</span>` : ''}</td>
                        <td class="${CELL} text-center">${['L20', 'L10', 'L5'].map(w => page.trendMark(s.trends?.[w])).join(' ')}</td>
                        <td class="${CELL}">${(player(row.playerId).games || []).map(g => `<span class="${starts.has(g.date) ? 'text-amber-300 font-semibold' : 'text-gray-500'}">${esc(day(g.date))}</span>`).join(', ')}</td>
                        <td class="${CELL} text-gray-400">${nextGames(row.playerId)}</td>
                        <td class="${CELL} text-gray-300">${helps ? `${esc(day(move.date))}, for ${plain(move.drop)}` : '<span class="text-gray-500">No help this week</span>'}</td>
                        <td class="${CELL} text-right font-semibold ${row.plan ? tone(row.plan.total) : 'text-gray-500'}">${row.plan ? esc(gain(row.plan.total)) : '&mdash;'}</td>
                        <td class="px-3 py-2">${helps ? `<button type="button" class="insight-trend btn-primary rounded-md text-xs font-medium px-3 py-2" data-index="${index}">Plan</button>` : ''}</td></tr>`;
                }).join('')}</tbody></table></div>`;
    }

    // --- Controls ---------------------------------------------------------
    function renderControls() {
        $('insights-moves').value = String(settings.moves);
        $('insights-next').value = String(settings.next);
        const chosen = new Set((data?.droppable || []).map(String));
        // Lowest on the season first, on the same Stat Sourcing as the default drops
        const order = new Map((data?.order || []).map((id, index) => [String(id), index]));
        const place = p => order.get(String(p.id)) ?? order.size;
        const roster = page.roster().sort((a, b) => place(a) - place(b));
        $('insights-drops').innerHTML = roster.map(p => `
            <button type="button" class="insight-drop column-toggle shrink-0" data-id="${esc(p.id)}" aria-pressed="${chosen.has(String(p.id))}">${esc(p.name)}</button>`).join('');
        $('insights-drops-reset').classList.toggle('hidden', !settings.drops.length);
    }

    function render() {
        renderControls();
        renderPlan();
        renderSpare();
        renderGrid();
        renderDetail();
        $('insights-notes').textContent = [
            `Players, season ranks and the default drops are on ${SOURCES[data.source] || SOURCES.projected}${data.source === 'projected' ? ' - change Stat Sourcing at the top to count this season' : ''}.`,
            data.hasOpponent ? '' : 'Pick this week’s opponent on the Matchup tab to weigh each stat against theirs.',
            settings.next > 0 && data.nextStart ? `Scores include ${settings.next === 1 ? 'all' : 'a quarter'} of what the move does next week, played against an even opponent.` : '',
        ].filter(Boolean).join(' ');
    }

    function init(context) {
        page = context;
        $('insights-moves').addEventListener('change', event => {
            settings.moves = Number(event.target.value) || 2;
            saveSettings();
            load();
        });
        $('insights-next').addEventListener('change', event => {
            settings.next = Number(event.target.value);
            saveSettings();
            load();
        });
        $('insights-drops').addEventListener('click', event => {
            const button = event.target.closest('.insight-drop');
            if (!button || !data) return;
            const id = String(button.dataset.id);
            const drops = data.droppable.map(String);
            const next = drops.includes(id) ? drops.filter(d => d !== id) : [...drops, id];
            if (next.length > MAX_DROPS) {
                $('insights-status').textContent = `Up to ${MAX_DROPS} players at a time.`;
                return;
            }
            settings.drops = next;
            saveSettings();
            load();
        });
        $('insights-drops-reset').addEventListener('click', () => {
            settings.drops = [];
            saveSettings();
            load();
        });
        $('insights-grid').addEventListener('click', event => {
            const button = event.target.closest('.insight-cell');
            if (!button) return;
            const at = { row: Number(button.dataset.row), cell: Number(button.dataset.cell) };
            picked = picked && picked.row === at.row && picked.cell === at.cell ? null : at;
            const scroll = $('insights-grid').scrollLeft;
            renderGrid();
            $('insights-grid').scrollLeft = scroll;
            renderDetail();
            if (picked) $('insights-detail').scrollIntoView({ block: 'nearest', behavior: 'smooth' });
        });
        $('insights-trending').addEventListener('click', event => {
            const button = event.target.closest('.insight-trend');
            if (button) page.addMoves(trends.rows[Number(button.dataset.index)].plan.moves);
        });
    }

    return { init, open: load, changed };
})();
