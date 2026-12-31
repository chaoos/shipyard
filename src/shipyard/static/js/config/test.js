// A machine's Test, a tab of its editor (Form · TOML · Test · History): ssh, the root, git and each environment there,
// then the variables the codes built there require; of the settings as they are here (the form or TOML, saved or not;
// a new one's too), on the server in the background (POST /api/machine/NAME/test, followed by GET: the page may show
// something else meanwhile); each step as it comes, ✓/✗, its output, the time; one of other settings than those here:
// from before your changes. The tab's title says how it went, the header's Test goes there and starts it
import {app} from '../app.js';
import {buildMsgT} from '../lib/names.js';
import {$, agoT, api, asBtn, esc, fmtSecs, pulse} from '../lib/util.js';
import {view} from '../nav.js';
import {cfgChanged, cfgEditing, gatherForm} from './editor.js';
import {cfgData, loadTests} from './list.js';

export const TEST_TIP = 'ssh, the root, git and each environment there, of the settings as they are here (saved or not)';
// The server's test_state of each machine shown ({now, edited, kept, fingerprint}), by its id, a new one's by _new~TOKEN
const testSt = {};
const lost = new Set();  // (keys whose test was under way, and is no longer known: shipyard was started again)
let testTimer = 0, testErr = null;  // (testErr: {sel, msg}, what refused the last start, e.g. the form as it is)
const testing = t => !!t && t.state === 'testing';
// a new one's key: its TOKEN, made once per editor begun (a new one begun anew: another), kept once it is added (its
// test under way followed there)
const tokenOf = s => s.token || (s.token = Math.random().toString(36).slice(2, 12));
const keysOf = s => [...s.name ? [s.name] : [], ...!s.name || s.token ? ['_new~' + tokenOf(s)] : []];
const isNewKey = k => k.startsWith('_new~');
const urlOf = k => isNewKey(k) ? `/api/machine/_new/test?key=${encodeURIComponent(k)}` : `/api/machine/${encodeURIComponent(k)}/test`;
const shownSel = () => view === 'config' && app.cfgSel && app.cfgSel.kind === 'machines' ? app.cfgSel : null;

// The tests of the machine shown: as saved and as edited (this shipyard's, under way or ended), and the one kept (its
// last of the saved settings: its status, also from before shipyard was started again); at: when it ended (begun)
function testsOf(s) {
  const out = [];
  for (const k of s ? keysOf(s) : []) {
    const d = testSt[k];
    if (!d) continue;
    for (const w of ['now', 'edited']) if (d[w]) out.push({...d[w], key: k, which: w, at: d[w].ended || d[w].started});
    // (kept as it ended: the one ended just then, with its steps, is shown rather)
    if (d.kept) out.push({state: d.kept.result.error ? 'error' : 'done', kept: true, current: d.kept.current, result: d.kept.result, error: d.kept.result.error,
                          fingerprint: d.kept.current ? d.fingerprint : null, as_edited: false, started: d.kept.at, ended: d.kept.at, at: d.kept.at - 5, key: k, which: 'kept'});
  }
  return out;
}
// what the tab shows: the test under way (the last begun), else the last
function shownTest(s = shownSel()) {
  const ts = testsOf(s), run = ts.filter(testing).sort((a, b) => b.started - a.started)[0];
  return run || ts.sort((a, b) => b.at - a.at)[0] || null;
}
const okOf = t => t.state === 'done' && !!t.result && !t.result.error && t.result.envs.every(e => e.ok) && t.result.requires.every(q => q.ok);
// the settings typed here as a Test of them would have them (unchanged: the saved ones', as the server has them; else the
// draft check's); null: not known
function typedFp(s) {
  const d = app.cfgDraftRes;
  return !cfgChanged() && s.name ? (testSt[s.name] || {}).fingerprint || null : d && d.fingerprint ? d.fingerprint : null;
}
// a test of the settings here: true, of others: false, not known: null
function ofHere(t, s) {
  if (t.kept && !t.current) return false;  // (of saved settings changed since)
  const fp = typedFp(s);
  return fp && t.fingerprint ? t.fingerprint === fp : null;
}
// a new one is tested once it has a title (on the TOML tab, its id is there)
const canTest = s => !!s.name || cfgEditing() !== 'form' || !!($('#cfg-editor .editor [data-f="title"]') || {value: ''}).value.trim();

// The state of the machine shown asked anew (every second while it is tested, while it is shown)
export async function testLoad() {
  clearTimeout(testTimer);
  const s = shownSel();
  if (!s) return;
  let ended = false;  // (one ended: the list's mark too, kept as the machine's maybe)
  await Promise.all(keysOf(s).map(async k => {
    let d;
    try { d = await api(urlOf(k)); } catch { return; }
    const was = testSt[k];
    for (const w of ['now', 'edited']) if (testing(was && was[w]) && !d[w]) lost.add(k);
    if (['now', 'edited'].some(w => testing(was && was[w]) && !testing(d[w]))) ended = true;
    testSt[k] = d;
    const e = !isNewKey(k) && (cfgData && cfgData.machines || {})[k], r = d.kept && d.kept.current && d.kept.result;
    if (e && r && r.of && sameRoot(r.of, savedRoot(e))) e.root_resolved = r.root;  // (the root there, as the last Test of it found it)
  }));
  if (ended) loadTests();
  if (shownSel() !== s) return;
  cfgTestMark(); cfgRootIs();
  if (testsOf(s).some(testing)) testTimer = setTimeout(testLoad, 1000);
}

// The tab's title (Test …, Test ✓, Test ✗), the header's Test, the tab's panel: as the machine shown is now
export function cfgTestMark() {
  const s = shownSel();
  if (!s) return;
  const t = shownTest(s), here = t && ofHere(t, s), kept = s.name && (testSt[s.name] || {}).kept;
  const tab = $('#cfg-editor .tabs [data-ctab="test"]');
  if (tab) {
    const m = testing(t) ? ' <span class="pulse">…</span>' : t && (here || here === null && t.kept) && t.state !== 'cancelled' ? markOf(okOf(t))
      : kept && kept.current ? markOf(kept.ok) : '';
    if (tab.dataset.m !== m) { tab.dataset.m = m; tab.innerHTML = 'Test' + m; }
  }
  const b = $('#cfg-editor .ehead [data-cfg="test"]');
  if (b) {
    b.hidden = !canTest(s);
    b.title = TEST_TIP + (!s.name || cfgChanged() ? ', as edited (not saved)' : '') + ': in its tab';
    pulse(b, testing(t));
  }
  const o = $('#cfg-test');
  if (!o) return;
  if (testErr && testErr.sel !== s) testErr = null;
  const h = testHtml(s, t, here);
  if (o.dataset.h === h) return;  // (unchanged: its outputs as opened)
  const open = new Map([...o.querySelectorAll('details[data-k]')].map(d => [d.dataset.k, d.open]));
  const f = o.contains(document.activeElement) && document.activeElement.closest('[data-test], details[data-k]');  // (the focus: there again)
  const fk = f && (f.dataset.test ? `[data-test="${f.dataset.test}"]` : `details[data-k="${CSS.escape(f.dataset.k)}"]`);
  o.dataset.h = h; o.innerHTML = h;
  o.querySelectorAll('details[data-k]').forEach(d => { if (open.has(d.dataset.k)) d.open = open.get(d.dataset.k); });
  const fe = fk && o.querySelector(fk.startsWith('details') ? fk + ' > summary' : fk);
  if (fe && !fe.disabled) fe.focus({preventScroll: true});
}
const markOf = ok => ok ? ' <span class="good">✓</span>' : ' <span class="bad">✗</span>';

export async function cfgTest() {
  const s = shownSel();
  if (!s || !canTest(s) || testing(shownTest(s))) return;
  const {name} = s, c = app.cfgCarry || {}, edited = !name || cfgChanged(), body = {background: true};
  testErr = null;
  try {
    if (edited && cfgEditing() === 'toml') Object.assign(body, {raw: $('#cfg-raw').value, renames: c.renames || null});
    else if (edited) body.form = gatherForm();
    if (!name) body.key = '_new~' + tokenOf(s);
    const k = name || body.key, st = await api(`/api/machine/${encodeURIComponent(name || '_new')}/test`, body);
    lost.delete(k);
    testSt[k] = {now: null, edited: null, kept: null, fingerprint: null, ...testSt[k], [edited ? 'edited' : 'now']: st};
  } catch (e) { testErr = {sel: s, msg: e.message}; }
  if (shownSel() === s) { cfgTestMark(); testLoad(); }
  if (name) loadTests();  // (its mark: … while tested)
}
export async function cfgTestCancel() {
  const s = shownSel(), t = shownTest(s);
  if (!testing(t)) return;
  const key = isNewKey(t.key) ? t.key : t.which === 'edited' ? `${t.key}~edited` : t.key;
  try { await api(`/api/machine/${encodeURIComponent(isNewKey(t.key) ? '_new' : t.key)}/test/cancel`, {key}); } catch (e) { testErr = {sel: s, msg: e.message}; }
  testLoad();
}

const STEPS = {'ssh, the root and git': 'head', 'variables the codes require': 'requires'};
const tookS = t => t.started ? fmtSecs(Math.max(0, (t.ended || Date.now() / 1000) - t.started)) : '';
function testHtml(s, t, here) {
  const edited = !s.name || cfgChanged(), run = testing(t), may = canTest(s);
  const lead = `<p class="help">Tests the settings ${edited ? 'as they are here (not saved)' : 'as saved'}: ssh, the root, git and each environment there (with the machine's env and wrapper), then the variables the codes built there require. On the server: you may go elsewhere meanwhile, it goes on.</p>`;
  const when = !t ? keysOf(s).some(k => k in testSt) ? 'not tested yet' : '<span class="pulse">loading…</span>' : run ? t.waiting ? 'waiting for its turn (Test all: 4 machines at a time)' : `testing… ${tookS(t)}` : t.state === 'cancelled' ? `cancelled ${agoT(t.ended)}` : `tested ${agoT(t.ended)}${t.kept ? '' : `, took ${tookS(t)}`}`;
  const row = `<div class="row"><button class="primary" data-test="run"${run || !may ? ' disabled' : ''}${may ? '' : ' title="Give it a title first"'}>${t && !run ? 'Test again' : 'Run test'}</button>
    ${run ? '<button data-test="cancel" title="Stop the test">Cancel</button>' : ''}<span class="meta">${when}</span></div>`;
  const ks = keysOf(s), gone = !run && ks.some(k => lost.has(k)) ? '<div class="banner warn" style="margin:8px 0">Not tested: shipyard was started again while it tested.</div>' : '';
  const err = testErr ? `<div class="err-inline">${esc(testErr.msg)}</div>` : '';
  if (!t) return lead + row + gone + err;
  const other = !run && here === false ? `<div class="banner warn tbefore" style="margin:8px 0">${edited ? 'From before your changes.' : t.as_edited ? 'Of the settings as they were edited then, not saved.' : 'From older settings: they were changed since.'} <a${asBtn()} data-test="run">Test again</a></div>` : '';
  const r = t.result, of = r && r.of ? `<p class="meta">Tested ${t.as_edited ? '<b>as edited, not saved</b>' : 'as saved'}: ${r.of.host ? `host <code>${esc(r.of.host)}</code>` : 'this computer'}, root <code>${esc(r.of.root)}</code> → <code>${esc(r.root)}</code></p>` : '';
  return lead + row + gone + err + other + of + (t.state === 'error' ? `<div class="err-inline">${esc(t.error || 'failed')}</div>` : '')
    + stepsHtml(t) + (r && r.envs && !r.envs.length ? '<p class="cellerr">No environment yet: nothing is built on this machine until it has one.</p>' : '')
    + (r && r.output ? `<details data-k="out"><summary>whole output</summary><pre>${esc(r.output)}</pre></details>` : '');
}
// each check: as it came (its time, its output), else (a test kept from before) as its result has them
function stepsHtml(t) {
  const r = t.result || {}, envs = new Map((r.envs || []).map(e => [e.env, e]));
  const steps = (t.steps || []).length ? t.steps : t.state === 'done' ? [{what: 'ssh, the root and git', state: 'ok'},
    ...(r.envs || []).map(e => ({what: `environment ${e.env}`, state: e.ok ? 'ok' : 'failed'})),
    ...(r.requires || []).length ? [{what: 'variables the codes require', state: r.requires.every(q => q.ok) ? 'ok' : 'failed'}] : []] : [];
  if (!steps.length) return '';
  return `<table class="mtest" data-cards="mark line"><tr><th></th><th data-l="">check</th><th>problem, output</th><th class="num">time</th></tr>${steps.map(st => {
    const kind = STEPS[st.what] || 'env', env = kind === 'env' ? st.what.replace(/^environment /, '') : null;
    const mark = st.state === 'testing' ? '<span class="pulse">…</span>' : st.state === 'ok' ? '<span class="good">✓</span>' : st.state === 'failed' ? '<span class="bad">✗</span>' : '<span class="meta">–</span>';
    const problem = env && envs.get(env) && envs.get(env).problem ? `<div class="mono">${esc(envs.get(env).problem)}</div>` : '';
    const out = kind === 'requires' && (r.requires || []).length ? needsHtml(r.requires)
      : st.output ? `<details data-k="${esc(st.what)}|${st.state}"${st.state === 'failed' ? ' open' : ''}><summary>output</summary><pre>${esc(st.output)}</pre></details>` : '';
    return `<tr data-step="${kind}"${env !== null ? ` data-env="${esc(env)}"` : ''}><td>${mark}</td><td class="mono">${esc(st.what)}</td><td>${problem}${out}${st.state === 'cancelled' ? '<span class="meta">cancelled</span>' : ''}</td><td class="num meta">${tookS(st)}</td></tr>`;
  }).join('')}</table>`;
}
const needsHtml = qs => `<ul class="mtreq">${qs.map(q => `<li>${q.ok ? '<span class="good">✓</span>' : '<span class="bad">✗</span>'} <span class="mono">${esc(buildMsgT(q.what))}</span>: ${q.missing.length
  ? `<b>NOT SET: ${esc(q.missing.join(', '))}</b>` : q.ok ? 'required variables set' : esc(q.lines[0] || '')}${q.ok || q.missing.length
  ? q.lines.map(l => `<div class="meta mono">${esc(l)}</div>`).join('') : ''}</li>`).join('')}</ul>`;

const ROOT0 = '~/shipyard', savedRoot = e => ({host: (e.form.host || '').trim(), root: e.form.root || ROOT0});
const sameRoot = (a, b) => (a.host || '') === b.host && a.root === b.root;
// Under the root field: what it is there, of the host and root in the fields: as the last Test of these found it, else
// (as saved) as last asked there
export function cfgRootIs() {
  const o = $('#cfg-rootis'), val = k => { const i = $(`#cfg-editor [data-cpanel="machine"] input[data-f="${k}"]`); return i ? i.value.trim() : ''; };
  if (!o || !app.cfgSel) return;
  const e = app.cfgSel.name ? cfgData.machines[app.cfgSel.name] : null, now = {host: val('host'), root: val('root') || ROOT0};
  const saved = !!e && sameRoot(now, savedRoot(e));
  const t = testsOf(shownSel()).filter(x => x.result && x.result.of && x.result.root && sameRoot(x.result.of, now)).sort((a, b) => b.at - a.at)[0];
  const is = t ? t.result.root : saved ? e.root_resolved : null;
  o.innerHTML = is ? `→ <code>${esc(is)}</code> (there, as of the last Test${saved ? ' or connection' : ''})`
    : e && !saved ? 'resolved there on Save and Test' : 'not resolved yet: Test resolves it';
}
