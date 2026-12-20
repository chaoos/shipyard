// The Runs tab's table: a row per point, a column per target, a cell each (runs/cell.js); the others of a cell opened below
// its row; the runs no longer in the study below it. It fits the page, never sideways: the machine over its environments by
// their shortest names, the values the same in every point in the line above it (matrixLine), the cells wrapping; a column
// no narrower than COL_FLOOR, else bands of whole machines under one another, each a table of its own with the same rows.
// Its ticks choose cells (a cell's, a row's, a column's, all), and runs of a cell's others (runs/chosen.js); the list's too
// (runs/list.js: the same ticks, a row a cell)
import {app} from '../app.js';
import {buildsT, instT, mT, shownNames, shownVal, tT, valueTitle} from '../lib/names.js';
import {isFailed} from '../lib/load.js';
import {esc, valText} from '../lib/util.js';
import {view} from '../nav.js';
import {giveBtn} from './assume.js';
import {batchShown} from './batches.js';
import {olderHtml, olderKey, pointCell, runLink, runTick, runTip, stateHtml, valuesHtml} from './cell.js';
import {cellItem, chooseCells, chooseRun, isRunChosen, rectOf} from './chosen.js';
import {machineBadge, machineText} from './chips.js';
import {batchText, buildsByPoint, ofBatch, pointRows, setAside} from './facts.js';
import {fetchBtn} from './fetch.js';
import {listCells, listRange} from './list.js';
import {machineOf, targetShort} from './glance.js';
import {chosenKept} from './study.js';
import {onFilter, renderRun} from './view.js';
const COL_FLOOR = 110;  // (px: a tick and the widest badge, 'submission failed', fit)
const TICK = 26;  // (px: the column of the points' ticks)
// The targets in bands of whole machines, as many in a band as room (px) has columns of floor px for: in the order of their
// machines (a machine's own together); a machine with more environments than that alone: in bands of its own
export function bandsOf(targets, room, floor = COL_FLOOR) {
  const fit = Math.max(1, Math.floor(room / floor)), by = new Map(), bands = [];
  for (const t of targets) { const m = machineOf(t); if (!by.has(m)) by.set(m, []); by.get(m).push(t); }
  let band = [];
  for (const ts of by.values()) {
    if (band.length && band.length + ts.length > fit) { bands.push(band); band = []; }
    if (ts.length <= fit) { band.push(...ts); continue; }
    for (let i = 0; i < ts.length; i += fit) bands.push(ts.slice(i, i + fit));
  }
  return band.length || !bands.length ? [...bands, band] : bands;
}
// Of the rows' values (each row's text of each name): those the same in every row ([name, text]) and the names that vary
function sameOf(texts, names) {
  const same = [], vary = [];
  for (const n of names) { const v = new Set(texts.map(t => t[n])); if (texts.length && v.size === 1) same.push([n, texts[0][n]]); else vary.push(n); }
  return {same, vary};
}
// (a left column's width, px: its widest text, of the header and its values; long ones wrap)
export const colPx = (head, texts, mono = true) => Math.min(220, Math.ceil(Math.max(head.length * 7, ...texts.map(t => String(t).length * (mono ? 7.3 : 6.9)))) + 14);
// what the table shows of the study (of the Try or Run shown, of the machine chosen): its rows, columns, what is the same
export function matrixOf(study) {
  const b = batchShown(study), d = ofBatch(study, b);
  const every = [...new Set(d.runs.map(r => r.target))], targets = every.filter(t => !app.runOn || t === app.runOn), axes = Object.keys(d.axes);
  const all = pointRows(d.runs), rows = all.filter(row => targets.some(t => row.by[t]));
  const one = d.one_run || [], names = (axes.length ? axes : shownNames(Object.keys((d.runs[0] || {}).values || {}))).filter(n => !one.includes(n));
  const builds = buildsByPoint(study);  // (run groups, and builds in runs of their own: which a row is of)
  const texts = rows.map(row => Object.fromEntries(names.map(n => [n, row.r.values[n] === undefined ? '' : valText(shownVal(n, row.r.values[n]))])));
  const {same, vary} = rows.length > 1 ? sameOf(texts, names) : {same: [], vary: names};  // (of one point: its values in its row)
  const pts = rows.map(row => Object.keys(row.r.have || {}).filter(Boolean).length || 1), bTexts = builds ? rows.map(row => buildsT(builds.get(row.slug))) : [];
  const onePts = one.length && rows.length && new Set(pts).size === 1 ? pts[0] : 0;  // (each run as many: said above)
  const oneBuild = builds && rows.length > 1 && new Set(bTexts).size === 1 ? bTexts[0] : null;
  return {b, d, every, targets, all, rows, one, names: vary, same, texts, pts, onePts, builds: oneBuild === null ? builds : null, bTexts, oneBuild};
}
const oneTipOf = one => `In one run (What varies): ${one.join(', ')}. Each run goes through all their values, each a point of the results:`;
// The line above the table: the machine shown (of several), what is the same in every point shown, how many points a run does
export function matrixLine(study) {
  const s = matrixOf(study), said = [];
  if (s.same.length) said.push(`${s.same.map(([n, v]) => `<span class="mono">${esc(valueTitle(n))}</span> ${esc(v)}`).join(' · ')} in every point`);
  if (s.oneBuild) said.push(`builds ${esc(s.oneBuild)}`);
  if (s.onePts) said.push(`<span title="${esc(oneTipOf(s.one))}">each run does ${s.onePts} point${s.onePts > 1 ? 's' : ''}: <span class="mono">${esc(s.one.join(', '))}</span></span>`);
  const on = s.every.length > 1 || (app.runOn && !s.targets.length) ? onFilter(s.all.flatMap(row => Object.keys(row.by).map(target => ({target}))), 'points') : '';
  return `${on}${said.length ? `<span class="meta tnote" id="run-same">${said.join(' · ')}</span>` : ''}`;
}
// (the room the targets' columns have, px: the pane's less the left columns; its pane not drawn yet, or hidden: about the window's)
export function roomOf(left) {
  const v = typeof document === 'undefined' ? null : document.querySelector('#run-view .detail.sv') || document.querySelector('#run-view');
  const w = v && v.clientWidth ? v.clientWidth - 30 : (typeof innerWidth === 'number' ? innerWidth : 1440) - 340;
  return w - left - 2;
}
// the cells of rows on targets ([target, point]), those there; a tick of them: ticked when all are chosen, some: data-some
// (made indeterminate once drawn: runs/view.js)
export const cellsIn = (rows, ts) => rows.flatMap(row => ts.filter(t => row.by[t]).map(t => [t, row.slug]));
export function tickOf(cells, attrs) {
  const k = cells.filter(([t, p]) => app.runChosen.has(cellItem(t, p))).length;
  return `<input type="checkbox" ${attrs}${cells.length && k === cells.length ? ' checked' : ''}${k && k < cells.length ? ' data-some' : ''}${cells.length ? '' : ' disabled'}>`;
}
// A tick clicked, a cell without a run clicked, or one with a run Ctrl/Cmd-clicked (of the list: its row): chosen or not
// (Shift: from the last one clicked, a rectangle of cells, the list's in its order, or the rows between); false: none of
// these (the click goes on)
export function matrixChoose(ev) {
  const t = ev.target, d = app.runData, box = t.closest('input[data-csel], input[data-ptsel], input[data-ptsel-all], input[data-colsel], input[data-rsel]');
  const td = t.closest('td[data-ct], tr[data-ct]'), tr = !box && !td && t.closest('#rt tr.rc[data-rid]'), mod = ev.ctrlKey || ev.metaKey;
  const free = !t.closest('a, button, input, select, summary, [role=button], .stepsb');  // (not a link, a button, a badge that opens what it is of)
  if (!d || isFailed(d) || !(box || td && free && (mod || ev.shiftKey || !td.dataset.rid) || tr && free && mod)) return false;
  if (!box) ev.preventDefault();
  const s = matrixOf(d), slugs = s.rows.map(row => row.slug), sel = app.runChosen;
  if (box && box.dataset.rsel !== undefined || tr) {
    const id = +(box ? box.dataset.rsel : tr.dataset.rid);
    chooseRun(sel, id, box ? box.checked : !isRunChosen(sel, id));
  } else if (box && box.dataset.colsel !== undefined) chooseCells(sel, s.d, cellsIn(s.rows, [box.dataset.colsel]), box.checked);
  else if (box && box.dataset.ptselAll !== undefined) chooseCells(sel, s.d, cellsIn(s.rows, s.targets), box.checked);
  else if (box && box.dataset.ptsel !== undefined) {
    const p = box.dataset.ptsel, i = slugs.indexOf(p), j = ev.shiftKey && app.runPtLast != null ? slugs.indexOf(app.runPtLast) : -1;
    chooseCells(sel, s.d, cellsIn(j < 0 ? s.rows.filter(row => row.slug === p) : s.rows.slice(Math.min(i, j), Math.max(i, j) + 1), s.targets), box.checked);
    app.runPtLast = p;
  } else {  // (a cell: its tick, or itself)
    const c = [td.dataset.ct, td.dataset.cp], on = box ? box.checked : !sel.has(cellItem(...c)), from = app.runCellLast;
    chooseCells(sel, s.d, !ev.shiftKey || !from ? [c] : td.matches('tr') ? listRange(listCells(s.rows, s.targets, app.runFolded), from, c) : rectOf(slugs, s.targets, from, c), on);
    app.runCellLast = c;
  }
  chosenKept(); renderRun();
  return true;
}
let fitDrawn = null;  // ({targets, left, key}: the bands drawn last; the pane resized: drawn anew when they would be others)
export function runsTable(study) {
  const s = matrixOf(study), {b, d, targets, rows, one, names, builds} = s;
  if (b && !d.runs.length) return goneHtml(d);  // (a batch of runs the study no longer has)
  const short = targetShort(targets), oneTip = oneTipOf(one);
  const left = [TICK, ...builds ? [colPx('builds', s.bTexts, false)] : [], ...names.map(n => colPx(valueTitle(n), s.texts.map(t => t[n]))),
    ...one.length && !s.onePts ? [colPx('points', s.pts.map(k => `${k} × ${one.join(', ')}`))] : []];  // (px: the tick's, the values')
  const leftPx = left.reduce((a, w) => a + w, 0), bands = targets.length ? bandsOf(targets, roomOf(leftPx)) : [[]];
  fitDrawn = {targets, left: leftPx, key: JSON.stringify(bands)};
  const allTick = tickOf(cellsIn(rows, targets), 'data-ptsel-all title="Choose every cell shown (or none)" aria-label="every cell"');
  const band = ts => {
    const cols = left.length + ts.length, ms = [];
    for (const t of ts) { const m = machineOf(t); if (ms.length && ms[ms.length - 1][0] === m) ms[ms.length - 1][1]++; else ms.push([m, 1]); }
    const firstOf = new Set(ts.filter((t, i) => !i || machineOf(ts[i - 1]) !== machineOf(t)));
    const head = `<colgroup>${left.map(w => `<col style="width:${w}px">`).join('')}${ts.map(t => `<col${firstOf.has(t) ? ' class="m1"' : ''}>`).join('')}</colgroup>
      <thead><tr><th class="ck" rowspan="2">${allTick}</th>${builds ? '<th class="vcol" rowspan="2" title="The builds a run of the point runs: those of its run group, or one alone (Settings → What runs where)">builds</th>' : ''}${names.map(n => `<th class="vcol" rowspan="2">${esc(valueTitle(n))}</th>`).join('')}${one.length && !s.onePts ? `<th class="vcol" rowspan="2" title="${esc(oneTip)}">points</th>` : ''}${ms.map(([m, k]) => `<th class="mh" colspan="${k}">${esc(mT(m))}</th>`).join('')}</tr>
      <tr>${ts.map(t => { const ma = (d.machines || {})[t]; return `<th class="eh" data-t="${esc(t)}" data-sortas="${esc(tT(t))}" title="${esc(tT(t) + (ma ? '\n' + machineText(ma) : ''))}"><span class="el">${tickOf(cellsIn(rows, [t]), `data-colsel="${esc(t)}" title="Choose every point on ${esc(tT(t))} (or none)" aria-label="${esc(`choose every point on ${tT(t)}`)}"`)}${esc(short[t] || '')}</span>${ma ? machineBadge(ma) : ''}</th>`; }).join('')}</tr></thead>`;
    const body = rows.map((row, i) => { const of = Object.keys(row.r.have || {}).filter(Boolean); return `<tr><td class="ck">${tickOf(cellsIn([row], targets), `data-ptsel="${esc(row.slug)}" title="Choose this point on every machine shown (or none): the buttons above act on the chosen" aria-label="choose ${esc(row.slug)}"`)}</td>
      ${builds ? `<td class="vals">${esc(s.bTexts[i])}</td>` : ''}${names.map(n => `<td class="vals mono">${esc(s.texts[i][n])}</td>`).join('')}${one.length && !s.onePts ? `<td class="meta" data-sort="${of.length || 1}" title="${esc(of.length ? oneTip + '\n' + of.join('\n') : row.slug)}">${of.length || 1} × <span class="mono">${esc(one.join(', '))}</span></td>` : ''}
      ${ts.map(t => pointCell(d, t, row)).join('')}</tr>${ts.filter(t => row.by[t] && row.by[t].runs.length > 1 && app.runOlder.has(olderKey(t, row.slug))).map(t => `<tr class="older" data-under><td colspan="${cols}">${olderHtml(d, t, row, b)}</td></tr>`).join('')}`; }).join('');
    // (sorted by a column's header, a band would no longer have its rows in the others' order: bands are not)
    return `<table class="runs fit" role="grid" aria-multiselectable="true" aria-label="${esc(`the runs${bands.length > 1 ? ` on ${[...new Set(ts.map(machineOf))].map(mT).join(', ')}` : ''}: a row per point, a column per machine`)}"${bands.length > 1 ? ' data-nosort' : ''}>${head}<tbody>${body}${ts.length ? '' : `<tr><td colspan="${cols}" class="meta">No runs${b ? ` of ${batchText(b)}` : ''} on ${esc(tT(app.runOn))} · <a href="#" data-run="clearon">every machine</a></td></tr>`}</tbody></table>`;
  };
  return bands.map((ts, i) => `${i ? `<div class="bandh">${[...new Set(ts.map(machineOf))].map(m => esc(mT(m))).join(' · ')}</div>` : ''}<div class="mband">${band(ts)}</div>`).join('') + goneHtml(d);
}
// (the pane now narrower or wider than the bands drawn are for: drawn anew; by the window, the list beside it, the view shown)
export function wireRunsFit() {
  const refit = () => {
    if (!fitDrawn || view !== 'run' || app.runTab !== 'runs' || !document.querySelector('#run-view table.runs.fit')) return;
    if (JSON.stringify(fitDrawn.targets.length ? bandsOf(fitDrawn.targets, roomOf(fitDrawn.left)) : [[]]) !== fitDrawn.key) renderRun();
  };
  const v = document.querySelector('#run-view');
  if (v) new ResizeObserver(refit).observe(v);
  window.addEventListener('resize', refit);
}
// the runs kept that are not the study's now (a point, machine or run group it no longer has): apart, each with why
export function goneHtml(d) {
  const g = d.gone || [];
  if (!g.length) return '';
  return `<div class="subhead" style="margin-top:14px">Runs no longer in the study (${g.length}${(n => n ? `, ${n} of them not to count` : '')(g.filter(setAside).length)}) <span class="help">runs of a point, a machine or a run group the study does not have now (it changed since they ran, e.g. a value was added that they were given none of): not in results.csv (Results, Post-process and Plot take them when chosen there: Data); click one for its output, its files and Delete. The study as it is now: <b>Run…</b></span>${giveBtn(g)}${fetchBtn(g)}</div>
    <div class="mband"><table class="runs gone"><tr><th class="ck"></th><th>machine</th><th>point</th><th>run</th><th>state</th><th>why it is not in the study now</th></tr>
    ${g.map(r => (on => `<tr class="rc${app.runPick === r.run.id ? ' sel' : ''}${on ? ' chosen' : ''}" data-rid="${r.run.id}" title="${esc(runTip(r.run))}">${runTick(r.run, on)}<td>${esc(tT(r.target))}</td><td class="mono" title="${esc(Object.entries(r.values || {}).map(([k, v]) => `${k} = ${valText(v)}`).join('\n'))}">${esc(r.slug)}${r.run.points ? ` <span class="meta">(${r.run.points.length} points)</span>` : ''}${String(r.variant || '').includes('|') ? `<div class="meta">${esc(instT(r.variant))}</div>` : ''}</td><td>${runLink(r)}</td><td>${stateHtml(r)}${valuesHtml(r)}</td><td class="meta">${esc(r.gone)}</td></tr>`)(isRunChosen(app.runChosen, r.run.id))).join('')}</table></div>`;
}
