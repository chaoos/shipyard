// The tab Data points of a study of data points: a row per data point (its values, step last), a column per target, a cell its
// repeats as small squares (the warm-ups apart), coloured by state; hover: the repeat, why, its attempt. It fits the page as
// Runs' table does (runs/matrix.js: bands of whole machines under one another, never sideways; the values the same in every
// row said above it); the conditions chosen (+ Filter…: a value's or the machines', those ticked of it) show some rows and
// columns only. On a phone the same table, a card per data point (css/phone.css): its values, below them a line per machine,
// its name and its squares; no bands; what a finger does there beside a tap: Select range and Open of the bar (cmdbar.js)
import {app} from '../app.js';
import {mT, shownVal, tT, valueTitle} from '../lib/names.js';
import {failedHtml, loadingHtml} from '../lib/load.js';
import {byFinger} from '../lib/hold.js';
import {isPhone, onPhone} from '../lib/phone.js';
import {shortcut} from '../lib/keys.js';
import {apiKept, closeBtn, esc, fmtWhen, tagOf, valText} from '../lib/util.js';
import {dropHtml} from '../lib/widgets.js';
import {view} from '../nav.js';
import {bandsOf, colPx, roomOf} from '../runs/matrix.js';
import {machineOf, targetShort} from '../runs/glance.js';
import {worked} from '../runs/study.js';
import {renderRun} from '../runs/view.js';
import {sqKeysOf, ptChosenGone, ptChosenSave, ptTick, rangeKeys, rectKeys, chooseSqs} from './choose.js';
import {pointsBarHtml, ptAsked} from './cmdbar.js';
import {ptTabKey, showPoint} from './ptab.js';
import {gridRows, slotTip, sqCls, sqKey, sqMove, stateChips} from './facts.js';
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
// what the grid shows: its rows (of the filter), the targets (of the machines ticked), the values the same in all of them
const MACH = '@machine';  // (the condition of the machines: their targets ticked; not a value's name)
function gridOf(P) {
  for (const k of Object.keys(app.ptWhere)) if (!P.axes.includes(k) && k !== MACH) delete app.ptWhere[k];  // (a value the study has no more: no condition)
  const ms = app.ptWhere[MACH] && app.ptWhere[MACH].filter(t => P.targets.includes(t));  // (a machine the study has no more: not ticked)
  if (ms && ms.length) app.ptWhere[MACH] = ms; else delete app.ptWhere[MACH];
  const targets = P.targets.filter(t => !ms || !ms.length || ms.includes(t)), all = gridRows(P, targets), rows = all.filter(r => whereMatch(r));
  const texts = rows.map(r => Object.fromEntries(P.axes.map(n => [n, r.values[n] === undefined ? '' : valText(shownVal(n, r.values[n]))])));
  const same = rows.length > 1 ? P.axes.filter(n => new Set(texts.map(t => t[n])).size === 1) : [];
  return {targets, all, rows, texts, names: P.axes.filter(n => !same.includes(n)), same: same.map(n => [n, texts[0][n]])};
}
// whether a row is of the values' conditions chosen (but: of that one's name; the machines' chose the columns)
const vk = v => v === undefined ? '' : JSON.stringify(v);  // (a value as a condition has it; none: '')
const whereMatch = (r, but = null) => Object.entries(app.ptWhere).every(([k, vs]) => k === but || k === MACH || !vs.length || vs.includes(vk(r.values[k])));
let ptAdding = null;  // (a condition begun, nothing ticked yet: {study, name})
// the conditions' line: a dropdown per value chosen (its values ticked; beside each how many data points of the others shown
// have it) or of the machines (each its data points of the values' conditions), + Filter… of the values and machines of more
// than one
function whereHtml(P, all) {
  const vals = {};
  if (P.targets.length > 1) vals[MACH] = new Map(P.targets.map(t => [t, [t, 0]]));
  for (const n of P.axes) {
    const m = new Map();
    for (const r of all) { const k = vk(r.values[n]); if (!m.has(k)) m.set(k, [r.values[n], 0]); }
    vals[n] = m;
  }
  const names = [...Object.keys(app.ptWhere).filter(k => k in vals), ...(ptAdding && ptAdding.study === app.runSel && !(ptAdding.name in app.ptWhere) && ptAdding.name in vals ? [ptAdding.name] : [])];
  const drops = names.map(k => {
    const m = vals[k], on = app.ptWhere[k] || [];
    if (k === MACH) { for (const r of gridRows(P)) if (whereMatch(r)) for (const t of Object.keys(r.by)) m.get(t)[1]++; }
    else for (const r of all) if (whereMatch(r, k)) m.get(vk(r.values[k]))[1]++;
    const txt = v => k === MACH ? tT(v) : (v === undefined ? '' : valText(shownVal(k, v))) || '(none)', l = k === MACH ? 'machine' : valueTitle(k);
    return dropHtml(k, `${l}: ${on.filter(x => m.has(x)).map(x => txt(m.get(x)[0])).join(', ') || 'choose…'}`, `only the data points with one of these: ${l}`,
      [...m].map(([x, [v, n]]) => [x, txt(v), on.includes(x), n]), {attr: 'data-pwv', pre: 'pt-w-', unit: 'data point', more: closeBtn(`data-pwrm="${esc(k)}"`, `Any ${l} again`)});
  }).join('');
  const more = [MACH, ...P.axes].filter(n => n in vals && !names.includes(n) && vals[n].size > 1);
  return drops + (more.length ? `<select id="pt-add" class="tfilter" aria-label="add a condition" title="Only the data points with some values (of one of the values of the study) or on some machines"><option value="">+ Filter…</option>${more.map(n => `<option value="${esc(n)}">${esc(n === MACH ? 'machine' : valueTitle(n))}</option>`).join('')}</select>` : '');
}
let gridDrawn = null;  // ({targets, left, floor, key}: the bands drawn last; the pane resized: drawn anew when they would be others)
// (on a phone: every machine in each card, no bands)
const ptBands = (targets, left, floor) => !targets.length ? [[]] : isPhone() ? [targets] : bandsOf(targets, roomOf(left), floor);
const floorOf = P => Math.max(64, Math.min(150, Math.max(1, ...P.points.map(p => p.slots.length)) * SQ + 22));
// The tab's body: the line above (what is the same, + Filter… and its conditions, the counts of those shown), the grid in bands
export function pointsTabHtml() {
  const F = app.ptData && app.ptData.name === app.runSel ? app.ptData : null;
  if (F && F.failed) return failedHtml(F.failed, 'points');
  if (!F) return loadingHtml('the data points');
  const P = F.data, warmup = (app.runData || app.runHead || {}).warmup || 0, g = gridOf(P);
  const counts = {};
  for (const r of g.rows) for (const t of g.targets) for (const x of (r.by[t] || {slots: []}).slots) counts[x.state] = (counts[x.state] || 0) + 1;
  const n = g.rows.reduce((a, r) => a + g.targets.filter(t => r.by[t]).length, 0);
  const said = g.same.length ? `<span class="meta tnote">${g.same.map(([k, v]) => `<span class="mono">${esc(valueTitle(k))}</span> ${esc(v)}`).join(' · ')} in every data point</span>` : '';
  const pick = P.collects.length ? `<select data-ptcollect class="tfilter" aria-label="choose by Run" title="Choose the repeats a Run made attempts of"><option value="">choose by Run…</option>${[...P.collects].reverse().map(c => `<option value="${c.id}">#${c.id}${c.note ? ` “${esc(c.note)}”` : ''}${c.created > 1 ? ` · ${esc(fmtWhen(c.created))}` : ''}</option>`).join('')}</select>` : '';
  const line = `<div class="ptline row">${whereHtml(P, g.all)}<span class="meta">${n.toLocaleString('en-US')} data point${n === 1 ? '' : 's'}${g.rows.length < g.all.length ? ` (of ${g.all.length} rows: the filter)` : ''}</span>${stateChips(counts, {pick: true})}${pick}${said}</div>`;
  const bar = pointsBarHtml(P, g);
  if (!P.points.length) return `${line}<p class="meta">The study has no data points: Settings → What varies, Steps.</p>`;
  if (!g.rows.length) return `${line}${bar}<p class="meta">No data point matches the conditions chosen.</p>`;
  const left = [PT_TICK, ...g.names.map(k => colPx(valueTitle(k), g.texts.map(t => t[k])))], leftPx = left.reduce((a, w) => a + w, 0), floor = floorOf(P);
  const bands = ptBands(g.targets, leftPx, floor);
  gridDrawn = {targets: g.targets, left: leftPx, floor, key: JSON.stringify(bands)};
  const short = targetShort(g.targets), idx = new Map(P.points.map((p, i) => [p, i]));
  // (the square the keyboard is on: tabbed to, the others by the arrows; none yet, or not shown: the first)
  const r0 = g.rows[0], p0 = r0 && g.targets.map(t => r0.by[t]).find(p => p && p.slots.length), on = g.rows.some(r => g.targets.some(t => r.by[t] && app.ptFocus && app.ptFocus.startsWith(`${t}\t${r.by[t].slug}\t`)))
    ? app.ptFocus : p0 ? sqKey(p0.target, p0.slug, p0.slots[0].rep) : null;
  const offTip = t => { const o = (P.offline || {})[machineOf(t)]; return o ? `${o.state === 'disconnected' ? 'disconnected' : 'not connected'}${o.since ? ` since ${fmtWhen(o.since)}` : ''}` : ''; };
  // (a phone's cards: a table still to a screen reader, each value's name and each machine's before it, a tick's label: more
  // to tap; the one Select range begins at marked)
  const ph = isPhone(), role = r => ph ? ` role="${r}"` : '', named = l => ph ? ` data-l="${esc(l)}"` : '', full = t => [mT(machineOf(t)), short[t]].filter(Boolean).join(' ');
  const tick = (box, l = '') => ph ? `<label class="tk">${box}${l}</label>` : box, from = ph && app.ptRange && app.ptRange.from;
  const isFrom = (r, t, rep) => !!from && from.row === r.key && from.target === t && from.rep === rep ? ' from' : '';
  const cell = (r, t) => {
    const p = r.by[t];
    if (!p) return `<td class="pc none"${role('cell')}></td>`;
    const off = offTip(t), sq = x => `<i tabindex="${sqKey(p.target, p.slug, x.rep) === on ? 0 : -1}" class="${sqCls(x.state)}${app.ptChosen.has(sqKey(p.target, p.slug, x.rep)) ? ' on' : ''}${isFrom(r, t, x.rep)}${off && ['queued', 'running'].includes(x.state) ? ' stale' : ''}" data-sq="${idx.get(p)}:${x.rep}" title="${esc(slotTip(P, p, x, warmup) + (off && ['queued', 'running'].includes(x.state) ? `\n${off}, last known: ${x.state}` : ''))}"></i>`;
    const warm = p.slots.filter(x => x.warm), reps = p.slots.filter(x => !x.warm);
    return `<td class="pc${isFrom(r, t, null)}" data-pc="${idx.get(p)}"${role('cell')}${named(full(t))}${p.problem ? ` title="${esc(p.problem)}"` : ''}><span class="sqs">${warm.map(sq).join('')}${warm.length && reps.length ? '<span class="wsep" aria-hidden="true"></span>' : ''}${reps.map(sq).join('')}</span>${p.problem ? '<span class="cellerr">!</span>' : ''}</td>`;
  };
  const band = ts => {
    const ms = [];
    for (const t of ts) { const m = machineOf(t); if (ms.length && ms[ms.length - 1][0] === m) ms[ms.length - 1][1]++; else ms.push([m, 1]); }
    const firstOf = new Set(ts.filter((t, i) => !i || machineOf(ts[i - 1]) !== machineOf(t)));
    const head = `<colgroup>${left.map(w => `<col style="width:${w}px">`).join('')}${ts.map(t => `<col${firstOf.has(t) ? ' class="m1"' : ''}>`).join('')}</colgroup>
      <thead${role('rowgroup')}><tr${role('row')}><th class="ck" rowspan="2"${role('columnheader')}>${tick(ptTick(sqKeysOf(g.rows.flatMap(r => ts.map(t => r.by[t]).filter(Boolean))), 'data-ptall title="Choose every repeat shown (or none)" aria-label="every repeat shown"'), 'all')}</th>${g.names.map(k => `<th class="vcol" rowspan="2">${esc(valueTitle(k))}</th>`).join('')}${ms.map(([m, k]) => `<th class="mh" colspan="${k}">${esc(mT(m))}</th>`).join('')}</tr>
      <tr${role('row')}>${ts.map(t => { const c = P.by_target[t] || {}, off = offTip(t); return `<th class="eh" data-t="${esc(t)}"${role('columnheader')} title="${esc([tT(t), ...Object.entries(c).map(([k, v]) => `${v} ${k}`), off].filter(Boolean).join('\n'))}"><span class="el">${tick(ptTick(sqKeysOf(g.rows.map(r => r.by[t]).filter(Boolean)), `data-ptcol="${esc(t)}" title="Choose every repeat on ${esc(tT(t))} shown (or none)" aria-label="${esc(`choose every repeat on ${tT(t)}`)}"`), ph ? esc(full(t)) : '')}${ph ? '' : esc(short[t] || '')}</span>${off ? `<span class="badge s-disconnected">${esc(off)}</span>` : ''}</th>`; }).join('')}</tr></thead>`;
    const body = g.rows.map((r, i) => `<tr${isFrom(r, null, null) ? ' class="from"' : ''}${role('row')}><td class="ck"${role('cell')}>${tick(ptTick(sqKeysOf(g.targets.map(t => r.by[t]).filter(Boolean)), `data-ptrow="${i}" title="Choose this data point's repeats on every machine shown (or none)" aria-label="choose ${esc(r.slug)}"`))}</td>${g.names.map(k => `<td class="vals mono"${role('cell')}${named(valueTitle(k))}>${esc(g.texts[i][k])}</td>`).join('')}${ts.map(t => cell(r, t)).join('')}</tr>`).join('');
    return `<table class="runs fit pgrid"${ph ? ' role="table" data-nosort' : ''} aria-label="${esc(`the data points${bands.length > 1 ? ` on ${[...new Set(ts.map(machineOf))].map(mT).join(', ')}` : ''}: a row per data point, a column per machine, a square per repeat`)}">${head}<tbody${role('rowgroup')}>${body}</tbody></table>`;
  };
  return line + bar + bands.map((ts, i) => `${i ? `<div class="bandh">${[...new Set(ts.map(machineOf))].map(m => esc(mT(m))).join(' · ')}</div>` : ''}<div class="mband">${band(ts)}</div>`).join('');
}
// (the pane now narrower or wider than the bands drawn are for: drawn anew)
export function wirePointGrid() {
  const refit = () => {
    if (!gridDrawn || view !== 'run' || app.runTab !== 'points' || !document.querySelector('#run-view table.pgrid')) return;
    if (JSON.stringify(ptBands(gridDrawn.targets, gridDrawn.left, gridDrawn.floor)) !== gridDrawn.key) renderRun();
  };
  const v = document.querySelector('#run-view');
  if (v) new ResizeObserver(refit).observe(v);
  window.addEventListener('resize', refit);
  onPhone(() => { app.ptRange = null; if (view === 'run') renderRun(); });  // (its cards, the bars at its bottom; a table again)
  shortcut('Escape', () => view === 'run' && app.runTab === 'points' && isPhone() && !!app.ptRange, () => { app.ptRange = null; renderRun(); });
  let before = new Set(), onSq = false;  // (the choice before a first click; whether that click was on a square or a cell)
  v.addEventListener('click', ev => {
    if (view !== 'run' || app.runTab !== 'points') return;
    if (ev.detail === 2 && !ev.shiftKey && onSq && !(isPhone() && byFinger()) && openPoint(before)) return;  // (two quick taps on a phone: two squares; a double click on a square or a cell: its data point's tab; the grid is drawn anew between the clicks, no dblclick; elsewhere: nothing)
    if (ev.detail === 1) { before = new Set(app.ptChosen); onSq = !!ev.target.closest('table.pgrid .q[data-sq], table.pgrid td.pc[data-pc]'); }
    const rm = ev.target.closest('[data-pwrm]');
    if (rm) {  // (a condition gone: any value of it again)
      app.ptWhere = {...app.ptWhere}; delete app.ptWhere[rm.dataset.pwrm]; ptAdding = null;
      renderRun();
      const a = document.getElementById('pt-add'); if (a) a.focus();
      return;
    }
    if (ptClick(ev)) renderRun();
  });
  v.addEventListener('change', ev => {
    if (view !== 'run' || app.runTab !== 'points') return;
    if (ev.target.id === 'pt-add' && ev.target.value) {  // (its boxes; a condition once one is ticked)
      ptAdding = {study: app.runSel, name: ev.target.value};
      renderRun();
      const x = document.getElementById('pt-w-' + ptAdding.name);
      if (x) { x.open = true; x.querySelector('summary').focus(); }
      return;
    }
    const w = ev.target.dataset && ev.target.dataset.pwv;
    if (w !== undefined) {
      const on = [...v.querySelectorAll(`[data-pwv="${CSS.escape(w)}"]:checked`)].map(x => x.value);
      app.ptWhere = {...app.ptWhere, [w]: on};
      if (!on.length) delete app.ptWhere[w];
      ptAdding = on.length ? null : {study: app.runSel, name: w};  // (none: no condition, its boxes still there)
      renderRun();
      return;
    }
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
  else if (box && isPhone() && app.ptRange) rangeTap(g, {row: g.rows[+box.dataset.ptrow].key, target: null, rep: null});
  else if (box) {
    const i = +box.dataset.ptrow, j = ev.shiftKey && app.ptLast ? g.rows.findIndex(r => r.key === app.ptLast.row) : -1;
    chooseSqs(sqKeysOf((j < 0 ? [g.rows[i]] : g.rows.slice(Math.min(i, j), Math.max(i, j) + 1)).flatMap(r => g.targets.map(x => r.by[x]).filter(Boolean))), box.checked);
    app.ptLast = {row: g.rows[i].key, target: null, rep: null};
  } else if (!box) {
    const sq = at.dataset.sq, p = P.points[+(sq ?? at.dataset.pc).split(':')[0]], rep = sq ? +sq.split(':')[1] : null;
    if (!p) return false;
    const here = {row: p.key, target: p.target, rep};
    if (rep) app.ptFocus = sqKey(p.target, p.slug, rep);  // (the keyboard goes on from there)
    if (isPhone() && app.ptRange) { rangeTap(g, here); return true; }
    if (ev.shiftKey && app.ptLast && app.ptLast.target) chooseSqs(rectKeys(g, app.ptLast, here), true);
    else chooseSqs(rep ? [sqKey(p.target, p.slug, rep)] : sqKeysOf([p]));
    app.ptLast = here;
  }
  return true;
}
// a tap while a phone's Select range is on: the first, marked; the last: all between them chosen (as Shift does it), the
// mode ended. (The first no longer shown: this one is)
function rangeTap(g, here) {
  const keys = app.ptRange.from ? rangeKeys(g, app.ptRange.from, here) : [];
  if (!keys.length) { app.ptRange = {from: here}; return; }
  chooseSqs(keys, true);
  app.ptRange = null; app.ptLast = here;
}
// the repeats of a Run: those with an attempt of it
const keysOfCollect = (P, id) => P.points.flatMap(p => p.slots.filter(x => [x.attempt, x.newest, ...(x.attempts || [])].some(a => a && (P.attempts[a] || {}).collect === id)).map(x => sqKey(p.target, p.slug, x.rep)));
