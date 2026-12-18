// The runs and cells chosen on Runs, by their ticks: what the commands act on. An item: a cell, 'c:TARGET POINT', with the id
// of the run it showed when chosen (its commands act on that one, not on a newer one shown later; none: it stands for its
// point there), or a run, 'r:ID' (of a cell's others, or no longer in the study). Kept per study in this browser tab
// (sessionStorage), through a reload, after a command; dropped once deleted or no longer in the study; cleared by 'clear' only
import {MIXED, NEVER, countEntries, mixedSteps, pointOf, pointRows, runStateLabel, shownOf} from './facts.js';
export const cellItem = (target, slug) => `c:${target} ${slug}`;
const runKey = id => `r:${id}`;
const shownId = c => c && c.runs.length ? shownOf(c.runs).run.id : null;  // (the run a cell shows: the one that counts, else the newest)
// the cells of a plan, by their keys
function cellsOf(d) {
  const m = new Map();
  for (const row of pointRows(d.runs)) for (const [t, c] of Object.entries(row.by)) m.set(cellItem(t, row.slug), c);
  return m;
}
// cells ([target, point]) chosen, each with the run it shows in d (the table's: of the Try or Run shown), or not; one chosen
// already keeps its run
export function chooseCells(sel, d, cells, on) {
  const there = cellsOf(d);
  for (const [t, p] of cells) {
    const k = cellItem(t, p), c = there.get(k);
    if (!on) sel.delete(k); else if (c && !sel.has(k)) sel.set(k, {t, p, id: shownId(c)});
  }
}
export const chooseRun = (sel, id, on) => on ? sel.set(runKey(id), {id}) : sel.delete(runKey(id));
export const isRunChosen = (sel, id) => sel.has(runKey(id));
// The chosen as they are in the plan d (shown: the cells as the table shows them, of the Try or Run shown): items [{k, r (the
// run it stands for, or null), c (a cell's), t, p (its target and point)}]; gone: the keys of those deleted or no longer in the study; newer: of the chosen
// cells, those that show another run now than they were chosen with (a poll, a command)
export function resolveChosen(sel, d, shown = d) {
  const runs = new Map([...d.runs, ...(d.gone || [])].filter(r => r.run).map(r => [r.run.id, r]));
  const cells = cellsOf(d), now = shown === d ? cells : cellsOf(shown), items = [], gone = [], newer = [];
  for (const [k, v] of sel) {
    if (k.startsWith('r:')) { const r = runs.get(v.id); if (r) items.push({k, r, c: null, t: r.target, p: pointOf(r)}); else gone.push(k); continue; }
    const c = cells.get(k);
    if (!c || (v.id != null && !runs.has(v.id))) { gone.push(k); continue; }
    items.push({k, r: v.id != null ? runs.get(v.id) : null, c, t: v.t, p: v.p});
    const id = shownId(now.get(k));
    if (id != null && id !== v.id) newer.push(k);
  }
  return {items, gone, newer};
}
// a cell chosen anew with the run it shows now (newer, of resolveChosen)
export function chooseShown(sel, d, keys) {
  const there = cellsOf(d);
  for (const k of keys) { const v = sel.get(k), id = shownId(there.get(k)); if (v && id != null) sel.set(k, {...v, id}); }
}
// an entry of the plan (a run, or one to run, of d.runs or d.gone) one of the chosen is: its run chosen, or its cell with that
// run; one to run of a cell chosen
export function chosenIn(sel, r) {
  if (r.run && sel.has(runKey(r.run.id))) return true;
  const v = sel.get(cellItem(r.target, pointOf(r)));
  return !!v && (!r.run || v.id === r.run.id);
}
// how many are chosen (a run chosen twice counts once) and what they are, the most pressing first: [[what, n]]
export function chosenSum(items) {
  const seen = new Set(), by = {};
  let n = 0;
  for (const {r, c} of items) {
    const x = r && r.run;
    if (x && seen.has(x.id)) continue;
    if (x) seen.add(x.id);
    const s = x ? (mixedSteps(x) ? MIXED : x.state) : c.never ? NEVER : c.todo.some(t => t.problem) ? 'problem' : 'new';
    by[s] = (by[s] || 0) + 1; n++;
  }
  return {n, by: countEntries(by).map(([s, k]) => [s === 'problem' ? 'cannot run' : runStateLabel(s), k])};
}
// the cells of a rectangle, from cell a to b ([target, point]), of the table's points and targets in their order
export function rectOf(points, targets, a, b) {
  const [p0, p1] = [points.indexOf(a[1]), points.indexOf(b[1])].sort((x, y) => x - y), [t0, t1] = [targets.indexOf(a[0]), targets.indexOf(b[0])].sort((x, y) => x - y);
  if (p0 < 0 || t0 < 0) return [b];
  return points.slice(p0, p1 + 1).flatMap(p => targets.slice(t0, t1 + 1).map(t => [t, p]));
}
// kept per study in this browser tab
const STORE = 'shipyard.chosen.';
export function chosenLoad(study) {
  try { return new Map(JSON.parse(sessionStorage.getItem(STORE + study) || '[]')); } catch { return new Map(); }
}
export function chosenSave(study, sel) {
  try { if (sel.size) sessionStorage.setItem(STORE + study, JSON.stringify([...sel])); else sessionStorage.removeItem(STORE + study); } catch { }
}
