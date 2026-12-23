// Choosing on the grid of data points (app.ptChosen: the squares chosen, sqKey each): a square (a click), a cell (a click
// beside its squares: all its repeats), a row's, a column's or all those shown (their ticks), by state (a chip above the grid),
// by Run (its select); Shift: from the last one clicked a rectangle (rows × machines × repeats). What is chosen stays when
// the filter hides it (said in the bar). Kept for the browser tab (as Runs' choice: thousands of squares do not fit a URL);
// those no longer the study's dropped, said once
import {app} from '../app.js';
import {toast} from '../lib/toast.js';
import {sqKey} from './facts.js';
const KEY = name => `shipyard:ptchosen:${name}`;
export function ptChosenLoad(name) {
  try { return new Set(JSON.parse(sessionStorage.getItem(KEY(name)) || '[]')); } catch { return new Set(); }
}
export function ptChosenSave() {
  try { if (app.ptChosen.size) sessionStorage.setItem(KEY(app.runSel), JSON.stringify([...app.ptChosen])); else sessionStorage.removeItem(KEY(app.runSel)); } catch { }
}
// the chosen as [[data point, slot]] of the points view (P); those not in it: gone
export function chosenOf(P) {
  const out = [];
  if (!app.ptChosen.size) return out;
  for (const p of P.points) for (const x of p.slots) if (app.ptChosen.has(sqKey(p.target, p.slug, x.rep))) out.push([p, x]);
  return out;
}
// (of a points view worked out: the chosen it does not have dropped, said)
export function ptChosenGone(P) {
  if (!app.ptChosen.size) return;
  const there = new Set(P.points.flatMap(p => p.slots.map(x => sqKey(p.target, p.slug, x.rep))));
  const gone = [...app.ptChosen].filter(k => !there.has(k));
  if (!gone.length) return;
  for (const k of gone) app.ptChosen.delete(k);
  ptChosenSave();
  toast(`${gone.length} chosen repeat${gone.length > 1 ? 's are' : ' is'} gone: deleted, or no longer in the study`, {kind: 'info'});
}
// the squares' keys of these data points' repeats (reps: of those only)
export const sqKeysOf = (ps, reps = null) => ps.flatMap(p => p.slots.filter(x => !reps || reps.includes(x.rep)).map(x => sqKey(p.target, p.slug, x.rep)));
// these chosen, or (all of them chosen already; on: as told) none of them
export function chooseSqs(keys, on = null) {
  const add = on ?? !keys.every(k => app.ptChosen.has(k));
  for (const k of keys) add ? app.ptChosen.add(k) : app.ptChosen.delete(k);
  ptChosenSave();
}
// a tick of these keys: ticked when all are chosen, some: data-some (made indeterminate once drawn)
export function ptTick(keys, attrs) {
  const k = keys.filter(x => app.ptChosen.has(x)).length;
  return `<input type="checkbox" ${attrs}${keys.length && k === keys.length ? ' checked' : ''}${k && k < keys.length ? ' data-some' : ''}${keys.length ? '' : ' disabled'}>`;
}
// Shift: the rectangle from the anchor ({row, target, rep}) to here, in the grid's rows and targets (all repeats between theirs)
export function rectKeys(g, from, to) {
  const ri = r => g.rows.findIndex(x => x.key === r), ti = t => g.targets.indexOf(t);
  const [r0, r1] = [ri(from.row), ri(to.row)].sort((a, b) => a - b), [t0, t1] = [ti(from.target), ti(to.target)].sort((a, b) => a - b);
  if (r0 < 0 || t0 < 0) return [];
  const reps = from.rep && to.rep ? [Math.min(from.rep, to.rep), Math.max(from.rep, to.rep)] : null;
  const ps = g.rows.slice(r0, r1 + 1).flatMap(r => g.targets.slice(t0, t1 + 1).map(t => r.by[t]).filter(Boolean));
  return ps.flatMap(p => p.slots.filter(x => !reps || (x.rep >= reps[0] && x.rep <= reps[1])).map(x => sqKey(p.target, p.slug, x.rep)));
}
// ... of a phone's Select range, from the first tapped to the last: whole data points when one of them is a data point's tick
export function rangeKeys(g, a, b) {
  if (a.target && b.target) return rectKeys(g, a, b);
  return rectKeys(g, {row: a.row, target: g.targets[0], rep: null}, {row: b.row, target: g.targets[g.targets.length - 1], rep: null});
}
