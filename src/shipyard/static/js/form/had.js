// What the runs there are had of a value added to the study since: asked beside the value (What varies), sent with the
// Save, kept with the runs (never in study.toml); a value renamed: what they were given of it follows
import {app} from '../app.js';
import {esc} from '../lib/util.js';
import {splitVals, zipOf} from './fields.js';
const LEAD = ['code', 'variant', 'run_group'];
// the names a point of the form's study has: [{name, vals (as typed), one (its values in one run)}]
function varied(f) {
  const sc = f.scaling || {}, t = x => String(x || '').trim();
  return [...(sc.kind ? [{name: t(sc.over) || 'nodes', vals: sc.counts}, {name: sc.kind === 'strong' ? 'size' : 'local_size', vals: sc.size}] : []),
    ...(f.axes || []).map(a => ({name: t(a.name), vals: a.values, one: !!a.one_run || (f.axes || []).some(b => zipOf(a) && zipOf(b) === zipOf(a) && b.one_run)}))].filter(x => x.name);
}
// {name now: name as saved} of those renamed in the form (was: of each rename, form/model.js renameValue)
function renames(f) {
  const orig = app.runFormOrig && !app.runNew ? varied(app.runFormOrig).map(x => x.name) : [];
  return Object.fromEntries(varied(f).map(x => [x.name, (f.was || {})[x.name]]).filter(([n, o]) => o && o !== n && orig.includes(o)));
}
export const renamedOf = f => Object.fromEntries(Object.entries(renames(f)).map(([n, o]) => [o, n]));
// The names added since the study was saved that runs of it lack, though their other values are all still its: {name: {n:
// how many runs, vals, one, given: what some were given of it before}}
function askedOf(f) {
  const h = !app.runNew && app.runFormOrig && (app.runFormInfo || {}).runs_had;
  if (!f || !h || !h.runs.length) return {};
  const now = varied(f), names = new Set([...now.map(x => x.name), ...LEAD]), was = renames(f), moved = Object.values(was), out = {};
  const orig = varied(app.runFormOrig).map(x => x.name);
  for (const {name, vals, one} of now) {
    if (was[name] || (orig.includes(name) && !moved.includes(name))) continue;
    const n = h.runs.filter(g => g.names.every(x => names.has(x)) && ![...g.names, ...(g.more || [])].includes(name)).reduce((a, g) => a + g.n, 0);
    if (n) out[name] = {n, vals, one, given: h.given[name] || []};
  }
  return out;
}
// what is typed there, of the names asked: {name: value}
export const hadOf = f => Object.fromEntries(Object.keys(askedOf(f)).map(n => [n, String((f.had || {})[n] || '').trim()]).filter(([, v]) => v));
// one value as another, both as typed ("cg" and cg, 2 and 2.0)
export function sameTyped(a, b) {
  const [x, y] = [a, b].map(v => String(v).trim().replace(/^["']|["']$/g, ''));
  return x === y || (x !== '' && y !== '' && Number(x) === Number(y));
}
function note(x, v) {
  if (!v) return x.given.length ? `given before: ${x.given.join(', ')} (kept where this is empty)` : `empty: not known, they are then ${x.one ? 'none of its points' : 'not in the study'} (they stay; Runs: Give them a value…)`;
  return splitVals(x.vals).some(y => sameTyped(y, v)) ? 'they are then runs of its points with that value' : `not one of its values: they are then ${x.one ? 'none of its points' : 'not in the study'} (they stay)`;
}
// the question, below the value's row (or the scaling's)
export function hadHtml(f, name) {
  const x = askedOf(f)[name];
  if (!x) return '';
  const v = (f.had || {})[name] || '', say = `The ${x.n === 1 ? 'run there is' : `${x.n} runs there are`} had:`;
  return `<div class="hint vhint had"><label>${say} <input type="text" data-s="had.${esc(name)}" value="${esc(v)}" spellcheck="false" class="mono" placeholder="not known" title="What the runs submitted so far had of ${esc((f.scaling || {}).kind && name === 'size' ? 'global_size' : name)}, if you know it: one value (others of some of them: later, in Runs). Kept with the runs, not in study.toml; their job scripts and files stay as they ran"></label> <span data-hadnote="${esc(name)}">${esc(note(x, v.trim()))}</span></div>`;
}
export function wireHad() {
  document.addEventListener('input', ev => {  // (its note, as the values and the answer are typed)
    if (!ev.target.closest || !ev.target.closest('#study-form [data-sfpanel="varies"]') || !app.runForm) return;
    for (const e of document.querySelectorAll('#study-form [data-hadnote]')) {
      const row = e.closest('.vrow'), x = askedOf(app.runForm)[e.dataset.hadnote], f = row && row.querySelector('[data-r="values"], [data-s="scaling.counts"], [data-s="scaling.size"]');
      if (x) e.textContent = note({...x, vals: f ? f.value : x.vals}, row.querySelector('[data-s^="had."]').value.trim());
    }
  });
}
