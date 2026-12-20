// The tab Data points of a study of data points: a row per data point (its values, step last), a column per target, a cell its
// repeats as small squares (the warm-ups apart), coloured by state; hover: the repeat, why, its attempt. It fits the page as
// Runs' table does (runs/matrix.js: bands of whole machines under one another, never sideways; the values the same in every
// row said above it); the filter of the values typed (NAME=VALUE …) and the machine's select show some rows only
import {app} from '../app.js';
import {mT, shownVal, tT, valueTitle} from '../lib/names.js';
import {failedHtml, loadingHtml} from '../lib/load.js';
import {apiKept, esc, fmtWhen, tagOf, valText} from '../lib/util.js';
import {view} from '../nav.js';
import {bandsOf, colPx, roomOf} from '../runs/matrix.js';
import {machineOf, targetShort} from '../runs/glance.js';
import {worked} from '../runs/study.js';
import {onFilter, renderRun} from '../runs/view.js';
import {sqKeysOf, ptChosenGone, ptChosenSave, ptTick, rectKeys, chooseSqs} from './choose.js';
import {pointsBarHtml, ptAsked} from './cmdbar.js';
import {ptTabKey, showPoint} from './ptab.js';
import {gridRows, rowMatch, slotTip, sqCls, sqKey, sqMove, stateChips} from './facts.js';
const SQ = 13, PT_TICK = 26;  // (px a square takes, its gap too; the column of the rows' ticks)
// The study's data points as the server has them now (app.ptData: {name, data} or {name, failed}); now: the user's action, waited for
export async function loadPoints(now) {
  const want = app.runSel;
  try {
    const r = await apiKept(`/api/study/${encodeURIComponent(want)}/points`, {now});
    if (app.runSel !== want) return;
    worked('points', r);
    if (r.data) { app.ptData = {name: want, data: r.data}; if (!r.working) ptChosenGone(r.data); ptAsked(); }
  } catch (e) { if (app.runSel === want) app.ptData = {name: want, failed: e}; }
}
export const pointsNow = () => app.ptData && app.ptData.name === app.runSel && !app.ptData.failed ? app.ptData.data : null;
export const ptTag = () => app.ptData && app.ptData.name === app.runSel ? app.ptData.failed ? String(app.ptData.failed.message) : tagOf(app.ptData.data) : null;
// what the grid shows: its rows (of the filter), the targets (of the machine chosen), the values the same in all of them
function gridOf(P) {
  const targets = P.targets.filter(t => !app.runOn || t === app.runOn), all = gridRows(P, targets), rows = all.filter(r => rowMatch(r, app.ptQ));
  const texts = rows.map(r => Object.fromEntries(P.axes.map(n => [n, r.values[n] === undefined ? '' : valText(shownVal(n, r.values[n]))])));
  const same = rows.length > 1 ? P.axes.filter(n => new Set(texts.map(t => t[n])).size === 1) : [];
  return {targets, all, rows, texts, names: P.axes.filter(n => !same.includes(n)), same: same.map(n => [n, texts[0][n]])};
}
let gridDrawn = null;  // ({targets, left, floor, key}: the bands drawn last; the pane resized: drawn anew when they would be others)
const floorOf = P => Math.max(64, Math.min(150, Math.max(1, ...P.points.map(p => p.slots.length)) * SQ + 22));
// The tab's body: the line above (what is the same, the filter, the machine, the counts of those shown), the grid in bands
export function pointsTabHtml() {
  const F = app.ptData && app.ptData.name === app.runSel ? app.ptData : null;
  if (F && F.failed) return failedHtml(F.failed, 'points');
  if (!F) return loadingHtml('the data points');
  const P = F.data, warmup = (app.runData || app.runHead || {}).warmup || 0, g = gridOf(P);
  const counts = {};
  for (const r of g.rows) for (const t of g.targets) for (const x of (r.by[t] || {slots: []}).slots) counts[x.state] = (counts[x.state] || 0) + 1;
  const n = g.rows.reduce((a, r) => a + g.targets.filter(t => r.by[t]).length, 0);
  const said = g.same.length ? `<span class="meta tnote">${g.same.map(([k, v]) => `<span class="mono">${esc(valueTitle(k))}</span> ${esc(v)}`).join(' · ')} in every data point</span>` : '';
  const pick = P.collects.length ? `<select data-ptcollect class="tfilter" aria-label="choose by Collect" title="Choose the repeats a Collect made attempts of"><option value="">choose by Collect…</option>${[...P.collects].reverse().map(c => `<option value="${c.id}">#${c.id}${c.note ? ` “${esc(c.note)}”` : ''}${c.created > 1 ? ` · ${esc(fmtWhen(c.created))}` : ''}</option>`).join('')}</select>` : '';
  const line = `<div class="ptline row"><input type="search" id="pt-q" value="${esc(app.ptQ)}" placeholder="filter: NAME=VALUE …" aria-label="filter the data points by their values" title="Only the data points of these values: each word a value (NAME=VALUE: of that name, beginning so), all of them">
    ${P.targets.length > 1 ? onFilter(P.points, 'data points') : ''}<span class="meta">${n.toLocaleString('en-US')} data point${n === 1 ? '' : 's'}${g.rows.length < g.all.length ? ` (of ${g.all.length} rows: the filter)` : ''}</span>${stateChips(counts, {pick: true})}${pick}${said}</div>`;
  const bar = pointsBarHtml(P, g);
  if (!P.points.length) return `${line}<p class="meta">The study has no data points: Settings → What varies, Steps.</p>`;
  if (!g.rows.length) return `${line}${bar}<p class="meta">No data point matches “${esc(app.ptQ)}”.</p>`;
  const left = [PT_TICK, ...g.names.map(k => colPx(valueTitle(k), g.texts.map(t => t[k])))], leftPx = left.reduce((a, w) => a + w, 0), floor = floorOf(P);
  const bands = g.targets.length ? bandsOf(g.targets, roomOf(leftPx), floor) : [[]];
  gridDrawn = {targets: g.targets, left: leftPx, floor, key: JSON.stringify(bands)};
  const short = targetShort(g.targets), idx = new Map(P.points.map((p, i) => [p, i]));
  // (the square the keyboard is on: tabbed to, the others by the arrows; none yet, or not shown: the first)
  const r0 = g.rows[0], p0 = r0 && g.targets.map(t => r0.by[t]).find(p => p && p.slots.length), on = g.rows.some(r => g.targets.some(t => r.by[t] && app.ptFocus && app.ptFocus.startsWith(`${t}\t${r.by[t].slug}\t`)))
    ? app.ptFocus : p0 ? sqKey(p0.target, p0.slug, p0.slots[0].rep) : null;
  const offTip = t => { const o = (P.offline || {})[machineOf(t)]; return o ? `${o.state === 'disconnected' ? 'disconnected' : 'not connected'}${o.since ? ` since ${fmtWhen(o.since)}` : ''}` : ''; };
  const cell = (r, t) => {
    const p = r.by[t];
    if (!p) return '<td class="pc none"></td>';
    const off = offTip(t), sq = x => `<i tabindex="${sqKey(p.target, p.slug, x.rep) === on ? 0 : -1}" class="${sqCls(x.state)}${app.ptChosen.has(sqKey(p.target, p.slug, x.rep)) ? ' on' : ''}${off && ['queued', 'running'].includes(x.state) ? ' stale' : ''}" data-sq="${idx.get(p)}:${x.rep}" title="${esc(slotTip(P, p, x, warmup) + (off && ['queued', 'running'].includes(x.state) ? `\n${off}, last known: ${x.state}` : ''))}"></i>`;
    const warm = p.slots.filter(x => x.warm), reps = p.slots.filter(x => !x.warm);
    return `<td class="pc" data-pc="${idx.get(p)}"${p.problem ? ` title="${esc(p.problem)}"` : ''}><span class="sqs">${warm.map(sq).join('')}${warm.length && reps.length ? '<span class="wsep" aria-hidden="true"></span>' : ''}${reps.map(sq).join('')}</span>${p.problem ? '<span class="cellerr">!</span>' : ''}</td>`;
  };
  const band = ts => {
    const ms = [];
    for (const t of ts) { const m = machineOf(t); if (ms.length && ms[ms.length - 1][0] === m) ms[ms.length - 1][1]++; else ms.push([m, 1]); }
    const firstOf = new Set(ts.filter((t, i) => !i || machineOf(ts[i - 1]) !== machineOf(t)));
    const head = `<colgroup>${left.map(w => `<col style="width:${w}px">`).join('')}${ts.map(t => `<col${firstOf.has(t) ? ' class="m1"' : ''}>`).join('')}</colgroup>
      <thead><tr><th class="ck" rowspan="2">${ptTick(sqKeysOf(g.rows.flatMap(r => ts.map(t => r.by[t]).filter(Boolean))), 'data-ptall title="Choose every repeat shown (or none)" aria-label="every repeat shown"')}</th>${g.names.map(k => `<th class="vcol" rowspan="2">${esc(valueTitle(k))}</th>`).join('')}${ms.map(([m, k]) => `<th class="mh" colspan="${k}">${esc(mT(m))}</th>`).join('')}</tr>
      <tr>${ts.map(t => { const c = P.by_target[t] || {}, off = offTip(t); return `<th class="eh" data-t="${esc(t)}" title="${esc([tT(t), ...Object.entries(c).map(([k, v]) => `${v} ${k}`), off].filter(Boolean).join('\n'))}"><span class="el">${ptTick(sqKeysOf(g.rows.map(r => r.by[t]).filter(Boolean)), `data-ptcol="${esc(t)}" title="Choose every repeat on ${esc(tT(t))} shown (or none)" aria-label="${esc(`choose every repeat on ${tT(t)}`)}"`)}${esc(short[t] || '')}</span>${off ? `<span class="badge s-disconnected">${esc(off)}</span>` : ''}</th>`; }).join('')}</tr></thead>`;
    const body = g.rows.map((r, i) => `<tr><td class="ck">${ptTick(sqKeysOf(g.targets.map(t => r.by[t]).filter(Boolean)), `data-ptrow="${i}" title="Choose this data point's repeats on every machine shown (or none)" aria-label="choose ${esc(r.slug)}"`)}</td>${g.names.map(k => `<td class="vals mono">${esc(g.texts[i][k])}</td>`).join('')}${ts.map(t => cell(r, t)).join('')}</tr>`).join('');
    return `<table class="runs fit pgrid" aria-label="${esc(`the data points${bands.length > 1 ? ` on ${[...new Set(ts.map(machineOf))].map(mT).join(', ')}` : ''}: a row per data point, a column per machine, a square per repeat`)}">${head}<tbody>${body}</tbody></table>`;
  };
  return line + bar + bands.map((ts, i) => `${i ? `<div class="bandh">${[...new Set(ts.map(machineOf))].map(m => esc(mT(m))).join(' · ')}</div>` : ''}<div class="mband">${band(ts)}</div>`).join('');
}
// (the pane now narrower or wider than the bands drawn are for: drawn anew; the filter typed: drawn as it is typed)
export function wirePointGrid() {
  const refit = () => {
    if (!gridDrawn || view !== 'run' || app.runTab !== 'points' || !document.querySelector('#run-view table.pgrid')) return;
    if (JSON.stringify(gridDrawn.targets.length ? bandsOf(gridDrawn.targets, roomOf(gridDrawn.left), gridDrawn.floor) : [[]]) !== gridDrawn.key) renderRun();
  };
  const v = document.querySelector('#run-view');
  if (v) new ResizeObserver(refit).observe(v);
  window.addEventListener('resize', refit);
  let before = new Set();  // (the choice before a first click)
  v.addEventListener('click', ev => {
    if (view !== 'run' || app.runTab !== 'points') return;
    if (ev.detail === 2 && !ev.shiftKey && openPoint(before)) return;  // (a double click: its data point's tab; the grid is drawn anew between the clicks, no dblclick)
    if (ev.detail === 1) before = new Set(app.ptChosen);
    if (ptClick(ev)) renderRun();
  });
  v.addEventListener('change', ev => {
    const c = ev.target.closest('select[data-ptcollect]');
    if (!c || !c.value) return;
    const P = pointsNow(), id = +c.value;
    if (P) chooseSqs(keysOfCollect(P, id), true);
    renderRun();
  });
  v.addEventListener('keydown', ev => {  // (the keyboard on the grid: arrows, Space, Shift, Enter)
    const q = view === 'run' && app.runTab === 'points' && ev.target.closest && ev.target.closest('.q[data-sq]'), P = q && pointsNow();
    if (P && sqKeydown(P, q, ev)) ev.preventDefault();
  });
  let typed = null;
  v.addEventListener('input', ev => {
    if (ev.target.id !== 'pt-q') return;
    app.ptQ = ev.target.value;
    clearTimeout(typed); typed = setTimeout(renderRun, 120);
  });
}
// a key on a square (true: it did something): Enter its data point's tab; Space chooses it (or not); an arrow to the next square
// (sqMove), with Shift choosing the rectangle from the one chosen last to it
function sqKeydown(P, q, ev) {
  const [i, rep] = q.dataset.sq.split(':').map(Number), p = P.points[i], here = {row: p.key, target: p.target, rep};
  if (!p || ev.altKey || ev.ctrlKey || ev.metaKey) return false;
  if (ev.key === 'Enter') {
    const x = p.slots.find(s => s.rep === rep);
    showPoint(ptTabKey(p.target, p.slug), {att: x ? x.attempt || x.newest || null : null});
    return true;
  }
  if (ev.key === ' ') { chooseSqs([sqKey(p.target, p.slug, rep)]); app.ptLast = here; renderRun(); sqFocus(P, p, rep); return true; }
  const g = gridOf(P), to = sqMove(g, p, rep, ev.key);
  if (!to) return /^Arrow/.test(ev.key);  // (at the edge: nothing, the page not scrolled)
  const there = {row: to.p.key, target: to.p.target, rep: to.rep};
  if (ev.shiftKey) { chooseSqs(rectKeys(g, app.ptLast && app.ptLast.target ? app.ptLast : here, there), true); renderRun(); }
  else app.ptLast = there;
  sqFocus(P, to.p, to.rep);
  return true;
}
// the keyboard on a square: it the one tabbed to, focused
function sqFocus(P, p, rep) {
  app.ptFocus = sqKey(p.target, p.slug, rep);
  const el = document.querySelector(`#run-view .q[data-sq="${P.points.indexOf(p)}:${rep}"]`);
  if (!el) return;
  for (const o of document.querySelectorAll('#run-view .q[data-sq][tabindex="0"]')) o.tabIndex = -1;
  el.tabIndex = 0; el.focus();
}
// a double click on a square or a cell: its data point's tab (the square's attempt shown in it), the choice as it was before
// its first click; of the one that click was on (the grid may have moved under the pointer since: the bar grew)
function openPoint(was) {
  const P = pointsNow(), L = app.ptLast, p = P && L && L.target && P.points.find(x => x.key === L.row && x.target === L.target);
  if (!p) return false;
  app.ptChosen = was; ptChosenSave();
  const x = L.rep && p.slots.find(s => s.rep === L.rep);
  showPoint(ptTabKey(p.target, p.slug), {att: x ? x.attempt || x.newest || null : null});
  return true;
}
// a click on the grid that chooses (true: drawn anew): a square, a cell beside its squares, a tick, a state's chip; Shift:
// the rectangle from the one clicked last
function ptClick(ev) {
  const P = pointsNow(), t = ev.target;
  if (!P) return false;
  const g = gridOf(P), at = t.closest('.q[data-sq], td.pc[data-pc], input[data-ptrow], input[data-ptcol], input[data-ptall], [data-ptstate]');
  if (!at || at.closest('a, button:not([data-ptstate])')) return false;
  if (at.dataset.ptstate !== undefined) {
    const shown = g.rows.flatMap(r => g.targets.map(x => r.by[x]).filter(Boolean));
    chooseSqs(shown.flatMap(p => p.slots.filter(x => x.state === at.dataset.ptstate).map(x => sqKey(p.target, p.slug, x.rep))));
    return true;
  }
  const box = t.matches('input') ? t : null;
  if (box && box.dataset.ptall !== undefined) chooseSqs(sqKeysOf(g.rows.flatMap(r => g.targets.map(x => r.by[x]).filter(Boolean))), box.checked);
  else if (box && box.dataset.ptcol !== undefined) chooseSqs(sqKeysOf(g.rows.map(r => r.by[box.dataset.ptcol]).filter(Boolean)), box.checked);
  else if (box && box.dataset.ptrow !== undefined) {
    const i = +box.dataset.ptrow, j = ev.shiftKey && app.ptLast ? g.rows.findIndex(r => r.key === app.ptLast.row) : -1;
    chooseSqs(sqKeysOf((j < 0 ? [g.rows[i]] : g.rows.slice(Math.min(i, j), Math.max(i, j) + 1)).flatMap(r => g.targets.map(x => r.by[x]).filter(Boolean))), box.checked);
    app.ptLast = {row: g.rows[i].key, target: null, rep: null};
  } else {
    const sq = at.dataset.sq, p = P.points[+(sq ?? at.dataset.pc).split(':')[0]], rep = sq ? +sq.split(':')[1] : null;
    if (!p) return false;
    const here = {row: p.key, target: p.target, rep};
    if (ev.shiftKey && app.ptLast && app.ptLast.target) chooseSqs(rectKeys(g, app.ptLast, here), true);
    else chooseSqs(rep ? [sqKey(p.target, p.slug, rep)] : sqKeysOf([p]));
    app.ptLast = here;
    if (rep) app.ptFocus = sqKey(p.target, p.slug, rep);  // (the keyboard goes on from there)
  }
  return true;
}
// the repeats of a Collect: those with an attempt of it
const keysOfCollect = (P, id) => P.points.flatMap(p => p.slots.filter(x => [x.attempt, x.newest, ...(x.attempts || [])].some(a => a && (P.attempts[a] || {}).collect === id)).map(x => sqKey(p.target, p.slug, x.rep)));
