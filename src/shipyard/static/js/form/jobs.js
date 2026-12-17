// Build targets, job scripts, profiling, shared dirs; the study's builds and programs; saving the study (Ctrl/Cmd+S too)
import {app} from '../app.js';
import {progText, warnChip} from '../builds/detail.js';
import {buildBadge} from '../history.js';
import {shortcut} from '../lib/keys.js';
import {buildMsgT, buildT, cT, reasonText, tT} from '../lib/names.js';
import {paint} from '../lib/paint.js';
import {toast, toastError} from '../lib/toast.js';
import {$, CHANGED, agoT, api, asBtn, esc, fmtBytes, foldBtn, itemsHtml, shPath} from '../lib/util.js';
import {comboHtml, fieldRow} from '../lib/widgets.js';
import {go, view} from '../nav.js';
import {loadRun, loadStudyForm, runMeta} from '../runs/study.js';
import {renderRun, renderRunInnerKeep} from '../runs/view.js';
import {buildIds, curUnit, errHtml, formCodes, formRuns, sfld, sselect, tasksHint} from './fields.js';
import {hadOf, renamedOf} from './had.js';
import {USE_KIND} from './model.js';
import {phBadText} from './phcheck.js';
import {formDirty, readStudyForm} from './read.js';
import {summaryHtml} from './summary.js';
// --- only some targets of the code built (build_target): its build target command, {build_target} the targets
// "List of targets to build": a field (a combo of the targets found) per code of the study
export function buildTargetHtml(f) {
  const fc = formCodes(f), multi = fc.length > 1;
  const field = (code, i) => {
    const val = multi ? (f.build_targets || {})[code] || '' : f.build_target || '';
    const c = (runMeta.codes || {})[code] || {}, tf = c.targets_found || {}, seen = new Set(), opts = [];
    for (const [list, label] of [[c.build_targets, 'its configuration'], [tf.listed, 'build directory'], [tf.make, 'Makefile'], [tf.cmake, 'CMake files']])
      for (const x of list || []) if (!seen.has(x)) { seen.add(x); opts.push([x, label]); }
    const warn = val.trim() && !c.build_target ? `<div class="banner warn" style="margin-top:6px">${esc(cT(code))} has no <i>build target</i> command (Configuration → ${esc(cT(code))} → build target, with <code>{build_target}</code>, e.g. <code>make -j {jobs} {build_target}</code>): its builds would fail. Add it there, or build everything (empty).</div>` : '';
    const label = multi ? `List of targets to build<div class="meta mono">${esc(cT(code))}</div>` : 'List of targets to build';
    return sfld(label, 'build_target', val, {
      html: comboHtml(`sf-build-target-${i}`, val, opts, (c.targets || []).length ? `the code's: ${c.targets.join(' ')} (empty), or pick or type targets` : c.build_target ? 'everything (empty), or pick or type targets' : 'everything (the code has no build target command)', true,
                      {attrs: multi ? `data-btcode="${esc(code)}"` : 'data-s="build_target"', full: true}) + warn,
      hint: `${multi ? `the targets the runs of ${esc(cT(code))} need` : 'the targets of the code the runs need'}, e.g. the one program they run: much faster than building everything. Empty: as the code builds (everything, or its own build only these targets). They replace the code's; such a build has no install step unless the code has an install target. ${opts.length ? `${opts.length} targets of ${esc(cT(code))} to pick from (▾, or type to search; several separated by spaces).` : c.build_target ? `Configuration → ${esc(cT(code))} → targets, or its <i>list targets</i> command, gives targets to pick from.` : ''}${i === fc.length - 1 ? ` A build of some targets is a build of its own (its install: the code's <i>install target</i>, else its install).` : ''}`});
  };
  return `<div class="fields">${fc.map(field).join('')}</div>`;
}
// --- the study's run settings on one machine ([on."M"], [on."M%E"]): over the configuration's and the job script's
const ON_SCRIPT_WIDE = ['--account', '-A', '--partition', '-p', '--qos', '-q', '--constraint', '-C', '--reservation', '--clusters', '-M'];
// the job script's #SBATCH options that every machine gets (an account, a partition …): fine with one machine
export function onScriptWide(f) {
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
export const profCommand = pr => ((pr && pr.command) || '').trim() || (PROFILERS[(pr || {}).tool] || [])[1] || '';
export function profIsHtml(pr) {
  const c = profCommand(pr);
  return c ? `<code>{profile}</code> in the job script is, in ${(pr.runs || 'first') === 'all' ? 'every run' : 'repeat 1 (empty in the other repeats)'}:<pre class="mono profis">${esc(c)}</pre>`
    : '<code>{profile}</code>: the command above, once there is one';
}
export const profOf = k => app.runProf[k] || (app.runProf[k] = {busy: false, out: null});
export const jobsOf = f => (f && f.jobs) || [];
export const jobMachines = (f, k) => k ? (jobsOf(f)[k - 1] || {}).machines || [] : (f.targets || []).filter(t => !jobsOf(f).some(j => (j.machines || []).includes(t)));
export const jobProfiles = f => [f.profile || {}, ...jobsOf(f).map(j => j.profile || {})];
export function jobPickHtml(f, k) {  // (the machines of job script k: ticking one takes it from the job script that has it)
  const own = jobMachines(f, k), owner = t => { const i = jobsOf(f).findIndex(j => (j.machines || []).includes(t)); return i + 1; };
  return `<details class="jpick" data-job="${k}" ${app.jobPickOpen === k ? 'open' : ''}><summary>for ${own.length ? own.map(t => `<b>${esc(tT(t))}</b>`).join(', ') : `<span class="meta">${k ? 'no machine yet: choose' : 'no machine: each has a job script of its own below'}</span>`}</summary><div class="jpick-list notform">${(f.targets || []).map(t => {
    const mine = own.includes(t), o = owner(t);
    return `<label><input type="checkbox" data-jm="${esc(t)}" data-job="${k}" ${mine ? 'checked' : ''} ${!k && mine ? 'disabled title="Tick it in another job script to give it one of its own"' : ''}> ${esc(tT(t))}${!mine ? ` <span class="meta">(now job script ${o + 1})</span>` : ''}</label>`; }).join('')}</div></details>`;
}
export const jobIsOpen = (f, k) => !jobsOf(f).length || !!app.jobOpen[k];
export const jobCaret = (f, k) => `<a${foldBtn(jobIsOpen(f, k), `job script ${k + 1}`)} class="jcaret" data-jtoggle="${k}" title="Open or close job script ${k + 1}">${jobIsOpen(f, k) ? '▾' : '▸'}</a>`;
export function jobToggle(k, open) {  // (without drawing the form anew: its fields stay as they are)
  const b = $(`#study-form [data-jbody="${k}"]`); if (!b) return;
  open = open ?? b.hidden; app.jobOpen[k] = open; b.hidden = !open;
  const c = $(`#study-form a.jcaret[data-jtoggle="${k}"]`); if (c) { c.textContent = open ? '▾' : '▸'; c.setAttribute('aria-expanded', open); }
}
export function jobCardsHtml(f) {  // (the job scripts of some machines: [[job]], each its script, tasks and profiling)
  const cards = jobsOf(f).map((j, i) => { const k = i + 1;
    return `<div class="jcard" data-jcard="${k}"><div class="row jhead">${jobCaret(f, k)}<b class="jtitle" data-jtoggle="${k}">Job script ${k + 1}</b>${jobPickHtml(f, k)}<button class="small" data-jdel="${k}" style="margin-left:auto" title="Its machines take job script 1 again">✕ Remove</button></div>
      <div class="jbody" data-jbody="${k}" ${jobIsOpen(f, k) ? '' : 'hidden'}><textarea data-j="script" data-lang="sh" data-hlmark="study" class="mono" rows="${Math.max(8, Math.min(30, (j.script || '').split('\n').length + 2))}" spellcheck="false">${esc(j.script || '')}</textarea>
      <div class="fielderr" data-phbad>${esc(phBadText(j.script))}</div>
      <div class="fields" style="margin-top:8px">${fieldRow('tasks per run', `<input type="text" data-j="tasks" class="mono" value="${esc(j.tasks || '')}" spellcheck="false" placeholder="${esc(tasksHint(f))}">`, '<div class="hint">as in job script 1, for these machines</div>')}</div>
      ${profileHtml(f, k)}</div></div>`; }).join('');
  return cards;
}
export function jobAddHtml(f) {  // (another job script, for machines chosen: at the top of the tab, beside Example)
  return (f.targets || []).length > 1 ? `<button class="small" data-jadd title="Another job script, for machines you choose (e.g. one that needs other #SBATCH options, modules or a profiler): they then no longer use job script 1">+ Job script for other machines</button>` : '';
}
export let runShared = {busy: false, out: null, study: null};  // (the study's shared directories on its machines: Repeats)
export function sharedHtml() {
  const o = runShared.study === app.runSel ? runShared.out : null;
  if (!o) return '';
  if (o.error) return `<div class="banner err" style="margin:6px 0 0">${esc(o.error)}</div>`;
  const kb = k => fmtBytes(k * 1024);
  return o.machines.map(m => `<div style="margin-top:6px"><b>${esc(tT(m.machine))}</b> <span class="meta mono">${esc(shPath(m.dir))}</span>
    ${m.error ? `<div class="bad">${esc(m.error)}</div>` : !m.dirs.length ? '<div class="meta">none yet</div>'
      : `<div class="mono" style="font-size:12.5px">${m.dirs.map(d => `<label style="display:block;padding-left:${(d.depth - 1) * 18}px"><input type="checkbox" data-shsel="${esc(m.machine)}" value="${esc(d.path)}"> ${esc(shPath(d.path.split('/').pop()))} <span class="meta">${kb(d.kb)}</span></label>`).join('')}</div>
      <button class="small danger" data-shdel="${esc(m.machine)}" title="Delete the directories ticked on ${esc(tT(m.machine))} (a directory with all in it)">Delete ticked</button>`}</div>`).join('');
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
export function profileHtml(f, k = 0) {  // (of job script k: 0 the first, k the k-th of [[job]]; its fields data-j in its card)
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
      ${T[3] ? `<li>The reports (<code>${T[3]}</code>) are copied back with the run's outputs, into the study's <code>runs/MACHINE/POINT/ID/</code>: open them with ${PROF_OPEN[tool] || 'the tool'} on your computer.</li>` : '<li>Its reports: add them as <a role="button" tabindex="0" data-sftab="outputs">output files</a> to have them in the study\'s directory.</li>'}
      ${tool === 'nsys' ? '<li>Long runs: limit it, e.g. <code>--duration=60</code>, or <code>--capture-range=cudaProfilerApi</code> with cudaProfilerStart/Stop in the code; <code>--trace=cuda,nvtx</code> alone keeps reports small.</li>' : ''}
      ${tool === 'ncu' ? '<li>Nsight Compute replays each kernel many times: choose a few, e.g. <code>--kernel-name regex:solve --launch-skip 10 --launch-count 3</code>, and profile a small run (one rank).</li>' : ''}
      ${tool === 'rocprofv3' ? '<li>The command ends in <code>--</code> (the program follows). <code>-d rocprof/%h.%p</code>: a directory per host and process, so each MPI rank its own. Less: <code>--kernel-trace --stats</code> alone; more: <code>--sys-trace</code> (HSA too). Before ROCm 6.2: the older <code>rocprof</code> (another tool).</li>' : ''}
      ${tool === 'rocprof-sys' ? '<li>The command ends in <code>--</code>. With MPI the sampler (<code>rocprof-sys-sample</code>) is the one to use: instrumenting at run time (<code>rocprof-sys-instrument</code>) can conflict with how MPI starts the ranks. Its settings: <code>ROCPROFSYS_*</code> variables in <i>setup</i> (e.g. <code>export ROCPROFSYS_USE_PID=ON</code> for a file per process).</li>' : ''}
      ${tool === 'rocprof-compute' ? '<li>It runs the program once per group of counters (many times): profile a short run, and a few kernels (<code>-k NAME</code>). With MPI each rank its own directory under <code>workloads/profile/</code>.</li>' : ''}
      ${tool === 'custom' ? '<li>Examples: <code>perf record -o perf.data --</code>, <code>vtune -collect hotspots -r vtune --</code>, the older ROCm <code>rocprof --hip-trace -d rocprof</code>. A report per rank: a name per process, as the tool has it.</li>' : ''}
      <li>The tool has to be on the compute nodes: load it in <i>setup</i> (e.g. <code>${esc(T[2])}</code>; ${tool.startsWith('roc') ? 'it comes with ROCm: <code>module load rocm</code>, or the machine\'s own module' : 'on some machines it comes with <code>cudatoolkit</code> or the NVIDIA HPC SDK'}). <b>Check on the machines</b> looks for it on a login node, in the environment a profiled run has (in its uenv, if it runs in one).</li></ul></div></details>` : ''}`;
  return k ? html.replace(/ data-s="/g, ' data-j="') : html;
}
export const profWarnHtml = () => app.runPrev && (app.runPrev.warnings || []).length ? `<div class="banner warn" style="margin-top:6px">${itemsHtml(app.runPrev.warnings, errHtml)}</div>` : '';
function profCheckHtml(k = 0) {
  const o = profOf(k).out;
  if (!o) return '';
  if (o.error) return `<div class="banner err" style="margin:6px 0 0">${errHtml(o.error)}</div>`;
  return `<div style="margin-top:6px">${o.results.map(r => `<div>${r.ok ? '<span class="good">✓</span>' : '<span class="bad">✗</span>'} <b>${esc(tT(r.target))}</b>: ${r.ok ? `<code>${esc(shPath(r.path))}</code> <span class="meta">${esc(r.version)}</span>`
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
// a build's state in words: building (its progress), failed (why), built (when, warnings, why stale), not built
export function buildInfo(b) {
  const act = (b.active || [])[0], ok = b.ok, last = b.last, failed = last && ['failed', 'cancelled', 'skipped'].includes(last.state) && (!ok || last.id > ok.id);
  return act ? `${act.state === 'running' ? esc(progText(act.progress) || 'building') : esc(act.state)} <span class="meta">build ${act.id}</span>`
    : failed ? `<span class="bad">${esc(last.error || last.state)}</span> <span class="meta">build ${last.id}</span>`
    : ok ? `<span class="meta">build ${ok.id} · ${agoT(ok.finished)}</span> ${warnChip(ok)}${b.state === 'stale' && (b.reasons || []).length ? ` <span class="why">${esc(b.reasons.map(reasonText).join(', '))}</span>` : ''}`
    : b.error ? `<span class="bad">${esc(buildMsgT(b.error))}</span>` : '<span class="meta">not built yet</span>';
}
// the builds the form's runs need (tab Build): their state, Build (all, or one), a log each
export const runBuildsIntro = f => (f.uses || []).some(u => USE_KIND[u.as] && USE_KIND[u.as][1] === 'build')
  ? 'one per combination of the values used at compile time (and per commit, for branches)' : 'no value is used at compile time, so one build per machine';
const buildKey = b => (b.code || '') + '\u0000' + b.target + '\u0000' + b.variant;
const BUILD_BUSY = ['queued', 'starting', 'running'];
export function buildsHtml(f = app.runForm) {
  const o = app.runBuilds.out;
  if (!o && !formRuns(f)) return '<p class="meta">No builds: no runs yet (choose a code and machines).</p>';
  if (!o) return `<p class="meta${app.runBuilds.busy ? ' pulse' : ''}">${app.runBuilds.busy ? 'looking…' : ''}</p>`;
  if (o.error) return `<div class="banner err">${errHtml(o.error)}</div><button class="small" data-sbreload>Look again</button>`;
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
    return `<tr>${multi ? `<td class="mono">${esc(cT(code))}</td>` : ''}${vcol ? `<td class="mono">${esc(base)}</td>` : ''}<td>${esc(tT(b.target))}</td>${cols.map(c => `<td class="mono">${esc(b.values[c] ?? '')}</td>`).join('')}<td title="${esc(b.label || '')}">${buildBadge(b.state, code, b.target, b.variant, b.reasons)} ${info}</td><td class="num">${b.runs}</td>
      <td class="row" style="gap:4px;flex-wrap:nowrap">${!['up to date', ...BUILD_BUSY].includes(b.state) && !b.error ? `<button class="small" data-sbuild1="${esc([b.target, b.variant, b.code].map(x => encodeURIComponent(x)).join(' '))}">Build</button>` : ''}
        <a class="small" href="${href}" target="_blank" title="The build view of ${esc(cT(code))}${base !== 'default' ? ':' + esc(base) : ''} on ${esc(tT(b.target))} (a new tab: this form stays): its builds for studies are listed in its detail">build view ↗</a></td></tr>`;
  };
  return head + `<table class="runs"><tr>${multi ? '<th>code</th>' : ''}${vcol ? '<th>variant</th>' : ''}<th>machine</th>${cols.map(c => `<th>${esc(c)}</th>`).join('')}<th>state</th><th class="num">runs</th><th></th></tr>${bs.map(row).join('')}</table>`
    + (o.problems && o.problems.length ? `<div class="banner warn" style="margin-top:6px">${itemsHtml(o.problems, errHtml, 4)}</div>` : '');
}
export async function loadBuilds(build = null) {  // build: [[target, instance]] to build, or [] (all that are not up to date)
  if (!$('#study-form') || !app.runForm) return;
  clearTimeout(app.runBuilds.timer);
  const f = readStudyForm(), body = {name: app.runNew ? null : app.runSel, location: app.runLoc, form: f};
  if (!formRuns(f)) { app.runBuilds.out = null; return updateBuildParts(); }  // (nothing to ask: refused)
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
  const e = $('#sf-builds'); if (e) paint(e, buildsHtml(readStudyForm()), {force: true});
  const p = $('#sf-progs'); if (p) paint(p, progsHtml(), {force: true});
  const s = $('#sf-summary'); if (s && app.runFormTab === 'summary') paint(s, summaryHtml(), {force: true});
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
export function progsHtml() {
  const pb = pickedBuild(), act = pb && (pb.active || [])[0];
  const wait = !pb ? '' : act ? `<div class="meta pulse" style="margin-top:6px">Waiting for the build of this run (${esc(act.state === 'running' ? progText(act.progress) || 'building' : act.state)}, build ${act.id}): its programs then show here.</div>`
    : !pb.ok ? `<div class="meta" style="margin-top:6px">The build of this run is not built yet: <a${asBtn()} data-sftab="build">Build</a> it to see its programs here.</div>` : '';
  const ids = buildIds(app.runForm || {}), cur = progsBuild();
  const sw = ids.length > 1 ? `<div class="row" style="margin-top:6px;gap:6px"><span class="meta">the build of</span><span class="segs" style="margin-bottom:0">${ids.map(x => `<a${asBtn(x === cur)} class="${x === cur ? 'on' : ''}" data-sprogb="${esc(x)}" title="the programs of ${esc(buildT(x))}">${esc(buildT(x))}</a>`).join('')}</span></div>` : '';
  if (wait && !app.runProgs.out) return sw + wait;
  const o = app.runProgs.out;
  const head = sw + `<div class="row" style="margin-top:6px"><button class="small${app.runProgs.busy ? ' busy' : ''}" data-sprogs ${app.runProgs.busy ? 'disabled' : ''} title="Look on the machine what the build has installed (what a study's snapshot takes)">${o ? 'Look again' : 'Programs in the build'}</button>
    <span class="meta">${o && !o.error ? `${esc(o.instance)} on ${esc(tT(o.target))}` : 'what is in {prefix} of the build on the machine: a click writes it into the job script'}</span></div>`;
  if (!o) return head + wait;
  if (o.error) return head + wait + `<div class="banner err" style="margin:6px 0 0">${errHtml(o.error)}</div>`;
  // (the placeholder in the job script shown: in a run group's, the code's, or the build's when it has several there)
  const u = curUnit(app.runForm || {}), [bc] = (cur || '').split(':');
  const phOf = ph => !cur || u.group === undefined || !u.builds.includes(cur) ? ph : u.builds.filter(x => x.split(':')[0] === bc).length > 1 ? `${cur}.${ph}` : `${bc}.${ph}`;
  const place = p0 => {
    const p = {...p0, ph: phOf(p0.ph)};
    if (!p.exists) return `<div class="meta">${esc(p.of)}: <code>{${p.ph}}</code> is not there yet (<code>${esc(shPath(p.path))}</code>): not built yet</div>`;
    if (!p.files) return `<div class="banner warn" style="margin:6px 0 0">${esc(p.of)}: <code>{${p.ph}}</code> is empty (<code>${esc(shPath(p.path))}</code>). ${p0.ph === 'prefix'
      ? 'The install step puts nothing there, so a study has nothing to run: let it copy into <code>{prefix}</code> (<code>mkdir -p {prefix}/bin; cp app {prefix}/bin/</code>), or leave it out (then studies run <code>{build}</code>): Configuration → the code → install.' : ''}</div>`;
    return `<div style="margin-top:4px"><span class="meta">${esc(p.of)}, in <code>{${p.ph}}</code>${p.programs.length ? '' : `: ${p.files} files, none executable`}:</span> ${p.programs.map(r => `<code class="phchip"${asBtn()} data-ins="{${p.ph}}/${esc(r)}" title="write {${p.ph}}/${esc(r)} into the job script">${esc(r)}</code>`).join(' ')}</div>`;
  };
  const built = o.places.filter(p => p.exists), shown = built.length ? [built[0]] : o.places;
  return head + wait + shown.map(place).join('') + (o.install_step ? '' : '<div class="meta">The code has no install step: a study runs its build directory, <code>{build}</code>.</div>');
}
export async function lookPrograms() {
  app.runForm = readStudyForm();
  app.runProgs.busy = true; const box = $('#sf-progs'); if (box) paint(box, progsHtml(), {force: true});
  try { app.runProgs.out = await api('/api/studies/programs', {name: app.runNew ? null : app.runSel, location: app.runLoc, form: app.runForm, pick: app.runPrevPick || (app.runPrev && app.runPrev.pick), build: progsBuild()}); }
  catch (e) { app.runProgs.out = {error: e.message}; }
  app.runProgs.busy = false; const b2 = $('#sf-progs'); if (b2) paint(b2, progsHtml(), {force: true});
}
export function insertIntoScript(text) {  // (at the cursor of the job script, else at its end)
  const el = $('[data-s=script]');
  if (!el) return;
  const s = document.activeElement === el || app.runLastField === el ? (el.selectionStart ?? el.value.length) : el.value.length, e = app.runLastField === el ? (el.selectionEnd ?? s) : s;
  el.value = el.value.slice(0, s) + text + el.value.slice(e);
  el.focus(); el.selectionStart = el.selectionEnd = s + text.length;
  el.dispatchEvent(new Event('input', {bubbles: true}));
}
export function insertPlaceholder(name, el = app.runLastField, braces = true) {  // (braces false: the name alone, a condition's)
  const text = braces ? `{${name}}` : name;
  if (!el || !document.body.contains(el)) {
    try { navigator.clipboard.writeText(text); toast(`${text} copied: paste it where it goes`); } catch { toast(text); }
    return;
  }
  const s = el.selectionStart ?? el.value.length, e = el.selectionEnd ?? s;
  el.value = el.value.slice(0, s) + text + el.value.slice(e);
  el.focus(); el.selectionStart = el.selectionEnd = s + text.length;
  el.dispatchEvent(new Event('input', {bubbles: true}));
}
export async function saveStudy(btn, force = false) {  // (force: Save mine anyway, over a change since the form was loaded)
  const name = app.runSel, created = app.runNew, gone = () => app.runSel !== name || app.runNew !== created;  // (another study opened meanwhile)
  const sent = app.runForm = readStudyForm();
  if (!btn.isConnected) btn = $('#study-form > .shead [data-ssave]') || btn;  // (the form drawn anew with its last change)
  btn.disabled = true; btn.classList.add('busy');
  try {
    const r = created ? await api('/api/studies', {location: app.runLoc, form: app.runForm, restore: app.runRestore, restore_of: app.runRestoreOf})
      : await api(`/api/study/${encodeURIComponent(app.runSel)}/form`, {form: app.runForm, restore: app.runRestore, base: app.runFormInfo.base, force, had: hadOf(sent), renamed: renamedOf(sent)});
    if (gone()) { toast(`${r.name}: ${created ? 'created' : 'saved'}`); return loadRun(true); }
    app.runFormDirty = false; app.runFormErr = null; app.runNew = false;
    toast(created ? `Study ${r.name} created: ${r.path.replace(/\/[^/]*$/, '')}` : `Saved${r.assumed ? `: ${r.assumed} run${r.assumed > 1 ? 's' : ''} taken to have had ${Object.entries(hadOf(sent)).map(([n, v]) => `${n} = ${v}`).join(', ')}` : ''}`);
    if (created) app.runTab = 'runs';
    if (r.name !== app.runSel) { go({view: 'runs', study: r.name, tab: app.runTab}, {push: false}); return; }  // (created: in place of the new one)
    await loadStudyForm({form: sent}); renderRun();
    return loadRun(true);
  } catch (e) { gone() ? toastError(e, `${name || sent.name}: `) : studySaveFailed(e, '#study-form', btn); }
}
// a Save refused: why, at the top of the form (or TOML); changed since it was loaded (409): Load it or Save mine anyway
export function studySaveFailed(e, sel, btn) {
  if (e.status === 409) { app.runConflict = CHANGED; app.runFormErr = null; } else app.runFormErr = e.message;
  if (btn) { btn.disabled = false; btn.classList.remove('busy'); }
  if ($('#study-form')) app.runForm = readStudyForm();  // (what is typed since)
  renderRunInnerKeep(); const ed = $(sel); if (ed) ed.scrollIntoView({block: 'start'});
}
// Ctrl/Cmd+S: the TOML's Save (nothing changed: nothing); the form's only with changes (or new), so a habitual one
// never writes an unchanged study.toml anew without its comments (as a click: busy, its errors in sight)
export function wireFormKeys() {  // (after wireShortcuts; the patch editor's own first)
  shortcut('Mod+s', () => view === 'run' && !!$('#study-form > .shead [data-ssave], #study-toml [data-stomlsave]') && document.activeElement.id !== 'pt-text', () => {
    const t = $('#study-toml [data-stomlsave]');
    if (t) { if (!t.disabled) t.click(); return; }
    const b = $('#study-form > .shead [data-ssave]');
    if (b.disabled) return;  // (saving)
    if (app.runNew || formDirty()) b.click(); else toast('Nothing to save');
  });
  shortcut('Mod+s', () => view === 'run' && !!$('#pp-editor [data-ppsave], #pl [data-plsave]'), () => {  // (Post-process's, Plot's)
    const b = $('#pp-editor [data-ppsave], #pl [data-plsave]');
    if (!b.disabled) b.click(); else if (!b.matches('.busy')) toast('Nothing to save');
  });
}
