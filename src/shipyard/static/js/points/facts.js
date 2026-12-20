// A study of data points as the page has it (the server's points view: runs/pointsview.py): the states of its repeats, their
// order and words, the rows of the grid (a data point's values, of each target its data point there), the filter, what a
// square says. No DOM: the node harness tests it
import {cls, esc, fmtWhen} from '../lib/util.js';
// a repeat's states, in the order the counts and the bar give them (runs/repeats.py STATES)
export const P_STATES = ['collected', 'files missing', 'outdated', 'failed', 'not run', 'running', 'queued', 'to do', 'never run'];
const P_TIPS = {
  collected: 'its attempt that counts exited 0, its outputs are here and it is as it would run now',
  'files missing': 'its attempt exited 0, but an output of its step is not here (Fetch)',
  outdated: 'collected, but the step script, setup, an input file, the sbatch options or the build changed since',
  failed: 'its newest attempt failed: exit ≠ 0, out of memory, its time ran out, cancelled not by you, or its job was refused',
  'not run': 'its newest attempt never started: its warm-up failed, the job\'s time ran out before it, a node failed, or you cancelled it',
  running: 'its attempt runs now', queued: 'its attempt waits: for its job to start, or for the steps before it in the job',
  'to do': 'no attempt yet (or none that counts): Collect… takes it', 'never run': 'a rule of the study (Never run) leaves its data point out'};
export const isPoints = h => !!(h && h.data_points);  // (a study of data points: [[step]]; the others are of runs)
export const sqCls = st => 'q ' + cls(st);
// a repeat's state as a badge, what it means in its title
export const pBadge = (st, why = '') => `<span class="badge ${cls(st)}" title="${esc(`${st}: ${P_TIPS[st] || ''}${why ? `\n${why}` : ''}`)}">${esc(st)}</span>`;
// what a data point is on the whole (its tab's dot): the first of its repeats' states that needs looking at, else collected
const PT_FIRST = ['failed', 'files missing', 'outdated', 'not run', 'running', 'queued', 'to do', 'collected', 'never run'];
export const pointState = counts => PT_FIRST.find(k => (counts || {})[k]) || null;
// the rows of the grid: a data point's values (its key), of each target its data point there; in the order of the values of each
// name as the study gives them (its axes), step last; targets: those shown (none: all)
export function gridRows(P, targets = null) {
  const rank = {}, rows = new Map();
  for (const p of P.points) {
    for (const n of P.axes) { const r = rank[n] || (rank[n] = new Map()), k = JSON.stringify(p.values[n]); if (!r.has(k)) r.set(k, r.size); }
    if (targets && !targets.includes(p.target)) continue;
    if (!rows.has(p.key)) rows.set(p.key, {key: p.key, slug: p.slug, values: p.values, by: {}});
    rows.get(p.key).by[p.target] = p;
  }
  const at = (row, n) => rank[n].get(JSON.stringify(row.values[n])) ?? -1;
  return [...rows.values()].sort((a, b) => { for (const n of P.axes) { const d = at(a, n) - at(b, n); if (d) return d; } return 0; });
}
// whether a row is of the filter typed: each word of it a value (NAME=TEXT: a value of that name that begins with it; else one
// that has it, or its name's)
export function rowMatch(row, q) {
  const words = String(q || '').trim().toLowerCase().split(/\s+/).filter(Boolean);
  const vals = Object.entries(row.values).map(([n, v]) => [n.toLowerCase(), String(v).toLowerCase()]);
  return words.every(w => {
    const i = w.indexOf('=');
    if (i > 0) { const n = w.slice(0, i), v = w.slice(i + 1); return vals.some(([k, x]) => k === n && x.startsWith(v)); }
    return vals.some(([k, x]) => x.includes(w) || k === w) || row.slug.toLowerCase().includes(w);
  });
}
// a repeat's name: w1 … its warm-ups, r1 … the others (rep counts both: r1 is rep W+1)
export const slotName = (x, warmup) => x.rep <= warmup ? `w${x.rep}` : `r${x.rep - warmup}`;
// what a square says on hover: the repeat, its state and why, its attempt (the one that counts, else its newest): its Collect, job
export function slotTip(P, p, x, warmup) {
  const id = x.attempt || x.newest, a = id && P.attempts[id], n = (x.attempts || []).length;
  return [`${p.slug} on ${p.target}: ${slotName(x, warmup)}${x.warm ? ' (a warm-up)' : ''}`, `${x.state}${x.why ? ': ' + x.why : ''}`,
    a ? `#${id}${a.collect ? ` of Collect #${a.collect}` : ''}${a.job ? `, job ${a.job}` : ''}${a.finished ? `, ${fmtWhen(a.finished)}` : ''}` : '',
    n > 1 ? `${n} attempts` : ''].filter(Boolean).join('\n');
}
// the counts of repeats by state as chips (the list of studies, the head, the grid's line); href: each a link there; small: the
// list's; pick: each a button choosing them (the grid's)
export function stateChips(counts, {href = '', small = false, old = false, pick = false} = {}) {
  const chip = ([k, n]) => {
    const inner = `${n.toLocaleString('en-US')} ${esc(k)}`, tip = `${n} repeat${n === 1 ? '' : 's'} ${k}: ${P_TIPS[k] || ''}`;
    if (pick) return `<button type="button" class="badge ${cls(k)}" data-ptstate="${esc(k)}" title="${esc(tip)}&#10;(a click: choose them, or none of them)">${inner}</button>`;
    return href ? `<a href="${esc(href)}" class="badge ${cls(k)}" title="${esc(tip)}&#10;(a click: Data points)">${inner}</a>` : `<span class="badge ${cls(k)}" title="${esc(tip)}">${inner}</span>`;
  };
  return `<span class="chips counts${small ? ' small' : ''}${old ? ' old' : ''}">${P_STATES.filter(k => (counts || {})[k]).map(k => chip([k, counts[k]])).join('')}</span>`;
}
// a square's key, as chosen: its target, data point (slug) and repeat
export const sqKey = (t, slug, rep) => `${t}\t${slug}\t${rep}`;
const UNDER = ['queued', 'running'], TO_COLLECT = ['to do', 'failed', 'not run'];
const idsOf = x => [...new Set([x.attempt, x.newest, ...(x.attempts || [])].filter(Boolean))];
// What each command of the bar does of the repeats chosen ([[data point, slot]]): {act: {n: how many it does (repeats,
// attempts or data points), of: what they are, left: {why: n} of those it leaves}}
export function cmdCounts(P, chosen) {
  const out = {}, pts = new Set(chosen.map(([p]) => `${p.target}\t${p.key}`)).size;
  const of = (act, what, ok, why) => {
    const left = {};
    let n = 0;
    for (const [p, x] of chosen) {
      const k = ok(x, p);
      if (k === true) n++; else if (typeof k === 'number') n += k; else { const w = why(x); left[w] = (left[w] || 0) + 1; }
    }
    out[act] = {n, of: what, left};
  };
  const a = id => P.attempts[id] || {};
  of('collect', 'repeats', x => TO_COLLECT.includes(x.state) || null, x => x.state === 'never run' ? 'never run: a rule leaves them out' : UNDER.includes(x.state) ? 'under way' : `${x.state}: Rerun… them`);
  of('rerun', 'repeats', x => idsOf(x).length && !UNDER.includes(x.state) && x.state !== 'never run' || null, x => UNDER.includes(x.state) ? 'under way' : x.state === 'never run' ? 'never run: a rule leaves them out' : 'to do, never tried: Collect… them');
  out.more = {n: pts, of: 'data points', left: {}};
  of('dont_count', 'attempts', x => !!x.attempt || null, () => 'none of their attempts counts');
  of('count', 'attempts', x => !x.attempt && idsOf(x).some(id => a(id).state === 'completed' && !a(id).counts) || null, x => x.attempt ? 'one of their attempts counts already' : 'none of their attempts completed');
  of('accept', 'repeats', x => x.state === 'outdated' || null, () => 'not outdated');
  of('fetch', 'repeats', x => x.state === 'files missing' || null, () => 'no files missing');
  of('cancel', 'repeats', x => UNDER.includes(x.state) || null, () => 'not under way');
  of('delete', 'attempts', x => idsOf(x).filter(id => !['waiting', 'submitting', 'queued', 'running'].includes(a(id).state)).length || null, x => idsOf(x).length ? 'under way: Cancel them first' : 'no attempt');
  out.never = {n: pts, of: 'data points', left: {}};
  return out;
}
// an attempt of a Collect in a word, as the Overview counts them: collected (it counts), not counted (completed, it does not),
// failed, not run, queued, running
const AT_FAILED = ['failed', 'timeout', 'oom', 'node_fail', 'preempted', 'lost', 'submission failed'];
function attWord(a) {
  if (a.state === 'completed') return a.counts ? 'collected' : 'not counted';
  if (AT_FAILED.includes(a.state)) return 'failed';
  if (a.state === 'not run' || a.state === 'cancelled') return 'not run';
  return a.state === 'running' ? 'running' : 'queued';
}
export const machineOfT = t => t.split('%')[0];  // (a target's machine)
// The repeats a count of the Overview stands for, as keys to choose: of a state (the repeat's; of a Collect: its attempt's word),
// a machine, a Collect (those with an attempt of it)
export function ovKeys(P, {state = null, machine = null, collect = null} = {}) {
  const out = [];
  for (const p of P.points) {
    if (machine && machineOfT(p.target) !== machine) continue;
    for (const x of p.slots) {
      if (collect != null) {
        const ids = idsOf(x).filter(id => (P.attempts[id] || {}).collect === collect);
        if (!ids.length || (state && !ids.some(id => attWord(P.attempts[id]) === state))) continue;
      } else if (state && x.state !== state) continue;
      out.push(sqKey(p.target, p.slug, x.rep));
    }
  }
  return out;
}
// A Collect by its attempts: {words: {word: n} (attWord's order), why: {word: the reasons said most of them}, where: {word:
// [machines]} (of those under way)}
const WORDS = ['collected', 'not counted', 'failed', 'not run', 'running', 'queued'];
export function collectCounts(P, id) {
  const words = {}, where = {}, why = {}, at = {};
  for (const p of P.points) for (const x of p.slots) for (const aid of idsOf(x)) at[aid] = [p.target, x];
  for (const [aid, a] of Object.entries(P.attempts)) {
    if (a.collect !== id) continue;
    const w = attWord(a), [t, x] = at[aid] || [];
    words[w] = (words[w] || 0) + 1;
    if ((w === 'queued' || w === 'running') && t) (where[w] = where[w] || new Set()).add(machineOfT(t));
    if (w === 'not run' && x && x.newest === +aid && x.why) { const r = x.why.replace(/^not run: /, ''); (why[w] = why[w] || {})[r] = ((why[w] || {})[r] || 0) + 1; }
  }
  const top = o => Object.entries(o).sort((a, b) => b[1] - a[1])[0][0];
  return {words: Object.fromEntries(WORDS.filter(w => words[w]).map(w => [w, words[w]])), where: Object.fromEntries(Object.entries(where).map(([w, s]) => [w, [...s].sort()])),
    why: Object.fromEntries(Object.entries(why).map(([w, o]) => [w, top(o)]))};
}
// The repeats Needs attention's item asks for (app.ptAsk): of its attempts (those that failed, files missing), else of its
// Collect, else of its states (outdated)
export function askKeys(P, ask) {
  if ((ask.attempts || []).length) {
    const ids = new Set(ask.attempts);
    return P.points.flatMap(p => p.slots.filter(x => idsOf(x).some(id => ids.has(id))).map(x => sqKey(p.target, p.slug, x.rep)));
  }
  if (ask.collect != null) return ovKeys(P, {collect: ask.collect});
  return (ask.states || []).flatMap(state => ovKeys(P, {state}));
}
// The square an arrow moves to on the grid (g: its rows and targets shown) from p's repeat rep: → ← the next or previous repeat,
// past the last into the next machine's data point of the row; ↓ ↑ the row below or above, the same machine and repeat (its
// last, if it has fewer). {p, rep} or null (the grid's edge)
export function sqMove(g, p, rep, key) {
  const ri = g.rows.findIndex(r => r.key === p.key), ti = g.targets.indexOf(p.target), reps = p.slots.map(x => x.rep).sort((a, b) => a - b), k = reps.indexOf(rep);
  if (ri < 0 || ti < 0) return null;
  const across = d => {
    for (let j = ti + d; j >= 0 && j < g.targets.length; j += d) {
      const q = g.rows[ri].by[g.targets[j]];
      if (q && q.slots.length) { const rs = q.slots.map(x => x.rep).sort((a, b) => a - b); return {p: q, rep: d > 0 ? rs[0] : rs[rs.length - 1]}; }
    }
    return null;
  };
  const down = d => {
    for (let i = ri + d; i >= 0 && i < g.rows.length; i += d) {
      const q = g.rows[i].by[p.target];
      if (q && q.slots.length) { const rs = q.slots.map(x => x.rep); return {p: q, rep: rs.includes(rep) ? rep : Math.max(...rs)}; }
    }
    return null;
  };
  if (key === 'ArrowRight') return k + 1 < reps.length ? {p, rep: reps[k + 1]} : across(1);
  if (key === 'ArrowLeft') return k > 0 ? {p, rep: reps[k - 1]} : across(-1);
  if (key === 'ArrowDown') return down(1);
  if (key === 'ArrowUp') return down(-1);
  return null;
}
