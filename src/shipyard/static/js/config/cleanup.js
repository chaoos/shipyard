// Configuration: Clean up: what the machines no longer build (directories of codes and variants renamed, removed or not on
// them any more; study builds and snapshots no study used for days) and the core dumps of studies, every machine on one page, grouped by machine
// (#/config/cleanup?machine=M: that one only). Each one looked at on the server in the background, side by side (the page
// may show something else meanwhile and come back); nothing ticked: only what is ticked and removed goes
import {app} from '../app.js';
import {progBar} from '../builds/detail.js';
import {loadingHtml} from '../lib/load.js';
import {cT, mT, nameHtml, specWord} from '../lib/names.js';
import {paint} from '../lib/paint.js';
import {toast, toastError} from '../lib/toast.js';
import {$, agoT, api, asBtn, esc, fmtMem, ico, nfmt} from '../lib/util.js';
import {openDialog} from '../lib/widgets.js';
import {connLost, outage} from '../live.js';
import {view} from '../nav.js';
import {cfgData, machineIds} from './list.js';

let cleanSt = null;  // {machine: its clean-up (GET /api/cleanup: the server's cleanup_state, offline, hint, skipped)}
const cleanErr = {};  // {machine: why its Remove was refused (in its group, until it is pressed again or looked at again)}
const ticked = new Set();  // (what is ticked, keyOf: kept over a poll and the page drawn anew)
let cleanTimer = 0;
const cleanBusy = st => !!st && (st.state === 'looking' || st.state === 'removing');
const cleanShown = () => view === 'config' && app.cfgPage === 'cleanup';
const keyOf = (m, i) => JSON.stringify([m, i.code, i.dir, i.env]);
const shownMachines = () => cfgData && cfgData.machines ? machineIds().filter(m => !app.cleanFilter || m === app.cleanFilter) : [];  // (in the configuration's order)
const sumKb = items => items.reduce((a, i) => a + (i.kb || 0), 0);
// what an item is, by its kind (a new kind of storage: a new text here, nothing else)
const cleanName = i => i.kind === 'cores' ? `core dumps of study ${i.study}` : i.kind === 'snapshot' ? `${i.partial ? 'incomplete ' : ''}snapshot of build ${i.build}` : i.whole ? `${cT(i.code)} (the whole code)` : `${cT(i.code)}:${i.variant || i.dir}${i.env ? ' in ' + i.env : ''}`;  // (a code by title while configured)
const cleanWhatHtml = i => i.kind === 'cores' ? `<b>core dumps</b> <span class="meta">of study</span> <a href="#/runs/${encodeURIComponent(i.study)}">${esc(i.study)}</a>` : `<b>${i.code ? nameHtml('codes', i.code) : 'snapshot'}</b>${i.kind === 'snapshot' ? ` <span class="meta">of build ${esc(String(i.build))}${i.partial ? ' (incomplete: one cut short or replaced)' : ''}</span>`
  : i.whole ? ' <span class="meta">(the whole code)</span>' : ':' + esc(i.variant || i.dir) + (i.env ? ` <span class="meta">in ${esc(i.env)}</span>` : '') + (i.kind === 'params' ? ' <span class="meta">(a study build)</span>' : '')}`;

// Each machine's clean-up as it is now (no machine asked), drawn; asked again every second while one shown looks or removes
async function cleanLoad() {
  clearTimeout(cleanTimer);
  try { cleanSt = await api('/api/cleanup'); } catch (e) {
    if (connLost(e)) outage(e); else if (cleanShown()) toastError(e);
    return;
  }
  const have = new Set(Object.entries(cleanSt).flatMap(([m, st]) => (st.items || []).map(i => keyOf(m, i))));
  for (const k of [...ticked]) if (!have.has(k)) ticked.delete(k);  // (gone, or looked at anew: not ticked)
  if (!cleanShown()) return;
  cleanRender(true);
  if (Object.keys(cleanSt).some(m => (!app.cleanFilter || m === app.cleanFilter) && cleanBusy(cleanSt[m]))) cleanTimer = setTimeout(() => cleanShown() && cleanLoad(), 1000);
}
// The page opened: what is known at once, then the machines shown not looked at yet are looked at (those connected)
export async function cleanOpen() {
  await cleanLoad();
  if (!cleanSt || !cleanShown()) return;
  const todo = Object.keys(cleanSt).filter(m => (!app.cleanFilter || m === app.cleanFilter) && cleanSt[m].state === 'none' && !cleanSt[m].offline);
  if (todo.length) cleanLook(todo, false);
}
async function cleanLook(names, said = true) {
  names.forEach(m => delete cleanErr[m]);
  for (const k of [...ticked]) if (names.includes(JSON.parse(k)[0])) ticked.delete(k);  // (looked at anew: nothing ticked there)
  try { cleanSt = await api('/api/cleanup/look', {names}); } catch (e) { return toastError(e); }
  const off = names.filter(m => (cleanSt[m] || {}).skipped);
  if (said && off.length) toast(`Not looked at, not connected: ${off.map(mT).join(', ')}`, 6000);
  cleanLoad();
}

// The page in the configuration's editor (config/editor.js renderCfgEditor): the machines shown, a group each
export function cleanRender(poll) {
  const ed = $('#cfg-editor');
  if (!ed) return;
  paint(ed, cleanHtml(), {poll});
  cleanSum();
}
function cleanHtml() {
  const f = app.cleanFilter, ms = shownMachines();
  const sel = `<button class="primary danger" data-clean="remove" disabled title="Remove what is ticked, on each machine (asked first)">Remove selected…</button>`;
  const look = ms.length ? `<button data-clook="${esc(ms.join(' '))}" ${ms.every(m => cleanBusy((cleanSt || {})[m])) ? 'disabled' : ''} title="Look again at ${f ? esc(mT(f)) : 'every machine connected'}: what is there now, the sizes now">Look again</button>` : '';
  const head = `<div class="ehead"><div class="row"><h3>${ico('clean')}Clean up</h3>${f ? `<span class="meta">only ${nameHtml('machines', f)} · <a href="#/config/cleanup">all machines</a></span>` : ''}
    <span style="margin-left:auto" class="row">${look}${sel}</span></div></div>`;
  const help = `<p class="help">What the machines no longer build: directories of codes and variants renamed, removed or not on them any more, and study builds and snapshots no study used for 30 days, and the core dumps of each study (the files a step that crashed wrote, with core dumps on: Settings → Job; only those, never an output beside them). Nothing is ticked: only what you tick and remove goes. Their builds stay in the history. Shell: <code>shipyard prune --all</code>.</p>`;
  const body = !cfgData || !cfgData.machines || !cleanSt ? loadingHtml('what there is to clean up')
    : f && !cfgData.machines[f] ? `<div class="banner warn">No machine ${esc(f)}: <a href="#/config/cleanup">all machines</a>.</div>`
    : !ms.length ? '<p class="meta">No machines yet.</p>'
    : `<table class="orphans cleanup" data-cards="mark line"><thead><tr><th></th><th data-l="">what, where</th><th class="num">size</th><th class="num">files</th><th>last</th></tr></thead>
      ${ms.map(groupHtml).join('')}${ms.length > 1 ? totalHtml(ms) : ''}</table>`;
  return `<div class="editor" id="cfg-cleanup">${head}${help}${body}</div>`;
}
function totalHtml(ms) {
  const items = ms.flatMap(m => (cleanSt[m] || {}).items || []);
  return !items.length ? '' : `<tfoot><tr><td></td><td class="meta">total on ${ms.length} machines</td><td class="num">${fmtMem(sumKb(items))}</td><td class="num">${nfmt(items.reduce((a, i) => a + (i.files || 0), 0))}</td><td></td></tr></tfoot>`;
}
// its paths: one per line; core dumps (a file each, hundreds of them): how many, the paths behind a click
const cleanPathsHtml = i => i.kind === 'cores' ? `<details class="meta"><summary>${nfmt(i.paths.length)} core file${i.paths.length === 1 ? '' : 's'} under <span class="mono">${esc(i.dir)}/</span> (nothing else there goes)</summary><div class="mono">${i.paths.map(esc).join('<br>')}</div></details>`
  : `<div class="meta mono">${i.paths.map(esc).join('<br>') || '(only its ref in the repository)'}</div>`;
const cleanLastHtml = i => i.kind === 'cores' ? (i.newest ? `the last written ${agoT(i.newest)}` : '') : i.last ? `last build ${i.last.id}, ${agoT(i.last.finished)}` : '';
const since = t => t ? `${Math.max(0, Math.round(Date.now() / 1000 - t))} s` : '';
function groupHtml(m) {
  const st = cleanSt[m] || {state: 'none'}, items = st.items || [], b = cleanBusy(st), off = st.offline || (st.state === 'none' && st.skipped);
  const connect = off ? `<span class="meta">${st.offline === 'disconnected' ? 'disconnected' : 'not connected'}: <a${asBtn()} data-cconnect="${esc(m)}" title="${esc(`Connect ${mT(m)} (ssh without prompts; one that asks for a password or MFA: shipyard connect ${specWord('machines', m)} in a terminal)`)}">Connect</a></span>` : '';
  const said = st.state === 'none' ? (off ? '' : 'not looked at') : st.state === 'looking' ? `looking… (${since(st.started)}: the sizes of its directories)`
    : st.state === 'removing' ? (st.cancel ? 'cancelling…' : `removing… (${since(st.removing_since)})`)
    : st.state === 'error' && !items.length ? 'error' : items.length ? `${fmtMem(sumKb(items))} in ${items.length}${st.looked ? ` · looked ${agoT(st.looked)}` : ''}` : 'nothing to clean up';
  const all = items.length && items.every(i => ticked.has(keyOf(m, i)));
  const btns = (items.length && !b ? `<button class="small" data-csel="${esc(m)}">${all ? 'Select none' : `Select all of ${esc(mT(m))}`}</button>` : '')
    + (st.state === 'removing' ? `<button class="small" data-clean="cancel" data-cm="${esc(m)}" ${st.cancel ? 'disabled' : ''} title="Stop removing: what is removed by then stays removed">Cancel</button>`
      : `<button class="small" data-clook="${esc(m)}" ${b ? 'disabled' : ''} title="Look at ${esc(mT(m))}: what is there now, the sizes now">${st.state === 'none' ? 'Look' : 'Look again'}</button>`);
  let more = '';
  if (st.state === 'looking') more = '<div class="pbar busy"><div></div></div>';
  else if (st.state === 'error' && !items.length) more = `<div class="err-inline">${esc(st.error || 'failed')}</div>`;
  else if (st.state === 'removing') {
    const p = st.progress || {}, pct = p.files ? Math.min(100, Math.round(100 * p.done / p.files)) : undefined;
    more = progBar({pct}) + `<div class="meta">${p.files ? `${nfmt(p.done)} of ${nfmt(p.files)} files and directories (${pct}%) · about ${fmtMem(p.kb * Math.min(1, p.done / p.files))} of ${fmtMem(p.kb)}` : `${nfmt(p.done)} files and directories`}</div>`
      + (p.current ? `<div class="meta mono" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(p.current)}">${esc(p.current)}</div>` : '');
  } else if (st.state === 'removed') more = `<div class="banner info" style="margin:6px 0">Removed ${(st.removed || []).map(i => esc(cleanName(i))).join(', ') || 'nothing (in use again by then)'} (${fmtMem(sumKb(st.removed || []))}).</div>`;
  else if (st.state === 'error') more = `<div class="err-inline" style="margin:6px 0">Removing failed: ${esc(st.error || 'failed')}. Some of it may be gone: <a${asBtn()} data-clook="${esc(m)}">look again</a>.</div>`;
  else if (st.state === 'cancelled') more = `<div class="banner warn" style="margin:6px 0">Cancelled after ${nfmt((st.progress || {}).done)} of ${nfmt((st.progress || {}).files)} files and directories: what was removed by then is gone, the rest is still there. The sizes below are from before: <a${asBtn()} data-clook="${esc(m)}">look again</a>.</div>`;
  if (cleanErr[m]) more += `<div class="err-inline clean-err" style="margin:6px 0">${esc(cleanErr[m])}</div>`;
  const chosen = st.state === 'removing' ? new Set((st.chosen || []).map(([c, d, e]) => JSON.stringify([m, c, d, e]))) : null;
  const rows = items.map((i, n) => `<tr${chosen && chosen.has(keyOf(m, i)) ? ' class="cgoing"' : ''}><td><input type="checkbox" data-orphan="${esc(keyOf(m, i))}" data-cm="${esc(m)}" data-ci="${n}" aria-label="${esc(cleanName(i))}" ${ticked.has(keyOf(m, i)) ? 'checked' : ''} ${b ? 'disabled' : ''}></td>
      <td>${cleanWhatHtml(i)}${cleanPathsHtml(i)}</td>
      <td class="num">${fmtMem(i.kb)}</td><td class="num">${i.files ? nfmt(i.files) : ''}</td><td class="meta">${cleanLastHtml(i)}</td></tr>`).join('');
  const total = items.length > 1 ? `<tr class="ctotal"><td></td><td class="meta">total on ${esc(mT(m))}</td><td class="num">${fmtMem(sumKb(items))}</td><td class="num">${nfmt(items.reduce((a, i) => a + (i.files || 0), 0))}</td><td></td></tr>` : '';
  return `<tbody data-cgroup="${esc(m)}"><tr class="cgroup"><th colspan="5"><div class="row">${ico('machine')}<b>${nameHtml('machines', m)}</b><span class="meta">${said}</span>${connect}<span style="margin-left:auto" class="row">${btns}</span></div>${more}</th></tr>${rows}${total}</tbody>`;
}

// What is ticked of the machines shown (not one busy): {machine: [items]}
function tickedBy() {
  const by = {};
  for (const m of cleanSt ? shownMachines() : []) {
    const st = cleanSt[m];
    const items = st && !cleanBusy(st) ? (st.items || []).filter(i => ticked.has(keyOf(m, i))) : [];
    if (items.length) by[m] = items;
  }
  return by;
}
// Remove selected: how many, how much, on how many machines
function cleanSum() {
  const btn = $('#cfg-cleanup [data-clean=remove]');
  if (!btn) return;
  const by = tickedBy(), items = Object.values(by).flat(), n = Object.keys(by).length;
  btn.disabled = !items.length;
  btn.textContent = items.length ? `Remove selected (${items.length}, ${fmtMem(sumKb(items))}${n > 1 ? ` on ${n} machines` : ''})…` : 'Remove selected…';
}
// Asked first: what goes, by machine
function askRemove(by) {
  const ms = Object.keys(by), items = Object.values(by).flat();
  return new Promise(res => {
    const d = openDialog(`<form method="dialog"><h4>Remove ${items.length === 1 ? 'this' : `these ${items.length}`} (${fmtMem(sumKb(items))}) on ${ms.length === 1 ? esc(mT(ms[0])) : `${ms.length} machines`}?</h4>
      ${ms.map(m => `<p style="margin:10px 0 4px"><b>${esc(mT(m))}</b> <span class="meta">${fmtMem(sumKb(by[m]))}</span></p><ul class="cask">${by[m].map(i => `<li>${esc(cleanName(i))} <span class="meta mono">${i.kind === 'cores' ? `${nfmt(i.paths.length)} core file${i.paths.length === 1 ? '' : 's'} under ${esc(i.dir)}/` : i.paths.map(esc).join(' ')}</span></li>`).join('')}</ul>`).join('')}
      <p class="meta">Gone for good; their builds stay in the history. A machine where builds are queued or running refuses it (the others go on).</p>
      <div class="row" style="justify-content:flex-end;margin-top:14px"><button value="no">Cancel</button><button value="ok" class="primary danger">Remove</button></div></form>`, {id: 'clean-dlg'});
    d.addEventListener('close', () => res(d.returnValue === 'ok'));
  });
}
async function cleanRemove() {
  const by = tickedBy();
  if (!Object.keys(by).length) return toast('Nothing ticked');
  if (!await askRemove(by)) return;
  for (const [m, items] of Object.entries(by)) {  // (one at a time: each in the background there)
    delete cleanErr[m];
    try {
      cleanSt[m] = {...cleanSt[m], ...await api(`/api/machine/${encodeURIComponent(m)}/prune`, {items: items.map(i => ({code: i.code, dir: i.dir, env: i.env}))})};
      items.forEach(i => ticked.delete(keyOf(m, i)));
    } catch (e) { cleanErr[m] = e.message; }
  }
  cleanRender(); cleanLoad();
}
async function cleanCancel(m) {
  if (!confirm(`Stop removing on ${mT(m)}? What is removed by then stays removed; the rest stays.`)) return;
  try { cleanSt[m] = {...cleanSt[m], ...await api(`/api/machine/${encodeURIComponent(m)}/cleanup/cancel`, {})}; } catch (e) { toastError(e); }
  cleanLoad();
}
async function cleanConnect(m) {
  try { const r = await api(`/api/machine/${encodeURIComponent(m)}/connect`, {}); toast(r.output, 6000); }
  catch (e) { toastError(e, `${mT(m)} not connected (one that asks for a password or MFA: shipyard connect ${specWord('machines', m)} in a terminal): `); return cleanLoad(); }
  if (((cleanSt || {})[m] || {}).state === 'none') cleanLook([m]); else cleanLoad();
}

export function wireCleanup() {
  document.addEventListener('change', ev => {
    const c = ev.target.closest && ev.target.closest('#cfg-cleanup [data-orphan]');
    if (!c) return;
    if (c.checked) ticked.add(c.dataset.orphan); else ticked.delete(c.dataset.orphan);
    cleanSum();
    const st = (cleanSt || {})[c.dataset.cm], s = $(`#cfg-cleanup [data-csel="${CSS.escape(c.dataset.cm)}"]`);
    if (st && s) s.textContent = (st.items || []).every(i => ticked.has(keyOf(c.dataset.cm, i))) ? 'Select none' : `Select all of ${mT(c.dataset.cm)}`;
  });
  document.addEventListener('click', ev => {
    const t = ev.target.closest && ev.target.closest('#cfg-cleanup [data-clean], #cfg-cleanup [data-clook], #cfg-cleanup [data-csel], #cfg-cleanup [data-cconnect]');
    if (!t || t.disabled) return;
    if (t.dataset.clean === 'remove') cleanRemove();
    else if (t.dataset.clean === 'cancel') cleanCancel(t.dataset.cm);
    else if (t.dataset.clook) cleanLook(t.dataset.clook.split(' '));
    else if (t.dataset.cconnect) cleanConnect(t.dataset.cconnect);
    else if (t.dataset.csel) {
      const m = t.dataset.csel, items = (cleanSt[m] || {}).items || [], all = items.every(i => ticked.has(keyOf(m, i)));
      items.forEach(i => all ? ticked.delete(keyOf(m, i)) : ticked.add(keyOf(m, i)));
      cleanRender();
    }
  });
}
