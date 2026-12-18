// The editor's draft check: the form or TOML as it is, checked by the server as Save would (/api/config-draft), one
// call per edit (lib/draft.js); its answer (app.cfgDraftRes) gives the TOML tab's line (#cfg-check), the steps' '!', a
// value's error at its field (config/check.js) and the Summary
import {app} from '../app.js';
import {drafter} from '../lib/draft.js';
import {buildMsgT} from '../lib/names.js';
import {$} from '../lib/util.js';
import {dropSrvMarks, markCfgErrors} from './check.js';
import {cmdTargetsMark} from './commands.js';
import {cfgEditing, gatherForm} from './editor.js';
import {cfgStepMarks, cfgSummary} from './steps.js';
import {cfgTestMark} from './test.js';
import {pathOf, stepOfPath} from './tomlpath.js';
export const cfgDraftUrl = () => `/api/config-draft/${app.cfgSel.kind}`;
// The form or TOML shown, as sent (null: no editor drawn); the TOML carried from the form: its renames; the form of a
// removed one made again: restore_of (its id stays)
export function cfgDraftBody() {
  const s = app.cfgSel;
  if (!s || !app.cfgShown) return null;
  const orig = s.name || '', base = app.cfgBase, c = app.cfgCarry;
  if (cfgEditing() === 'toml') { const r = $('#cfg-raw'); return r ? {raw: r.value, orig, base, ...(c && c.renames ? {renames: c.renames} : {})} : null; }
  return cfgEditing() === 'form' && $('#cfg-editor .editor') ? {form: gatherForm(), orig, base, ...(!orig && c && c.restore_of ? {restore_of: c.restore_of} : {})} : null;
}
export const cfgDraft = drafter({
  url: cfgDraftUrl, body: cfgDraftBody,
  apply: (d, sent) => { app.cfgDraftRes = d; cfgDraftApply(d, sent); cfgTestMark(); },  // (Test: of what is typed now, or from before)
});
export function cfgDraftReset() {  // (another editor drawn: nothing of the one before)
  cfgDraft.cancel(); app.cfgDraftRes = null; app.cfgDraftSteps = new Map();
}
// The builds that would fail with it (as saved too, or anew); of them those Save would refuse: that fail with it and did
// not as saved (another code's too); none when Save refuses none (d.error: a variant renamed that failed before names
// itself anew, and is not refused)
export const draftFailing = d => d && !d.fail ? (d.targets || []).filter(t => t.error) : [];
export const draftWorse = d => d.error ? (d.targets || []).filter(t => t.error && t.error !== t.was) : [];
// the code form's step of a build's error of code (its TOML path's: not another code's, nor a machine's); none: of
// its variant, its machine's block, or the step of the field it names ('CODE@M%E:V env: …': Environment; else Build)
export function errStep(msg, code, t = null) {
  const p = pathOf(msg);
  if (p) return p.split('.')[1] === code ? stepOfPath(p) : null;
  if (!t) return null;
  const on = [...document.querySelectorAll('#cfg-editor .sub[data-layer=on] [data-key]')].map(e => e.value.trim());
  const f = (/^[^\s@]+@\S+ (\w+): /.exec(msg) || [])[1];
  return t.variant !== 'default' ? 'variants' : on.some(m => m === t.machine || m === t.machine.split('%')[0]) ? 'on'
    : f ? stepOfPath(`codes.${code}.${f}`) : 'build';
}
function cfgDraftApply(d, sent) {
  if (!app.cfgSel) return;
  const errs = d.errors || [], worse = d.fail ? [] : draftWorse(d), ok = !d.fail && !errs.length && !worse.length && !d.error;
  const c = $('#cfg-check');
  if (c && sent && 'raw' in sent) {
    c.className = d.fail ? 'meta' : ok ? 'ok' : 'bad';
    c.textContent = d.fail ? `not checked: ${d.fail}` : ok ? '✓ valid' : errs.length ? '✗ ' + errs[0].msg
      : worse.length ? `✗ ${worse.length} build${worse.length > 1 ? 's' : ''} would not resolve: ${buildMsgT(worse[0].error)}` : '✗ ' + buildMsgT(d.error);
    const t = $('#cfg-editor .tabs [data-ctab="toml"]'); if (t) t.classList.toggle('haserr', !d.fail && !ok);
  }
  cmdTargetsMark();
  if (sent && !('form' in sent)) return;
  if (sent && !d.fail) {  // (the steps with what Save refuses: a field's; a machine's: a build that fails anew; a code's: every build of it that would fail, at its step)
    const {kind, name} = app.cfgSel, steps = new Map(), put = (st, msg) => { if (st && !steps.has(st)) steps.set(st, msg); };
    for (const e of errs) put(e.step, e.msg);
    const at = errs.find(e => e.path);  // (a value's: at its field, until the next answer)
    dropSrvMarks();
    if (at) markCfgErrors({message: at.msg, data: {path: at.path}}, true);
    if (kind === 'machines') for (const t of worse) put('builds', t.error);
    else {
      const me = name || d.id;
      for (const t of draftFailing(d)) if (t.code === me) put(errStep(t.error, me, t), t.error);
      if (d.error) put(errStep(d.error, me), d.error);
    }
    app.cfgDraftSteps = steps;
    cfgStepMarks();
  }
  if (app.cfgStep === 'summary') cfgSummary(d);
}
