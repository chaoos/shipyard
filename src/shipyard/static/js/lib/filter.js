// The Builds filter: a bare word, the start of a name in any case; else the CLI's code@machine%env:variant, with * and ?;
// a machine or code by its id or its title; as the URL has it. Pure (no DOM; the readings of a spec: lib/route.js): the
// titles come as an argument, as app.titles has them.
import {specSplits} from './route.js';
const globRe = p => new RegExp('^' + p.replace(/[.+^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '.*').replace(/\?/g, '.') + '$');
function parseTerm(t) {  // (a list: any reading matches)
  if (!/[@:%*?]/.test(t)) return [{word: t.toLowerCase()}];
  return specSplits(t).map(([code, machine, variant]) => ({code: code ? globRe(code) : null, machine: machine ? globRe(machine) : null, variant: variant ? globRe(variant) : null}));
}
// what is typed: its terms (several separated by spaces or commas)
export const parseQuery = q => q.split(/[\s,]+/).filter(Boolean).flatMap(parseTerm);
// a cell under the terms (none: all); its code and machine by id or by title, the machine with its environment or alone;
// a word: the start of its code, machine, environment or variant, or of the code's or machine's title
export function queryOk(c, terms, titles = {machines: {}, codes: {}}) {
  const m = c.machine.split('%')[0], env = c.machine.slice(m.length), mt = (titles.machines || {})[m] || m;
  const ct = (titles.codes || {})[c.code] || c.code;
  const words = [c.code, ct, m, mt, env.slice(1), c.variant].map(x => String(x || '').toLowerCase());
  return !terms.length || terms.some(t => t.word !== undefined ? words.some(x => x.startsWith(t.word))
    : (!t.code || t.code.test(c.code) || t.code.test(ct)) && (!t.variant || t.variant.test(c.variant))
      && (!t.machine || [c.machine, m, mt + env, mt].some(x => t.machine.test(x))));
}
// a study's build of a variant (params.py: VARIANT[+RECIPE]#COMMIT, either part may be left out): {base, recipe, commit};
// a variant: null. Filtered as its variant (base) is
export function instKey(v) {
  const m = /^([^[\]#]+)\[(?:\+([0-9a-f]+))?\](?:#([0-9a-f]+))?$/.exec(v || '');
  return m ? {base: m[1], recipe: m[2] || null, commit: m[3] || null} : null;
}
// The filter in the URL (lib/route.js's q, st, m, c): what is on of it, the rest left out
export function filterQuery(f) {
  const o = {q: f.q, st: f.st === 'all' ? '' : f.st, m: f.ms.join(','), c: f.cs.join(',')};
  return Object.fromEntries(Object.entries(o).filter(([, v]) => v));
}
// and back: a state not one of stKeys is all; empty parts of the lists dropped
export const filterFrom = (o, stKeys) => ({q: o.q || '', st: stKeys.includes(o.st) ? o.st : 'all',
  ms: (o.m || '').split(',').filter(Boolean), cs: (o.c || '').split(',').filter(Boolean)});
