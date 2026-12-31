// A study's form: its defaults, its values renamed, the example job script, the help on placeholders
import {app} from '../app.js';
import {esc, valText} from '../lib/util.js';
import {runMeta} from '../runs/study.js';
import {formCheckReset} from './check.js';
import {axisValues, formCodes, formUnits, unitCodes, zipOf} from './fields.js';
import {resetKnown} from './phcheck.js';
import {runPrevBusy} from './preview.js';
import {readStudyForm} from './read.js';
// --- the form of a study: everything it is (the page writes its study.toml, job script, files and hooks) ---------
export let runTry = {src: '', file: 'stdout', text: '', out: null, busy: false};
// (the builds the form's runs need: tab Build)  // (the study's changes to the source, tried on a copy of it)  // (Try it, of the data taken from each run)  // (the form's tab shown; the form as last saved)
const onlyCode = () => (cs => cs.length === 1 ? cs[0] : '')(Object.keys(runMeta.codes || {}));
export const STUDY_DEFAULTS = () => {  // (the code: the only one; of several, none chosen until one is ticked)
  const f = {name: '', title: '', description: '', code: onlyCode(), variants: ['default'], targets: [],
    commit: 'pin', repeats: '1', warmup: '', shared: {scope: 'point', per_build: true}, launcher: '', outputs: [], results: '', array_limit: '', on: [], tasks: '',
    scaling: {kind: '', over: 'nodes', counts: '', size: ''}, axes: [], build: {}, profile: {tool: '', command: '', setup: ''}, script: '', files: [], extract: [], hooks: '', hooks_file: ''};
  f.script = f._tmpl = scriptTemplate(f);
  return f;
};
export function startNewStudy() {
  formCheckReset(); resetKnown();
  app.runNew = true; app.runFormSeq++; app.runForm = STUDY_DEFAULTS(); app.runFormFor = null; app.runFormInfo = {}; app.runFormDirty = false; app.runFormErr = null; app.runRestore = null; app.runRestoreOf = null;
  app.runPrev = null; app.runPrevPick = null; app.runTest = null; app.runFormTab = 'where'; app.runFormOrig = null; app.runProf = {}; app.jobOpen = {}; app.runSrc = {busy: false, out: null, sent: null}; app.runProgs = {busy: false, out: null}; app.runPatch = {busy: false, files: null, key: null, err: null, find: '', open: null, browse: false, dirs: new Set(), tree: null}; clearTimeout(app.runBuilds.timer); app.runBuilds = {busy: false, out: null, sent: null, timer: null};
}
// A new study's form with no code, made before the list of studies was in: the only code, now that it is; not an edit
// (runFormDirty as it is). Whether it got one
export function takeOnlyCode() {
  const c = onlyCode();
  if (!app.runForm || !c || formCodes(app.runForm).length) return false;
  const f = app.runForm = readStudyForm(), untouched = f.script === f._tmpl;  // (the example as it was: it follows)
  f.code = c; f.codes = [c]; delete f.variants_of;
  if (untouched) f.script = f._tmpl = scriptTemplate(f);
  return true;
}
// an example job script that fits the scaling chosen (kept up to date while it is not edited)
// the names of the form's values, by where they are defined (to follow a renamed one)
export const valueSlots = f => {
  const sc = f.scaling || {}, over = (sc.over || 'nodes').trim();
  return [...(sc.kind ? [['over', over], ['grid', over + '_grid']] : []), ...(f.axes || []).map((a, i) => ['axis' + i, (a.name || '').trim()])];
};
// a value renamed (a → b): what refers to it follows: the changes to the build, the job script, the
// files, the output paths and conditions, profiling ({a}, {a[0]}, and $a, ${a} in a script on the source), the computed values,
// Post-process and the plots
export function renameValue(f, a, b) {
  const o = (f.was || {})[a] || a;  // (its name as saved: form/had.js)
  f.was = {...f.was, [b]: o}; delete f.was[a];
  if (f.had && a in f.had) { f.had = {...f.had, [b]: f.had[a]}; delete f.had[a]; }
  const q = a.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const ph = x => typeof x === 'string' ? x.replace(/(?<!\{)\{([^{}]*)\}(?!\})/g, (m, e) => `{${e.replace(new RegExp(`(?<![\\w.:])${q}(?![\\w(.])`, 'g'), b)}}`) : x;  // ({a}, {a[0]}, {prod(a)}, {a * b}: not {{a}}, {x.a}, {a.env}, {sbatch:a})
  const nm = x => typeof x === 'string' ? ph(x).replace(new RegExp(`(?<![\\w.:])${q}(?![\\w(])`, 'g'), b) : x;
  const sh = x => typeof x === 'string' ? ph(x).replace(new RegExp(`\\$(\\{${q}\\}|${q}(?!\\w))`, 'g'), m => m[1] === '{' ? '${' + b + '}' : '$' + b) : x;
  for (const bd of Object.values(f.build || {})) {  // (the changes to the build: their fields, a script's values; one written here: $a)
    bd.ref = ph(bd.ref); bd.cmake_args = (bd.cmake_args || []).map(ph); bd.make_args = (bd.make_args || []).map(ph);
    for (const m of bd.markers || []) m.text = ph(m.text);
    for (const x of bd.scripts || []) { x.values = (x.values || []).map(n => n === a ? b : n); x.args = ph(x.args); if (x.src !== 'repo') x.text = sh(x.text); }
  }
  f.script = ph(f.script).replace(/^([ \t]*#[ \t]*shipyard:[ \t]*for[ \t]+)(.*)$/gm, (m, s, ns) => s + ns.split(/([,\s]+)/).map(x => x === a ? b : x).join(''));  // (a block over it)
  f.tasks = nm(f.tasks);  // (its values in braces or not: {gpus} * 2, gpus * 2)
  if (f._tmpl !== undefined) f._tmpl = ph(f._tmpl);
  for (const x of f.files || []) { x.text = ph(x.text); x.name = ph(x.name); }
  const qs = x => typeof x === 'string' ? x.split(/("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')/).map((p, i) => i % 2 ? p : nm(p)).join('') : x;  // (not in quotes: a text)
  for (const o of f.outputs || []) { o.path = ph(o.path); o.when = qs(o.when); }  // (its condition: a, {a}, as the computed values)
  for (const x of f.never || []) x.when = qs(x.when);  // (and the points never run)
  if (f.profile) f.profile.command = ph(f.profile.command);
  // Post-process and the plots: the files values are taken from, a CSV value's condition ({a}: not its columns), the
  // derived columns (a, {a}), the plots' x, series, panels, rows under x, fixed values and texts ({a})
  for (const e of f.extract || []) { e.file = ph(e.file); e.where = ph(e.where); }
  for (const x of [...(f.derive || []), ...(f.computed || [])]) x.expr = nm(x.expr);  // (and the computed values)
  for (const p of f.plots || []) {
    for (const k of ['x', 'series', 'panels', 'x_also']) if (Array.isArray(p[k])) p[k] = p[k].map(x => x === a ? b : x); else if (p[k] === a) p[k] = b;  // (series, panels: one or several)
    if (/^\s*(current|latest|all|batches:.*|versions:.*)\s+where\s/i.test(p.data || '')) p.data = p.data.replace(new RegExp(`(\\s)${q}(?==)`, 'g'), `$1${b}`);  // (its selection of runs: where a=…)
    for (const k of ['title', 'xlabel', 'ylabel', 'label', 'panel_title']) p[k] = ph(p[k]);
    if (p.fixed && typeof p.fixed === 'object' && a in p.fixed && !(b in p.fixed)) p.fixed = Object.fromEntries(Object.entries(p.fixed).map(([k, v]) => [k === a ? b : k, v]));
    if (p.x_also_labels && typeof p.x_also_labels === 'object') p.x_also_labels = Object.fromEntries(Object.entries(p.x_also_labels).map(([k, v]) => [k === a && !(b in p.x_also_labels) ? b : k, ph(v)]));  // (the rows under x: their names)
  }
}
export function scriptTemplate(f, unit = f && f.one_script && formUnits(f).length > 1 ? null : formUnits(f)[0]) {  // (unit: the runs it is of; null: all, one job script for all)
  const sc = f.scaling || {}, over = sc.kind ? (sc.over || 'nodes').trim() : '';
  const L = ['#!/bin/bash'];
  if (over === 'nodes') L.push('#SBATCH --nodes={nodes}', '#SBATCH --ntasks-per-node=4');
  else if (over === 'ntasks') L.push('#SBATCH --ntasks={ntasks}');
  else if (over === 'gpus') L.push('#SBATCH --nodes=1', '#SBATCH --gpus={gpus}', '#SBATCH --ntasks={gpus}');
  else if (over === 'threads') L.push('#SBATCH --nodes=1', '#SBATCH --ntasks=1', '#SBATCH --cpus-per-task={threads}');
  else L.push('#SBATCH --nodes=1', '#SBATCH --ntasks-per-node=1');
  L.push('#SBATCH --time=00:30:00', '');
  if (over === 'threads') L.push('export OMP_NUM_THREADS={threads}');
  else if (over && !['nodes', 'ntasks', 'gpus'].includes(over)) L.push(`# {${over}}: how many ${over} this run has`);
  // the program's command line: each value of the study as --NAME {NAME}, the first input file
  const named = (f.axes || []).filter(a => (a.name || '').trim()), dims = [];  // (each value, paired values together: a block each)
  for (const a of named) {
    const z = zipOf(a), d = z && dims.find(x => x.zip === z);
    if (d) { d.names.push(a.name.trim()); d.one = d.one || !!a.one_run; } else dims.push({zip: z, names: [a.name.trim()], one: !!a.one_run});
  }
  const args = [...named.map(a => `--${a.name.trim()} {${a.name.trim()}}`), ...((f.files || []).length ? [f.files[0].name] : [])];
  const prog = prefix => `{launcher} ${(f.profile || {}).tool ? '{profile} ' : ''}${prefix}/bin/PROGRAM${args.length ? ' ' + args.join(' ') : ''} > out.txt`;
  const codes = unit ? unitCodes(unit) : formCodes(f);
  if (!(unit && unit.group !== undefined) && codes.length <= 1 && !dims.some(d => d.one)) {  // (one code (or none chosen yet), a run per point: no blocks)
    L.push("# the environment: the build's env.sh and the run settings (machine, environment, code, study)", '{env}', '');
    L.push("# runs in the run's own directory: its files are there", prog('{prefix}'));
    return L.join('\n') + '\n';
  }
  // several codes, builds that share runs, values in one run: a block of each code (written into the runs that have a build of it,
  // once per build), a block of each value (once per value in one run, else once), each point in its own directory
  L.push("# each code: its lines written into the runs that have a build of it (once per build), its environment",
    "# (its build's env.sh, the run settings) in a subshell of its own; each value: once per value of the run;",
    "# each point: its own directory ({point_dir}, output files as {point_dir}/out.txt)");
  for (const c of codes) {
    L.push(`# shipyard: for ${c}`, '(', `  {${c}.env}`);
    for (const d of dims) L.push(`  # shipyard: for ${d.names.join(', ')}`);
    L.push('  cd {point_dir}', '  ' + prog(`{${c}.prefix}`));
    for (const d of dims) L.push('  # shipyard: end');
    L.push(')', '# shipyard: end');
  }
  return L.join('\n') + '\n';
}
export function exampleFile(f) {
  const sc = f.scaling || {}, lines = ['# read by the program; {NAME} is filled in for each run'];
  if (sc.kind) lines.push(`${sc.over || 'nodes'} = {${sc.over || 'nodes'}}`, 'global_size = {global_size}', 'local_size = {local_size}');
  for (const a of f.axes || []) if (a.name.trim()) lines.push(`${a.name.trim()} = {${a.name.trim()}}`);
  if (lines.length === 1) lines.push('steps = 100', 'seed = {repeat}');
  return {name: 'input.txt', text: lines.join('\n') + '\n', fill: true, source: ''};
}
export const PH_HELP = {launcher: 'the launch command of the machine and code (Configuration → Runs): srun by default, empty without Slurm; {srun} is its old name',
  profile: 'the profiler\'s command (Job script → Profiling) in every run, empty without a profiler: {launcher} {profile} {prefix}/bin/app',
  nodes: 'nodes of the run (its #SBATCH lines, else the configuration\'s sbatch options; unless a value of yours is called nodes)', ntasks: 'tasks of the run (tasks per run; else its #SBATCH lines and the configuration\'s sbatch options: --ntasks, or nodes × --ntasks-per-node)',
  global_size: 'the whole problem (a grid, 64x64x32: its parts are {global_size[0]}, {global_size[1]}, …); {size} is the same', size: 'the same as {global_size}',
  local_size: 'the problem per one of the scaled resource (a grid: {local_size[0]}, …)',
  nodes_grid: 'how the nodes are split per direction, 2x3x4 (a count alone: the count); its parts: {nodes_grid[0]}, {nodes_grid[1]}, …',
  study: 'the name of the study', study_dir: "the study's directory on the machine", target: 'the machine (and environment)',
  repeat: 'which repeat (1, 2, …)', point: 'the values of the run in a word (also its directory name)', run_dir: "the run's own directory (it runs there)", shared_dir: 'a directory runs share, e.g. a tune cache (Repeats: shared by the repeats of a point, by default; a new one per build)',
  instance: 'the build it runs', prefix: 'where the build is installed ({prefix}/bin/…)', src: "the build's source", build: "the build's build directory",
  root: "shipyard's directory on the machine", code: 'the code', machine: 'the machine', variant: 'the variant',
  env: "the environment of the run, on a line of its own before the first launch: the build's env.sh (modules, paths), then the run settings of machine, environment, code and study, and a stop if a variable they must set is not",
  env_name: 'the environment of the machine (MACHINE%ENV: ENV)'};
export const PH_GROUPS = [['scaling', 'Scaling'], ['point', 'Your values'], ['computed', 'Computed'], ['launch', 'Launch'], ['run', 'This run'], ['build', 'Build'], ['machine', 'Machine'], ['vars', 'Build vars'], ['runvars', 'Run vars']];
export function callPreviewHtml(s, f) {  // (how a script on the source is called (Build), for the first values it is given)
  const names = (s.values || []).filter(Boolean), n = names[0];
  const axisOf = m => ((f && f.axes) || []).find(a => a.name.trim() === m);
  // (the combinations of its values the runs have: from the preview, e.g. what the scaling works out; else as typed)
  const fromRuns = [...new Map(((app.runPrev && app.runPrev.runs) || []).filter(r => r.values && names.every(m => r.values[m] !== undefined && r.values[m] !== null))
    .map(r => { const c = names.map(m => valText(r.values[m])); return [c.join('\u0000'), c]; })).values()];
  const typed = names.length === 1 && axisOf(n) ? axisValues(axisOf(n)).map(x => [x.trim()]) : [];
  const all = typed.length ? typed : fromRuns, combos = all.slice(0, 4);
  const fill = (t, c) => names.reduce((t2, m, j) => t2.replaceAll(`{${m}}`, c[j]).replace(new RegExp(`\\{${m}\\[(\\d+)\\]\\}`, 'g'), (_, i) => String(c[j]).split('x')[+i] ?? ''), t);
  const exe = s.lang === 'python' ? 'python3' : 'bash';
  const env = c => [`VALUE=${c[0]}`, ...names.map((m, j) => `${m}=${c[j]}`)].join(' ');
  const call = c => s.src === 'repo' ? `${env(c)} ${exe} ${(s.file || '').trim() || 'PATH'} ${fill((s.args || '').trim(), c)}`.trim()
    : `${env(c)} ${s.lang === 'python' ? 'python3 - <<EOF   # the script above' : 'bash -c "the script above"'}`;
  const lines = (combos.length ? combos : [names.map(m => `<${m}>`)]).map(c => call(c));
  const what = names.length > 1 ? `the values of <code>${names.map(esc).join('</code>, <code>')}</code> together` : `<code>${esc(n)}</code>`;
  return `<span class="meta">How it is called, in the source directory after the checkout (before configuring)${combos.length ? `, for ${combos.length < all.length ? `the first ${combos.length} of ${all.length}` : 'each of'} ${what}` : ` — <code>&lt;NAME&gt;</code> is its value: ${runPrevBusy ? 'working out its values…' : 'its values show once the form gives runs'}`}:</span><pre class="log" data-lang="sh">${esc(lines.join('\n'))}</pre>`;
}
export function srcCheckHtml(file) {  // (whether a script of the code is in its repository: from the preview)
  const hits = ((app.runPrev && app.runPrev.source_files) || []).filter(x => x.file === String(file || '').trim().replace(/^\.\//, ''));
  if (!file || !hits.length) return `<span class="meta">${file ? 'looked for with the preview…' : ''}</span>`;
  const bad = hits.filter(x => !x.ok);
  return bad.length ? `<span class="bad">✗ not in the repository at ${bad.map(x => esc(x.sha.slice(0, 10)) + (hits.length > 1 ? ` (${esc(x.variant)})` : '')).join(', ')}</span>`
    : `<span class="good">✓ in the repository at ${esc(hits[0].sha.slice(0, 10))}</span>`;
}
