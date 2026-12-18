// The commands for the chosen on Runs (runs/chosen.js), each in its place in the bar (runs/cmdbar.js): of the chosen what
// each acts on, how many, and what it leaves out and why (with the command that fits those instead). Of the plan only
import {canAccept} from './accept.js';
import {lacksOf} from './assume.js';
import {cellKind, copyingBack} from './cell.js';
import {RUN_FAILED, acceptedOf, batchOf, countOff, fetching, isShort, toRun} from './facts.js';
import {UNDER_WAY} from './study.js';
// What a chosen item is (cellKind's letters): of its run (G: no longer in the study), else of its cell as it was chosen (to
// run, never run, cannot run), not of a run shown there since
const itemKind = it => it.r ? cellKind(it.r) : cellKind({...it.c, runs: []});
// why one is left out, in words (the command that fits it, where there is one)
const WHY = {
  gone: 'no longer in the study', busy: 'under way (Cancel first)', copying: 'its files being copied back (a moment)',
  T: 'to run: nothing ran (Run…)', N: 'never run: nothing ran', P: 'cannot run: nothing ran', ran: 'a run: Try again runs it anew',
  full: 'already has its runs', never: 'never run there', problem: 'cannot run', notbusy: 'not under way', counts: 'counts already',
  off: 'not to count already', failed: 'failed or cancelled: does not count anyway', current: 'not outdated',
  notacc: 'not accepted as current', short: 'lacks a value (Give a value…)', nomiss: 'misses no files', fetching: 'its files being fetched', novalue: 'lacks no value',
  nevered: 'never run already', notnever: 'not caught by a rule'};
const isNever = it => !!(it.c ? it.c.never : it.r.never);
// (of an item without a run: why a command of runs leaves it out)
const ran = (it, k, f) => !it.r ? k : f(it.r.run);
// Each command: why it leaves an item out ('' it acts on it); 'cell': it acts on the item's point on its machine, else on its run
const RULES = {
  run: [(it, k) => !it.c ? (k === 'G' ? 'gone' : 'ran') : it.c.todo.some(toRun) ? '' : isNever(it) ? 'never' : it.c.todo.some(t => t.problem) ? 'problem' : 'full', 'cell'],
  try: [(it, k) => k === 'G' ? 'gone' : k === 'U' ? 'busy' : isNever(it) ? 'never' : k === 'P' ? 'problem' : '', 'cell'],
  again: [(it, k) => ran(it, k, x => k === 'G' ? 'gone' : UNDER_WAY.includes(x.state) ? 'busy' : copyingBack(x) ? 'copying' : it.r.problem ? 'problem' : it.r.never ? 'never' : '')],
  cancel: [it => it.r && UNDER_WAY.includes(it.r.run.state) ? '' : 'notbusy'],
  count: [(it, k) => ran(it, k, x => RUN_FAILED.includes(x.state) ? 'failed' : countOff(it.r) ? '' : 'counts')],
  nocount: [(it, k) => ran(it, k, x => RUN_FAILED.includes(x.state) ? 'failed' : countOff(it.r) ? 'off' : '')],
  accept: [(it, k) => ran(it, k, x => canAccept(it.r) ? '' : RUN_FAILED.includes(x.state) ? 'failed' : isShort(it.r) ? 'short' : 'current')],
  unaccept: [(it, k) => ran(it, k, () => acceptedOf(it.r) ? '' : 'notacc')],
  fetch: [(it, k) => ran(it, k, x => fetching(x) ? 'fetching' : x.fetchable ? '' : 'nomiss')],
  give: [(it, k) => ran(it, k, () => isShort(it.r) && Object.keys(lacksOf(it.r)).length ? '' : 'novalue')],  // (one given a value already: Change… in its view)
  never: [(it, k) => k === 'G' ? 'gone' : isNever(it) ? 'nevered' : '', 'cell'],
  rules: [it => isNever(it) ? '' : 'notnever', 'cell'],
  delete: [(it, k) => ran(it, k, x => UNDER_WAY.includes(x.state) ? 'busy' : copyingBack(x) || fetching(x) ? 'copying' : '')],
  open: [(it, k) => ran(it, k, () => '')],
};
// The chosen items (resolveChosen's, a run chosen twice once) as each command takes them: {n: how many are chosen, of: {cmd:
// {n, ids (the runs it acts on), cells ([target, point]), its (those items), left: [[why, how many]]}}}
export function bulkOf(items) {
  const seen = new Set(), all = items.filter(it => { const u = it.r ? `r${it.r.run.id}` : it.k; return !seen.has(u) && seen.add(u); });
  const of = {};
  for (const [cmd, [why, cell]] of Object.entries(RULES)) {
    const units = new Set(), left = new Map(), o = of[cmd] = {n: 0, ids: [], cells: [], its: [], left: []};
    for (const it of all) {
      const k = itemKind(it), w = why(it, k);
      if (w) { const t = WHY[w] || WHY[k]; left.set(t, (left.get(t) || 0) + 1); continue; }
      o.its.push(it);
      const u = cell ? `${it.t} ${it.p}` : it.r.run.id;
      if (units.has(u)) continue;
      units.add(u);
      if (cell) o.cells.push([it.t, it.p]); else o.ids.push(it.r.run.id);
    }
    o.n = units.size; o.left = [...left];
  }
  return {n: all.length, of};
}
// 'Left out: 2 of the 7 chosen: 1 under way (Cancel first) · 1 to run …'; '' none
export const leftText = (o, n) => {
  const m = o.left.reduce((a, [, k]) => a + k, 0);
  return m ? `${m} of the ${n} chosen: ${o.left.map(([w, k]) => `${k} ${w}`).join(' · ')}` : '';
};
// a command that acts on none of them, why: 'None of the 7 chosen is outdated'
const NONE = {run: 'is to run', try: 'can be tried', again: 'can run again', cancel: 'is under way', count: 'is set not to count', nocount: 'counts',
  accept: 'is outdated', unaccept: 'is accepted as current', fetch: 'misses files', give: 'lacks a value', never: 'can be set never to run', rules: 'is never run',
  delete: 'has a run to delete', open: 'ran'};
export const noneText = (cmd, o, n) => !n ? 'None of the chosen is shown here' : n === 1 ? `The one chosen: ${o.left.length ? o.left[0][0] : 'not for this'}` : `None of the ${n} chosen ${NONE[cmd]}${o.left.length > 1 ? ` (${o.left.map(([w, k]) => `${k} ${w}`).join(' · ')})` : ''}`;
// Try again or Run again: of runs all of Tries a Try, else a Run (runs/submit.py); its: the items it acts on
export const againKind = (d, its) => its.length && its.every(it => (batchOf(d, it.r.run) || {}).kind === 'try') ? 'Try' : 'Run';
