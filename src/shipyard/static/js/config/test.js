// A machine's Test: ssh, the root, git and each environment there, of the machine as the form or TOML has it (not
// saved; a new one too), one at a time, ticking while it runs; a ✓/✗ per environment, the variables the codes
// require, the output
import {app} from '../app.js';
import {$, api, esc, fmtWhen, pulse} from '../lib/util.js';
import {view} from '../nav.js';
import {cfgChanged, gatherForm} from './editor.js';

const TEST_TIP = 'ssh, the root, git and the environment there';
// The tests under way, then their answers: {sel (the machine's cfgSel), html (what #cfg-test says), ended (when), base
// (the machine's then: saved since, not its answer), seen}; its editor drawn anew meanwhile (another tab, left and
// back): Test off there too, and its answer there, until it was seen and another editor is opened
const running = new Set(), ended = new Set();
const ofShown = ({sel}) => { const s = app.cfgSel; return !!s && (sel === s || (s.kind === 'machines' && !!s.name && sel.name === s.name)); };

// the Test button: 'as edited' while not saved; a new machine's once it has a title (on the TOML tab, its id is there)
export function cfgTestMark() {
  if (!app.cfgSel) return;  // (left, e.g. deleted: its editor drawn until the list is in)
  for (const r of ended) if (ofShown(r) ? r.base !== app.cfgBase : r.seen || !r.sel.name) ended.delete(r);
  const b = $('#cfg-editor .ehead [data-cfg="test"]');
  if (!b) return;
  const {name} = app.cfgSel, t = $('#cfg-editor .editor [data-f="title"]');
  b.hidden = !name && app.cfgTab === 'form' && !(t && t.value.trim());
  b.title = TEST_TIP + (!name || cfgChanged() ? ', as edited (not saved)' : '');
  const run = [...running].find(ofShown), o = $('#cfg-test');
  if (run) { pulse(b, true); if (o && !o.innerHTML) o.innerHTML = run.html; return; }
  const was = [...ended].find(ofShown);
  if (was && o && !o.innerHTML) { o.innerHTML = `<p class="meta">Tested ${fmtWhen(was.ended)}:</p>` + was.html; was.seen = true; }
}

export async function cfgTest() {
  const {name} = app.cfgSel, c = app.cfgCarry || {}, run = {sel: app.cfgSel, html: '', base: app.cfgBase};
  for (const r of ended) if (ofShown(r)) ended.delete(r);
  const show = html => { run.html = html; const o = $('#cfg-test'), here = !!o && ofShown(run); run.seen = here && view === 'config'; if (here) o.innerHTML = html; };  // (not in another machine's editor)
  const edited = !name || cfgChanged();
  let body = {};
  try {
    if (edited && app.cfgTab === 'toml') body = {raw: $('#cfg-raw').value, renames: c.renames || null};
    else if (edited && app.cfgTab === 'form') body = {form: gatherForm()};
  } catch (e) { show(`<div class="err-inline">${esc(e.message)}</div>`); return; }
  const t0 = Date.now(), tick = () => show(`<p class="meta">Testing… ${Math.round((Date.now() - t0) / 1000)} s <span class="meta">(each environment up to 3 min)</span></p>`);
  running.add(run); tick();
  const timer = setInterval(tick, 1000);
  try {
    show(testHtml(await api(`/api/machine/${encodeURIComponent(name || '_new')}/test`, body)));
  } catch (e) {
    show(`<div class="err-inline">${esc(e.message)}</div>`);
  } finally {
    clearInterval(timer); running.delete(run); run.ended = Date.now() / 1000; ended.add(run);
    if (ofShown(run)) pulse($('#cfg-editor .ehead [data-cfg="test"]'), false);
  }
}

function testHtml(r) {
  const mark = ok => ok ? '<span class="good">✓</span>' : '<span class="bad">✗</span>';
  const envs = r.envs.length ? `<table class="mtest"><tr><th>environment</th><th></th><th>problem</th></tr>${r.envs.map(e =>
    `<tr data-env="${esc(e.env)}"><td class="mono">${esc(e.env)}</td><td>${mark(e.ok)}</td><td class="mono">${esc(e.problem || '')}</td></tr>`).join('')}</table>`
    : '<p class="cellerr">No environment yet: nothing is built on this machine until it has one.</p>';
  const req = r.requires.length ? `<p class="help">The variables the codes built here require (requires_env):</p><ul class="mtreq">${r.requires.map(q =>
    `<li>${mark(q.ok)} <span class="mono">${esc(q.what)}</span>: ${q.missing.length ? `<b>NOT SET: ${esc(q.missing.join(', '))}</b>` : q.ok ? 'required variables set' : esc(q.lines[0] || '')}${q.ok || q.missing.length
      ? q.lines.map(l => `<div class="meta mono">${esc(l)}</div>`).join('') : ''}</li>`).join('')}</ul>` : '';
  return `<p class="help">ssh, the root (<code>${esc(r.root)}</code>), git and each environment (with the machine's env and wrapper)${r.as_edited
    ? ': <b>as edited, not saved</b>' : ''}:</p>${envs}${req}<details><summary>output</summary><pre>${esc(r.output)}</pre></details>`;
}
