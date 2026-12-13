// The form's fields: their problems marked, values and ranges, scaling, the codes, units and groups of runs
import {app} from '../app.js';
import {buildT, cT} from '../lib/names.js';
import {toast} from '../lib/toast.js';
import {$, esc, mdHtml} from '../lib/util.js';
import {syncRoute} from '../nav.js';
import {plotDirty} from '../plot/data.js';
import {loadPost, postDirty} from '../runs/post.js';
import {loadStudyForm, runToml} from '../runs/study.js';
import {renderRun} from '../runs/view.js';
import {checkMarks} from './check.js';
import {jobToggle} from './jobs.js';
import {showFormTab} from './preview.js';
import {formDirty} from './read.js';
export function sfld(label, key, value, o = {}) {
  const ph = o.ph ? ` placeholder="${esc(o.ph)}"` : '';
  const input = o.html !== undefined ? o.html : o.md ? `<textarea data-s="${key}" class="mdta" data-md rows="${Math.max(3, Math.min(16, String(value || '').split('\n').length + 1))}" spellcheck="true"${ph}>${esc(value)}</textarea><div class="mdprev md">${mdHtml(value)}</div>`
    : o.area ? `<textarea data-s="${key}"${o.lang ? ` data-lang="${o.lang}"` : ''} class="${o.mono ? 'mono' : ''}" rows="${o.rows || Math.min(16, String(value || '').split('\n').length + 1)}" spellcheck="false"${ph}>${esc(value)}</textarea>`
    : `<input type="text" data-s="${key}" class="${o.mono ? 'mono' : ''}" value="${esc(value)}" spellcheck="false"${ph}${o.list ? ` list="${o.list}"` : ''}>`;
  return `<label>${label}</label><div>${input}${o.hint ? `<div class="hint">${o.hint}</div>` : ''}</div>`;
}
// The fields a problem names (*tasks per run*): a link to it, and the field marked while the preview has the problem
const FIELD_LINKS = {'tasks per run': ['script', 'tasks']};
export const probHtml = text => esc(text).replace(/\*([^*]+)\*/g, (m, n) => FIELD_LINKS[n] ? `<a data-sffield="${FIELD_LINKS[n][1]}" data-sftab="${FIELD_LINKS[n][0]}" title="Go to the field">${n}</a>` : m);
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
    app.runTab = 'settings'; syncRoute();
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
    app.runTab = 'process'; syncRoute();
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
// The fields marked: those the preview's problems name (FIELD_LINKS), and those the draft check's errors name (form/
// check.js: the message under the field); their tabs get '!'
export function markFields() {
  const root = $('#study-form');
  if (!root) return;
  for (const e of root.querySelectorAll('[data-ckerr]')) e.remove();
  for (const e of root.querySelectorAll('[data-ckmark]')) { e.removeAttribute('data-ckmark'); e.classList.remove('ferr'); e.setAttribute('aria-invalid', 'false'); }
  const probs = fieldProblems(), tabs = new Set();
  for (const [, [tab, key]] of Object.entries(FIELD_LINKS)) {
    const el = root.querySelector(`[data-s="${key}"]`), msg = probs[key];
    if (el) { el.classList.toggle('ferr', !!msg); el.setAttribute('aria-invalid', msg ? 'true' : 'false'); }
    const box = root.querySelector(`[data-ferr="${key}"]`);
    if (box) box.innerHTML = msg ? '⚠ ' + esc(msg.replace(/\*([^*]+)\*/g, '$1')) : '';
    if (msg) tabs.add(tab);
  }
  for (const m of checkMarks(root)) {
    if (m.tab) tabs.add(m.tab);
    if (!m.el || m.el.dataset.ckmark !== undefined) continue;  // (one message a field)
    const shown = m.el.classList.contains('ferr');  // (the preview's problem: its message is there)
    m.el.classList.add('ferr'); m.el.setAttribute('aria-invalid', 'true'); m.el.dataset.ckmark = '';
    const at = m.el.closest('.ced') || m.el, near = at.nextElementSibling;
    if (shown || (near && near.matches('.err-inline') && near.textContent.trim())) continue;  // (said there: the client's own check)
    const box = document.createElement('div');
    box.className = 'fielderr'; box.dataset.ckerr = ''; box.textContent = '⚠ ' + m.msg;
    at.after(box);
  }
  for (const tb of root.querySelectorAll('.stabs [data-sftab]')) tb.classList.toggle('haserr', tabs.has(tb.dataset.sftab));
}
// what tasks per run could be: one per GPU of the scaling, else from the #SBATCH lines
export const tasksHint = f => { const o = ((f.scaling || {}).over || '').trim(); return o && o !== 'nodes' && o !== 'ntasks' ? `{${o}}  (empty: from the #SBATCH lines)` : 'empty: from the #SBATCH lines'; };
export const sselect = (key, value, opts) => `<select data-s="${key}">${opts.map(([v, l]) => `<option value="${esc(v)}" ${v === value ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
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
export const splitVals = t => splitRaw(t).flatMap(x => { const r = rangeVals(x); return r && !r.error ? r : [x]; });
export const axisValues = a => splitVals(a.values);
// under a value's field: what its ranges give (4:16:4 = 4, 8, 12, 16), or what is wrong with one
export function rangeNoteHtml(t) {
  const rs = splitRaw(t).map(rangeVals).filter(Boolean);
  if (!rs.length) return '';
  const bad = rs.find(r => r.error);
  if (bad) return `<span class="bad">${esc(bad.error)}</span>`;
  const v = splitVals(t);
  return `<span class="meta">= ${esc(v.length > 12 ? [...v.slice(0, 10), '…', v[v.length - 1]].join(', ') : v.join(', '))} (${v.length} value${v.length > 1 ? 's' : ''})</span>`;
}
// the counts or sizes of the scaling that do not read (as the server checks them): x1x2x2x2 (an x too many), 2xx2, 1x0, 4a
const NUM_RE = '\\d+(?:\\.\\d*)?(?:e[+-]?\\d+)?';
export const scalingBad = (text, k) => splitVals(text).map(x => x.trim()).filter(x =>
  !(k === 'counts' ? /^0*[1-9]\d*(?:\s*x\s*0*[1-9]\d*)*$/i : new RegExp(`^${NUM_RE}(?:\\s*x\\s*${NUM_RE})*$`, 'i')).test(x));
export const scalingBadText = (bad, k) => bad.length ? `${bad.map(x => `<code>${esc(x)}</code>`).join(', ')}: ${k === 'counts' ? 'not a whole number (4) or a grid (2x2x1)' : 'not a number or a grid (256x256x256)'}${bad.some(x => /^x|x$|xx/i.test(x)) ? ' (an x too many)' : ''}` : '';
export function markScaling(inp) {  // (the field red, and what does not read below it)
  const k = inp.dataset.s.split('.')[1], bad = scalingBad(inp.value, k), m = inp.closest('.vrow') && inp.closest('.vrow').querySelector(`[data-scbad="${k}"]`);
  inp.classList.toggle('invalid', bad.length > 0);
  if (m) m.innerHTML = scalingBadText(bad, k);
}
// a value's group of paired values: '' (not paired: every combination), else its name (A, B …: the values of a group go
// through their values together, the groups are crossed); true: the one group of before
export const zipOf = a => a.zip === true ? 'A' : String(a.zip || '').trim();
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
export const ONE_TIP = 'In one run: all its values go into each run, instead of a run per value (the runs are not multiplied by it). The job script goes through them: a block # shipyard: for NAME … # shipyard: end (written once per value, {NAME} that value), or {NAME} (all of them, separated by spaces) in a loop of your own. Each value is still a point of its own in the results and plots: give each its own output file ({NAME} in its path). Not for a value compiled in, nor one the #SBATCH lines use. Paired values: the group.';
export const formCodes = f => ((f && f.codes && f.codes.length ? f.codes : [f && f.code]) || []).filter(Boolean);  // (the study's codes)
// The builds of a study: each code with each of its variants, CODE:VARIANT. Builds can share runs (run groups,
// numbered 1, 2 … in the form): a run has a build of each; the others run alone
const variantsOfForm = (f, c) => ((((f.variants_of || {})[c]) || (c === f.code ? f.variants : null) || ['default'])).filter(Boolean);
export const buildIds = f => formCodes(f).flatMap(c => variantsOfForm(f, c).map(v => `${c}:${v}`));
export const tgGroups = f => { const ids = buildIds(f); return (f.run_groups || []).map(g => (Array.isArray(g) ? g : (g && g.builds) || []).filter(x => ids.includes(x))); };
// what makes runs of its own, a job script each (tab Job script): a code's builds that run alone, each group of two or more
export function formUnits(f) {
  const gs = tgGroups(f), ids = buildIds(f), grouped = new Set(gs.filter(g => g.length > 1).flat()), out = [];
  for (const c of formCodes(f)) { const solo = ids.filter(x => x.split(':')[0] === c && !grouped.has(x)); if (solo.length) out.push({key: c, builds: solo, label: cT(c)}); }
  gs.forEach((g, k) => { if (g.length > 1) out.push({key: `group:${k + 1}`, builds: g, label: `run group ${k + 1}`, group: k}); });
  return out;
}
export const unitCodes = u => [...new Set(u.builds.map(x => x.split(':')[0]))];
export const curUnit = f => (us => us.find(u => u.key === app.sfScriptCode) || us[0] || {key: f.code, builds: [], label: cT(f.code)})(formUnits(f));
// the builds and how they run (tab Where): a select each, its run group: –, 1, 2 …
export function runGroupsHtml(f) {
  const ids = buildIds(f), gs = tgGroups(f), units = formUnits(f);
  const max = Math.max(1, Math.min(Math.floor(ids.length / 2), gs.filter(g => g.length > 1).length + 1), gs.length);
  const num = x => gs.findIndex(g => g.includes(x)) + 1;
  const rows = ids.map(x => `<tr><td class="mono">${esc(buildT(x))}</td><td><select data-tg="${esc(x)}" title="builds with the same number share a run (one job, a job script that runs each); –: a run of its own">${['', ...Array.from({length: max}, (_, i) => String(i + 1))].map(v => `<option value="${v}" ${String(num(x) || '') === v ? 'selected' : ''}>${v || '–'}</option>`).join('')}</select></td></tr>`).join('');
  const runsOf = units.flatMap(u => u.group !== undefined ? [`[${u.builds.map(x => esc(buildT(x))).join(' + ')}]`] : u.builds.map(x => `[${esc(buildT(x))}]`));
  const lonely = gs.map((g, k) => g.length === 1 ? `${k + 1}` : '').filter(Boolean);
  return `<table class="kv tgtable"><tr><th>build</th><th>run group</th></tr>${rows}</table>
    <div class="meta" style="margin-top:4px">${ids.length} builds in ${runsOf.length} run${runsOf.length !== 1 ? 's' : ''} per point: ${runsOf.join(', ')}</div>
    ${units.length > 1 ? `<div class="row" style="margin-top:4px;gap:6px"><span class="meta">job scripts (tab Job script):</span>${scriptModeHtml(f)}</div>` : ''}
    ${lonely.length ? `<div class="warnt">run group ${lonely.join(', ')}: one build alone (it runs alone): give it another build, or –</div>` : ''}`;
}
export function codeSelHtml(f, v, title, all = true) {  // (several codes: which one a use, file, edit or value taken is of)
  const fc = formCodes(f);
  if (fc.length < 2 && !v) return '';
  const opts = [...(all ? [['', 'every code']] : v ? [] : [['', 'choose the code…']]), ...fc.map(x => [x, cT(x)]), ...(v && !fc.includes(v) ? [[v, cT(v) + ' (not a code of the study)']] : [])];
  return `<select data-r="code" title="${esc(title)}" class="${!v && !all ? 'bad' : ''}">${opts.map(([x, l]) => `<option value="${esc(x)}" ${x === (v || '') ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
}
function scriptModeHtml(f) {  // (several kinds of runs: one job script for all, or one per code's builds that run alone and per run group)
  if (formUnits(f).length < 2) return '';
  return `<span class="segs" style="margin-bottom:0" title="the job scripts of the study's runs">${[
    ['one', 'one job script for all', "One job script for every run: each code's lines in a # shipyard: for CODE block, written only into the runs that have a build of the code (study.toml: script = \"job.sbatch\")"],
    ['each', 'a job script per code and run group', "A job script of each code's builds that run alone and of each run group, each its own #SBATCH options and lines (study.toml: script = { CODE = … }, run_groups = [{ builds = […], script = … }])"]]
    .map(([k, l, tt]) => `<a class="${(k === 'one') === !!f.one_script ? 'on' : ''}" data-sfmode="${k}" title="${esc(tt)}">${l}</a>`).join('')}</span>`;
}
export function scriptCodesHtml(f) {  // (several job scripts: a code's builds that run alone, each run group; one shown)
  const units = formUnits(f), cur = curUnit(f);
  const help = cur.group !== undefined ? `<div class="help" style="margin:4px 0">One job script runs ${cur.builds.map(x => `<code>${esc(buildT(x))}</code>`).join(' + ')} (run group ${cur.group + 1}): each code's environment <code>{CODE.env}</code> on a line of its own before its launch, best each in a subshell ( … ), its build <code>{CODE.prefix}</code>${unitCodes(cur).map(c => [c, cur.builds.filter(x => x.split(':')[0] === c)]).filter(([, bs]) => bs.length > 1).map(([c, bs]) => `; ${esc(cT(c))} has several builds here: each by name, ${bs.map(b => `<code>{${esc(b)}.env}</code>`).join(', ')} and <code>{${esc(bs[0])}.prefix}</code> …, or a <code># shipyard: for ${esc(c)}</code> … <code># shipyard: end</code> block, written once per build (<code>{${esc(c)}.env}</code>, <code>{${esc(c)}.prefix}</code>, <code>{${esc(c)}.variant}</code> that build's: no loop variable of its own), e.g.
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
    return `<div class="row" style="margin:4px 0;gap:6px">${oneBox}<span class="meta">for every run: ${units.map(u => u.group !== undefined ? `[${u.builds.map(x => esc(buildT(x))).join(' + ')}]` : u.builds.map(x => `[${esc(buildT(x))}]`).join(', ')).join(', ')}</span></div>
    <div class="help" style="margin:4px 0">Each code's lines in a block <code># shipyard: for CODE</code> … <code># shipyard: end</code>: written into the runs that have a build of the code (in a run group once per build, <code>{code}</code>, <code>{variant}</code>, <code>{CODE.env}</code>, <code>{CODE.prefix}</code> that build's), left out of the others; in the runs of a build alone <code>{CODE.env}</code>, <code>{CODE.prefix}</code> are its environment and build. Lines outside the blocks: in every run. E.g.
<pre class="mono" style="margin:4px 0">${esc(codes.map(c => `# shipyard: for ${c}
(
  {${c}.env}
  {launcher} {${c}.prefix}/bin/PROGRAM > {point_dir}/out.txt
)
# shipyard: end`).join('\n'))}</pre></div>`;
  }
  const same = units.filter(u => u.key !== cur.key && (u.group !== undefined) === (cur.group !== undefined));
  return `<div class="row" style="margin:4px 0;gap:6px">${oneBox}<span class="segs" style="margin-bottom:0">${units.map(u => `<a class="${u.key === cur.key ? 'on' : ''}" data-sfscode="${esc(u.key)}" title="the job script of ${esc(u.group !== undefined ? u.builds.map(buildT).join(' + ') : u.label + "'s builds that run alone")}">${esc(u.label)}</a>`).join('')}</span>
    <span class="meta">${cur.group !== undefined ? `the job script of the runs of ${cur.builds.map(x => esc(buildT(x))).join(' + ')}` : `the job script of ${esc(cur.label)}'s runs (${cur.builds.map(x => esc(buildT(x))).join(', ')}, each alone)`} (each its own #SBATCH options)</span>
    <span style="margin-left:auto">${same.map(u => `<button class="small" data-sfscopy="${esc(u.key)}" title="Replace this job script with that of ${esc(u.label)}">Copy from ${esc(u.label)}</button>`).join('')}</span></div>${help}`;
}
