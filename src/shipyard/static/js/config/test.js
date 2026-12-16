// A machine's Test: ssh, the root, git and each environment there, of the machine as the form or TOML has it (not
// saved; a new one too), one at a time, ticking while it runs; a ✓/✗ per environment, the variables the codes
// require, the output
import {app} from '../app.js';
import {buildMsgT} from '../lib/names.js';
import {reveal} from '../lib/reveal.js';
import {$, api, esc, fmtWhen, pulse} from '../lib/util.js';
import {view} from '../nav.js';
import {cfgChanged, gatherForm} from './editor.js';
import {cfgData} from './list.js';

const TEST_TIP = 'ssh, the root, git and the environment there';
// The tests under way, then their answers: {sel (the machine's cfgSel), html (what #cfg-test says), ended (when), base
// (the machine's then: saved since, not its answer), seen, root ({of {host, root}, is}: as
// resolved)}; its editor drawn anew meanwhile (another tab, left and back): Test off there too, and its answer there,
// until it was seen and another editor is opened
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

const ROOT0 = '~/shipyard', savedRoot = e => ({host: (e.form.host || '').trim(), root: e.form.root || ROOT0});
const sameRoot = (a, b) => a.host === b.host && a.root === b.root;
// Under the root field: what it is there, of the host and root in the fields: as a Test of these found it, else (as
// saved) as last asked there
export function cfgRootIs() {
  const o = $('#cfg-rootis'), val = k => { const i = $(`#cfg-editor [data-cpanel="machine"] input[data-f="${k}"]`); return i ? i.value.trim() : ''; };
  if (!o || !app.cfgSel) return;
  const e = app.cfgSel.name ? cfgData.machines[app.cfgSel.name] : null, now = {host: val('host'), root: val('root') || ROOT0};
  const saved = !!e && sameRoot(now, savedRoot(e)), t = [...ended].find(r => ofShown(r) && r.root && sameRoot(r.root.of, now));
  const is = t ? t.root.is : saved ? e.root_resolved : null;
  o.innerHTML = is ? `→ <code>${esc(is)}</code> (there, as of the last Test${saved ? ' or connection' : ''})`
    : e && !saved ? 'resolved there on Save and Test' : 'not resolved yet: Test resolves it';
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
  } catch (e) { show(`<div class="err-inline">${esc(e.message)}</div>`); reveal('#cfg-test'); return; }
  const t0 = Date.now(), tick = () => show(`<p class="meta">Testing… ${Math.round((Date.now() - t0) / 1000)} s <span class="meta">(each environment up to 3 min)</span></p>`);
  // (below the form, a long step: brought into sight as it starts, its answer too, unless scrolled away from meanwhile)
  const inSight = () => { const r = $('#cfg-test')?.getBoundingClientRect(); return !!r && (Date.now() - t0 < 1000 || r.top < innerHeight && r.bottom > 0); };
  const answer = html => { const was = inSight(); show(html); if (was && run.seen) reveal('#cfg-test'); };
  running.add(run); tick(); reveal('#cfg-test');
  const timer = setInterval(tick, 1000);
  try {
    const r = await api(`/api/machine/${encodeURIComponent(name || '_new')}/test`, body), e = name && (cfgData.machines || {})[name];
    if (r.of) run.root = {of: r.of, is: r.root};
    if (r.of && e && sameRoot(r.of, savedRoot(e))) e.root_resolved = r.root;
    answer(testHtml(r));
  } catch (e) {
    answer(`<div class="err-inline">${esc(e.message)}</div>`);
  } finally {
    clearInterval(timer); running.delete(run); run.ended = Date.now() / 1000; ended.add(run);
    if (ofShown(run)) { pulse($('#cfg-editor .ehead [data-cfg="test"]'), false); cfgRootIs(); }
  }
}

function testHtml(r) {
  const mark = ok => ok ? '<span class="good">✓</span>' : '<span class="bad">✗</span>';
  const envs = r.envs.length ? `<table class="mtest"><tr><th>environment</th><th></th><th>problem</th></tr>${r.envs.map(e =>
    `<tr data-env="${esc(e.env)}"><td class="mono">${esc(e.env)}</td><td>${mark(e.ok)}</td><td class="mono">${esc(e.problem || '')}</td></tr>`).join('')}</table>`
    : '<p class="cellerr">No environment yet: nothing is built on this machine until it has one.</p>';
  const req = r.requires.length ? `<p class="help">The variables the codes built here require (requires_env):</p><ul class="mtreq">${r.requires.map(q =>
    `<li>${mark(q.ok)} <span class="mono">${esc(buildMsgT(q.what))}</span>: ${q.missing.length ? `<b>NOT SET: ${esc(q.missing.join(', '))}</b>` : q.ok ? 'required variables set' : esc(q.lines[0] || '')}${q.ok || q.missing.length
      ? q.lines.map(l => `<div class="meta mono">${esc(l)}</div>`).join('') : ''}</li>`).join('')}</ul>` : '';
  return `<p class="help">ssh, the root (<code>${esc(r.root)}</code>), git and each environment (with the machine's env and wrapper)${r.as_edited
    ? ': <b>as edited, not saved</b>' : ''}:</p>${envs}${req}<details><summary>output</summary><pre>${esc(r.output)}</pre></details>`;
}
