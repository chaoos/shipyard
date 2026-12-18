// Configuration: the lists of machines and codes (each machine's last test beside it, Test all), their environments and
// checks; a machine's clean-up
import {app} from '../app.js';
import {progBar} from '../builds/detail.js';
import {deletedHtml} from '../history.js';
import {failedHtml, isFailed, loadingHtml} from '../lib/load.js';
import {cT, inOrder, mT, nameHtml, setTitles, specWord, titleOf} from '../lib/names.js';
import {isTextEntry, paint} from '../lib/paint.js';
import {listReveal} from '../lib/reveal.js';
import {toast, toastError} from '../lib/toast.js';
import {mdLine, mdPlain} from '../lib/md.js';
import {$, ago, agoT, agoTip, api, asBtn, closeBtn, esc, fileHtml, fmtMem, ico, nfmt, setHome, shortPath} from '../lib/util.js';
import {connLost, outage} from '../live.js';
import {go, pickShown, view} from '../nav.js';
import {cfgChanged, renderCfgEditor} from './editor.js';
import {fld} from './layers.js';
import {testLoad} from './test.js';
import {nOf} from './summary.js';
// --- configuration ---------------------------------------------------------------------------------------
export let cfgData = null;
export const KINDS = {machines: 'Machine', codes: 'Code'};

// (an answer asked for before another one was is not drawn: from before a save, the one just added is not in it)
export let cfgAsks = 0;
export async function loadConfig(poll = false, got = null) {  // (poll: from a poll or an event, not the user's own action; got: fetched)
  const n = got ? cfgAsks : ++cfgAsks;
  try {
    const d = got || await api('/api/config');
    if (n !== cfgAsks) return;
    // (the editor drawn at once from the answer before, showConfig: anew when its machine or code changed since, unless typed in)
    const s = app.cfgSel, e = s && s.name && cfgData && !isFailed(cfgData) && (cfgData[s.kind] || {})[s.name];
    if (e && app.cfgShown && ((d[s.kind] || {})[s.name] || {}).base !== e.base && !cfgChanged()) app.cfgShown = null;
    cfgData = d; setHome(cfgData.home); setTitles(cfgData.titles);
    loadTests();  // (each machine's last test: beside it in the list)
  } catch (e) {
    if (n !== cfgAsks) return;
    if (connLost(e)) { outage(e); return; }  // (no answer, signed out: the banner under the header; the lists as they were)
    cfgData = {failed: e};  // (the list and the editor say so, with Retry)
  }
  const s = app.cfgSel;
  if (view === 'config' && s && s.name && !isFailed(cfgData) && !cfgData.error && !cfgData[s.kind][s.name]) {  // (a link to one not there: the lists)
    toast(`No ${s.kind.slice(0, -1)} ${s.name}`, {kind: 'error'});
    return go({view: 'config', kind: s.kind}, {push: false});
  }
  renderCfgList(poll); renderCfgEditor();
  const p = app.cfgFocus;  // (an item of the list opened: nav.js focusPicked)
  app.cfgFocus = null;
  if (p && view === 'config' && !isTextEntry(document.activeElement)) pickShown($('#cfg-editor'), p);
}

// The view as it is shown (nav.js), at once: the list and the editor as the last answer had them (asked anew meanwhile:
// loadConfig), their frame before the first
export function showConfig() { renderCfgList(); renderCfgEditor(); }
let listKey = null;  // (the one chosen when the list was last brought to it: another chosen, the list is again)
function renderCfgList(poll) {
  const d = cfgData;
  if (!d) return paint($('#cfg-list'), `<h4>${ico('machine')}Machines <button class="small" disabled>+ New</button></h4>${loadingHtml('the machines and codes')}
    <div class="sep"></div><h4>${ico('code')}Codes <button class="small" disabled>+ New</button></h4>`);  // (the banner: once it is known, not 'nothing yet' meanwhile)
  if (isFailed(d)) { $('#cfg-banner').innerHTML = ''; return paint($('#cfg-list'), failedHtml(d.failed, 'config'), {poll, again: () => renderCfgList()}); }
  $('#cfg-banner').innerHTML = (d.error ? `<div class="banner err">${esc(d.error)}\n\nFix it in the file by hand (it is read again when it changes).</div>` : '')
    + (!d.error && !Object.keys(d.machines).length ? `<div class="banner info">Nothing configured yet. Add a machine (this computer, or one over ssh), then a code. An example to copy from: ${fileHtml(d.example)}.</div>` : '')
    + (d.renamed_outside || []).map(renamedHtml).join('');
  // under the title a machine's host, its description's first line, how many environments; a code's description, else its
  // path's end; the link's title: the id, the host (and how many environments: a long description cuts them off) or path
  // whole, the description
  const nEnvs = f => nOf(Object.keys(f.envs || {}).length, 'env');
  const metaOf = (kind, f) => kind === 'machines' ? [f.host || 'this computer', mdLine(f.description), nEnvs(f)].filter(Boolean).join(' · ') : mdLine(f.description) || shortPath(f.path);
  const tipOf = (kind, n, f) => [`id ${n}`, ...kind === 'machines' ? [f.host, nEnvs(f)] : [f.path], kind === 'machines' ? mdPlain(f.description) : mdLine(f.description)].filter(Boolean).join('\n');
  // (where Tab stops in the list, the arrows from there: the one chosen, else the first; lib/keys.js)
  const s = app.cfgSel, ms = inOrder(d.machines, d.order.machines), cs = inOrder(d.codes, d.order.codes), isOn = (kind, n) => !!s && s.kind === kind && s.name === n;
  const all = [...ms.map(([n]) => ['machines', n]), ...cs.map(([n]) => ['codes', n])], [sk, sn] = all.find(x => isOn(...x)) || all[0] || [];
  const link = (kind, n, e) => `<a class="item ${isOn(kind, n) ? 'on' : ''}"${isOn(kind, n) ? ' aria-current="page"' : ''} tabindex="${kind === sk && n === sn ? 0 : -1}" href="#/config/${kind}/${esc(n)}" title="${esc(tipOf(kind, n, e.form))}">${ico(kind === 'machines' ? 'machine' : 'code')}${esc(e.title || n)}
      <span class="meta">${esc(metaOf(kind, e.form))}</span></a>`;
  const item = (kind, n, e) => kind === 'machines' ? `<div class="irow">${link(kind, n, e)}${testMarkHtml(n)}</div>` : link(kind, n, e);
  paint($('#cfg-list'), `
    <h4>${ico('machine')}Machines ${testAllHtml(ms.length)}<button class="small" data-cfg-new="machines">+ New</button></h4>
    ${ms.map(([n, e]) => item('machines', n, e)).join('') || '<div class="meta" style="padding:0 8px">none</div>'}
    <div class="sep"></div>
    <h4>${ico('code')}Codes <button class="small" data-cfg-new="codes" ${Object.keys(d.machines).length ? '' : 'disabled title="Add a machine first"'}>+ New</button></h4>
    ${cs.map(([n, e]) => item('codes', n, e)).join('') || '<div class="meta" style="padding:0 8px">none</div>'}
    ${deletedHtml(d.deleted)}
    <div class="sep"></div>
    <div class="help">Files in ${fileHtml(d.dir)}: each machine and code in its own (<code>machines/ID.toml</code>, <code>codes/ID.toml</code>; a new one's id the next number, its title any text). Each save is a version of it: its History. <code>shipyard.toml</code> there: where studies go, forges, include (by hand).</div>`, {poll, again: () => renderCfgList()});
  const list = $('#cfg-list'), key = app.cfgSel && app.cfgSel.name ? `${app.cfgSel.kind}/${app.cfgSel.name}` : null;
  if (key !== listKey && list.offsetParent) { listKey = key; listReveal(list); }
}

// Each machine's last test, beside it (a link to its Test tab): ✓ 2 h, ✗ 1 d, – (never), ✓? (of older settings), … while
// tested; not connected: Connect. Test all: every machine with its saved settings, on the server, 4 at a time (not those not
// connected). Asked with the configuration, every 2 s while one is tested (GET /api/machines/test: no machine asked)
let testsAll = null, testsTimer = 0;
const tested = () => Object.values((testsAll || {}).machines || {}).some(m => m.state === 'testing');
export async function loadTests() {
  clearTimeout(testsTimer);
  const was = testsAll;
  try { testsAll = await api('/api/machines/test'); } catch { return; }
  if (view !== 'config') return;
  renderCfgList(true);
  const s = app.cfgSel, st = a => s && s.kind === 'machines' && s.name && a && (a.machines[s.name] || {}).state;
  if (st(testsAll) !== st(was)) testLoad();  // (the one shown: begun or ended by Test all, its tab follows it)
  if (tested()) testsTimer = setTimeout(loadTests, 2000);
}
const short = t => ago(t).replace(/^(\d+)([smhd]) ago$/, '$1 $2');
function testMarkHtml(n) {
  const m = ((testsAll || {}).machines || {})[n];
  if (!m) return '';
  const said = m.ok === null ? 'never tested' : `last test ${m.ok ? '✓' : '✗'} ${agoTip(m.at)}${m.current ? '' : ', of older settings: they were changed since'}${m.problem ? `\n${m.problem}` : ''}`;
  const now = m.state === 'testing' ? m.waiting ? 'waiting for its turn (4 machines at a time)' : 'testing now'
    : m.state === 'offline' ? 'not tested by Test all: not connected' : '';
  const mark = m.state === 'testing' ? '<span class="pulse">…</span>'
    : m.ok === null ? '<span class="meta">–</span>'
    : `<span class="${m.ok ? 'good' : 'bad'}">${m.ok ? '✓' : '✗'}${m.current ? '' : '?'}</span> ${esc(short(m.at))}`;
  const off = m.offline ? `<span class="tconn meta">${m.offline === 'disconnected' ? 'disconnected' : 'not connected'}: <a${asBtn()} data-tconnect="${esc(n)}" title="${esc(`Connect ${mT(n)} (ssh without prompts; one that asks for a password or MFA: shipyard connect ${specWord('machines', n)} in a terminal)`)}">Connect</a></span>` : '';
  return `<a class="tmark" tabindex="-1" data-m="${esc(n)}" href="#/config/machines/${esc(n)}/test" title="${esc([now, said, 'Click: its Test tab'].filter(Boolean).join('\n'))}">${mark}</a>${off}`;
}
function testAllHtml(n) {
  const a = testsAll || {}, run = a.n > a.done;
  return `<button class="small${run ? ' busy' : ''}" data-tall ${!n || run ? 'disabled' : ''} title="${run ? `${a.done} of ${a.n} tested. ` : ''}Test every machine with its saved settings: ssh, the root, git, each environment, the variables the codes require; on the server, 4 at a time (you may go elsewhere meanwhile). One not connected is not tested, nor connected">${run ? 'Testing…' : 'Test all'}</button>`;
}
export async function testAll() {
  try { testsAll = await api('/api/machines/test', {}); } catch (e) { return toastError(e); }
  const off = Object.keys(testsAll.skipped || {});
  if (off.length) toast(`Not tested, not connected: ${off.map(mT).join(', ')}`, 6000);
  loadTests();
}
export async function testConnect(n) {
  try { const r = await api(`/api/machine/${encodeURIComponent(n)}/connect`, {}); toast(r.output, 6000); }
  catch (e) { toastError(e, `${mT(n)} not connected (one that asks for a password or MFA: shipyard connect ${specWord('machines', n)} in a terminal): `); }
  loadTests();
}

// A machine or code renamed by hand, as it seems (removed and another added with the same settings): its builds and
// history are still under the old id until shipyard renamed takes them along
const renamedHtml = r => {
  const what = r.kind.slice(0, -1), at = r.kind === 'machines' ? '@' : '';
  const who = (id, title) => `${what} <b>${esc(title || id)}</b>${title && title !== id ? ` (id ${esc(id)})` : ''}`;
  return `<div class="banner warn" data-renamed="${esc(r.kind)}/${esc(r.old)}">${closeBtn(`style="float:right" data-renamed-hide="${esc(r.kind)}/${esc(r.old)}"`, 'Hide', 'small', 'Hide this (shipyard renamed still takes them along)')}${who(r.old, r.old_title)} was removed and ${who(r.new, r.new_title)} added outside shipyard, with the same settings: renamed by hand? Its builds and history are still under ${esc(r.old)}: <code style="white-space:nowrap">shipyard renamed ${at}${esc(r.old)} ${at}${esc(r.new)}</code> takes them along.</div>`;
};
export async function renamedHide(key) {
  try { await api(`/api/config/${key}/renamed-hint`, {}); } catch (e) { return toastError(e); }
  loadConfig();
}

// The environments of a machine (its form's), and what is built on: a machine, or each of its environments (M%E).
export const envsOf = m => Object.keys(((cfgData.machines[m] || {}).form || {}).envs || {});
export const targetsOf = m => envsOf(m).length ? envsOf(m).map(e => `${m}%${e}`) : [m];
export const machineIds = () => inOrder(cfgData.machines, cfgData.order.machines).map(([m]) => m);  // (in the configuration's order)
const allEnvs = () => [...new Set(machineIds().flatMap(envsOf))];
// machines (all its environments) and single environments of them (M%E), a row each; by title, the values ids
export const machineChecks = (key, chosen) => `<div class="checks" data-f="${key}" data-multi>${machineIds().map(m =>
  `<div class="mrow"><label><input type="checkbox" value="${esc(m)}" ${(chosen || []).includes(m) ? 'checked' : ''}>${nameHtml('machines', m)}</label>`
  + (envsOf(m).length ? `<span class="envs" title="only this environment of ${esc(mT(m))}">${envsOf(m).map(e => `<label><input type="checkbox" value="${esc(m + '%' + e)}" ${(chosen || []).includes(m + '%' + e) ? 'checked' : ''}>%${esc(e)}</label>`).join('')}</span>` : '') + '</div>').join('')}</div>`;
// the environments a code (variant) is built in, on the machines that have them; none checked: all (folded unless
// some are checked: the checks by machine above say the same, one machine at a time)
export const envChecks = (chosen, inherit) => allEnvs().length ? fld('environments', 'envs', '', {html: `<details class="envnames"${(chosen || []).length ? ' open' : ''}><summary>by environment name, on every machine that has it</summary><div class="checks" data-f="envs" data-multi>${allEnvs().map(e =>
  `<label title="${esc(e)}: ${esc(machineIds().filter(m => envsOf(m).includes(e)).map(mT).join(', '))}"><input type="checkbox" value="${esc(e)}" ${(chosen || []).includes(e) ? 'checked' : ''}>${esc(e)}</label>`).join('')}</div></details>`,
  hint: `on machines with environments, built in these; none checked: ${inherit ? 'as for the code' : 'in all of them'}`}) : '';

// --- a machine's clean-up (Clean up…): on the server, in the background; shown as it is whenever the machine is, its
// state followed while it looks or removes (the page may show something else meanwhile and come back)
const cleanSt = {};  // {machine: its state (the server's cleanup_state)}
const cleanErr = {};  // {machine: why Remove selected was refused (beside it, until it is pressed again or the list changes)}
let cleanTimer = null;
const cleanBusy = st => st && (st.state === 'looking' || st.state === 'removing');
const cleanShown = name => view === 'config' && app.cfgSel && app.cfgSel.kind === 'machines' && app.cfgSel.name === name;
export async function cleanLoad(name) {
  clearTimeout(cleanTimer);
  try { cleanSt[name] = await api(`/api/machine/${encodeURIComponent(name)}/cleanup`); } catch (e) {
    if (cleanShown(name) && !(name in cleanSt) && $('#cfg-clean')) $('#cfg-clean').innerHTML = '';  // (its sign: not for ever)
    return;
  }
  if (!cleanShown(name)) return;
  cleanRender(name);
  if (cleanBusy(cleanSt[name])) cleanTimer = setTimeout(() => cleanShown(name) && cleanLoad(name), 1000);
}
// its clean-up in the editor just drawn: as last known, else a sign (seen only when it takes a while) till it is
export function cleanShow(name) {
  const el = $('#cfg-clean');
  if (el && name in cleanSt) cleanRender(name); else if (el) el.innerHTML = '<p class="meta pulse late">loading its clean-up…</p>';
}
function cleanRender(name) {
  const el = $('#cfg-clean'), st = cleanSt[name] || {state: 'none'}, b = $('[data-cfg=orphans]');
  if (b) { b.classList.toggle('busy', cleanBusy(st)); b.disabled = cleanBusy(st); }
  if (!el) return;
  const h = cleanHtml(name, st);
  if (el.dataset.h === h) return;  // (unchanged: left alone, its boxes as ticked)
  const key = i => JSON.stringify([i.code, i.dir, i.env]), was = {};  // (the same items again: as they were ticked)
  el.querySelectorAll('[data-orphan]').forEach(c => { const i = (el._items || [])[+c.dataset.orphan]; if (i) was[key(i)] = c.checked; });
  el.dataset.h = h; el.innerHTML = h; el._items = st.items || [];
  el.querySelectorAll('[data-orphan]').forEach(c => { const k = key(el._items[+c.dataset.orphan]); if (k in was) c.checked = was[k]; });
}
export async function cleanStart(name) {
  try { cleanSt[name] = await api(`/api/machine/${encodeURIComponent(name)}/orphans`, {}); } catch (e) { return toastError(e); }
  cleanLoad(name);
}
export async function cleanAct(what, name) {
  if (!name) return;
  const st = cleanSt[name] || {}, url = `/api/machine/${encodeURIComponent(name)}`;
  try {
    if (what === 'remove') {
      const items = [...document.querySelectorAll('#cfg-clean [data-orphan]')].filter(c => c.checked).map(c => st.items[+c.dataset.orphan]);
      if (!items.length) return toast('Nothing ticked');
      const kb = items.reduce((a, i) => a + (i.kb || 0), 0);
      if (!confirm(`Remove on ${titleOf('machines', name)} (${fmtMem(kb)}): ${items.map(cleanName).join(', ')}?`)) return;
      delete cleanErr[name];
      try { cleanSt[name] = await api(`${url}/prune`, {items: items.map(i => ({code: i.code, dir: i.dir, env: i.env}))}); }
      catch (e) { cleanErr[name] = e.message; return cleanRender(name); }
      return cleanLoad(name);
    } else if (what === 'cancel') {
      if (!confirm(`Stop removing on ${titleOf('machines', name)}? What is removed by then stays removed; the rest stays.`)) return;
      cleanSt[name] = await api(`${url}/cleanup/cancel`, {});
    }
    delete cleanErr[name];
    if (what === 'close') cleanSt[name] = await api(`${url}/cleanup/close`, {});
    else if (what === 'again') return cleanStart(name);
  } catch (e) { toastError(e); }
  cleanLoad(name);
}
const cleanName = i => i.kind === 'snapshot' ? `${i.partial ? 'incomplete ' : ''}snapshot of build ${i.build}` : i.whole ? `${cT(i.code)} (the whole code)` : `${cT(i.code)}:${i.variant || i.dir}${i.env ? ' in ' + i.env : ''}`;  // (a code by title while configured)
function cleanHtml(name, st) {
  if (!st || st.state === 'none') return '';
  const close = cleanBusy(st) ? '' : '<button class="small" data-clean="close" title="Close: forget what was found (Clean up… looks again)">✕ Close</button>';
  const head = (text, extra = '') => `<div class="row" style="margin-top:10px"><b>Clean up ${nameHtml('machines', name)}</b><span class="meta">${text}</span><span style="margin-left:auto" class="row">${extra}${close}</span></div>`;
  const since = t => t ? `${Math.max(0, Math.round(Date.now() / 1000 - t))} s` : '';
  if (st.state === 'looking') return head(`looking… (${since(st.started)}: the sizes of its directories; you may go elsewhere meanwhile, it goes on)`) + '<div class="pbar busy"><div></div></div>';
  if (st.state === 'error' && !(st.items || []).length) return head('') + `<div class="err-inline">${esc(st.error || 'failed')}</div>`;
  if (st.state === 'removing') {
    const p = st.progress || {}, pct = p.files ? Math.min(100, Math.round(100 * p.done / p.files)) : undefined;
    const what = (st.items || []).filter(i => (st.chosen || []).some(([c, d, e]) => c === i.code && d === i.dir && e === i.env));
    return head(st.cancel ? 'cancelling…' : `removing… (${since(st.removing_since)}; you may go elsewhere meanwhile, it goes on)`,
        `<button class="small" data-clean="cancel" ${st.cancel ? 'disabled' : ''} title="Stop removing: what is removed by then stays removed">Cancel</button>`)
      + progBar({pct}) + `<div class="meta">${p.files ? `${nfmt(p.done)} of ${nfmt(p.files)} files and directories (${pct}%) · about ${fmtMem(p.kb * Math.min(1, p.done / p.files))} of ${fmtMem(p.kb)}` : `${nfmt(p.done)} files and directories`}: ${what.map(i => esc(cleanName(i))).join(', ')}</div>`
      + (p.current ? `<div class="meta mono" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(p.current)}">${esc(p.current)}</div>` : '');
  }
  const items = st.items || [], total = items.reduce((a, i) => a + (i.kb || 0), 0);
  const note = st.state === 'removed' ? `<div class="banner info" style="margin:6px 0">Removed ${(st.removed || []).map(i => esc(cleanName(i))).join(', ')} (${fmtMem((st.removed || []).reduce((a, i) => a + (i.kb || 0), 0))}).</div>`
    : st.state === 'error' ? `<div class="err-inline" style="margin:6px 0">Removing failed: ${esc(st.error || 'failed')}. Some of it may be gone: <a${asBtn()} data-clean="again">look again</a>.</div>`
    : st.state === 'cancelled' ? `<div class="banner warn" style="margin:6px 0">Cancelled after ${nfmt((st.progress || {}).done)} of ${nfmt((st.progress || {}).files)} files and directories: what was removed by then is gone, the rest is still there. The sizes below are from before: <a${asBtn()} data-clean="again">look again</a>.</div>` : '';
  if (!items.length) return head('') + note + `<p class="help">Nothing ${st.state === 'found' ? '' : 'more '}to clean up on ${nameHtml('machines', name)}: every directory there belongs to a code and variant built there.</p>`;
  return head(st.looked ? `looked ${agoT(st.looked)}` : '', `<button class="small" data-clean="again" title="Look again (the sizes now)">Look again</button>`) + note
    + `<p class="help">On ${nameHtml('machines', name)}, of codes and variants it no longer builds (renamed, removed, or not on it any more). Their builds stay in the history.</p>
    <table class="orphans"><tr><th></th><th>code, variant</th><th class="num">size</th><th class="num">files</th><th>last build</th></tr>${items.map((i, n) => `<tr><td><input type="checkbox" checked data-orphan="${n}"></td>
      <td><b>${i.code ? nameHtml('codes', i.code) : 'snapshot'}</b>${i.kind === 'snapshot' ? ` <span class="meta">of build ${esc(String(i.build))}${i.partial ? ' (incomplete: one cut short or replaced)' : ''}</span>` : i.whole ? ' <span class="meta">(the whole code)</span>' : ':' + esc(i.variant || i.dir) + (i.env ? ` <span class="meta">in ${esc(i.env)}</span>` : '')}
        <div class="meta mono">${i.paths.map(esc).join('<br>') || '(only its ref in the repository)'}</div></td>
      <td class="num">${fmtMem(i.kb)}</td><td class="num">${i.files ? nfmt(i.files) : ''}</td><td class="meta">${i.last ? `last build ${i.last.id}, ${agoT(i.last.finished)}` : ''}</td></tr>`).join('')}
      <tfoot><tr><td></td><td class="meta">total</td><td class="num">${fmtMem(total)}</td><td class="num">${nfmt(items.reduce((a, i) => a + (i.files || 0), 0))}</td><td></td></tr></tfoot></table>
    <div class="row"><button class="primary danger" data-clean="remove">Remove selected</button>${cleanErr[name] ? `<span class="clean-err">${esc(cleanErr[name])}</span>` : ''}</div>`;
}
