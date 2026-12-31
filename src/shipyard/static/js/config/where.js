// Where a code is built, from its form as it is (no DOM): the targets (M%E) of its Where step and of its variants, as
// Config.machines_of; the vars of a target; the targets a "by" table is for. machines: cfgData.machines ({id: {form}}).
function varsOf(text) {  // (a vars field: name = value lines)
  const out = {};
  for (const line of (text || '').split('\n')) {
    const mm = line.match(/^\s*([A-Za-z_]\w*)\s*=\s*(.*?)\s*$/);
    if (mm) out[mm[1]] = mm[2].replace(/^"(.*)"$/, '$1').replace(/^'(.*)'$/, '$1');
  }
  return out;
}
export function targetVars(machines, t) {  // (a target M%E: the machine's vars, and the environment's)
  const [m, e] = t.split('%'), f = (machines[m] || {}).form || {};
  return {...varsOf(f.vars), ...(e ? varsOf(((f.envs || {})[e] || {}).vars) : {})};
}
// what is built on: each environment of a machine (none: nothing is built there)
export const targetsOfMachine = (machines, m) => Object.keys(((machines[m] || {}).form || {}).envs || {}).map(e => `${m}%${e}`);
// where: {machines, envs} of the Where step; variant: a variant's (its machines replace the code's, its envs win).
// The envs of on tables are not in the form (forms.from_form drops them): not read here.
export function whereTargets(machines, where, variant = null) {
  const has = x => Array.isArray(x) && x.length;
  const ms = has(variant && variant.machines) ? variant.machines : has(where.machines) ? where.machines : Object.keys(machines);
  const envs = [variant && variant.envs, where.envs].find(has);
  return Object.keys(machines).flatMap(m => targetsOfMachine(machines, m)
    .filter(t => ms.includes(t) || (ms.includes(m) && (!envs || envs.includes(t.split('%')[1])))));
}
// f: {machines, envs, variants: {name: {machines, envs}}}: the targets of the code and of each variant, once each
export const codeTargets = (machines, f) => (all => Object.keys(machines).flatMap(m => targetsOfMachine(machines, m)).filter(t => all.has(t)))(
  new Set([f, ...Object.values(f.variants || {})].flatMap(v => whereTargets(machines, f, v === f ? null : v))));
// f as above: its builds (code:variant@target), the default variant's and each variant's
export const codeBuilds = (machines, f) => [f, ...Object.values(f.variants || {})].reduce((n, v) => n + whereTargets(machines, f, v === f ? null : v).length, 0);
// the targets a by table (v = val) is for: unset, those without the var; default, those no other table of v
// (siblings: their values) is for; else those with the value
export function byMatches(machines, targets, v, val, siblings) {
  const of = t => targetVars(machines, t)[v];
  if (val === 'unset') return targets.filter(t => of(t) === undefined);
  if (val === 'default') return targets.filter(t => of(t) === undefined ? !siblings.has('unset') : !siblings.has(of(t)));
  return targets.filter(t => of(t) === val);
}
