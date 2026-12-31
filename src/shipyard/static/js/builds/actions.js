// What the Builds page asks the server to do: build, stages, tests, clean, check remotes, update stale
import {app} from '../app.js';
import {focusBack, focusIn, linkSel} from '../lib/keys.js';
import {buildMsgT, cT, tT} from '../lib/names.js';
import {isPhone} from '../lib/phone.js';
import {reveal} from '../lib/reveal.js';
import {cellHash} from '../lib/route.js';
import {toast, toastError} from '../lib/toast.js';
import {$, ACTIVE, KIND, api, esc, pulse} from '../lib/util.js';
import {openDialog} from '../lib/widgets.js';
import {refresh, state} from '../live.js';
import {plainClick, syncRoute, view} from '../nav.js';
import {loadCell, logPhase, openCell, renderDetail, resetLog, showLogLine, targetText, testText} from './detail.js';
import {markUnread, mv, renderMatrix, renderPop, saveMv} from './matrix.js';
// --- actions ------------------------------------------------------------------------------------------
// Actions under way: the button that started one pulses and takes no second click, and the buttons it
// would collide with are off, until its effect is seen: a build until it shows up (queued or later), a
// cancel until the build is no longer active, everything else until the server answered.
// Keys: build:<cell>, cancel:<cell>, check:<cell>, bt:<cell>, with <cell> = code@machine:variant.
export const pend = new Map();
export const cellKey = c => `${c.code}@${c.machine}:${c.variant || 'default'}`;
function buildStates() {
  const m = new Map();
  for (const b of (state && state.builds) || []) m.set(b.id, b.state);
  for (const b of (app.cellData && app.cellData.builds) || []) m.set(b.id, b.state);
  return m;
}
export function settle() {  // whether an action's effect showed (its buttons change)
  const st = buildStates();
  let changed = false;
  for (const [k, p] of pend) {
    if ((p.kind === 'build' && p.ids && p.ids.every(i => st.has(i))) ||
        (p.kind === 'cancel' && p.ids.every(i => !ACTIVE.includes(st.get(i))))) { pend.delete(k); changed = true; }
  }
  return changed;
}
function rerender() { if (view === 'builds' && state) renderMatrix(); if (app.sel) renderDetail(); }

export async function runTests(specs, target) {
  const keys = specs.map(s => 'build:' + cellKey(s)), btn = target ? 'test-target' : 'test';
  for (const k of keys) pend.set(k, {kind: 'build', btn, ids: null});
  rerender();
  try {
    const r = await api('/api/test', {builds: specs, ...(target ? {target} : {})});
    keys.forEach((k, i) => r.ids[i] ? pend.set(k, {kind: 'build', btn, ids: [r.ids[i]]}) : pend.delete(k));
    toast(`Queued: test run ${r.ids.join(', ')}${target ? ' of ' + target : ''}`);
  } catch (e) { keys.forEach(k => pend.delete(k)); toastError(e); }
  await refresh(); if (app.sel) { app.shownBuild = null; await loadCell(); }
  settle(); rerender();
}

// queue jobs: an update (what is needed), or one stage (configure, compile, install, clean)
async function build(specs, btn = 'update') { return queueJobs(specs, btn, '/api/build', {deps: true}, 'update'); }
export async function stage(specs, name, target, install) {
  return target ? queueJobs(specs, 'compile-target', '/api/stage', {stage: name, target}, `build of ${target}`)
    : queueJobs(specs, name, '/api/stage', {stage: name, ...(install ? {install: true} : {})}, KIND[name] + (install ? ' (with the install prefix)' : ''));
}
// Clean: what goes (the build directory; the install prefix only if ticked), as a dialog: null (cancelled) or {install}
function askClean(s) {
  const name = `${cT(s.code)}@${tT(s.machine)}${s.variant !== 'default' ? ':' + s.variant : ''}`;
  const pre = (((app.cellData || {}).preview || {}).explain || {}).placeholders, prefix = pre && pre.prefix ? pre.prefix.value : '';
  return new Promise(res => {
    const d = openDialog(`<form method="dialog"><h4>Clean ${esc(name)}</h4>
      <p>Removes its build directory (and untracked files in shipyard's checkout) on ${esc(tT(s.machine))}: the next Update configures and builds from scratch.</p>
      <label class="askopt"><input type="checkbox" data-inst> <span>Also the install directory${prefix ? ` <code>${esc(prefix)}</code>` : ' (the install prefix)'}
        <span class="meta">What an earlier install left there stays otherwise, and a configure may find it again instead of building it
        (<code>find_package</code> searches the install prefix: e.g. a dependency FetchContent would build). Codes built against this one
        do not find it there until it is installed again.</span></span></label>
      <div class="row" style="justify-content:flex-end;margin-top:14px"><button value="no">Cancel</button><button value="ok" class="primary danger">Clean</button></div></form>`);
    d.addEventListener('close', () => { res(d.returnValue === 'ok' ? {install: d.querySelector('[data-inst]').checked} : null); });
  });
}
async function queueJobs(specs, btn, url, extra, label) {
  const keys = specs.map(s => 'build:' + cellKey(s));
  for (const k of keys) pend.set(k, {kind: 'build', btn, ids: null});
  rerender();
  try {
    const r = await api(url, {builds: specs, ...extra});
    keys.forEach((k, i) => r.ids[i] ? pend.set(k, {kind: 'build', btn, ids: [r.ids[i]]}) : pend.delete(k));  // (ids: one per spec)
    toast(`Queued: ${label} ${r.ids.filter(x => x).join(', ') || '(nothing to do)'}`);
  } catch (e) { keys.forEach(k => pend.delete(k)); toastError(e); }
  await refresh(); if (app.sel) { app.shownBuild = null; await loadCell(); }
  settle(); rerender();
}

// Check remotes: a request per code (a few at once), each code's badges "checking…" until its answer is in, then
// what it says (the page refreshed as they come)
export let remChecking = new Set(), remCheckTotal = 0;
let remRefreshing = null, remRefreshAgain = false;
async function remRefresh() {  // (one refresh at a time: one more after it if asked meanwhile; whole: what is said at the end is in the matrix, also once elsewhere)
  if (remRefreshing) { remRefreshAgain = true; return remRefreshing; }
  remRefreshing = (async () => { do { remRefreshAgain = false; await refresh(false, true); } while (remRefreshAgain); })();
  try { await remRefreshing; } finally { remRefreshing = null; }
}
let cellFrom = null;  // (where the page was scrolled to as a cell was opened: a phone's, back there once closed)
// The cell detail closed (✕, Escape): the focus back on its cell, or its row in Recent (false: not shown)
export function closeCell() {
  const at = app.sel ? cellHash(app.sel) : '';
  app.sel = null; app.cellData = null; app.buildWait = null; syncRoute(); renderDetail(); renderMatrix();
  const back = focusBack('detail', `#matrix a.cl[href="${CSS.escape(at)}"]`);
  if (!cellLeft() && back && isPhone()) reveal(document.activeElement);
  return back;
}
export function cellKept() { cellFrom = window.scrollY; }  // (one opened from the matrix by a link: as openFrom)
// (a phone, where a cell's detail has the screen: the page as it was scrolled when it was opened; false: opened from elsewhere)
export function cellLeft() {
  const y = cellFrom;
  cellFrom = null;
  if (y === null || !isPhone()) return false;
  window.scrollTo(0, y);
  return true;
}
// A cell opened by a click: of the matrix, of Recent (id: that build), of a phone's sheet; the focus to its heading, and back to
// opener (sel: that as drawn anew) once it is closed
export function openFrom(c, {id = null, opener, sel, keep = true}) {
  if (keep) cellKept();
  const opened = openCell(c, id);
  focusIn($('#detail'), {opener, sel});  // (in sight once loaded: applyReveal)
  if (isPhone()) window.scrollTo(0, 0);  // (it has the screen: from its top)
  return opened;
}
export function wireActions() {
  document.addEventListener('click', async ev => {
    const t = ev.target;
    const many = t.closest('[data-build-many]');
    if (many) { ev.stopPropagation(); return build(JSON.parse(many.dataset.buildMany), 'cell'); }
    const ex = t.closest('td[data-expand]');
    if (ex) {
      const ks = ex.dataset.expand.split('|'), had = document.activeElement === ex;
      for (const k of ks) delete mv.collapsed[k];
      saveMv(); renderMatrix();
      if (had) $(`#matrix [data-toggle="${CSS.escape(ks[0])}"]`)?.focus({preventScroll: true});  // (by keyboard: the cell is gone, what closes it again)
      return;
    }
    if (t.closest('[data-build]')) {
      const td = t.closest('[data-code]');
      ev.stopPropagation();
      return build([{code: td.dataset.code, machine: td.dataset.machine, variant: td.dataset.variant}], 'cell');
    }
    const cell = t.closest('td.cell[data-code], .recent tr[data-id]');
    if (cell) {
      const lk = cell.querySelector('a.cl'), sel = linkSel(lk);
      if (t.closest('a.cl')) { if (!plainClick(ev)) return; ev.preventDefault(); }  // (in another tab: the browser's)
      return openFrom({code: cell.dataset.code, machine: cell.dataset.machine, variant: cell.dataset.variant},
        {id: cell.dataset.id ? +cell.dataset.id : null, opener: lk, sel, keep: !app.sel || !!cell.closest('#matrix')});
    }
    const hb = t.closest('.hist [data-b]');
    if (hb) {  // (another build: #/build/ID, or the cell's own for the one it opens on)
      if (!plainClick(ev)) return;  // (in another tab: the browser's)
      ev.preventDefault();
      if (+hb.dataset.b === app.shownBuild) return;  // (shown already: no new entry)
      app.shownBuild = +hb.dataset.b; resetLog(); app.tab = 'log'; renderDetail();
      return syncRoute({push: true});
    }
    const tb = t.closest('[data-tab]');
    if (tb && tb.dataset.tab) { app.tab = tb.dataset.tab; renderDetail(); return syncRoute(); }
    const la = t.closest('[data-logat]');
    if (la) { showLogLine(la.dataset.part, +la.dataset.logat); return syncRoute(); }
    const pn = t.closest('[data-pane]');
    if (pn) { app.logPane = pn.dataset.pane === logPhase && app.cellData && app.cellData.builds.some(x => x.id === app.shownBuild && ACTIVE.includes(x.state)) ? null : pn.dataset.pane; return renderDetail(); }
    const rc = t.closest('[data-rcheck], [data-rfetch]');
    if (rc && app.sel) {
      const s0 = {...app.sel}, key = 'remote:' + s0.code + ':' + s0.variant, fetch_ = rc.hasAttribute('data-rfetch');
      if (pend.has(key)) return;
      pend.set(key, {kind: 'call'}); renderDetail();
      try {
        if (fetch_) { await api('/api/remote/fetch', {code: s0.code, variant: s0.variant}); toast(`Fetched ${cT(s0.code)}`); }
        else {
          remChecking.add(s0.code); renderDetail(); renderMatrix();
          try { const r = await api('/api/remotes/check', {codes: [s0.code]}); const bad = r.results.filter(x => x.error); if (bad.length) toast(buildMsgT(bad[0].error), 8000); }
          finally { remChecking.delete(s0.code); }
        }
      } catch (e) { toastError(e); }
      pend.delete(key); await refresh(); await loadCell();
      return;
    }
    const act = t.closest('[data-do]');
    if (act && !app.sel && app.buildWait !== null && act.dataset.do === 'close') return closeCell();  // (a phone's ‹ Builds: a build whose cell is being looked up)
    if (act && app.sel) {
      const what = act.dataset.do;
      if (what === 'reload') { app.cellData = null; renderDetail(); return loadCell(); }  // (Try again: a failed load)
      if (what === 'close' || what === 'unread') { if (what === 'unread') markUnread(app.sel); return closeCell(); }
      if (what === 'update') return build([app.sel], what);
      if (what === 'test') return runTests([app.sel]);
      if (what === 'clean') { const s0 = {...app.sel}, a = await askClean(s0); return a ? stage([s0], 'clean', undefined, a.install) : undefined; }
      if (['configure', 'compile', 'install', 'clean'].includes(what)) return stage([app.sel], what);
      if (what === 'compile-target') return stage([app.sel], 'compile', (targetText[cellKey(app.sel)] || '').trim());
      if (what === 'list-names') {
        const key = 'list:' + cellKey(app.sel), s = app.sel;
        pend.set(key, {}); renderDetail();
        try { const r = await api('/api/list', s); toast(`Listed: ${(r.targets || []).length} targets, ${(r.tests || []).length} tests${r.error ? ' — ' + buildMsgT(r.error) : ''}`, r.error ? 8000 : 3000); }
        catch (e) { toastError(e); }
        pend.delete(key); return loadCell();
      }
      if (what === 'test-target') return runTests([app.sel], (testText[cellKey(app.sel)] || '').trim());
      if (what === 'cancel') {
        const ids = app.cellData.builds.filter(x => ACTIVE.includes(x.state)).map(x => x.id), key = 'cancel:' + cellKey(app.sel);
        pend.set(key, {kind: 'cancel', ids}); renderDetail();
        for (const id of ids) {
          try { await api(`/api/build/${id}/cancel`, {}); } catch (e) { toastError(e); }
        }
        await refresh(); await loadCell();
        return;
      }
      if (what === 'check') {
        const key = 'check:' + cellKey(app.sel);
        pend.set(key, {kind: 'call'}); renderDetail();
        try {
          const r = await api('/api/check', app.sel);
          toast((r.missing.length ? `Not set there: ${r.missing.join(', ')}. ` : r.requires_env.length ? 'The required variables are set. ' : '')
            + (r.build === null ? 'Never built: nothing to compare with' : r.diff.length ? `The environment changed since build ${r.build}` : `The environment is as for build ${r.build}`), 6000);
          pend.delete(key); app.tab = 'fp'; syncRoute(); await loadCell(); renderDetail();
        } catch (e) { pend.delete(key); toastError(e); renderDetail(); }
        return;
      }
    }
    const cn = t.closest('.conn');
    if (cn) { app.popFor = app.popFor === cn.dataset.m ? null : cn.dataset.m; return app.popFor ? renderPop() : ($('#pop').innerHTML = ''); }
    if (t.closest('[data-close]')) { app.popFor = null; $('#pop').innerHTML = ''; return; }
    const ca = t.closest('#pop [data-act]');
    if (ca) {
      if (ca.classList.contains('busy')) return;
      pulse(ca, true);
      try { const r = await api(`/api/machine/${encodeURIComponent(app.popFor)}/${ca.dataset.act}`, {}); toast(r.output, 6000); }
      catch (e) { toastError(e); }
      pulse(ca, false);
      return refresh();
    }
  });

  $('#check-remotes').onclick = async () => {
    const b = $('#check-remotes');
    if (b.classList.contains('busy')) return;
    const codes = [...new Set((state.rows || []).filter(x => x.remote && ['branch', 'tag'].includes(x.remote.kind)).map(x => x.code))];
    if (!codes.length) return toast('No code builds from a branch or tag of a remote', 5000);
    pulse(b, true);
    remChecking = new Set(codes); remCheckTotal = codes.length;
    renderMatrix(); if (app.sel && app.cellData) renderDetail();
    const results = [], queue = [...codes];
    const worker = async () => {
      for (let c; (c = queue.shift());) {
        try { results.push(...(await api('/api/remotes/check', {codes: [c]})).results); }
        catch (e) { results.push({codes: [c], error: e.message}); }
        remChecking.delete(c);
        await remRefresh();
      }
    };
    await Promise.all(Array.from({length: Math.min(6, codes.length)}, worker));
    remChecking.clear(); remCheckTotal = 0;
    await remRefresh();
    const bad = results.filter(x => x.error), now = new Set((state.rows || []).filter(x => x.remote && (x.remote.behind || x.remote.moved)).map(x => x.code));
    toast(bad.length ? `${bad.length} of ${results.length} remote(s) could not be checked: ${bad[0].codes.map(cT).join(', ')}: ${buildMsgT(bad[0].error)}`
      : now.size ? `New commits on the remote of ${[...now].map(cT).join(', ')}` : `${codes.length} code(s) checked: nothing new`, bad.length ? 10000 : 5000);
    if (app.sel) await loadCell();
    pulse(b, false);
  };

  $('#build-stale').onclick = async () => {
    const b = $('#build-stale');
    if (b.classList.contains('busy')) return;
    pulse(b, true);
    try { await build(app.staleShown, 'stale'); }  // (as counted on it: the stale cells shown)
    finally { b.classList.remove('busy'); renderMatrix(); }
  };
}
