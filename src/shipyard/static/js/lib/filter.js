// The Builds filter: the CLI's code@machine%env:variant, with * and ?; a machine or code by its id or its title.
// Pure (no DOM; the readings of a spec: lib/route.js): the titles come as an argument, as app.titles has them.
import {specSplits} from './route.js';
const globRe = p => new RegExp('^' + p.replace(/[.+^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '.*').replace(/\?/g, '.') + '$');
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
