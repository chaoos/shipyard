// The configuration editor's marks of bad values, each at its field: red (.invalid), its message under it (.verr), its
// step '!' (cfgStepMarks). The page's own checks as typed (config/rules.js: .verr.cli), the server's errors at the
// field their path names (Save's, the draft check's: .verr.srv), the build type no command uses (editor.js: .verr.bt)
import {app} from '../app.js';
import {$} from '../lib/util.js';
import {subToggle} from './commands.js';
import {cfgData} from './list.js';
import {countProblem, envNameProblem, titleProblem, varsProblems} from './rules.js';
// where a field's messages go: after it (an editor, a combo box: after its frame; a block's name: after the block's line)
const anchor = el => el.matches('[data-key], [data-key2]') ? el.closest('.row') : el.closest('.ced, .combo') || el;
function marksOf(el) {
  const out = [];
  for (let n = anchor(el).nextElementSibling; n && n.classList.contains('verr'); n = n.nextElementSibling) if (n.field === el) out.push(n);
  return out;
}
// el's message of a kind (cli, srv, bt): msg null: none; html: msg is HTML; draft: the draft check's (srv)
export function setMark(el, kind, msg, {html = false, draft = false} = {}) {
  let m = marksOf(el).find(x => x.classList.contains(kind));
  if (msg && !m) {
    const ms = marksOf(el);
    m = document.createElement('div'); m.field = el;
    (ms.length ? ms[ms.length - 1] : anchor(el)).after(m);
  }
  if (m && !msg) m.remove();
  else if (m) { m.className = `verr ${kind}${draft ? ' draft' : ''}`; if (html) m.innerHTML = msg; else m.textContent = msg; }
  const on = marksOf(el).length > 0;
  el.classList.toggle('invalid', on);
  if (on) el.setAttribute('aria-invalid', 'true'); else el.removeAttribute('aria-invalid');
}
// The page's own checks of the form shown: the title; max_builds and runs at once (a count); every vars and run vars
// (name = value lines); each environment's name (none, the rule, twice). Only its own marks change
export function checkCfgFields(ed) {
  const {kind, name} = app.cfgSel, bad = new Map();
  const put = (el, msg) => { if (el && msg && !bad.has(el)) bad.set(el, msg); };
  const top = k => [...ed.querySelectorAll(`[data-f="${k}"]`)].find(e => !e.closest('.sub'));
  const t = top('title');  // (a new one's: needed once something was typed in it; until then the Summary says so)
  if (t) put(t, titleProblem(t.value, kind, name || (cfgData.next_id || {})[kind] || 'ID', (cfgData.titles || {})[kind], !name && 'typed' in t.dataset));
  const mb = kind === 'machines' && top('max_builds');
  if (mb) put(mb, countProblem(mb.value));
  for (const el of ed.querySelectorAll('[data-f="run_parallel"]')) put(el, countProblem(el.value));
  for (const el of ed.querySelectorAll('textarea[data-f="vars"], textarea[data-f="run_vars"]'))
    put(el, varsProblems(el.value).map(p => `line ${p.line}: ${p.msg}`).join('; '));
  const seen = new Set();
  for (const k of ed.querySelectorAll('.sub[data-layer=envs] > .row [data-key]')) {
    const n = k.value.trim();
    put(k, envNameProblem(n) || (seen.has(n) ? `environment ${n} twice` : null));
    seen.add(n);
  }
  for (const m of ed.querySelectorAll('.verr.cli')) if (!bad.has(m.field)) setMark(m.field, 'cli', null);
  for (const [el, msg] of bad) setMark(el, 'cli', msg);
}
// The field of a server's error (a FieldError's path, forms.from_form): [key] the machine's or code's own; [envs, E,
// key] in environment E (run_*: its block in Run environments); [on, M, key], [variants, V, key], [by, VAR, VALUE,
// key] in that block; key name: the block's name. null: none in the form (the TOML tab, a block's hidden field)
function fieldAt(ed, path) {
  const own = (root, k) => [...root.querySelectorAll(`[data-f="${CSS.escape(k)}"]`)].find(e => e.closest('.sub') === (root === ed ? null : root));
  const k = String(path[path.length - 1]);
  if (path.length === 1) return own(ed, k) || null;
  const [layer, a, b] = path.map(String), key = (s, x = '') => s.querySelector(`:scope > .row [data-key${x}]`);
  let block = [...ed.querySelectorAll(`.sub[data-layer="${CSS.escape(layer)}"]`)].find(s => key(s) && key(s).value.trim() === a
    && (layer !== 'by' || (key(s, '2') && key(s, '2').value.trim() === b)));
  if (block && k === 'name') return key(block);
  if (block && layer === 'envs' && k.startsWith('run_')) block = ed.querySelector(`.sub[data-layer=runenvs][data-envid="${block.dataset.envid}"]`);
  const el = block && own(block, k);
  return el && el.type !== 'hidden' ? el : null;
}
// the server's message at its field: without the machine or code (and block) it names ('machines.local flags, line 1:
// …': 'flags, line 1: …')
const PREFIX = /^(machines|codes)\.[\w-]+(\.(envs|on|variants)\.[^\s:]+|\.by\.[^\s:.]+\.[^\s:]+|\.title)?(:\s*|\s+)/;
// A server's error (an ApiError: data.path) marked at its field, its block opened: the field, or null (none there);
// draft: of the draft check (its next answer takes it away)
export function markCfgErrors(err, draft = false) {
  const ed = $('#cfg-editor .editor'), path = err && err.data && err.data.path;
  const el = ed && Array.isArray(path) && path.length ? fieldAt(ed, path) : null;
  if (!el) return null;
  for (let s = el.closest('.sub.coll.closed'); s; s = s.parentElement.closest('.sub.coll.closed')) subToggle(s, true);
  if (!marksOf(el).some(m => m.classList.contains('cli'))) setMark(el, 'srv', String(err.message || '').replace(PREFIX, ''), {draft});  // (the page's own said it)
  return el;
}
// the server's marks gone: of a field typed in (el), or the draft check's (no error now)
export function dropSrvMarks(el = null) {
  if (el) { if (marksOf(el).some(m => m.classList.contains('srv'))) setMark(el, 'srv', null); return; }
  for (const m of document.querySelectorAll('#cfg-editor .verr.srv.draft')) setMark(m.field, 'srv', null);
}
