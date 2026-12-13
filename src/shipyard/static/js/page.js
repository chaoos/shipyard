import {app} from './app.js';
import {settle, wireActions} from './builds/actions.js';
import {loadCell, pollLog, progText, renderDetail, resetLog, warnChip, wireDiagFlags, wireTargetFields} from './builds/detail.js';
import {BAD_STATES, isNew, lastDone, renderConns, renderMatrix, renderRecent, specSplits, syncSeen, wireFilter, wireMatrix} from './builds/matrix.js';
import {wireBuildSys} from './config/buildsys.js';
import {wireCommands} from './config/commands.js';
import {cfgChanged, wireConfigEditor} from './config/editor.js';
import {keepOpen, wireExplain, xcol} from './config/explain.js';
import {wireLayers} from './config/layers.js';
import {cleanLoad, loadConfig} from './config/list.js';
import {wireSteps} from './config/steps.js';
import {buildBadge, wireHistory, wireOutdatedBadges} from './history.js';
import {textView, wireLogOptions} from './lib/log.js';
import {$, ago, api, esc, fmtBytes, fmtH, ico, itemsHtml, mdBlock, mdHtml, pathCopy, q, same, toast, valText, wireCopy, wireMdPreview} from './lib/util.js';
import {comboHtml, langOf, wireCombo, wireEditors} from './lib/widgets.js';
import {plotDirty} from './plot/data.js';
import {wirePlot} from './plot/tab.js';
import {wireRunView} from './runs/events.js';
import {loadOutMatches, loadPost, outMatchHead, outMatchHtml, postDirty, scriptOutPaths, wirePost} from './runs/post.js';
import {loadRun, loadStudyForm, restoreBanner, runBuildSel, runMeta, runPoints, runToml, studyHistHtml, studyTomlHtml, studyTomlSeg, wireStudy} from './runs/study.js';
import {renderRun, renderRunInnerKeep, wireRunList} from './runs/view.js';
import {wireVerify} from './runs/verify.js';
wireOutdatedBadges();
wireLogOptions();
let hashOpen = false;
export let state = null;
// (the page's own headings: the views, the sections of Builds)
$('#nav-builds').insertAdjacentHTML('afterbegin', ico('builds'));
$('#nav-run').insertAdjacentHTML('afterbegin', ico('study'));
$('#nav-config').insertAdjacentHTML('afterbegin', ico('config'));
{ const [h1, h2] = document.querySelectorAll('#v-builds > h2'); h1.insertAdjacentHTML('afterbegin', ico('builds')); h2.insertAdjacentHTML('afterbegin', ico('recent')); }

// a study's runs: when the last of them it was looked at with (open in Runs) finished, in this browser; a study met
// for the first time counts as looked at
const RSEEN_KEY = 'shipyard.seenruns';
let rseen = null;
try { rseen = JSON.parse(localStorage.getItem(RSEEN_KEY) || 'null'); } catch { }
function syncRunSeen() {
  const st = (state.activity || {}).studies || {};
  const first = !rseen;
  if (first) rseen = {};
  let changed = first;
  for (const [n, s] of Object.entries(st)) {
    const look = view === 'run' && app.runSel === n;
    if ((!(n in rseen) || look) && rseen[n] !== s.last) { rseen[n] = s.last; changed = true; }
    if (look || first) s.new = {};
  }
  if (changed) try { localStorage.setItem(RSEEN_KEY, JSON.stringify(rseen)); } catch { }
}
export const runsNew = name => { const s = ((state && state.activity || {}).studies || {})[name]; return s ? s.new || {} : {}; };
function navAct(id, n, tip) {
  const el = $('#nav-' + id);
  let s = el.querySelector('.nact');
  if (!s) { s = document.createElement('span'); s.className = 'nact'; el.appendChild(s); }
  s.innerHTML = [['running', 'run', '▶'], ['queued', 'queued', '◷'], ['done', 'ok', '✓'], ['failed', 'err', '✕']]
    .filter(([k]) => n[k]).map(([k, c, sym]) => `<span class="${c}">${sym} ${n[k]}</span>`).join('');
  const parts = [n.running && `${n.running} running`, n.queued && `${n.queued} queued`].filter(Boolean);
  const fin = [n.done && `${n.done} done`, n.failed && `${n.failed} failed`].filter(Boolean);
  el.title = [parts.join(', '), fin.length && `finished since you last looked: ${fin.join(', ')} (${tip})`].filter(Boolean).join('\n');
}
// the tabs Builds and Runs: what is running, queued, and finished since it was looked at
export function renderNav() {
  const a = state.activity || {builds: {}, studies: {}}, b = a.builds;
  syncSeen(); syncRunSeen();
  const fresh = (state.rows || []).flatMap(r => Object.values(r.cells)).filter(isNew);
  const bad = c => { const j = [c.ok, c.last, c.partial].find(x => x && x.id === lastDone(c)); return !!j && BAD_STATES.includes(j.state); };
  navAct('builds', {running: (b.running || 0) + (b.starting || 0), queued: b.queued || 0,
                    done: fresh.filter(c => !bad(c)).length, failed: fresh.filter(bad).length},
         'the cells with a yellow border; click one');
  const ss = Object.values(a.studies), act = k => ss.reduce((n, s) => n + (s.active[k] || 0), 0);
  const nw = ss.reduce((o, s) => { for (const [k, v] of Object.entries(s.new || {})) o[k === 'completed' ? 'done' : 'failed'] += v; return o; }, {done: 0, failed: 0});
  navAct('run', {running: act('running'), queued: act('waiting') + act('submitting') + act('pending'), ...nw},
         'the studies marked in the list; open one');
}
wireMatrix();
wireMdPreview();
wireFilter();
wireDiagFlags();
wireCombo();
wireTargetFields();
wireActions();

export function setHash() {
  if (view !== 'builds') return;
  // (code:variant@machine: one reading; a study's build, default[+…]#…: #/build/ID)
  const h = app.sel && app.shownBuild !== null && !/^[\w.\/:-]+$/.test(app.sel.variant) ? `#/build/${app.shownBuild}`
    : app.sel ? `#${app.sel.code}${app.sel.variant !== 'default' ? ':' + app.sel.variant : ''}@${app.sel.machine.replace('%', '%25')}` : ' ';
  history.replaceState(null, '', h === ' ' ? location.pathname : h);
}
function fromHash() {
  let h = location.hash.slice(1);
  try { h = decodeURIComponent(h); } catch (e) { /* (a bare % of M%E typed in) */ }
  const c = h.match(/^\/config(?:\/(machines|codes)(?:\/([\w-]+))?)?$/), rm = h.match(/^\/runs?(?:\/([\w.-]+))?$/), bm = h.match(/^\/build\/(\d+)$/);
  if (bm) {  // (one build, e.g. from a study: its cell, that build shown)
    view = 'builds';
    const id = +bm[1];
    api(`/api/build/${id}`).then(b => {
      app.sel = {code: b.code, machine: b.machine, variant: b.variant}; app.shownBuild = id; resetLog(); app.cellData = null; app.tab = 'log';
      $('#detail').innerHTML = ''; if (state) renderMatrix(); loadCell();
    }).catch(e => toast(`build ${id}: ${e.message}`, 6000));
  } else if (rm) {
    view = 'run';
    if ((rm[1] || null) !== app.runSel) { app.runSel = rm[1] || null; app.runData = null; app.sfScriptCode = null; app.runResTarget = ''; app.runReps = null; app.runPick = null; runPoints.clear(); runBuildSel.clear(); app.runOn = ''; app.runForm = null; app.runFormFor = undefined; app.runFormDirty = false; app.runFormErr = null; if (app.runSel) app.runNew = false; }
  } else if (c) {
    view = 'config';
    app.cfgSel = c[1] ? {kind: c[1], name: c[2] && c[2] !== '_new' ? c[2] : null} : null;
  } else {
    view = 'builds';
    let alts = /^[\w.-]+(:[\w.\/:-]+)?@[\w.%\/:-]+$/.test(h) ? specSplits(h) : [];
    // (an older link code@machine:variant: the reading that is a cell, if the matrix is there yet)
    if (alts.length > 1 && state) alts = alts.filter(([c, m, v]) => state.rows.some(r => r.code === c && r.variant === (v || 'default') && r.cells[m])).concat(alts);
    if (alts.length) { const [c, m, v] = alts[alts.length > 1 && !state ? 1 : 0]; app.sel = {code: c, machine: m, variant: v || 'default'}; app.shownBuild = null; resetLog(); app.cellData = null; }
    hashOpen = alts.length > 1 && !state;  // (read again when the matrix is there)
  }
  $('#v-builds').hidden = view !== 'builds';
  $('#v-config').hidden = view !== 'config';
  $('#v-run').hidden = view !== 'run';
  $('#nav-run').classList.toggle('active', view === 'run');
  $('#nav-builds').classList.toggle('active', view === 'builds');
  $('#nav-config').classList.toggle('active', view === 'config');
  if (view === 'config' && app.cfgSel && app.cfgSel.kind === 'machines' && app.cfgSel.name) cleanLoad(app.cfgSel.name);  // (back: its clean-up as it is now)
  if (state) renderNav();
}

export let view = 'builds';
wireEditors();
wireExplain();
wireCommands();
wireBuildSys();
wireLayers();
wireSteps();
wireConfigEditor();
wireStudy();
wireHistory();
wirePost();
wirePlot();

// --- the form of a study: everything it is (the page writes its study.toml, job script, files and hooks) ---------
export let runPrevBusy = false;
let runPrevTimer = null, runTestBusy = false;
export let runTry = {src: '', file: 'stdout', text: '', out: null, busy: false};
// (the builds the form's runs need: tab Build)  // (the study's changes to the source, tried on a copy of it)  // (Try it, of the data taken from each run)  // (the form's tab shown; the form as last saved)
export const STUDY_DEFAULTS = () => {
  const f = {name: '', title: '', description: '', code: Object.keys(runMeta.codes || {})[0] || '', variants: ['default'], targets: [],
    commit: 'pin', repeats: '1', warmup: '', shared: {scope: 'point', per_build: true}, launcher: '', outputs: [], results: '', array_limit: '', on: [], build_target: '', tasks: '',
    scaling: {kind: '', over: 'nodes', counts: '', size: ''}, axes: [], uses: [], profile: {tool: '', command: '', setup: '', runs: 'first'}, script: '', files: [], extract: [], hooks: '', hooks_file: ''};
  f.script = f._tmpl = scriptTemplate(f);
  return f;
};
export function startNewStudy() {
  app.runNew = true; app.runForm = STUDY_DEFAULTS(); app.runFormFor = null; app.runFormInfo = {}; app.runFormDirty = false; app.runFormErr = null; app.runRestore = null; app.runRestoreOf = null;
  app.runPrev = null; app.runPrevPick = null; app.runTest = null; app.runFormTab = 'where'; app.runFormOrig = null; app.runProf = {}; app.jobOpen = {}; app.runSrc = {busy: false, out: null, sent: null}; app.runProgs = {busy: false, out: null}; app.runPatch = {busy: false, files: null, key: null, err: null, find: '', open: null, browse: false, dirs: new Set(), tree: null}; clearTimeout(app.runBuilds.timer); app.runBuilds = {busy: false, out: null, sent: null, timer: null};
}
// an example job script that fits the scaling chosen (kept up to date while it is not edited)
// the names of the form's values, by where they are defined (to follow a renamed one)
export const valueSlots = f => {
  const sc = f.scaling || {}, over = (sc.over || 'nodes').trim();
  return [...(sc.kind ? [['over', over], ['grid', over + '_grid']] : []), ...(f.axes || []).map((a, i) => ['axis' + i, (a.name || '').trim()])];
};
// a value renamed (a → b): what refers to it follows: the uses (their value, text, arguments), the job script, the
// files, the output paths, profiling ({a}, {a[0]}, and $a, ${a} in a script on the source), the computed values,
// Post-process and the plots
export function renameValue(f, a, b) {
  const q = a.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const ph = x => typeof x === 'string' ? x.replace(/(?<!\{)\{([^{}]*)\}(?!\})/g, (m, e) => `{${e.replace(new RegExp(`(?<![\\w.:])${q}(?![\\w(.])`, 'g'), b)}}`) : x;  // ({a}, {a[0]}, {prod(a)}, {a * b}: not {{a}}, {x.a}, {a.env}, {sbatch:a})
  const nm = x => typeof x === 'string' ? ph(x).replace(new RegExp(`(?<![\\w.:])${q}(?![\\w(])`, 'g'), b) : x;
  const sh = x => typeof x === 'string' ? ph(x).replace(new RegExp(`\\$(\\{${q}\\}|${q}(?!\\w))`, 'g'), m => m[1] === '{' ? '${' + b + '}' : '$' + b) : x;
  for (const u of f.uses || []) {
    if (u.value === a) u.value = b;
    if (Array.isArray(u.values)) u.values = u.values.map(n => n === a ? b : n);
    u.text = u.as === 'script' ? sh(u.text) : ph(u.text);
  }
  f.script = ph(f.script).replace(/^([ \t]*#[ \t]*shipyard:[ \t]*for[ \t]+)(.*)$/gm, (m, s, ns) => s + ns.split(/([,\s]+)/).map(x => x === a ? b : x).join(''));  // (a block over it)
  f.tasks = nm(f.tasks);  // (its values in braces or not: {gpus} * 2, gpus * 2)
  if (f._tmpl !== undefined) f._tmpl = ph(f._tmpl);
  for (const x of f.files || []) { x.text = ph(x.text); x.name = ph(x.name); }
  for (const o of f.outputs || []) o.path = ph(o.path);
  if (f.profile) f.profile.command = ph(f.profile.command);
  // Post-process and the plots: the files values are taken from, a CSV value's condition ({a}: not its columns), the
  // derived columns (a, {a}), the plots' x, series, panels, fixed values and texts ({a})
  for (const e of f.extract || []) { e.file = ph(e.file); e.where = ph(e.where); }
  for (const x of [...(f.derive || []), ...(f.computed || [])]) x.expr = nm(x.expr);  // (and the computed values)
  for (const p of f.plots || []) {
    for (const k of ['x', 'series', 'panels']) if (p[k] === a) p[k] = b;
    for (const k of ['title', 'xlabel', 'ylabel', 'label', 'panel_title']) p[k] = ph(p[k]);
    if (p.fixed && typeof p.fixed === 'object' && a in p.fixed && !(b in p.fixed)) p.fixed = Object.fromEntries(Object.entries(p.fixed).map(([k, v]) => [k === a ? b : k, v]));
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
  // the program's command line: {args} (the values used as flags), each other value of the study as --NAME {NAME}, the first input file
  const uses = (f.uses || []).filter(u => u.value), flags = uses.some(u => u.as === 'flag');
  const used = new Set(uses.flatMap(u => [u.value, ...(u.values || [])]));
  const named = (f.axes || []).filter(a => (a.name || '').trim()), dims = [];  // (each value, paired values together: a block each)
  for (const a of named) {
    const z = zipOf(a), d = z && dims.find(x => x.zip === z);
    if (d) { d.names.push(a.name.trim()); d.one = d.one || !!a.one_run; } else dims.push({zip: z, names: [a.name.trim()], one: !!a.one_run});
  }
  const args = [...(flags ? ['{args}'] : []), ...named.map(a => a.name.trim()).filter(n => !used.has(n)).map(n => `--${n} {${n}}`), ...((f.files || []).length ? [f.files[0].name] : [])];
  const prog = prefix => `{launcher} ${(f.profile || {}).tool ? '{profile} ' : ''}${prefix}/bin/PROGRAM${args.length ? ' ' + args.join(' ') : ''} > out.txt`;
  const codes = unit ? unitCodes(unit) : formCodes(f);
  if (!(unit && unit.group !== undefined) && codes.length === 1 && !dims.some(d => d.one)) {  // (one code, a run per point: no blocks)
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
  if (sc.kind) lines.push(`${sc.over || 'nodes'} = {${sc.over || 'nodes'}}`, 'size = {size}', 'local_size = {local_size}');
  for (const a of f.axes || []) if (a.name.trim()) lines.push(`${a.name.trim()} = {${a.name.trim()}}`);
  if (lines.length === 1) lines.push('steps = 100', 'seed = {repeat}');
  return {name: 'input.txt', text: lines.join('\n') + '\n', fill: true, source: ''};
}
const PH_HELP = {launcher: 'the launch command of the machine and code (Configuration → Runs): srun by default, empty without Slurm; {srun} is its old name',
  args: 'the values used as command-line flags (What varies → used as), e.g. --solver cg',
  profile: 'the profiler\'s command (Job script → Profiling) in the runs profiled (repeat 1, or every run), empty in the others and without a profiler: {launcher} {profile} {prefix}/bin/app',
  nodes: 'nodes of the run (its #SBATCH lines, unless a value of yours is called nodes)', ntasks: 'tasks of the run (its #SBATCH lines: --ntasks, or nodes × --ntasks-per-node)',
  size: 'the whole problem (a grid, 64x64x32: its parts are {size[0]}, {size[1]}, …)', local_size: 'the problem per one of the scaled resource (a grid: {local_size[0]}, …)',
  nodes_grid: 'how the nodes are split per direction, 2x3x4 (a count alone: the count); its parts: {nodes_grid[0]}, {nodes_grid[1]}, …',
  study: 'the name of the study', study_dir: "the study's directory on the machine", target: 'the machine (and environment)',
  repeat: 'which repeat (1, 2, …)', point: 'the values of the run in a word (also its directory name)', run_dir: "the run's own directory (it runs there)", shared_dir: 'a directory runs share, e.g. a tune cache (Repeats: shared by the repeats of a point, by default; a new one per build)',
  instance: 'the build it runs', prefix: 'where the build is installed ({prefix}/bin/…)', src: "the build's source", build: "the build's build directory",
  root: "shipyard's directory on the machine", code: 'the code', machine: 'the machine', variant: 'the variant',
  env: "the environment of the run, on a line of its own before the first launch: the build's env.sh (modules, paths), then the run settings of machine, environment, code and study, and a stop if a variable they must set is not",
  env_name: 'the environment of the machine (MACHINE%ENV: ENV)'};
const PH_GROUPS = [['scaling', 'Scaling'], ['point', 'Your values'], ['computed', 'Computed'], ['launch', 'Launch'], ['run', 'This run'], ['build', 'Build'], ['machine', 'Machine'], ['vars', 'Build vars'], ['runvars', 'Run vars']];
// how a value gets into the runs ([[use]]): [kind, when, label, default text ({name}: the value's name), help]
const USE_KINDS = [
  ['flag', 'run', 'command-line flag', '--{name} {}', 'the argument(s), <code>{}</code> the value: all flags go to <code>{args}</code> of the job script, e.g. <code>{launcher} {prefix}/bin/app {args}</code>'],
  ['file', 'run', 'line in an input file', '{name} = {}', 'the line, <code>{}</code> the value: it replaces the lines of the run\'s file that begin the same way (<code>steps =</code> …), else it is added at the end (a file of step Files, or a new one)'],
  ['env', 'run', 'environment variable', '{name}', 'its name: set to the value (exported) before the job script runs'],
  ['cmake', 'build', 'CMake flag', '-D{name}={}', 'added to the cmake call of the code\'s configure command (or where it has <code>{study_cmake_args}</code>); <code>{}</code> the value, <code>{NAME[0]}</code> the first part of 8x8x4'],
  ['make', 'build', 'make variable', '{name}={}', 'given to make as on its command line (by MAKEFLAGS, or where the build command has <code>{study_make_args}</code>)'],
  ['template', 'build', 'marker in a file of the code', '@{name}@', 'the marker, replaced by the value in that file of the source (path in the repository); <code>config.h.in</code> is written to <code>config.h</code>, other files are changed in place'],
  ['branch', 'build', 'branch, tag or commit of the code', '{}', 'each value is a branch, tag or commit of the code (in its local clone, else <code>origin/</code>…): a build of each, to compare them (e.g. a performance regression). With <i>commit: pin</i> each is pinned to its commit when the study is first submitted; <i>follow</i> builds what it is at each submit. The text is the name, <code>{}</code> the value (e.g. <code>release/{}</code>). One value only'],
  ['patch', 'build', 'patch the code', '', 'filled into the edits chosen (tab <a data-sftab="patch">Patch</a>): <code>{NAME}</code>, or a part of 8x8x4 <code>{NAME[0]}</code>, in the lines an edit adds or changes is the value of each point, before the code is built. A value of the study without this use is filled into every edit it is in'],
  ['script', 'build', 'script on the source', '', 'run in the source directory after the checkout, before configuring, in the build\'s environment (its modules); the value is <code>$VALUE</code> (and <code>$NAME</code>). Written here, or a script of the code itself: its path in the repository (checked at the commit the study builds) and its <i>arguments</i>, written as on a command line, where <code>{}</code> (or <code>{NAME}</code>) is the value: <code>--size {} --verbose</code> calls it with <code>--size 16 --verbose</code> for the value 16; the parts of a value like <code>2x3x4</code> are <code>{NAME[0]}</code>, <code>{NAME[1]}</code>, … (<code>--px {NAME[0]} --py {NAME[1]}</code>). <i>How it is called</i> shows the call for each value'],
];
const USE_KIND = Object.fromEntries(USE_KINDS.map(k => [k[0], k]));
const useDefault = (u) => (USE_KIND[u.as] || USE_KIND.flag)[3].replaceAll('{name}', u.value || 'NAME');
const useText = u => {
  const k = USE_KIND[u.as] || USE_KIND.flag;
  if (u.as === 'branch') return `${u.value} → branch of the code${(u.text || '').trim() && u.text.trim() !== '{}' ? `: ${u.text.trim()}` : ''}`;
  if (u.as === 'patch') return `${u.value} → patch of the code: ${(u.patches || []).join(', ') || '(no edit chosen)'}`;
  if (u.as === 'script') return `${useNames(u).join(', ')} → ${u.src === 'repo' ? `script of the code: ${u.file} ${(u.text || '').trim() || '{}'}` : `script on the source (${u.lang || 'shell'})`}`;
  return `${u.value} → ${k[2]}: ${(u.text || '').trim() || useDefault(u)}${u.file ? ` in ${u.file}` : ''}`;
};
const useNames = u => u.as === 'script' && (u.values || []).filter(Boolean).length ? [...new Set(u.values.filter(Boolean))] : [u.value || ''];
export function callPreviewHtml(u, f) {  // (how a script on the source is called, for the first values of its value(s))
  const names = useNames(u).map(n => n || 'NAME'), n = names[0];
  const axisOf = m => ((f && f.axes) || []).find(a => a.name.trim() === m);
  // (the combinations of its values the runs have: from the preview, e.g. what the scaling works out; else as typed)
  const fromRuns = [...new Map(((app.runPrev && app.runPrev.runs) || []).filter(r => r.values && names.every(m => r.values[m] !== undefined && r.values[m] !== null))
    .map(r => { const c = names.map(m => valText(r.values[m])); return [c.join('\u0000'), c]; })).values()];
  const typed = names.length === 1 && axisOf(n) ? axisValues(axisOf(n)).map(x => [x.trim()]) : [];
  const all = typed.length ? typed : fromRuns, combos = all.slice(0, 4);
  const fill = (t, c) => names.reduce((t2, m, j) => t2.replaceAll(`{${m}}`, c[j]).replace(new RegExp(`\\{${m}\\[(\\d+)\\]\\}`, 'g'), (_, i) => String(c[j]).split('x')[+i] ?? ''), t.replaceAll('{}', c[0]));
  const exe = u.lang === 'python' ? 'python3' : 'bash';
  const env = c => [`VALUE=${c[0]}`, ...names.map((m, j) => `${m}=${c[j]}`)].join(' ');
  const call = c => u.src === 'repo' ? `${env(c)} ${exe} ${(u.file || '').trim() || 'PATH'} ${fill((u.text || '').trim() || '{}', c)}`
    : `${env(c)} ${u.lang === 'python' ? 'python3 - <<EOF   # the script above' : 'bash -c "the script above"'}`;
  const lines = (combos.length ? combos : [names.map(m => `<${m}>`)]).map(c => call(c));
  const what = names.length > 1 ? `the values of <code>${names.map(esc).join('</code>, <code>')}</code> together` : `<code>${esc(n)}</code>`;
  return `<span class="meta">How it is called, in the source directory after the checkout (before configuring)${combos.length ? `, for ${combos.length < all.length ? `the first ${combos.length} of ${all.length}` : 'each of'} ${what}` : ` — <code>&lt;NAME&gt;</code> is its value: ${runPrevBusy ? 'working out its values…' : 'its values show once the form gives runs'}`}:</span><pre class="log" data-lang="sh">${esc(lines.join('\n'))}</pre>`;
}
function srcCheckHtml(file) {  // (whether a script of the code is in its repository: from the preview)
  const hits = ((app.runPrev && app.runPrev.source_files) || []).filter(x => x.file === String(file || '').trim().replace(/^\.\//, ''));
  if (!file || !hits.length) return `<span class="meta">${file ? 'looked for with the preview…' : ''}</span>`;
  const bad = hits.filter(x => !x.ok);
  return bad.length ? `<span class="bad">✗ not in the repository at ${bad.map(x => esc(x.sha.slice(0, 10)) + (hits.length > 1 ? ` (${esc(x.variant)})` : '')).join(', ')}</span>`
    : `<span class="good">✓ in the repository at ${esc(hits[0].sha.slice(0, 10))}</span>`;
}
function sfld(label, key, value, o = {}) {
  const ph = o.ph ? ` placeholder="${esc(o.ph)}"` : '';
  const input = o.html !== undefined ? o.html : o.md ? `<textarea data-s="${key}" class="mdta" data-md rows="${Math.max(3, Math.min(16, String(value || '').split('\n').length + 1))}" spellcheck="true"${ph}>${esc(value)}</textarea><div class="mdprev md">${mdHtml(value)}</div>`
    : o.area ? `<textarea data-s="${key}"${o.lang ? ` data-lang="${o.lang}"` : ''} class="${o.mono ? 'mono' : ''}" rows="${o.rows || Math.min(16, String(value || '').split('\n').length + 1)}" spellcheck="false"${ph}>${esc(value)}</textarea>`
    : `<input type="text" data-s="${key}" class="${o.mono ? 'mono' : ''}" value="${esc(value)}" spellcheck="false"${ph}${o.list ? ` list="${o.list}"` : ''}>`;
  return `<label>${label}</label><div>${input}${o.hint ? `<div class="hint">${o.hint}</div>` : ''}</div>`;
}
// The fields a problem names (*tasks per run*): a link to it, and the field marked while the preview has the problem
const FIELD_LINKS = {'tasks per run': ['script', 'tasks']};
const probHtml = text => esc(text).replace(/\*([^*]+)\*/g, (m, n) => FIELD_LINKS[n] ? `<a data-sffield="${FIELD_LINKS[n][1]}" data-sftab="${FIELD_LINKS[n][0]}" title="Go to the field">${n}</a>` : m);
// Where a problem is in the study's form, from its text: the job script (a line of it), a machine's sbatch options or env
// lines, an output file, a computed value, an input file, a value's use, a patch, and the field with an unknown
// {placeholder} (where the text names no field, or within the one it names). {css | row, name, key, field; line; ph
// (the placeholder's name), bare (it is a name in an expression), tab (only the tab), label}; null: none
function errSpot(msg) {
  const s = String(msg || ''), ph = (s.match(/unknown placeholder \{([^}\[\s]+)/) || [])[1] || null;
  let m, at = null;
  if (/\*tasks per run\*/.test(s)) at = {css: '[data-s="tasks"]', label: 'tasks per run'};
  else if (/\{shared_dir\}: the repeats of a point share it/.test(s)) at = {css: '[data-s="warmup"]', label: 'warm-up repeats'};
  else if (/\{shared_dir\}: \[shared\] scope/.test(s)) at = {css: '[data-s="shared.scope"]', label: 'shared directory'};
  else if ((m = s.match(/(?:^|: )([^\s:]+) is taken from (\S+), which/))) at = {pp: m[1], ppfile: m[2], label: `value ${m[1]} (Post-process)`};
  else if ((m = s.match(/job script(?:, line (\d+))?/))) at = {css: '[data-s="script"]', line: m[1] ? +m[1] : null, label: 'job script' + (m[1] ? `, line ${m[1]}` : '')};
  else if ((m = s.match(/\bon\.(\S+?) (env|sbatch)\b/))) at = {css: `[data-srow="on"][data-key="${CSS.escape(m[1])}"] [data-r="${m[2]}"]`, label: `${m[2] === 'env' ? 'env lines' : 'sbatch options'} on ${m[1]}`};
  else if ((m = s.match(/output file ([^\s:]+)/))) at = {row: 'outputs', name: m[1], field: 'path', label: `output file ${m[1]}`};
  else if ((m = s.match(/computed value ([^\s:=]+)/))) at = {row: 'computed', name: m[1], field: 'expr', bare: true, label: `computed value ${m[1]}`};
  else if ((m = s.match(/(?:^|: )file ([^\s:]+)/))) at = {row: 'files', name: m[1], field: 'text', label: `input file ${m[1]}`};
  else if ((m = s.match(/(?:^|: )(\w+) used as /))) at = {row: 'uses', key: 'value', name: m[1], field: 'text', label: `${m[1]} used as …`};
  else if ((m = s.match(/patch of ([^\s:]+)/))) at = {tab: 'patch', label: `patch of ${m[1]}`};
  if (!at && !ph) return null;
  return {...(at || {label: `the field with {${ph}}`}), ph};
}
// The field of a spot in the form shown, and what to select in it: {el, a, b (the line, the placeholder in it), tab}
function errField(sp) {
  const form = $('#study-form');
  if (!form) return null;
  const re = sp.ph ? new RegExp(sp.bare ? `\\b${sp.ph.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b` : `\\{${sp.ph.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(\\[[^\\]]*\\])?\\}`) : null;
  let el = null;
  if (sp.css) el = form.querySelector(sp.css);
  else if (sp.row) {
    const r = [...form.querySelectorAll(`[data-srow="${sp.row}"]`)].find(x => ((x.querySelector(`[data-r="${sp.key || 'name'}"]`) || {}).value || '').trim() === sp.name);
    el = r && (r.querySelector(`[data-r="${sp.field}"]`) || r.querySelector(`[data-r="${sp.key || 'name'}"]`));
  }
  if ((!el || (re && !sp.line && !re.test(el.value || ''))) && re && !sp.bare) {  // (named nowhere, or not in the field named: the field that has it)
    el = [...form.querySelectorAll('textarea, input[type=text]')].find(e => re.test(e.value)) || el;
  }
  if (!el) return sp.tab ? {tab: sp.tab} : null;
  const v = el.value || '';
  let a = 0, b = 0;
  if (sp.line) { const ls = v.split('\n'); a = ls.slice(0, sp.line - 1).reduce((n, l) => n + l.length + 1, 0); b = a + (ls[sp.line - 1] || '').length; }
  const hit = re && re.exec(sp.line ? v.slice(a, b) : v);
  if (hit) { a += hit.index; b = a + hit[0].length; }
  return {el, a, b, tab: (el.closest('[data-sfpanel]') || {dataset: {}}).dataset.sfpanel};
}
// A problem's text, with a link to where it is in the form (errSpot)
export const errHtml = msg => { const sp = /\*[^*]+\*/.test(msg) ? null : errSpot(msg); return probHtml(msg) + (sp ? ` <a class="errgo" data-errgo="${esc(JSON.stringify(sp))}" title="Go there: ${sp.pp ? 'Post-process' : 'Settings'}, the field">→ ${esc(sp.label)}</a>` : ''); };
export async function errGo(sp) {  // (Settings, the form, the field: the line or the placeholder selected)
  if (sp.pp) return ppGo(sp.pp, sp.ppfile);
  if (app.runTab !== 'settings' && !(app.runData && app.runData.error)) {
    if (app.runTab === 'process' && postDirty() && !confirm('Discard the post-processing you have not saved?')) return;
    if (app.runTab === 'plot' && plotDirty()) { if (!confirm('Discard the plots you have not saved?')) return; app.runPlot.plots = JSON.parse(app.runPlot.orig); app.runPlot.pick = null; }
    app.runTab = 'settings';
    if (app.runFormFor !== app.runSel) { renderRun(); await loadStudyForm(); }
    renderRun();
  }
  if (runToml && (runToml.on || runToml.hist)) {  // (the TOML or the history: the form instead)
    if (app.runFormInfo.toml_error) return toast('The file does not read as TOML: put it right in the TOML first', 6000);
    if (formDirty() && !confirm('The TOML has changes not saved. Discard them?')) return;
    runToml.on = false; runToml.hist = false; app.runFormDirty = false; app.runFormErr = null;
    renderRun();
  }
  await new Promise(r => setTimeout(r, 30));  // (the code editors set up first: they move their textarea)
  const at = errField(sp);
  if (!at) return toast(sp.ph ? `{${sp.ph}} is not in the study's settings: it is in the configuration (the machine's or the code's run settings)` : 'Not found in the study\'s settings', 7000);
  if (at.tab) showFormTab(at.tab);
  if (!at.el) return;
  const row = at.el.closest('.srow.fcoll.closed');
  if (row) { const tg = row.querySelector('.subtog'); if (tg) tg.click(); }
  const jb = at.el.closest('.jbody[hidden]'); if (jb) jobToggle(+jb.dataset.jbody, true);
  const box = at.el.closest('.ced') || at.el;
  at.el.focus({preventScroll: true});
  if (at.b > at.a) at.el.setSelectionRange(at.a, at.b);
  const n = at.b > at.a ? at.el.value.slice(0, at.a).split('\n').length : 0, line = n && box !== at.el ? box.querySelector(`.ced-hl .l[data-n="${n}"]`) : null;
  (line || box).scrollIntoView({block: 'center'});
  box.classList.remove('flash'); void box.offsetWidth; box.classList.add('flash');
}
async function ppGo(name, file) {  // (Post-process, the value taken of this name (of several: the one of this file): opened, its file field)
  if (app.runTab !== 'process') {
    if (app.runTab === 'settings' && formDirty() && !confirm('Discard the changes you have not saved?')) return;
    if (app.runTab === 'settings') { app.runFormFor = undefined; app.runFormDirty = false; }
    app.runTab = 'process';
    renderRun();
    if (!app.runPost || app.runPost.name !== app.runSel) await loadPost();
  }
  await new Promise(r => setTimeout(r, 30));
  const rows = [...document.querySelectorAll('#pp-editor [data-pprow="extract"]')].filter(r => ((r.querySelector('[data-r="name"]') || {}).value || '').trim() === name);
  const row = rows.find(r => file && ((r.querySelector('[data-r="file"]') || {}).value || '').trim() === file) || rows[0];
  if (!row) return toast(`No value ${name} in Post-process (as it is now)`, 6000);
  if (row.classList.contains('closed')) { const tg = row.querySelector('[data-pptog]'); if (tg) tg.click(); }
  const el = row.querySelector('[data-r="file"]') || row.querySelector('[data-r="name"]');
  el.focus({preventScroll: true}); if (el.select) el.select();
  row.scrollIntoView({block: 'center'});
  row.classList.remove('flash'); void row.offsetWidth; row.classList.add('flash');
}
function fieldProblems() {  // ({field: the first problem naming it} of the preview)
  const p = app.runPrev, out = {};
  if (!p) return out;
  for (const x of [p.error, ...(p.problems || []), ...(p.runs || []).map(r => r.problem)]) {
    if (!x) continue;
    for (const [n, [, key]] of Object.entries(FIELD_LINKS)) if (x.includes(`*${n}*`) && !out[key]) out[key] = x;
  }
  return out;
}
export function markFields() {
  const root = $('#study-form');
  if (!root) return;
  const probs = fieldProblems();
  for (const [, [tab, key]] of Object.entries(FIELD_LINKS)) {
    const el = root.querySelector(`[data-s="${key}"]`), msg = probs[key];
    if (el) { el.classList.toggle('ferr', !!msg); el.setAttribute('aria-invalid', msg ? 'true' : 'false'); }
    const box = root.querySelector(`[data-ferr="${key}"]`);
    if (box) box.innerHTML = msg ? '⚠ ' + esc(msg.replace(/\*([^*]+)\*/g, '$1')) : '';
    const tb = root.querySelector(`.stabs [data-sftab="${tab}"]`);
    if (tb) tb.classList.toggle('haserr', Object.entries(FIELD_LINKS).some(([, [t, k]]) => t === tab && probs[k]));
  }
}
// what tasks per run could be: one per GPU of the scaling, else from the #SBATCH lines
const tasksHint = f => { const o = ((f.scaling || {}).over || '').trim(); return o && o !== 'nodes' && o !== 'ntasks' ? `{${o}}  (empty: from the #SBATCH lines)` : 'empty: from the #SBATCH lines'; };
wireCopy();
const sselect = (key, value, opts) => `<select data-s="${key}">${opts.map(([v, l]) => `<option value="${esc(v)}" ${v === value ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
// values as typed (as the server's parse_list): separated by commas or new lines (else spaces); start:stop:step (or
// start:stop) its whole numbers, stop included (4:16:4: 4, 8, 12, 16); one in quotes as it is
const RANGE_RE = /^\s*(-?\d+)\s*:\s*(-?\d+)\s*(?::\s*(-?\d+)\s*)?$/;
function rangeVals(x) {  // (null: not a range; {error}: one that gives no values)
  const m = RANGE_RE.exec(x);
  if (!m) return null;
  const a = +m[1], b = +m[2], k = m[3] !== undefined ? +m[3] : 1;
  if (!k) return {error: `${x.trim()}: a step of 0`};
  if ((b - a) * k < 0) return {error: `${x.trim()}: no values: from ${a} the step ${k} goes away from ${b}${b < a ? ` (down: a step below 0, e.g. ${a}:${b}:-1)` : ''}`};
  const n = Math.floor((b - a) / k) + 1;
  if (n > 10000) return {error: `${x.trim()}: ${n} values (at most 10000)`};
  return Array.from({length: n}, (_, i) => String(a + i * k));
}
const splitRaw = t => (/[,\n]/.test(t || '') ? String(t).split(/[,\n]+/) : String(t || '').trim().split(/\s+/)).filter(x => x.trim());
const splitVals = t => splitRaw(t).flatMap(x => { const r = rangeVals(x); return r && !r.error ? r : [x]; });
const axisValues = a => splitVals(a.values);
// under a value's field: what its ranges give (4:16:4 = 4, 8, 12, 16), or what is wrong with one
function rangeNoteHtml(t) {
  const rs = splitRaw(t).map(rangeVals).filter(Boolean);
  if (!rs.length) return '';
  const bad = rs.find(r => r.error);
  if (bad) return `<span class="bad">${esc(bad.error)}</span>`;
  const v = splitVals(t);
  return `<span class="meta">= ${esc(v.length > 12 ? [...v.slice(0, 10), '…', v[v.length - 1]].join(', ') : v.join(', '))} (${v.length} value${v.length > 1 ? 's' : ''})</span>`;
}
// the counts or sizes of the scaling that do not read (as the server checks them): x1x2x2x2 (an x too many), 2xx2, 1x0, 4a
const NUM_RE = '\\d+(?:\\.\\d*)?(?:e[+-]?\\d+)?';
const scalingBad = (text, k) => splitVals(text).map(x => x.trim()).filter(x =>
  !(k === 'counts' ? /^0*[1-9]\d*(?:\s*x\s*0*[1-9]\d*)*$/i : new RegExp(`^${NUM_RE}(?:\\s*x\\s*${NUM_RE})*$`, 'i')).test(x));
const scalingBadText = (bad, k) => bad.length ? `${bad.map(x => `<code>${esc(x)}</code>`).join(', ')}: ${k === 'counts' ? 'not a whole number (4) or a grid (2x2x1)' : 'not a number or a grid (256x256x256)'}${bad.some(x => /^x|x$|xx/i.test(x)) ? ' (an x too many)' : ''}` : '';
export function markScaling(inp) {  // (the field red, and what does not read below it)
  const k = inp.dataset.s.split('.')[1], bad = scalingBad(inp.value, k), m = inp.closest('.vrow') && inp.closest('.vrow').querySelector(`[data-scbad="${k}"]`);
  inp.classList.toggle('invalid', bad.length > 0);
  if (m) m.innerHTML = scalingBadText(bad, k);
}
// a value's group of paired values: '' (not paired: every combination), else its name (A, B …: the values of a group go
// through their values together, the groups are crossed); true: the one group of before
const zipOf = a => a.zip === true ? 'A' : String(a.zip || '').trim();
function zipGroups(f) {  // ({A: [values …]} of the named ones)
  const g = {};
  for (const a of (f.axes || []).filter(a => a.name.trim() && zipOf(a))) (g[zipOf(a)] = g[zipOf(a)] || []).push(a);
  return g;
}
export function pointCount(f) {
  const named = (f.axes || []).filter(a => a.name.trim());
  let prod = named.filter(a => !zipOf(a)).reduce((n, a) => n * axisValues(a).length, 1);
  const sc = f.scaling || {};
  if (sc.kind) prod *= splitVals(sc.counts).length * splitVals(sc.size).length;
  const groups = Object.entries(zipGroups(f));
  for (const [g, as] of groups) {
    const ls = [...new Set(as.map(a => axisValues(a).length))];
    if (ls.length > 1) return `<span class="cellerr">the paired values${groups.length > 1 ? ' ' + esc(g) : ''} need as many values each (${as.map(a => `${esc(a.name.trim())}: ${axisValues(a).length}`).join(', ')})</span>`;
    prod *= ls[0];
  }
  // (values in one run: each run has all their values; a group of paired values once)
  const inOne = named.filter(a => a.one_run), seen = new Set();
  let per = 1;
  for (const a of inOne) { const g = zipOf(a); if (g && seen.has(g)) continue; if (g) seen.add(g); per *= axisValues(a).length; }
  // (each build, a code with a variant: points of its own; a run group: one run of a point of each)
  const nb = Math.max(1, buildIds(f).length), units = formUnits(f), grouped = units.some(u => u.group !== undefined);
  const per1 = units.reduce((m, u) => m + (u.group !== undefined ? 1 : u.builds.length), 0) || 1;  // (runs of one point of the values)
  const n = prod * nb, t = (f.targets || []).length, r = Math.max(1, parseInt(f.repeats) || 1), k = per > 0 ? prod / per * per1 : 0;
  const w = parseInt(f.warmup) || 0;
  const why = [...new Set(inOne.map(a => zipOf(a) ? 'paired ' + zipOf(a) : a.name.trim()))].map(esc).concat(grouped ? ['the builds of a run group'] : []);
  const runs = k !== n ? `${k} run${k !== 1 ? 's' : ''} of ${n} point${n !== 1 ? 's' : ''} (${why.join(', ')} in one run)` : `${n} point${n !== 1 ? 's' : ''}`;
  return `${runs} × ${t} target${t !== 1 ? 's' : ''}${r > 1 ? ` × ${r} repeats` : ''} = <b>${k * t * r} runs</b>${k !== n ? ` (${n * t * r} points in the results)` : ''}${w > 0 ? (w < r ? ` (${k * t * w} warm-up)` : ' <span class="bad">· the warm-up repeats must be fewer than the repeats</span>') : ''}`;
}
const ONE_TIP = 'In one run: all its values go into each run, instead of a run per value (the runs are not multiplied by it). The job script goes through them: a block # shipyard: for NAME … # shipyard: end (written once per value, {NAME} that value), or {NAME} (all of them, separated by spaces) in a loop of your own. Each value is still a point of its own in the results and plots: give each its own output file ({NAME} in its path). Not for a value compiled in, nor one the #SBATCH lines use. Paired values: the group.';
export const formCodes = f => ((f && f.codes && f.codes.length ? f.codes : [f && f.code]) || []).filter(Boolean);  // (the study's codes)
// The builds of a study: each code with each of its variants, CODE:VARIANT. Builds can share runs (run groups,
// numbered 1, 2 … in the form): a run has a build of each; the others run alone
const variantsOfForm = (f, c) => ((((f.variants_of || {})[c]) || (c === f.code ? f.variants : null) || ['default'])).filter(Boolean);
const buildIds = f => formCodes(f).flatMap(c => variantsOfForm(f, c).map(v => `${c}:${v}`));
const tgGroups = f => { const ids = buildIds(f); return (f.run_groups || []).map(g => (Array.isArray(g) ? g : (g && g.builds) || []).filter(x => ids.includes(x))); };
// what makes runs of its own, a job script each (tab Job script): a code's builds that run alone, each group of two or more
export function formUnits(f) {
  const gs = tgGroups(f), ids = buildIds(f), grouped = new Set(gs.filter(g => g.length > 1).flat()), out = [];
  for (const c of formCodes(f)) { const solo = ids.filter(x => x.split(':')[0] === c && !grouped.has(x)); if (solo.length) out.push({key: c, builds: solo, label: c}); }
  gs.forEach((g, k) => { if (g.length > 1) out.push({key: `group:${k + 1}`, builds: g, label: `run group ${k + 1}`, group: k}); });
  return out;
}
const unitCodes = u => [...new Set(u.builds.map(x => x.split(':')[0]))];
export const curUnit = f => (us => us.find(u => u.key === app.sfScriptCode) || us[0] || {key: f.code, builds: [], label: f.code})(formUnits(f));
// the builds and how they run (tab Where): a select each, its run group: –, 1, 2 …
function runGroupsHtml(f) {
  const ids = buildIds(f), gs = tgGroups(f), units = formUnits(f);
  const max = Math.max(1, Math.min(Math.floor(ids.length / 2), gs.filter(g => g.length > 1).length + 1), gs.length);
  const num = x => gs.findIndex(g => g.includes(x)) + 1;
  const rows = ids.map(x => `<tr><td class="mono">${esc(x)}</td><td><select data-tg="${esc(x)}" title="builds with the same number share a run (one job, a job script that runs each); –: a run of its own">${['', ...Array.from({length: max}, (_, i) => String(i + 1))].map(v => `<option value="${v}" ${String(num(x) || '') === v ? 'selected' : ''}>${v || '–'}</option>`).join('')}</select></td></tr>`).join('');
  const runsOf = units.flatMap(u => u.group !== undefined ? [`[${u.builds.map(esc).join(' + ')}]`] : u.builds.map(x => `[${esc(x)}]`));
  const lonely = gs.map((g, k) => g.length === 1 ? `${k + 1}` : '').filter(Boolean);
  return `<table class="kv tgtable"><tr><th>build</th><th>run group</th></tr>${rows}</table>
    <div class="meta" style="margin-top:4px">${ids.length} builds in ${runsOf.length} run${runsOf.length !== 1 ? 's' : ''} per point: ${runsOf.join(', ')}</div>
    ${units.length > 1 ? `<div class="row" style="margin-top:4px;gap:6px"><span class="meta">job scripts (tab Job script):</span>${scriptModeHtml(f)}</div>` : ''}
    ${lonely.length ? `<div class="warnt">run group ${lonely.join(', ')}: one build alone (it runs alone): give it another build, or –</div>` : ''}`;
}
export function codeSelHtml(f, v, title, all = true) {  // (several codes: which one a use, file, edit or value taken is of)
  const fc = formCodes(f);
  if (fc.length < 2 && !v) return '';
  const opts = [...(all ? [['', 'every code']] : v ? [] : [['', 'choose the code…']]), ...fc.map(x => [x, x]), ...(v && !fc.includes(v) ? [[v, v + ' (not a code of the study)']] : [])];
  return `<select data-r="code" title="${esc(title)}" class="${!v && !all ? 'bad' : ''}">${opts.map(([x, l]) => `<option value="${esc(x)}" ${x === (v || '') ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
}
function scriptModeHtml(f) {  // (several kinds of runs: one job script for all, or one per code's builds that run alone and per run group)
  if (formUnits(f).length < 2) return '';
  return `<span class="segs" style="margin-bottom:0" title="the job scripts of the study's runs">${[
    ['one', 'one job script for all', "One job script for every run: each code's lines in a # shipyard: for CODE block, written only into the runs that have a build of the code (study.toml: script = \"job.sbatch\")"],
    ['each', 'a job script per code and run group', "A job script of each code's builds that run alone and of each run group, each its own #SBATCH options and lines (study.toml: script = { CODE = … }, run_groups = [{ builds = […], script = … }])"]]
    .map(([k, l, tt]) => `<a class="${(k === 'one') === !!f.one_script ? 'on' : ''}" data-sfmode="${k}" title="${esc(tt)}">${l}</a>`).join('')}</span>`;
}
function scriptCodesHtml(f) {  // (several job scripts: a code's builds that run alone, each run group; one shown)
  const units = formUnits(f), cur = curUnit(f);
  const help = cur.group !== undefined ? `<div class="help" style="margin:4px 0">One job script runs ${cur.builds.map(x => `<code>${esc(x)}</code>`).join(' + ')} (run group ${cur.group + 1}): each code's environment <code>{CODE.env}</code> on a line of its own before its launch, best each in a subshell ( … ), its build <code>{CODE.prefix}</code>${unitCodes(cur).map(c => [c, cur.builds.filter(x => x.split(':')[0] === c)]).filter(([, bs]) => bs.length > 1).map(([c, bs]) => `; ${esc(c)} has several builds here: each by name, ${bs.map(b => `<code>{${esc(b)}.env}</code>`).join(', ')} and <code>{${esc(bs[0])}.prefix}</code> …, or a <code># shipyard: for ${esc(c)}</code> … <code># shipyard: end</code> block, written once per build (<code>{${esc(c)}.env}</code>, <code>{${esc(c)}.prefix}</code>, <code>{${esc(c)}.variant}</code> that build's: no loop variable of its own), e.g.
<pre class="mono" style="margin:4px 0">${esc(`# shipyard: for ${c}
(
  {${c}.env}
  {launcher} {${c}.prefix}/bin/PROGRAM > out_{${c}.variant}.txt
)
# shipyard: end`)}</pre>is written as ${bs.map(b => `<code># ${esc(b)}</code> ( … )`).join(', then ')}, each copy with that build's environment, prefix and variant`).join('')}</div>` : '';
  if (units.length < 2) return help;
  const oneBox = scriptModeHtml(f);
  if (f.one_script) {
    const codes = formCodes(f);
    return `<div class="row" style="margin:4px 0;gap:6px">${oneBox}<span class="meta">for every run: ${units.map(u => u.group !== undefined ? `[${u.builds.map(esc).join(' + ')}]` : u.builds.map(x => `[${esc(x)}]`).join(', ')).join(', ')}</span></div>
    <div class="help" style="margin:4px 0">Each code's lines in a block <code># shipyard: for CODE</code> … <code># shipyard: end</code>: written into the runs that have a build of the code (in a run group once per build, <code>{code}</code>, <code>{variant}</code>, <code>{CODE.env}</code>, <code>{CODE.prefix}</code> that build's), left out of the others; in the runs of a build alone <code>{CODE.env}</code>, <code>{CODE.prefix}</code> are its environment and build. Lines outside the blocks: in every run. E.g.
<pre class="mono" style="margin:4px 0">${esc(codes.map(c => `# shipyard: for ${c}
(
  {${c}.env}
  {launcher} {${c}.prefix}/bin/PROGRAM > {point_dir}/out.txt
)
# shipyard: end`).join('\n'))}</pre></div>`;
  }
  const same = units.filter(u => u.key !== cur.key && (u.group !== undefined) === (cur.group !== undefined));
  return `<div class="row" style="margin:4px 0;gap:6px">${oneBox}<span class="segs" style="margin-bottom:0">${units.map(u => `<a class="${u.key === cur.key ? 'on' : ''}" data-sfscode="${esc(u.key)}" title="the job script of ${esc(u.group !== undefined ? u.builds.join(' + ') : u.label + "'s builds that run alone")}">${esc(u.label)}</a>`).join('')}</span>
    <span class="meta">${cur.group !== undefined ? `the job script of the runs of ${cur.builds.map(esc).join(' + ')}` : `the job script of ${esc(cur.label)}'s runs (${cur.builds.map(esc).join(', ')}, each alone)`} (each its own #SBATCH options)</span>
    <span style="margin-left:auto">${same.map(u => `<button class="small" data-sfscopy="${esc(u.key)}" title="Replace this job script with that of ${esc(u.label)}">Copy from ${esc(u.label)}</button>`).join('')}</span></div>${help}`;
}
export function readStudyForm() {
  const root = $('#study-form');
  if (!root || !app.runForm) return app.runForm;
  const f = {...app.runForm, scaling: {...(app.runForm.scaling || {})}, profile: {...(app.runForm.profile || {})}};
  for (const el of root.querySelectorAll('[data-s]')) {
    if (el.type === 'radio' && !el.checked) continue;
    const [a, b] = el.dataset.s.split('.'), v = el.type === 'checkbox' ? el.checked : el.value;
    if (b) f[a][b] = v; else f[a] = v;
  }
  for (const k of ['variants', 'targets', 'codes']) if (k !== 'codes' || root.querySelector('[data-sl="codes"]')) f[k] = [...root.querySelectorAll(`[data-sl="${k}"]:checked`)].map(x => x.value);
  f.jobs = jobsOf(app.runForm).map(j => ({...j, machines: (j.machines || []).filter(m => (f.targets || []).includes(m)), profile: {...(j.profile || {})}}));  // (a machine no longer run on: out of its job script)
  root.querySelectorAll('[data-jcard]').forEach(c => {
    const j = f.jobs[+c.dataset.jcard - 1];
    if (j) c.querySelectorAll('[data-j]').forEach(el => { const [a, b] = el.dataset.j.split('.'); if (b) j[a][b] = el.value; else j[a] = el.value; });
  });
  f.codes = (f.codes || []).length ? f.codes : formCodes(app.runForm);
  f.code = f.codes[0] || '';
  if (f.codes.length > 1) {  // (each code's variants; a code just ticked: its default)
    f.variants_of = Object.fromEntries(f.codes.map(x => { const els = root.querySelectorAll(`[data-sl="variants:${x}"]`);
      return [x, els.length ? [...els].filter(e => e.checked).map(e => e.value) : ((app.runForm.variants_of || {})[x] || (x === app.runForm.code ? app.runForm.variants : null) || ['default'])]; }));
    f.variants = f.variants_of[f.code];
  } else {
    if (!root.querySelector('[data-sl="variants"]')) f.variants = ((app.runForm.variants_of || {})[f.code]) || app.runForm.variants || ['default'];
    f.variants_of = {[f.code]: f.variants};
  }
  delete f.codes_one_run;
  let renum = {};
  if (root.querySelector('[data-tg]')) {  // (the run groups: by the number chosen, numbered anew from 1)
    const by = {};
    root.querySelectorAll('[data-tg]').forEach(e => { if (e.value) (by[e.value] = by[e.value] || []).push(e.dataset.tg); });
    const nums = Object.keys(by).map(Number).sort((a, b) => a - b);
    renum = Object.fromEntries(nums.map((k, i) => [`group:${k}`, `group:${i + 1}`]));
    f.run_groups = nums.map(k => ({builds: by[k]}));
  }
  {  // (each code its own targets: a field per code, data-btcode; one code: the field build_target)
    const all = {...(app.runForm.build_targets || {})}, one = root.querySelector('[data-s="build_target"]');
    if (one) all[formCodes(app.runForm)[0]] = one.value;
    root.querySelectorAll('[data-btcode]').forEach(e => { all[e.dataset.btcode] = e.value; });
    if (f.codes.length > 1) { f.build_targets = Object.fromEntries(f.codes.map(x => [x, all[x] || ''])); f.build_target = f.build_targets[f.codes[0]]; }
    else { delete f.build_targets; f.build_target = all[f.codes[0]] ?? f.build_target ?? ''; }
  }
  const units1 = formUnits(f), hadOne = !Object.keys(app.runForm.scripts || {}).length;  // (one job script so far)
  if (units1.length > 1 && f.one_script === undefined) f.one_script = hadOne;  // (one script so far: it stays one)
  if (units1.length <= 1 && hadOne) delete f.scripts;  // (one before, one now (builds grouped otherwise, a code added): it stays, the checks say what no longer fits)
  else if (units1.length > 1 && f.one_script) delete f.scripts;  // (one job script for all: the field's)
  else if (units1.length > 1 && app.runForm.one_script && hadOne) f.scripts = Object.fromEntries(units1.map(u => [u.key, f.script]));  // (a script each now: each starts as the one)
  else {  // (a job script per unit, a code's builds that run alone or a group: the field holds data-unit's)
    const all = {}, units = formUnits(f), keys = units.map(u => u.key);
    for (const [k, x] of Object.entries(app.runForm.scripts || {})) all[renum[k] || (k.startsWith('group:') && Object.keys(renum).length ? '' : k)] = x;
    const ed = root.querySelector('[data-s="script"]'), shown = (ed && ed.dataset.unit) || (formUnits(app.runForm)[0] || {}).key;
    const sk = shown && shown.startsWith('group:') && Object.keys(renum).length ? renum[shown] : shown;
    if (sk && (ed || !Object.keys(app.runForm.scripts || {}).length)) all[sk] = f.script;  // (no field: f.script is the one script's only when there is one)
    delete all[''];
    const soloText = () => (units.find(u => u.group === undefined && all[u.key] !== undefined) || {}).key;
    for (const u of units) if (all[u.key] === undefined) all[u.key] = u.group !== undefined ? scriptTemplate(f, u) : (soloText() ? all[soloText()] : scriptTemplate(f, u));
    const cur = keys.includes(app.sfScriptCode) ? app.sfScriptCode : keys[0];
    if (keys.length > 1) f.scripts = Object.fromEntries(keys.map(k => [k, all[k]])); else delete f.scripts;
    f.script = all[cur] ?? f.script;
  }
  const rows = k => [...root.querySelectorAll(`[data-srow="${k}"]`)];
  const val = (r, k) => { const e = r.querySelector(`[data-r="${k}"]`); return e ? (e.type === 'checkbox' ? e.checked : e.value) : ''; };
  f.axes = rows('axes').map(r => ({name: val(r, 'name'), values: val(r, 'values'), zip: val(r, 'zip') || '', about: val(r, 'about'), one_run: !!val(r, 'one_run')}));
  f.computed = rows('computed').map(r => ({name: val(r, 'name'), expr: val(r, 'expr'), about: val(r, 'about')}));
  f.outputs = rows('outputs').map(r => ({name: val(r, 'name'), path: val(r, 'path'), about: val(r, 'about'), keep: val(r, 'keep')}));
  if (root.querySelector('[data-skeep]')) f.keep_std = Object.fromEntries([...root.querySelectorAll('[data-skeep]')].map(x => [x.dataset.skeep, x.checked]));
  f.files = rows('files').map(r => ({name: val(r, 'name'), text: val(r, 'text'), fill: val(r, 'fill'), source: r.dataset.source || '', code: val(r, 'code')}));
  f.uses = rows('uses').map(r => ({...(r.querySelector('[data-mv]') ? (vs => ({value: vs[0] || '', values: vs}))([...r.querySelectorAll('[data-mv]:checked')].map(x => x.value)) : {value: val(r, 'value'), values: [val(r, 'value')]}), as: val(r, 'as'), text: val(r, 'text'), file: val(r, 'file'), lang: val(r, 'lang') || 'shell', src: val(r, 'src') || 'here', patches: [...r.querySelectorAll('[data-upatch]:checked')].map(x => x.value), code: val(r, 'code')}));
  // (the values taken: the study's Post-process tab; the form keeps them as they are)
  const loc = $('#sf-location'); if (loc) app.runLoc = loc.value;
  return f;
}
export const step = (n, title, help, body, extra = '') => `<section class="step"><h4><span class="num">${n}</span>${title}${extra}</h4>${help ? `<div class="help">${help}</div>` : ''}${body}</section>`;
export function studyEditorHtml(isNew) {
  const f = app.runForm, L = runMeta.locations || [], codes = runMeta.codes || {};
  if (!f) return app.runFormInfo.loadError ? `<div class="banner err">${esc(app.runFormInfo.loadError)}</div>` : '<p class="meta pulse">loading…</p>';
  if (!isNew && runToml && runToml.hist && runToml.name === app.runSel) return studyHistHtml();
  if (!isNew && runToml && runToml.on && runToml.name === app.runSel) return studyTomlHtml();
  const close = isNew ? '<button data-rnew-cancel title="Close without creating">✕</button>' : '';
  if (isNew && !L.length) return `<div class="editor"><div class="row"><h3>${ico('study')}New study</h3><span style="margin-left:auto">${close}</span></div>
    <p>First, where studies go: a directory with one directory per study.</p>
    <div class="fields"><label>directory</label><div><input type="text" id="rglob" value="~/studies/*/study.toml" spellcheck="false">
      <div class="hint">* is the study's id (a number: 1, 2, …). Kept in the configuration (${esc(runMeta.config_path || 'shipyard.toml')}).</div></div></div>
    <p><button class="primary" data-rglob>Use it</button></p></div>`;
  if (isNew && !L.some(l => l.pattern === app.runLoc)) app.runLoc = L[0].pattern;
  const c = codes[f.code] || {variants: {}}, vs = Object.keys(c.variants);
  const fc = formCodes(f), multi = fc.length > 1;
  const chosenOf = x => (((f.variants_of || {})[x]) || (x === f.code ? f.variants : null) || ['default']).filter(v => v in ((codes[x] || {}).variants || {}));
  const chosen = chosenOf(f.code);
  const built = new Set(fc.flatMap(x => chosenOf(x).flatMap(v => ((codes[x] || {}).variants || {})[v] || [])));
  const checks = (k, items) => items.length ? `<div class="checkrow">${items.map(([v, l, on, title]) => `<label class="meta" title="${esc(title || '')}"><input type="checkbox" data-sl="${k}" value="${esc(v)}" ${on ? 'checked' : ''}> <span>${l}</span></label>`).join('')}</div>` : '';
  const tItems = [];
  for (const [m, ts] of Object.entries(runMeta.machines || {})) {
    const here = ts.filter(t => built.has(t));
    if (!here.length) continue;
    if (ts.length > 1 || ts[0] !== m) tItems.push([m, `<b>${esc(m)}</b> (all)`, f.targets.includes(m), `every environment of ${m} it is built in`]);
    for (const t of here) tItems.push([t, esc(t), f.targets.includes(t)]);
  }
  for (const t of f.targets) if (!tItems.some(x => x[0] === t)) tItems.push([t, `<span class="cellerr">${esc(t)} (not built there)</span>`, true]);
  const sc = f.scaling || {}, over = (sc.over || 'nodes').trim() || 'nodes';
  const names = new Set([...(f.axes || []).map(a => a.name.trim()), ...(sc.kind ? [over, over + '_grid', 'size', 'local_size'] : [])].filter(Boolean));
  const axisRow = (a, i) => `<div class="vrow" data-srow="axes"><span class="vdesc"><input type="text" data-r="about" value="${esc(a.about || '')}" placeholder="what it is (optional)" spellcheck="false" title="what the value is: shown with it"></span>
    <span class="vname"><input type="text" data-r="name" value="${esc(a.name)}" placeholder="SOLVER" spellcheck="false" class="mono" title="a name: {NAME} is its value in the job script and the files"></span>
    <span class="vfield"><input type="text" data-r="values" value="${esc(a.values)}" placeholder="cg, gmres, bicgstab  or  4:16:4" spellcheck="false" class="mono" title="its values, separated by commas; whole numbers also as a range, start:stop:step (stop included: 4:16:4 is 4, 8, 12, 16) or start:stop (step 1: 1:4 is 1, 2, 3, 4), alone or among others (1, 2, 8:32:8); &quot;4:16&quot; in quotes: a text"><div data-rng>${rangeNoteHtml(a.values)}</div></span>
    <span class="vextra"><select data-r="zip" class="zipsel${zipOf(a) ? ' on' : ''}" title="Paired: goes through its values together with the others of its group (1st with 1st, 2nd with 2nd …) instead of every combination; the groups (A, B …) are crossed with each other and with the values not paired. E.g. v1, v2 in A and v3, v4 in B: each pair of v1, v2 with each pair of v3, v4">${
      [...new Set(['', 'A', 'B', 'C', 'D', ...(f.axes || []).map(zipOf).filter(Boolean)])].map(g => `<option value="${esc(g)}" ${g === zipOf(a) ? 'selected' : ''}>${g ? 'paired ' + esc(g) : 'not paired'}</option>`).join('')}</select>
    <label class="onerun${a.one_run ? ' on' : ''}" title="${esc(ONE_TIP)}"><input type="checkbox" data-r="one_run" ${a.one_run ? 'checked' : ''}>in one run</label>
    <button class="small" data-srm="axes" data-i="${i}">Remove</button></span></div>`;
  const computedRow = (c, i) => `<div class="vrow" data-srow="computed"><span class="vdesc"><input type="text" data-r="about" value="${esc(c.about || '')}" placeholder="what it is (optional)" spellcheck="false" title="what the value is: shown with it"></span>
    <span class="vname"><input type="text" data-r="name" value="${esc(c.name)}" placeholder="ranks_grid" spellcheck="false" class="mono" title="a name: {NAME} is its value in the job script and the files"></span>
    <span class="vfield"><input type="text" data-r="expr" value="${esc(c.expr)}" placeholder="nodes_grid * node_ranks" spellcheck="false" class="mono" title="how it is worked out: values, numbers, grids (2x2x1), + - * / // % **, ( ), x[0], prod, sum, len, mean, min, max, abs, round, sqrt …"></span>
    <span class="vextra"><span data-cval="${esc(c.name.trim())}">${computedValHtml(c.name.trim())}</span>
    <button class="small" data-srm="computed" data-i="${i}">Remove</button></span></div>`;
  const fileRow = (x, i) => `<div class="srow fcoll${!x.name || sfFileShown.has(sfFileKey(x.name)) ? '' : ' closed'}" data-srow="files" data-source="${esc(x.source || '')}"><div class="row"><a class="subtog" title="open / close: its text">▸</a><input type="text" data-r="name" value="${esc(x.name)}" placeholder="input.txt" spellcheck="false" class="mono" style="max-width:260px" title="its name in the run's directory">
    <label class="meta" title="replace {NAME} by the run's values; off: written exactly as it is"><input type="checkbox" data-r="fill" ${x.fill !== false ? 'checked' : ''}> fill in placeholders</label>
    ${codeSelHtml(f, x.code, 'the runs of which code get it (all: every code\'s)', true)}
    <span class="meta fsum">${sfFileSum(x.text)}</span>
    <span style="margin-left:auto"><button class="small" data-srm="files" data-i="${i}">Remove</button></span></div>
    <textarea data-r="text" data-lang="${langOf(x.name)}" class="mono" rows="${Math.min(20, (x.text || '').split('\n').length + 2)}" spellcheck="false" placeholder="size = {size}\nsolver = {SOLVER}">${esc(x.text || '')}</textarea></div>`;
  const valueNames = [...(sc.kind ? [over, over + '_grid', 'size', 'local_size'] : []), ...(f.axes || []).map(a => a.name.trim()).filter(Boolean)];
  const useRow = (u, i) => {
    const k = USE_KIND[u.as] || USE_KIND.flag, opts = valueNames.includes(u.value) || !u.value ? valueNames : [u.value, ...valueNames];
    const grp = (when, label) => `<optgroup label="${label}">${USE_KINDS.filter(x => x[1] === when).map(x => `<option value="${x[0]}" ${x[0] === k[0] ? 'selected' : ''}>${x[2]}</option>`).join('')}</optgroup>`;
    const sel = useNames(u).filter(Boolean);
    const valueField = k[0] === 'script' ? `<details class="mval" data-mvals><summary class="mono" title="the values the script sets (one or several): the first is {} and $VALUE">${esc(sel.join(', ') || 'choose…')}</summary><div class="mval-list"><div class="meta">the values it sets in one go (the first: <code>{}</code>, <code>$VALUE</code>)</div>${valueNames.map(m => `<label><input type="checkbox" data-mv value="${esc(m)}" ${sel.includes(m) ? 'checked' : ''}> <code>${esc(m)}</code></label>`).join('')}</div></details>` : '';
    return `<div class="srow use" data-srow="uses"><div class="row">
      ${valueField || `<select data-r="value" title="the value">${opts.map(n => `<option value="${esc(n)}" ${n === u.value ? 'selected' : ''}>${esc(n)}${valueNames.includes(n) ? '' : ' (no such value)'}</option>`).join('') || '<option value="">(add a value first)</option>'}</select>`}
      <span class="meta">used as</span>
      <select data-r="as" title="how it gets into the runs">${grp('run', 'at run time: the same build for every value')}${grp('build', 'at compile time: a build per value')}</select>
      ${codeSelHtml(f, u.code, k[1] === 'build' ? 'the code it is compiled into' : 'the runs of which code it is used in (all: every code\'s)', k[1] !== 'build')}
      ${k[0] === 'file' ? comboHtml('sf-usefile-' + i, u.file || '', (f.files || []).filter(x => x.name).map(x => [x.name, 'files of the run (step Input)']), 'input.txt', false, {attrs: 'data-r="file"', width: '150px', title: 'the run\'s file'}) : ''}
      ${k[0] === 'patch' ? (ps => `<details class="mval" data-upatches><summary class="mono" title="the edits of the code it is filled into (tab Patch)">${esc((u.patches || []).join(', ') || 'choose…')}</summary><div class="mval-list"><div class="meta">the edits it is filled into</div>${ps.length ? ps.map(p => `<label><input type="checkbox" data-upatch value="${esc(p.file)}" ${(u.patches || []).includes(p.file) ? 'checked' : ''}> <code>${esc(p.file)}</code></label>`).join('') : '<div class="meta">no edits yet: tab <a data-sftab="patch">Patch</a></div>'}${(u.patches || []).filter(x => !ps.some(p => p.file === x)).map(x => `<label><input type="checkbox" data-upatch value="${esc(x)}" checked> <code>${esc(x)}</code> (no such edit)</label>`).join('')}</div></details>`)(f.patches || []) : ''}
      ${k[0] === 'template' ? `<input type="text" data-r="file" value="${esc(u.file || '')}" placeholder="include/config.h.in" spellcheck="false" class="mono" style="width:200px" title="the file, a path in the code's repository">` : ''}
      ${k[0] === 'script' ? `<select data-r="src" title="where the script is">${[['here', 'written here'], ['repo', 'a script of the code (its repository)']].map(([x, l]) => `<option value="${x}" ${x === (u.src || 'here') ? 'selected' : ''}>${l}</option>`).join('')}</select>
          ${u.src === 'repo' ? `<span class="meta">path</span><input type="text" data-r="file" value="${esc(u.file || '')}" placeholder="tools/set_size.py" spellcheck="false" class="mono" style="width:190px" title="its path in the code's repository">
            ` : ''}
          <select data-r="lang" title="what runs it">${[['shell', u.src === 'repo' ? 'bash' : 'shell (bash)'], ['python', u.src === 'repo' ? 'python3' : 'Python']].map(([x, l]) => `<option value="${x}" ${x === (u.lang || (/\.py$/.test(u.file || '') ? 'python' : 'shell')) ? 'selected' : ''}>${l}</option>`).join('')}</select>`
        : k[0] === 'patch' ? '<span style="flex:1"></span>' : `<input type="text" data-r="text" value="${esc(u.text || '')}" placeholder="${esc(useDefault(u))}" spellcheck="false" class="mono" style="flex:1;min-width:140px" title="empty: ${esc(useDefault(u))}">`}
      <span class="pill ${k[1] === 'build' ? 'build' : ''}">${k[1] === 'build' ? 'a build per value' : 'run time'}</span>
      ${k[0] === 'template' || k[0] === 'script' ? '<button class="small" data-ssrcprev title="Try it on a copy of the source (here, not on the machine) and show what it changes">Preview the change</button>' : ''}
      <button class="small" data-srm="uses" data-i="${i}">Remove</button></div>
      ${k[0] === 'branch' ? refChipsHtml(u.value) : ''}
      ${k[0] === 'script' && u.src === 'repo' ? `<div class="row argsrow"><span class="meta">arguments</span><input type="text" data-r="text" value="${esc(u.text || '')}" placeholder="--size {}" spellcheck="false" class="mono" style="flex:1;min-width:240px" title="what the script is called with, as on a command line: {} (or {${esc(u.value || 'NAME')}}) is the value; the parts of a value like 2x3x4: {${esc(u.value || 'NAME')}[0]}, {${esc(u.value || 'NAME')}[1]}, … Empty: just the value"></div>` : ''}
      <div data-usewarn>${useWarnHtml(u)}</div>
      ${k[0] === 'patch' ? `<div data-upatchlines>${usePatchLinesHtml(u)}</div>` : ''}
      ${k[0] === 'script' ? `<div class="callprev" data-callprev>${callPreviewHtml(u, f)}</div>` : ''}
      ${k[0] === 'script' && u.src === 'repo' ? `<div class="srcchk" data-srcfile="${esc(u.file || '')}">${srcCheckHtml(u.file)}</div>` : ''}
      ${k[0] === 'script' && u.src !== 'repo' ? `<textarea data-r="text" data-lang="${u.lang === 'python' ? 'py' : 'sh'}" class="mono" rows="${Math.min(14, (u.text || '').split('\n').length + 2)}" spellcheck="false" placeholder="${u.lang === 'python' ? "import os, re\np = 'src/params.h'\ntext = open(p).read()\nopen(p, 'w').write(re.sub(r'#define N .*', '#define N ' + os.environ['VALUE'], text))" : 'sed -i "s/^#define N .*/#define N $VALUE/" src/params.h'}">${esc(u.text || '')}</textarea>` : ''}
      <div class="hint">${k[4]}</div></div>`;
  };
  const refChipsHtml = n => {  // (the code's branches and tags: a pick adds one to the value's values)
    const rk = c.ref_kinds || (c.refs || []).map(r => [r, 'branch']), ax = (f.axes || []).find(a => a.name.trim() === n), have = new Set(ax ? axisValues(ax).map(x => x.trim()) : []);
    if (!rk.length) return '<div class="srcchk meta">no branches found in the code\'s local clone</div>';
    const label = {branch: 'branches', origin: 'branches on origin', tag: 'tags'};
    const opts = rk.filter(([r]) => !have.has(r)).map(([r, k]) => [r, label[k] || k]);
    return `<div class="srcchk refs row" style="gap:6px"><span class="meta">add a branch or tag of ${esc(f.code)} to ${esc(n)}:</span>${comboHtml('sf-ref-' + n.replace(/\W/g, '_'), '', opts,
      `${opts.length} branches and tags: pick, or type one (Enter)`, false, {width: '340px', pick: r => addRefValue(n, r)})}</div>`;
  };
  const usedBy = n => [...(f.uses || []).filter(u => useNames(u).includes(n)).map(u => (USE_KIND[u.as] || USE_KIND.flag)[2]),
    ...(f.patches || []).filter(p => ptNamesFor(f, p.file).includes(n) && !(f.uses || []).some(u => u.as === 'patch' && u.value === n)
      && ptAdded(p.diff).some(l => new RegExp(`\\{${n.replace(/\W/g, '')}(\\[\\d+\\])?\\}`).test(l))).map(p => `patch of ${p.file} (compile time)`)];
  const usesSummary = valueNames.filter(n => !n.endsWith('_grid') || usedBy(n).length).map(n => `<code>${esc(n)}</code>: ${usedBy(n).join(' + ') || '<span class="meta">a placeholder only</span>'}`).join(' · ');
  const EX_HOW = {regex: ['text pattern', 'Elapsed: ([0-9.]+) s', 'a regular expression: the part in ( ) is the value'],
    csv: ['CSV column', 'time', 'the column: its name in the first line, or its number from 0 (comma, semicolon, tab or space separated)'],
    json: ['JSON key', 'timings.solve', 'the key, with dots for keys inside (a list item by its number: steps.0)'],
    file: ['the whole file', '', 'kept as it is, in the results folder; the column has its path there']};
  const exRow = (e, i) => {
    const how = EX_HOW[e.how] ? e.how : 'regex', detail = how === 'regex' ? e.regex : how === 'csv' ? e.column : e.key, whole = how === 'file';
    return `<div class="srow extract" data-srow="extract"><input type="text" data-r="name" value="${esc(e.name)}" placeholder="time" spellcheck="false" class="mono" title="its name: a column of the results table">
    ${outFileSelect(e.file, 'data-r="file"', 'the file of the run it is in: stdout (what it prints), stderr, or an output file (step Output)')}
    <select data-r="how" title="how to read it">${Object.entries(EX_HOW).map(([x, [l]]) => `<option value="${x}" ${x === how ? 'selected' : ''}>${l}</option>`).join('')}</select>
    ${whole ? `<span class="meta" title="${esc(EX_HOW.file[2])}">kept whole → <code>${esc(f.results || 'results')}/files/…</code></span><span></span>`
      : `<input type="text" data-r="detail" value="${esc(detail || '')}" placeholder="${esc(EX_HOW[how][1])}" spellcheck="false" class="mono" title="${esc(EX_HOW[how][2])}">
    <select data-r="type" title="the value's type">${[['float', 'number'], ['int', 'whole number'], ['str', 'text']].map(([x, l]) => `<option value="${x}" ${x === (e.type || 'float') ? 'selected' : ''}>${l}</option>`).join('')}</select>`}
    ${whole ? '<span class="meta" title="every file the name or pattern matches is kept (several: the column has a list)">each file</span>'
      : matchHtml(e.match, e.nth, 'which one, if it is found several times (several lines, rows or files)')}
    <button class="small" data-srm="extract" data-i="${i}">Remove</button></div>`;
  };
  const outRow = (o, i) => `<div class="srow outfile" data-srow="outputs"><input type="text" data-r="name" value="${esc(o.name)}" placeholder="${esc(outName(o.path) || 'timings')}" spellcheck="false" class="mono" title="its name: for Post-process and the results (empty: the path)">
    ${comboHtml('sf-outpath-' + i, o.path, () => scriptOutPaths(readStudyForm()), 'out/timings_{N}.json', false, {attrs: 'data-r="path"', full: true, paths: true, none: 'the job script writes no file: no shipyard_capture -f FILE, no > FILE', title: "its path relative to the run's directory: wildcards (*, ?, **/) and the run's values ({N}) can be used; ▾: the files the job script writes (shipyard_capture -f, > 2> >> 2>> &>)"})}
    <input type="text" data-r="about" value="${esc(o.about || '')}" placeholder="what is in it (optional)" spellcheck="false">
    <label class="meta" title="also in the results folder"><input type="checkbox" data-r="keep" ${o.keep !== false ? 'checked' : ''}> in results/</label>
    <button class="small" data-srm="outputs" data-i="${i}">Remove</button><div class="omatch meta" data-omatch="${i}">${outMatchHtml(o)}</div></div>`;
  const doneRuns = !isNew && app.runData && app.runData.runs ? app.runData.runs.filter(r => r.run && r.run.state === 'completed') : [];
  const save = `<button class="primary" data-ssave>${isNew ? 'Create' : 'Save'}</button>`;
  const radio = (v, label, help) => `<label class="choice${(sc.kind || '') === v ? ' on' : ''}"><input type="radio" name="sf-kind" data-s="scaling.kind" value="${v}" ${(sc.kind || '') === v ? 'checked' : ''}><b>${label}</b><span>${help}</span></label>`;
  const vhead = `<div class="vrow vhead meta"><span>description</span><span>name</span><span>values</span><span></span></div>`;
  const chead = `<div class="vrow vhead meta"><span>description</span><span>name</span><span>worked out as</span><span>this run</span></div>`;
  const vrow = (desc, name, field, hint, extra = '') => `<div class="vrow"><span class="vdesc">${desc}</span><span class="vname">${name}</span><span class="vfield">${field}</span><span class="vextra">${extra}</span>${hint ? `<div class="hint vhint">${hint}</div>` : ''}</div>`;
  const scaling = `<div class="choices">${radio('', 'No scaling', 'only the values below')}${radio('strong', 'Strong scaling', 'the same problem on more and more resources: the time should drop')}${radio('weak', 'Weak scaling', 'the problem grows with the resources: the time should stay the same')}</div>
    ${sc.kind ? `<div class="vtab">
      ${vhead}
      ${vrow('scaled resource', '<span class="meta">its name: the placeholder below</span>', comboHtml('sf-over', sc.over || 'nodes', [...['nodes', 'ntasks', 'gpus', 'threads'].map(x => [x, 'usual']), ...(f.axes || []).map(a => a.name.trim()).filter(n => n && !['nodes', 'ntasks', 'gpus', 'threads'].includes(n)).map(n => [n, 'values of the study'])], 'nodes', false, {attrs: 'data-s="scaling.over"', width: '160px'}),
        `what grows from run to run: <code>nodes</code>, <code>ntasks</code>, <code>gpus</code>, <code>threads</code> …; use its placeholder in the job script, e.g. <code>#SBATCH --nodes={nodes}</code>`)}
      ${vrow(`how many ${esc(over)}`, `${phChip(over)} ${phChip(over + '_grid')}`, `<input type="text" data-s="scaling.counts" value="${esc(sc.counts || '')}" placeholder="1, 2, 4, 8, 16" spellcheck="false" class="mono${scalingBad(sc.counts, 'counts').length ? ' invalid' : ''}"><div class="err-inline" style="margin-top:4px" data-scbad="counts">${scalingBadText(scalingBad(sc.counts, 'counts'), 'counts')}</div>`,
        `one run each (times the other values). A problem split per direction: grids like <code>1x1x1, 2x1x1, 2x2x1</code>; then <code>{${esc(over)}}</code> is the product and <code>{${esc(over)}_grid}</code> the grid (a count alone: the count)`)}
      ${sc.kind === 'strong'
        ? vrow('problem size (the whole)', `${phChip('size')} ${phChip('local_size')}`, `<input type="text" data-s="scaling.size" value="${esc(sc.size || '')}" placeholder="1000000  or  256x256x256" spellcheck="false" class="mono${scalingBad(sc.size, 'size').length ? ' invalid' : ''}"><div class="err-inline" style="margin-top:4px" data-scbad="size">${scalingBadText(scalingBad(sc.size, 'size'), 'size')}</div>`,
          `the same in every run (several: a curve each): <code>{size}</code>. Shipyard works out the part of each one of ${esc(over)}: <code>{local_size}</code> = size / ${esc(over)} (per direction for grids; it must divide)`)
        : vrow(`size per one of ${esc(over)}`, `${phChip('local_size')} ${phChip('size')}`, `<input type="text" data-s="scaling.size" value="${esc(sc.size || '')}" placeholder="100000  or  64x64x64" spellcheck="false" class="mono${scalingBad(sc.size, 'size').length ? ' invalid' : ''}"><div class="err-inline" style="margin-top:4px" data-scbad="size">${scalingBadText(scalingBad(sc.size, 'size'), 'size')}</div>`,
          `the same in every run (several: a curve each): <code>{local_size}</code>. Shipyard works out the whole problem: <code>{size}</code> = local size × ${esc(over)} (per direction for grids)`)}
    </div>` : ''}`;
  const sections = [
    ['where', 'Where', 'What runs where', 'A study runs a program that shipyard builds, on the machines you choose, once for every combination of the values in <i>What varies</i>.', `<div class="fields">
      ${isNew ? sfld('in', '', '', {html: `<select id="sf-location">${L.map(l => `<option value="${esc(l.pattern)}" ${l.pattern === app.runLoc ? 'selected' : ''}>${esc(l.dir)}/</option>`).join('')}</select>`, hint: 'where shipyard keeps it (its own directory, numbered): results and copied-back outputs go there too'}) : ''}
      ${sfld('name', 'title', f.title, {ph: 'Solver scaling on daint', hint: 'the name shown: any text, changed any time (nothing moves)'})}
      ${sfld('directory', '', '', {html: isNew ? `<span class="meta">${esc(((L.find(l => l.pattern === app.runLoc) || {}).dir) || '')}/<i>the next number</i>, given when it is created</span>`
        : pathCopy(app.runFormInfo.dir || ''), hint: isNew ? 'its id: the directory, its runs, its paths on the machines, the CLI (it never changes)'
        : `its id <code>${esc(f.name)}</code>: the directory, its runs, its paths on the machines, the CLI (<code>shipyard study submit ${esc(f.name)}</code>); it never changes`})}
      ${sfld('description', 'description', f.description, {md: true, ph: 'How the solver scales on 1 to 16 nodes', hint: 'Markdown: **bold**, *italic*, `code`, - lists, | tables |, [links](https://…)'})}
      ${sfld(multi ? 'codes' : 'code', '', '', {html: checks('codes', Object.keys(codes).map(x => [x, esc(x), fc.includes(x)])),
        hint: multi ? 'each code its builds (its variants, below): each build its own runs (<code>{code}</code> and <code>{variant}</code> are values of the points, columns of the results), unless builds share runs (run group, below)'
          : 'the program, as configured under Configuration → codes (several: each is compared)'})}
      ${multi ? sfld('variants', '', '', {html: fc.map(x => `<div class="row" style="gap:8px"><span class="mono" style="min-width:90px">${esc(x)}</span>${checks('variants:' + x, Object.keys((codes[x] || {}).variants || {}).map(v => [v, esc(v), chosenOf(x).includes(v)])) || '<span class="meta">none</span>'}</div>`).join(''),
          hint: 'which builds of each code (several: each is compared)'})
        : sfld('variants', '', '', {html: checks('variants', vs.map(v => [v, esc(v), chosen.includes(v)])) || '<span class="meta">none</span>', hint: 'which builds of it (several: each is compared)'})}
      ${buildIds(f).length > 1 ? sfld('run group', '', '', {html: runGroupsHtml(f),
          hint: 'builds with the same number share a run: one job, one job script that runs each (<code>{CODE.env}</code>, <code>{CODE.prefix}</code> of each code; several builds of a code: a <code># shipyard: for CODE</code> block, once per build), a point of each in the results. –: a run of its own (tab Job script: one job script for all, each code’s lines in a <code># shipyard: for CODE</code> block, or a job script each)'}) : ''}
      ${sfld('machines', '', '', {html: checks('targets', tItems) || '<span class="cellerr">built nowhere: choose a variant</span>', hint: 'where it runs (where the chosen variants are built)'})}
      ${sfld('commit', '', '', {html: sselect('commit', f.commit, [['pin', 'the commit when first submitted (later changes of the code do not change the study)'], ['follow', 'whatever the code is when a run is submitted']])})}
    </div>
    <details style="margin-top:14px"${f.hooks || f.array_limit || f.launcher ? ' open' : ''}><summary class="meta">Advanced: how the runs are launched, hooks</summary><div class="fields">
      ${sfld('scheduler', '', '', {html: sselect('launcher', f.launcher, [['', 'as configured for each machine (default: Slurm)'], ['slurm', 'Slurm job arrays'], ['shell', 'none: one run after another']]),
        hint: 'how the runs are queued. How each is started, the launcher (<code>{launcher}</code>: <code>mpirun -n {ntasks}</code>, <code>srun</code> …): Configuration → Runs (the machine\'s or its environment\'s)'})}
      ${sfld('array limit', 'array_limit', f.array_limit, {mono: true, ph: 'none', hint: 'at most this many runs of a job array at the same time'})}
      ${sfld('hooks (Python)', 'hooks', f.hooks, {area: true, mono: true, rows: 8, lang: 'py', ph: 'def check(p):\n    if p["nodes"] > 8 and p["size"] < 1000: return "too small for 8 nodes"', hint: 'optional: point(p) → p (changed values), None, or False (skip the point); check(p) → a problem (text) or None; extract(run_dir, p) → {name: value}'})}
    </div></details>`],
    ['patch', 'Patch', 'Patch: edits of the code', `Edits of the files of ${f.code ? `<code>${esc(f.code)}</code>` : 'the code'}, made here on the source the study builds (the commit of its builds) and applied to the checkout (<code>git apply</code>) before it is built, before the values used as markers or scripts change it: every build of the study has them. Choose a file, edit it, <i>Save edit</i>: each edit is listed with its diff, to edit again or remove. The study's <i>Save</i> keeps them (in its <code>patches/</code>).`,
      `<div id="sf-patch">${patchHtml()}</div>`],
    ['varies', 'What varies', 'What varies between runs', 'Each run is one <i>point</i>: one value of everything that varies. Choose a scaling study and/or add values of your own; every combination is run, except that values <i>paired</i> in a group (A, B …) go through their values together (1st with 1st …), and the groups are crossed with the rest. Each name becomes a placeholder, <code>{NAME}</code>, for the job script and the files.', `
      ${scaling}
      <div class="subhead">Other values <span class="help">anything else to compare: e.g. <code>SOLVER</code> = <code>cg, gmres</code>, <code>BLOCK</code> = <code>8, 16, 32</code>, an input deck. Paired values go through their values together instead of every combination. <i>In one run</i>: all of a value's values go into each run (one job goes through them: <code># shipyard: for NAME</code> … <code># shipyard: end</code> in the job script), each still a point of the results</span><button class="small" data-sadd="axes">+ Value</button><button class="small" data-sbranches title="A value BRANCH whose values are branches of the code: a build of each">+ Compare branches</button></div>
      ${(f.axes || []).length ? `<div class="vtab">${vhead}${(f.axes || []).map(axisRow).join('')}</div>` : ''}
      <div class="subhead">Computed values <span class="help">worked out for each run from the others, e.g. <code>ranks_grid</code> = <code>nodes_grid * node_ranks</code> (with a run var <code>node_ranks</code> of each run environment: how one node's ranks split), <code>local_lattice</code> = <code>size / ranks_grid</code>. Grids go part by part: <code>2x3x4 * 3</code> = <code>6x9x12</code>, <code>2x3x4 * 5x6x7</code> = <code>10x18x28</code>; <code>/</code> must divide (<code>//</code> rounds down); <code>prod(g)</code>, <code>sum</code>, <code>min</code>, <code>max</code>, <code>g[0]</code>. Each is a placeholder, <code>{NAME}</code>, and a column of the results</span><button class="small" data-sadd="computed">+ Computed value</button></div>
      ${(f.computed || []).length ? `<div class="vtab">${chead}${(f.computed || []).map(computedRow).join('')}</div>` : ''}
      <div class="subhead">How each value gets into the runs <span class="help">a value can be used several ways (e.g. a CMake flag and a flag of the program). Values used at compile time make a build for each of their values; the rest share one build. A value used no way is a placeholder: <code>{NAME}</code> wherever you write it (job script, files, build parameters)</span><button class="small" data-sadd="uses" ${valueNames.length ? '' : 'disabled title="add a value first"'}>+ Use</button></div>
      ${(f.uses || []).map(useRow).join('')}
      ${valueNames.length ? `<div class="meta" style="margin:4px 0">${usesSummary}</div>` : ''}

      <div class="meta" id="sf-count" style="margin:8px 0 4px">${pointCount(f)}</div>
      <div id="sf-points">${pointsHtml()}</div>`],
    ['repeats', 'Repeats', 'Repeats of each point', `How many times each point runs (for the noise of the measurements), and whether the first of them only warm up. <code>{repeat}</code> is the repeat of a run: 1, 2, …`,
      `<div class="fields">${sfld('repeats', 'repeats', f.repeats, {mono: true, ph: '1', hint: 'runs of each point; <code>summary.csv</code> combines them (Post-process)'})}${sfld('warm-up repeats', 'warmup', f.warmup, {mono: true, ph: '0', hint: 'the first repeats of each point only warm up (e.g. tune, writing what the others use): they run first, the other repeats of the point start once they completed (Slurm: an array per repeat), and they are left out of <code>summary.csv</code>'})}</div>
      ${(sh => sfld('shared directory', '', '', {html: `<div class="row"><code>{shared_dir}</code> <span class="meta">shared by</span>
        <select data-s="shared.scope" style="width:auto">${[['point', 'the repeats of a point'], ['target', 'the points of a machine'], ['study', "all the study's runs on a machine"]].map(([v, l]) => `<option value="${v}" ${sh.scope === v ? 'selected' : ''}>${l}</option>`).join('')}</select>
        <label class="meta"><input type="checkbox" data-s="shared.per_build" ${sh.per_build !== false ? 'checked' : ''}> a new one for each build</label>
        ${isNew ? '' : `<button class="small${runShared.busy ? ' busy' : ''}" data-shlist title="List the study's shared directories on its machines (ssh), with their sizes: to delete old ones">On the machines…</button>`}</div>
        <div id="sf-shared" class="notform">${sharedHtml()}</div>`,
        hint: 'a directory on the machine for what runs pass on to each other, e.g. a tune cache: <code>export KTUNE_CACHE_FILE={shared_dir}/ktune_cache.dat</code> in the job script. The job makes it; shipyard never empties it and does not copy it back. With repeats: warm-up repeats write it first, the others read it. A new one for each build: a rebuild never reads what an old build wrote'}))(f.shared || {})}
      <div class="meta" id="sf-rcount" style="margin:8px 0 4px">${pointCount(f)}</div>${(f.profile || {}).tool && (f.profile.runs || 'first') === 'first' ? `<p class="meta">Profiling (Job script) profiles repeat 1 only${+f.warmup > 0 ? ': a warm-up repeat' : ''}.</p>` : ''}`],
    ['build', 'Build', 'Build', `The builds the runs need, on each machine: ${runBuildsIntro(f)}. Build them now to see that they compile (and what they install) before you submit: building goes on while you edit the other tabs. A study submitted later uses these builds (a build is named by its compile-time values and its commit); one whose values you change is simply no longer used.`,
      `${buildTargetHtml(f)}<div id="sf-builds">${buildsHtml()}</div>`],
    ['files', 'Input', 'Input files for each run', `Files the program reads (an input deck, a parameter file, …), written into each run's directory before the job script runs. With <i>fill in placeholders</i>, <code>{NAME}</code> is replaced by the run's value; off: written exactly as it is. A file that is on the machine already: give its path in the job script.`,
      (f.files || []).map(fileRow).join('') || '<p class="meta">None.</p>',
      `<button class="small" data-sadd="files">+ File</button><button class="small" data-sexample="file" title="A file with a line for each value">+ Example</button>`],
    ['script', 'Job script', 'Job script', `The script of one run: shipyard fills in the placeholders, writes it into the run's own directory and runs it there, as one task of a Slurm job array.
      <ul><li><code>#SBATCH</code> lines: what the run needs, e.g. <code>--nodes</code>, <code>--ntasks-per-node</code>, <code>--time</code>, <code>--partition</code>. The machine's options (Configuration → Runs) come first and yours win. Shipyard sets <code>--array</code>, <code>--job-name</code> and <code>--output</code> itself.</li>
      <li>Before it runs, the build's environment is loaded (its modules, paths) and the run settings of the machine and code.</li>
      <li><code>{launcher}</code> is the launch command configured for the machine (e.g. <code>srun --cpu-bind=cores</code>; empty without Slurm; its value on each machine: beside, under Placeholders), <code>{prefix}</code> where the build is installed.</li>
      <li>What it prints goes to <code>stdout</code> and <code>stderr</code> of the run; its exit code says whether the run worked (0).</li>
      <li><code># shipyard: for NAME</code> … <code># shipyard: end</code>: lines shipyard writes several times into the script, one copy each; no loop variable of its own: in each copy the placeholders are that copy's. a copy per value the run has, so the script stays the same however the runs are made. NAME is
        a value (What varies): <i>in one run</i> a copy per value, <code>{NAME}</code> that value; otherwise written once, with the run's; or
        a code: written into the runs that have a build of it and left out of the others; in a run group a copy per build of the code (e.g. <code>kronos:a</code> and <code>kronos:b</code>), <code>{code}</code>, <code>{variant}</code>, <code>{kronos.env}</code>, <code>{kronos.prefix}</code>, <code>{kronos.build}</code>, <code>{kronos.src}</code>, <code>{kronos.variant}</code> that build's (each copy starts with a comment <code># kronos:a</code>); in the runs of a build alone written once, <code>{kronos.env}</code>, <code>{kronos.prefix}</code> its <code>{env}</code>, <code>{prefix}</code>. So one job script serves every run of a study of several codes, each code's lines in its block. Instead of a block: each build by name, <code>{kronos:a.env}</code>, <code>{kronos:a.prefix}</code> …. A study of one code needs no block (<code>{env}</code>, <code>{prefix}</code>).</li></ul>`,
      `${jobsOf(f).length ? `<div class="row jhead">${jobCaret(f, 0)}<b class="jtitle" data-jtoggle="0">Job script 1</b>${jobPickHtml(f, 0)}</div>` : ''}<div class="jbody" data-jbody="0" ${jobIsOpen(f, 0) ? '' : 'hidden'}>${scriptCodesHtml(f)}<textarea data-s="script" data-unit="${esc(curUnit(f).key)}" data-lang="sh" class="mono" rows="${Math.max(10, Math.min(30, (f.script || '').split('\n').length + 2))}" spellcheck="false">${esc(f.script || '')}</textarea>
      <div class="fields" style="margin-top:8px">${sfld('tasks per run', 'tasks', f.tasks || '', {mono: true, ph: tasksHint(f), hint: `<div class="fielderr" data-ferr="tasks"></div>the number of tasks (MPI ranks) of a run: <code>{ntasks}</code> in the launch command (<code>mpirun -n {ntasks}</code>) and the script, and <code>--ntasks</code> for Slurm unless the script sets it. A number, or with the values: <code>{gpus}</code> (one per GPU), <code>{nodes} * 4</code>, <code>min({n}, prod({grid}))</code>. Empty: from the <code>#SBATCH</code> lines (<code>--ntasks</code>, <code>--ntasks-per-node</code>, <code>--gpus</code> with <code>--gpus-per-task</code>)`})}</div>
      <div id="sf-progs">${progsHtml()}</div>
      ${profileHtml(f)}</div>
      ${jobCardsHtml(f)}
      <div id="sf-profwarn">${profWarnHtml()}</div>`,
      `${jobAddHtml(f)}<button class="small" data-sexample="script" title="Replace it with an example that fits the study: its codes and how their builds share runs, the values (in one run or not), the scaling; only the PROGRAM line is yours to fill in">Example</button>`],
    ['preview', 'Preview and test', 'Preview and test', 'One run as it will be: its job script as shipyard submits it on each machine, with where each part comes from (the #SBATCH options of the machine, its environment, the code, the job script and the study; the run environment; every placeholder), and its files with the values filled in. <b>Test with Slurm</b> asks the machine whether Slurm accepts it (<code>sbatch --test-only</code>: nothing runs).',
      `<div id="sf-preview">${previewHtml()}</div>`],
    ['outputs', 'Output', 'Output files of each run', `The files each run writes that you want: copied back after each run, to keep and to take values from (in the study's <b>Post-process</b> tab, once runs have finished: text patterns, CSV columns, JSON keys, tried live on their output). They do not exist yet: give each a path, <b>relative to the run's own directory</b>, the directory its job script runs in, one per run (<span data-rundir>${runDirHtml()}</span>).
      <ul><li><b>path:</b> <code>timings.json</code>, <code>out/timings.json</code>; wildcards: <code>bench_out/*.csv</code> (<code>*</code> and <code>?</code> within a directory), <code>**/*.csv</code> (in any directory), <code>*</code> (every file the run writes); a directory (<code>bench_out</code>): all of it; the run's values: <code>out_{N}.json</code>; <code>{point_dir}/out.json</code>: each point's own directory (a run of several points, values in one run or a run group: a directory of each in the run's; else the run's own), the same path however the runs are made, written by the job script as <code>&gt; {point_dir}/out.json</code> inside its <code># shipyard: for</code> block (or <code>cd {point_dir}</code> there). Shipyard's own files (<code>job.sh</code>, <code>shipyard.*</code>) and hidden ones are not taken. Below each: what it matches in the last finished run; a file of 100 MB or more is marked (it is copied back after every run)</li>
      <li>not an absolute path: if the program writes elsewhere (<code>$SCRATCH</code>), copy the file into the run's directory at the end of the job script (<code>cp "$SCRATCH/out.json" .</code>)</li>
      <li>each is copied back after the run, into the study's <code>runs/MACHINE/POINT/rN/</code>; with <b>in results/</b> also into the results folder (<code>files/MACHINE/POINT/rN/</code>, its path a column of <code>results.csv</code>)</li>
      <li><code>stdout</code> and <code>stderr</code> are always copied back: a value you think of later can be read from them</li></ul>`,
      `${(() => { const ks = f.keep_std || {}, kb = k => `<label class="meta" title="also in the results folder"><input type="checkbox" data-skeep="${k}" ${ks[k] !== false ? 'checked' : ''}> in results/</label>`;
        return `<div class="srow outfile head meta"><span>name</span><span>path in the run's directory</span><span>what is in it</span><span title="also in the results folder: results/files/MACHINE/POINT/rN/">in results/</span><span></span></div>
      <div class="srow outfile builtin"><code>stdout</code><span class="meta">what the run prints</span>${kb('stdout')}</div>
      <div class="srow outfile builtin"><code>stderr</code><span class="meta">its errors</span>${kb('stderr')}</div>`; })()}
      ${[...new Set(jobProfiles(f).map(pr => (PROFILERS[pr.tool] || [])[3]).filter(Boolean))].map(x => `<div class="srow outfile builtin"><code>${x}</code><span class="meta">the profiler's reports (Job script → Profiling)</span></div>`).join('')}
      ${(f.outputs || []).length && !isNew ? `<div class="meta" id="sf-omhead" style="margin:6px 0">${outMatchHead()}</div>${app.runFormTab === 'outputs' ? (setTimeout(loadOutMatches, 0), '') : ''}` : ''}
      ${(f.outputs || []).map(outRow).join('')}
      ${(f.read_files || []).length ? `<p class="meta" style="margin:6px 0">Also copied back, as values of Post-process read them (as saved): ${f.read_files.map(x => `<code>${esc(x.path)}</code> (${x.by.map(esc).join(', ')})`).join(', ')}. No output file captures them: they are not in <code>results/</code>, and Post-process lists them only as the file each of those values reads; an output whose path captures them (e.g. <code>bench_out/*.csv</code>) does both.</p>` : ''}
      <div class="fields">
        ${sfld('results folder', 'results', f.results, {mono: true, ph: 'results', hint: "in the study's directory: <code>results.csv</code> (a row per run: its values, build, time and the values Post-process takes) and <code>files/</code> (the files in results/)"})}
      </div>`,
      `<button class="small" data-sadd="outputs">+ Output file</button>`],
    ['summary', 'Summary', 'Summary', isNew ? 'The study as it will be created, and what is still missing.' : 'The study as it will be saved, and what you changed since it was last saved.',
      `<div id="sf-summary">${summaryHtml(f)}</div>`]];
  if (!sections.some(x => x[0] === app.runFormTab)) app.runFormTab = 'where';
  for (const k in TAB_NUM) delete TAB_NUM[k];
  sections.forEach(([k], i) => { TAB_NUM[k] = i + 1; });
  const at = sections.findIndex(x => x[0] === app.runFormTab), changed = formChangedTabs();
  const nav = (i, label) => i >= 0 && i < sections.length ? `<button data-sftab="${sections[i][0]}">${label}</button>` : '';
  return `<div class="editor" id="study-form" style="${isNew ? '' : 'margin-top:8px'}">
    <div class="row"><h3>${ico('study')}${isNew ? 'New study' : 'Settings'}</h3>${!isNew && runToml ? studyTomlSeg('form') : ''}${app.runFormDirty ? '<span class="meta">changed</span>' : ''}
      <span style="margin-left:auto" class="row">${!isNew ? `<button data-sdelete title="Remove the study, its results and collected outputs">Delete</button>` : ''}
        ${app.runFormDirty ? '<button data-srevert>Revert</button>' : ''}${save}${close}</span></div>
    ${restoreBanner()}
    ${app.runFormErr ? `<div class="banner err" style="margin-top:8px">${errHtml(app.runFormErr)}</div>` : ''}
    <div class="tabs stabs">${sections.map(([k, short, title], i) => `<a class="${k === app.runFormTab ? 'on' : ''}" data-sftab="${k}" title="${esc(title)}"><span class="num">${i + 1}</span>${short}<span class="dot" ${changed.has(k) ? '' : 'hidden'} title="changed since it was saved">•</span></a>`).join('')}</div>
    <div class="sgrid"><div class="smain">
    ${sections.map(([k, , title, help, body, extra], i) => `<div data-sfpanel="${k}" ${k === app.runFormTab ? '' : 'hidden'}>${step(i + 1, title, help, `<div id="sf-flow-${k}">${phFlowHtml(k, f)}</div>` + body, extra)}
      <div class="row" style="margin-top:14px">${nav(i - 1, '← ' + (sections[i - 1] || [])[1])}<span style="margin-left:auto"></span>${nav(i + 1, (sections[i + 1] || [])[1] + ' →')}${k === 'summary' ? save : ''}</div></div>`).join('')}
    </div><aside class="sph" id="sf-ph">${placeholdersHtml()}</aside></div></div>`;
}
// The placeholders a study's form has, and the tab that defines each (from): the panel beside the form and the
// "defines / can use" of each tab come from this (with the values of the previewed run, once there is one).
const TAB_NUM = {};  // (tab: its number, as shown)
const TAB_NAME = {where: 'What runs where', varies: 'What varies', repeats: 'Repeats', patch: 'Patch', build: 'Build', script: 'Job script', files: 'Input', preview: 'Preview and test', outputs: 'Output', summary: 'Summary', config: 'the configuration'};
function phCatalog(f) {
  const sc = (f && f.scaling) || {}, over = (sc.over || 'nodes').trim() || 'nodes', out = [];
  const add = (group, from, names) => names.forEach(n => { if (n && !out.some(x => x.name === n)) out.push({name: n, group, from}); });
  if (sc.kind) add('scaling', 'varies', [over, over + '_grid', 'size', 'local_size']);
  add('point', 'varies', ((f && f.axes) || []).map(a => a.name.trim()));
  add('computed', 'varies', ((f && f.computed) || []).map(c => c.name.trim()));
  add('launch', 'varies', ['args']);
  add('launch', 'config', ['launcher']);
  add('launch', 'script', ['nodes', 'ntasks', 'profile']);
  add('run', 'repeats', ['repeat']);
  add('run', 'varies', ['point']);
  add('run', 'where', ['study', 'study_dir', 'target', 'run_dir', 'point_dir', 'shared_dir', 'instance']);
  const u = curUnit(f);
  if (f && f.one_script && formUnits(f).length > 1) {  // (one job script for all: each code's lines in its block, by name)
    add('launch', 'where', formCodes(f).map(c => c + '.env'));
    add('build', 'where', [...formCodes(f).flatMap(c => [c + '.prefix', c + '.build', c + '.src', c + '.variant']), 'code', 'variant']);
  } else if (u.group !== undefined) {  // (a run group, the job script shown: each code's environment and paths by name)
    const byName = unitCodes(u).flatMap(c => (bs => bs.length > 1 ? bs : [])(u.builds.filter(x => x.split(':')[0] === c)));  // (a code with several builds here: each by name)
    add('launch', 'where', [...unitCodes(u).map(c => c + '.env'), ...byName.map(b => b + '.env')]);
    add('build', 'where', [...unitCodes(u).flatMap(c => [c + '.prefix', c + '.build', c + '.src', c + '.variant']), ...byName.flatMap(b => [b + '.prefix', b + '.build', b + '.src', b + '.variant']), 'code', 'variant']);
  } else add('build', 'where', ['prefix', 'src', 'build', 'code', 'variant']);
  add('machine', 'where', ['machine', 'env', 'root']);
  const p = app.runPrev;
  for (const x of (p && p.placeholders) || []) add(x.group, x.group === 'point' ? 'varies' : x.group === 'vars' || x.group === 'runvars' || x.name.startsWith('sbatch:') ? 'config' : 'where', [x.name]);  // (vars, …)
  const vals = Object.fromEntries(((p && p.placeholders) || []).map(x => [x.name, x]));
  const exprOf = Object.fromEntries(((f && f.computed) || []).map(c => [c.name.trim(), '= ' + String(c.expr || '').trim()]));  // (as typed: before the preview)
  const prof = f && f.profile && f.profile.tool ? profCommand(f.profile) : '';  // (of a run profiled: as the form has it)
  return out.map(x => ({...x, value: x.name === 'profile' ? prof : (vals[x.name] || {}).value, where: x.group === 'computed' ? exprOf[x.name] : (vals[x.name] || {}).where}));
}
const phHelp = n => PH_HELP[n] || (m => m ? {env: `the environment of ${m[1]}: its build's env.sh and run settings (a line of its own, before its launch; best in a subshell of its own)`,
  prefix: `where ${m[1]}'s build is installed`, build: `${m[1]}'s build directory`, src: `${m[1]}'s source`,
  variant: `${m[1]}'s variant`}[m[2]] : null)(/^([\w-]+(?::[\w-]+)?)\.(env|prefix|build|src|variant)$/.exec(n)) || 'click: write it where the cursor is';
export const phChip = n => `<code class="phchip" data-ph="${esc(n)}" title="${esc(phHelp(n))}">{${esc(n)}}</code>`;
const phFrom = k => k === 'config' ? '<span class="phfrom" title="from the configuration of the machine and code (Configuration → Runs)">⚙</span>'
  : `<a class="phfrom" data-sftab="${k}" title="defined in ${esc(TAB_NAME[k] || k)}">${TAB_NUM[k] || '?'}</a>`;
function phFlowHtml(key, f) {
  const cat = phCatalog(f), chips = xs => xs.map(x => phChip(x.name)).join(' ');
  const of = from => cat.filter(x => x.from === from);
  const values = cat.filter(x => x.group === 'scaling' || x.group === 'point');
  const row = (label, html) => `<b>${label}</b><span>${html}</span>`;
  const flows = {
    where: [row('defines', chips(of('where')) + ' <span class="meta">(of the run and its build)</span>'), row('can use', '<span class="meta">no placeholders: it decides what the others have</span>')],
    varies: [row('defines', chips(of('varies')) + (values.length ? '' : ' <span class="meta">and a placeholder for each value you add</span>')),
             row('can use', '<span class="meta">in the text of a use: <code>{}</code>, its value; a flag or a line of a file also any value of the run; a compile-time use only its own value (a script: the values it sets, chosen in its first field)</span>')],
    script: [row('defines', chips(of('script')) + ' <span class="meta">({nodes} and {ntasks} from its #SBATCH lines and tasks per run, in those lines too, unless a value has the name; {profile} from Profiling)</span>'), row('can use', '<span class="meta">every placeholder on the right</span>')],
    files: [row('defines', '<span class="meta">no placeholders: files in the run\'s directory</span>'), row('can use', '<span class="meta">every placeholder on the right (with <i>fill in placeholders</i>)</span>')],
    preview: [row('shows', '<span class="meta">every placeholder with the value of the run chosen</span>')],
    outputs: [row('defines', '<span class="meta">no placeholders: the files Post-process reads, and the results folder keeps</span>'), row('can use', `<span class="meta">in a path: the run's values</span> ${chips(values) || '<span class="meta">(the values of What varies)</span>'} <span class="meta">and wildcards <code>*</code> <code>?</code> <code>**/</code>; relative to the run's directory</span>`)],
    results: [row('defines', '<span class="meta">no placeholders: the columns of the results table</span>'), row('can use', '<span class="meta">no placeholders: the files are stdout, stderr and the output files</span>')],
    summary: []};
  const r = flows[key] || [];
  return r.length ? `<div class="phflow">${r.join('')}</div>` : '';
}
const normProf = pr => { const t = v => v === undefined || v === null ? '' : String(v); pr = pr || {};
  return pr.tool ? {tool: t(pr.tool), command: t(pr.command).trim(), setup: t(pr.setup).trim(), runs: t(pr.runs) || 'first'} : {tool: ''}; };
// what the form is: the same text for the same study (as loaded, as read back from the page)
function normForm(f) {
  const t = v => v === undefined || v === null ? '' : String(v);
  const sc = f.scaling || {};
  const fc = formCodes(f), vo = f.variants_of || {};
  return {name: t(f.name), title: t(f.title), description: t(f.description), code: t(f.code), variants: [...(f.variants || [])].sort(),
    codes: fc, run_groups: JSON.stringify(tgGroups(f).filter(g => g.length > 1).map(g => [...g].sort())), variants_of: fc.length > 1 ? Object.fromEntries(fc.map(c => [c, [...(vo[c] || ['default'])].sort()])) : {}, targets: [...(f.targets || [])].sort(), commit: t(f.commit),
    launcher: t(f.launcher), array_limit: t(f.array_limit), hooks: t(f.hooks),
    build_target: fc.length > 1 ? JSON.stringify(Object.fromEntries(fc.map(c => [c, t((f.build_targets || {})[c]).split(/[,\s]+/).filter(Boolean).join(' ')]))) : t(f.build_target).split(/[,\s]+/).filter(Boolean).join(' '), tasks: t(f.tasks).trim(),
    scaling: sc.kind ? {kind: t(sc.kind), over: t(sc.over || 'nodes'), counts: t(sc.counts), size: t(sc.size)} : {kind: ''},
    axes: (f.axes || []).filter(a => t(a.name).trim() || t(a.values).trim()).map(a => ({name: t(a.name).trim(), values: t(a.values), zip: zipOf(a), about: t(a.about).trim()})),
    computed: (f.computed || []).filter(c => t(c.name).trim() || t(c.expr).trim()).map(c => ({name: t(c.name).trim(), expr: t(c.expr).trim(), about: t(c.about).trim()})), repeats: t(f.repeats || '1'), warmup: t(f.warmup || ''),
    uses: (f.uses || []).filter(u => t(u.value)).map(u => { const repo = u.as === 'script' && u.src === 'repo'; return {value: t(u.value), ...(u.as === 'script' && useNames(u).length > 1 ? {values: useNames(u)} : {}), as: t(u.as) || 'flag',
      text: u.as === 'script' && !repo ? t(u.text).replace(/\s+$/, '') : t(u.text).trim(), file: ['file', 'template'].includes(u.as) || repo ? t(u.file).trim() : '',
      lang: u.as === 'script' ? t(u.lang) || (repo && /\.py$/.test(t(u.file)) ? 'python' : 'shell') : '', src: repo ? 'repo' : '', ...(u.as === 'patch' ? {text: '', patches: (u.patches || []).map(t)} : {}), code: t(u.code)}; }),
    script: f.scripts && formUnits(f).length > 1 ? JSON.stringify(Object.fromEntries(formUnits(f).map(u => [u.key, t(f.scripts[u.key]).replace(/\s+$/, '')]))) : t(f.script).replace(/\s+$/, ''),
    files: (f.files || []).filter(x => t(x.name).trim() || t(x.text)).map(x => ({name: t(x.name).trim(), text: t(x.text).replace(/\s+$/, ''), fill: x.fill !== false, code: t(x.code)})),
    extract: (f.extract || []).filter(e => t(e.name).trim() || t(e.regex) || t(e.column) || t(e.key) || e.how === 'file').map(e => ({name: t(e.name).trim(), file: t(e.file).trim() || 'stdout', how: t(e.how) || 'regex',
      regex: (t(e.how) || 'regex') === 'regex' ? t(e.regex) : '', column: e.how === 'csv' ? t(e.column).trim() : '', key: e.how === 'json' ? t(e.key).trim() : '',
      type: e.how === 'file' ? 'float' : t(e.type) || 'float', match: e.how === 'file' ? 'last' : matchOf(t(e.match), t(e.nth)), unit: t(e.unit).trim(), code: t(e.code)})),
    outputs: (f.outputs || []).filter(o => t(o.path).trim() || t(o.name).trim()).map(o => ({name: t(o.name).trim() || t(o.path).trim(), path: t(o.path).trim(), about: t(o.about).trim(), keep: o.keep !== false})), results: t(f.results),
    keep_std: {stdout: (f.keep_std || {}).stdout !== false, stderr: (f.keep_std || {}).stderr !== false},
    patches: (f.patches || []).map(p => ({file: t(p.file), diff: t(p.diff), code: t(p.code)})),
    profile: normProf(f.profile),
    jobs: jobsOf(f).map(j => ({machines: [...(j.machines || [])].sort(), script: t(j.script).replace(/\s+$/, ''), tasks: t(j.tasks).trim(), profile: normProf(j.profile)})),
    shared: {scope: t((f.shared || {}).scope) || 'point', per_build: (f.shared || {}).per_build !== false}, one_script: !!f.one_script && formUnits(f).length > 1};
}
const FORM_TAB = {name: 'where', title: 'where', description: 'where', tasks: 'script', one_script: 'script', shared: 'repeats', code: 'where', codes: 'where', run_groups: 'where', variants_of: 'where', variants: 'where', targets: 'where', commit: 'where', launcher: 'where', array_limit: 'where', hooks: 'where', jobs: 'script', build_target: 'build',
  scaling: 'varies', axes: 'varies', computed: 'varies', uses: 'varies', repeats: 'repeats', warmup: 'repeats', patches: 'patch', script: 'script', profile: 'script', files: 'files', outputs: 'outputs', keep_std: 'outputs', extract: 'outputs', results: 'outputs'};
export function formChanges(cur) {  // [[key, before, after]] of what differs from the study as saved
  if (!app.runFormOrig || app.runNew) return [];
  const a = normForm(app.runFormOrig), b = normForm(cur || readStudyForm());
  return Object.keys(FORM_TAB).filter(k => !same(a[k], b[k])).map(k => [k, a[k], b[k]]);
}
// Whether the study's settings have changes not saved (asked before leaving them): what is typed now against the study
// as saved (a click, a tab, a control of the view, a field opened and left as it was: none); the TOML as typed against
// the file; a version restored or a new study: until saved
export function formDirty() {
  if (!app.runFormDirty) return false;
  if (app.runNew || app.runRestore || !app.runFormOrig) return true;
  if (runToml && runToml.on) return runToml.text !== runToml.orig;
  return formChanges($('#study-form') ? undefined : app.runForm).length > 0;
}
function formChangedTabs() { return new Set(formChanges(app.runForm).map(([k]) => FORM_TAB[k])); }
export function updateFormTabs() {  // (the marks of the changed tabs, and the summary, as the form is edited)
  if (!$('#study-form')) return;
  const ch = new Set(formChanges().map(([k]) => FORM_TAB[k]));
  document.querySelectorAll('#study-form [data-sftab] .dot').forEach(d => { d.hidden = !ch.has(d.parentNode.dataset.sftab); });
  const f = readStudyForm();
  if (app.runFormTab === 'summary') { const e = $('#sf-summary'); if (e) e.innerHTML = summaryHtml(f); }
  const ph = $('#sf-ph'); if (ph) ph.innerHTML = placeholdersHtml(f);
  for (const k of ['varies']) { const e = $('#sf-flow-' + k); if (e) e.innerHTML = phFlowHtml(k, f); }
}
// a line diff (the longest common subsequence: the texts are short)
function lineDiff(a, b) {
  const x = a ? a.split('\n') : [], y = b ? b.split('\n') : [], n = x.length, m = y.length;
  if (n * m > 250000) return [['-', `(${n} lines)`], ['+', `(${m} lines)`]];
  const L = Array.from({length: n + 1}, () => new Int32Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = x[i] === y[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const out = [];
  let i = 0, j = 0;
  while (i < n || j < m) {
    if (i < n && j < m && x[i] === y[j]) { out.push([' ', x[i]]); i++; j++; }
    else if (j < m && (i >= n || L[i][j + 1] >= L[i + 1][j])) out.push(['+', y[j++]]);
    else out.push(['-', x[i++]]);
  }
  return out;
}
function diffHtml(a, b) {  // the changed lines with two lines around them
  const d = lineDiff(a, b), keep = d.map((r, i) => d.slice(Math.max(0, i - 2), i + 3).some(q => q[0] !== ' '));
  let out = '', gap = false;
  d.forEach((r, i) => {
    if (!keep[i]) { if (!gap) out += '<span class="dl">…</span>\n'; gap = true; return; }
    gap = false; out += `<span class="${r[0] === '+' ? 'da' : r[0] === '-' ? 'dr' : 'dl'}">${r[0]} ${esc(r[1])}</span>\n`;
  });
  const plus = d.filter(r => r[0] === '+').length, minus = d.filter(r => r[0] === '-').length;
  return `<details><summary class="meta">+${plus} −${minus} line${plus + minus !== 1 ? 's' : ''}</summary><pre class="log sdiff">${out}</pre></details>`;
}
const LABELS = {name: 'name', description: 'description', code: 'code', codes: 'codes', run_groups: 'run groups', variants_of: 'variants of each code', variants: 'variants', targets: 'machines', commit: 'commit', launcher: 'launcher', array_limit: 'array limit', hooks: 'hooks', jobs: 'job scripts of some machines', build_target: 'targets built',
  scaling: 'scaling', axes: 'other values', uses: 'used as', repeats: 'repeats', warmup: 'warm-up repeats', patches: 'patches', script: 'job script', profile: 'profiling', files: 'input files', outputs: 'output files', extract: 'values taken', results: 'results file'};
const scalingText = sc => !sc.kind ? 'none' : `${sc.kind} scaling over ${sc.over || 'nodes'}: ${splitVals(sc.counts).join(', ') || '(no counts)'}; ${sc.kind === 'strong' ? 'problem size' : 'size per one'} ${splitVals(sc.size).join(', ') || '(none)'}`;
const profText = x => !x || !x.tool ? 'none' : `${x.command || x.tool} (${x.runs === 'all' ? 'every run' : 'repeat 1'})${x.setup ? '; setup: ' + x.setup.replace(/\n/g, '; ') : ''}`;
const exText = e => `${e.name}: ${{regex: 'pattern ' + e.regex, csv: 'column ' + e.column + (e.where ? ' where ' + e.where : ''), json: 'key ' + e.key, file: 'the whole file'}[e.how || 'regex']} in ${e.file || 'stdout'}${(e.files ?? 'all') !== 'all' ? ` (${/^\d+$/.test(String(e.files)) ? 'file number ' + e.files + ' from 0' : e.files + ' file'})` : ''}${(e.match ?? 'last') !== 'last' && e.how !== 'file' ? ` (${/^\d+$/.test(String(e.match)) ? 'number ' + e.match + ' from 0' : e.match})` : ''}`;
// Which one of a value found several times: last, first, the n-th (from 0; match = n in study.toml), or all.
// The form has a select (data-r=match: last, first, nth, all) and the n beside it (data-r=nth), shown for n-th.
const MATCHES = [['last', 'last'], ['first', 'first'], ['nth', 'n-th'], ['all', 'all (a list)']];
export function matchHtml(m, nth, title) {
  const s = String(m ?? 'last'), num = /^\d+$/.test(s), v = num ? 'nth' : s || 'last', n = num ? s : String(nth ?? '') || '0';
  return `<span class="matchsel"><select data-r="match" title="${esc(title)}">${MATCHES.map(([x, l]) => `<option value="${x}" ${x === v ? 'selected' : ''}>${l}</option>`).join('')}</select>`
    + `<input type="number" data-r="nth" min="0" step="1" value="${esc(n)}" title="n: 0 is the first one, 1 the second, …" ${v === 'nth' ? '' : 'hidden'}></span>`;
}
document.addEventListener('change', ev => {  // (the n-th file: its number field)
  if (ev.target.matches && ev.target.matches('.matchsel select[data-r="files"]')) {
    const n = ev.target.parentNode.querySelector('[data-r="filesnth"]');
    if (n) { n.hidden = ev.target.value !== 'nth'; if (!n.hidden) n.focus(); }
  }
}, true);
export const matchOf = (sel, nth) => sel === 'nth' ? String(Math.max(0, parseInt(nth, 10) || 0)) : /^\d+$/.test(String(sel ?? '')) ? String(sel) : (sel || 'last');
document.addEventListener('change', ev => { if (ev.target.matches && ev.target.matches('select.zipsel')) ev.target.classList.toggle('on', !!ev.target.value); });
document.addEventListener('change', ev => {  // (n-th: its number field)
  if (ev.target.matches && ev.target.matches('.matchsel select[data-r="match"]')) {
    const n = ev.target.parentNode.querySelector('[data-r="nth"]');
    if (n) { n.hidden = ev.target.value !== 'nth'; if (!n.hidden) n.focus(); }
  }
}, true);
const axisText = a => `${a.name} = ${splitVals(a.values).join(', ')}${zipOf(a) ? ` (paired ${zipOf(a)})` : ''}`;
function changeHtml([k, a, b]) {
  const qq = v => v === '' ? '<span class="meta">(empty)</span>' : `<code>${esc(v)}</code>`;
  const byName = (xs, ys, show, txt) => {
    const A = new Map(xs.map(x => [x.name, x])), B = new Map(ys.map(x => [x.name, x])), L = [];
    for (const [n, x] of B) if (!A.has(n)) L.push(`<div><span class="da">added</span> ${show(x)}</div>`);
    for (const [n, x] of A) if (!B.has(n)) L.push(`<div><span class="dr">removed</span> ${show(x)}</div>`);
    for (const [n, x] of B) if (A.has(n) && !same(A.get(n), x)) L.push(`<div><span class="dc">changed</span> ${txt ? `<code>${esc(n)}</code>${A.get(n).fill !== x.fill ? ` (fill in: ${x.fill ? 'on' : 'off'})` : ''}${A.get(n).text !== x.text ? diffHtml(A.get(n).text, x.text) : ''}` : `${show(A.get(n))} → ${show(x)}`}</div>`);
    return L.join('');
  };
  let body;
  const per = x => { try { return x.startsWith('{"') ? JSON.parse(x) : null; } catch (e) { return null; } };  // (a job script per code)
  if (k === 'script' && (per(a) || per(b))) {
    const A = per(a) || {}, B = per(b) || {}, all = [...new Set([...Object.keys(A), ...Object.keys(B)])];
    body = all.filter(c => A[c] !== B[c]).map(c => `<div class="meta">${esc(c)}</div>${diffHtml(A[c] ?? (per(a) ? '' : a), B[c] ?? (per(b) ? '' : b))}`).join('');
  }
  else if (k === 'script' || k === 'hooks') body = diffHtml(a, b);
  else if (k === 'build_target' && (per(a) || per(b))) {
    const A = per(a) || {}, B = per(b) || {};
    body = [...new Set([...Object.keys(A), ...Object.keys(B)])].filter(c => (A[c] || '') !== (B[c] || '')).map(c => `<code>${esc(c)}</code>: ${qq(A[c] || '')} → ${qq(B[c] || '')}`).join('; ');
  }
  else if (k === 'codes') body = [...b.filter(x => !a.includes(x)).map(x => `<span class="da">+ ${esc(x)}</span>`), ...a.filter(x => !b.includes(x)).map(x => `<span class="dr">− ${esc(x)}</span>`)].join(' ');
  else if (k === 'run_groups') body = (x => x.length ? x.map(g => `[${g.map(esc).join(' + ')}]`).join(', ') : 'each build alone')(JSON.parse(b || '[]'));
  else if (k === 'variants_of') body = Object.keys({...a, ...b}).filter(c => !same(a[c], b[c])).map(c => `<code>${esc(c)}</code>: ${esc((b[c] || []).join(', ') || '—')}`).join('; ');
  else if (k === 'variants' || k === 'targets') body = [...b.filter(x => !a.includes(x)).map(x => `<span class="da">+ ${esc(x)}</span>`), ...a.filter(x => !b.includes(x)).map(x => `<span class="dr">− ${esc(x)}</span>`)].join(' ');
  else if (k === 'scaling') body = `${esc(scalingText(a))} → <b>${esc(scalingText(b))}</b>`;
  else if (k === 'profile') body = `${esc(profText(a))} → <b>${esc(profText(b))}</b>`;
  else if (k === 'axes') body = byName(a, b, x => `<code>${esc(axisText(x))}</code>`);
  else if (k === 'uses') {
    const A = a.map(u => JSON.stringify(u)), B = b.map(u => JSON.stringify(u));
    body = [...b.filter((u, i) => !A.includes(B[i])).map(u => `<div><span class="da">added</span> <code>${esc(useText(u))}</code></div>`),
            ...a.filter((u, i) => !B.includes(A[i])).map(u => `<div><span class="dr">removed</span> <code>${esc(useText(u))}</code></div>`)].join('')
      || '<span class="meta">the same, in another order</span>';
  }
  else if (k === 'files') body = byName(a, b, x => `<code>${esc(x.name)}</code>`, true);
  else if (k === 'outputs') body = byName(a, b, x => `<code>${esc(x.name === x.path ? x.path : x.name + ': ' + x.path)}</code>`);
  else if (k === 'extract') body = byName(a, b, x => `<code>${esc(exText(x))}</code>`);
  else body = `${qq(a)} → ${qq(b)}`;
  return `<tr><th><a data-sftab="${FORM_TAB[k]}" title="Go to it">${LABELS[k]}</a></th><td>${body}</td></tr>`;
}
// the summary tab: the study as it is in the form (what runs, how many, with what), its problems, and what changed
// the values a use selects that it does not use (its text has no {}, {NAME}, {NAME[i]}; a script written here: no $NAME)
function useRefs(u) {
  const names = useNames(u).filter(Boolean), t = String(u.text || ''), k = n => n.replace(/\W/g, '');
  if (['env', 'template'].includes(u.as)) return names;  // (the whole value, always)
  if (u.as === 'patch')  // (in the lines the edits chosen add)
    return names.filter(n => ((app.runForm && app.runForm.patches) || []).filter(p => (u.patches || []).includes(p.file)).some(p => ptAdded(p.diff).some(l => new RegExp(`\\{${k(n)}(\\[\\d+\\])?\\}`).test(l))));
  if (u.as === 'script' && u.src !== 'repo')  // (its environment: $NAME, ${NAME}, os.environ["NAME"], getenv("NAME"); the first also $VALUE)
    return names.filter((n, j) => new RegExp(`(\\$\\{?${k(n)}\\b|["']${k(n)}["'])`).test(t) || (j === 0 && /(\$\{?VALUE\b|["']VALUE["'])/.test(t)));
  if (!t.trim()) return names.slice(0, 1);  // (the default text: the value)
  return names.filter((n, j) => new RegExp(`\\{${k(n)}(\\[\\d+\\])?\\}`).test(t) || (j === 0 && t.includes('{}')));
}
export function useWarnHtml(u) {
  if (u.as === 'patch' && u.value) {
    if (!(u.patches || []).length) return '<div class="usewarn">⚠ Choose the edit(s) it is filled into (tab <a data-sftab="patch">Patch</a>).</div>';
    if (!useRefs(u).length) return `<div class="usewarn">⚠ <code>${esc(u.value)}</code> is chosen, but the edits chosen do not have <code>{${esc(u.value)}}</code> (or <code>{${esc(u.value)}[0]}</code> …) in a line they add: write it there (tab <a data-sftab="patch">Patch</a>).</div>`;
    return '';
  }
  const miss = useNames(u).filter(Boolean).filter(n => !useRefs(u).includes(n));
  if (!miss.length) return '';
  const where = u.as === 'script' ? (u.src === 'repo' ? 'its arguments' : 'the script') : 'its text';
  const how = u.as === 'script' && u.src !== 'repo' ? miss.map(n => '$' + n).join(', ') : miss.map(n => `{${n}}` + (useNames(u)[0] === n ? ' or {}' : '')).join(', ');
  return `<div class="usewarn">⚠ ${miss.map(n => `<code>${esc(n)}</code>`).join(', ')} ${miss.length > 1 ? 'are' : 'is'} chosen, but ${where} ${where === 'its arguments' ? 'do' : 'does'} not use ${miss.length > 1 ? 'them' : 'it'} (<code>${esc(how)}</code>)${u.as === 'script' && u.src === 'repo' ? `: fine only if the script reads ${miss.map(n => '<code>$' + esc(n) + '</code>').join(', ')} from its environment` : ''}.</div>`;
}
export function usePatchLinesHtml(u) {  // (the lines of the edits chosen that have the value)
  const re = new RegExp(`\\{${String(u.value || '').replace(/\W/g, '')}(\\[\\d+\\])?\\}`);
  const ls = ((app.runForm && app.runForm.patches) || []).filter(p => (u.patches || []).includes(p.file)).flatMap(p => ptAdded(p.diff).filter(l => u.value && re.test(l)).map(l => [p.file, l.trim()]));
  return ls.length ? `<pre class="log" style="max-height:9em;margin:4px 0">${ls.slice(0, 12).map(([fl, l]) => `<span class="meta">${esc(fl)}:</span> ${ptMark(esc(l), [u.value])}`).join('\n')}${ls.length > 12 ? `\n… ${ls.length - 12} more` : ''}</pre>` : '';
}
// where each input file is named (the job script, a use's text, another input file, profiling): [{name, places}]
function inputFilePlaces(f) {
  return (f.files || []).filter(x => (x.name || '').trim()).map(x => {
    const n = x.name.trim(), q = n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const re = new RegExp(`(^|[\\s'"=:,(<>|])(\\./)?${q}($|[\\s'"),;:<>|])`), places = [];
    const lines = (tab, label, text) => String(text || '').split('\n').forEach((l, i) => { if (re.test(l)) places.push({tab, label: `${label}, line ${i + 1}`, line: l.trim()}); });
    lines('script', 'job script', f.script);
    for (const u of f.uses || []) if (u.as !== 'file' && re.test(String(u.text || ''))) places.push({tab: 'varies', label: (USE_KIND[u.as] || USE_KIND.flag)[2], line: useText(u)});
    for (const y of f.files || []) if (y !== x) lines('files', `input file ${y.name}`, y.text);
    lines('script', 'profiling command', (f.profile || {}).command);
    lines('script', 'profiling setup', (f.profile || {}).setup);
    return {name: n, places};
  });
}
// where each of the study's own values is used: [{name, what, places: [{tab, label, line}]}]
function valuePlaces(f) {
  const sc = f.scaling || {}, over = (sc.over || 'nodes').trim() || 'nodes', k = n => n.replace(/\W/g, '');
  const names = [...(sc.kind ? [[over, 'scaling'], [over + '_grid', 'scaling'], ['size', 'scaling'], ['local_size', 'scaling']] : []),
    ...(f.axes || []).map(a => [a.name.trim(), (a.about || '').trim() || 'yours']).filter(([n]) => n)];
  return names.map(([n, what]) => {  // (a place with warn: chosen, but not used there)
    const re = new RegExp(`\\{${k(n)}(\\[\\d+\\])?\\}`), places = [];
    const lines = (tab, label, text) => String(text || '').split('\n').forEach((l, i) => { if (re.test(l)) places.push({tab, label: `${label}, line ${i + 1}`, line: l.trim()}); });
    for (const u of f.uses || []) {
      if (useRefs(u).includes(n)) places.push({tab: 'varies', label: (USE_KIND[u.as] || USE_KIND.flag)[2], line: useText(u)});
      else if (useNames(u).includes(n)) places.push({tab: 'varies', label: `chosen in a ${(USE_KIND[u.as] || USE_KIND.flag)[2]}, but not in its ${u.as === 'script' && u.src === 'repo' ? 'arguments' : 'text'}`, line: useText(u), warn: true});
    }
    for (const p of f.patches || []) for (const l of ptAdded(p.diff)) if (re.test(l)) places.push({tab: 'patch', label: `patch of ${p.file} (compile time)`, line: l.trim()});
    lines('script', 'job script', f.script);
    for (const x of f.files || []) if (x.fill !== false) lines('files', `input file ${x.name || '(no name)'}`, x.text);
    for (const o of f.outputs || []) if (re.test(o.path || '')) places.push({tab: 'outputs', label: `output file ${o.name || o.path}`, line: o.path});
    lines('script', 'profiling command', (f.profile || {}).command);
    lines('script', 'profiling setup', (f.profile || {}).setup);
    if (new RegExp(`["']${k(n)}["']`).test(String(f.hooks || ''))) places.push({tab: 'where', label: 'hooks', line: ''});
    return {name: n, what, places, used: places.some(x => !x.warn)};
  });
}
function valuePlacesHtml(f) {
  const vs = valuePlaces(f), sc = f.scaling || {}, over = (sc.over || 'nodes').trim() || 'nodes';
  const partner = {[over]: over + '_grid', [over + '_grid']: over, size: 'local_size', local_size: 'size'};
  const via = v => sc.kind && partner[v.name] && (vs.find(w => w.name === partner[v.name]) || {}).used ? partner[v.name] : '';
  if (!vs.length) return '<p class="meta">No values yet (What varies).</p>';
  return `<table class="kv vplaces">${vs.map(v => `<tr><th><code>{${esc(v.name)}}</code><div class="meta">${v.what === 'scaling' ? 'the scaling' : v.what === 'yours' ? 'your value' : esc(v.what)}</div></th><td>${(v.used ? '' : via(v) ? `<div class="meta">not itself: {${esc(via(v))}} is used (the same, another way)</div>` : '<div class="warnt">not used anywhere</div>') + v.places.map(x => `<div${x.warn ? ' class="warnt"' : ''}><a data-sftab="${x.tab}" title="Go to it">${esc(x.label)}</a>${x.line ? `: <code>${esc(x.line.length > 140 ? x.line.slice(0, 140) + '…' : x.line)}</code>` : ''}</div>`).join('')}</td></tr>`).join('')}</table>`;
}
// the study's own placeholders (its values, the scaling's) that nothing uses: runs that differ only in name
function unusedValues(f) {
  const sc = f.scaling || {}, over = (sc.over || 'nodes').trim() || 'nodes';
  const texts = [f.script, ...(f.files || []).filter(x => x.fill !== false).map(x => x.text), ...(f.uses || []).flatMap(u => [u.text, u.file]),
    ...(f.outputs || []).map(o => o.path), (f.profile || {}).command, (f.profile || {}).setup,
    ...(f.patches || []).flatMap(p => ptAdded(p.diff))].map(t => String(t || '')).join('\n');
  const used = n => (f.uses || []).some(u => useRefs(u).includes(n))
    || new RegExp(`\\{${n.replace(/\W/g, '')}(\\[\\d+\\])?\\}`).test(texts)
    || new RegExp(`["']${n.replace(/\W/g, '')}["']`).test(String(f.hooks || ''));  // (hooks: p["NAME"])
  const out = [];  // [name, what, its partner (the same thing another way)]
  if (sc.kind) out.push([over, `how many ${over} (the scaling)`, over + '_grid'], [over + '_grid', `how the ${over} are split per direction (the scaling)`, over],
    ['size', 'the whole problem (the scaling)', 'local_size'], ['local_size', `the problem per one of the ${over} (the scaling)`, 'size']);
  for (const a of f.axes || []) if (a.name.trim()) out.push([a.name.trim(), 'a value of yours', null]);
  // (a scaling value whose partner is used: the same thing another way, it changes with it; not unused)
  return out.filter(([n, , partner]) => !used(n) && !(partner && used(partner))).map(([n, what]) => ({names: [n], what}));
}
// values like 1x2x3x4 of which only some parts are used ({NAME[1]}) and never the whole: [{name, parts, used}]
function partlyUsedValues(f) {
  const sc = f.scaling || {}, over = (sc.over || 'nodes').trim() || 'nodes';
  const names = [...(sc.kind ? [over, over + '_grid', 'size', 'local_size'] : []), ...(f.axes || []).map(a => a.name.trim()).filter(Boolean)];
  const texts = [f.script, ...(f.files || []).filter(x => x.fill !== false).map(x => x.text), ...(f.uses || []).flatMap(u => [u.text, u.file]),
    ...(f.outputs || []).map(o => o.path), (f.profile || {}).command, (f.profile || {}).setup,
    ...(f.patches || []).flatMap(p => ptAdded(p.diff))].map(t => String(t || '')).join('\n');
  const nparts = n => {  // (the most parts its values have: as typed, else the preview's runs)
    const ax = (f.axes || []).find(a => a.name.trim() === n);
    const vals = ax ? axisValues(ax) : ((app.runPrev && app.runPrev.runs) || []).map(r => r.values && r.values[n]).filter(v => v !== undefined && v !== null).map(valText);
    return Math.max(0, ...vals.map(v => String(v).trim().split('x').length));
  };
  const wholeUse = n => (f.uses || []).some(u => {
    if (!useNames(u).includes(n)) return false;
    const textual = ['flag', 'file', 'cmake', 'make'].includes(u.as) || (u.as === 'script' && u.src === 'repo');
    if (!textual) return true;  // (env, template, branch, a script written here: the whole value)
    const t = String(u.text || '').trim();
    return !t || (useNames(u)[0] === n && t.includes('{}'));
  });
  const out = [];
  for (const n of names) {
    const k = n.replace(/\W/g, '');
    if (new RegExp(`\\{${k}\\}`).test(texts) || wholeUse(n)) continue;
    const used = [...new Set([...texts.matchAll(new RegExp(`\\{${k}\\[(\\d+)\\]\\}`, 'g'))].map(m => +m[1]))].sort((a, b) => a - b);
    const parts = nparts(n);
    if (used.length && parts > 1 && used.length < parts) out.push({name: n, parts, used});
  }
  return out;
}
function summaryHtml(f = readStudyForm()) {
  if (!f) return '';
  const n = normForm(f), p = app.runPrev, codes = runMeta.codes || {}, c = codes[n.code] || {};
  const row = (label, tab, v) => `<tr><th><a data-sftab="${tab}" title="Go to it">${label}</a></th><td>${v}</td></tr>`;
  const none = '<span class="meta">none</span>', list = xs => xs.length ? xs.map(x => `<code>${esc(x)}</code>`).join(' ') : none;
  const missing = [];
  if (!n.name && !n.title.trim()) missing.push(['where', 'a name']);  // (a new study: its title, the name shown; its id is given when it is created)
  if (!n.code) missing.push(['where', 'a code']);
  if (!n.targets.length) missing.push(['where', 'a machine to run on']);
  if (n.scaling.kind && !splitVals(n.scaling.counts).length) missing.push(['varies', `how many ${n.scaling.over} (the scaling)`]);
  if (n.scaling.kind && !splitVals(n.scaling.size).length) missing.push(['varies', 'the problem size (the scaling)']);
  for (const k of ['counts', 'size']) if (n.scaling.kind && scalingBad(n.scaling[k], k).length) missing.push(['varies', `${k === 'counts' ? 'how many ' + n.scaling.over : 'the problem size'} (the scaling) that reads, not ${scalingBad(n.scaling[k], k).join(', ')}`]);
  if (!n.script.trim()) missing.push(['script', 'a job script']);
  if (n.uses.some(u => u.as === 'flag') && !n.script.includes('{args}')) missing.push(['script', '{args} in the job script (where the flags go)']);
  for (const x of ((p && p.source_files) || []).filter(x => !x.ok)) missing.push(['varies', `${x.file} in the code's repository (at ${x.sha.slice(0, 10)})`]);
  if (n.profile.tool && !n.script.includes('{profile}')) missing.push(['script', '{profile} in the job script (where the profiler goes)']);
  if (n.profile.tool === 'custom' && !(n.profile.command || '').trim()) missing.push(['script', 'the profiler\'s command']);
  jobsOf(n).forEach((j, i) => {
    const w = `job script ${i + 2}`;
    if (!(j.machines || []).length) missing.push(['script', `the machines of ${w}`]);
    if (!(j.script || '').trim()) missing.push(['script', w]);
    if (j.profile.tool && !(j.script || '').includes('{profile}')) missing.push(['script', `{profile} in ${w} (where the profiler goes)`]);
    if (j.profile.tool === 'custom' && !(j.profile.command || '').trim()) missing.push(['script', `the profiler's command of ${w}`]);
  });
  for (const [k, P] of Object.entries(app.runProf)) if (P.out && P.out.results && P.out.results.some(r => !r.ok)) missing.push(['script', `${P.out.tool} on ${P.out.results.filter(r => !r.ok).map(r => r.target).join(', ')}`]);
  const probs = p ? [...(p.error ? [p.error] : []), ...(p.problems || [])] : [];
  const status = missing.length ? `<div class="banner err">Still missing: ${missing.map(([t, w]) => `<a data-sftab="${t}">${esc(w)}</a>`).join(', ')}</div>`
    : probs.length ? `<div class="banner err">${itemsHtml(probs, probHtml, 6)}</div>`
    : p && p.script ? `<div class="banner info">✓ It gives runs: see <a data-sftab="preview">Preview and test</a>${app.runTest ? ` · Slurm test: ${esc(app.runTest.ok ? 'accepted' : app.runTest.ok === false ? 'refused' : app.runTest.text)}` : ' (and test one with Slurm there)'}.</div>`
    : `<p class="meta${runPrevBusy ? ' pulse' : ''}">${runPrevBusy ? 'working out…' : ''}</p>`;
  const warns = !missing.length && p && (p.warnings || []).length ? `<div class="banner warn" style="margin-top:6px">${itemsHtml(p.warnings, errHtml)}</div>` : '';
  const res = p && p.res ? `${p.res.nodes} node${p.res.nodes !== 1 ? 's' : ''}, ${p.res.ntasks} task${p.res.ntasks !== 1 ? 's' : ''}${p.res.time ? ', at most ' + esc(p.res.time) : ''}${p.node_hours != null ? ` (≤ ${fmtH(p.node_hours)} node-hours)` : ''} <span class="meta">for ${esc(p.pick.slug)} on ${esc(p.pick.target)}</span>` : '<span class="meta">see the preview</span>';
  const sb = n.script.split('\n').filter(l => /^#SBATCH\s/.test(l)).map(l => l.replace(/^#SBATCH\s+/, ''));
  const study = `<table class="kv">
    ${row('name', 'where', n.title.trim() ? esc(n.title.trim()) + (n.name ? ` <span class="meta">(id <code>${esc(n.name)}</code>)</span>` : '') : n.name ? `<code>${esc(n.name)}</code>` : none)}
    ${n.description ? row('description', 'where', mdBlock(n.description)) : ''}
    ${app.runNew ? row('in', 'where', `<code>${esc(((runMeta.locations || []).find(l => l.pattern === app.runLoc) || {}).dir || '')}/</code><i>the next number</i>, given when it is created`) : ''}
    ${row('program', 'where', n.code ? `<code>${esc(n.code)}</code>, variant${n.variants.length !== 1 ? 's' : ''} ${list(n.variants)} · ${n.commit === 'follow' ? 'follows the code' : 'commit pinned when first submitted'}` : none)}
    ${row('machines', 'where', list(n.targets))}
    ${row('scaling', 'varies', esc(scalingText(n.scaling)))}
    ${row('other values', 'varies', n.axes.length ? n.axes.map(a => `<code>${esc(axisText(a))}</code>`).join('<br>') : none)}
    ${row('used as', 'varies', n.uses.length ? n.uses.map(u => `<code>${esc(useText(u))}</code>${USE_KIND[u.as] && USE_KIND[u.as][1] === 'build' ? ' <span class="pill build">a build per value</span>' : ''}`).join('<br>') : '<span class="meta">only as placeholders</span>')}
    ${row('runs', 'varies', pointCount(f) + (p && p.runs ? (b => b ? ` · ${b} build${b > 1 ? 's' : ''} for its compile-time values` : '')(new Set(p.runs.filter(r => r.instance && r.instance.includes('+')).map(r => r.target + ' ' + r.instance)).size) : ''))}
    ${row('builds', 'build', (o => !o || o.error || !o.builds ? '<span class="meta">see <a data-sftab="build">Build</a></span>' : (bs => `${bs.filter(b => b.state === 'up to date').length} of ${bs.length} built` + [['running', 'building'], ['queued', 'queued'], ['stale', 'stale'], ['failed', 'failed']].map(([s, l]) => (k => k ? `, ${k} ${l}` : '')(bs.filter(b => b.state === s).length)).join('') + (app.runBuilds.sent !== JSON.stringify(f) ? ' <span class="meta">(before your last changes)</span>' : ''))(o.builds))(app.runBuilds.out))}
    ${row(jobsOf(n).length ? `job script 1` : 'job script', 'script', `${jobsOf(n).length ? `for ${jobMachines(n, 0).map(m => `<code>${esc(m)}</code>`).join(', ') || '<span class="meta">no machine</span>'}: ` : ''}${sb.length ? sb.map(x => `<code>${esc(x)}</code>`).join(' ') : '<span class="meta">no #SBATCH lines</span>'}<div>${res}</div>`)}
    ${n.profile.tool ? row(jobsOf(n).length ? 'profiling 1' : 'profiling', 'script', `<code>${esc(profText(n.profile))}</code>${profOf(0).out && profOf(0).out.results ? ' · ' + profOf(0).out.results.map(r => `${r.ok ? '✓' : '✗'} ${esc(r.target)}`).join(', ') : ' <span class="meta">(not checked on the machines yet)</span>'}`) : ''}
    ${jobsOf(n).map((j, i) => row(`job script ${i + 2}`, 'script', `for ${(j.machines || []).map(m => `<code>${esc(m)}</code>`).join(', ') || '<span class="meta">no machine</span>'}: ${(j.script || '').split('\n').filter(l => /^#SBATCH\s/.test(l)).map(l => `<code>${esc(l.replace(/^#SBATCH\s+/, ''))}</code>`).join(' ') || '<span class="meta">no #SBATCH lines</span>'}${j.tasks ? ` · tasks <code>${esc(j.tasks)}</code>` : ''}${j.profile.tool ? ` · profiled: <code>${esc(profText(j.profile))}</code>` : ''}`)).join('')}
    ${row('input files', 'files', n.files.length ? n.files.map(x => `<code>${esc(x.name)}</code>${x.fill ? '' : ' <span class="meta">(as it is)</span>'}`).join(' ') : none)}
    ${row('output files', 'outputs', `<code>stdout</code> <code>stderr</code> ${n.outputs.map(o => `<code>${esc(o.name === o.path ? o.path : o.name + ': ' + o.path)}</code>`).join(' ')} <span class="meta">(copied back)</span>`)}
    ${row('patch', 'patch', (n.patches || []).length ? `${n.patches.length} file${n.patches.length > 1 ? 's' : ''} of the code edited: ${n.patches.map(p => `<code>${esc(p.file)}</code>`).join(', ')}` : '<span class="meta">none: the code as it is</span>')}
    ${row('results', 'outputs', `in <code>${esc(n.results || 'results')}/</code>: <code>results.csv</code>${(kept => kept.length ? ` and <code>files/</code>: ${kept.map(x => `<code>${esc(x)}</code>`).join(', ')}` : '')([...['stdout', 'stderr'].filter(k => n.keep_std[k]), ...n.outputs.filter(o => o.keep).map(o => o.name)])}<br><span class="meta">${n.extract.length ? `values taken: ${n.extract.map(e => esc(e.name)).join(', ')}` : 'no values taken yet'} (the study's Post-process tab)</span>`)}
    ${n.launcher || n.array_limit || n.hooks ? row('advanced', 'where', [n.launcher && `launcher ${esc(n.launcher)}`, n.array_limit && `at most ${esc(n.array_limit)} at a time`, n.hooks && 'hooks'].filter(Boolean).join(' · ')) : ''}
  </table>`;
  const ch = formChanges(f);
  const changes = app.runNew ? '<p class="meta">A new study: nothing is saved yet. <b>Create</b> writes it (its study.toml, job script and files); nothing is submitted.</p>'
    : ch.length ? `<table class="kv">${ch.map(changeHtml).join('')}</table>${app.runFormInfo.has_runs ? '<p class="meta">It has runs already: those stay as they ran; the changes apply to what is submitted from now on.</p>' : ''}`
    : '<p class="meta">None: the form is as it was saved.</p>';
  const unused = unusedValues(f);
  const warn = unused.length ? `<div class="banner warn">Not used anywhere: ${unused.map(x => `<a data-sftab="varies" title="${esc(x.what)}">${x.names.map(m => `{${esc(m)}}`).join(' or ')}</a>`).join(', ')}.
Each value should change something in the runs, else they differ only in their names. Use it in <a data-sftab="varies">What varies</a> (how it gets into the runs), or write it in the <a data-sftab="script">job script</a>, an <a data-sftab="files">input file</a> or a build parameter.</div>` : '';
  const notInUse = (f.uses || []).map(u => [u, useNames(u).filter(Boolean).filter(n => !useRefs(u).includes(n))]).filter(([, m]) => m.length);
  const warn3 = notInUse.length ? `<div class="banner warn">Chosen in a use, but not used by it: ${notInUse.map(([u, m]) => `${m.map(n => `<code>${esc(n)}</code>`).join(', ')} in <a data-sftab="varies"><code>${esc(useText(u))}</code></a>`).join('; ')}.
Write it in the use's text (<code>{NAME}</code>, <code>{NAME[0]}</code> …, <code>{}</code> for the first), or leave it out of the use.</div>` : '';
  const lonely = inputFilePlaces(f).filter(x => !x.places.length);
  const warn4 = lonely.length ? `<div class="banner warn">Input file${lonely.length > 1 ? 's' : ''} never named: ${lonely.map(x => `<a data-sftab="files"><code>${esc(x.name)}</code></a>`).join(', ')}.
${lonely.length > 1 ? 'They are' : 'It is'} written into each run's directory, but the <a data-sftab="script">job script</a> does not name ${lonely.length > 1 ? 'them' : 'it'}: give ${lonely.length > 1 ? 'them' : 'it'} to the program (<code>{launcher} {prefix}/bin/app ${esc(lonely[0].name)}</code>). Fine if the program opens ${lonely.length > 1 ? 'them by their fixed names' : 'it by its fixed name'}; else remove ${lonely.length > 1 ? 'them' : 'it'}.</div>` : '';
  const ms = (p && p.machines) || [], wide = (f.targets || []).length > 1 || ms.length > 1 ? onScriptWide(f) : [];
  const warn5 = wide.length ? `<div class="banner warn">The job script sets ${wide.map(o => `<code>${esc(o)}</code>`).join(', ')} for every machine (${ms.map(m => `<code>${esc(m.target)}</code>`).join(', ') || 'all of them'}), over their own settings.
If it differs between them, take it out of the <a data-sftab="script">job script</a> and set it per machine: Configuration → Runs (the machine's or its environment's), or a machine var (<code>#SBATCH --account={account}</code>).</div>` : '';
  const forced = ms.filter(m => m.launcher !== m.own);
  const warn6 = forced.length ? `<div class="banner warn">The study runs ${forced.map(m => `<code>${esc(m.target)}</code>`).join(', ')} with ${forced[0].launcher === 'slurm' ? 'Slurm' : 'no scheduler'} (<a data-sftab="where">Where → Advanced → scheduler</a>), but ${forced.length > 1 ? 'they are' : 'it is'} configured for ${forced.map(m => m.own === 'slurm' ? 'Slurm' : 'no scheduler').filter((x, i, a) => a.indexOf(x) === i).join(' / ')}.
${forced.some(m => m.launcher === 'slurm') ? 'Without Slurm there, the runs cannot be submitted. ' : ''}Leave the scheduler “as configured for each machine” to run each machine its own way.</div>` : '';
  const partly = partlyUsedValues(f);
  const warn2 = partly.length ? `<div class="banner warn">Only partly used: ${partly.map(x => `<a data-sftab="varies"><code>{${esc(x.name)}}</code></a> has ${x.parts} parts, only ${x.used.map(i => `<code>{${esc(x.name)}[${i}]}</code>`).join(', ')} ${x.used.length > 1 ? 'are' : 'is'} used (not ${[...Array(x.parts).keys()].filter(i => !x.used.includes(i)).map(i => `[${i}]`).join(', ')})`).join('; ')}.
Runs whose values differ only in the other parts would be the same. Use the other parts too (parts count from 0), or the whole value.</div>` : '';
  return `${status}${warns}${warn3}${warn}${warn2}${warn4}${warn5}${warn6}<div class="subhead">The study</div>${study}<div class="subhead">Where each value is used</div>${valuePlacesHtml(f)}${inputFilePlaces(f).length ? `<div class="subhead">Where each input file is named</div><table class="kv vplaces">${inputFilePlaces(f).map(x => `<tr><th><code>${esc(x.name)}</code></th><td>${x.places.length ? x.places.map(y => `<div><a data-sftab="${y.tab}" title="Go to it">${esc(y.label)}</a>${y.line ? `: <code>${esc(y.line.length > 140 ? y.line.slice(0, 140) + '…' : y.line)}</code>` : ''}</div>`).join('') : '<span class="warnt">never named</span>'}</td></tr>`).join('')}</table>` : ''}<div class="subhead">Changes${ch.length ? ` (${ch.length})` : ''}</div>${changes}`;
}
// a branch or tag added to the values of a value (a use "branch of the code")
export function addRefValue(name, r) {
  app.runForm = readStudyForm(); app.runFormDirty = true;
  const ax = (app.runForm.axes || []).find(a => a.name.trim() === name);
  if (!ax) app.runForm.axes = [...(app.runForm.axes || []), {name, values: r, zip: ''}];
  else if (!axisValues(ax).map(x => x.trim()).includes(r)) ax.values = ax.values.trim() ? ax.values.replace(/[,\s]*$/, '') + ', ' + r : r;
  renderRunInnerKeep();
  setTimeout(() => { const i = $('#sf-ref-' + name.replace(/\W/g, '_')); if (i) i.focus(); }, 0);
  return schedulePreview(100);
}
// --- only some targets of the code built (build_target): its build target command, {build_target} the targets
// "List of targets to build": a field (a combo of the targets found) per code of the study
function buildTargetHtml(f) {
  const fc = formCodes(f), multi = fc.length > 1;
  const field = (code, i) => {
    const val = multi ? (f.build_targets || {})[code] || '' : f.build_target || '';
    const c = (runMeta.codes || {})[code] || {}, tf = c.targets_found || {}, seen = new Set(), opts = [];
    for (const [list, label] of [[c.build_targets, 'its configuration'], [tf.listed, 'build directory'], [tf.make, 'Makefile'], [tf.cmake, 'CMake files']])
      for (const x of list || []) if (!seen.has(x)) { seen.add(x); opts.push([x, label]); }
    const warn = val.trim() && !c.build_target ? `<div class="banner warn" style="margin-top:6px">${esc(code)} has no <i>build target</i> command (Configuration → ${esc(code)} → build target, with <code>{build_target}</code>, e.g. <code>make -j {jobs} {build_target}</code>): its builds would fail. Add it there, or build everything (empty).</div>` : '';
    const label = multi ? `List of targets to build<div class="meta mono">${esc(code)}</div>` : 'List of targets to build';
    return sfld(label, 'build_target', val, {
      html: comboHtml(`sf-build-target-${i}`, val, opts, (c.targets || []).length ? `the code's: ${c.targets.join(' ')} (empty), or pick or type targets` : c.build_target ? 'everything (empty), or pick or type targets' : 'everything (the code has no build target command)', true,
                      {attrs: multi ? `data-btcode="${esc(code)}"` : 'data-s="build_target"', full: true}) + warn,
      hint: `${multi ? `the targets the runs of ${esc(code)} need` : 'the targets of the code the runs need'}, e.g. the one program they run: much faster than building everything. Empty: as the code builds (everything, or its own build only these targets). They replace the code's; such a build has no install step unless the code has an install target. ${opts.length ? `${opts.length} targets of ${esc(code)} to pick from (▾, or type to search; several separated by spaces).` : c.build_target ? `Configuration → ${esc(code)} → targets, or its <i>list targets</i> command, gives targets to pick from.` : ''}${i === fc.length - 1 ? ` A build of some targets is a build of its own (its install: the code's <i>install target</i>, else its install).` : ''}`});
  };
  return `<div class="fields">${fc.map(field).join('')}</div>`;
}
// --- the study's run settings on one machine ([on."M"], [on."M%E"]): over the configuration's and the job script's
const ON_SCRIPT_WIDE = ['--account', '-A', '--partition', '-p', '--qos', '-q', '--constraint', '-C', '--reservation', '--clusters', '-M'];
// the job script's #SBATCH options that every machine gets (an account, a partition …): fine with one machine
function onScriptWide(f) {
  const head = String(f.script || '').split('\n').filter(l => /^#SBATCH\s/.test(l)).join(' ');
  return ON_SCRIPT_WIDE.filter(o => new RegExp(`(^|\\s)${o.replace(/[-]/g, '\\-')}(=|\\s|$)`).test(head.replace(/#SBATCH/g, ' ')));
}
// --- profiling of the runs ([profile]): a tool in {profile}, checked on the machines -----------------------------
export const PROFILERS = {
  nsys: ['NVIDIA Nsight Systems (nsys): a timeline of CUDA, MPI, NVTX and the OS', 'nsys profile --trace=cuda,nvtx,mpi,osrt --output=profile.%p --force-overwrite=true', 'module load nsight-systems', '*.nsys-rep'],
  ncu: ['NVIDIA Nsight Compute (ncu): each kernel in detail (much slower)', 'ncu --set full --export profile.%p --force-overwrite', 'module load nsight-compute', '*.ncu-rep'],
  rocprofv3: ['AMD ROCprofiler (rocprofv3): a trace of HIP, the kernels, copies and markers, with a summary (ROCm 6.2 and later)', 'rocprofv3 --runtime-trace --stats --output-format csv pftrace -d rocprof/%h.%p --', 'module load rocm', 'rocprof/'],
  'rocprof-sys': ['AMD ROCm Systems Profiler (rocprof-sys, was Omnitrace): a timeline of CPU and GPU, MPI, by sampling', 'rocprof-sys-sample -o rocprof-sys --', 'module load rocm', 'rocprof-sys/'],
  'rocprof-compute': ['AMD ROCm Compute Profiler (rocprof-compute, was Omniperf): each kernel in detail (runs the program several times)', 'rocprof-compute profile -n profile --', 'module load rocm', 'workloads/'],
  custom: ['another tool (perf, VTune, the older rocprof, …)', '', 'module load perf', '']};
// what opens a profiler's reports on your computer, and its tips (Profiling → How profiling works)
const PROF_OPEN = {nsys: 'Nsight Systems', ncu: 'Nsight Compute', rocprofv3: 'Perfetto (<code>ui.perfetto.dev</code>: the <code>.pftrace</code> files) or a spreadsheet (the <code>.csv</code> summaries)',
  'rocprof-sys': 'Perfetto (<code>ui.perfetto.dev</code>: the <code>.proto</code> files)', 'rocprof-compute': '<code>rocprof-compute analyze -p workloads/profile/…</code> (text, or its GUI with <code>--gui</code>)'};
const profCommand = pr => ((pr && pr.command) || '').trim() || (PROFILERS[(pr || {}).tool] || [])[1] || '';
export function profIsHtml(pr) {
  const c = profCommand(pr);
  return c ? `<code>{profile}</code> in the job script is, in ${(pr.runs || 'first') === 'all' ? 'every run' : 'repeat 1 (empty in the other repeats)'}:<pre class="mono profis">${esc(c)}</pre>`
    : '<code>{profile}</code>: the command above, once there is one';
}
const profOf = k => app.runProf[k] || (app.runProf[k] = {busy: false, out: null});
const jobsOf = f => (f && f.jobs) || [];
const jobMachines = (f, k) => k ? (jobsOf(f)[k - 1] || {}).machines || [] : (f.targets || []).filter(t => !jobsOf(f).some(j => (j.machines || []).includes(t)));
const jobProfiles = f => [f.profile || {}, ...jobsOf(f).map(j => j.profile || {})];
function jobPickHtml(f, k) {  // (the machines of job script k: ticking one takes it from the job script that has it)
  const own = jobMachines(f, k), owner = t => { const i = jobsOf(f).findIndex(j => (j.machines || []).includes(t)); return i + 1; };
  return `<details class="jpick" data-job="${k}" ${app.jobPickOpen === k ? 'open' : ''}><summary>for ${own.length ? own.map(t => `<b>${esc(t)}</b>`).join(', ') : `<span class="meta">${k ? 'no machine yet: choose' : 'no machine: each has a job script of its own below'}</span>`}</summary><div class="jpick-list notform">${(f.targets || []).map(t => {
    const mine = own.includes(t), o = owner(t);
    return `<label><input type="checkbox" data-jm="${esc(t)}" data-job="${k}" ${mine ? 'checked' : ''} ${!k && mine ? 'disabled title="Tick it in another job script to give it one of its own"' : ''}> ${esc(t)}${!mine ? ` <span class="meta">(now job script ${o + 1})</span>` : ''}</label>`; }).join('')}</div></details>`;
}
const jobIsOpen = (f, k) => !jobsOf(f).length || !!app.jobOpen[k];
const jobCaret = (f, k) => `<a class="jcaret" data-jtoggle="${k}" title="Open or close job script ${k + 1}">${jobIsOpen(f, k) ? '▾' : '▸'}</a>`;
export function jobToggle(k, open) {  // (without drawing the form anew: its fields stay as they are)
  const b = $(`#study-form [data-jbody="${k}"]`); if (!b) return;
  open = open ?? b.hidden; app.jobOpen[k] = open; b.hidden = !open;
  const c = $(`#study-form a.jcaret[data-jtoggle="${k}"]`); if (c) c.textContent = open ? '▾' : '▸';
}
function jobCardsHtml(f) {  // (the job scripts of some machines: [[job]], each its script, tasks and profiling)
  const cards = jobsOf(f).map((j, i) => { const k = i + 1;
    return `<div class="jcard" data-jcard="${k}"><div class="row jhead">${jobCaret(f, k)}<b class="jtitle" data-jtoggle="${k}">Job script ${k + 1}</b>${jobPickHtml(f, k)}<button class="small" data-jdel="${k}" style="margin-left:auto" title="Its machines take job script 1 again">✕ Remove</button></div>
      <div class="jbody" data-jbody="${k}" ${jobIsOpen(f, k) ? '' : 'hidden'}><textarea data-j="script" data-lang="sh" class="mono" rows="${Math.max(8, Math.min(30, (j.script || '').split('\n').length + 2))}" spellcheck="false">${esc(j.script || '')}</textarea>
      <div class="fields" style="margin-top:8px"><label>tasks per run</label><div><input type="text" data-j="tasks" class="mono" value="${esc(j.tasks || '')}" spellcheck="false" placeholder="${esc(tasksHint(f))}"><div class="hint">as in job script 1, for these machines</div></div></div>
      ${profileHtml(f, k)}</div></div>`; }).join('');
  return cards;
}
function jobAddHtml(f) {  // (another job script, for machines chosen: at the top of the tab, beside Example)
  return (f.targets || []).length > 1 ? `<button class="small" data-jadd title="Another job script, for machines you choose (e.g. one that needs other #SBATCH options, modules or a profiler): they then no longer use job script 1">+ Job script for other machines</button>` : '';
}
let runShared = {busy: false, out: null, study: null};  // (the study's shared directories on its machines: Repeats)
function sharedHtml() {
  const o = runShared.study === app.runSel ? runShared.out : null;
  if (!o) return '';
  if (o.error) return `<div class="banner err" style="margin:6px 0 0">${esc(o.error)}</div>`;
  const kb = k => fmtBytes(k * 1024);
  return o.machines.map(m => `<div style="margin-top:6px"><b>${esc(m.machine)}</b> <span class="meta mono">${esc(m.dir || '')}</span>
    ${m.error ? `<div class="bad">${esc(m.error)}</div>` : !m.dirs.length ? '<div class="meta">none yet</div>'
      : `<div class="mono" style="font-size:12.5px">${m.dirs.map(d => `<label style="display:block;padding-left:${(d.depth - 1) * 18}px"><input type="checkbox" data-shsel="${esc(m.machine)}" value="${esc(d.path)}"> ${esc(d.path.split('/').pop())} <span class="meta">${kb(d.kb)}</span></label>`).join('')}</div>
      <button class="small" data-shdel="${esc(m.machine)}" title="Delete the directories ticked on ${esc(m.machine)} (a directory with all in it)">Delete ticked</button>`}</div>`).join('');
}
export async function sharedLoad(del) {
  runShared = {busy: true, out: runShared.study === app.runSel ? runShared.out : null, study: app.runSel};
  const b = $('[data-shlist]'); if (b) b.classList.add('busy');
  try { runShared.out = await api(`/api/study/${encodeURIComponent(app.runSel)}/shared`, del ? {delete: del} : {}); }
  catch (e) { runShared.out = {...(runShared.out || {machines: []}), error: e.message}; }
  runShared.busy = false;
  const b2 = $('[data-shlist]'); if (b2) b2.classList.remove('busy');
  const o = $('#sf-shared'); if (o) o.innerHTML = sharedHtml();
}
function profileHtml(f, k = 0) {  // (of job script k: 0 the first, k the k-th of [[job]]; its fields data-j in its card)
  const jb = k ? jobsOf(f)[k - 1] || {} : f, P = profOf(k);
  const pr = jb.profile || {}, tool = PROFILERS[pr.tool] ? pr.tool : '', T = PROFILERS[tool];
  const missing = tool && !(jb.script || '').includes('{profile}');
  const sel = `<select data-s="profile.tool"><option value="">none</option>${Object.entries(PROFILERS).map(([k, [l]]) => `<option value="${k}" ${k === tool ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
  const html = `<div class="subhead">Profiling${jobsOf(f).length ? ` of job script ${k + 1}` : ''} <span class="help">optional: runs with a profiler such as NVIDIA Nsight or AMD ROCprofiler, its reports copied back with the outputs</span></div>
    <div class="fields">${sfld('profiler', '', '', {html: sel})}
    ${tool ? `${sfld('command', 'profile.command', pr.command || '', {mono: true, ph: T[1] || 'perf record -o perf.data --', hint: `the tool and its options, put where <code>{profile}</code> is: between the launcher and the program (ending in <code>--</code> if the tool needs it)${T[1] ? '; choosing the profiler fills in its usual one' : ''}. A report per MPI rank, with any launcher: ${tool === 'custom' ? 'a name per process, as the tool has it' : ['rocprof-sys', 'rocprof-compute'].includes(tool) ? 'the tool names them per rank itself' : '<code>%p</code> (the process\'s id) in its name'}`})}
      ${sfld('', '', '', {html: `<div class="notform meta" id="sf-profis${k || ''}">${profIsHtml(pr)}</div>`})}
      ${sfld('setup', 'profile.setup', pr.setup || '', {area: true, mono: true, rows: 2, lang: 'sh', ph: T[2], hint: 'shell lines before a profiled run, to make the tool available (a module), after the run settings'})}
      ${sfld('which runs', '', '', {html: sselect('profile.runs', pr.runs || 'first', [['first', 'only repeat 1 (the other repeats give clean times: use 2 or more)'], ['all', 'every run']])})}
      ${sfld('on the machines', '', '', {html: `<div class="notform"><button data-sprof="${k}" class="${P.busy ? 'busy' : ''}" ${P.busy ? 'disabled' : ''}>Check on the machines</button><div id="sf-profcheck${k || ''}" class="profcheck">${profCheckHtml(k)}</div></div>`,
        hint: 'whether the tool is there: on a login node of each machine, in the environment a profiled run of the study has there before its launch (the build\'s env.sh, the run settings of machine, environment, codes and study, the setup above), in its uenv (<code>#SBATCH --uenv</code>) if it runs in one'})}` : ''}
    </div>
    ${missing ? `<div class="banner err" style="margin-top:6px">The job script has no <code>{profile}</code>: put it between the launcher and the program. <button class="small" data-sprofput="${k}">Put it in</button></div>` : ''}
    ${tool ? `<details style="margin-top:8px"><summary class="meta">How profiling works, and tips for ${esc(tool === 'custom' ? 'other tools' : tool)}</summary><div class="help"><ul>
      <li><code>{profile}</code> is the command in a profiled run and empty in the others. Put it between the launcher and the program: <code>{launcher} {profile} {prefix}/bin/app {args}</code>, so that every MPI rank runs under the profiler.</li>
      ${tool.startsWith('roc') ? '' : `<li>A report per MPI rank: <code>%p</code> in its name, the process's id, which works with any launcher (<code>srun</code>, <code>mpirun</code>, none). <code>%q{SLURM_PROCID}</code> (the rank) only with <code>srun</code>: <code>mpirun</code> does not set it (Open MPI's own: <code>%q{OMPI_COMM_WORLD_RANK}</code>).</li>`}
      <li>Profiling slows a run down: by default only repeat 1 is profiled, and the results table has a column <code>profiled</code> to leave those runs out of the timings.</li>
      ${T[3] ? `<li>The reports (<code>${T[3]}</code>) are copied back with the run's outputs, into the study's <code>runs/MACHINE/POINT/rN/</code>: open them with ${PROF_OPEN[tool] || 'the tool'} on your computer.</li>` : '<li>Its reports: add them as <a data-sftab="outputs">output files</a> to have them in the study\'s directory.</li>'}
      ${tool === 'nsys' ? '<li>Long runs: limit it, e.g. <code>--duration=60</code>, or <code>--capture-range=cudaProfilerApi</code> with cudaProfilerStart/Stop in the code; <code>--trace=cuda,nvtx</code> alone keeps reports small.</li>' : ''}
      ${tool === 'ncu' ? '<li>Nsight Compute replays each kernel many times: choose a few, e.g. <code>--kernel-name regex:solve --launch-skip 10 --launch-count 3</code>, and profile a small run (one rank).</li>' : ''}
      ${tool === 'rocprofv3' ? '<li>The command ends in <code>--</code> (the program follows). <code>-d rocprof/%h.%p</code>: a directory per host and process, so each MPI rank its own. Less: <code>--kernel-trace --stats</code> alone; more: <code>--sys-trace</code> (HSA too). Before ROCm 6.2: the older <code>rocprof</code> (another tool).</li>' : ''}
      ${tool === 'rocprof-sys' ? '<li>The command ends in <code>--</code>. With MPI the sampler (<code>rocprof-sys-sample</code>) is the one to use: instrumenting at run time (<code>rocprof-sys-instrument</code>) can conflict with how MPI starts the ranks. Its settings: <code>ROCPROFSYS_*</code> variables in <i>setup</i> (e.g. <code>export ROCPROFSYS_USE_PID=ON</code> for a file per process).</li>' : ''}
      ${tool === 'rocprof-compute' ? '<li>It runs the program once per group of counters (many times): profile a short run, and a few kernels (<code>-k NAME</code>). With MPI each rank its own directory under <code>workloads/profile/</code>.</li>' : ''}
      ${tool === 'custom' ? '<li>Examples: <code>perf record -o perf.data --</code>, <code>vtune -collect hotspots -r vtune --</code>, the older ROCm <code>rocprof --hip-trace -d rocprof</code>. A report per rank: a name per process, as the tool has it.</li>' : ''}
      <li>The tool has to be on the compute nodes: load it in <i>setup</i> (e.g. <code>${esc(T[2])}</code>; ${tool.startsWith('roc') ? 'it comes with ROCm: <code>module load rocm</code>, or the machine\'s own module' : 'on some machines it comes with <code>cudatoolkit</code> or the NVIDIA HPC SDK'}). <b>Check on the machines</b> looks for it on a login node, in the environment a profiled run has (in its uenv, if it runs in one).</li></ul></div></details>` : ''}`;
  return k ? html.replace(/ data-s="/g, ' data-j="') : html;
}
const profWarnHtml = () => app.runPrev && (app.runPrev.warnings || []).length ? `<div class="banner warn" style="margin-top:6px">${itemsHtml(app.runPrev.warnings, errHtml)}</div>` : '';
function profCheckHtml(k = 0) {
  const o = profOf(k).out;
  if (!o) return '';
  if (o.error) return `<div class="banner err" style="margin:6px 0 0">${esc(o.error)}</div>`;
  return `<div style="margin-top:6px">${o.results.map(r => `<div>${r.ok ? '<span class="good">✓</span>' : '<span class="bad">✗</span>'} <b>${esc(r.target)}</b>: ${r.ok ? `<code>${esc(r.path)}</code> <span class="meta">${esc(r.version)}</span>`
    : `<span class="bad">no ${esc(o.tool)} there</span> <span class="meta">— load it in setup (a module), or ask the machine's admins${r.text ? ': ' + esc(r.text) : ''}</span>`}${r.uenv ? ` <span class="meta" title="it looked inside the uenv the runs have (#SBATCH --uenv, --view)">(in <code>${esc(r.uenv)}</code>)</span>` : ''}</div>`).join('')}</div>`;
}
export async function profCheck(k = 0) {  // (the profiler of job script k, on its machines)
  app.runForm = readStudyForm();
  const P = app.runProf[k] = {busy: true, out: null};
  const b = $(`[data-sprof="${k}"]`); if (b) { b.disabled = true; b.classList.add('busy'); }
  try { P.out = await api('/api/studies/profile-check', {name: app.runNew ? null : app.runSel, location: app.runLoc, form: app.runForm, job: k}); } catch (e) { P.out = {error: e.message}; }
  P.busy = false;
  const b2 = $(`[data-sprof="${k}"]`); if (b2) { b2.disabled = false; b2.classList.remove('busy'); }
  const o = $(`#sf-profcheck${k || ''}`); if (o) o.innerHTML = profCheckHtml(k);
}
function tryHtml() {
  const o = runTry.out;
  if (!o) return '';
  if (o.error) return `<div class="banner err" style="margin:6px 0 0">${esc(o.error)}</div>`;
  const vals = Object.entries(o.values || {});
  return `${vals.length ? `<table class="kv" style="margin-top:6px">${vals.map(([k, v]) => `<tr><th>${esc(k)}</th><td class="mono">${esc(JSON.stringify(v))}</td></tr>`).join('')}</table>` : ''}
    ${(o.problems || []).length ? `<div class="banner err" style="margin:6px 0 0">${itemsHtml(o.problems)}</div>` : vals.length ? '' : '<p class="meta">Nothing found.</p>'}
    ${runTry.src && o.files ? `<div class="meta">its files: ${o.files.map(x => `<code>${esc(x)}</code>`).join(' ')}</div>` : ''}`;
}
export async function tryExtract() {
  app.runForm = readStudyForm();
  runTry.busy = true; runTry.out = null;
  const b = $('[data-stry]'); if (b) { b.disabled = true; b.classList.add('busy'); }
  const body = {name: app.runNew ? null : app.runSel, form: app.runForm, ...(runTry.src ? {run: +runTry.src} : {sample: {file: runTry.file || 'stdout', text: runTry.text}})};
  try { runTry.out = await api('/api/studies/extract', body); } catch (e) { runTry.out = {error: e.message}; }
  runTry.busy = false;
  if (b && document.body.contains(b)) { b.disabled = false; b.classList.remove('busy'); }
  const o = $('#sf-tryout'); if (o) o.innerHTML = tryHtml();
}
function pointsHtml() {
  const p = app.runPrev;
  if (!p || !p.runs || !p.runs.length) return '';
  const seen = new Set(), pts = p.runs.filter(r => !seen.has(r.slug) && seen.add(r.slug));
  const keys = [...new Set(pts.flatMap(r => Object.keys(r.values || {})))];
  const shown = pts.slice(0, 12);
  const insts = new Set(p.runs.filter(r => r.instance && r.instance.includes('+')).map(r => r.target + ' ' + r.instance));
  const builds = insts.size ? `<div class="meta">→ ${insts.size} build${insts.size > 1 ? 's' : ''} (one per combination of the values used at compile time, per machine and variant)</div>` : '';
  return `${builds}<table class="runs ptable"><tr>${keys.map(k => `<th class="mono">{${esc(k)}}</th>`).join('')}<th></th></tr>${shown.map(r =>
    `<tr>${keys.map(k => `<td class="mono">${esc(r.values[k] === undefined ? '' : valText(r.values[k]))}</td>`).join('')}<td>${r.problem ? `<span class="bad" title="${esc(r.problem)}">${esc(r.problem)}</span>` : ''}</td></tr>`).join('')}</table>
    ${pts.length > shown.length ? `<div class="meta">… and ${pts.length - shown.length} more points</div>` : ''}`;
}
// ({launcher} on each machine of the study: it is the machine's)
function phEach(name) {
  const ms = (app.runPrev && app.runPrev.machines) || [];
  if (name !== 'launcher' || ms.length < 2) return '';
  return ms.map(m => `<div class="phc part" title="{launcher} on ${esc(m.target)} (${m.launcher === 'slurm' ? 'Slurm' : 'no scheduler'})${m.launch_error ? ': ' + esc(m.launch_error) : ''}"><span class="meta mono">${m.code ? esc(m.code) + ' @ ' : ''}${esc(m.target)}</span><span class="mono">${m.launch === undefined ? '–' : esc(m.launch) || '<i class="meta">empty</i>'}</span></div>`).join('');
}
function placeholdersHtml(f = app.runForm) {
  const p = app.runPrev, cat = phCatalog(f), has = !!(p && p.placeholders && p.placeholders.length);
  const head = `<h4>Placeholders</h4><div class="help"><code>{NAME}</code> is replaced by the run's value in the job script and the files. Click one to write it where the cursor is; the number is the tab that defines it.
    <ul><li><code>{NAME[0]}</code>, <code>{NAME[1]}</code>, …: the parts of a value like <code>2x3x4</code>, counted from 0 (<code>{nodes_grid[0]}</code> is 2, <code>{nodes_grid[2]}</code> is 4); listed under each such value below. In a script on the source, the whole value is <code>$VALUE</code>: <code>IFS=x read PX PY PZ &lt;&lt;&lt; "$VALUE"</code></li><li><code>{nodes_grid[0] * node_ranks[0]}</code>, <code>{size[3] / nodes_grid[3]}</code>, <code>{max(nodes, 2)}</code>: arithmetic of values and their parts (<code>+ - * / // % **</code>, <code>( )</code>, prod, sum, min, max, round …), worked out for each run; grids part by part (<code>{nodes_grid * node_ranks}</code>: <code>1x1x2x2 * 1x2x2x2</code> = <code>1x2x4x4</code>). To name one: a computed value (What varies)</li><li><code>{sbatch:cpus_per_task}</code>: an sbatch option the configuration sets (of the machine, its environment or the code: under Machine), also in arithmetic: <code>{min(ntasks, sbatch:ntasks_per_node)}</code></li><li><code>{{NAME}}</code>: writes <code>{NAME}</code> itself</li><li><code>\${VAR}</code>: the shell's, left alone</li></ul>
    ${has ? `Values: of ${esc(p.pick.slug)} on ${esc(p.pick.target)}.` : runPrevBusy ? '<span class="pulse">working out the values…</span>' : 'Values: once the form gives a run (see Preview).'}</div>`;
  return head + PH_GROUPS.map(([g, title]) => {
    const items = cat.filter(x => x.group === g);
    if (!items.length) return '';
    // (a grid, 2x3x4: its parts too; a value in one run, all its values, 1x2 2x2: each part of each, 1 2 and 2 2)
    const GRID = /^\d+(\.\d+)?(x\d+(\.\d+)?)+$/, vs = x => String(x.value ?? '').split(' ').filter(Boolean);
    const parts = x => { const gs = vs(x).map(v => GRID.test(v) ? v.split('x') : null); return gs.length && gs.every(g => g && g.length === gs[0].length) ? gs[0].map((_, i) => gs.map(g => g[i]).join(' ')) : []; };
    return `<div class="phg"><b>${title}</b>${items.map(x => `<div class="phc${x.where ? ' withsrc' : ''}" data-ph="${esc(x.name)}" title="${esc((PH_HELP[x.name] || [...(f.axes || []), ...(f.computed || [])].find(a => a.name.trim() === x.name && a.about) ? (PH_HELP[x.name] || [...(f.axes || []), ...(f.computed || [])].find(a => a.name.trim() === x.name && a.about).about) + '\n' : '') + (x.where ? (g === 'computed' ? `computed: ${x.name} ${x.where}, for each run\n` : `${g === 'runvars' ? 'a run var' : g === 'machine' ? `the sbatch option --${x.name.slice(7).replaceAll('_', '-')}` : 'a build var'} of ${x.where}\n`) : '') + (x.value ?? ''))}">${phFrom(x.from)}<code>{${esc(x.name)}}</code><span class="mono">${x.value === undefined ? '–' : esc(x.value)}</span>${x.where ? `<span class="phwhere">${g === 'computed' ? '' : 'from '}${esc(x.where)}</span>` : ''}</div>${phEach(x.name)}`
      + parts(x).map((v, i) => `<div class="phc part" data-ph="${esc(x.name)}[${i}]" title="part ${i + 1} of ${esc(x.name)} (counted from 0)${vs(x).length > 1 ? `: of each of its values (in one run: in a # shipyard: for ${esc(x.name)} block, that value's)` : ''}">${phFrom(x.from)}<code>{${esc(x.name)}[${i}]}</code><span class="mono">${esc(v)}</span></div>`).join('')).join('')}</div>`;
  }).join('');
}
function previewHtml() {
  const p = app.runPrev;
  if (!p) return `<p class="meta${runPrevBusy ? ' pulse' : ''}">${runPrevBusy ? 'working out…' : 'Shown as soon as the form gives a run.'}</p>`;
  if (p.error && !p.script) return `<div class="banner err">${errHtml(p.error)}</div>`;
  const opts = (p.runs || []).filter(r => r.target);
  const key = r => [r.target, r.slug, r.rep].map(x => encodeURIComponent(x)).join(' '), cur = key(p.pick);  // (not \0: an attribute cannot hold it)
  const tabs = [['script', 'job script'], ...Object.keys(p.files || {}).map(k => ['file:' + k, k]), ...(p.build ? [['build', 'the build (compile-time values)']] : []), ...((p.build && p.build.edits) || app.runSrc.out || app.runSrc.busy ? [['source', 'changes to the source']] : [])];
  if (!tabs.some(t => t[0] === app.runPrevTab)) app.runPrevTab = 'script';
  const text = app.runPrevTab === 'script' ? p.script : app.runPrevTab === 'build' ? buildText(p.build) : (p.files || {})[app.runPrevTab.slice(5)];
  const t = app.runTest;
  return `<div class="row"><select id="sf-pick" style="max-width:100%">${opts.map(r => `<option value="${esc(key(r))}" ${key(r) === cur ? 'selected' : ''} ${r.problem ? 'disabled' : ''}>${esc(r.target)} · ${esc(r.slug)}${r.rep > 1 ? ' · repeat ' + r.rep : ''}${r.problem ? ' (problem)' : ''}</option>`).join('')}</select>
      <button data-stest class="${runTestBusy ? 'busy' : ''}" ${runTestBusy || p.launcher !== 'slurm' ? 'disabled' : ''} title="${p.launcher === 'slurm' ? 'sbatch --test-only on the machine: whether Slurm accepts it, and when it would start (nothing runs)' : 'runs without Slurm (the shell launcher)'}">Test with Slurm</button></div>
    ${t ? `<div class="banner ${t.ok ? 'info' : 'err'}" style="margin:8px 0 0">${t.ok === null ? '' : t.ok ? '✓ ' : '✗ '}${esc(t.text)}</div>` : ''}
    <div class="meta" style="margin-top:6px">${esc(p.launcher === 'slurm' ? 'Slurm' : 'without Slurm (one after another)')} · ${p.res.nodes} node${p.res.nodes !== 1 ? 's' : ''}, <span title="${esc(p.res.ntasks_from ? 'from ' + p.res.ntasks_from : 'nothing gives the number of tasks: set tasks per run (Job script)')}">${p.res.ntasks} task${p.res.ntasks !== 1 ? 's' : ''}${p.res.ntasks_from ? '' : ' <span class="bad">(a guess)</span>'}</span>${p.res.time ? ', at most ' + esc(p.res.time) : ''}${p.node_hours != null ? ` · ≤ ${fmtH(p.node_hours)} node-hours` : ' · no --time: node-hours unknown'} · in <span class="mono">${esc(p.run_dir)}</span></div>
    ${p.dropped && p.dropped.length ? `<div class="meta" style="color:var(--warn)">left out (shipyard sets them): ${p.dropped.map(x => `<code>${esc(x)}</code>`).join(' ')}</div>` : ''}
    ${(p.problems || []).length ? `<div class="banner err" style="margin:6px 0 0">${itemsHtml(p.problems, probHtml, 5)}</div>` : ''}
    <div class="tabs">${tabs.map(([k, l]) => `<a class="${app.runPrevTab === k ? 'on' : ''}" data-sptab="${esc(k)}">${esc(l)}</a>`).join('')}</div>
    ${app.runPrevTab === 'script' && p.job ? jobHtml(p) : app.runPrevTab === 'script' && pvMachines(p).length > 1 ? pvMachinesHtml(p) : app.runPrevTab === 'source' ? `<div id="sf-srcprev">${srcPrevHtml()}</div>` : `<pre class="log" data-lang="${app.runPrevTab.startsWith('file:') ? langOf(app.runPrevTab.slice(5)) : 'sh'}" style="max-height:50vh">${esc(text || '')}</pre>`}`;
}
// The job script as it is submitted, for the run picked on one of the study's machines, and how it comes about (like a
// build's Commands): shipyard's own #SBATCH lines, the options of the layers (each in the colour of the one it is from;
// hover: how it came about), the run's directory, the build's environment, the run environment, then the run's own
// script with its placeholders (click: where its value comes from). Below: the layers, each option's history, the
// placeholders, the files exactly as written.
let jobFilled = false;
const jobShut = new Set();  // (the # shipyard: for blocks of the preview's script shown as written: closed; else open, their copies)
const jobEnvOpen = new Set();  // (the env.sh files of the preview's script shown under the line that sources them; else closed)
function jobHtml(p) {
  const j = p.job, L = j.layers, ph = j.placeholders;
  const col = n => n === null || n === undefined ? '--muted' : xcol(n);
  const badge = (n, short = true) => n === null || n === undefined ? `<span class="xn" style="--c:var(--muted)" title="shipyard itself">shipyard</span>`
    : `<span class="xn" style="--c:var(${col(n)})" title="${esc(L[n].name + (L[n].table ? ' — ' + L[n].table : ''))}">${n}${short ? '' : ' ' + esc(L[n].name)}</span>`;
  const bl = L.findIndex(l => l.name.startsWith('the build'));
  // a line that sources a build's env.sh: a caret before it shows the file under it (env: of the run's build; SLOT: of that build)
  let envN = 0;
  const envFile = (slot, line) => {
    const text = (j.env_files || {})[slot];
    if (text == null) return {caret: '', box: '', wrap: h => h};
    const key = `${slot}#${envN++}`, open = jobEnvOpen.has(key), path = line.replace(/^source\s+/, '').replace(/^'(.*)'$/, '$1');
    return {caret: `<span class="jcaret" data-jenv="${esc(key)}" data-d="${open ? '▾' : '▸'}" title="${open ? 'Close' : 'Show'} what it loads: the env.sh of the build${slot === 'env' ? '' : ' ' + esc(slot)} (as its recipe writes it)"></span>`,
            box: open ? `<span class="jfile" data-d="${esc(path)}:">${esc(String(text).replace(/\n$/, ''))}</span>` : '',
            wrap: h => `<span class="jenvl" data-jenv="${esc(key)}" title="click: ${open ? 'close' : 'show'} what it loads (the env.sh of the build${slot === 'env' ? '' : ' ' + esc(slot)})">${h}</span>`};
  };
  const envLines = pre => { const f = envFile('env', 'source ' + j.env_sh); return [`<span class="jc"># {env}: the build's environment (its env.sh), then the run settings</span>`,
    `${f.caret}<span class="tk" style="--c:var(${col(bl)})" title="the env.sh of the build (when submitted: of its snapshot)">${f.wrap('source ' + esc(j.env_sh))}</span>${f.box}`,
    ...j.env.map(e => `<span class="tk" style="--c:var(${col(e.layer)})" title="${esc(e.why || (e.layer !== null ? 'from ' + L[e.layer].name : ''))}">${toks(e.tokens)}</span>`),
    ...(j.requires.length ? [`<span class="jc"># it stops if one of these is not set: ${esc(j.requires.join(' '))} (requires_run_env)</span>`] : []),
    `<span class="jc"># (then the environment as it is now, its nodes and modules: into shipyard-run.txt)</span>`].join('\n' + pre).replace(/(class="jfile"[^>]*>[^<]*<\/span>)\n/, '$1'); };
  const toks = (ts, all) => ts.map((t, i) => {
    if (!('ph' in t)) return esc(t.t);
    const x = ph[t.ph] || {};
    if (t.ph === 'env' && all && jobFilled) return envLines(((all[i - 1] || {}).t || '').split('\n').pop());
    const indent = jobFilled && all && /\.env$/.test(t.ph) ? ((all[i - 1] || {}).t || '').split('\n').pop() : '';  // ({CODE.env}: several lines, each as indented as it)
    let body = esc(jobFilled ? String(t.value).split('\n').join('\n' + indent) : t.raw);
    if (jobFilled && all && /\.env$/.test(t.ph)) {  // ({CODE.env} filled in: its line that sources the build's env.sh, with a caret)
      const ls = String(t.value).split('\n'), slot = ((ls[0] || '').match(/^# \{(.+?)\.env\}/) || [])[1];
      let boxed = false;
      body = ls.map((l, k) => {
        const f = slot && /^source\s/.test(l) ? envFile(slot, l) : {caret: '', box: '', wrap: h => h};
        const s = (k ? (boxed ? indent : '\n' + indent) : '') + f.caret + f.wrap(esc(l)) + f.box;
        boxed = !!f.box;
        return s;
      }).join('');
    }
    return `<span class="tk ph" data-xph="${esc(t.ph)}" style="--c:var(${col(x.layer)})" title="${esc(`${t.raw} = ${t.value === '' ? '(empty)' : t.value}\n${x.source || ''}\n(click: where it comes from, under Placeholders)`)}">${body}</span>`;
  }).join('');
  const hist = o => `${o.name}:\n` + o.events.map(e => `  ${e.action === 'set' ? 'set' : e.action === 'same' ? 'again' : 'changed to'} ${e.text} (${e.layer === null ? 'shipyard' : e.layer + ' ' + L[e.layer].name})${e.why ? ': ' + e.why : ''}`).join('\n');
  // (in the script: the badges and notes are drawn, not text: a copy of it is the script)
  const pbadge = n => n === null || n === undefined ? `<span class="xn" style="--c:var(--muted)" data-d="shipyard" title="shipyard itself"></span>`
    : `<span class="xn" style="--c:var(${col(n)})" data-d="${n}" title="${esc(L[n].name + (L[n].table ? ' — ' + L[n].table : ''))}"></span>`;
  const line = (body, n) => `<span class="jl">${body}</span>${pbadge(n)}\n`;
  const slurm = j.launcher === 'slurm', sb = slurm ? '#SBATCH ' : '# (#SBATCH) ';
  let out = `<span class="jc">#!/bin/bash</span>\n<span class="jc"># shipyard: study ${esc(j.study || '')}, ${esc(p.pick.target)}${slurm ? `, a job array of ${j.ntasks} run${j.ntasks !== 1 ? 's' : ''}` : `, ${j.ntasks} run${j.ntasks !== 1 ? 's' : ''} one after another (no scheduler)`}</span>\n`;
  out += j.own.map(o => line(`<span class="tk fixed" style="--c:var(--muted)" title="${esc(o.why)}">${sb}${esc(o.text)}</span>`, null)).join('');
  out += j.sbatch.map(o => line(`<span class="tk" style="--c:var(${col(o.layer)})" title="${esc(hist(o))}">${sb}${toks(o.tokens)}</span>${o.events.length > 1 ? `<span class="jrep" title="${esc(hist(o))}" data-d="replaces ${esc(o.events.slice(0, -1).map(e => e.text.split('=').slice(1).join('=') || e.text).reverse().join(', '))}"></span>` : ''}`, o.layer)).join('');
  out += `\n<span class="jc"># 1. this run, its own directory (task table: tasks/INDEX.sh, by the array index)</span>\n`;
  out += line(`<span class="tk" style="--c:var(${col(L.findIndex(l => l.name.startsWith('this run')))})">cd ${esc(j.run_dir)}</span>`, L.findIndex(l => l.name.startsWith('this run')));
  out += `<span class="jc"># 2. the run's script: ${esc('job.sh')} in its directory, run there with: bash job.sh; its {env} loads the environment${jobFilled ? '' : ' (tick “placeholders filled in” to see it)'}</span>\n<span class="jsep"></span>`;
  // a # shipyard: for block (values in one run, several builds of a code): open, each copy with its own values (as
  // job.sh has them, after a comment naming it); closed, as written; the caret before it switches
  const treeHtml = (items, path) => {
    let s = '', run = [];
    const flush = () => { if (run.length) { s += toks(run, run); run = []; } };
    for (const x of items) {
      if (!x.block) { run.push(x); continue; }
      flush();
      const b = x.block, key = `${path}${b.n}`, open = !jobShut.has(key), n = b.copies.length, ind = (b.head.match(/^[ \t]*/) || [''])[0];
      const caret = `<span class="jcaret" data-jblk="${esc(key)}" data-d="${open ? '▾' : '▸'}" title="${open ? 'Close it: the block as written' : `Open it: its ${n} cop${n === 1 ? 'y' : 'ies'}, each with its own values, as job.sh has them`}"></span>`;
      if (open) {
        s += `<span class="jbl">${esc(ind)}${caret}<span class="jblkh" data-d="${esc(b.head.trim())}: ${n} cop${n === 1 ? 'y' : 'ies'} in job.sh"></span></span><span class="jcopy">`
          + b.copies.map((c, k) => `<span class="jc">${esc(c.label)}</span>${treeHtml(c.items, `${key}.${k}/`)}`).join('')
          + `</span><span class="jbl">${esc(ind)}<span class="jblkh" data-d="${esc(b.end.trim())}"></span></span>`;
      } else s += `${esc(ind)}${caret}<span class="jc">${esc(b.head.slice(ind.length))}</span>${toks(b.raw, b.raw)}<span class="jc">${esc(b.end)}</span>`;
    }
    flush();
    return s;
  };
  out += `<span class="jscript">${(j.script_tree ? treeHtml(j.script_tree, '') : toks(j.script, j.script)).replace(/^(#SBATCH[^\n]*)$/gm, '<span class="jc" title="read into the #SBATCH lines of the job above; in the run\'s directory a comment">$1</span>')}</span>`;
  const evh = (o) => o.events.map((e, i) => `<span class="xev${i < o.events.length - 1 ? ' old' : ''}"><code>${esc(e.text)}</code> ${badge(e.layer)}${e.why ? ` <span class="meta">(${esc(e.why)})</span>` : ''}${i && e.action === 'change' ? ' <b class="xchg">changed</b>' : ''}</span>`).join('<span class="xarr">→</span>');
  const opts = `<table class="xtab"><tr><th>option</th><th>now</th><th>how it came about, layer by layer</th></tr>
    ${j.own.map(o => `<tr><td class="mono">${esc(o.text.split('=')[0])}</td><td class="xwrap"><code>${esc(o.text.split('=').slice(1).join('='))}</code></td><td>${badge(null)} <span class="meta">${esc(o.why)}</span></td></tr>`).join('')}
    ${j.sbatch.map(o => `<tr class="${o.events.length > 1 ? 'xchanged' : ''}"><td class="mono">${esc(o.name)}</td><td class="xwrap"><code class="xfin" style="--c:var(${col(o.layer)})">${esc(o.text.split('=').slice(1).join('=') || '(set)')}</code></td><td>${evh(o)}</td></tr>`).join('')}</table>
    ${j.dropped.length ? `<p class="meta">Left out of the job script's #SBATCH lines (shipyard sets them): ${j.dropped.map(o => `<code>${esc(o)}</code>`).join(' ')}</p>` : ''}`;
  const layers = `<table class="xtab"><tr><th></th><th>layer (a later one wins), why it applies</th><th>decides</th></tr>
    ${L.map(l => `<tr class="${l.decides.length ? '' : 'xempty'}"><td>${badge(l.n)}</td><td><b>${esc(l.name)}</b>${l.table ? ` <span class="mono meta">${esc(l.table)}</span>` : ''}<div class="meta">${esc(l.why)}</div></td><td>${l.decides.map(d => `<span class="xdec">${esc(d)}</span>`).join(' ')}</td></tr>`).join('')}</table>`;
  const phRow = ([n, x]) => `<tr data-xphrow="${esc(n)}"><td class="mono">{${esc(n)}}</td><td class="mono xwrap">${x.value === '' ? '<span class="meta">(empty)</span>' : esc(x.value)}</td><td>${badge(x.layer)} <span class="meta">${esc(x.source)}</span></td></tr>`;
  const used = Object.entries(ph).filter(([, x]) => x.used), rest = Object.entries(ph).filter(([, x]) => !x.used);
  const phs = `<table class="xtab"><tr><th>placeholder</th><th>value</th><th>from</th></tr>${used.map(phRow).join('')}</table>
    ${rest.length ? `<details ${keepOpen('job-ph-more')}><summary class="meta">${rest.length} more, not used in it: ${rest.map(([n]) => esc(n)).join(', ')}</summary><table class="xtab">${rest.map(phRow).join('')}</table></details>` : ''}`;
  const ms = pvMachines(p);
  const isPick = m => m.target === p.pick.target && (!m.code || m.code === (p.pick.unit ?? p.pick.code));
  const machines = ms.length > 1 ? `<span class="seg">${ms.map(m => `<a class="${isPick(m) ? 'on' : ''}" ${m.script && !isPick(m) ? `data-spickm="${esc([m.target, m.slug, m.rep].map(x => encodeURIComponent(x)).join(' '))}"` : ''} title="${esc(m.launch_error || `the same point on ${m.target}`)}">${ico('machine')}${m.code ? esc(m.code) + ' @ ' : ''}${esc(m.target)}${m.launch_error ? ' ⚠' : ''}</a>`).join('')}</span>` : '';
  return `<div class="xpl">
    <div class="row xhead">${machines}<span class="meta">${slurm ? 'what is submitted with sbatch, for this run' : 'what runs, for this run (no scheduler: the #SBATCH lines are comments)'}; each part in the colour of where it comes from (hover: how)</span>
      <label class="meta" style="margin-left:auto;display:inline-flex;gap:5px;align-items:center"><input type="checkbox" data-jfill ${jobFilled ? 'checked' : ''}>placeholders filled in</label></div>
    <pre class="xtok jobscript">${out}</pre>
    <div class="subhead">Order of precedence <span class="help">where the parts come from, the least specific first: a later one wins (the machine's options, then the environment's, the code's, the job script's, the study's own on the machine); then where the placeholders come from</span></div>${layers}
    <div class="subhead">#SBATCH options <span class="help">how each came about: an option given again replaces the earlier one</span></div>${opts}
    <div class="subhead">Placeholders <span class="help">their values for this run and where they come from</span></div>${phs}
    <details ${keepOpen('job-files')}><summary class="meta">the files as shipyard writes them on the machine: the array's script, the run's task file, the run's job.sh</summary>
      <p class="meta">${esc(j.jobdir)}/job.sh <span class="help">(the job array: one for the runs on ${esc(p.pick.target)} with the same build and options; submitted with sbatch)</span></p><pre class="log" data-lang="sh" style="max-height:40vh">${esc(p.array_script || '')}</pre>
      <p class="meta">${esc(j.jobdir)}/tasks/INDEX.sh <span class="help">(this run's: sourced by its task)</span></p><pre class="log" data-lang="sh">${esc(j.task || '')}</pre>
      <p class="meta">${esc(j.run_dir)}/job.sh <span class="help">(the run's script)</span></p><pre class="log" data-lang="sh" style="max-height:40vh">${esc(p.script || '')}</pre></details></div>`;
}
document.addEventListener('change', ev => { if (ev.target.matches && ev.target.matches('[data-jfill]')) { jobFilled = ev.target.checked; updatePreviewParts(); } });
document.addEventListener('click', ev => { const c = ev.target.closest && ev.target.closest('[data-jenv]'); if (c) { const k = c.dataset.jenv; jobEnvOpen.has(k) ? jobEnvOpen.delete(k) : jobEnvOpen.add(k); updatePreviewParts(); } });
document.addEventListener('click', ev => { const c = ev.target.closest && ev.target.closest('[data-jblk]'); if (c) { const k = c.dataset.jblk; jobShut.has(k) ? jobShut.delete(k) : jobShut.add(k); updatePreviewParts(); } });
// The job script on each machine of the study (several): the same point, each as it runs there.
const pvMachines = p => (p.machines || []).filter(m => m.script || m.launch_error);
function pvMachinesHtml(p) {
  return pvMachines(p).map(m => {
    const cur = m.target === p.pick.target && (!m.code || m.code === (p.pick.unit ?? p.pick.code)), other = m.slug && (m.slug !== p.pick.slug || m.rep !== p.pick.rep);
    const r = m.res || {};
    return `<div class="pvm" style="margin:10px 0"><div class="row" style="gap:8px"><b class="mono">${m.code ? esc(m.code) + ' @ ' : ''}${esc(m.target)}</b>
        <span class="meta">${m.launcher === 'slurm' ? 'Slurm' : 'no scheduler'}${m.script ? ` · {launcher} = <code>${esc(m.launch) || '(empty)'}</code> · ${r.nodes} node${r.nodes !== 1 ? 's' : ''}, ${r.ntasks} task${r.ntasks !== 1 ? 's' : ''}${other ? ` · ${esc(m.slug)}${m.rep > 1 ? ' repeat ' + m.rep : ''} (the point picked has no run here)` : ''}` : ''}</span>
        <span style="margin-left:auto"></span>${cur ? '<span class="meta">picked: the other tabs show this one</span>' : m.script ? `<button class="small" data-spickm="${esc([m.target, m.slug, m.rep].map(x => encodeURIComponent(x)).join(' '))}" title="Show its files, job array and test with Slurm in the other tabs">Pick</button>` : ''}</div>
      ${m.script ? `${m.run_sbatch && m.run_sbatch.length ? `<div class="meta">sbatch: ${m.run_sbatch.map(o => `<code>${esc(o)}</code>`).join(' ')}</div>` : ''}<pre class="log" data-lang="sh" style="max-height:40vh">${esc(m.script)}</pre>` : `<div class="banner err">${esc(m.launch_error)}</div>`}</div>`;
  }).join('');
}
// --- tab Patch: the study's edits of the code's files (git diffs of the source at the commit its builds use) -----
// A patch's added lines, and the placeholders in them: {NAME}, {NAME[i]} of the study's values are filled in for each
// point (a build per value: compile time); other braces stay as they are.
const ptAdded = d => String(d || '').split('\n').filter(l => l.startsWith('+') && !l.startsWith('+++ ')).map(l => l.slice(1));
const ptValueNames = f => valuePlaces(f).map(v => v.name);
// (the values filled into the edit of a file: a value used as "patch the code" only into the edits it names)
const ptNamesFor = (f, file) => ptValueNames(f).filter(n => (us => !us.length || us.some(u => (u.patches || []).includes(file)))((f.uses || []).filter(u => u.as === 'patch' && u.value === n)));
function ptPlaceholders(diff, names) {  // ({used: ['{size[1]}', …], other: ['{i}', …]})
  const used = new Set(), other = new Set();
  for (const l of ptAdded(diff)) for (const m of l.matchAll(/\{([A-Za-z_]\w*)(\[\d+\])?\}/g)) (names.includes(m[1]) ? used : other).add(m[0]);
  return {used: [...used], other: [...other]};
}
const ptMark = (html, names) => names.length ? html.replace(new RegExp(`\\{(${names.map(n => n.replace(/\W/g, '')).join('|')})(\\[\\d+\\])?\\}`, 'g'), m => `<mark class="ptph">${m}</mark>`) : html;
const ptCount = d => [(d.match(/^\+(?!\+\+ )/gm) || []).length, (d.match(/^-(?!-- )/gm) || []).length];
// (the edits opened, of this study: they stay open as the list is redrawn; one just saved opens)
const ptShown = new Set(), ptShowKey = file => `${app.runSel || ''}\0${file}`;
// (a study's input files opened: by name, they stay open as the form is redrawn; a new one is open)
const sfFileShown = new Set(), sfFileKey = name => `${app.runSel || ''}\0${name}`;
const sfFileSum = text => { const n = (text || '').replace(/\n$/, '').split('\n').length; return text && text.trim() ? `${n} line${n > 1 ? 's' : ''}` : 'empty'; };
$('#run-view').addEventListener('click', ev => {
  const row = ev.target.closest('.srow.fcoll > .row');
  if (!row || ev.target.closest('button, input, label')) return;
  const s = row.parentElement, name = (s.querySelector('[data-r="name"]') || {}).value || '', open = s.classList.contains('closed');
  if (!open) { const t = s.querySelector('textarea[data-r="text"]'), m = s.querySelector('.fsum'); if (m && t) m.textContent = sfFileSum(t.value); }
  s.classList.toggle('closed', !open); open ? sfFileShown.add(sfFileKey(name)) : sfFileShown.delete(sfFileKey(name));
});
$('#run-view').addEventListener('input', ev => {  // (renamed while open: stays open)
  const s = ev.target.matches('[data-r="name"]') && ev.target.closest('.srow.fcoll:not(.closed)');
  if (s) sfFileShown.add(sfFileKey(ev.target.value));
});
function patchEditsHtml() {
  const ps = (app.runForm && app.runForm.patches) || [];
  if (!ps.length) return '<p class="meta">No edits: the code is built as it is.</p>';
  const names = ptValueNames(app.runForm);
  return ps.map((p, i) => { const [a, r] = ptCount(p.diff), ph = ptPlaceholders(p.diff, ptNamesFor(app.runForm, p.file));
    const phs = (ph.used.length ? `<div class="meta">fills in ${ph.used.map(x => `<code>${esc(x)}</code>`).join(', ')} for each point: compile time, a build per value${ph.used.length > 1 ? ' (combination)' : ''}</div>` : '')
      + (ph.other.length ? (([el, no]) => (el.length ? `<div class="meta">${el.map(x => `<code>${esc(x)}</code>`).join(', ')}: a value used as patch of other edits (<a data-sftab="varies">What varies</a>), left as ${el.length > 1 ? 'they are' : 'it is'} here</div>` : '')
        + (no.length ? `<div class="meta">${no.map(x => `<code>${esc(x)}</code>`).join(', ')}: no value of the study, left as ${no.length > 1 ? 'they are' : 'it is'}</div>` : ''))(
        [ph.other.filter(x => names.includes(x.replace(/^\{(\w+).*$/, '$1'))), ph.other.filter(x => !names.includes(x.replace(/^\{(\w+).*$/, '$1')))]) : '');
    return `<div class="srcstep pcoll${ptShown.has(ptShowKey(p.file)) ? '' : ' closed'}" data-ptfile="${esc(p.file)}"><div class="row"><a class="subtog" title="open / close: its diff">▸</a><span class="num">${i + 1}</span><code>${esc(p.file)}</code>${ph.used.length ? ` <span class="meta ptsum" title="a build per value">fills in ${ph.used.map(esc).join(', ')}</span>` : ''}<span class="meta"><span class="good">+${a}</span> <span class="bad">−${r}</span></span>
      <span style="margin-left:auto"></span>${p.code || formCodes(app.runForm).length > 1 ? `<span class="pill${p.code ? '' : ' bad'}" title="the code it edits">${esc(p.code || 'which code?')}</span>` : ''}<button class="small" data-ptopen="${esc(p.file)}" data-ptcode="${esc(p.code || '')}">Edit</button><button class="small" data-ptrm="${i}" title="Remove this edit: the file as it is in the code">Remove</button></div>
      ${phs}<pre class="log sdiff" style="max-height:40vh">${ptMark(gitDiffHtml(p.diff.replace(/\n$/, '')), ptNamesFor(app.runForm, p.file))}</pre></div>`; }).join('');
}
function ptListHtml() {
  const P = app.runPatch, q = P.find.trim().toLowerCase(), edited = new Set(((app.runForm && app.runForm.patches) || []).filter(ptMine).map(p => p.file));
  if (!P.files) return '';
  if (P.browse && !q) return '';
  const hits = q ? P.files.filter(f => f.toLowerCase().includes(q)) : P.files.length <= 40 ? P.files : [];
  if (!hits.length) return `<p class="meta">${q ? 'No file of the source has that in its path.' : `${P.files.length} files: type a part of the path.`}</p>`;
  return `<div class="ptlist">${hits.slice(0, 60).map(f => `<a data-ptopen="${esc(f)}" class="${P.open && P.open.file === f ? 'on' : ''}">${esc(f)}${edited.has(f) ? ' <span class="good">✎ edited</span>' : ''}</a>`).join('')}${hits.length > 60 ? `<p class="meta">… and ${hits.length - 60} more: type more of the path</p>` : ''}</div>`;
}
// The source as a tree (Browse): {dir ('' or 'a/b/'): {dirs: [names], files: [names]}}, made once per file list.
function ptTree() {
  const P = app.runPatch;
  if (P.tree && P.tree.of === P.files) return P.tree.dirs;
  const dirs = {'': {dirs: new Set(), files: []}};
  for (const f of P.files || []) {
    const parts = f.split('/');
    let at = '';
    for (let i = 0; i < parts.length - 1; i++) {
      const sub = at + parts[i] + '/';
      dirs[at].dirs.add(parts[i]);
      dirs[sub] = dirs[sub] || {dirs: new Set(), files: []};
      at = sub;
    }
    dirs[at].files.push(parts[parts.length - 1]);
  }
  for (const d of Object.values(dirs)) { d.dirs = [...d.dirs].sort(); d.files.sort(); }
  P.tree = {of: P.files, dirs};
  return dirs;
}
function ptTreeHtml() {
  const P = app.runPatch;
  if (!P.browse || !P.files) return '';
  const dirs = ptTree(), edited = ((app.runForm && app.runForm.patches) || []).map(p => p.file);
  const row = (depth, html) => `<div style="padding-left:${8 + depth * 16}px">${html}</div>`;
  const walk = (at, depth) => {
    const d = dirs[at];
    return d.dirs.map(n => { const p = at + n + '/', open = P.dirs.has(p), mark = edited.some(f => f.startsWith(p)) ? ' <span class="good">✎</span>' : '';
      return row(depth, `<a data-ptdir="${esc(p)}">${open ? '▾' : '▸'} ${esc(n)}/${mark}</a>`) + (open ? walk(p, depth + 1) : ''); }).join('')
      + d.files.map(n => { const p = at + n;
        return row(depth, `<a data-ptopen="${esc(p)}" class="${P.open && P.open.file === p ? 'on' : ''}">${esc(n)}${edited.includes(p) ? ' <span class="good">✎ edited</span>' : ''}</a>`); }).join('');
  };
  return `<div class="ptlist pttree">${walk('', 0)}</div>`;
}
function ptEditorHtml() {
  const o = app.runPatch.open;
  if (!o) return '';
  if (o.busy) return '<p class="meta pulse">opening…</p>';
  if (o.loadErr) return `<div class="banner err">${esc(o.loadErr)}</div>`;
  return `<div class="pteditor"><div class="row" style="margin:6px 0"><b><code>${esc(o.file)}</code></b><span class="meta">at ${esc(o.sha)}</span>
      <span style="margin-left:auto"></span><button class="primary${o.saving ? ' busy' : ''}" data-ptsave ${o.saving ? 'disabled' : ''}>Save edit</button><button data-ptclose>Close</button></div>
    ${o.error ? `<div class="banner warn">${esc(o.error)}</div>` : ''}
    ${(names => names.length ? `<div class="row meta" style="margin:4px 0;gap:6px">a value in a line you add or change is filled in for each point (a build per value): ${names.map(n => `<a class="phchip" data-ptph="{${esc(n)}}" title="Insert {${esc(n)}} at the cursor (a part of 8x4x2: {${esc(n)}[0]}, {${esc(n)}[1]}, …)"><code>{${esc(n)}}</code></a>`).join(' ')}</div>` : '')(ptValueNames(app.runForm || {}))}
    <textarea id="pt-text" class="mono" rows="28" spellcheck="false" wrap="off">${esc(o.text)}</textarea>
    <div class="meta" id="pt-msg">${esc(o.msg || '')}</div></div>`;
}
function patchHtml() {
  const P = app.runPatch, f = app.runForm || {};
  if (app.runFormTab === 'patch' && !P.busy && (!P.files && !P.err || P.key !== ptKey())) setTimeout(loadPatchFiles, 0);  // (shown: its files)
  const finder = P.err ? `<div class="banner err">${esc(P.err)}</div>` : !P.files ? `<p class="meta${P.busy ? ' pulse' : ''}">${P.busy ? 'the files of the source…' : ''}</p>`
    : `<div class="row"><button data-ptbrowse class="${P.browse ? 'on' : ''}" title="The source as a tree of folders: choose a file in it">${P.browse ? 'Hide the tree' : 'Browse…'}</button>
        <input type="text" id="pt-find" value="${esc(P.find)}" placeholder="or find a file: part of its path (e.g. main.c)" spellcheck="false" class="mono" style="flex:1">
        ${(fc => fc.length > 1 ? `<span class="segs" style="margin-bottom:0" title="whose source: an edit is of one code">${fc.map(x => `<a class="${x === ptCodeOf() ? 'on' : ''}" data-ptpcode="${esc(x)}">${esc(x)}</a>`).join('')}</span>` : '')(formCodes(app.runForm))}
        <span class="meta">${esc(P.code)}:${esc(P.variant)} at ${esc(P.sha)} · ${P.files.length} files</span></div><div id="pt-tree">${ptTreeHtml()}</div><div id="pt-list">${ptListHtml()}</div>`;
  return `<div class="subhead">Edits <span class="help">applied in this order, each the change of one file (git diff); a build of the code without them, or with others, is a build of its own. A value of the study in a line added or changed (<code>{N}</code>, <code>{size[1]}</code>) is filled in for each point: a build per value, as a value used at compile time</span></div>
    <div id="pt-edits">${patchEditsHtml()}</div>
    <div class="notform"><div class="subhead">Edit a file <span class="help">of the source the study builds: its first variant${(f.variants || []).length > 1 ? ' (the others get the same edits: they must apply there too)' : ''}, at the commit its builds use (pinned, or the variant's now)</span></div>
    ${finder}<div id="pt-editor">${ptEditorHtml()}</div></div>`;
}
const ptCodeOf = () => { const fc = formCodes(app.runForm); return fc.length > 1 ? (fc.includes(app.runPatch.pcode) ? app.runPatch.pcode : fc[0]) : ''; };  // (several codes: whose source the tab edits)
const ptForm = () => ({...readStudyForm(), patch_code: ptCodeOf()});
const ptMine = x => (x.code || '') === ptCodeOf();
const ptKey = () => { const f = readStudyForm() || {}, c = ptCodeOf(); return JSON.stringify([f.code, c, (((f.variants_of || {})[c]) || f.variants || [])[0], f.commit]); };
async function loadPatchFiles(force) {
  const P = app.runPatch;
  if (P.busy || (!force && P.files && P.key === ptKey())) return;
  P.busy = true; P.err = null; P.key = ptKey(); const was = P.key;
  const e = $('#sf-patch'); if (e) e.innerHTML = patchHtml();
  try { const r = await api('/api/studies/source-files', {name: app.runNew ? null : app.runSel, form: ptForm()}); Object.assign(P, {files: r.files, sha: r.sha, code: r.code, variant: r.variant}); }
  catch (err) { P.err = err.message; P.files = null; }
  P.busy = false;
  if (app.runPatch === P && P.key === was) { const e2 = $('#sf-patch'); if (e2) e2.innerHTML = patchHtml(); }
}
const ptDirty = () => { const o = app.runPatch.open, t = $('#pt-text'); return !!(o && t && !o.busy && t.value !== o.saved); };
async function ptOpen(file) {
  if (ptDirty() && !confirm(`Discard what you changed in ${app.runPatch.open.file} (not saved as an edit)?`)) return;
  const p = ((app.runForm && app.runForm.patches) || []).find(x => x.file === file && ptMine(x));
  const o = app.runPatch.open = {file, busy: true};
  file.split('/').slice(0, -1).forEach((_, i, a) => app.runPatch.dirs.add(a.slice(0, i + 1).join('/') + '/'));
  const ed = $('#pt-editor'), list = $('#pt-list'), tree = $('#pt-tree');
  if (ed) ed.innerHTML = ptEditorHtml(); if (list) list.innerHTML = ptListHtml(); if (tree) tree.innerHTML = ptTreeHtml();
  try { const r = await api('/api/studies/source-file', {name: app.runNew ? null : app.runSel, form: ptForm(), file, diff: p ? p.diff : null}); Object.assign(o, {sha: r.sha, text: r.text, saved: r.text, error: r.error}); }
  catch (err) { o.loadErr = err.message; }
  o.busy = false;
  if (app.runPatch.open === o) { const e = $('#pt-editor'); if (e) { e.innerHTML = ptEditorHtml(); const t = $('#pt-text'); if (t) t.focus(); } }
}
function ptChanged() {  // (the edits changed: the form is changed)
  if (!app.runFormDirty) { app.runFormDirty = true; const h = $('#study-form h3'); if (h && !(h.nextElementSibling && h.nextElementSibling.matches('.meta'))) h.insertAdjacentHTML('afterend', '<span class="meta">changed</span>'); }
  const e = $('#pt-edits'); if (e) e.innerHTML = patchEditsHtml();
  const l = $('#pt-list'); if (l) l.innerHTML = ptListHtml();
  const tr = $('#pt-tree'); if (tr) tr.innerHTML = ptTreeHtml();
  updateFormTabs(); app.runSrc.out = null;
}
async function ptSave() {
  const o = app.runPatch.open, t = $('#pt-text');
  if (!o || !t) return;
  o.saving = true; const text = t.value, b = $('[data-ptsave]'); if (b) { b.disabled = true; b.classList.add('busy'); }
  try {
    const r = await api('/api/studies/patch-diff', {name: app.runNew ? null : app.runSel, form: ptForm(), file: o.file, text});
    const ps = [...(app.runForm.patches || [])], i = ps.findIndex(x => x.file === o.file && ptMine(x)), pc = ptCodeOf();
    if (!r.diff.trim()) { if (i >= 0) ps.splice(i, 1); o.msg = i >= 0 ? 'the same as in the code: its edit is removed' : 'nothing changed'; }
    else { const e = {file: o.file, diff: r.diff, ...(pc ? {code: pc} : {})}; if (i >= 0) ps[i] = e; else ps.push(e); const [a, rm] = ptCount(r.diff); o.msg = `saved as an edit (+${a} −${rm}): listed above; the study's Save keeps it`; }
    ptShown.add(ptShowKey(o.file));
    app.runForm.patches = ps; o.saved = text; o.error = null; ptChanged();
  } catch (err) { o.msg = err.message; }
  o.saving = false; if (b) { b.disabled = false; b.classList.remove('busy'); }
  const m = $('#pt-msg'); if (m) m.textContent = o.msg;
}
$('#run-view').addEventListener('click', ev => {  // (an edit: open, close)
  const row = ev.target.closest('.srcstep.pcoll > .row');
  if (!row || ev.target.closest('button, input, a:not(.subtog)')) return;
  const s = row.parentElement, k = ptShowKey(s.dataset.ptfile), open = s.classList.contains('closed');
  s.classList.toggle('closed', !open); open ? ptShown.add(k) : ptShown.delete(k);
});
$('#run-view').addEventListener('input', ev => {
  if (ev.target.id === 'pt-find') { app.runPatch.find = ev.target.value; const l = $('#pt-list'); if (l) l.innerHTML = ptListHtml(); }
});
$('#run-view').addEventListener('keydown', ev => {
  if (ev.target.id !== 'pt-text') return;
  if (ev.key === 's' && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); return ptSave(); }
  if (ev.key === 'Tab' && !ev.shiftKey && !ev.ctrlKey && !ev.altKey) {  // (indents, as the file does: a tab or spaces)
    ev.preventDefault();
    const t = ev.target, unit = /\n\t/.test(t.value) ? '\t' : '  ';
    t.setRangeText(unit, t.selectionStart, t.selectionEnd, 'end');
  }
});
$('#run-view').addEventListener('click', ev => {
  const t = ev.target;
  if (!t.closest('#sf-patch')) return;
  const op = t.closest('[data-ptopen]'), rm = t.closest('[data-ptrm]'), dir = t.closest('[data-ptdir]');
  const pcs = t.closest('[data-ptpcode]');
  if (pcs || op && op.dataset.ptcode !== undefined && formCodes(app.runForm).length > 1 && op.dataset.ptcode && op.dataset.ptcode !== ptCodeOf()) {  // (another code's source)
    if (ptDirty() && !confirm(`Discard what you changed in ${app.runPatch.open.file} (not saved as an edit)?`)) return;
    app.runPatch.pcode = pcs ? pcs.dataset.ptpcode : op.dataset.ptcode; app.runPatch.open = null;
    const file = op && op.dataset.ptopen;
    return loadPatchFiles(true).then(() => file && ptOpen(file));
  }
  if (op) return ptOpen(op.dataset.ptopen);
  if (dir) { const p = dir.dataset.ptdir; app.runPatch.dirs.has(p) ? app.runPatch.dirs.delete(p) : app.runPatch.dirs.add(p); const tr = $('#pt-tree'); if (tr) tr.innerHTML = ptTreeHtml(); return; }
  if (t.closest('[data-ptbrowse]')) {
    app.runPatch.browse = !app.runPatch.browse; const b = t.closest('[data-ptbrowse]');
    b.textContent = app.runPatch.browse ? 'Hide the tree' : 'Browse…'; b.classList.toggle('on', app.runPatch.browse);
    const tr = $('#pt-tree'); if (tr) tr.innerHTML = ptTreeHtml(); const l = $('#pt-list'); if (l) l.innerHTML = ptListHtml(); return;
  }
  if (rm) {
    const ps = [...(app.runForm.patches || [])], [x] = ps.splice(+rm.dataset.ptrm, 1);
    if (!confirm(`Remove the edit of ${x.file}? (The study's Save makes it so; Revert brings it back.)`)) return;
    app.runForm.patches = ps;
    if (app.runPatch.open && app.runPatch.open.file === x.file) app.runPatch.open = null;
    const e = $('#pt-editor'); if (e) e.innerHTML = ptEditorHtml();
    return ptChanged();
  }
  if (t.closest('[data-ptsave]')) return ptSave();
  const ph = t.closest('[data-ptph]'), ta = $('#pt-text');
  if (ph && ta) {  // (a value at the cursor)
    const a = ta.selectionStart, b = ta.selectionEnd, s = ph.dataset.ptph;
    ta.focus(); ta.setRangeText(s, a, b, 'end'); ta.dispatchEvent(new Event('input', {bubbles: true}));
    return;
  }
  if (t.closest('[data-ptclose]')) {
    if (ptDirty() && !confirm(`Discard what you changed in ${app.runPatch.open.file} (not saved as an edit)?`)) return;
    app.runPatch.open = null; const e = $('#pt-editor'); if (e) e.innerHTML = ''; const l = $('#pt-list'); if (l) l.innerHTML = ptListHtml(); const tr = $('#pt-tree'); if (tr) tr.innerHTML = ptTreeHtml();
  }
});
// the study's changes to the source (markers filled in, scripts run) for the run picked, tried on a throwaway copy of the code
const srcPrevKey = () => JSON.stringify({form: readStudyForm(), pick: app.runPrevPick || (app.runPrev && app.runPrev.pick), loc: app.runLoc});
function gitDiffHtml(d) {
  return d.split('\n').map(l => `<span class="${/^(\+\+\+|---|diff |index |new file|deleted file|similarity|rename )/.test(l) ? 'dh' : l[0] === '+' ? 'da' : l[0] === '-' ? 'dr' : l.startsWith('@@') ? 'dc' : 'dl'}">${esc(l)}</span>`).join('\n');
}
export function showFormTab(k) {  // (only shows another part of the form: the fields stay as they are)
  app.runFormTab = k;
  document.querySelectorAll('#study-form [data-sfpanel]').forEach(x => { x.hidden = x.dataset.sfpanel !== app.runFormTab; });
  document.querySelectorAll('#study-form .stabs [data-sftab]').forEach(x => x.classList.toggle('on', x.dataset.sftab === app.runFormTab));
  if (app.runFormTab === 'summary') $('#sf-summary').innerHTML = summaryHtml();
  if (app.runFormTab === 'patch') loadPatchFiles();
  if (app.runFormTab === 'outputs') loadOutMatches();
  if (['build', 'script', 'summary'].includes(app.runFormTab) && !app.runBuilds.busy && (!app.runBuilds.out || app.runBuilds.sent !== JSON.stringify(readStudyForm()) || app.runFormTab === 'build')) loadBuilds();
  else if (app.runFormTab === 'script') autoPrograms();
  $('#study-form .stabs').scrollIntoView({block: 'nearest'});
}
function srcPrevHtml() {
  const o = app.runSrc.out, stale = o && app.runSrc.sent !== srcPrevKey();
  const head = `<div class="row" style="margin-top:6px"><button data-ssrctry class="${app.runSrc.busy ? 'busy' : ''}" ${app.runSrc.busy ? 'disabled' : ''}>${o ? 'Try again' : 'Try them on a copy of the source'}</button>
    <span class="meta">The markers filled in and the scripts run, one after another, for the run picked above, on a throwaway copy of the code at the commit its build uses: here, not on the machine (scripts: without the build's environment). The code's clone is not changed.</span></div>`;
  if (!o) return head + (app.runSrc.busy ? '<p class="meta pulse">trying…</p>' : '');
  if (o.error) return head + `<div class="banner err">${esc(o.error)}</div>`;
  const steps = o.steps.map((x, i) => {
    const out = x.output && x.output.trim() ? textView(esc(x.output.trim()), 'style="max-height:20vh"') : '';
    const changed = x.diff && x.diff.trim();
    let body;
    if (x.as === 'template') {
      const lang = langOf(x.dest || x.file);
      body = `<div class="srcba"><div><div class="meta">before: <code>${esc(x.file)}</code></div>${x.before == null ? '<div class="bad">not in the source</div>' : `<pre class="log" data-lang="${lang}" style="max-height:40vh">${esc(x.before)}</pre>`}</div>
        <div><div class="meta">after: <code>${esc(x.dest)}</code></div>${x.after == null ? '<div class="bad">not written</div>' : `<pre class="log" data-lang="${lang}" style="max-height:40vh">${esc(x.after)}</pre>`}</div></div>`;
    } else {
      body = changed ? `<div class="meta">what it changed (git diff)</div><pre class="log sdiff" style="max-height:50vh">${gitDiffHtml(x.diff.replace(/\n$/, ''))}</pre>` : '';
    }
    const verdict = !x.ok ? '<span class="bad">✗ failed</span>' : changed ? '<span class="good">✓ changed the source</span>' : '<span class="warn">✓ ran, but changed nothing</span>';
    return `<div class="srcstep"><div><span class="num">${i + 1}</span> <b>${x.as === 'template' ? 'marker' : x.as === 'patch' ? 'patch' : 'script'}</b> <code>${esc(x.label)}</code> ${verdict}</div>${body}${out}</div>`;
  }).join('');
  return head + `<div class="meta" style="margin-top:6px">${esc(o.variant)} at ${esc(o.sha)} · ${esc(o.slug)}${stale ? ' · <span style="color:var(--warn)">the form or the run picked changed since: try again</span>' : ''}</div>` + steps;
}
export async function sourcePreview() {
  app.runSrc.busy = true; app.runSrc.sent = srcPrevKey(); updatePreviewParts();
  try { app.runSrc.out = await api('/api/studies/source-preview', {name: app.runNew ? null : app.runSel, location: app.runLoc, form: readStudyForm(), pick: app.runPrevPick || (app.runPrev && app.runPrev.pick)}); }
  catch (e) { app.runSrc.out = {error: e.message}; }
  app.runSrc.busy = false; updatePreviewParts();
}
function buildText(b) {
  if (!b) return '';
  const what = {prepare: "prepare.sh: the study's changes to the source (after the checkout)", configure: 'configure.sh', build: 'build.sh', install: 'install.sh'};
  return `# the build this run needs: ${b.instance}\n# what the study changes: ${b.changes}\n` +
    Object.entries(b.scripts || {}).map(([k, t]) => `\n# ---------- ${what[k] || k}\n${t}`).join('');
}
const outName = p => String(p || '').split('/').pop().replace(/\{[^}]*\}|[*?]/g, '').replace(/[._-]+(?=\.|$)/g, '').replace(/\.[^.]*$/, '');
function outFileSelect(cur, attr, title) {  // stdout, stderr and the output files (a file of before: as it is)
  const outs = ((app.runForm && app.runForm.outputs) || []).filter(o => (o.path || '').trim()).map(o => [(o.name || '').trim() || o.path.trim(), o.path.trim()]);
  const opts = [['stdout', ''], ['stderr', ''], ...outs.map(([n, p]) => [n, n === p ? '' : p])];
  cur = cur || 'stdout';
  if (!opts.some(o => o[0] === cur)) opts.push([cur, (o => o ? `the path of ${o[0]}` : 'not an output file')(outs.find(o => o[1] === cur))]);
  return `<select ${attr} class="mono" title="${esc(title)}">${opts.map(([n, p]) => `<option value="${esc(n)}" ${n === cur ? 'selected' : ''}>${esc(n)}${p ? ' — ' + esc(p) : ''}</option>`).join('')}</select>`;
}
function runDirHtml() {  // (where a run's files are: its directory on the machine)
  const d = app.runPrev && app.runPrev.run_dir;
  return d ? `for the run of the preview: <code>${esc(d)}</code>` : '<code>&lt;root&gt;/studies/NAME/runs/MACHINE/POINT/rN</code> on the machine';
}
// a computed value in the run of the preview: its value, or what is wrong with it (red)
function computedValHtml(n) {
  const p = app.runPrev, x = ((p && p.placeholders) || []).find(q => q.name === n);
  const errs = p ? [...(p.error ? [p.error] : []), ...(p.problems || [])].filter(e => n && e.includes(`computed value ${n} `)) : [];
  if (errs.length) return `<span class="bad" title="${esc(errs.join('\n'))}">✗ ${esc(errs[0].replace(/^.*?computed value \S+ = .*?: /, ''))}</span>`;
  return x ? `<span class="meta mono" title="its value in the run of the preview${p.pick ? ` (${esc(p.pick.slug)} on ${esc(p.pick.target)})` : ''}">= ${esc(x.value)}</span>` : '';
}
document.addEventListener('input', ev => {  // (a value's ranges: what they give, as typed)
  const t = ev.target;
  if (!t.matches || !t.matches('[data-srow="axes"] [data-r="values"]')) return;
  const n = t.parentElement.querySelector('[data-rng]'), h = rangeNoteHtml(t.value);
  if (n && n.innerHTML !== h) n.innerHTML = h;
});
export function updatePreviewParts() {
  document.querySelectorAll('[data-srow="computed"]').forEach(r => { const e = r.querySelector('[data-cval]'), n = r.querySelector('[data-r="name"]'); if (e && n) e.innerHTML = computedValHtml(n.value.trim()); });
  const cps = document.querySelectorAll('[data-callprev]');  // (the values the preview's runs have)
  if (cps.length) { const ff = readStudyForm(), us = ff.uses.filter(u => u.as === 'script'); cps.forEach((e, i) => { if (us[i]) e.innerHTML = callPreviewHtml(us[i], ff); }); }
  document.querySelectorAll('[data-rundir]').forEach(e => { e.innerHTML = runDirHtml(); });
  document.querySelectorAll('[data-srcfile]').forEach(e => {  // (the path as typed now)
    const inp = e.closest('[data-srow]').querySelector('[data-r=file]');
    e.innerHTML = srcCheckHtml(inp ? inp.value : e.dataset.srcfile);
  });
  for (const [id, fn] of [['#sf-preview', previewHtml], ['#sf-ph', () => placeholdersHtml(readStudyForm())], ['#sf-points', pointsHtml], ['#sf-summary', summaryHtml], ['#sf-profwarn', profWarnHtml]]) { const e = $(id); if (e) e.innerHTML = fn(); }
  markFields();
}
export function schedulePreview(ms = 700) {
  clearTimeout(runPrevTimer);
  runPrevTimer = setTimeout(loadPreview, ms);
}
export async function loadPreview() {
  if (!$('#study-form') || !app.runForm) return;
  const f = readStudyForm(), body = {name: app.runNew ? null : app.runSel, location: app.runLoc, form: f, pick: app.runPrevPick};
  runPrevBusy = true;
  const sent = JSON.stringify(body);
  try { app.runPrev = await api('/api/studies/preview', body); }
  catch (e) { app.runPrev = {error: e.message, runs: []}; }
  runPrevBusy = false;
  if (JSON.stringify({name: app.runNew ? null : app.runSel, location: app.runLoc, form: readStudyForm(), pick: app.runPrevPick}) !== sent) return schedulePreview(300);
  updatePreviewParts();
}
export async function testScript(btn) {
  runTestBusy = true; app.runTest = null; updatePreviewParts();
  try { app.runTest = await api('/api/studies/test', {name: app.runNew ? null : app.runSel, location: app.runLoc, form: readStudyForm(), pick: app.runPrevPick || (app.runPrev && app.runPrev.pick)}); }
  catch (e) { app.runTest = {ok: false, text: e.message}; }
  runTestBusy = false; updatePreviewParts();
}
// a build's state in words: building (its progress), failed (why), built (when, warnings, why stale), not built
export function buildInfo(b) {
  const act = (b.active || [])[0], ok = b.ok, last = b.last, failed = last && ['failed', 'cancelled', 'skipped'].includes(last.state) && (!ok || last.id > ok.id);
  return act ? `${act.state === 'running' ? esc(progText(act.progress) || 'building') : esc(act.state)} <span class="meta">build ${act.id}</span>`
    : failed ? `<span class="bad">${esc(last.error || last.state)}</span> <span class="meta">build ${last.id}</span>`
    : ok ? `<span class="meta">build ${ok.id} · ${ago(ok.finished)}</span> ${warnChip(ok)}${b.state === 'stale' && (b.reasons || []).length ? ` <span class="why">${esc(b.reasons.join(', '))}</span>` : ''}`
    : b.error ? `<span class="bad">${esc(b.error)}</span>` : '<span class="meta">not built yet</span>';
}
// the builds the form's runs need (tab Build): their state, Build (all, or one), a log each
const runBuildsIntro = f => (f.uses || []).some(u => USE_KIND[u.as] && USE_KIND[u.as][1] === 'build')
  ? 'one per combination of the values used at compile time (and per commit, for branches)' : 'no value is used at compile time, so one build per machine';
export const buildKey = b => (b.code || '') + '\u0000' + b.target + '\u0000' + b.variant;
const BUILD_BUSY = ['queued', 'starting', 'running'];
function buildsHtml() {
  const o = app.runBuilds.out;
  if (!o) return `<p class="meta${app.runBuilds.busy ? ' pulse' : ''}">${app.runBuilds.busy ? 'looking…' : ''}</p>`;
  if (o.error) return `<div class="banner err">${esc(o.error)}</div><button class="small" data-sbreload>Look again</button>`;
  const bs = o.builds || [], todo = bs.filter(b => !['up to date', ...BUILD_BUSY].includes(b.state) && !b.error);
  const n = s => bs.filter(b => b.state === s).length;
  const head = `<div class="row" style="margin:6px 0">
    <button class="primary${app.runBuilds.busy ? ' busy' : ''}" data-sbuild ${todo.length && !app.runBuilds.busy ? '' : 'disabled'} title="Build what is not up to date (with the codes it needs)">${todo.length ? `Build ${todo.length === bs.length ? 'all' : 'the rest'} (${todo.length})` : bs.some(b => (b.active || []).length) ? 'Building…' : 'All built'}</button>
    <button class="small" data-sbreload title="Look at the state again">Refresh</button>
    <span class="meta">${bs.length} build${bs.length !== 1 ? 's' : ''}: ${[['up to date', 'up to date'], ['running', 'building'], ['queued', 'queued'], ['stale', 'stale'], ['failed', 'failed'], ['never built', 'not built']].map(([s, l]) => n(s) ? `${n(s)} ${l}` : '').filter(Boolean).join(', ') || '–'}${o.compile.length ? ` · compile-time values: ${o.compile.map(x => `<code>${esc(x)}</code>`).join(', ')}` : ''}</span></div>`;
  if (!bs.length) return head + `<p class="meta">No builds: ${o.problems && o.problems.length ? errHtml(o.problems[0]) : 'no runs yet (choose a code and machines)'}.</p>`;
  const cols = o.compile.length ? o.compile : [], multi = (o.codes || []).length > 1;
  const vcol = bs.some(b => (b.base || 'default') !== 'default');  // (a variant other than default: which one each build is)
  const row = b => {
    const info = buildInfo(b), code = b.code || o.code;
    const base = b.base || 'default', href = `#${esc(code)}${base !== 'default' ? ':' + esc(base) : ''}@${esc(b.target.replace('%', '%25'))}`;
    return `<tr>${multi ? `<td class="mono">${esc(code)}</td>` : ''}${vcol ? `<td class="mono">${esc(base)}</td>` : ''}<td>${esc(b.target)}</td>${cols.map(c => `<td class="mono">${esc(b.values[c] ?? '')}</td>`).join('')}<td title="${esc(b.label || '')}">${buildBadge(b.state, code, b.target, b.variant, b.reasons)} ${info}</td><td class="num">${b.runs}</td>
      <td class="row" style="gap:4px;flex-wrap:nowrap">${!['up to date', ...BUILD_BUSY].includes(b.state) && !b.error ? `<button class="small" data-sbuild1="${esc([b.target, b.variant, b.code].map(x => encodeURIComponent(x)).join(' '))}">Build</button>` : ''}
        <a class="small" href="${href}" target="_blank" title="The build view of ${esc(code)}${base !== 'default' ? ':' + esc(base) : ''} on ${esc(b.target)} (a new tab: this form stays): its builds for studies are listed in its detail">build view ↗</a></td></tr>`;
  };
  return head + `<table class="runs"><tr>${multi ? '<th>code</th>' : ''}${vcol ? '<th>variant</th>' : ''}<th>machine</th>${cols.map(c => `<th>${esc(c)}</th>`).join('')}<th>state</th><th class="num">runs</th><th></th></tr>${bs.map(row).join('')}</table>`
    + (o.problems && o.problems.length ? `<div class="banner warn" style="margin-top:6px">${itemsHtml(o.problems, errHtml, 4)}</div>` : '');
}
export async function loadBuilds(build = null) {  // build: [[target, instance]] to build, or [] (all that are not up to date)
  if (!$('#study-form') || !app.runForm) return;
  clearTimeout(app.runBuilds.timer);
  const f = readStudyForm(), body = {name: app.runNew ? null : app.runSel, location: app.runLoc, form: f};
  app.runBuilds.busy = true; updateBuildParts();
  try {
    app.runBuilds.out = await api(build ? '/api/studies/build' : '/api/studies/builds', build ? {...body, only: build.length ? build : null} : body);
    if (build) toast(app.runBuilds.out.requested.length ? `${app.runBuilds.out.requested.length} build${app.runBuilds.out.requested.length > 1 ? 's' : ''} started` : 'Nothing to build');
  } catch (e) { app.runBuilds.out = {error: e.message}; }
  app.runBuilds.busy = false; app.runBuilds.sent = JSON.stringify(f);
  updateBuildParts();
  const busy = (app.runBuilds.out.builds || []).some(b => (b.active || []).length);
  if (busy) app.runBuilds.timer = setTimeout(() => { if ($('#study-form') && ['build', 'script', 'summary'].includes(app.runFormTab)) loadBuilds(); }, 4000);
}
function updateBuildParts() {
  const e = $('#sf-builds'); if (e) e.innerHTML = buildsHtml();
  const p = $('#sf-progs'); if (p) p.innerHTML = progsHtml();
  const s = $('#sf-summary'); if (s && app.runFormTab === 'summary') s.innerHTML = summaryHtml();
  autoPrograms();
}
// several builds (codes, variants): whose programs are shown (the switcher; default the first of the job script shown)
const progsBuild = () => { const f = app.runForm || {}, ids = buildIds(f); return ids.length < 2 ? null : ids.includes(app.runProgs.build) ? app.runProgs.build : (curUnit(f).builds || [])[0] || ids[0]; };
// the build of the run picked in the preview (from tab Build), and whether its programs can be looked at
function pickedBuild() {
  const o = app.runBuilds.out, p = app.runPrev;
  if (!o || !o.builds || !p || !p.pick || !p.runs) return null;
  const r = p.runs.find(x => x.target === p.pick.target && x.slug === p.pick.slug && x.rep === p.pick.rep), want = progsBuild();
  if (!want) return r ? o.builds.find(b => b.target === r.target && b.variant === r.instance) || null : null;
  // (several builds: the one switched to, on the picked run's machine, of its run if it has it)
  const [c, v] = want.split(':'), bs = o.builds.filter(b => (b.code || o.code) === c && (b.base || 'default') === v);
  const here = r ? bs.filter(b => b.target === r.target) : [];
  return here.find(b => r && String(r.instance || '').includes(b.variant)) || here[0] || bs[0] || null;
}
export function autoPrograms() {  // (the job script tab: once its build is done, its programs, without a click)
  const b = pickedBuild();
  if (app.runFormTab !== 'script' || !b || !b.ok || app.runProgs.busy || (b.active || []).length) return;
  const key = buildKey(b) + '\u0000' + b.ok.id;
  if (app.runProgs.key !== key) { app.runProgs.key = key; lookPrograms(); }
}
// the programs the build has (on its machine): chips that write {prefix}/bin/app into the job script
function progsHtml() {
  const pb = pickedBuild(), act = pb && (pb.active || [])[0];
  const wait = !pb ? '' : act ? `<div class="meta pulse" style="margin-top:6px">Waiting for the build of this run (${esc(act.state === 'running' ? progText(act.progress) || 'building' : act.state)}, build ${act.id}): its programs then show here.</div>`
    : !pb.ok ? `<div class="meta" style="margin-top:6px">The build of this run is not built yet: <a data-sftab="build">Build</a> it to see its programs here.</div>` : '';
  const ids = buildIds(app.runForm || {}), cur = progsBuild();
  const sw = ids.length > 1 ? `<div class="row" style="margin-top:6px;gap:6px"><span class="meta">the build of</span><span class="segs" style="margin-bottom:0">${ids.map(x => `<a class="${x === cur ? 'on' : ''}" data-sprogb="${esc(x)}" title="the programs of ${esc(x)}">${esc(x)}</a>`).join('')}</span></div>` : '';
  if (wait && !app.runProgs.out) return sw + wait;
  const o = app.runProgs.out;
  const head = sw + `<div class="row" style="margin-top:6px"><button class="small${app.runProgs.busy ? ' busy' : ''}" data-sprogs ${app.runProgs.busy ? 'disabled' : ''} title="Look on the machine what the build has installed (what a study's snapshot takes)">${o ? 'Look again' : 'Programs in the build'}</button>
    <span class="meta">${o && !o.error ? `${esc(o.instance)} on ${esc(o.target)}` : 'what is in {prefix} of the build on the machine: a click writes it into the job script'}</span></div>`;
  if (!o) return head + wait;
  if (o.error) return head + wait + `<div class="banner err" style="margin:6px 0 0">${esc(o.error)}</div>`;
  // (the placeholder in the job script shown: in a run group's, the code's, or the build's when it has several there)
  const u = curUnit(app.runForm || {}), [bc] = (cur || '').split(':');
  const phOf = ph => !cur || u.group === undefined || !u.builds.includes(cur) ? ph : u.builds.filter(x => x.split(':')[0] === bc).length > 1 ? `${cur}.${ph}` : `${bc}.${ph}`;
  const place = p0 => {
    const p = {...p0, ph: phOf(p0.ph)};
    if (!p.exists) return `<div class="meta">${esc(p.of)}: <code>{${p.ph}}</code> is not there yet (<code>${esc(p.path)}</code>): not built yet</div>`;
    if (!p.files) return `<div class="banner warn" style="margin:6px 0 0">${esc(p.of)}: <code>{${p.ph}}</code> is empty (<code>${esc(p.path)}</code>). ${p0.ph === 'prefix'
      ? 'The install step puts nothing there, so a study has nothing to run: let it copy into <code>{prefix}</code> (<code>mkdir -p {prefix}/bin; cp app {prefix}/bin/</code>), or leave it out (then studies run <code>{build}</code>): Configuration → the code → install.' : ''}</div>`;
    return `<div style="margin-top:4px"><span class="meta">${esc(p.of)}, in <code>{${p.ph}}</code>${p.programs.length ? '' : `: ${p.files} files, none executable`}:</span> ${p.programs.map(r => `<code class="phchip" data-ins="{${p.ph}}/${esc(r)}" title="write {${p.ph}}/${esc(r)} into the job script">${esc(r)}</code>`).join(' ')}</div>`;
  };
  const built = o.places.filter(p => p.exists), shown = built.length ? [built[0]] : o.places;
  return head + wait + shown.map(place).join('') + (o.install_step ? '' : '<div class="meta">The code has no install step: a study runs its build directory, <code>{build}</code>.</div>');
}
export async function lookPrograms() {
  app.runForm = readStudyForm();
  app.runProgs.busy = true; const box = $('#sf-progs'); if (box) box.innerHTML = progsHtml();
  try { app.runProgs.out = await api('/api/studies/programs', {name: app.runNew ? null : app.runSel, location: app.runLoc, form: app.runForm, pick: app.runPrevPick || (app.runPrev && app.runPrev.pick), build: progsBuild()}); }
  catch (e) { app.runProgs.out = {error: e.message}; }
  app.runProgs.busy = false; const b2 = $('#sf-progs'); if (b2) b2.innerHTML = progsHtml();
}
export function insertIntoScript(text) {  // (at the cursor of the job script, else at its end)
  const el = $('[data-s=script]');
  if (!el) return;
  const s = document.activeElement === el || app.runLastField === el ? (el.selectionStart ?? el.value.length) : el.value.length, e = app.runLastField === el ? (el.selectionEnd ?? s) : s;
  el.value = el.value.slice(0, s) + text + el.value.slice(e);
  el.focus(); el.selectionStart = el.selectionEnd = s + text.length;
  el.dispatchEvent(new Event('input', {bubbles: true}));
}
export function insertPlaceholder(name, el = app.runLastField) {
  const text = `{${name}}`;
  if (!el || !document.body.contains(el)) {
    try { navigator.clipboard.writeText(text); toast(`${text} copied: paste it where it goes`); } catch { toast(text); }
    return;
  }
  const s = el.selectionStart ?? el.value.length, e = el.selectionEnd ?? s;
  el.value = el.value.slice(0, s) + text + el.value.slice(e);
  el.focus(); el.selectionStart = el.selectionEnd = s + text.length;
  el.dispatchEvent(new Event('input', {bubbles: true}));
}
export async function saveStudy(btn) {
  app.runForm = readStudyForm();
  btn.disabled = true; btn.classList.add('busy');
  try {
    const r = app.runNew ? await api('/api/studies', {location: app.runLoc, form: app.runForm, restore: app.runRestore, restore_of: app.runRestoreOf})
      : await api(`/api/study/${encodeURIComponent(app.runSel)}/form`, {form: app.runForm, restore: app.runRestore});
    const created = app.runNew;
    app.runFormDirty = false; app.runFormErr = null; app.runNew = false;
    toast(created ? `Study ${r.name} created: ${r.path.replace(/\/[^/]*$/, '')}` : 'Saved');
    if (created) app.runTab = 'runs';
    if (r.name !== app.runSel) { location.hash = '#/runs/' + r.name; return; }
    await loadStudyForm();
    return loadRun(true);
  } catch (e) { app.runFormErr = e.message; renderRunInnerKeep(); const ed = $('#study-form'); if (ed) ed.scrollIntoView({block: 'start'}); }
}
wireRunList();
wireVerify();
wireRunView();

fromHash();
app.lastHash = location.hash;
window.addEventListener('hashchange', () => {
  if (view === 'config' && cfgChanged() && !confirm('Discard the changes you have not saved?')) { history.replaceState(null, '', app.lastHash); return; }
  if (view === 'run' && (formDirty() || postDirty()) && !confirm('Discard the changes you have not saved?')) { history.replaceState(null, '', app.lastHash); return; }
  app.lastHash = location.hash;
  fromHash();
  if (view === 'config') { app.cfgShown = null; loadConfig(); } else if (view === 'run') loadRun(true); else refresh();
});
if (view === 'config') loadConfig();
if (view === 'run') loadRun(true);

let lastVersion = null;
export async function refresh() {
  try {
    state = await api('/api/state?' + q({seen: JSON.stringify(rseen || {})}));
  } catch (e) {
    $('#banner').innerHTML = `<div class="banner err">${esc(e.message)} — is shipyard serve running?</div>`;
    return;
  }
  renderConns();
  if (hashOpen) { fromHash(); setHash(); }
  renderNav();
  const settled = settle();
  if (view === 'run') return loadRun();
  if (view !== 'builds') return;
  renderMatrix(); renderRecent();
  if (settled && app.sel && app.cellData) renderDetail();
  if (app.sel && (state.version !== lastVersion || !app.cellData)) await loadCell();
  else if (app.sel && app.tab === 'log') pollLog();
  lastVersion = state.version;
}
// Updates: the server says when something changed (server-sent events, /api/events), and the page then fetches
// it; a refresh asked for while one is under way runs once after it. Polled as well, slowly (clocks, a clone's
// files) or, while the events do not come through, every 2.5 s. A hidden page neither listens nor polls.
let refreshing = null, refreshAgain = false, events = null, eventsOk = false, lastRefresh = 0;
export function refreshSoon() {
  if (refreshing) { refreshAgain = true; return; }
  lastRefresh = Date.now();
  refreshing = refresh().finally(() => { refreshing = null; if (refreshAgain) { refreshAgain = false; refreshSoon(); } });
}
function listen() {
  if (events || document.hidden || typeof EventSource === 'undefined') return;
  events = new EventSource('/api/events');
  events.onmessage = () => { eventsOk = true; refreshSoon(); };
  events.onerror = () => { eventsOk = false; };  // (it connects again by itself; polled meanwhile)
}
function unlisten() { if (events) { events.close(); events = null; eventsOk = false; } }
document.addEventListener('visibilitychange', () => { if (document.hidden) unlisten(); else { listen(); refreshSoon(); } });
refreshSoon();
listen();
setInterval(() => { if (!document.hidden && Date.now() - lastRefresh >= (eventsOk ? 10000 : 2400)) refreshSoon(); }, 2500);
document.documentElement.dataset.ready = '';  // (the page is up: #boot hidden, tests wait for it)
