// The results' table as data (runs/results.js draws it): its rows, numbered as they came, what each column can be filtered by,
// the rows a filter leaves, in the order asked. Pure (no DOM)
import {cellText, cellVal, filterRows, sortRows} from '../lib/cells.js';

const LISTED = 200;  // (the values of a column listed at most: the rest by what they contain)
const numOf = x => typeof x === 'number' ? x : (v => Array.isArray(v) && v.length === 1 ? v[0] : null)(cellVal(x));
// rows: any; cols: [{key, title, val(row): its value, text(row): as shown (none: the value as text; '' missing), measured: a
// number measured (a metric, a time), fixed: always a column}]; also(row): what else a word is looked for in.
// {cols: + {i, texts: Map(text → value), num, range (from – to asked for), list (its values ticked), min, max, missing},
//  rows [{r, n: its number, cells, t: the texts, low}], same: the columns with one value in all rows (not a column then)}
export function resModel(rows, cols, also = () => '') {
  const out = rows.map((r, i) => {
    const cells = cols.map(c => c.val(r) ?? ''), t = cols.map((c, k) => c.text ? c.text(r) : cellText(cells[k]));
    return {r, n: i + 1, cells, t, low: [...t, also(r)].join('\n').toLowerCase()};
  });
  const cs = cols.map((c, i) => {
    const texts = new Map();
    let missing = 0;
    for (const x of out) { if (x.t[i] === '') missing++; if (!texts.has(x.t[i])) texts.set(x.t[i], x.cells[i]); }
    const nums = [...texts].filter(([t]) => t !== '').map(([, v]) => numOf(v)), num = nums.length > 0 && nums.every(v => v !== null);
    const all = !num ? [] : c.measured ? out.map(x => x.t[i] === '' ? null : numOf(x.cells[i])).filter(v => v !== null) : nums;  // (measured: a text may stand for several, 6m 26s)
    return {...c, i, texts, num, missing, list: !(num && c.measured), range: num && (c.measured || nums.length > 3),
      min: all.reduce((a, b) => Math.min(a, b), Infinity), max: all.reduce((a, b) => Math.max(a, b), -Infinity)};
  });
  return {rows: out, cols: cs, same: rows.length > 1 ? cs.filter(c => !c.fixed && !c.measured && c.texts.size === 1) : []};
}
// what is asked of a column (f: {in: [texts ticked], txt: words it contains, min, max: as typed, miss: 'with' or 'without' a value})
export const limitOf = v => String(v ?? '').trim() === '' ? null : numOf(String(v).trim()) ?? Number.NaN;  // (null: none; NaN: no number)
const wordsOf = s => String(s || '').toLowerCase().split(/\s+/).filter(Boolean);
function testOf(f) {  // (of a cell: its text, its value)
  const lo = limitOf(f.min), hi = limitOf(f.max), ws = wordsOf(f.txt), ticked = f.in && new Set(f.in), ranged = lo !== null && !isNaN(lo) || hi !== null && !isNaN(hi);
  return (t, x) => {
    if (f.miss && (t === '') !== (f.miss === 'without')) return false;
    if (ticked && !ticked.has(t)) return false;
    if (ws.length && !ws.every(w => t.toLowerCase().includes(w))) return false;
    if (!ranged) return true;
    const v = t === '' ? null : numOf(x);
    return v !== null && !(v < lo && lo !== null) && !(v > hi && hi !== null);
  };
}
const isAsked = f => !!f && (!!f.in || !!f.miss || wordsOf(f.txt).length > 0 || [f.min, f.max].some(v => { const n = limitOf(v); return n !== null && !isNaN(n); }));
// the columns something is asked of, in their order: [[column, f]] (one no longer there: not)
export const resAsked = (m, fs) => m.cols.filter(c => isAsked(fs[c.key])).map(c => [c, fs[c.key]]);
// The rows as {q: the words and conditions typed, f: {key: f}} has them (but: this column's left out); {rows, unknown}
export function resFilter(m, {q = '', f = {}}, but = null) {
  const got = filterRows(m.rows, q, m.cols, x => [x.low]), tests = resAsked(m, f).filter(([c]) => c.key !== but).map(([c, x]) => { const ok = testOf(x); return x => ok(x.t[c.i], x.cells[c.i]); });
  return {rows: tests.length ? got.rows.filter(x => tests.every(t => t(x))) : got.rows, unknown: got.unknown};
}
export function resSort(m, rows, key, dir) {
  const c = m.cols.find(c => c.key === key);
  return c ? sortRows(rows, x => x.t[c.i] === '' ? null : x.cells[c.i], dir) : rows;
}
// The values of a column to tick: {vals [[text, how many rows the other columns' filters leave, ticked]] in their order, as far as
// its own words and range leave them, more: how many not listed}
export function resValues(m, S, c) {
  const n = new Map(), f = S.f[c.key] || {}, own = testOf({...f, in: undefined});
  for (const x of resFilter(m, S, c.key).rows) n.set(x.t[c.i], (n.get(x.t[c.i]) || 0) + 1);
  const vals = sortRows([...c.texts], ([t, v]) => t === '' ? null : v).filter(([t, v]) => own(t, v));
  return {vals: vals.slice(0, LISTED).map(([t]) => [t, n.get(t) || 0, !f.in || f.in.includes(t)]), more: Math.max(0, vals.length - LISTED), all: vals.map(([t]) => t)};
}
// texts of a column ticked or unticked (on): what is ticked then (undefined: all of them)
export function resTick(c, f, texts, on) {
  const now = new Set((f && f.in) || c.texts.keys());
  for (const t of texts) if (on) now.add(t); else now.delete(t);
  return [...c.texts.keys()].every(t => now.has(t)) ? undefined : [...c.texts.keys()].filter(t => now.has(t));
}
// How the values measured spread, of the rows the other filters leave: {bars [[how many, in what is asked]], log (their
// scale), n, missing}; null: too few to say
const BARS = 26;
export function resHist(m, S, c) {
  const rows = resFilter(m, S, c.key).rows, vs = rows.filter(x => x.t[c.i] !== '').map(x => numOf(x.cells[c.i])), missing = rows.length - vs.length;
  if (new Set(vs).size < 6 || !(c.max > c.min)) return {bars: null, missing, n: vs.length};
  const log = c.min > 0 && c.max / c.min > 30, at = log ? Math.log : v => v, a = at(c.min), w = (at(c.max) - a) / BARS;
  const n = Array(BARS).fill(0), k = v => Math.max(0, Math.min(BARS - 1, Math.floor((at(v) - a) / w)));
  for (const v of vs) n[k(v)]++;
  const f = S.f[c.key] || {}, lo = limitOf(f.min), hi = limitOf(f.max);
  const from = lo === null || isNaN(lo) || lo <= c.min ? 0 : lo > c.max ? BARS : k(lo), to = hi === null || isNaN(hi) || hi >= c.max ? BARS - 1 : hi < c.min ? -1 : k(hi);
  return {bars: n.map((v, i) => [v, f.miss !== 'without' && i >= from && i <= to]), log, n: vs.length, missing};
}
// What is asked of a column, in words: "nodes: 8, 16", "nodes: not 64", "target: 3 of 8", "time ≤ 0.1", "time: 1 – 2"
export function resSaid(c, f) {
  const shown = ts => ts.map(t => t || '(none)').join(', '), out = [], lo = limitOf(f.min), hi = limitOf(f.max), a = lo !== null && !isNaN(lo), b = hi !== null && !isNaN(hi);
  if (f.miss) out.push(`: ${f.miss === 'with' ? 'with a value' : 'without a value'}`);
  if (a && b) out.push(`: ${String(f.min).trim()} – ${String(f.max).trim()}`); else if (a) out.push(` ≥ ${String(f.min).trim()}`); else if (b) out.push(` ≤ ${String(f.max).trim()}`);
  if (wordsOf(f.txt).length) out.push(` has “${String(f.txt).trim()}”`);
  if (f.in) {
    const on = f.in.filter(t => c.texts.has(t)), off = [...c.texts.keys()].filter(t => !f.in.includes(t)), short = ts => ts.length === 1 || shown(ts).length <= 40;
    out.push(!on.length ? ': none' : short(on) ? `: ${shown(on)}` : off.length < on.length && short(off) ? `: not ${shown(off)}` : `: ${on.length} of ${c.texts.size}`);
  }
  return c.title + out.join(',');
}
// How many data points, attempts and values (of the metrics cols: per metric) rows have
export function resCounts(rows, cols, pointOf, attemptOf) {
  const of = cols.map(c => [c, rows.reduce((a, x) => a + (x.t[c.i] !== ''), 0)]);
  return {points: new Set(rows.map(x => pointOf(x.r))).size, attempts: new Set(rows.map(x => attemptOf(x.r))).size, values: of.reduce((a, [, n]) => a + n, 0), of};
}
// A CSV's records, each as it is written (its line, or lines where a value has some); one's fields
export function csvRecords(text) {
  const out = [];
  let from = 0, quoted = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (ch === '"') quoted = !quoted; else if (ch === '\n' && !quoted) { out.push(text.slice(from, i)); from = i + 1; }
  }
  if (from < text.length) out.push(text.slice(from));
  return out;
}
export function csvFields(rec) {
  const out = [];
  let cur = '', quoted = false;
  for (let i = 0; i < rec.length; i++) {
    const ch = rec[i];
    if (quoted) { if (ch !== '"') cur += ch; else if (rec[i + 1] === '"') { cur += '"'; i++; } else quoted = false; }
    else if (ch === '"') quoted = true; else if (ch === ',') { out.push(cur); cur = ''; } else cur += ch;
  }
  return [...out, cur];
}
