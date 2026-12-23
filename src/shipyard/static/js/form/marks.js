// The study form's marks: each problem on its field (red, aria-invalid, its message under it) and its tab ('!'): the
// draft check's errors (form/check.js), the preview's problems, and the marks of the page's own checks
import {app} from '../app.js';
import {msgT} from '../lib/names.js';
import {$, esc} from '../lib/util.js';
import {formCheckOf} from './check.js';
import {curUnit, errField, formUnits, jobErrs, pointCount, rangeVals, scalingBad, scalingBadText, splitRaw} from './fields.js';
import {readStudyForm} from './read.js';
import {errSpot} from './spots.js';
import {stepFieldOf, stepOfField} from './steps.js';
let marks = [];  // ([{el (null: only the tab), tab, msg, blocking (Save would refuse it)}] as marked last)
let fmarkN = 0;  // (the message boxes' ids: ferr-N)
const clientMarks = [programSpots];  // (the page's own checks, fns of the form: [spot (form/spots.js) with its msg])
const tabOf = el => (el.closest('[data-sfpanel]') || {dataset: {}}).dataset.sfpanel;
// The field of an error's path (the form's keys down to it: ['scaling', 'counts'], ['axes', 2, 'values'], ['jobs', 0,
// 'script']): {el, tab}; {tab} when only its tab is known
const ROWS = ['axes', 'computed', 'files', 'outputs', 'never'];
function fieldOfPath(root, path, tab) {
  if (!Array.isArray(path) || !path.length) return {tab};
  const [k, i, f] = path;
  let el = null;
  if (ROWS.includes(k) && Number.isInteger(i)) {
    const row = root.querySelectorAll(`[data-srow="${k}"]`)[i];
    el = row && ((f && row.querySelector(`[data-r="${f}"]`)) || row.querySelector('input[type=text], textarea'));
  } else if (k === 'build') {  // (['build', CODE, 'markers', 2, 'file'], ['build', CODE, 'ref'], …: of the code's block)
    const box = root.querySelector(`[data-bcode="${CSS.escape(String(i))}"]`), [, , kind, n, key] = path;
    if (box && (kind === 'ref' || kind === 'target')) el = box.querySelector(`[data-b="${kind}"]`);
    else if (box && kind) {
      const row = Number.isInteger(n) ? box.querySelectorAll(`[data-srow="${kind}"]`)[n] : null;
      el = row ? (key && row.querySelector(`[data-r="${key}"]`)) || row.querySelector('input[type=text], textarea') : null;
    }
    if (!el) tab = tab || 'build';
  } else if (k === 'jobs' && Number.isInteger(i)) {
    el = root.querySelector(`[data-jcard="${i + 1}"] [data-j="${f}"]`);
  } else if (k === 'steps' || k === 'machine_rows') {  // (a study of data points: a step's field, shown)
    el = stepFieldOf(root, path) || null;
    stepOfField(el);
  } else if (k === 'scripts') {
    el = (e => e && (!e.dataset.unit || e.dataset.unit === i) ? e : null)(root.querySelector('[data-s="script"]'));
  } else if (path.every(x => typeof x === 'string')) {
    el = root.querySelector(`[data-s="${CSS.escape(path.join('.'))}"]`);
  }
  return {el, tab: tab || (el && tabOf(el))};
}
function collect(root, f) {  // (the first message of a field wins: the check's, the preview's error, its problems, the page's)
  const out = [], seen = new Set();
  const add = (at, msg, blocking) => {
    if (!at || (!at.el && !at.tab) || !msg || (at.el && seen.has(at.el))) return;
    if (at.el) seen.add(at.el);
    out.push({el: at.el || null, tab: at.tab || (at.el && tabOf(at.el)), msg: msgT(msg).replace(/\*([^*]+)\*/g, '$1'), blocking});
  };
  const spotOf = x => { const sp = errSpot(x); return sp && errField(sp); };
  const d = formCheckOf(), p = app.runPrev;
  for (const e of (d && d.errors) || []) add(fieldOfPath(root, e.path, e.tab), e.msg, true);
  if (p && p.error) add(spotOf(p.error), p.error, true);
  for (const x of p ? [...(p.problems || []), ...(p.runs || []).map(r => r.problem), ...jobErrs(p)] : []) if (x) add(spotOf(x), x, false);
  for (const fn of clientMarks) for (const sp of fn(f)) add(errField(sp) || (sp.tab ? {tab: sp.tab} : null), sp.msg, false);
  return out;
}
// The fields marked, each with its message: in the field's own box ([data-ferr=KEY]), in the page's own check's below
// it (.err-inline: said there), else a box after it ([data-fmark]; in a value's row, across the row); their tabs '!'
export function markFields() {
  const f = $('#study-form') && readStudyForm(), root = $('#study-form');  // (read first: a change not drawn yet is drawn)
  if (!root) { marks = []; return; }
  marks = collect(root, f);
  const on = new Set(marks.map(m => m.el).filter(Boolean)), tabs = new Set(marks.map(m => m.tab));
  for (const e of root.querySelectorAll('[data-fmark]')) e.remove();
  for (const e of root.querySelectorAll('[data-ferr]')) e.textContent = '';
  for (const e of root.querySelectorAll('.ferr')) if (!on.has(e)) { e.classList.remove('ferr'); e.removeAttribute('aria-invalid'); e.removeAttribute('aria-describedby'); }
  for (const {el, msg} of marks) {
    if (!el) continue;
    el.classList.add('ferr'); el.setAttribute('aria-invalid', 'true');
    const at = el.closest('.ced, .hm') || el, near = at.nextElementSibling;  // (an editor, a time's fields: after them)
    let box = el.dataset.s && root.querySelector(`[data-ferr="${CSS.escape(el.dataset.s)}"]`);
    if (box) box.textContent = '⚠ ' + msg;
    else if (near && near.matches('.err-inline') && near.textContent.trim()) box = near;
    else {
      box = document.createElement('div');
      box.className = 'fielderr'; box.dataset.fmark = ''; box.textContent = '⚠ ' + msg;
      const row = el.closest('.vrow, .brow, .srow.never');  // (a value's row, a change to the build's, a rule of never run: across it, below)
      if (row) row.append(box); else at.after(box);
    }
    if (!box.id) box.id = `ferr-${++fmarkN}`;
    el.setAttribute('aria-describedby', box.id);
  }
  for (const tb of root.querySelectorAll('.stabs [data-sftab]')) tb.classList.toggle('haserr', tabs.has(tb.dataset.sftab));
  paintCounts(f);  // (a mark that stops the count)
}
// The first message of a mark on those tabs (only of those Save would refuse, unless blocking is false): '' if none
export const marksOn = (tabs, {blocking = true} = {}) => (marks.find(m => tabs.includes(m.tab) && (m.blocking || !blocking)) || {}).msg || '';
// The first reason the form has no count of runs (as the server would refuse it), '' if none
export function countBlock(f) {
  const r = String(f.repeats ?? '').trim(), w = String(f.warmup ?? '').trim();
  if (r && !(/^\d+$/.test(r) && +r >= 1)) return 'repeats: a number (1 or more)';
  if (w && !/^\d+$/.test(w)) return `warm-up repeats: a number below the repeats (${/^\d+$/.test(r) ? +r : 1})`;
  for (const a of f.axes || []) {
    const n = (a.name || '').trim();
    if (!n) continue;
    const vs = splitRaw(a.values), bad = vs.map(rangeVals).find(x => x && x.error);
    if (bad) return `${n}: ${bad.error}`;
    if (!vs.length) return `${n}: its values`;
  }
  const sc = f.scaling || {};
  for (const k of ['counts', 'size']) if (sc.kind && scalingBad(sc[k], k).length) return scalingBadText(scalingBad(sc[k], k), k, x => x);
  return '';
}
// The count of runs, or '–' and why there is none (the form's own checks, else a mark Save would refuse on those tabs)
export const countHtml = (f, tabs) => (b => b ? `<span class="bad">– ${f.points ? '' : 'runs: '}${esc(b)}</span>` : pointCount(f))(countBlock(f) || marksOn(tabs));
export function paintCounts(f = readStudyForm()) {  // (What varies', Repeats')
  if (!f) return;
  for (const [id, tabs] of [['#sf-count', ['varies']], ['#sf-rcount', ['varies', 'repeats']]]) { const c = $(id); if (c) c.innerHTML = countHtml(f, tabs); }
}
// PROGRAM in a job script (the example's, not put right): its first line not a comment, in each job script (one of
// a unit not shown: only its tab marked)
const PROGRAM_MSG = 'PROGRAM: the program to run (e.g. {prefix}/bin/app; the build’s programs are listed under the script)';
export function programSpots(f) {
  return jobScripts(f).flatMap(({text, k, ...sp}) => {
    const i = String(text || '').split('\n').findIndex(l => !/^\s*#/.test(l) && /\bPROGRAM\b/.test(l));
    return i < 0 ? [] : [{...sp, line: i + 1, ph: 'PROGRAM', bare: true, tab: 'script', msg: PROGRAM_MSG}];
  });
}
// Every job script of the form: the study's own (one per code and run group: the one shown first, the others by unit),
// then those of some machines ([[job]]: k, from 1): [{text, css (its field), unit, label, k}]
export function jobScripts(f) {
  if (!f) return [];
  if (f.points) return [...(f.steps || []).flatMap((s, i) => [{text: s.script, css: `[data-step="${i}"] [data-st="script"]`, label: `step ${String(s.name || '').trim() || i + 1}`, tab: 'steps'},
    ...(s.machines || []).map((v, k) => ({text: v.script, css: `[data-step="${i}"] [data-stver="${k}"] [data-r="script"]`, label: `step ${String(s.name || '').trim() || i + 1} for ${(v.machines || []).join(', ') || 'other machines'}`, tab: 'steps'}))]),
    {text: f.setup || '', css: '[data-s="setup"]', label: 'the setup', tab: 'steps'}, {text: String(f.sbatch || '').split('\n').map(x => x.trim() && '#SBATCH ' + x).join('\n'), css: '[data-s="sbatch"]', label: 'the sbatch options', tab: 'job'}];  // (a study of data points)
  const us = formUnits(f), many = !!f.scripts && us.length > 1 && !f.one_script, cur = curUnit(f), jobs = f.jobs || [];
  const label = u => `the job script of ${u.label}`;
  return [{text: f.script, css: '[data-s="script"]', unit: many ? cur.key : undefined, label: many ? label(cur) : jobs.length ? 'job script 1' : 'the job script'},
    ...(many ? us.filter(u => u.key !== cur.key).map(u => ({text: f.scripts[u.key], css: '[data-s="script"]', unit: u.key, label: label(u)})) : []),
    ...jobs.map((j, i) => ({text: j.script, css: `[data-jcard="${i + 1}"] [data-j="script"]`, label: `job script ${i + 2}`, k: i + 1}))];
}
