// The Runs tab's table: a row per point, a column per target, a cell each (runs/cell.js); the others of a cell opened below
// its row; the runs no longer in the study below it. It fits the page, never sideways: the machine over its environments by
// their shortest names, the values the same in every point in the line above it (matrixLine), the cells wrapping; a column
// no narrower than COL_FLOOR, else bands of whole machines under one another, each a table of its own with the same rows.
// Its ticks choose cells (a cell's, a row's, a column's, all), and runs of a cell's others (runs/chosen.js); the list's too
// (runs/list.js: the same ticks, a row a cell)
import {app} from '../app.js';
import {buildsT, shownNames, shownVal} from '../lib/names.js';
import {isFailed} from '../lib/load.js';
import {valText} from '../lib/util.js';
import {view} from '../nav.js';
import {batchShown} from './batches.js';
import {cellItem, chooseCells, chooseRun, isRunChosen, rectOf} from './chosen.js';
import {buildsByPoint, ofBatch, pointRows} from './facts.js';
import {listCells, listRange} from './list.js';
import {machineOf} from './glance.js';
import {chosenKept} from './study.js';
import {renderRun} from './view.js';
const COL_FLOOR = 110;  // (px: a tick and the widest badge, 'submission failed', fit)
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
function matrixOf(study) {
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
// (the room the targets' columns have, px: the pane's less the left columns; its pane not drawn yet, or hidden: about the window's)
export function roomOf(left) {
  const v = typeof document === 'undefined' ? null : document.querySelector('#run-view .detail.sv') || document.querySelector('#run-view');
  const w = v && v.clientWidth ? v.clientWidth - 30 : (typeof innerWidth === 'number' ? innerWidth : 1440) - 340;
  return w - left - 2;
}
// the cells of rows on targets ([target, point]), those there; a tick of them: ticked when all are chosen, some: data-some
// (made indeterminate once drawn: runs/view.js)
export const cellsIn = (rows, ts) => rows.flatMap(row => ts.filter(t => row.by[t]).map(t => [t, row.slug]));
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
