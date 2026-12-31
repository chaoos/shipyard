// Values that vary together: the rows of each [zip] (of a plot also code and variant), what one of them fixed means for
// the others. Pure: no imports, no DOM.
const pairNum = v => typeof v === 'string' && /^\s*-?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?\s*$/i.test(v) ? +v : v;  // (as plotField)
export const pairSame = (a, b) => String(pairNum(a)) === String(pairNum(b));
// [{names, rows: [{name: value}]}], of two names or more; d: the study's plan
export function pairedOf(d, builds = false) {
  const out = Object.values((d && d.zip) || {}).filter(z => Object.keys(z).length > 1).map(z => {
    const names = Object.keys(z);
    return {names, rows: z[names[0]].map((_, i) => Object.fromEntries(names.map(n => [n, z[n][i]])))};
  });
  if (builds && d && d.axes && d.axes.code && d.axes.variant) out.push({names: ['code', 'variant'], rows: Object.entries(d.variants_of || {}).flatMap(([code, vs]) => vs.map(variant => ({code, variant})))});
  return out;
}
// what is fixed, once name is v (undefined: all): its partners with it, as far as it decides them; one that does not go with
// it: no longer fixed. skip: names never fixed (x, the series)
export function fixPaired(fixed, groups, name, v, skip = []) {
  const f = {...fixed}, gs = groups.filter(g => g.names.includes(name));
  if (v === undefined) {
    delete f[name];
    for (const g of gs) for (const o of g.names) if (o in f && pairOne(g.rows.filter(r => pairSame(r[o], f[o])), name)) delete f[o];  // (it alone would still decide it)
    return f;
  }
  f[name] = v;
  for (const g of gs) {
    let rows = g.rows.filter(r => pairSame(r[name], v));
    if (!rows.length) continue;  // (a value of runs of before: nothing known of its partners)
    for (const o of g.names) if (o !== name && o in f) { const fit = rows.filter(r => pairSame(r[o], f[o])); if (fit.length) rows = fit; else delete f[o]; }
    for (const o of g.names) if (!(o in f) && !skip.includes(o) && pairOne(rows, o)) f[o] = rows[0][o];
  }
  return f;
}
const pairOne = (rows, n) => rows.length > 0 && rows.every(r => pairSame(r[n], rows[0][n]));
// a name not fixed that the fixed ones decide: {v, by: [names]}; else null
export function pairImplied(fixed, groups, name) {
  for (const g of groups.filter(x => x.names.includes(name))) {
    const by = g.names.filter(o => o !== name && o in fixed), rows = g.rows.filter(r => by.every(o => pairSame(r[o], fixed[o])));
    if (by.length && pairOne(rows, name)) return {v: rows[0][name], by};
  }
  return null;
}
