// The form read back from the page, and what changed: the tabs marked, the diffs, the matches of files
import {app} from '../app.js';
import {buildT, cT, tT} from '../lib/names.js';
import {paint, pressing, unpressed} from '../lib/paint.js';
import {$, asBtn, esc, same} from '../lib/util.js';
import {flushRender} from '../runs/events.js';
import {runToml} from '../runs/study.js';
import {buildChangeHtml, normBuild, readBuild} from './build.js';
import {NOT_SAVED, SAVE_CONV, actsKey, formActsHtml, phFlowHtml, saveTitle} from './editor.js';
import {formCodes, formUnits, splitVals, tgGroups, zipOf} from './fields.js';
import {hadOf} from './had.js';
import {jobsOf} from './jobs.js';
import {scriptTemplate} from './model.js';
import {placeholdersHtml} from './preview.js';
import {readSteps} from './steps.js';
import {paintUsedIn, summaryHtml} from './summary.js';
export function readStudyForm() {
  if (app.sfPending) {  // (app.runForm has a change the page does not show yet: drawn first; a button held down: after its click)
    if (pressing()) return app.runForm;
    flushRender();
  }
  const root = $('#study-form');
  if (!root || !app.runForm) return app.runForm;
  const f = {...app.runForm, scaling: {...(app.runForm.scaling || {})}, profile: {...(app.runForm.profile || {})}, had: {...(app.runForm.had || {})}};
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
  f.outputs = rows('outputs').map(r => ({name: val(r, 'name'), path: val(r, 'path'), when: val(r, 'when'), about: val(r, 'about'), keep: val(r, 'keep')}));
  f.never = rows('never').map(r => ({machine: val(r, 'machine'), when: val(r, 'when'), why: val(r, 'why')}));
  if (root.querySelector('[data-skeep]')) f.keep_std = Object.fromEntries([...root.querySelectorAll('[data-skeep]')].map(x => [x.dataset.skeep, x.checked]));
  f.files = rows('files').map(r => ({name: val(r, 'name'), text: val(r, 'text'), fill: val(r, 'fill'), source: r.dataset.source || '', code: val(r, 'code'), step: val(r, 'step')}));
  readSteps(root, f);  // (a study of data points: its step scripts, what some machines have instead)
  f.build = readBuild(root, app.runForm);  // (the changes to the build of each code: tab Build)
  // (the values taken: the study's Post-process tab; the form keeps them as they are)
  const loc = $('#sf-location'); if (loc) app.runLoc = loc.value;
  return f;
}
const normProf = pr => { const t = v => v === undefined || v === null ? '' : String(v); pr = pr || {};
  return pr.tool ? {tool: t(pr.tool), command: t(pr.command).trim(), setup: t(pr.setup).trim()} : {tool: ''}; };
// what the form is: the same text for the same study (as loaded, as read back from the page)
export function normForm(f) {
  const t = v => v === undefined || v === null ? '' : String(v);
  const sc = f.scaling || {};
  const fc = formCodes(f), vo = f.variants_of || {};
  return {name: t(f.name), title: t(f.title), description: t(f.description), code: t(f.code), variants: [...(f.variants || [])].sort(),
    codes: fc, run_groups: JSON.stringify(tgGroups(f).filter(g => g.length > 1).map(g => [...g].sort())), variants_of: fc.length > 1 ? Object.fromEntries(fc.map(c => [c, [...(vo[c] || ['default'])].sort()])) : {}, targets: [...(f.targets || [])].sort(), commit: t(f.commit),
    launcher: t(f.launcher), array_limit: t(f.array_limit), hooks: t(f.hooks),
    tasks: t(f.tasks).trim(),
    scaling: sc.kind ? {kind: t(sc.kind), over: t(sc.over || 'nodes'), counts: t(sc.counts), size: t(sc.size)} : {kind: ''},
    axes: (f.axes || []).filter(a => t(a.name).trim() || t(a.values).trim()).map(a => ({name: t(a.name).trim(), values: t(a.values), zip: zipOf(a), about: t(a.about).trim()})),
    computed: (f.computed || []).filter(c => t(c.name).trim() || t(c.expr).trim()).map(c => ({name: t(c.name).trim(), expr: t(c.expr).trim(), about: t(c.about).trim()})), repeats: t(f.repeats || '1'), warmup: t(f.warmup || ''),
    script: f.scripts && formUnits(f).length > 1 ? JSON.stringify(Object.fromEntries(formUnits(f).map(u => [u.key, t(f.scripts[u.key]).replace(/\s+$/, '')]))) : t(f.script).replace(/\s+$/, ''),
    files: (f.files || []).filter(x => t(x.name).trim() || t(x.text)).map(x => ({name: t(x.name).trim(), text: t(x.text).replace(/\s+$/, ''), fill: x.fill !== false, code: t(x.code), step: t(x.step)})),
    steps: (f.steps || []).map(s => ({name: t(s.name).trim(), time: t(s.time).trim(), code: t(s.code), tasks: t(s.tasks).trim(), when: t(s.when).trim(), file: t(s.file).trim(), script: t(s.script).replace(/\s+$/, ''),
      outputs: (s.outputs || []).filter(o => t(o.path).trim() || t(o.name).trim()).map(o => ({name: t(o.name).trim() || t(o.path).trim(), path: t(o.path).trim(), when: t(o.when).trim(), about: t(o.about).trim(), keep: o.keep !== false})),
      machines: (s.machines || []).map(v => ({machines: [...(v.machines || [])].sort(), tasks: t(v.tasks).trim(), script: t(v.script).replace(/\s+$/, '')}))})),
    setup: t(f.setup).replace(/\s+$/, ''), job_time: t(f.job_time).trim(), core_dumps: t(f.core_dumps) || 'off', sbatch: t(f.sbatch).split('\n').map(x => x.trim()).filter(Boolean).join('\n'),
    machine_rows: (f.machine_rows || []).map(m => ({machines: [...(m.machines || [])].sort(), job_time: t(m.job_time).trim(), core_dumps: t(m.core_dumps), tasks: t(m.tasks).trim(), sbatch: t(m.sbatch).trim(), setup: t(m.setup).replace(/\s+$/, '')})),
    extract: (f.extract || []).filter(e => t(e.name).trim() || t(e.regex) || t(e.column) || t(e.key) || e.how === 'file').map(e => ({name: t(e.name).trim(), file: t(e.file).trim() || 'stdout', how: t(e.how) || 'regex',
      regex: (t(e.how) || 'regex') === 'regex' ? t(e.regex) : '', column: e.how === 'csv' ? t(e.column).trim() : '', key: e.how === 'json' ? t(e.key).trim() : '',
      type: e.how === 'file' ? 'float' : t(e.type) || 'float', match: e.how === 'file' ? 'last' : matchOf(t(e.match), t(e.nth)), unit: t(e.unit).trim(), code: t(e.code)})),
    outputs: (f.outputs || []).filter(o => t(o.path).trim() || t(o.name).trim()).map(o => ({name: t(o.name).trim() || t(o.path).trim(), path: t(o.path).trim(), when: t(o.when).trim(), about: t(o.about).trim(), keep: o.keep !== false})), results: t(f.results),
    keep_std: {stdout: (f.keep_std || {}).stdout !== false, stderr: (f.keep_std || {}).stderr !== false},
    patches: (f.patches || []).map(p => ({file: t(p.file), diff: t(p.diff), code: t(p.code)})), build: normBuild(f),
    profile: normProf(f.profile),
    jobs: jobsOf(f).map(j => ({machines: [...(j.machines || [])].sort(), script: t(j.script).replace(/\s+$/, ''), tasks: t(j.tasks).trim(), profile: normProf(j.profile)})),
    shared: {scope: t((f.shared || {}).scope) || 'point', per_build: (f.shared || {}).per_build !== false}, one_script: !!f.one_script && formUnits(f).length > 1, had: hadOf(f),
    never: (f.never || []).map(x => ({machine: t(x.machine).trim(), when: t(x.when).trim(), why: t(x.why).trim()})).filter(x => x.machine || x.when)};
}
export const FORM_TAB = {had: 'varies', never: 'where', name: 'where', title: 'where', description: 'where', tasks: 'script', one_script: 'script', shared: 'repeats', code: 'where', codes: 'where', run_groups: 'where', variants_of: 'where', variants: 'where', targets: 'where', commit: 'where', launcher: 'where', array_limit: 'where', hooks: 'where', jobs: 'script', build: 'build',
  scaling: 'varies', axes: 'varies', computed: 'varies', repeats: 'repeats', warmup: 'repeats', patches: 'build', script: 'script', profile: 'script', files: 'files', outputs: 'outputs', keep_std: 'outputs', extract: 'outputs', results: 'outputs',
  steps: 'steps', setup: 'steps', job_time: 'job', core_dumps: 'job', sbatch: 'job', machine_rows: 'job'};
// a key's tab (a study of data points: tasks and profiling in Job)
export const formTab = k => app.runForm && app.runForm.points && (k === 'tasks' || k === 'profile') ? 'job' : FORM_TAB[k];
export function formChanges(cur) {  // [[key, before, after]] of what differs from the study as saved
  if (!app.runFormOrig || app.runNew) return [];
  const a = normForm(app.runFormOrig), b = normForm(cur || readStudyForm());
  return Object.keys(FORM_TAB).filter(k => !same(a[k], b[k])).map(k => [k, a[k], b[k]]);
}
// Whether the study's settings have changes not saved (asked before leaving them): what is typed now against the study
// as saved (a click, a tab, a control of the view, a field opened and left as it was: none); the TOML as typed against
// the file; a version restored or a new study: until saved
export function formDirty(cur) {  // (cur: the form to compare, e.g. app.runForm as it is drawn; else the one shown)
  if (!app.runFormDirty) return false;
  if (app.runNew || app.runRestore || !app.runFormOrig) return true;
  if (runToml && runToml.on) return runToml.text !== runToml.orig;
  return formChanges(cur || ($('#study-form') ? undefined : app.runForm)).length > 0;
}
export function updateFormHead(ch) {  // (• not saved, Revert and a green Save while the form differs from the study as saved)
  const sf = $('#study-form');
  if (!sf || !app.runForm) return;  // (a form going: nothing to compare)
  ch = ch || formChanges();
  const dirty = app.runNew ? app.runFormDirty : formDirty(), k = actsKey(dirty, ch.length);
  const d = sf.querySelector('[data-sfdirty]'); if (d) d.textContent = dirty && !app.runNew ? NOT_SAVED : '';
  const a = sf.querySelector('[data-sfacts]');  // (written again only when they change: Save keeps the focus)
  if (a && a.dataset.sfacts !== k) { a.innerHTML = formActsHtml(app.runNew, dirty, ch.length); a.dataset.sfacts = k; }
  const title = saveTitle(app.runNew, dirty), on = app.runNew || dirty || title === SAVE_CONV;  // (the Summary's Save: green, and its title, as the head's)
  sf.querySelectorAll('[data-sfpanel] [data-ssave]').forEach(b => { b.classList.toggle('primary', on); if (title) b.title = title; else b.removeAttribute('title'); });
}
function paintPlaceholders(f = readStudyForm()) { const ph = $('#sf-ph'); if (ph && f) paint(ph, placeholdersHtml(f), {force: true}); }
const phLater = () => paintPlaceholders();
export function updateFormTabs() {  // (the marks of the changed tabs, the head and the summary, as the form is edited)
  if (!$('#study-form')) return;
  const chs = formChanges(), ch = new Set(chs.map(([k]) => formTab(k)));
  document.querySelectorAll('#study-form [data-sftab] .chg').forEach(d => { d.hidden = !ch.has(d.parentNode.dataset.sftab); });
  const f = readStudyForm();
  if (app.runFormTab === 'summary') { const e = $('#sf-summary'); if (e) paint(e, summaryHtml(f), {force: true}); }
  if (pressing()) unpressed(phLater); else paintPlaceholders(f);  // (a field left by a click there: after it, of the form as it is then)
  paintUsedIn(f);
  for (const k of ['varies', 'build']) { const e = $('#sf-flow-' + k); if (e) e.innerHTML = phFlowHtml(k, f); }
  updateFormHead(chs);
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
export const LABELS = {had: 'the runs there are had', name: 'id', title: 'name', description: 'description', code: 'code', codes: 'codes', run_groups: 'run groups', variants_of: 'variants of each code', variants: 'variants', targets: 'machines', commit: 'commit', launcher: 'launcher', array_limit: 'array limit', hooks: 'hooks', jobs: 'job scripts of some machines', build: 'changes to the build',
  tasks: 'tasks per run', one_script: 'job scripts', steps: 'step scripts', setup: 'setup', job_time: 'longest job', core_dumps: 'core dumps', sbatch: 'sbatch options', machine_rows: 'what some machines have instead', shared: 'shared directory', computed: 'computed values', keep_std: 'stdout, stderr in results/',
  scaling: 'scaling', axes: 'other values', repeats: 'repeats', warmup: 'warm-up repeats', patches: 'patches', script: 'job script', profile: 'profiling', files: 'input files', outputs: 'output files', extract: 'values taken', results: 'results file', never: 'never run'};
export const scalingText = sc => !sc.kind ? 'none' : `${sc.kind} scaling over ${sc.over || 'nodes'}: ${splitVals(sc.counts).join(', ') || '(no counts)'}; ${sc.kind === 'strong' ? 'problem size' : 'size per one'} ${splitVals(sc.size).join(', ') || '(none)'}`;
// (the words of the form's select)
const sharedText = s => ({point: 'the repeats of a point', target: 'the points of a machine', study: "all the study's runs on a machine"}[s.scope] || s.scope || 'the repeats of a point') + (s.per_build ? ', a new one for each build' : '');
export const profText = x => !x || !x.tool ? 'none' : `${x.command || x.tool}${x.setup ? '; setup: ' + x.setup.replace(/\n/g, '; ') : ''}`;
const exText = e => `${e.name}: ${{regex: 'pattern ' + e.regex, csv: 'column ' + e.column + (e.where ? ' where ' + e.where : ''), json: 'key ' + e.key, file: 'the whole file'}[e.how || 'regex']} in ${e.file || 'stdout'}${(e.files ?? 'all') !== 'all' ? ` (${/^\d+$/.test(String(e.files)) ? 'file number ' + e.files + ' from 0' : e.files + ' file'})` : ''}${(e.match ?? 'last') !== 'last' && e.how !== 'file' ? ` (${/^\d+$/.test(String(e.match)) ? 'number ' + e.match + ' from 0' : e.match})` : ''}`;
// Which one of a value found several times: last, first, the n-th (from 0; match = n in study.toml), or all.
// The form has a select (data-r=match: last, first, nth, all) and the n beside it (data-r=nth), shown for n-th.
const MATCHES = [['last', 'last'], ['first', 'first'], ['nth', 'n-th'], ['all', 'all (a list)']];
export function matchHtml(m, nth, title) {
  const s = String(m ?? 'last'), num = /^\d+$/.test(s), v = num ? 'nth' : s || 'last', n = num ? s : String(nth ?? '') || '0';
  return `<span class="matchsel"><select data-r="match" title="${esc(title)}">${MATCHES.map(([x, l]) => `<option value="${x}" ${x === v ? 'selected' : ''}>${l}</option>`).join('')}</select>`
    + `<input type="number" data-r="nth" min="0" step="1" value="${esc(n)}" title="n: 0 is the first one, 1 the second, …" ${v === 'nth' ? '' : 'hidden'}></span>`;
}
export function wireMatchFields() {
  document.addEventListener('change', ev => {  // (the n-th file: its number field)
    if (ev.target.matches && ev.target.matches('.matchsel select[data-r="files"]')) {
      const n = ev.target.parentNode.querySelector('[data-r="filesnth"]');
      if (n) { n.hidden = ev.target.value !== 'nth'; if (!n.hidden) n.focus(); }
    }
  }, true);

  document.addEventListener('change', ev => { if (ev.target.matches && ev.target.matches('select.zipsel')) ev.target.classList.toggle('on', !!ev.target.value); });
  document.addEventListener('change', ev => {  // (n-th: its number field)
    if (ev.target.matches && ev.target.matches('.matchsel select[data-r="match"]')) {
      const n = ev.target.parentNode.querySelector('[data-r="nth"]');
      if (n) { n.hidden = ev.target.value !== 'nth'; if (!n.hidden) n.focus(); }
    }
  }, true);
}
export const matchOf = (sel, nth) => sel === 'nth' ? String(Math.max(0, parseInt(nth, 10) || 0)) : /^\d+$/.test(String(sel ?? '')) ? String(sel) : (sel || 'last');
export const axisText = a => `${a.name} = ${splitVals(a.values).join(', ')}${zipOf(a) ? ` (paired ${zipOf(a)})` : ''}`;
export function changeHtml([k, a, b]) {
  const qq = v => v === '' || v === undefined || v === null ? '<span class="meta">(empty)</span>' : typeof v === 'boolean' ? (v ? 'on' : 'off')
    : typeof v === 'object' ? `<code>${esc(JSON.stringify(v))}</code>` : `<code>${esc(v)}</code>`;  // (a key without a branch of its own: never [object Object])
  const plusMinus = (xs, ys, T) => [...ys.filter(x => !xs.includes(x)).map(x => `<span class="da">+ ${esc(T(x))}</span>`), ...xs.filter(x => !ys.includes(x)).map(x => `<span class="dr">− ${esc(T(x))}</span>`)].join(' ');
  const byName = (xs, ys, show, txt, changed) => {
    const A = new Map(xs.map(x => [x.name, x])), B = new Map(ys.map(x => [x.name, x])), L = [];
    for (const [n, x] of B) if (!A.has(n)) L.push(`<div><span class="da">added</span> ${show(x)}</div>`);
    for (const [n, x] of A) if (!B.has(n)) L.push(`<div><span class="dr">removed</span> ${show(x)}</div>`);
    for (const [n, x] of B) if (A.has(n) && !same(A.get(n), x)) L.push(`<div><span class="dc">changed</span> ${changed ? changed(A.get(n), x) : txt ? `<code>${esc(n)}</code>${A.get(n).fill !== x.fill ? ` (fill in: ${x.fill ? 'on' : 'off'})` : ''}${A.get(n).text !== x.text ? diffHtml(A.get(n).text, x.text) : ''}` : `${show(A.get(n))} → ${show(x)}`}</div>`);
    return L.join('');
  };
  let body;
  const per = x => { try { return x.startsWith('{"') ? JSON.parse(x) : null; } catch (e) { return null; } };  // (a job script per code)
  if (k === 'script' && (per(a) || per(b))) {
    const A = per(a) || {}, B = per(b) || {}, all = [...new Set([...Object.keys(A), ...Object.keys(B)])];
    body = all.filter(c => A[c] !== B[c]).map(c => `<div class="meta">${esc(cT(c))}</div>${diffHtml(A[c] ?? (per(a) ? '' : a), B[c] ?? (per(b) ? '' : b))}`).join('');
  }
  else if (k === 'script' || k === 'hooks' || k === 'setup' || k === 'sbatch') body = diffHtml(a, b);
  else if (k === 'steps') body = byName(a, b, x => `<code>${esc(x.name)}</code>`, false, (x, y) => {
    const L = ['time', 'code', 'tasks', 'when', 'file'].filter(f => (x[f] || '') !== (y[f] || '')).map(f => `${f} ${qq(x[f])} → ${qq(y[f])}`);
    if (!same(x.outputs, y.outputs)) L.push(`output files: ${esc(y.outputs.map(o => o.name).join(', ') || 'none')}`);
    if (!same(x.machines, y.machines)) L.push(`versions for other machines: ${y.machines.length}`);
    return `<code>${esc(y.name)}</code>${L.length ? ': ' + L.join(' · ') : ''}${x.script !== y.script ? diffHtml(x.script, y.script) : ''}`;
  });
  else if (k === 'machine_rows') body = (b || []).map(m => `<code>${esc((m.machines || []).map(tT).join(', ') || 'no machine')}</code>`).join(', ') || 'none';
  else if (k === 'codes' || k === 'targets') body = plusMinus(a, b, k === 'codes' ? cT : tT);
  else if (k === 'run_groups') body = (x => x.length ? x.map(g => `[${g.map(y => esc(buildT(y))).join(' + ')}]`).join(', ') : 'each build alone')(JSON.parse(b || '[]'));
  else if (k === 'variants_of') body = Object.keys({...a, ...b}).filter(c => !same(a[c], b[c])).map(c => `<code>${esc(cT(c))}</code>: ${esc((b[c] || []).join(', ') || '—')}`).join('; ');
  else if (k === 'variants') body = plusMinus(a, b, x => x);
  else if (k === 'scaling') body = `${esc(scalingText(a))} → <b>${esc(scalingText(b))}</b>`;
  else if (k === 'profile') body = `${esc(profText(a))} → <b>${esc(profText(b))}</b>`;
  else if (k === 'axes') body = byName(a, b, x => `<code>${esc(axisText(x))}</code>`);
  else if (k === 'had') body = Object.entries(b).map(([n, v]) => `<code>${esc(`${n} = ${v}`)}</code>`).join(', ');
  else if (k === 'computed') body = byName(a, b, x => `<code>${esc(x.name + ' = ' + x.expr)}</code>`);
  else if (k === 'shared') body = `${esc(sharedText(a || {}))} → <b>${esc(sharedText(b || {}))}</b>`;
  else if (k === 'keep_std') { const kept = s => ['stdout', 'stderr'].filter(x => (s || {})[x]).join(' ') || 'none'; body = `${esc(kept(a))} → <b>${esc(kept(b))}</b>`; }
  else if (k === 'one_script') { const one = x => x ? 'one for all' : 'one per code and run group'; body = `${one(a)} → <b>${one(b)}</b>`; }
  else if (k === 'jobs') body = Array.from({length: Math.max(a.length, b.length)}, (_, i) => [a[i], b[i]]).map(([x, y], i) => {
    if (same(x, y)) return '';
    const w = `job script ${i + 2}`, ms = j => (j.machines || []).map(m => `<code>${esc(tT(m))}</code>`).join(', ') || '<span class="meta">no machine</span>';
    if (!x) return `<div><span class="da">added</span> ${w}, for ${ms(y)}</div>`;
    if (!y) return `<div><span class="dr">removed</span> ${w}, for ${ms(x)}</div>`;
    const L = [];
    if (!same(x.machines || [], y.machines || [])) L.push(plusMinus(x.machines || [], y.machines || [], tT));
    if ((x.tasks || '') !== (y.tasks || '')) L.push(`tasks ${qq(x.tasks || '')} → ${qq(y.tasks || '')}`);
    if (!same(x.profile || {tool: ''}, y.profile || {tool: ''})) L.push(`profiling ${esc(profText(x.profile))} → <b>${esc(profText(y.profile))}</b>`);
    return `<div><span class="dc">changed</span> ${w}${L.length ? ': ' + L.join(' · ') : ''}${(x.script || '') !== (y.script || '') ? diffHtml(x.script || '', y.script || '') : ''}</div>`;
  }).join('');
  else if (k === 'build') body = buildChangeHtml(a, b);
  else if (k === 'files') body = byName(a, b, x => `<code>${esc(x.name)}</code>`, true);
  else if (k === 'outputs') body = byName(a, b, x => `<code>${esc(x.name === x.path ? x.path : x.name + ': ' + x.path)}</code>${x.when ? ` only if <code>${esc(x.when)}</code>` : ''}`);
  else if (k === 'extract') body = byName(a, b, x => `<code>${esc(exText(x))}</code>`);
  else if (k === 'never') body = byName(...[a, b].map(xs => (Array.isArray(xs) ? xs : []).map(x => ({...x, name: JSON.stringify(x)}))), x => `${x.machine ? `<code>${esc(tT(x.machine))}</code>` : 'every machine'}${x.when ? ` only if <code>${esc(x.when)}</code>` : ''}${x.why ? ` (${esc(x.why)})` : ''}`);
  else if (k === 'code') body = `${qq(a && cT(a))} → ${qq(b && cT(b))}`;
  else body = `${qq(a)} → ${qq(b)}`;
  const label = esc(LABELS[k] || k);
  return `<tr><th>${formTab(k) ? `<a${asBtn()} data-sftab="${formTab(k)}" title="Go to it">${label}</a>` : label}</th><td>${body}</td></tr>`;
}
