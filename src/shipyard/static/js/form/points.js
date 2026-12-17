// The points' table of What varies (form/preview.js draws it): its columns and rows, of the preview's runs. Pure (no DOM)
import {shownNames, sizeNames, valueTitle} from '../lib/names.js';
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
