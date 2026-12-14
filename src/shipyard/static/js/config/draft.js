// The editor's draft check: the form or TOML as it is, checked by the server as Save would (/api/config-draft), one
// call per edit (lib/draft.js); its answer (app.cfgDraftRes) gives the TOML tab's line (#cfg-check), the steps' '!', a
// value's error at its field (config/check.js) and the Summary
import {app} from '../app.js';
import {drafter} from '../lib/draft.js';
import {$} from '../lib/util.js';
import {dropSrvMarks, markCfgErrors} from './check.js';
import {gatherForm} from './editor.js';
import {cfgStepMarks, cfgSummary} from './steps.js';
export const cfgDraftUrl = () => `/api/config-draft/${app.cfgSel.kind}`;
// The form or TOML shown, as sent (null: no editor drawn); the TOML carried from the form: its renames; the form of a
// removed one made again: restore_of (its id stays)
export function cfgDraftBody() {
  const s = app.cfgSel;
  if (!s || !app.cfgShown) return null;
  const orig = s.name || '', base = app.cfgBase, c = app.cfgCarry;
  if (app.cfgTab === 'toml') { const r = $('#cfg-raw'); return r ? {raw: r.value, orig, base, ...(c && c.renames ? {renames: c.renames} : {})} : null; }
  return app.cfgTab === 'form' && $('#cfg-editor .editor') ? {form: gatherForm(), orig, base, ...(!orig && c && c.restore_of ? {restore_of: c.restore_of} : {})} : null;
}
export const cfgDraft = drafter({
  url: cfgDraftUrl, body: cfgDraftBody,
  apply: (d, sent) => { app.cfgDraftRes = d; cfgDraftApply(d, sent); },
});
export function cfgDraftReset() {  // (another editor drawn: nothing of the one before)
  cfgDraft.cancel(); app.cfgDraftRes = null; app.cfgDraftSteps = new Set();
}
// The builds Save would refuse: those that fail with it and did not as saved (another code's too); none when Save
// refuses none (d.error: a variant renamed that failed before names itself anew, and is not refused)
const draftWorse = d => d.error ? (d.targets || []).filter(t => t.error && t.error !== t.was) : [];
function cfgDraftApply(d, sent) {
  if (!app.cfgSel) return;
  const errs = d.errors || [], worse = d.fail ? [] : draftWorse(d), ok = !d.fail && !errs.length && !worse.length && !d.error;
  const c = $('#cfg-check');
  if (c && sent && 'raw' in sent) {
    c.className = d.fail ? 'meta' : ok ? 'ok' : 'bad';
    c.textContent = d.fail ? `not checked: ${d.fail}` : ok ? '✓ valid' : errs.length ? '✗ ' + errs[0].msg
      : worse.length ? `✗ ${worse.length} build${worse.length > 1 ? 's' : ''} would not resolve: ${worse[0].error}` : '✗ ' + d.error;
    const t = $('#cfg-editor .tabs [data-ctab="toml"]'); if (t) t.classList.toggle('haserr', !d.fail && !ok);
  }
  if (sent && !('form' in sent)) return;
  if (sent && !d.fail) {  // (the steps with what Save refuses: a field's; a build of the code that fails anew: its variant, its machine's block, or Build)
    const {kind, name} = app.cfgSel, steps = new Set(errs.map(e => e.step).filter(Boolean));
    const at = errs.find(e => e.path);  // (a value's: at its field, until the next answer)
    dropSrvMarks();
    if (at) markCfgErrors({message: at.msg, data: {path: at.path}}, true);
    const on = [...document.querySelectorAll('#cfg-editor .sub[data-layer=on] [data-key]')].map(e => e.value.trim());
    for (const t of worse) {
      if (kind === 'machines') steps.add('builds');
      else if (t.code === (name || d.id)) steps.add(t.variant !== 'default' ? 'variants' : on.some(m => m === t.machine || m === t.machine.split('%')[0]) ? 'on' : 'build');
    }
    app.cfgDraftSteps = steps;
    cfgStepMarks();
  }
  if (app.cfgStep === 'summary') cfgSummary(d);
}
