// Where each value of the study is used in its form: the job scripts' lines, tasks per run, the input files, the output
// files, profiling, the changes to the build (tab Build), the hooks, the configuration's run settings (as the preview
// says); each place with its spot (form/spots.js: the field, the line, the placeholder selected), and what is said of it
// under the value's row in What varies (usedIn). Pure (no DOM): what the form has of the page is given (ctx: scripts,
// its job scripts as form/marks.js jobScripts has them; codes, the study's; config, the configuration's uses or null)
import {formatRoute} from '../lib/route.js';
import {calcUses, patchUses, phUses, tasksUses, usedVia, viaUses} from './phnames.js';
// the lines a patch adds (its diff's + lines)
export const ptAdded = d => String(d || '').split('\n').filter(l => l.startsWith('+') && !l.startsWith('+++ ')).map(l => l.slice(1));
const hasName = (us, n) => us.some(u => u.name === n);
// a name and those it also goes by: {global_size} of a scaling is {size} too
export const akas = (f, n) => (f.scaling || {}).kind && n === 'global_size' ? [n, 'size'] : [n];
const hasOf = (f, us, n) => akas(f, n).some(m => hasName(us, m));
const jobNth = (f, k) => (f.jobs || []).length ? ` of job script ${k + 1}` : '';  // (of several)
const trimmed = v => String(v ?? '').trim();
// the study's own values (the scaling's, those of What varies): [{name, what}]
export function studyValues(f) {
  const sc = f.scaling || {}, over = (sc.over || 'nodes').trim() || 'nodes';
  return [...(sc.kind ? [over, over + '_grid', 'global_size', 'local_size'].map(n => [n, 'scaling']) : []),
    ...(f.axes || []).map(a => [a.name.trim(), (a.about || '').trim() || 'yours']).filter(([n]) => n)].map(([name, what]) => ({name, what}));
}
// the form's texts the server fills in, with the values each line uses (form/phnames.js): [{tab, label, line, uses,
// job (of one job script: its index; else none), spot}]; not the computed values' (a value there is used through it:
// valuePlaces' via)
export function phSpots(f, scripts = []) {
  const out = [], add = (tab, label, line, uses, job, spot) => { if (uses.length) out.push({tab, label, line: line.trim(), uses, job, spot: {...spot, tab, label, only: true}}); };
  const jobAt = k => k ? {job: {n: k + 1}} : {};
  const lines = (tab, label, text, job, spot) => String(text || '').split('\n').forEach((l, i) => add(tab, `${label}, line ${i + 1}`, l, phUses(l), job, {...spot, line: i + 1}));
  const jt = f.points ? 'job' : 'script';  // (a study of data points: tasks and profiling in Job, its scripts in Steps)
  for (const j of scripts) lines(j.tab || 'script', j.label.replace(/^the /, ''), j.text, j.k || 0, {css: j.css || '[data-s="script"]', ...jobAt(j.k), ...(j.unit ? {unit: j.unit} : {})});
  [f, ...(f.jobs || [])].forEach((j, k) => add(jt, (f.points ? 'tasks per data point' : 'tasks per run') + jobNth(f, k), String(j.tasks || ''), tasksUses(j.tasks), k, {css: '[data-s="tasks"]', ...jobAt(k)}));
  for (const x of f.files || []) if (x.fill !== false) lines('files', `input file ${x.name || '(no name)'}`, x.text, undefined, trimmed(x.name) ? {row: 'files', name: trimmed(x.name), field: 'text'} : {});
  for (const o of f.outputs || []) add('outputs', `output file ${o.name || o.path}`, o.path || '', phUses(o.path), undefined, {row: 'outputs', name: trimmed(o.name) || trimmed(o.path), field: 'path'});
  [f.profile || {}, ...(f.jobs || []).map(j => j.profile || {})].forEach((pr, k) => {
    add(jt, 'profiling command' + jobNth(f, k), String(pr.command || ''), phUses(pr.command), k, {css: '[data-s="profile.command"]', ...jobAt(k)});
    lines(jt, 'profiling setup' + jobNth(f, k), pr.setup, k, {css: '[data-s="profile.setup"]', ...jobAt(k)});
  });
  return out;
}
// the changes to the build with the values each uses (tab Build: of each code, its fields as the form has them, each
// row by its place there): [{label, line, uses, spot}] (a script: the values it is given too)
export function buildSpots(f, codes = []) {
  const out = [], multi = codes.length > 1;
  for (const c of codes) {
    const b = (f.build || {})[c] || {}, who = multi ? ` (${c})` : '', box = `[data-bcode="${c.replace(/["\\]/g, '\\$&')}"]`;
    const add = (label, line, uses, spot) => { if (uses.length) out.push({label: 'Build: ' + label + who, line: trimmed(line), uses, spot: {...spot, tab: 'build', label: 'Build: ' + label + who, only: true}}); };
    const row = (kind, i, field) => ({row: kind, in: box, i, field});
    add('the branch', b.ref, phUses(b.ref), {css: `${box} [data-b="ref"]`});
    (b.markers || []).forEach((m, i) => add(`marker ${trimmed(m.marker)} in ${trimmed(m.file)}`, m.text, phUses(m.text), row('markers', i, 'text')));
    (b.scripts || []).forEach((s, i) => {
      const repo = s.src === 'repo', vs = [...new Set((s.values || []).map(trimmed).filter(Boolean))], args = repo ? trimmed(s.args) : '';
      add(`script ${repo && trimmed(s.file) || 'on the source'}`, repo ? args : `given ${vs.join(', ')}`, [...vs.map(name => ({name, part: null})), ...phUses(args)], row('scripts', i, repo ? (phUses(args).length ? 'args' : 'file') : 'text'));
    });
    for (const [k, label] of [['cmake_args', 'CMake arguments'], ['make_args', 'make arguments']]) (b[k] || []).forEach((a, i) => add(label, a, phUses(a), row(k, i, 'arg')));
  }
  return out;
}
// where a computed value, a column of the results, is used once the runs are there (no tab of the form)
const afterRuns = (f, n) => [...(f.extract || []).filter(e => hasName(phUses(e.where), n)).map(e => `value taken ${e.name} (Post-process)`),
  ...(f.derive || []).filter(d => hasName([...calcUses(d.expr), ...phUses(d.expr)], n)).map(d => `derived column ${d.name} (Post-process)`),
  ...(f.plots || []).filter(p => [...Object.values(p).flat(), ...Object.values(p.x_also_labels || {})].some(x => x === n || (typeof x === 'string' && hasName(phUses(x), n))) || n in (p.fixed || {})).map(p => `plot ${p.name || p.title || ''}`.trim())]
  .map(label => ({tab: '', label, line: ''}));
// where each of the study's values and each computed value is used: [{name, what, computed, places: [{tab (or href),
// label, line, spot (where it is: the field, the line, the placeholder)}], via (the computed values it is in), used (a
// place, or a via that is used), jobs (of each job script: used there)}]
export function valuePlaces(f, {scripts = [], codes = [], config = null} = {}) {
  const spots = phSpots(f, scripts), bs = buildSpots(f, codes), k = n => n.replace(/\W/g, ''), in1 = viaUses(f.computed);
  const computed = (f.computed || []).filter(c => c.name.trim()).map(c => ({name: c.name.trim(), what: (c.about || '').trim() || 'computed', computed: true}));
  const ph = (uses, n) => akas(f, n).find(m => hasName(uses, m));  // (the name the place has it by)
  const vs = [...studyValues(f), ...computed].map(v => {
    const n = v.name, places = [];
    if (!v.computed) for (const p of f.patches || []) for (const l of ptAdded(p.diff)) if (hasOf(f, patchUses(l), n) && (!Array.isArray(p.values) || akas(f, n).some(m => p.values.includes(m)))) {
      places.push({tab: 'build', label: `patch of ${p.file} (compile time)`, line: l.trim(), spot: {css: `[data-ptfile="${String(p.file).replace(/["\\]/g, '\\$&')}"]`, tab: 'build', label: `patch of ${p.file}`, only: true}});
    }
    for (const x of bs) if (hasOf(f, x.uses, n)) places.push({tab: 'build', label: x.label, line: x.line, spot: {...x.spot, ph: ph(x.uses, n)}});
    for (const {uses, spot, ...x} of spots) if (hasOf(f, uses, n)) places.push({...x, spot: {...spot, ph: ph(uses, n)}});
    if (akas(f, n).some(m => new RegExp(`["']${k(m)}["']`).test(String(f.hooks || '')))) places.push({tab: 'where', label: 'hooks', line: ''});
    places.push(...akas(f, n).flatMap(m => (config || {})[m] || []).map(x => ({href: formatRoute({view: 'config', kind: x.kind, name: x.id, tab: 'form', step: x.step}), label: x.label, line: x.line})));
    if (v.computed) places.push(...afterRuns(f, n));
    return {...v, places, via: [...new Set(akas(f, n).flatMap(m => Object.hasOwn(in1, m) ? in1[m] : []))].filter(c => c !== n)};
  });
  const via = Object.fromEntries(vs.map(v => [v.name, v.via])), usedIn1 = j => usedVia(via, new Set(vs.filter(v => v.places.some(x => !x.warn && (j === undefined || x.job === undefined || x.job === j))).map(v => v.name)));
  const used = usedIn1(), byJob = [f, ...(f.jobs || [])].map((_, j) => usedIn1(j));  // (of each job script: its own places and those of all)
  return vs.map(v => ({...v, used: used.has(v.name), jobs: byJob.map(u => u.has(v.name))}));
}
// the scaling's names each with the one that is the same thing another way ({nodes} and {nodes_grid}, {global_size}
// and {local_size}): {name: partner}
export function partners(f) {
  const sc = f.scaling || {}, over = (sc.over || 'nodes').trim() || 'nodes';
  return sc.kind ? {[over]: over + '_grid', [over + '_grid']: over, global_size: 'local_size', local_size: 'global_size'} : {};
}
// the names whose values all go into one run (in one run, or paired with one that is), and the computed values worked
// out of one of them (as the server's one_run_dep)
export function oneRunNames(f) {
  const zip = a => String(a.zip === true ? 'A' : a.zip || '').trim(), axes = f.axes || [];
  const out = axes.filter(a => a.one_run || (zip(a) && axes.some(b => b.one_run && zip(b) === zip(a)))).map(a => trimmed(a.name)).filter(Boolean);
  const cs = (f.computed || []).map(c => [trimmed(c.name), [...calcUses(c.expr), ...phUses(c.expr)].map(u => u.name)]).filter(([n]) => n);
  for (let more = out.length > 0; more;) {
    more = false;
    for (const [n, us] of cs) if (!out.includes(n) && us.some(u => out.includes(u))) { out.push(n); more = true; }
  }
  return out;
}
// What is said under a value's row in What varies (v: valuePlaces'; vs: all of them): {state: used, partner (not
// itself: the same thing another way is), looking (not known yet: the configuration is asked), unused; places: the
// first max, more: how many others (the Summary has them); via: the computed values it is used through, viaOff: those
// not used; notIn: the job scripts it is not in (byJob: the Summary's); build: where it is compiled in (build: buildNames'),
// one: it is in one run (then it cannot be: said instead of a build per value)}
export function usedIn(v, {vs = [], partner = '', asking = false, byJob = [], build = {}, one = false, max = 3} = {}) {
  const usedOf = n => !!(vs.find(w => w.name === n) || {}).used, places = v.places.filter(x => !x.warn);
  const via = v.via.filter(usedOf), viaOff = v.via.filter(c => !usedOf(c));
  const state = v.used ? 'used' : partner && usedOf(partner) ? 'partner' : asking ? 'looking' : 'unused';
  return {name: v.name, state, partner: state === 'partner' ? partner : '', places: places.slice(0, max), more: Math.max(0, places.length - max), via, viaOff,
    notIn: byJob.filter(x => (x.names || [x.name]).includes(v.name)), build: build[v.name] || [], one};
}
