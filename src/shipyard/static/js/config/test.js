// A machine's Test: ssh, the root, git and each environment there, of the machine as the form or TOML has it (not
// saved; a new one too), ticking while it runs; a ✓/✗ per environment, the variables the codes require, the output
import {app} from '../app.js';
import {$, api, esc} from '../lib/util.js';
import {cfgChanged, gatherForm} from './editor.js';

const TEST_TIP = 'ssh, the root, git and the environment there';

// the Test button: 'as edited' while not saved; a new machine's once it has a title (on the TOML tab, its id is there)
export function cfgTestMark() {
  const b = $('#cfg-editor .ehead [data-cfg="test"]');
  if (!b) return;
  const {name} = app.cfgSel, t = $('#cfg-editor .editor [data-f="title"]');
  b.hidden = !name && app.cfgTab === 'form' && !(t && t.value.trim());
  b.title = TEST_TIP + (!name || cfgChanged() ? ', as edited (not saved)' : '');
}

export async function cfgTest() {
  const {name} = app.cfgSel, c = app.cfgCarry || {}, o = $('#cfg-test');  // (its own: another machine's editor drawn meanwhile, not there)
  const show = html => { o.innerHTML = html; };
  const edited = !name || cfgChanged();
  let body = {};
  try {
    if (edited && app.cfgTab === 'toml') body = {raw: $('#cfg-raw').value, renames: c.renames || null};
    else if (edited && app.cfgTab === 'form') body = {form: gatherForm()};
  } catch (e) { show(`<div class="err-inline">${esc(e.message)}</div>`); return; }
  const t0 = Date.now(), tick = () => show(`<p class="meta">Testing… ${Math.round((Date.now() - t0) / 1000)} s <span class="meta">(each environment up to 3 min)</span></p>`);
  tick();
  const timer = setInterval(tick, 1000);
  try {
    show(testHtml(await api(`/api/machine/${encodeURIComponent(name || '_new')}/test`, body)));
  } catch (e) {
    show(`<div class="err-inline">${esc(e.message)}</div>`);
  } finally { clearInterval(timer); }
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
