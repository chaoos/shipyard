// The settings of a study of data points: the tab Steps (setup, then a tab per step script: its name, time, code, the
// script, its outputs, its versions for other machines; + Step, Copy from) and the tab Job (the longest job, tasks per data
// point, the study's sbatch options, what some machines have instead, profiling)
import {app} from '../app.js';
import {tabOn, tabsHtml} from '../lib/keys.js';
import {cT, mT, tT} from '../lib/names.js';
import {hmHtml, hmSet, hmShown} from '../lib/hm.js';
import {$, esc} from '../lib/util.js';
import {openTimes} from '../points/times.js';
import {renderRunInnerKeep} from '../runs/view.js';
import {formCodes, sfld, sselect, tasksHint} from './fields.js';
import {profileHtml} from './jobs.js';
import {schedulePreview} from './preview.js';
import {readStudyForm} from './read.js';

const STEP_NEW = '{launcher} {prefix}/bin/PROGRAM --size {size}';
const stepIdx = f => Math.min(Math.max(0, app.sfStep || 0), Math.max(0, (f.steps || []).length - 1));
// the machines a version or a row of what some machines have is for: a machine (each of its environments) or a target
function stMachines(f) {
  const ts = f.targets || [], out = [];
  for (const t of ts) { const m = t.split('%')[0]; if (!out.some(x => x[0] === m)) out.push([m, mT(m) + (ts.some(x => x !== m && x.startsWith(m + '%')) ? ' (all)' : '')]); }
  for (const t of ts) if (!out.some(x => x[0] === t)) out.push([t, tT(t)]);
  return out;
}
const stChecks = (f, on, attr) => `<span class="checkrow">${stMachines(f).map(([v, l]) => `<label class="meta"><input type="checkbox" data-r="${attr}" value="${esc(v)}" ${(on || []).includes(v) ? 'checked' : ''}> <span>${esc(l)}</span></label>`).join('')
  + (on || []).filter(v => !stMachines(f).some(x => x[0] === v)).map(v => `<label class="meta cellerr"><input type="checkbox" data-r="${attr}" value="${esc(v)}" checked> <span>${esc(tT(v))} (not a machine of the study)</span></label>`).join('')}</span>`;
const stArea = (attr, v, ph, rows = 0) => `<textarea ${attr} data-lang="sh" data-hlmark="study" class="mono" rows="${rows || Math.max(3, Math.min(24, String(v || '').split('\n').length + 1))}" spellcheck="false" placeholder="${esc(ph)}">${esc(v || '')}</textarea>`;

function stOutRow(o) {
  return `<div class="srow outfile" data-stout><input type="text" data-r="name" value="${esc(o.name || '')}" placeholder="wd" spellcheck="false" class="mono" title="its name: for Post-process and the results (empty: the path)">
    <input type="text" data-r="path" value="${esc(o.path || '')}" placeholder="WilsonDirac.log" spellcheck="false" class="mono" title="its path in the attempt's directory (wildcards: *, ?, **/), or where the program writes it ($SCRATCH/out.json)">
    <input type="text" data-r="about" value="${esc(o.about || '')}" placeholder="what is in it (optional)" spellcheck="false">
    <label class="meta" title="also in the results folder"><input type="checkbox" data-r="keep" ${o.keep !== false ? 'checked' : ''}> in results/</label>
    <button class="small" data-stoutrm>Remove</button>
    <div class="owhen"><label class="meta">only if</label><input type="text" data-r="when" value="${esc(o.when || '')}" placeholder="P > 1" spellcheck="false" class="mono" title="copied back only of the data points where it holds; empty: always"></div></div>`;
}
function stVerRow(f, v, k) {
  return `<div class="srow stver" data-stver="${k}" data-file="${esc(v.file || '')}"><div class="row"><span class="meta">for</span>${stChecks(f, v.machines, 'vm')}
    <input type="text" data-r="tasks" value="${esc(v.tasks || '')}" placeholder="tasks: the step's" spellcheck="false" class="mono" style="max-width:160px" title="the tasks of its data points there (empty: the step's, else the study's)">
    <span style="margin-left:auto"><button class="small" data-stverrm>Remove</button></span></div>
    ${v.file ? `<div class="meta">in <code>${esc(v.file)}</code> (the study's directory)</div>` : ''}
    ${stArea('data-r="script"', v.script, '{launcher} {prefix}/bin/PROGRAM …')}</div>`;
}
// a step's time: of its repeats (Times… beside it), of its warm-ups (as the repeats, or their own)
function stTimeHtml(s) {
  const own = !!s.warm_time;
  return `<div class="sttime"><span class="meta sttk">repeats</span>${hmHtml(s.time, 'data-st="time"', '', 'time of its repeats', {limit: true})}
      <button type="button" class="small" data-sttimes title="What its data points took on each machine and environment it ran on: to choose its limit by">Times…</button></div>
    <div class="sttime"><span class="meta sttk">warm-ups</span><label class="meta"><input type="checkbox" data-stwarmown ${own ? 'checked' : ''}> their own</label>
      <span data-stwarmas class="meta" ${own ? 'hidden' : ''}>as the repeats</span><span data-stwarmbox ${own ? '' : 'hidden'}>${hmHtml(s.warm_time || s.time, 'data-st="warm_time"', '', 'time of its warm-ups', {limit: true})}</span></div>`;
}
function stPanel(f, s, i, cur) {
  const fc = formCodes(f);
  const code = fc.length > 1 || s.code ? `<select data-st="code" title="whose builds it runs (every code: each code's data points)">${[['', 'every code'], ...fc.map(c => [c, cT(c)]), ...(s.code && !fc.includes(s.code) ? [[s.code, s.code + ' (not a code of the study)']] : [])]
    .map(([v, l]) => `<option value="${esc(v)}" ${v === (s.code || '') ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>` : '';
  return `<div class="stpanel" data-step="${i}" ${i === cur ? '' : 'hidden'}>
    <div class="fields">
      ${sfld('name', '', '', {html: `<input type="text" data-st="name" value="${esc(s.name || '')}" placeholder="WilsonDirac" spellcheck="false" class="mono">`, hint: '<code>{step}</code> of its data points: a value of the results, a column of the Data points'})}
      ${sfld('time', '', '', {html: stTimeHtml(s), hint: 'the limit of one of its data points (its job step: <code>srun --time</code>); its warm-ups the same, unless they have their own (a first run can take longer). <b>limit</b> not ticked: <b>no limit of its own</b>: it runs as long as its job lets it (the job\'s <code>--time</code>, at most the longest job, tab Job); Run… then counts on it taking 1.5 × what it took the last time, else a job of its own'})}
      ${code ? sfld('code', '', '', {html: code}) : ''}
      ${sfld('tasks', '', '', {html: `<input type="text" data-st="tasks" value="${esc(s.tasks || '')}" placeholder="the study's (Job)" spellcheck="false" class="mono" style="max-width:240px">`, hint: 'the tasks of its data points, if not the study\'s: <code>{ntasks}</code>, e.g. <code>{gpus}</code>'})}
      ${sfld('only if', '', '', {html: `<input type="text" data-st="when" value="${esc(s.when || '')}" placeholder="every point" spellcheck="false" class="mono" style="max-width:320px">`, hint: 'optional: its data points only where this holds of the values, e.g. <code>L % 4 == 0</code>, <code>P in [1, 2] and L >= 8</code>: <code>and or not</code>, <code>== != &lt; &gt; &lt;= &gt;=</code>, <code>in [4, 8]</code>, arithmetic. The others are no data points of it'})}
      ${sfld('in a file', '', '', {html: `<input type="text" data-st="file" value="${esc(s.file || '')}" placeholder="none: in study.toml" spellcheck="false" class="mono" style="max-width:320px">`, hint: 'optional: the script kept in a file of the study\'s directory (e.g. <code>steps/WilsonDirac.sh</code>)'})}
    </div>
    ${stArea('data-st="script"', s.script, STEP_NEW, Math.max(6, Math.min(24, String(s.script || '').split('\n').length + 2)))}
    <div class="subhead">Its output files <span class="help">files only its data points write (the Output tab's: of every step)</span><button class="small" data-stoutadd>+ Output file</button></div>
    ${(s.outputs || []).length ? `<div class="srow outfile head meta"><span>name</span><span>path in the attempt's directory</span><span>what is in it</span><span>in results/</span><span></span></div>${s.outputs.map(stOutRow).join('')}` : ''}
    <div class="subhead">Versions for other machines <span class="help">another script where it runs differently (another binary, other arguments); the others run the one above</span>${(f.targets || []).length > 1 ? '<button class="small" data-stveradd>+ Version</button>' : ''}</div>
    ${(s.machines || []).map((v, k) => stVerRow(f, v, k)).join('')}
    <div class="row" style="margin-top:10px"><span style="margin-left:auto"></span><button class="small" data-strm title="The step script and its data points go (their attempts stay in the database: no longer in the study)">✕ Remove step ${esc(s.name || '')}</button></div>
  </div>`;
}
export function stepsTabHtml(f) {
  const steps = f.steps || [], cur = stepIdx(f);
  const strip = tabsHtml(steps.map((s, i) => [String(i), esc((s.name || '').trim() || `step ${i + 1}`), (s.name || '').trim() ? `step ${s.name}` : 'a step without a name yet']), String(cur), 'sttab', {cls: 'tabs sttabs', label: 'The step scripts'});
  return `<div class="fields">${sfld('setup', 'setup', f.setup || '', {area: true, mono: true, lang: 'sh', rows: Math.max(2, Math.min(12, String(f.setup || '').split('\n').length + 1)), ph: 'export KTUNE_CACHE_FILE={shared_dir}/ktune_cache.dat',
      hint: 'before every step, after the data point\'s environment (its build\'s env.sh and run settings): what all steps share. No <code>{env}</code>, no <code>#SBATCH</code> lines (tab Job), no <code>cd</code> (each attempt runs in its own directory)'})}</div>
    <div class="row stbar">${strip}<button class="small" data-stadd title="Another step script: the data points of another program">+ Step</button>
      ${steps.length ? `<select data-stcopy style="width:auto" title="A new step script, a copy of one"><option value="">Copy from…</option>${steps.map((s, i) => `<option value="${i}">${esc(s.name || `step ${i + 1}`)}</option>`).join('')}</select>` : ''}</div>
    ${steps.length ? steps.map((s, i) => stPanel(f, s, i, cur)).join('') : '<p class="meta">No step script yet: + Step.</p>'}`;
}
const CORES = {off: 'off', all: 'all: as the machine has them'};
const coresL = v => v === 'all' ? 'all' : 'off';
function mRow(f, m) {
  return `<div class="srow mrow" data-mrow><div class="row"><span class="meta">for</span>${stChecks(f, m.machines, 'mm')}<span style="margin-left:auto"><button class="small" data-mrowrm>Remove</button></span></div>
    <div class="fields">
      ${sfld('longest job', '', '', {html: `${hmHtml(m.job_time, 'data-r="job_time"', f.job_time, 'longest job')} <span class="meta">empty: the study's${f.job_time ? '' : ' (no limit)'}</span>`})}
      ${sfld('core dumps', '', '', {html: `<select data-r="core_dumps" style="width:auto">${[['', `the study's (${coresL(f.core_dumps)})`], ['off', CORES.off], ['all', CORES.all]].map(([v, l]) => `<option value="${v}" ${v === (m.core_dumps || '') ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`})}
      ${sfld('tasks', '', '', {html: `<input type="text" data-r="tasks" value="${esc(m.tasks || '')}" placeholder="the study's" spellcheck="false" class="mono" style="max-width:240px">`})}
      ${sfld('sbatch options', '', '', {html: `<textarea data-r="sbatch" class="mono" rows="${Math.max(2, String(m.sbatch || '').split('\n').length + 1)}" spellcheck="false" placeholder="the study's: one per line, e.g. --partition=gpu">${esc(m.sbatch || '')}</textarea>`})}
      ${sfld('setup', '', '', {html: stArea('data-r="setup"', m.setup, "the study's (tab Steps)", Math.max(2, String(m.setup || '').split('\n').length + 1))})}
      ${m.profile ? sfld('profiling', '', '', {html: `<span class="meta">its own: <code>${esc(m.profile.command || m.profile.tool || '')}</code> (study.toml: [machine.profile])</span>`}) : ''}
    </div></div>`;
}
export function jobTabHtml(f) {
  return `<div class="fields">
      ${sfld('longest job', 'job_time', f.job_time || '', {html: hmHtml(f.job_time, 'data-s="job_time"', '', 'longest job'), hint: 'the longest job shipyard makes: it puts as many data points of a shape (a machine and its sbatch options) into a job as fit (each step\'s time, or 1.5 × what it last took); a data point longer alone is left out of a Run. Empty: no limit (the machine\'s is yours to know). Run… can give a Run its own'})}
      ${sfld('core dumps', 'core_dumps', f.core_dumps || 'off', {html: sselect('core_dumps', f.core_dumps || 'off', Object.entries(CORES)), hint: 'off: none (<code>ulimit -c 0</code> before the steps of a job); a step that crashes writes no core file, each of a rank can be gigabytes. All: as the machine has them (Configuration → Clean up removes them later)'})}
      ${sfld('tasks per data point', 'tasks', f.tasks || '', {mono: true, ph: tasksHint(f), hint: '<div class="fielderr" data-ferr="tasks"></div>the tasks (MPI ranks) of a data point\'s job step: <code>{ntasks}</code>, <code>srun --ntasks</code>. A number, or with the values: <code>{gpus}</code>, <code>{nodes} * 4</code>, <code>prod({grid})</code>. A step script may have its own (tab Steps)'})}
      ${sfld('sbatch options', 'sbatch', f.sbatch || '', {area: true, mono: true, rows: Math.max(3, String(f.sbatch || '').split('\n').length + 1), ph: '--nodes={nodes}\n--partition=normal',
        hint: 'what every job asks for, one option per line, with placeholders: <code>--nodes={nodes}</code>, <code>--gpus-per-node=4</code>. The machine\'s options (Configuration → Runs) come first and these win. Shipyard sets <code>--time</code> (the sum of its steps\', at most the longest job), <code>--job-name</code>, <code>--output</code> and <code>--array</code> itself'})}
    </div>
    <div class="subhead">What some machines have instead <span class="help">their own longest job, core dumps, tasks, sbatch options or setup; each one given replaces the study's there, the others stay</span>${(f.targets || []).length ? '<button class="small" data-mrowadd>+ Machines</button>' : ''}</div>
    ${(f.machine_rows || []).map(m => mRow(f, m)).join('')}
    ${profileHtml(f)}`;
}
// the steps and the rows of some machines, as the page has them now (into f)
export function readSteps(root, f) {
  if (!f.points) return;
  const val = (el, sel) => { const e = el.querySelector(sel); return e ? (e.type === 'checkbox' ? e.checked : e.value) : ''; };
  const checked = (el, attr) => [...el.querySelectorAll(`[data-r="${attr}"]:checked`)].map(x => x.value);
  const panels = [...root.querySelectorAll('[data-step]')];
  if (panels.length || !(f.steps || []).length || root.querySelector('[data-stadd]')) {
    f.steps = panels.map(p => ({name: val(p, '[data-st="name"]'), time: val(p, '[data-st="time"]'), warm_time: val(p, '[data-stwarmown]') ? val(p, '[data-st="warm_time"]') : '', code: val(p, '[data-st="code"]') || ((app.runForm.steps || [])[+p.dataset.step] || {}).code || '',
      tasks: val(p, '[data-st="tasks"]'), when: val(p, '[data-st="when"]'), file: val(p, '[data-st="file"]'), script: val(p, '[data-st="script"]'),
      outputs: [...p.querySelectorAll('[data-stout]')].map(r => ({name: val(r, '[data-r="name"]'), path: val(r, '[data-r="path"]'), about: val(r, '[data-r="about"]'), when: val(r, '[data-r="when"]'), keep: val(r, '[data-r="keep"]')})),
      machines: [...p.querySelectorAll('[data-stver]')].map(r => ({machines: checked(r, 'vm'), file: r.dataset.file || '', tasks: val(r, '[data-r="tasks"]'), script: val(r, '[data-r="script"]')}))}));
  }
  const was = app.runForm.machine_rows || [];
  if (root.querySelector('[data-mrowadd]') || root.querySelector('[data-mrow]'))
    f.machine_rows = [...root.querySelectorAll('[data-mrow]')].map((r, i) => ({machines: checked(r, 'mm'), job_time: val(r, '[data-r="job_time"]'), core_dumps: val(r, '[data-r="core_dumps"]'),
      tasks: val(r, '[data-r="tasks"]'), sbatch: val(r, '[data-r="sbatch"]'), setup: val(r, '[data-r="setup"]'), ...((was[i] || {}).profile ? {profile: was[i].profile} : {})}));
}
// The field of an error's path in these tabs (['steps', 1, 'time'], ['steps', 0, 'outputs', 2, 'path'], ['machine_rows', 0,
// 'sbatch']): its element, its step's tab shown; null: not one of theirs
export function stepFieldOf(root, path) {
  const [k, i, f, n, key] = path;
  if (k === 'steps' && Number.isInteger(i)) {
    const p = root.querySelector(`[data-step="${i}"]`);
    if (!p) return null;
    if (f === 'outputs' || f === 'machines') {
      const row = p.querySelectorAll(f === 'outputs' ? '[data-stout]' : '[data-stver]')[n];
      return row ? row.querySelector(`[data-r="${key === 'machines' ? 'vm' : key}"]`) || row.querySelector('input, textarea') : p;
    }
    return hmShown(p.querySelector(`[data-st="${f}"]`)) || p.querySelector('[data-st="name"]');
  }
  if (k === 'machine_rows' && Number.isInteger(i)) {
    const row = root.querySelectorAll('[data-mrow]')[i];
    return row ? hmShown(row.querySelector(`[data-r="${f === 'machines' ? 'mm' : f}"]`)) || row : null;
  }
  return undefined;
}
// a step's tab shown (its panel; the others hidden), as the strip says
function stShow(i) {
  app.sfStep = i;
  document.querySelectorAll('#study-form [data-step]').forEach(p => { p.hidden = +p.dataset.step !== i; });
  const strip = $('#study-form .sttabs');
  if (strip) tabOn(strip, 'sttab', String(i));
}
export function stepOfField(el) {  // (a field of a step not shown: its tab shown first)
  const p = el && el.closest && el.closest('[data-step]');
  if (p && p.hidden) stShow(+p.dataset.step);
}
const freeName = (f, n) => { const names = new Set((f.steps || []).map(s => s.name)); let x = n; for (let k = 2; names.has(x); k++) x = `${n}_${k}`; return x; };
function stChange(fn, focus) {
  app.runForm = readStudyForm(); app.runFormDirty = true;
  fn(app.runForm);
  renderRunInnerKeep();
  if (focus) { const el = document.querySelector(focus); if (el) el.focus(); }
  schedulePreview(100);
}
// its warm-ups their own time (shown), or as the repeats
function stWarmOwn(p, own) {
  p.querySelector('[data-stwarmown]').checked = own;
  p.querySelector('[data-stwarmbox]').hidden = !own;
  p.querySelector('[data-stwarmas]').hidden = own;
}
// Times…: what the step's data points took, by machine; "use" sets its time, of the kinds ticked there: of its repeats, of its
// warm-ups (their own), of both (the warm-ups as the repeats) (of a step renamed, not saved yet: its saved name's)
function stTimes(p, i) {
  const was = ((app.runFormOrig || {}).steps || []), name = p.querySelector('[data-st="name"]').value.trim(), at = k => p.querySelector(`[data-st="${k}"]`);
  const step = was.some(x => x.name === name) || !was[i] ? name : was[i].name, own = p.querySelector('[data-stwarmown]').checked;
  openTimes({study: app.runSel, step, limit: at('time').value, warmLimit: at(own ? 'warm_time' : 'time').value, use: (v, kind) => {
    if (kind !== 'reps') stWarmOwn(p, kind === 'warm');
    for (const k of kind === 'warm' ? ['warm_time'] : ['time']) hmSet(at(k).closest('[data-hm]'), v);
    for (const e of ['input', 'change']) at(kind === 'warm' ? 'warm_time' : 'time').dispatchEvent(new Event(e, {bubbles: true}));
  }});
}
export function wireStepForm() {
  document.addEventListener('click', ev => {
    const t = ev.target;
    if (!t.closest || !t.closest('#study-form')) return;
    const tab = t.closest('[data-sttab]');
    if (tab) return stShow(+tab.dataset.sttab);
    const p = t.closest('[data-step]'), i = p ? +p.dataset.step : null;
    const idx = (el, sel) => [...p.querySelectorAll(sel)].indexOf(el.closest(sel));
    if (t.closest('[data-stadd]')) return stChange(f => { f.steps = [...(f.steps || []), {name: freeName(f, 'step' + ((f.steps || []).length + 1)), time: '00:10:00', warm_time: '', code: '', tasks: '', when: '', file: '', script: STEP_NEW, outputs: [], machines: []}]; app.sfStep = f.steps.length - 1; },
      '#study-form [data-step]:not([hidden]) [data-st="name"]');
    if (t.closest('[data-strm]') && p) {
      const s = (app.runForm.steps || [])[i] || {};
      const saved = ((app.runFormOrig || {}).steps || []).some(x => x.name === s.name);  // (one not saved yet: no question)
      if (saved && !confirm(`Remove step ${s.name || i + 1}? Its data points go out of the study (their attempts stay in the database).`)) return;
      return stChange(f => { f.steps.splice(i, 1); app.sfStep = Math.max(0, i - 1); });
    }
    if (t.closest('[data-sttimes]') && p) return stTimes(p, i);
    if (t.closest('[data-stoutadd]') && p) return stChange(f => { f.steps[i].outputs.push({name: '', path: '', about: '', when: '', keep: true}); }, `#study-form [data-step="${i}"] [data-stout]:last-of-type [data-r="name"]`);
    if (t.closest('[data-stoutrm]') && p) { const k = idx(t, '[data-stout]'); return stChange(f => { f.steps[i].outputs.splice(k, 1); }); }
    if (t.closest('[data-stveradd]') && p) return stChange(f => { f.steps[i].machines.push({machines: [], file: '', tasks: '', script: f.steps[i].script}); });
    if (t.closest('[data-stverrm]') && p) { const k = idx(t, '[data-stver]'); return stChange(f => { f.steps[i].machines.splice(k, 1); }); }
    if (t.closest('[data-mrowadd]')) return stChange(f => { f.machine_rows = [...(f.machine_rows || []), {machines: [], job_time: '', core_dumps: '', tasks: '', sbatch: '', setup: ''}]; });
    if (t.closest('[data-mrowrm]')) { const k = [...document.querySelectorAll('#study-form [data-mrow]')].indexOf(t.closest('[data-mrow]')); return stChange(f => { f.machine_rows.splice(k, 1); }); }
  });
  document.addEventListener('change', ev => {
    const w = ev.target.matches && ev.target.matches('#study-form [data-stwarmown]') && ev.target.closest('[data-step]');
    if (w && ev.target.checked) hmSet(w.querySelector('[data-stwarmbox] [data-hm]'), w.querySelector('[data-st="time"]').value);  // (their own: from the repeats' as it is now)
    if (w) return stWarmOwn(w, ev.target.checked);
    const c = ev.target.closest && ev.target.closest('#study-form [data-stcopy]');
    if (!c || c.value === '') return;
    const k = +c.value;
    stChange(f => { const s = f.steps[k]; f.steps.push({...s, name: freeName(f, s.name || 'step'), file: '', outputs: [], machines: s.machines.map(v => ({...v, file: ''}))}); app.sfStep = f.steps.length - 1; },
      '#study-form [data-step]:not([hidden]) [data-st="name"]');
  });
  document.addEventListener('input', ev => {  // (a step's name: its tab's)
    const n = ev.target.matches && ev.target.matches('#study-form [data-st="name"]') && ev.target;
    if (!n) return;
    const b = document.querySelector(`#study-form .sttabs [data-sttab="${n.closest('[data-step]').dataset.step}"]`);
    if (b) b.textContent = n.value.trim() || `step ${+n.closest('[data-step]').dataset.step + 1}`;
  });
}
