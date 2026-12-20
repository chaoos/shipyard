// A study of data points as the page has it (the server's points view: runs/pointsview.py): the states of its repeats, their
// order and words, the rows of the grid (a data point's values, of each target its data point there), the filter, what a
// square says. No DOM: the node harness tests it
import {cls, esc, fmtWhen} from '../lib/util.js';
// a repeat's states, in the order the counts and the bar give them (runs/repeats.py STATES)
const P_STATES = ['collected', 'files missing', 'outdated', 'failed', 'not run', 'running', 'queued', 'to do', 'never run'];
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
const slotName = (x, warmup) => x.rep <= warmup ? `w${x.rep}` : `r${x.rep - warmup}`;
// what a square says on hover: the repeat, its state and why, its attempt (the one that counts, else its newest): its Collect, job
export function slotTip(P, p, x, warmup) {
  const id = x.attempt || x.newest, a = id && P.attempts[id], n = (x.attempts || []).length;
  return [`${p.slug} on ${p.target}: ${slotName(x, warmup)}${x.warm ? ' (a warm-up)' : ''}`, `${x.state}${x.why ? ': ' + x.why : ''}`,
    a ? `#${id}${a.collect ? ` of Collect #${a.collect}` : ''}${a.job ? `, job ${a.job}` : ''}${a.finished ? `, ${fmtWhen(a.finished)}` : ''}` : '',
    n > 1 ? `${n} attempts` : ''].filter(Boolean).join('\n');
}
// the counts of repeats by state as chips (the list of studies, the head, the grid's line); href: each a link there; small: the list's
export function stateChips(counts, {href = '', small = false, old = false} = {}) {
  const chip = ([k, n]) => {
    const inner = `${n.toLocaleString('en-US')} ${esc(k)}`, tip = `${n} repeat${n === 1 ? '' : 's'} ${k}: ${P_TIPS[k] || ''}`;
    return href ? `<a href="${esc(href)}" class="badge ${cls(k)}" title="${esc(tip)}&#10;(a click: Data points)">${inner}</a>` : `<span class="badge ${cls(k)}" title="${esc(tip)}">${inner}</span>`;
  };
  return `<span class="chips counts${small ? ' small' : ''}${old ? ' old' : ''}">${P_STATES.filter(k => (counts || {})[k]).map(k => chip([k, counts[k]])).join('')}</span>`;
}
