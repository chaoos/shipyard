// The study form's draft check: the form, or its TOML as typed, checked by the server as Save would
// (/api/studies/check), one call per edit (lib/draft.js); its answer (app.formCheckRes) marks the fields its errors
// name and their tabs ('!'), gives the TOML's line (#study-check) and the Summary's 'Save changes these files'
import {app} from '../app.js';
import {drafter} from '../lib/draft.js';
import {$, esc} from '../lib/util.js';
import {runToml} from '../runs/study.js';
import {markFields} from './fields.js';
import {readStudyForm, updateFormTabs} from './read.js';
import {ckFilesHtml} from './summary.js';
const tomlOn = () => !!(runToml && runToml.on && !runToml.hist && runToml.name === app.runSel);
export const formCheck = drafter({
  url: () => '/api/studies/check',
  body: () => {
    if (!app.runNew && tomlOn()) return $('#study-raw') ? {name: app.runSel, raw: runToml.text, base: app.runFormInfo.base} : null;
    if (!$('#study-form') || !app.runForm) return null;  // (no form drawn)
    return {name: app.runNew ? null : app.runSel, location: app.runLoc, form: readStudyForm(), base: app.runFormInfo.base};
  },
  apply: (d, sent) => {
    if (sent && (sent.name || null) !== (app.runNew ? null : app.runSel)) return;  // (of another study)
    app.formCheckRes = d; app.formCheckSent = sent;
    if (sent && 'raw' in sent) return tomlCheckPaint();
    if (!app.runForm || !$('#study-form')) return;  // (the form gone meanwhile, or loading anew)
    markFields(); updateFormTabs();
    const fs = $('#sf-ckfiles'); if (fs) fs.innerHTML = ckFilesHtml();  // (the Summary's, also while another tab is shown)
  },
  ms: 600,
});
export function formCheckReset() {  // (another study, or a new one: nothing of the one before)
  formCheck.cancel(); app.formCheckRes = null; app.formCheckSent = null;
}
// The last answer, if it is of the form (not of the TOML), and its errors
export const formCheckOf = () => app.formCheckRes && app.formCheckSent && 'form' in app.formCheckSent && !app.formCheckRes.fail ? app.formCheckRes : null;
// The TOML tab's line: '✓ valid', or what is wrong (#study-check); '!' on its tab
function tomlCheckState() {
  const d = app.formCheckRes, s = app.formCheckSent;
  if (!d || !s || !('raw' in s) || !runToml || s.raw !== runToml.text) return ['meta', 'checking…'];
  if (d.fail) return ['meta', `not checked: ${d.fail}`];
  const e = (d.errors || [])[0];
  return e ? ['bad', '✗ ' + e.msg] : ['ok', '✓ valid'];
}
export const tomlCheckHtml = () => { const [c, t] = tomlCheckState(); return `<div id="study-check" class="${c}" role="status" aria-live="polite">${esc(t)}</div>`; };
export function tomlCheckPaint() {
  const [c, t] = tomlCheckState(), e = $('#study-check');
  if (e) { e.className = c; e.textContent = t; }
  const tab = document.querySelector('#study-toml [data-stoml="toml"]'); if (tab) tab.classList.toggle('haserr', c === 'bad');
}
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
  return {el, tab: tab || (el && (el.closest('[data-sfpanel]') || {dataset: {}}).dataset.sfpanel)};
}
// The marks of the last answer: [{el, tab, msg}] (blocking: Save would refuse them)
export function checkMarks(root) {
  const d = formCheckOf();
  return d ? (d.errors || []).map(e => ({...fieldOfPath(root, e.path, e.tab), msg: e.msg})) : [];
}
