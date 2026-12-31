// The rows of a table that is drawn by pages (What varies: form/points.js; the results: runs/restable.js), sorted and
// filtered by their cells: numbers, sizes and times by their value (lib/sorting.js), grids (2x2x1) part by part. Pure (no DOM)
import {sortColl, textSortVal} from './sorting.js';
// A cell's value to sort and filter by: a grid its parts, a number a grid of one part, else the text (as every
// table's sorting reads it); empty, or not known here ({why}): null
export function cellVal(x) {
  if (typeof x === 'number') return [x];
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
// rows by the cell cellOf(row): dir 1 up, -1 down; empty last either way; the same in the order they came
export function sortRows(rows, cellOf, dir = 1) {
  const vs = rows.map((r, i) => [cellVal(cellOf(r)), i, r]);
  return vs.sort(([a, i], [b, j]) => (a === null || b === null ? (a === b ? 0 : a === null ? 1 : -1) : valCmp(a, b) * dir) || i - j).map(x => x[2]);
}
export const cellText = x => x === null || x === undefined ? '' : typeof x === 'object' ? String(x.why || '') : String(x);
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
const TERM = /^\{?([A-Za-z_][\w-]*)\}?(<=|>=|!=|==|=|<|>)(.*)$/;
// The filter typed: words, each to be found in one of a row's texts (textsOf(row)), in any case; NAME=v (or ==), !=, <,
// >, <=, >= on a column (cols: [{key, title}], a row's cells in their order), by its name or its title ({size} of a scaling is
// {global_size}), as written or else in any case; NAME=a,b one of them; N>=2 N<=8 a range. {rows, unknown: the names no column
// has (they match nothing)}
export function filterRows(rows, q, cols, textsOf) {
  const at = n => cols.findIndex(c => c.key === n || c.title === n), low = n => n.toLowerCase();
  const unknown = [], tests = String(q || '').trim().split(/\s+/).filter(Boolean).map(t => {
    const m = TERM.exec(t);
    if (!m) { const w = low(t); return r => textsOf(r).some(x => low(x).includes(w)); }
    const i = at(m[1]) >= 0 ? at(m[1]) : cols.findIndex(c => low(c.key) === low(m[1]) || low(c.title) === low(m[1])), op = m[2] === '==' ? '=' : m[2], vs = m[3].split(',');
    if (i < 0) { unknown.push(m[1]); return () => false; }
    if (op === '!=') return r => !vs.some(v => sameVal(r.cells[i], v));
    return r => vs.some(v => op === '=' ? sameVal(r.cells[i], v) : cmpOk(r.cells[i], v, op));
  });
  return {rows: tests.length ? rows.filter(r => tests.every(f => f(r))) : rows, unknown: [...new Set(unknown)]};
}
