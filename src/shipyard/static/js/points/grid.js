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
import {gridRows, rowMatch, slotTip, sqCls, stateChips} from './facts.js';
const SQ = 13;  // (px a square takes, its gap too)
// The study's data points as the server has them now (app.ptData: {name, data} or {name, failed}); now: the user's action, waited for
export async function loadPoints(now) {
  const want = app.runSel;
  try {
    const r = await apiKept(`/api/study/${encodeURIComponent(want)}/points`, {now});
    if (app.runSel !== want) return;
    worked('points', r);
    if (r.data) app.ptData = {name: want, data: r.data};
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
  const line = `<div class="ptline row"><input type="search" id="pt-q" value="${esc(app.ptQ)}" placeholder="filter: NAME=VALUE …" aria-label="filter the data points by their values" title="Only the data points of these values: each word a value (NAME=VALUE: of that name, beginning so), all of them">
    ${P.targets.length > 1 ? onFilter(P.points, 'data points') : ''}<span class="meta">${n.toLocaleString('en-US')} data point${n === 1 ? '' : 's'}${g.rows.length < g.all.length ? ` (of ${g.all.length} rows: the filter)` : ''}</span>${stateChips(counts)}${said}</div>`;
  if (!P.points.length) return `${line}<p class="meta">The study has no data points: Settings → What varies, Steps.</p>`;
  if (!g.rows.length) return `${line}<p class="meta">No data point matches “${esc(app.ptQ)}”.</p>`;
  const left = g.names.map(k => colPx(valueTitle(k), g.texts.map(t => t[k]))), leftPx = left.reduce((a, w) => a + w, 0), floor = floorOf(P);
  const bands = g.targets.length ? bandsOf(g.targets, roomOf(leftPx), floor) : [[]];
  gridDrawn = {targets: g.targets, left: leftPx, floor, key: JSON.stringify(bands)};
  const short = targetShort(g.targets), idx = new Map(P.points.map((p, i) => [p, i]));
  const offTip = t => { const o = (P.offline || {})[machineOf(t)]; return o ? `${o.state === 'disconnected' ? 'disconnected' : 'not connected'}${o.since ? ` since ${fmtWhen(o.since)}` : ''}` : ''; };
  const cell = (r, t) => {
    const p = r.by[t];
    if (!p) return '<td class="pc none"></td>';
    const off = offTip(t), sq = x => `<i class="${sqCls(x.state)}${off && ['queued', 'running'].includes(x.state) ? ' stale' : ''}" data-sq="${idx.get(p)}:${x.rep}" title="${esc(slotTip(P, p, x, warmup) + (off && ['queued', 'running'].includes(x.state) ? `\n${off}, last known: ${x.state}` : ''))}"></i>`;
    const warm = p.slots.filter(x => x.warm), reps = p.slots.filter(x => !x.warm);
    return `<td class="pc" data-pc="${idx.get(p)}"${p.problem ? ` title="${esc(p.problem)}"` : ''}><span class="sqs">${warm.map(sq).join('')}${warm.length && reps.length ? '<span class="wsep" aria-hidden="true"></span>' : ''}${reps.map(sq).join('')}</span>${p.problem ? '<span class="cellerr">!</span>' : ''}</td>`;
  };
  const band = ts => {
    const ms = [];
    for (const t of ts) { const m = machineOf(t); if (ms.length && ms[ms.length - 1][0] === m) ms[ms.length - 1][1]++; else ms.push([m, 1]); }
    const firstOf = new Set(ts.filter((t, i) => !i || machineOf(ts[i - 1]) !== machineOf(t)));
    const head = `<colgroup>${left.map(w => `<col style="width:${w}px">`).join('')}${ts.map(t => `<col${firstOf.has(t) ? ' class="m1"' : ''}>`).join('')}</colgroup>
      <thead><tr>${g.names.map(k => `<th class="vcol" rowspan="2">${esc(valueTitle(k))}</th>`).join('')}${ms.map(([m, k]) => `<th class="mh" colspan="${k}">${esc(mT(m))}</th>`).join('')}</tr>
      <tr>${ts.map(t => { const c = P.by_target[t] || {}, off = offTip(t); return `<th class="eh" data-t="${esc(t)}" title="${esc([tT(t), ...Object.entries(c).map(([k, v]) => `${v} ${k}`), off].filter(Boolean).join('\n'))}"><span class="el">${esc(short[t] || '')}</span>${off ? `<span class="badge s-disconnected">${esc(off)}</span>` : ''}</th>`; }).join('')}</tr></thead>`;
    const body = g.rows.map((r, i) => `<tr>${g.names.map(k => `<td class="vals mono">${esc(g.texts[i][k])}</td>`).join('')}${ts.map(t => cell(r, t)).join('')}</tr>`).join('');
    return `<table class="runs fit pgrid" aria-label="${esc(`the data points${bands.length > 1 ? ` on ${[...new Set(ts.map(machineOf))].map(mT).join(', ')}` : ''}: a row per data point, a column per machine, a square per repeat`)}">${head}<tbody>${body}</tbody></table>`;
  };
  return line + bands.map((ts, i) => `${i ? `<div class="bandh">${[...new Set(ts.map(machineOf))].map(m => esc(mT(m))).join(' · ')}</div>` : ''}<div class="mband">${band(ts)}</div>`).join('');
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
  let typed = null;
  v.addEventListener('input', ev => {
    if (ev.target.id !== 'pt-q') return;
    app.ptQ = ev.target.value;
    clearTimeout(typed); typed = setTimeout(renderRun, 120);
  });
}
