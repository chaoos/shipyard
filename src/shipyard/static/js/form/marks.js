// The study form's marks: each problem on its field (red, aria-invalid, its message under it) and its tab ('!'): the
// draft check's errors (form/check.js), the preview's problems, and the marks of the page's own checks
import {app} from '../app.js';
import {$} from '../lib/util.js';
import {formCheckOf} from './check.js';
import {errField} from './fields.js';
import {readStudyForm} from './read.js';
import {errSpot} from './spots.js';
let marks = [];  // ([{el (null: only the tab), tab, msg, blocking (Save would refuse it)}] as marked last)
let fmarkN = 0;  // (the message boxes' ids: ferr-N)
const clientMarks = [];  // (fns of the form: [spot (form/spots.js) with its msg])
function registerMarks(fn) { clientMarks.push(fn); }  // (a check of the page's own: its spots marked too)
const tabOf = el => (el.closest('[data-sfpanel]') || {dataset: {}}).dataset.sfpanel;
// The field of an error's path (the form's keys down to it: ['scaling', 'counts'], ['axes', 2, 'values'], ['jobs', 0,
// 'script']): {el, tab}; {tab} when only its tab is known
const ROWS = ['axes', 'computed', 'files', 'uses', 'outputs'];
function fieldOfPath(root, path, tab) {
  if (!Array.isArray(path) || !path.length) return {tab};
  const [k, i, f] = path;
  let el = null;
  if (ROWS.includes(k) && Number.isInteger(i)) {
    const row = root.querySelectorAll(`[data-srow="${k}"]`)[i];
    el = row && ((f && row.querySelector(`[data-r="${f}"]`)) || row.querySelector('input[type=text], textarea'));
  } else if (k === 'jobs' && Number.isInteger(i)) {
    el = root.querySelector(`[data-jcard="${i + 1}"] [data-j="${f}"]`);
  } else if (k === 'scripts') {
    el = (e => e && (!e.dataset.unit || e.dataset.unit === i) ? e : null)(root.querySelector('[data-s="script"]'));
  } else if (path.every(x => typeof x === 'string')) {
    el = root.querySelector(`[data-s="${CSS.escape(path.join('.'))}"]`);
  }
  return {el, tab: tab || (el && tabOf(el))};
}
function collect(root) {  // (the first message of a field wins: the check's, the preview's error, its problems, the page's)
  const out = [], seen = new Set();
  const add = (at, msg, blocking) => {
    if (!at || (!at.el && !at.tab) || !msg || (at.el && seen.has(at.el))) return;
    if (at.el) seen.add(at.el);
    out.push({el: at.el || null, tab: at.tab || (at.el && tabOf(at.el)), msg: String(msg).replace(/\*([^*]+)\*/g, '$1'), blocking});
  };
  const spotOf = x => { const sp = errSpot(x); return sp && errField(sp); };
  const d = formCheckOf(), p = app.runPrev;
  for (const e of (d && d.errors) || []) add(fieldOfPath(root, e.path, e.tab), e.msg, true);
  if (p && p.error) add(spotOf(p.error), p.error, true);
  for (const x of p ? [...(p.problems || []), ...(p.runs || []).map(r => r.problem)] : []) if (x) add(spotOf(x), x, false);
  const f = clientMarks.length ? readStudyForm() : null;
  for (const fn of clientMarks) for (const sp of fn(f)) add(errField(sp) || (sp.tab ? {tab: sp.tab} : null), sp.msg, false);
  return out;
}
// The fields marked, each with its message: in the field's own box ([data-ferr=KEY]), in the page's own check's below
// it (.err-inline: said there), else a box after it ([data-fmark]; in a value's row, across the row); their tabs '!'
export function markFields() {
  const root = $('#study-form');
  if (!root) { marks = []; return; }
  marks = collect(root);
  const on = new Set(marks.map(m => m.el).filter(Boolean)), tabs = new Set(marks.map(m => m.tab));
  for (const e of root.querySelectorAll('[data-fmark]')) e.remove();
  for (const e of root.querySelectorAll('[data-ferr]')) e.textContent = '';
  for (const e of root.querySelectorAll('.ferr')) if (!on.has(e)) { e.classList.remove('ferr'); e.removeAttribute('aria-invalid'); e.removeAttribute('aria-describedby'); }
  for (const {el, msg} of marks) {
    if (!el) continue;
    el.classList.add('ferr'); el.setAttribute('aria-invalid', 'true');
    const at = el.closest('.ced') || el, near = at.nextElementSibling;
    let box = el.dataset.s && root.querySelector(`[data-ferr="${CSS.escape(el.dataset.s)}"]`);
    if (box) box.textContent = '⚠ ' + msg;
    else if (near && near.matches('.err-inline') && near.textContent.trim()) box = near;
    else {
      box = document.createElement('div');
      box.className = 'fielderr'; box.dataset.fmark = ''; box.textContent = '⚠ ' + msg;
      const row = el.closest('.vrow');
      if (row) row.append(box); else at.after(box);
    }
    if (!box.id) box.id = `ferr-${++fmarkN}`;
    el.setAttribute('aria-describedby', box.id);
  }
  for (const tb of root.querySelectorAll('.stabs [data-sftab]')) tb.classList.toggle('haserr', tabs.has(tb.dataset.sftab));
}
// The first message of a mark on those tabs (only of those Save would refuse, unless blocking is false): '' if none
export const marksOn = (tabs, {blocking = true} = {}) => (marks.find(m => tabs.includes(m.tab) && (m.blocking || !blocking)) || {}).msg || '';
