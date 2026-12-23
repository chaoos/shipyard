// The study form's draft check: the form, or its TOML as typed, checked by the server as Save would
// (/api/studies/check), one call per edit (lib/draft.js); its answer (app.formCheckRes) marks the fields its errors
// name and their tabs ('!'), gives the TOML's line (#study-check) and the Summary's 'Save changes these files'
import {app} from '../app.js';
import {drafter} from '../lib/draft.js';
import {msgT} from '../lib/names.js';
import {$, asBtn, esc} from '../lib/util.js';
import {runToml} from '../runs/study.js';
import {markFields} from './marks.js';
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
  return e ? ['bad', '✗ ' + msgT(e.msg)] : ['ok', '✓ valid'];
}
// (an error of a line of it, as TOML reads it: '→ line N' selects that line; not one of the job script's)
const tomlCheckInner = (c, t) => { const m = c === 'bad' && /\(at line (\d+)/.exec(t); return esc(t) + (m ? ` <a${asBtn()} data-stomlline="${m[1]}" title="Select it in the TOML">→ line ${m[1]}</a>` : ''); };
export const tomlCheckHtml = () => { const [c, t] = tomlCheckState(); return `<div id="study-check" data-stomlcheck class="${c}" role="status" aria-live="polite" data-t="${esc(c + ' ' + t)}">${tomlCheckInner(c, t)}</div>`; };
export function tomlCheckPaint() {
  const [c, t] = tomlCheckState(), e = $('#study-check');
  if (e && e.dataset.t !== c + ' ' + t) { e.className = c; e.dataset.t = c + ' ' + t; e.innerHTML = tomlCheckInner(c, t); }  // (as it was: not said again)
  const tab = document.querySelector('#study-toml [data-stoml="toml"]'); if (tab) tab.classList.toggle('haserr', c === 'bad');
}
export function tomlLineGo(n) {  // (line n of the TOML selected, in sight)
  const ta = $('#study-raw'); if (!ta) return;
  const ls = ta.value.split('\n'), a = ls.slice(0, n - 1).reduce((x, l) => x + l.length + 1, 0), b = a + (ls[n - 1] || '').length;
  const box = ta.closest('.ced') || ta, line = box !== ta ? box.querySelector(`.ced-hl .l[data-n="${n}"]`) : null;
  ta.focus({preventScroll: true}); ta.setSelectionRange(Math.min(a, ta.value.length), Math.min(b, ta.value.length));
  (line || box).scrollIntoView({block: 'center'});
}
