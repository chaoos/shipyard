// The Builds filter: the CLI's code@machine%env:variant, with * and ?; a machine or code by its id or its title.
// Pure (no imports, no DOM): the titles come as an argument, as app.titles has them.
const globRe = p => new RegExp('^' + p.replace(/[.+^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '.*').replace(/\?/g, '.') + '$');
// the readings of code@machine:variant or code:variant@machine (each part may be left out): names may have
// colons (gnu:12), so code@daint%gnu:12:debug is daint%gnu with 12:debug, or daint%gnu:12 with debug
export function specSplits(t) {
  const at = t.indexOf('@'), left = at < 0 ? t : t.slice(0, at), right = at < 0 ? '' : t.slice(at + 1);
  const c = left.indexOf(':'), code = c < 0 ? left : left.slice(0, c), variant = c < 0 ? '' : left.slice(c + 1);
  if (c >= 0 || at < 0) return [[code, right, variant]];
  const out = [[code, right, '']];
  for (let i = 0; i < right.length; i++) if (right[i] === ':') out.push([code, right.slice(0, i), right.slice(i + 1)]);
  return out;
}
function parseTerm(t) {  // (a list: any reading matches)
  return specSplits(t).map(([code, machine, variant]) => ({code: code ? globRe(code) : null, machine: machine ? globRe(machine) : null, variant: variant ? globRe(variant) : null}));
}
// what is typed: its terms (several separated by spaces or commas)
export const parseQuery = q => q.split(/[\s,]+/).filter(Boolean).flatMap(parseTerm);
// a cell under the terms (none: all); its code and machine by id or by title, the machine with its environment or alone
export function queryOk(c, terms, titles = {machines: {}, codes: {}}) {
  const m = c.machine.split('%')[0], env = c.machine.slice(m.length), mt = (titles.machines || {})[m] || m;
  const ct = (titles.codes || {})[c.code] || c.code;
  return !terms.length || terms.some(t => (!t.code || t.code.test(c.code) || t.code.test(ct)) && (!t.variant || t.variant.test(c.variant))
    && (!t.machine || [c.machine, m, mt + env, mt].some(x => t.machine.test(x))));
}
