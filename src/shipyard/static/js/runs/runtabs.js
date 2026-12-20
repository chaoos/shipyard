// A study's run tabs: a run opened is a tab of its own after the fixed ones, several at once, each closed by its ✕ (Delete on
// it, a middle click, Escape in it); those open in the URL (?open=), each with its own output tab, files, errors and scroll,
// kept while the page lives (app.runTabs: also once closed, as it was when opened again); only the one shown asks for its
// output. What fits in the strip's line, the rest in 'N more ▾' (runs/tabfacts.js)
import {app} from '../app.js';
import {inEditor, linkSel, shortcut, tabBack, tabsHtml, typing} from '../lib/keys.js';
import {isFailed} from '../lib/load.js';
import {mT, shownVal, tT} from '../lib/names.js';
import {formatRoute} from '../lib/route.js';
import {$, api, closeBtn, cls, esc, valText} from '../lib/util.js';
import {syncRoute, view} from '../nav.js';
import {pointTabItems} from '../points/ptab.js';
import {showErrors} from './errors.js';
import {showRunTab} from './events.js';
import {MIXED, mixedSteps, runStateLabel, trueState} from './facts.js';
import {machineOf, targetShort} from './glance.js';
import {planOld} from './parts.js';
import {fitTabs, runTabLabel, tabsAfter, varyingNames} from './tabfacts.js';
import {brLoadFile, brOf, brState, loadRunLog, renderRun, runById} from './view.js';
// what each run tab has of its own (the app's fields of the run shown), as they are when none is shown
const OWN = {runLog: null, runLogTab: null, runLogWait: null, runLogErr: null, runBr: null, runErrShow: false, runErrs: null};
const KEEP_LOGS = 5;  // (the output of more run tabs not shown: dropped, the oldest left first, asked for again on return)
let left = 0;  // (one more each time a run tab is left)
const stateOf = id => { if (!app.runTabs.has(id)) app.runTabs.set(id, {}); return app.runTabs.get(id); };
function setOpen(ids) { app.runOpen = ids; if (app.runSel) app.runOpenOf.set(app.runSel, ids); }

// The tab shown left: a run's state put aside with where it was scrolled to; of Runs that (there again on coming back)
export function leaveTab() {
  if (app.runTab === 'point' && app.ptTabs.has(app.ptPick)) { app.ptTabs.get(app.ptPick).scroll = window.scrollY; return; }  // (a data point's tab: its own)
  if (app.runTab !== 'run' || app.runPick == null) { app.tabScroll[app.runTab] = window.scrollY; return; }
  const S = stateOf(app.runPick);
  for (const [k, v] of Object.entries(OWN)) { S[k] = app[k]; app[k] = v; }
  S.scroll = window.scrollY; S.left = ++left; app.runPick = null;
  for (const T of [...app.runTabs.values()].filter(T => T.runLog).sort((a, b) => b.left - a.left).slice(KEEP_LOGS)) {
    T.runLog = null; T.runLogErr = null;
    if (T.runBr) T.runBr.files = {};
  }
}
// a run tab shown: as it was left
function enterRun(id) {
  const S = stateOf(id);
  for (const [k, v] of Object.entries(OWN)) app[k] = S[k] ?? v;
  app.runPick = id; app.runTab = 'run';
  return S;
}
// (a run tab left before: its output as it is now; a file of it opened, its text dropped meanwhile: asked for again)
async function runAnew() {
  await loadRunLog();
  const k = app.runLogTab;
  if (brOf(k) && app.runBr && app.runBr.tabs.includes(k) && !app.runBr.files[k]) await brLoadFile(k);
}

// What a route says of the run tabs (nav.js; exact and what stays open: tabsAfter): those open, the one shown, or the tab it
// names (its run closed since: Runs). switched: of another study than before (its run tabs as they were left)
export function routeTabs(r, {exact = false, switched = false} = {}) {
  const from = {tab: app.runTab === 'run' ? null : app.runTab, run: app.runPick, sel: linkSel(document.activeElement)};
  const cur = switched ? app.runOpenOf.get(r.study) || [] : app.runOpen, open = tabsAfter(cur, r, {exact, closed: app.runClosed});
  const run = r.tab === 'run' && open.includes(r.run) ? r.run : null, fresh = run != null && !cur.includes(run);
  if (!(run != null && run === app.runPick)) leaveTab();
  setOpen(open);
  if (!exact) for (const id of open) app.runClosed.delete(id);  // (opened again by a link: Back to it there again)
  if (run == null) { app.runTab = r.tab === 'run' ? 'runs' : r.tab; return; }
  if (run === app.runPick) return;
  const S = enterRun(run);
  if (fresh && !exact) S.from = from;
  if (fresh && !exact || S.scroll == null) app.runReveal = true;  // (opened by a link, or first shown: in sight; else as it was left)
  else requestAnimationFrame(() => window.scrollTo(0, S.scroll));
}
// A run's tab shown, opened (after the others) if it is not: a new entry of the history then (Back closes it again). from:
// where it was opened from ({tab or run, sel: what was clicked}), there again once it is closed; errs: its errors shown or not
export async function showRun(id, {from = null, errs = null} = {}) {
  const fresh = !app.runOpen.includes(id), same = app.runTab === 'run' && app.runPick === id;
  if (!same) leaveTab();
  if (fresh) setOpen([...app.runOpen, id]);
  app.runClosed.delete(id);
  const S = same ? stateOf(id) : enterRun(id);
  if (from) S.from = from;
  if (errs !== null) showErrors(id, errs);
  app.runReveal = !!from && (fresh || S.scroll == null);  // (from a click: in sight, its heading focused; else as it was left)
  app.runMore = false;
  syncRoute({push: fresh});
  renderRun();
  if (!app.runReveal && !same) window.scrollTo(0, S.scroll ?? 0);
  await runAnew();
  renderRun();
}
// Run tabs opened by the bar's Open in tabs (ids), after the others, none of them shown (a new entry of the history, as one
// opened: Back closes them again); how many were not open
export function openRuns(ids) {
  const add = ids.filter(id => !app.runOpen.includes(id));
  setOpen([...app.runOpen, ...add]);
  for (const id of ids) app.runClosed.delete(id);
  syncRoute({push: add.length > 0}); renderRun();
  return add.length;
}
// Run tabs closed (ids; the one shown last: where it was opened from shown again, the focus on what opened it, else the run tab
// on its left, else Runs), their states kept for when they are opened again; the history's entry replaced, Back never
// reopens them
export async function closeRuns(ids) {
  const shown = app.runTab === 'run' && ids.includes(app.runPick) ? app.runPick : null, i = app.runOpen.indexOf(shown);
  const was = shown == null ? null : stateOf(shown).from, had = document.activeElement && document.activeElement.closest('#run-view .svhead');
  if (shown != null) leaveTab();
  for (const id of ids) if (app.runOpen.includes(id)) app.runClosed.add(id);
  setOpen(app.runOpen.filter(id => !ids.includes(id)));
  app.runMore = false;
  if (shown == null) { syncRoute(); renderRun(); if (had) tabBack('rtab', true); return; }
  const back = was && (was.run == null ? was.tab : app.runOpen.includes(was.run) ? was.run : null);
  const to = back ?? (app.runOpen.length ? app.runOpen[Math.max(0, i - 1)] : 'runs');
  if (typeof to === 'number') await showRun(to); else await showRunTab(to);
  const at = back != null && was.sel && $(was.sel), el = at && (at.querySelector('a.rclink') || at);
  if (el && el.checkVisibility()) { if (el.tabIndex < 0 && !el.hasAttribute('tabindex')) el.tabIndex = -1; el.focus({preventScroll: true}); }
  else if (had) tabBack('rtab', true);
}
const closeRun = (id = app.runPick) => closeRuns([id]);

// --- the strip: the fixed tabs (items: tabsHtml's), a divider, a tab per run open (its state's dot, '#435 a100 · nodes 1',
// its ✕), 'N more ▾' with the menu of those that do not fit
export function studyTabsHtml(items, d) {
  const open = app.runOpen, last = open[open.length - 1], cur = app.runTab === 'run' ? `run:${app.runPick}` : app.runTab === 'point' ? `pt:${app.ptPick}` : app.runTab;
  const ctx = runCtx(d), runs = open.map(id => runTabItem(id, d, ctx)), pts = pointTabItems();  // (a study of data points: its data points' tabs)
  const more = `<button type="button" class="tmore" data-rtmore aria-haspopup="true" aria-expanded="${!!app.runMore}" aria-controls="rt-menu" title="The run tabs that do not fit, the latest first; Close others, Close all runs" hidden>more ▾</button>`;
  const extra = k => k === 'settings' && (open.length || pts.length) ? '<span class="tsep" role="presentation"></span>'
    : k.startsWith('pt:') ? closeBtn(`data-ptclose="${esc(k.slice(3))}"`, `Close ${k.slice(3)}`, 'brx', 'Close (Escape in it; a middle click)')
    : k.startsWith('run:') ? closeBtn(`data-rtclose="${k.slice(4)}"`, `Close run ${k.slice(4)}`, 'brx', 'Close (Delete on it; Escape in it)') + (k === `run:${last}` ? more : '') : '';
  return tabsHtml([...items, ...pts, ...runs], cur, 'rtab', {label: 'The study', extra}) + (open.length ? `<div class="rtmenu" id="rt-menu"${app.runMore ? '' : ' hidden'}>
    ${[...runs].reverse().map(([k, html, title, c]) => `<div class="rtmi" data-rtmi="${k.slice(4)}"><button type="button" class="${c}${k === cur ? ' on' : ''}" data-rtab="${k}" title="${esc(title)}">${html}</button>${closeBtn(`data-rtclose="${k.slice(4)}"`, `Close run ${k.slice(4)}`, 'brx', 'Close')}</div>`).join('')}
    <div class="rtmacts"><button type="button" class="small" data-rtothers title="Close every run tab but the one shown">Close others</button><button type="button" class="small" data-rtall>Close all runs</button></div></div>` : '');
}
// (what every run tab's label takes of the study: its targets' short names, the values that vary)
const runCtx = d => d && !isFailed(d) ? {short: targetShort([...new Set([...d.runs, ...d.gone || []].map(r => r.target))]), names: varyingNames(d.axes, d.one_run)} : null;
// a run tab: [key, label, title, class]; one whose run is not in the study's plan (now, not the last known): deleted (it was
// there before), else none of the study's
function runTabItem(id, d, ctx) {
  const k = `run:${id}`, r = ctx && runById(d, id), S = stateOf(id);
  if (r) {
    const x = r.run, vals = ctx.names.filter(n => r.values && r.values[n] !== undefined).map(n => [n, valText(shownVal(n, r.values[n]))]);
    S.seen = {target: r.target, slug: r.slug};
    return [k, `<span class="rdot ${mixedSteps(x) ? 'mixed' : cls(x.state)}" aria-hidden="true"></span><span class="rtl">${esc(runTabLabel(id, ctx.short[r.target], vals))}</span>`,
      `run ${id} · ${r.target} · ${r.slug} · ${mixedSteps(x) ? `${MIXED} (${trueState(x)})` : runStateLabel(x.state)}`, 'runtab'];
  }
  if (!ctx || planOld()) return [k, `<span class="rdot" aria-hidden="true"></span><span class="rtl">#${id}</span>`, `run ${id}`, 'runtab'];  // (not known yet)
  return S.seen ? [k, `<span class="rdot s-gone" aria-hidden="true"></span><span class="rtl">#${id} deleted</span>`, `run ${id} is not there any more: deleted (${tT(S.seen.target)} · ${S.seen.slug})`, 'runtab gone']
    : [k, `<span class="rdot s-gone" aria-hidden="true"></span><span class="rtl">no run ${id} here</span>`, `no run ${id} in this study`, 'runtab gone'];
}
// The body of a run tab whose run the study does not have: deleted (it was there), of another study (asked for: a link
// there), or none
export function missingRunHtml(id) {
  const S = stateOf(id), here = s => `<div id="run-detail" style="margin-top:12px"><p class="meta"><b id="run-head" tabindex="-1">${s}</b></p></div>`;
  if (S.seen) return here(`Run ${id} is not there any more: deleted (it was ${esc(tT(S.seen.target))} · <span class="mono">${esc(S.seen.slug)}</span>).`);
  if (S.look === undefined) {  // (whose it is: asked once)
    S.look = null;
    api(`/api/run/${id}`).then(x => { S.look = x; }, () => { S.look = false; }).then(() => { if (view === 'run' && app.runOpen.includes(id)) renderRun(); });
  }
  const x = S.look;
  if (x && x.study !== app.runSel) return here(`Run ${id} is of study ${esc(x.study)} · <a href="${esc(formatRoute({view: 'runs', study: x.study, run: id}))}">open it there</a>`);
  return here(x === null ? `Run ${id}: looking for it…` : `No run ${id} here.`);
}
// the environment of a target by its short name, after its machine: 'jureca a100'
export const whereShort = (d, t) => [mT(machineOf(t)), (runCtx(d) || {short: {}}).short[t]].filter(Boolean).join(' ');

// (after the head is drawn, and when the window's width changes) the run tabs that fit in the strip's line; the others in the
// menu 'N more ▾', the one shown always in the line
export function fitRunTabs() {
  const strip = $('#run-view .svhead [role="tablist"]'), more = strip && strip.querySelector('[data-rtmore]');
  if (!more) return;
  const tabs = [...strip.querySelectorAll('.runtab')], pair = t => [t, t.nextElementSibling];
  for (const t of tabs) for (const e of pair(t)) e.hidden = false;
  more.hidden = false; strip.classList.remove('rtline');
  const w = e => e.getBoundingClientRect().width, gap = parseFloat(getComputedStyle(strip).columnGap) || 0;
  const own = new Set(tabs.flatMap(pair).concat(more)), ws = tabs.map(t => w(t) + w(t.nextElementSibling) + 2 * gap), on = tabs.findIndex(t => t.classList.contains('on'));
  let room = strip.clientWidth - [...strip.children].filter(e => !own.has(e)).reduce((a, e) => a + w(e) + gap, 0);
  // (not even the one shown and 'N more' fit beside the fixed tabs, a narrow page: the run tabs in a line of their own below them)
  if (ws.reduce((a, x) => a + x, 0) > room && ws[Math.max(0, on)] + w(more) + gap > room) { strip.classList.add('rtline'); room = strip.clientWidth; }
  const shown = new Set(fitTabs(ws, room, w(more) + gap, on));
  tabs.forEach((t, i) => { for (const e of pair(t)) e.hidden = !shown.has(i); });
  const n = tabs.length - shown.size;
  more.hidden = !n;
  more.textContent = `${n} more ▾`;
  for (const m of document.querySelectorAll('#rt-menu [data-rtmi]')) m.hidden = shown.has(tabs.findIndex(t => t.dataset.rtab === `run:${m.dataset.rtmi}`));
}
function showMore(on) {
  app.runMore = on;
  const m = $('#rt-menu'), b = $('#run-view [data-rtmore]');
  if (m) m.hidden = !on;
  if (b) b.setAttribute('aria-expanded', on);
}
export function wireRunTabs() {
  const v = $('#run-view');
  v.addEventListener('click', ev => {
    const t = ev.target, c = t.closest('[data-rtclose]');
    if (c) { ev.preventDefault(); return closeRun(+c.dataset.rtclose); }
    if (t.closest('[data-rtmore]')) return showMore(!app.runMore);
    if (t.closest('[data-rtothers]')) return closeRuns(app.runOpen.filter(id => !(app.runTab === 'run' && id === app.runPick)));
    if (t.closest('[data-rtall]')) return closeRuns([...app.runOpen]);
  });
  document.addEventListener('click', ev => { if (app.runMore && !ev.target.closest('#rt-menu, [data-rtmore]')) showMore(false); }, true);
  v.addEventListener('mousedown', ev => { if (ev.button === 1 && ev.target.closest('[data-rtab^="run:"]')) ev.preventDefault(); });  // (no scrolling by the wheel's button)
  v.addEventListener('auxclick', ev => {  // (a middle click on a run tab: closed)
    const t = ev.button === 1 && ev.target.closest('[data-rtab^="run:"]');
    if (t) { ev.preventDefault(); closeRun(+t.dataset.rtab.slice(4)); }
  });
  window.addEventListener('resize', () => { if (view === 'run') fitRunTabs(); });
  shortcut('Escape', () => view === 'run' && !!app.runMore, () => showMore(false));
  // (Escape in a run tab's body: it closed; in a field there, the field left first; not in the head and its tabs)
  shortcut('Escape', () => view === 'run' && app.runTab === 'run' && app.runPick != null && !inEditor() && !(document.activeElement && document.activeElement.closest('.svhead, dialog')),
    () => { if (typing()) document.activeElement.blur(); else closeRun(); });
}
