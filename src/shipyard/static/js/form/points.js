// The points' table of What varies (form/ptable.js draws it): its columns and rows, of the preview's runs; sorted, filtered.
// Pure (no DOM)
import {msgT, shownNames, sizeNames, tT, valueTitle} from '../lib/names.js';
import {sortColl, textSortVal} from '../lib/sorting.js';
import {valText} from '../lib/util.js';

// The values a scaling (f.scaling) works out: the size of the one given ({global_size} by its key, size), {OVER_grid}
function scalingDerived(sc) {
  if (!sc) return [];
  const n = sizeNames(sc), over = (sc.over || 'nodes').trim() || 'nodes';
  return [{key: n.derived === 'global_size' ? 'size' : n.derived, tip: `derived: ${n.how}`},
    {key: over + '_grid', tip: `derived: {${over}} as a grid, part by part (a count alone: the count)`}];
}
// {cols [{key, title, derived, computed, tip}], rows [{slug, cells (by cols: text, or {why} of a computed value not known
// here), problem, where (null; the machines of the row, [{target, unit}], where the point's computed values differ by
// machine or code: a row each)}], where (some row has it)}. runs: the preview's (of the first repeat; values in one run:
// subs, each of its points); f: the form (its scaling, its computed values: their order and expressions)
export function pointTable(runs, f = {}) {
  const sc = (f.scaling || {}).kind ? f.scaling : null, alias = !!sc, pts = [];
  for (const r of runs || []) {
    if ((r.rep || 1) !== 1) continue;
    for (const x of r.subs || [r]) pts.push({slug: x.slug, values: x.values || {}, computed: x.computed, problem: r.problem || null, target: r.target, unit: r.unit});
  }
  const keys = shownNames([...new Set(pts.flatMap(p => Object.keys(p.values)))], alias);
  const der = scalingDerived(sc).filter(d => keys.includes(d.key)), given = keys.filter(k => !der.some(d => d.key === k));
  const exprs = new Map((f.computed || []).map(c => [String(c.name || '').trim(), String(c.expr || '').trim()]));
  const has = new Set(pts.flatMap(p => Object.keys(p.computed || {})));
  const cnames = [...new Set([...[...exprs.keys()].filter(n => has.has(n)), ...has])];
  const cols = [...given.map(k => ({key: k, title: valueTitle(k, alias)})),
    ...der.map(d => ({key: d.key, title: valueTitle(d.key, alias), derived: true, tip: d.tip})),
    ...cnames.map(n => ({key: n, title: n, derived: true, computed: true, tip: `computed: ${n} = ${exprs.get(n) || '…'}`}))];
  const bySlug = new Map();
  for (const p of pts) bySlug.set(p.slug, [...bySlug.get(p.slug) || [], p]);
  const rows = [];
  for (const [slug, ps] of bySlug) {
    const groups = new Map(), units = new Set(ps.map(p => p.unit));
    for (const p of ps) { const k = JSON.stringify([p.computed || null, p.problem]); groups.set(k, [...groups.get(k) || [], p]); }
    for (const g of groups.values()) {
      const p = g[0], v = p.values, c = p.computed || {};
      rows.push({slug, problem: p.problem, where: groups.size > 1 ? g.map(x => ({target: x.target, unit: units.size > 1 ? x.unit : null})) : null,
        cells: cols.map(col => col.computed ? (c[col.key] === undefined ? '' : typeof c[col.key] === 'object' ? c[col.key] : valText(c[col.key])) : v[col.key] === undefined ? '' : valText(v[col.key]))});
    }
  }
  return {cols, rows, where: rows.some(r => r.where)};
}

// A cell's value to sort and filter by: a grid (2x2x1) its parts, a number a grid of one part, else the text (as every
// table's sorting reads it: lib/sorting.js); empty, or not known here ({why}): null
function cellVal(x) {
  if (x === null || x === undefined || typeof x === 'object') return null;
  const t = String(x).trim();
  if (/^\d+(?:\.\d+)?(?:x\d+(?:\.\d+)?)+$/.test(t)) return t.split('x').map(Number);
  const v = textSortVal(t);
  return typeof v === 'number' ? [v] : v;
}
const prod = g => g.reduce((a, b) => a * b, 1);
// (numbers before texts; grids part by part, as their product where the number of parts differs: as large, sorted, the one
// of fewer parts first; filtered (exact false), neither is larger)
function valCmp(a, b, exact = true) {
  const ga = Array.isArray(a), gb = Array.isArray(b);
  if (ga !== gb) return ga ? -1 : 1;
  if (!ga) return sortColl.compare(a, b);
  if (a.length !== b.length) return prod(a) - prod(b) || (exact ? a.length - b.length : 0);
  const i = a.findIndex((x, k) => x !== b[k]);
  return i < 0 ? 0 : a[i] - b[i];
}
const whereText = r => r.where ? r.where.map(w => tT(w.target) + (w.unit ? ' ' + w.unit : '')).join(', ') : null;
// rows (pointTable's) sorted by a column: col its index in cells, 'where' the machines; dir 1 up, -1 down; empty last
// either way; the same in the order they came. col null: as they came
export function sortPoints(rows, col, dir = 1) {
  if (col === null || col === undefined || col < 0) return rows.slice();
  const vs = rows.map((r, i) => [col === 'where' ? cellVal(whereText(r)) : cellVal(r.cells[col]), i, r]);
  return vs.sort(([a, i], [b, j]) => (a === null || b === null ? (a === b ? 0 : a === null ? 1 : -1) : valCmp(a, b) * dir) || i - j).map(x => x[2]);
}
const cellText = x => x === null || x === undefined ? '' : typeof x === 'object' ? String(x.why || '') : String(x);
function sameVal(x, v) {  // (a cell and a value typed: the same number or grid, else the same text in any case)
  const a = cellVal(x), b = cellVal(v);
  if (a === null || b === null) return a === b;
  if (Array.isArray(a) && Array.isArray(b)) return a.length === b.length && a.every((p, k) => p === b[k]);
  return cellText(x).trim().toLowerCase() === v.trim().toLowerCase();
}
const OPS = {'<': c => c < 0, '<=': c => c <= 0, '>': c => c > 0, '>=': c => c >= 0};
function cmpOk(x, v, op) {  // (a number with a number, a text with a text)
  const a = cellVal(x), b = cellVal(v);
  return a !== null && b !== null && Array.isArray(a) === Array.isArray(b) && OPS[op](valCmp(a, b, false));
}
const TERM = /^\{?([A-Za-z_]\w*)\}?(<=|>=|!=|==|=|<|>)(.*)$/;
// The filter typed: words, each to be found in a row (its values, machines, problem; in any case); NAME=v (or ==), !=, <,
// >, <=, >= on a column, by its name or its title ({size} of a scaling is {global_size}); NAME=a,b one of them; N>=2 N<=8
// a range. {rows, unknown: the names no column has (they match nothing)}
export function filterPoints(rows, q, cols) {
  const unknown = [], tests = String(q || '').trim().split(/\s+/).filter(Boolean).map(t => {
    const m = TERM.exec(t);
    if (!m) { const w = t.toLowerCase(); return r => [...r.cells.map(cellText), whereText(r) || '', r.problem ? msgT(r.problem) : ''].some(x => x.toLowerCase().includes(w)); }
    const i = cols.findIndex(c => c.key === m[1] || c.title === m[1]), op = m[2] === '==' ? '=' : m[2], vs = m[3].split(',');
    if (i < 0) { unknown.push(m[1]); return () => false; }
    if (op === '!=') return r => !vs.some(v => sameVal(r.cells[i], v));
    return r => vs.some(v => op === '=' ? sameVal(r.cells[i], v) : cmpOk(r.cells[i], v, op));
  });
  return {rows: rows.filter(r => tests.every(f => f(r))), unknown: [...new Set(unknown)]};
}
// The line over the changes to the build (tab Build): which values make a build per value, how many each (of the
// points: [{values}], null: not worked out yet), and how many builds (of the builds list: [{target}], null: not in
// yet); changed: there are changes, though no value is in them. "size (4) × BRANCH (2) → 8 builds per machine, 5
// machines"; where the machines need not the same: "→ 34 builds on 5 machines"
export function overviewText(points, factors, builds, changed = false) {
  if (!factors.length && !changed) return "No changes: every run uses the variant's build as it is.";
  const count = g => points ? new Set(points.map(p => JSON.stringify(g.map(n => valText((p || {})[n] ?? ''))))).size : '…';
  const by = new Map();
  for (const b of builds || []) by.set(b.target, (by.get(b.target) || 0) + 1);
  const ns = [...by.values()], m = ns.length, all = ns.reduce((a, b) => a + b, 0), pl = (k, w) => `${k} ${w}${k !== 1 ? 's' : ''}`;
  const n = !builds ? '… builds' : !m ? 'no builds' : m > 1 && ns.every(k => k === ns[0]) ? `${pl(ns[0], 'build')} per machine, ${m} machines` : `${pl(all, 'build')} on ${pl(m, 'machine')}`;
  return `${factors.length ? factors.map(g => `${g.join(', ')} (${count(g)})`).join(' × ') : 'No value in them'} → ${n}`;
}
