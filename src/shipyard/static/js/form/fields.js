// The form's fields: where their problems are, values and ranges, scaling, the codes, units and groups of runs
import {app} from '../app.js';
import {hmShown} from '../lib/hm.js';
import {buildT, cT, msgT} from '../lib/names.js';
import {toast} from '../lib/toast.js';
import {$, asBtn, esc, same} from '../lib/util.js';
import {fieldRow, mdField, mdText} from '../lib/widgets.js';
import {syncRoute} from '../nav.js';
import {leavePost} from '../plot/tab.js';
import {showScriptUnit} from '../runs/events.js';
import {runsN} from '../runs/facts.js';
import {loadPost} from '../runs/post.js';
import {loadStudyForm, runToml} from '../runs/study.js';
import {renderRun} from '../runs/view.js';
import {jobToggle, jobsOf} from './jobs.js';
import {showFormTab} from './preview.js';
import {formDirty} from './read.js';
import {errSpot} from './spots.js';
import {stepFieldOf, stepOfField} from './steps.js';
export function sfld(label, key, value, o = {}) {
  const ph = o.ph ? ` placeholder="${esc(o.ph)}"` : '';
  const input = o.html !== undefined ? o.html : o.md ? mdField(`<textarea data-s="${key}" class="mdta" rows="${Math.max(3, Math.min(16, String(value || '').split('\n').length + 1))}" spellcheck="true"${ph}>${esc(value)}</textarea>`, value, `study/${app.runNew ? '' : app.runSel}:${key}`, label)
    : o.area ? `<textarea data-s="${key}"${o.lang ? ` data-lang="${o.lang}"` : ''} class="${o.mono ? 'mono' : ''}" rows="${o.rows || Math.min(16, String(value || '').split('\n').length + 1)}" spellcheck="false"${ph}>${esc(value)}</textarea>`
    : `<input type="text" data-s="${key}" class="${o.mono ? 'mono' : ''}" value="${esc(value)}" spellcheck="false"${ph}${o.list ? ` list="${o.list}"` : ''}>`;
  return fieldRow(label, input, o.hint ? `<div class="hint">${o.hint}</div>` : '');
}
// The fields a problem names (*tasks per run*): a link to it (only: to it alone, also where what it lacks is named in
// another; the field marked: form/marks.js)
const FIELD_LINKS = ['tasks per run'];
const probHtml = text => esc(msgT(text)).replace(/\*([^*]+)\*/g, (m, n) => FIELD_LINKS.includes(n) ? `<a${asBtn()} data-errgo="${esc(JSON.stringify({...errSpot(text), only: true}))}" title="Go to the field">${n}</a>` : m);
// What finds an unknown name in a field: {name}, {name[0]}, or the name alone within an expression ({min(n, name)};
// bare: the field is one, without braces); not ${name} (the shell's) nor {{name}} (as it is)
function phRe(ph, bare) {
  const n = ph.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), EXPR = '[\\w \\t[\\]().,+\\-*/%:]*';
  return new RegExp(bare ? `\\b${n}\\b` : `(?<![\\$\\{])\\{${n}(?:\\[[^\\]]*\\])?\\}|(?<=(?<![\\$\\{])\\{${EXPR})(?<![\\w.:])${n}(?![\\w.:]|\\s*\\()(?=${EXPR}\\})`);
}
// The card of a job script a problem names (form/spots.js): 0 the study's own, also of machines that have none
const jobCard = j => !j ? 0 : j.n ? j.n - 1 : jobsOf(app.runForm).findIndex(x => (x.machines || []).some(m => j.on.includes(m))) + 1;
// The code's or run group's whose job script a problem names (form/spots.js), where each has its own: its key (a run group
// by its builds: the form's numbers may be others)
function unitKey(sp) {
  const f = app.runForm, us = sp.of && sp.css === '[data-s="script"]' && f && f.scripts && !f.one_script && !jobCard(sp.job) ? formUnits(f) : [], {code, group, builds} = sp.of || {};
  const u = us.length < 2 ? null : code ? us.find(x => x.key === code) : us.find(x => x.group !== undefined && same([...x.builds].sort(), [...builds].sort())) || us.find(x => x.group === group - 1);
  return u ? u.key : sp.unit;
}
// The field of a spot (form/spots.js) in the form shown, and what to select in it: {el, a, b (the line, the placeholder
// in it), tab}
export function errField(sp) {
  const form = $('#study-form');
  if (!form) return null;
  const re = sp.ph ? phRe(sp.ph, sp.bare) : null, card = jobCard(sp.job), unit = unitKey(sp);
  if (unit && unit !== curUnit(app.runForm).key) return {tab: 'script'};  // (another's job script is shown)
  let el = null;
  if (sp.path) el = stepFieldOf(form, sp.path) || null;  // (a study of data points: a step's field, a row of some machines)
  else if (sp.css) el = form.querySelector(card ? `[data-jcard="${card}"] ${sp.css.replace('data-s=', 'data-j=')}` : sp.css);
  else if (sp.row) {  // (in: within that part only, e.g. a code's changes to the build; i: the how-manieth row there; no name: the row whose field has the placeholder)
    const rows = [...(sp.in && form.querySelector(sp.in) || form).querySelectorAll(`[data-srow="${sp.row}"]`)], nameOf = x => ((x.querySelector(`[data-r="${sp.key || 'name'}"]`) || {}).value || '').trim();
    const pathOf = x => ((x.querySelector('[data-r="path"]') || {}).value || '').trim();  // (an output file named by its path)
    const fieldOf = x => ((x.querySelector(`[data-r="${sp.field}"]`) || {}).value || '');
    const r = sp.i !== undefined ? rows[sp.i] : sp.name === undefined && !sp.names ? rows.find(x => re && re.test(fieldOf(x))) || rows[0]
      : (sp.names || [sp.name]).map(n => rows.find(x => nameOf(x) === n) || rows.find(x => pathOf(x) === n)).find(Boolean);
    el = r && (r.querySelector(`[data-r="${sp.field}"]`) || r.querySelector(`[data-r="${sp.key || 'name'}"]`));
  }
  if (!el && sp.or && (!sp.or.over || ((form.querySelector('[data-s="scaling.over"]') || {}).value || '').trim() === sp.or.over)) return errField(sp.or);
  if ((!el || (re && !sp.line && !re.test(el.value || ''))) && re && !sp.bare && !sp.only && !sp.job && !unit) {  // (named nowhere, or not in the field named: the field that has it)
    el = [...form.querySelectorAll('textarea, input[type=text]')].find(e => re.test(e.value)) || el;
  }
  if (!el) return sp.tab ? {tab: sp.tab} : null;
  el = hmShown(el);  // (a time's hidden field: its hours)
  const v = el.value || '';
  let a = 0, b = 0;
  if (sp.line) { const ls = v.split('\n'); a = ls.slice(0, sp.line - 1).reduce((n, l) => n + l.length + 1, 0); b = a + (ls[sp.line - 1] || '').length; }
  const hit = re && re.exec(sp.line ? v.slice(a, b) : v);
  if (hit) { a += hit.index; b = a + hit[0].length; }
  return {el, a, b, tab: (el.closest('[data-sfpanel]') || {dataset: {}}).dataset.sfpanel};
}
// A problem's text, with a link to where it is in the form (errSpot)
export const errHtml = msg => { const sp = /\*[^*]+\*/.test(msg) ? null : errSpot(msg); return probHtml(msg) + (sp && !sp.soft ? ` <a${asBtn()} class="errgo" data-errgo="${esc(JSON.stringify(sp))}" title="Go there: ${sp.pp ? 'Post-process' : 'Settings'}, the field">→ ${esc(msgT(sp.label))}</a>` : ''); };
// The problems of one of several job scripts (or of a code's or run group's) in a preview whose run shown is another's
// (its runs', its machines' launch_error): not among its problems
export const oneJob = sp => !!(sp && (sp.job || sp.of));  // (a spot in one of several job scripts)
export const jobErrs = p => !p || p.error ? [] : [...new Set([...(p.runs || []).map(r => r.problem), ...(p.machines || []).map(m => m.launch_error)].filter(x => x && oneJob(errSpot(x)) && !(p.problems || []).includes(x)))];
export async function errGo(sp) {  // (Settings, the form, the field: the line or the placeholder selected)
  if (sp.pp) return ppGo(sp.pp, sp.ppfile);
  if (app.runTab !== 'settings' && !(app.runData && app.runData.error)) {
    if (['process', 'plot'].includes(app.runTab) && !leavePost()) return;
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
  const unit = app.runForm && unitKey(sp);
  if (unit && unit !== curUnit(app.runForm).key) showScriptUnit(unit);  // (another job script: shown first)
  await new Promise(r => setTimeout(r, 30));  // (the code editors set up first: they move their textarea)
  const at = errField(sp);
  if (!at) return toast(sp.ph ? `{${sp.ph}} is not in the study's settings: it is in the configuration (the machine's or the code's run settings)` : 'Not found in the study\'s settings', 7000);
  if (at.tab) showFormTab(at.tab);
  if (!at.el) return;
  const row = at.el.closest('.srow.fcoll.closed');
  if (row) { const tg = row.querySelector('.subtog'); if (tg) tg.click(); }
  const jb = at.el.closest('.jbody[hidden]'); if (jb) jobToggle(+jb.dataset.jbody, true);
  stepOfField(at.el);  // (a step not shown: its tab)
  const bb = at.el.closest('details.bblock:not([open])'); if (bb) bb.open = true;  // (a change to the build closed: opened)
  mdText(at.el);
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
// what tasks per run could be: one per GPU of the scaling, else from the sbatch options
export const tasksHint = f => { const o = ((f.scaling || {}).over || '').trim(); return o && o !== 'nodes' && o !== 'ntasks' ? `{${o}}  (empty: from the sbatch options)` : 'empty: from the sbatch options'; };
export const sselect = (key, value, opts) => `<select data-s="${key}">${opts.map(([v, l]) => `<option value="${esc(v)}" ${v === value ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
// values as typed (as the server's parse_list): separated by commas or new lines (else spaces); start:stop:step (or
// start:stop) its whole numbers, stop included (4:16:4: 4, 8, 12, 16); one in quotes as it is
const RANGE_RE = /^\s*(-?\d+)\s*:\s*(-?\d+)\s*(?::\s*(-?\d+)\s*)?$/;
export function rangeVals(x) {  // (null: not a range; {error}: one that gives no values)
  const m = RANGE_RE.exec(x);
  if (!m) return null;
  const a = +m[1], b = +m[2], k = m[3] !== undefined ? +m[3] : 1;
  if (!k) return {error: `${x.trim()}: a step of 0`};
  if ((b - a) * k < 0) return {error: `${x.trim()}: no values: from ${a} the step ${k} goes away from ${b}${b < a ? ` (down: a step below 0, e.g. ${a}:${b}:-1)` : ''}`};
  const n = Math.floor((b - a) / k) + 1;
  if (n > 10000) return {error: `${x.trim()}: ${n} values (at most 10000)`};
  return Array.from({length: n}, (_, i) => String(a + i * k));
}
export const splitRaw = t => (/[,\n]/.test(t || '') ? String(t).split(/[,\n]+/) : String(t || '').trim().split(/\s+/)).filter(x => x.trim());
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
export const scalingBadText = (bad, k, code = x => `<code>${esc(x)}</code>`) => bad.length ? `${bad.map(code).join(', ')}: ${k === 'counts' ? 'not a whole number (4) or a grid (2x2x1)' : 'not a number or a grid (256x256x256)'}${bad.some(x => /^x|x$|xx/i.test(x)) ? ' (an x too many)' : ''}` : '';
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
  if (f.points) return dataPointCount(f, named);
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
  return `${runs} × ${t} target${t !== 1 ? 's' : ''}${r > 1 ? ` × ${r} repeats` : ''} = <b>${runsN(k * t * r)}</b>${k !== n ? ` (${n * t * r} points in the results)` : ''}${w > 0 ? (w < r ? ` (${k * t * w} warm-up)` : ' <span class="bad">· the warm-up repeats must be fewer than the repeats</span>') : ''}`;
}
// a study of data points: the points of the values × the step scripts (a step of one code: of its builds only), on each
// target, each with its repeats
function dataPointCount(f, named) {
  let prod = named.filter(a => !zipOf(a)).reduce((n, a) => n * axisValues(a).length, 1);
  const sc = f.scaling || {};
  if (sc.kind) prod *= splitVals(sc.counts).length * splitVals(sc.size).length;
  for (const [, as] of Object.entries(zipGroups(f))) prod *= Math.max(...as.map(a => axisValues(a).length));
  const steps = (f.steps || []).filter(s => String(s.name || '').trim() || String(s.script || '').trim());
  const per = buildIds(f).reduce((m, b) => m + steps.filter(s => !s.code || s.code === b.split(':')[0]).length, 0);
  const t = (f.targets || []).length, r = Math.max(1, parseInt(f.repeats) || 1), w = parseInt(f.warmup) || 0, n = prod * per * t;
  const only = steps.some(s => String(s.when || '').trim());  // (a step's condition: some points are none of its)
  const why = `${prod} point${prod !== 1 ? 's' : ''} of the values × ${steps.length} step script${steps.length !== 1 ? 's' : ''}${buildIds(f).length > 1 ? ` × ${buildIds(f).length} builds` : ''}${only ? '; fewer: a step script only where its condition holds (only if)' : ''}`;
  return `<span title="${esc(why)}">${only ? 'at most ' : ''}${n / Math.max(1, t)} data point${n / Math.max(1, t) !== 1 ? 's' : ''}</span> × ${t} target${t !== 1 ? 's' : ''}${r > 1 ? ` × ${r} repeats` : ''} = <b>${n * r} repeat${n * r !== 1 ? 's' : ''}</b>${w > 0 ? (w < r ? ` (${n * w} warm-up)` : ' <span class="bad">· the warm-up repeats must be fewer than the repeats</span>') : ''}`;
}
export const ONE_TIP = 'In one run: all its values go into each run, instead of a run per value (the runs are not multiplied by it). The job script goes through them: a block # shipyard: for NAME … # shipyard: end (written once per value, {NAME} that value), or {NAME} (all of them, separated by spaces) in a loop of your own. Each value is still a point of its own in the results and plots: give each its own output file ({NAME} in its path). Not for a value compiled in, nor one the #SBATCH lines use. Paired values: the group.';
export const formCodes = f => ((f && f.codes && f.codes.length ? f.codes : [f && f.code]) || []).filter(Boolean);  // (the study's codes)
// The builds of a study: each code with each of its variants, CODE:VARIANT. Builds can share runs (run groups,
// numbered 1, 2 … in the form): a run has a build of each; the others run alone
const variantsOfForm = (f, c) => ((((f.variants_of || {})[c]) || (c === f.code ? f.variants : null) || ['default'])).filter(Boolean);
export const formRuns = f => formCodes(f).length > 0 && (f.targets || []).length > 0;  // (a code and a machine: else no run, no build)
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
    .map(([k, l, tt]) => `<a${asBtn((k === 'one') === !!f.one_script)} class="${(k === 'one') === !!f.one_script ? 'on' : ''}" data-sfmode="${k}" title="${esc(tt)}">${l}</a>`).join('')}</span>`;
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
  return `<div class="row" style="margin:4px 0;gap:6px">${oneBox}<span class="segs" style="margin-bottom:0">${units.map(u => `<a${asBtn(u.key === cur.key)} class="${u.key === cur.key ? 'on' : ''}" data-sfscode="${esc(u.key)}" title="the job script of ${esc(u.group !== undefined ? u.builds.map(buildT).join(' + ') : u.label + "'s builds that run alone")}">${esc(u.label)}</a>`).join('')}</span>
    <span class="meta">${cur.group !== undefined ? `the job script of the runs of ${cur.builds.map(x => esc(buildT(x))).join(' + ')}` : `the job script of ${esc(cur.label)}'s runs (${cur.builds.map(x => esc(buildT(x))).join(', ')}, each alone)`} (each its own #SBATCH options)</span>
    <span style="margin-left:auto">${same.map(u => `<button class="small" data-sfscopy="${esc(u.key)}" title="Replace this job script with that of ${esc(u.label)}">Copy from ${esc(u.label)}</button>`).join('')}</span></div>${help}`;
}
