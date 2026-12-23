// A data point's tab (../../docs/plan/40-data-points.md §5): opened by a double click on a square or a cell of Data points;
// several at once after the fixed tabs, each closed by its ✕ (a middle click, Escape in it); those open in the URL (?popen=),
// the one shown in its path, the attempt shown in it too (?att=). Its repeats, each with its attempts (the one that counts
// first, then the newest); the attempt clicked: its view below them (points/attempt.js)
import {app} from '../app.js';
import {inEditor, shortcut, tabBack, typing} from '../lib/keys.js';
import {mT, tT} from '../lib/names.js';
import {isPhone} from '../lib/phone.js';
import {reveal} from '../lib/reveal.js';
import {apiKept, cls, esc, q, tagOf, valText} from '../lib/util.js';
import {toastError} from '../lib/toast.js';
import {syncRoute, view} from '../nav.js';
import {showRunTab} from '../runs/events.js';
import {leaveTab} from '../runs/runtabs.js';
import {machineOf, targetShort} from '../runs/glance.js';
import {tabsAfter} from '../runs/tabfacts.js';
import {renderRun} from '../runs/view.js';
import {attClick, attTag, attemptHtml, loadAttempt} from './attempt.js';
import {ptFetch} from './cmdbar.js';
import {loadPoints, pointsNow} from './grid.js';
import {pBadge, pointState, slotName, stateChips} from './facts.js';
import {openTimes} from './times.js';
export const ptTabKey = (t, slug) => `${t}/${slug}`;
const keyParts = k => { const i = (k || '').lastIndexOf('/'); return {target: k.slice(0, i), slug: k.slice(i + 1)}; };
const ptOf = k => { if (!app.ptTabs.has(k)) app.ptTabs.set(k, {att: null}); return app.ptTabs.get(k); };
function setPtOpen(ks) { app.ptOpen = ks; if (app.runSel) app.ptOpenOf.set(app.runSel, ks); }
// what the URL says of them: the one shown, its attempt, those open
export const ptRoute = () => ({point: app.runTab === 'point' ? app.ptPick : null, att: app.runTab === 'point' && app.ptPick ? ptOf(app.ptPick).att : null, popen: app.ptOpen});
export const ptTabTag = () => app.runTab === 'point' && app.ptPick ? [tagOf(ptOf(app.ptPick).data), attTag(ptOf(app.ptPick).att)] : null;

// The data point shown, as it is now, and its attempt shown (each poll; now: after an action)
export async function loadPoint(now = false, k = app.ptPick) {
  if (!k || !app.runSel) return;
  const S = ptOf(k), {target, slug} = keyParts(k), name = app.runSel;
  try {
    const r = await apiKept(`/api/study/${encodeURIComponent(name)}/point?${q({target, slug})}`, {now});
    if (app.runSel === name && r.data) { S.data = r.data; S.failed = null; }
  } catch (e) { if (app.runSel === name) S.failed = e; }
  if (S.att) await loadAttempt(S.att, now);
}
// What a route says of them (nav.js, after routeTabs): those open (exact: as the URL says, none closed since opened again), the
// one shown (closed since: Data points)
export function routePoints(r, {exact = false, switched = false} = {}) {
  if (switched) app.ptTabs = new Map();
  const cur = switched ? app.ptOpenOf.get(r.study) || [] : app.ptOpen;
  const open = tabsAfter(cur, {open: r.popen, run: r.tab === 'point' ? r.point : null}, {exact, closed: app.ptClosed});
  setPtOpen(open);
  if (!exact) for (const k of open) app.ptClosed.delete(k);
  if (r.tab === 'point' && open.includes(r.point)) { app.ptPick = r.point; ptOf(r.point).att = r.att; }
  else { app.ptPick = null; if (r.tab === 'point') app.runTab = 'points'; }
}
// The attempt the user chose: on a phone, where it is below the repeats' cards, brought into sight (false: not drawn yet)
function attInSight(on) {
  const e = on && isPhone() && document.querySelector('#ptatt');
  if (e) reveal(e, {block: 'start'});
  return !!e;
}
// A data point's tab shown, opened after the others if it is not (a new entry of the history then); att: the attempt shown in it
export async function showPoint(k, {att} = {}) {
  const fresh = !app.ptOpen.includes(k), same = app.runTab === 'point' && app.ptPick === k;
  if (!same) leaveTab();
  if (fresh) setPtOpen([...app.ptOpen, k]);
  app.ptClosed.delete(k);
  app.runTab = 'point'; app.ptPick = k; app.runMore = false;
  if (att !== undefined) ptOf(k).att = att;
  syncRoute({push: fresh});
  renderRun();
  if (!same) window.scrollTo(0, ptOf(k).scroll ?? 0);
  const seen = attInSight(att);
  await loadPoint(true, k);
  renderRun();
  if (!seen && app.ptPick === k) attInSight(att);
}
// Tabs closed (the one shown: the tab on its left shown, else Data points); Back does not open them again
async function closePoints(ks) {
  const shown = app.runTab === 'point' && ks.includes(app.ptPick), i = app.ptOpen.indexOf(app.ptPick);
  for (const k of ks) app.ptClosed.add(k);
  setPtOpen(app.ptOpen.filter(k => !ks.includes(k)));
  if (!shown) { syncRoute(); renderRun(); return; }
  const to = app.ptOpen[Math.max(0, i - 1)];
  app.ptPick = null;
  if (to) await showPoint(to); else await showRunTab('points');
  tabBack('rtab', true);
}

// the strip's tabs of those open: [key, label, title, class] (runs/runtabs.js); a dot of the state that most needs looking at
export function pointTabItems() {
  const P = pointsNow(), short = targetShort(P ? P.targets : app.ptOpen.map(k => keyParts(k).target));
  return app.ptOpen.map(k => {
    const {target, slug} = keyParts(k), D = ptOf(k).data, st = D && pointState(D.counts), where = [mT(machineOf(target)), short[target]].filter(Boolean).join(' ');
    return [`pt:${k}`, `<span class="rdot ${st ? cls(st) : ''}" aria-hidden="true"></span><span class="rtl">${esc(where)} · ${esc(slug.replace(/_/g, ' · '))}</span>`,
      `the data point ${slug} on ${target}${st ? ` (${st})` : ''}`, 'runtab pttab'];
  });
}
// The tab's body: what the data point is, its repeats (a row each: its state and why, its attempts), the attempt shown
export function pointTabHtml() {
  const k = app.ptPick, S = k && ptOf(k), D = S && S.data;
  if (!D) return S && S.failed ? `<div class="banner err" id="pt-head" tabindex="-1">${esc(S.failed.message)}</div>` : `<p class="meta pulse">loading ${esc(keyParts(k || '/').slug)}…</p>`;
  const warmup = D.slots.filter(x => x.warm).length;
  const vals = Object.entries(D.values).map(([n, v]) => `<span class="mono">${esc(n)}=${esc(valText(v))}</span>`).join(' · ');
  const rows = D.slots.map(x => `<tr class="${x.warm ? 'warm' : ''}"><td class="mono" title="${x.warm ? 'a warm-up: runs before the other repeats' : 'a repeat'}">${slotName(x, warmup)}</td><td>${stateCell(x)}</td>
    <td class="meta">${esc(x.why || '')}</td><td class="atts">${x.attempts.map(a => attBtn(a, S.att)).join('') || '<span class="meta">no attempt yet</span>'}</td></tr>`).join('');
  return `<div class="ptdetail"><div class="row pthead"><b id="pt-head" tabindex="-1">Data point ${esc(D.slug)}</b><span class="meta">on ${esc(tT(D.target))}</span>${stateChips(D.counts)}<button type="button" class="small" data-pttimes style="margin-left:auto" title="What it took on each machine and environment it ran on (or every data point of its step): to choose its step's time limit by">Times…</button></div>
    <p class="meta">${vals}${D.never ? ` · <b>never run</b>: ${esc(D.never)}` : ''}</p>${D.problem ? `<div class="banner warn">${esc(D.problem)}</div>` : ''}
    <table class="ptreps" data-cards="line"><tr><th>repeat</th><th data-l="">state</th><th>why</th><th data-l="attempts">attempts (the one that counts first, then the newest)</th></tr>${rows}</table>
    <div id="ptatt">${S.att ? attemptHtml(S.att, warmup) : '<p class="meta">An attempt: its history, errors, output and files.</p>'}</div></div>`;
}
// a repeat's state; files missing: a click, Fetch's dialog of the attempt that counts (what it misses, whether it is on the machine)
const stateCell = x => x.state === 'files missing' && x.attempt
  ? `<button type="button" class="badge s-stale missb" data-ptfetch="${x.attempt}" title="${esc(`files missing: an output of its step is not here (#${x.attempt})\n(a click: what it misses, whether it is on the machine, and Fetch)`)}">files missing</button>`
  : pBadge(x.state);
const attBtn = (a, on) => `<button type="button" class="small attbtn${a.id === on ? ' on' : ''}" data-ptatt="${a.id}" aria-pressed="${a.id === on}" title="${esc(attTip(a))}"><span class="rdot ${cls(a.state)}" aria-hidden="true"></span>#${a.id} ${esc(a.state)}${a.counts ? ' ✓' : ''}</button>`;
const attTip = a => [`#${a.id} ${a.state}${a.exit ? ` (${a.exit})` : ''}${a.counts ? ': it counts' : ''}`, a.collect ? `Run #${a.collect}${a.job ? `, job ${a.job}` : ''}, step ${a.step}` : '',
  ...a.why, a.aside || '', a.error || ''].filter(Boolean).join('\n');

// after a command of an attempt: the tab, its attempt and Data points as they are now
async function reloadShown() { await Promise.all([loadPoint(true), loadPoints(true)]); renderRun(); }
export function wirePointTabs() {
  const v = document.querySelector('#run-view');
  v.addEventListener('click', async ev => {
    const c = ev.target.closest('[data-ptclose]');
    if (c) { ev.preventDefault(); return closePoints([c.dataset.ptclose]); }
    if (view !== 'run' || app.runTab !== 'point' || !app.ptPick) return;
    if (ev.target.closest('[data-pttimes]')) {
      const D = ptOf(app.ptPick).data;
      if (D) openTimes({study: D.name, step: D.step, key: D.key, slug: D.slug, target: D.target});
      return;
    }
    const f = ev.target.closest('[data-ptfetch]');
    if (f) {  // (once at a time: until its dialog closed)
      if (f.dataset.busy) return;
      f.dataset.busy = '1';
      try { await ptFetch(app.runSel, {attempts: [+f.dataset.ptfetch]}); } catch (e) { toastError(e); } finally { delete f.dataset.busy; }
      return reloadShown();
    }
    const b = ev.target.closest('[data-ptatt]');
    if (b) {
      const S = ptOf(app.ptPick), id = +b.dataset.ptatt;
      S.att = S.att === id ? null : id;
      syncRoute({push: false}); renderRun(); attInSight(S.att);
      if (S.att) { await loadAttempt(id, true); renderRun(); }
      return;
    }
    await attClick(ev, reloadShown);
  });
  v.addEventListener('keydown', ev => {  // (a row of Files: Enter opens it)
    if (ev.key === 'Enter' && ev.target.matches('tr[data-attdir], tr[data-attopen]')) { ev.preventDefault(); ev.target.click(); }
  });
  v.addEventListener('mousedown', ev => { if (ev.button === 1 && ev.target.closest('[data-rtab^="pt:"]')) ev.preventDefault(); });
  v.addEventListener('auxclick', ev => {  // (a middle click on its tab: closed)
    const t = ev.button === 1 && ev.target.closest('[data-rtab^="pt:"]');
    if (t) { ev.preventDefault(); closePoints([t.dataset.rtab.slice(3)]); }
  });
  // (Escape in its body: closed; in a field there, the field left first; not in the head and its tabs)
  shortcut('Escape', () => view === 'run' && app.runTab === 'point' && !!app.ptPick && !inEditor() && !(document.activeElement && document.activeElement.closest('.svhead, dialog')),
    () => { if (typing()) document.activeElement.blur(); else closePoints([app.ptPick]); });
}
