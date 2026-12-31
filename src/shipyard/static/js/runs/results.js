// The Results tab: the ended attempts with their metrics, as results.csv has them (of the data chosen: runs/data.js), each row
// with its number; how many data points, attempts and values they are; found by words and conditions, a filter in each
// column's head (on a phone all of them in a sheet), sorted by a head, by pages. What is asked is of this table only (Data
// above says what Post-process and Plot take): app.resView, of the study open. The rows as data: runs/restable.js
import {app} from '../app.js';
import {tT, shownNames, shownVal, valueTitle} from '../lib/names.js';
import {failedHtml, loadingHtml} from '../lib/load.js';
import {pageTo, pagesHtml} from '../lib/pages.js';
import {paint} from '../lib/paint.js';
import {isPhone} from '../lib/phone.js';
import {formatRoute} from '../lib/route.js';
import {toast, toastError} from '../lib/toast.js';
import {$, closeBtn, esc, fmtH, fmtSecs, ico, shPath, valText} from '../lib/util.js';
import {openDialog} from '../lib/widgets.js';
import {saveBlob} from '../plot/export.js';
import {unitOf} from '../plot/svg.js';
import {pBadge} from '../points/facts.js';
import {ptTabKey} from '../points/ptab.js';
import {isCurrent, loadDataTab, resultRows} from './data.js';
import {mixedSteps, repText} from './facts.js';
import {resAsked, csvFields, csvRecords, limitOf, resCounts, resFilter, resHist, resModel, resSaid, resSort, resTick, resValues} from './restable.js';
import {hasWarm, isWarm, repsHtml, repsNow, repsOk, repsText, warmBadge} from './study.js';
import {runBadge} from './view.js';

const RES_SIZES = [50, 100, 500], RES_KEPT = 'shipyard.results';  // (rows on a page; the browser keeps it, and by what each study's are sorted)
const num = n => n.toLocaleString('en-US'), manyOf = (n, w) => `${num(n)} ${w}${n === 1 ? '' : 's'}`;
const keptView = () => { try { return JSON.parse(localStorage.getItem(RES_KEPT) || '{}') || {}; } catch { return {}; } };
function keepView(change) { try { localStorage.setItem(RES_KEPT, JSON.stringify({...keptView(), ...change})); } catch { } }
// how one looks at them: {of: the study, q, f: {column: what is asked of it (runs/restable.js)}, sort, dir, size, page}
function resView() {
  if (!app.resView || app.resView.of !== app.runSel) {
    const k = keptView(), [sort, dir] = (k.sorts || {})[app.runSel] || [null, 1];
    app.resView = {of: app.runSel, q: '', f: {}, sort, dir, size: RES_SIZES.includes(k.size) ? k.size : 100, page: 0};
  }
  return app.resView;
}
// a column's name without its unit (a name in several units: NAME [UNIT], its unit shown below it)
const colName = m => (u => u && m.endsWith(` [${u}]`) ? m.slice(0, -u.length - 3) : m)(unitOf(m));
// why a value of a row is missing: its problem (Post-process could not take it), the attempt's state
function missingWhy(r, m) {
  m = colName(m);
  const pr = (r.run.problems || []).find(x => String(x).startsWith(m + ':'));
  return pr ? String(pr) : r.run.state !== 'completed' ? `no ${m}: the attempt ${r.run.state}` : `no ${m}`;
}
// a row's attempt (its repeat; a click: its data point's tab, it shown), its Run (Jobs), what it is now
const attLink = (d, r) => `<a href="${esc(formatRoute({view: 'runs', study: d.name, tab: 'point', point: ptTabKey(r.target, r.slug), att: r.run.id}))}" title="attempt #${r.run.id}: its data point's tab">${repText(r)}</a>`;
const collectLink = (d, id) => id == null ? '' : `<a href="${esc(formatRoute({view: 'runs', study: d.name, tab: 'jobs'}))}" title="Run #${id}: its jobs">#${id}</a>`;
const ptNow = r => (c => ['outdated', 'files missing'].includes(c) ? ' ' + pBadge(c) : c === 'not in the study' ? ` <span class="badge gone">${c}</span>` : c === 'accepted' ? ' <span class="badge" title="as current, though it differs from what it would run now">accepted</span>' : '')(r.run.current);
const badState = r => r.run.state !== 'completed' || mixedSteps(r.run);
const none = v => v === undefined || v === null || v === '';
// The table's columns (a dot before the names of those that are no value of the study's: it can have one named version): where it ran, the values of the study (names), which attempt, what it took, its metrics
function columnsOf(d, names, metrics) {
  const verName = n => ((d.versions || {}).names || {})[n];
  return [{key: '.target', title: 'target', fixed: true, val: r => tT(r.target)},
    ...names.map(n => ({key: n, title: valueTitle(n), mono: true, val: r => r.values[n] === undefined ? '' : valText(shownVal(n, r.values[n]))})),
    {key: '.rep', title: 'rep', fixed: true, val: r => r.rep ?? '', text: r => String(r.rep ?? ''), html: r => `${attLink(d, r)}${warmBadge(r)}${ptNow(r)}${badState(r) ? ' ' + runBadge(r.run.state, r.run) : ''}`},
    {key: '.of', title: 'of', fixed: true, val: r => r.run.batch, text: r => r.run.batch == null ? '' : `#${r.run.batch}`, html: r => collectLink(d, r.run.batch), tip: 'the Run it is of'},
    {key: '.version', title: 'version', fixed: true, val: r => r.version, text: r => r.version ? `v${r.version}${verName(r.version) ? ` “${verName(r.version)}”` : ''}` : '',
      html: r => r.version ? `v${r.version}${verName(r.version) ? ` <span class="meta">“${esc(verName(r.version))}”</span>` : ''}` : ''},
    {key: '.elapsed', title: 'elapsed', measured: true, val: r => r.run.elapsed, text: r => fmtSecs(r.run.elapsed), show: v => fmtSecs(v), ph: 'e.g. 10m'},
    {key: '.node_hours', title: 'node-h', measured: true, val: r => r.run.node_hours, text: r => r.run.node_hours == null ? '' : fmtH(r.run.node_hours)},
    ...metrics.map(m => ({key: m, title: colName(m), unit: unitOf(m), measured: true, metric: true, mono: true, val: r => none(r.run.metrics[m]) ? '' : r.run.metrics[m]}))];
}
// The rows of the data chosen, those of the repeats ticked, as the table has them; the same as long as none of it changes
let made = null;  // ({of: what it was made of, out})
function resultsNow(d, R) {
  const of = [d, R.out, app.titles, JSON.stringify(repsNow())];
  if (made && made.of.every((x, i) => x === of[i])) return made.out;
  const warmup = hasWarm(d), all = resultRows(d, R.out.rows), rows = all.filter(r => repsOk(r, warmup));
  const path = v => [v].flat().every(x => typeof x === 'string' && x.startsWith('files/'));
  // (the files kept whole, by their path: in results.csv, not columns here, its outputs being among a study's columns)
  const metricsOf = rows.flatMap(r => Object.entries(r.run.metrics || {})), filed = new Set(metricsOf.filter(([, v]) => path(v)).map(([m]) => m));
  const metrics = [...new Set([...d.metrics, ...metricsOf.map(([m]) => m)])].filter(m => !filed.has(m));
  const names = rows.length ? [...new Set([...(Object.keys(d.axes).length ? Object.keys(d.axes) : shownNames(Object.keys(rows[0].values))), ...(R.out.by || [])])] : [];  // (by: a result for each Nf)
  const m = resModel(rows, columnsOf(d, names, metrics), r => [badState(r) ? r.run.state : '', isWarm(r) ? 'warm-up' : '', r.run.current || ''].join(' '));
  const out = {d, R, warmup, all, m, vis: m.cols.filter(c => !m.same.includes(c)), nWarm: warmup && !repsNow().warm ? new Set(all.filter(isWarm).map(r => r.run.id)).size : 0};
  made = {of, out};
  return out;
}
const COUNT_TIP = {'data point': 'a point of the study on one machine', repeat: 'the repeats that count', attempt: 'the attempts of the data chosen'};
function countsHtml(T, rows) {
  const ms = T.m.cols.filter(c => c.metric), of = rs => resCounts(rs, ms, r => `${r.target}\u0000${r.slug}`, r => r.run.id), a = of(T.m.rows), b = rows === T.m.rows ? a : of(rows);
  const word = isCurrent() ? 'repeat' : 'attempt';
  const one = (n, all, w, more = '', tip = COUNT_TIP[w]) => `<span${tip ? ` title="${esc(tip)}"` : ''}><b>${num(n)}</b>${n === all ? '' : ` of ${num(all)}`} ${w}${all === 1 ? '' : 's'}${more}</span>`;
  const per = b.of.map(([c, n], i) => `${c.key}: ${n === a.of[i][1] ? num(n) : `${num(n)} of ${num(a.of[i][1])}`}`).join('\n');
  return `${one(b.points, a.points, 'data point')}<span class="arr" aria-hidden="true">→</span>${one(b.attempts, a.attempts, word)}${ms.length ? `<span class="arr" aria-hidden="true">→</span>${one(b.values, a.values, 'value',
    ms.length === 1 ? ` of <code>${esc(ms[0].key)}</code>` : ` of ${ms.length} metrics`, `taken from them (Post-process)\n${per}`)}` : ''}`;
}
const sameHtml = T => (cs => cs.length ? `<span class="meta same" title="one value in all of them: not a column">the same in all: ${cs.map(c => `${esc(c.title)} <code>${esc([...c.texts.keys()][0])}</code>`).join(', ')}</span>` : '')(T.m.same.filter(c => !c.texts.has('')));
const chipsHtml = (T, S) => `${resAsked(T.m, S.f).map(([c, f]) => `<span class="reschip"><span title="${esc(f.in ? `${c.title}: ${f.in.map(t => t || '(none)').join(', ')}` : '')}">${esc(resSaid(c, f))}</span><button type="button" data-resclear="${esc(c.key)}" aria-label="${esc(`Any ${c.title} again`)}" title="${esc(`Any ${c.title} again`)}">${ico('x')}</button></span>`).join('')}
  ${resAsked(T.m, S.f).length || S.q.trim() ? '<button type="button" class="small" data-resnone title="Every row again">Clear all</button>' : ''}`;
function resHead(c, S) {
  const on = resAsked({cols: [c]}, S.f).length > 0, by = S.sort === c.key ? (S.dir > 0 ? 'asc' : 'desc') : '', tip = c.metric || c.tip ? `${c.metric ? c.key : c.tip}\n` : '';
  return `<th data-l="${c.key === S.lead ? '' : esc(c.title)}" class="${c.measured ? 'num' : ''}${by ? ` sort-${by}` : ''}"${c.key === S.lead ? ' data-lt' : ''}${by ? ` aria-sort="${by}ending"` : ''}><button type="button" class="ptsort" data-ressort="${esc(c.key)}" title="${esc(tip)}sort by it (again: the other way, a third time: as it came)">${esc(c.title)}</button>
    <div class="resh2"><button type="button" class="resf${on ? ' on' : ''}" data-resf="${esc(c.key)}" aria-haspopup="dialog" aria-label="${esc(`Filter by ${c.title}${on ? ` (${resSaid(c, S.f[c.key])})` : ''}`)}" title="${esc(on ? resSaid(c, S.f[c.key]) : `Filter by ${c.title}`)}">${ico('filter')}</button>${c.unit ? `<span class="meta">${esc(c.unit)}</span>` : ''}</div></th>`;
}
const resCell = (x, c) => { const t = x.t[c.i], cls = [c.measured && 'num', c.mono && 'mono', c.metric && 'met'].filter(Boolean).join(' ');
  return c.metric && t === '' ? `<td class="num meta met" title="${esc(missingWhy(x.r, c.key))}">-</td>` : `<td${cls ? ` class="${cls}"` : ''}>${c.html ? c.html(x.r) : c.measured && t === '' ? '-' : esc(t)}</td>`; };
// The parts of the tab that a filter, a sort or a page changes: {n, chips, pages, table}, how many rows there are
function resParts(T) {
  const S = resView(), got = resFilter(T.m, S), rows = S.sort ? resSort(T.m, got.rows, S.sort, S.dir) : got.rows, pages = Math.max(1, Math.ceil(rows.length / S.size));
  S.page = Math.max(0, Math.min(S.page, pages - 1));  // (fewer now: the last there is)
  const at = S.page * S.size, page = rows.slice(at, at + S.size), lead = T.vis.some(c => c.key === 'step') ? 'step' : '.target';  // (a card's title)
  const strip = T.m.rows.length > RES_SIZES[0] ? `<span class="meta">${rows.length ? `${num(at + 1)}–${num(at + page.length)} of ${manyOf(rows.length, 'row')}` : 'no rows'}</span>${pagesHtml({page: S.page, pages, size: S.size, sizes: RES_SIZES, at: 'res', what: 'rows'})}` : '';
  const table = `<table class="runs res${T.vis.filter(c => c.metric).length === 1 ? ' one' : ''}" data-cards="line" data-nosort><tr><th class="num rn" data-l="" title="the row's number, in the order they came: it stays as they are sorted and filtered">#</th>${T.vis.map(c => resHead(c, {...S, lead})).join('')}</tr>${page.map(x =>
    `<tr><td class="num rn">${num(x.n)}</td>${T.vis.map(c => resCell(x, c)).join('')}</tr>`).join('')}</table>
    ${rows.length ? '' : `<p class="meta resnone">${got.unknown.length ? `No column ${got.unknown.map(esc).join(', ')}: a name is one of the heads above.` : 'No row is as the filters ask.'}</p>`}`;
  return {n: countsHtml(T, rows), chips: chipsHtml(T, S), pages: strip, table, rows, more: rows.length !== T.m.rows.length};
}
const dlHtml = (d, R, p) => `${R.out.rows.length ? R.out.downloads.map(n => `<a href="/api/study/${encodeURIComponent(d.name)}/download/${n}${isCurrent() ? '' : `?data=${encodeURIComponent(R.data)}`}" download><button class="small" tabindex="-1" title="${n === 'results.zip' ? 'The tables, with the files kept whole (files/)' : n}${isCurrent() ? '' : ', of the attempts chosen'}">Download ${n}</button></a>`).join(' ')
  : isCurrent() ? '<span class="meta">no results.csv yet</span>' : ''}${p && p.more && p.rows.length ? ` <button type="button" class="small" data-resdl title="These rows of results.csv, in this order">Download ${p.rows.length === 1 ? 'this row' : `these ${num(p.rows.length)} rows`}</button>` : ''}`;
export function resultsHtml(d) {
  const R = app.runRes, cur = isCurrent();
  if (!R || R.name !== d.name || !(R.out || R.failed)) return loadingHtml();
  if (R.failed) return failedHtml(R.failed, 'results');
  const T = resultsNow(d, R), S = resView(), p = T.m.rows.length ? resParts(T) : null;
  const head = `<div class="row reshead"><span id="res-dl">${dlHtml(d, R, p)}</span>${T.warmup ? `<span style="margin-left:auto" class="row">${repsHtml(T.warmup)}</span>` : ''}${T.nWarm ? `<span class="meta">${manyOf(T.nWarm, 'warm-up attempt')} not shown</span>` : ''}</div>`;
  if (!p) return `<div id="res">${head}<p class="meta" style="padding:8px">${T.all.length ? `None ${repsText().replace(/^without/, 'with')}: see the boxes above.` : !cur ? 'No attempt that ended is one of these (Data above).' : 'No repeat collected yet (Data points).'}</p></div>`;
  const nf = resAsked(T.m, S.f).length;
  return `<div id="res">${head}<div class="mbar resline"><div class="rescount" id="res-n" role="status" aria-live="polite">${p.n}</div><span class="respages" id="res-pages">${p.pages}</span></div>
    <div class="mbar resbar"><input type="search" id="res-q" value="${esc(S.q)}" placeholder="search all columns" aria-label="search the results" title="words, each somewhere in a row; a value by its name: nodes>=8 Kernel=M,Mdag time<0.1 (one of them: a comma; !=, <, >, <=, >=). Of this table only: Data above says what Post-process and Plot take" spellcheck="false" autocomplete="off">
      <button type="button" class="resall" data-resf="" aria-haspopup="dialog">${ico('filter')}<span id="res-nf">${filterText(nf)}</span></button><span class="reschips" id="res-chips">${p.chips}</span>${sameHtml(T)}</div>
    <div class="wrap" id="res-tab">${p.table}</div><div class="mbar respages low" id="res-pages2">${p.pages}</div>
    <p class="meta" style="padding:6px 8px">${cur ? `The results are in ${esc(shPath(d.results))}/: <code>results.csv</code> (rewritten as attempts finish) and <code>files/</code> (the files kept whole).` : `Of the attempts chosen (Data above): worked out when asked for, nothing is written; <code>results.csv</code> in ${esc(shPath(d.results))}/ has the current ones.`}</p></div>`;
}
const filterText = n => n ? ` Filter (${n})` : ' Filter';
const tableNow = () => { const d = app.runData, R = app.runRes; return app.runTab === 'results' && $('#res-tab') && d && R && R.out && R.name === app.runSel ? resultsNow(d, R) : null; };
// The table anew for what is asked now: its parts, not the field typed in; top: from its first row
function resDraw({top = true} = {}) {
  const T = tableNow();
  if (!T) return;
  const p = resParts(T);
  paint($('#res-dl'), dlHtml(T.d, T.R, p)); paint($('#res-n'), p.n); paint($('#res-chips'), p.chips); paint($('#res-pages'), p.pages); paint($('#res-pages2'), p.pages);
  paint($('#res-tab'), p.table, {force: true});
  $('#res-nf').textContent = filterText(resAsked(T.m, resView().f).length);
  if (top) $('#res-tab').scrollTop = 0;
  drawPane(T, p);
}
// --- what a column can be filtered by: below its head, on a phone in a sheet (after the list of the columns) -------------------
let pane = null;  // ({key: the column's ('': the list of them), box: what it is in, sheet: whether that is the phone's})
const resList = (T, c) => {
  const v = resValues(T.m, resView(), c), on = v.vals.filter(x => x[2]).length;
  return `${v.vals.length > 1 ? `<label class="all"><input type="checkbox" data-resall ${on === v.vals.length && !v.more ? 'checked' : ''}${on && (on < v.vals.length || v.more) ? ' data-some' : ''}> <span>all${v.all.length < c.texts.size ? ' of these' : ''}</span></label>` : ''}
    ${v.vals.map(([t, n, x]) => `<label${n ? '' : ' class="zero"'}><input type="checkbox" data-resval="${esc(t)}" ${x ? 'checked' : ''}> <span class="t">${esc(t || '(none)')}</span> <span class="meta">${num(n)}</span></label>`).join('')}
    ${v.more ? `<p class="meta">${num(v.more)} more: say what they contain</p>` : v.vals.length ? '' : '<p class="meta">No value is so.</p>'}`;
};
function histHtml(T, c) {
  const h = resHist(T.m, resView(), c), top = h.bars && Math.max(...h.bars.map(b => b[0])), show = v => c.show ? c.show(v) : String(+v.toPrecision(3));
  return h.bars ? `<div class="reshist" aria-hidden="true">${h.bars.map(([n, x]) => `<i class="${x ? 'in' : ''}" style="height:${n ? Math.round(4 + 40 * n / (top || 1)) : 1}px"></i>`).join('')}</div><div class="resax meta"><span>${esc(show(c.min))}</span><span>${h.log ? 'log scale' : ''}</span><span>${esc(show(c.max))}</span></div>` : '';
}
const missHtml = (T, c) => {
  const f = resView().f[c.key] || {}, h = resHist(T.m, resView(), c), b = (v, l, n) => `<button type="button" data-resmiss="${v}" class="${(f.miss || '') === v ? 'on' : ''}" aria-pressed="${(f.miss || '') === v}">${l}${n === undefined ? '' : ` <span>${num(n)}</span>`}</button>`;
  return `<span class="seg" role="group" aria-label="rows with a value, or without">${b('', 'all rows')}${b('with', 'with a value', h.n)}${b('without', 'without', h.missing)}</span>`;
};
function paneHtml(T, c) {
  const f = resView().f[c.key] || {}, show = v => c.show ? c.show(v) : String(+v.toPrecision(4)), one = (k, l, v) => `<label>${l} <input type="text" inputmode="${c.show ? 'text' : 'decimal'}" data-res${k} value="${esc(f[k] ?? '')}" placeholder="${esc(show(v))}" aria-label="${l}, ${esc(c.title)}" spellcheck="false" autocomplete="off"></label>`;
  return `${c.measured ? `<div class="resph">${histHtml(T, c)}</div>` : ''}${c.range ? `<div class="resrange">${one('min', 'from', c.min)}${one('max', 'to', c.max)}</div>` : ''}
    ${c.list && !c.num && c.texts.size > 6 ? `<input type="search" data-restxt value="${esc(f.txt || '')}" placeholder="contains…" aria-label="${esc(c.title)} contains" spellcheck="false" autocomplete="off">` : ''}
    ${c.list ? `<div class="reslist" role="group" aria-label="${esc(c.title)}">${resList(T, c)}</div>` : c.missing ? `<div class="mbar resmiss">${missHtml(T, c)}</div>` : ''}`;
}
const paneHead = c => `${esc(c.title)}${c.unit || c.list ? ` <span class="meta">${esc(c.unit || manyOf(c.texts.size, 'value'))}</span>` : ''}`;
const colsHtml = (T, S) => T.vis.map(c => { const [x] = resAsked({cols: [c]}, S.f); return `<button type="button" class="rescol" data-resgo="${esc(c.key)}"><span>${esc(c.title)}</span><span class="${x ? 'on' : 'meta'}">${x ? esc(resSaid(...x).slice(c.title.length).replace(/^: /, '')) : 'all'} ›</span></button>`; }).join('');
const showText = p => p.rows.length ? `Show ${manyOf(p.rows.length, 'row')}` : 'No row is so';
const boxesSome = box => { for (const x of box.querySelectorAll('input[data-some]')) x.indeterminate = true; };
// the pane anew (its fields as typed; all: whole)
function drawPane(T, p, all = false) {
  if (!pane || !pane.box.isConnected) return;
  const c = T.m.cols.find(c => c.key === pane.key), at = s => pane.box.querySelector(s), S = resView();
  if (pane.key && !c) return closePane();  // (a column no longer there)
  if (pane.sheet) {
    paint(at('h4'), c ? paneHead(c) : 'Filter'); at('[data-resback]').hidden = !c;
    at('[data-resshow]').textContent = showText(p); at('[data-resclear]').hidden = !c; if (c) at('[data-resclear]').dataset.resclear = c.key;
  }
  const body = at('.resin');
  if (!c) paint(body, colsHtml(T, S)); else if (all) paint(body, paneHtml(T, c), {force: true}); else {
    for (const [s, html] of [['.resph', histHtml], ['.reslist', resList], ['.resmiss', missHtml]]) if (at(s)) paint(at(s), html(T, c));
    for (const k of ['min', 'max', 'txt']) { const e = at(`[data-res${k}]`), v = (S.f[c.key] || {})[k] || ''; if (e && document.activeElement !== e && e.value !== v) e.value = v; }
  }
  for (const k of ['min', 'max']) { const e = at(`[data-res${k}]`); if (e) { if (Number.isNaN(limitOf(e.value))) e.setAttribute('aria-invalid', 'true'); else e.removeAttribute('aria-invalid'); } }
  const clear = at('[data-resclear]'); if (c) clear.disabled = !resAsked({cols: [c]}, S.f).length;
  boxesSome(pane.box);
}
function closePane() { if (!pane) return; if (pane.sheet) pane.box.close(); else pane.box.hidePopover(); }
const headOfPane = key => document.querySelector(`#res-tab [data-resf="${CSS.escape(key)}"]`);
function placePane() {  // (below its head's sign, over it where there is no room; its head out of sight: closed)
  const b = pane && !pane.sheet && headOfPane(pane.key), r = b && b.getBoundingClientRect(), t = $('#res-tab');
  if (!b || !t) return closePane();
  const w = pane.box.offsetWidth, h = pane.box.offsetHeight, a = t.getBoundingClientRect();
  if (r.right < a.left || r.left > a.right || r.bottom < 0 || r.top > innerHeight) return closePane();
  pane.box.style.left = Math.max(12, Math.min(r.left - 8, innerWidth - w - 12)) + 'px';
  pane.box.style.top = (r.bottom + 6 + h > innerHeight - 12 ? Math.max(12, innerHeight - h - 12) : r.bottom + 6) + 'px';
}
function openPane(key) {
  const T = tableNow(), c = T && T.m.cols.find(x => x.key === key);
  if (!T || key && !c) return;
  if (!key || isPhone()) {
    const box = openDialog(`<div class="row"><button type="button" class="icon" data-resback aria-label="All columns" hidden>‹</button><h4 style="margin:0">Filter</h4><span style="margin-left:auto">${closeBtn('data-resshut', 'Close', '')}</span></div>
      <div class="resin"></div><div class="row resfoot"><button type="button" data-resclear="" hidden>Clear</button><button type="button" class="primary" data-resshow></button></div>`, {id: 'ressheet', cls: 'ask ressheet'});
    const mine = pane = {key, box, sheet: true};
    box.addEventListener('close', () => { if (pane === mine) pane = null; });
    return drawPane(T, resParts(T), true);
  }
  let box = $('#res-pane');
  if (!box) {
    box = document.createElement('div');
    box.id = 'res-pane'; box.setAttribute('popover', 'auto'); box.setAttribute('role', 'dialog');
    box.addEventListener('toggle', ev => {
      if (ev.newState !== 'closed' || !pane || pane.sheet) return;
      const b = headOfPane(pane.key), a = document.activeElement;  // (its head's sign drawn anew meanwhile: the browser has not put the focus back)
      pane = null;
      if (b && (!a || a === document.body || box.contains(a))) b.focus({preventScroll: true});
    });
    document.body.append(box);
  }
  box.innerHTML = `<div class="row"><h4>${paneHead(c)}</h4><button type="button" class="small" style="margin-left:auto" data-resclear="${esc(key)}">Clear</button></div><div class="resin">${paneHtml(T, c)}</div>`;
  box.setAttribute('aria-label', `Filter by ${c.title}`);
  box.showPopover();
  pane = {key, box, sheet: false};
  drawPane(T, resParts(T)); placePane();
  const first = box.querySelector('.resin input');
  if (first) first.focus({preventScroll: true});
}
// what is asked of a column, changed: {k: value} (undefined: no longer)
function resAsk(key, change) {
  const S = resView(), f = {...S.f[key], ...change};
  for (const k of Object.keys(f)) if (f[k] === undefined || f[k] === '') delete f[k];
  if (Object.keys(f).length) S.f[key] = f; else delete S.f[key];
  S.page = 0;
  resDraw();
}
// The rows shown as they are in results.csv, in their order here: the file asked for, its records of these rows
async function downloadShown() {
  const T = tableNow(), {rows} = resParts(T), {name, data, out} = T.R;
  try {
    const r = await fetch(`/api/study/${encodeURIComponent(name)}/download/results.csv?data=${encodeURIComponent(data)}`);
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `the server answered ${r.status}`);
    const recs = csvRecords(await r.text()), at = csvFields(recs[0]).lastIndexOf('attempt');
    const mine = rows.map(x => recs[x.r.at + 1]), same = x => 'attempt' in x.r.values || at < 0 || csvFields(recs[x.r.at + 1])[at] === String(x.r.run.id);
    if (recs.length !== out.rows.length + 1 || !rows.every(same)) { await loadDataTab(); return toast('The results changed meanwhile: they are shown as they are now, download again'); }
    saveBlob(`${name}-results-${rows.length}-rows.csv`, new Blob([[recs[0], ...mine].join('\n') + '\n'], {type: 'text/csv'}));
  } catch (e) { toastError(e, 'Not downloaded: '); }
}
export function wireResults() {
  let was = null;  // (the column whose pane was open when a click began: a click on its own sign closes it, the browser did)
  document.addEventListener('pointerdown', () => { was = pane && !pane.sheet ? pane.key : null; }, true);
  document.addEventListener('input', ev => {
    const t = ev.target;
    if (t.id === 'res-q') { const S = resView(); S.q = t.value; S.page = 0; return resDraw(); }
    if (!pane || !pane.key || !pane.box.contains(t)) return;
    for (const k of ['min', 'max', 'txt']) if (t.matches(`[data-res${k}]`)) return resAsk(pane.key, {[k]: t.value, ...(k !== 'txt' && t.value.trim() ? {miss: undefined} : {})});
  });
  document.addEventListener('change', ev => {
    const t = ev.target, T = pane && pane.key && pane.box.contains(t) && tableNow(), c = T && T.m.cols.find(x => x.key === pane.key);
    if (!c) return;
    const f = resView().f[c.key];
    if (t.matches('[data-resval]')) resAsk(c.key, {in: resTick(c, f, [t.dataset.resval], t.checked)});
    else if (t.matches('[data-resall]')) resAsk(c.key, {in: resTick(c, f, resValues(T.m, resView(), c).all, t.checked)});
  });
  document.addEventListener('click', ev => {
    const b = ev.target.closest && ev.target.closest(':is(#res, #res-pane, #ressheet) button'), S = b && resView(), d = b && b.dataset;
    const before = was, low = b && !!b.closest('#res-pages2');  // (a phone's strip below the cards: then from the first)
    was = null;
    if (!b) return;
    if (d.resf !== undefined) return d.resf && before === d.resf ? undefined : openPane(d.resf);
    if (d.resshut !== undefined || d.resshow !== undefined) return closePane();
    if (d.resgo !== undefined || d.resback !== undefined) { pane.key = d.resgo || ''; const T = tableNow(); pane.box.scrollTop = 0; return drawPane(T, resParts(T), true); }
    if (d.resmiss !== undefined) return resAsk(pane.key, {miss: d.resmiss, ...(d.resmiss ? {min: undefined, max: undefined} : {})});
    if (d.resdl !== undefined) return void downloadShown();
    if (d.resnone !== undefined) { S.q = ''; S.f = {}; S.page = 0; $('#res-q').value = ''; resDraw(); return $('#res-q').focus({preventScroll: true}); }
    if (d.resclear !== undefined) { delete S.f[d.resclear]; S.page = 0; return resDraw(); }
    if (d.ressort !== undefined) {  // (up, down, as they came)
      const k = d.ressort;
      if (S.sort !== k) { S.sort = k; S.dir = 1; } else if (S.dir > 0) S.dir = -1; else { S.sort = null; S.dir = 1; }
      S.page = 0; keepView({sorts: {...keptView().sorts, [S.of]: S.sort ? [S.sort, S.dir] : undefined}});
    } else if (d.ressize !== undefined) {  // (the first row shown stays in sight)
      const n = +d.ressize;
      S.page = Math.floor(S.page * S.size / n); S.size = n; keepView({size: n});
    } else if (d.respage !== undefined) S.page = pageTo(d.respage, S.page); else return;
    resDraw();
    if (low) $('#res-n').scrollIntoView({block: 'start'});
  });
  document.addEventListener('scroll', ev => { if (pane && !pane.sheet && !pane.box.contains(ev.target)) placePane(); }, true);
  for (const e of ['popstate', 'hashchange']) window.addEventListener(e, closePane);  // (Back: what is below it changes)
  window.addEventListener('resize', () => { if (pane && !pane.sheet) placePane(); });
}
