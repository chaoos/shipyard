// The header and the hash: the views' tabs and what they say is going on, which view and what in it the URL names
import {renderActivity} from './activity.js';
import {app} from './app.js';
import {lookShown} from './attention.js';
import {cellKept, cellKey, cellLeft} from './builds/actions.js';
import {defaultBuild, openCell, renderDetail, resetLog} from './builds/detail.js';
import {closeSheet} from './builds/phone.js';
import {endedOf, mv, readSeen, renderMatrix, setFilter, syncSeen, unseen} from './builds/matrix.js';
import {cfgChanged} from './config/editor.js';
import {cleanOpen} from './config/cleanup.js';
import {CFG_PAGES, KINDS, cfgData, loadConfig, renderCfgList, showConfig} from './config/list.js';
import {settingsOpen} from './config/settings.js';
import {startNewStudy} from './form/model.js';
import {formDirty} from './form/read.js';
import {filterQuery} from './lib/filter.js';
import {closeTip} from './lib/hold.js';
import {focusIn, headOf, openedElsehow} from './lib/keys.js';
import {cT, tT, titleOf} from './lib/names.js';
import {isPhone} from './lib/phone.js';
import {reveal} from './lib/reveal.js';
import {DATA_TABS, formatRoute, parseRoute} from './lib/route.js';
import {pageTitle, tabCounts} from './lib/title.js';
import {toast, toastError} from './lib/toast.js';
import {$, api, esc, ico, q, shTilde, sumOf} from './lib/util.js';
import {refresh, state} from './live.js';
import {plotsDirty} from './plot/data.js';
import {discardPlots} from './plot/tab.js';
import {saveNote} from './runs/batches.js';
import {chosenLoad} from './runs/chosen.js';
import {ptChosenLoad} from './points/choose.js';
import {askJob} from './points/jobs.js';
import {ptRoute, ptTabKey, routePoints} from './points/ptab.js';
import {tabLabel} from './runs/head.js';
import {ovLogMarked, ovLogNewest} from './runs/overview.js';
import {headNow} from './runs/parts.js';
import {discardPost, postDirty} from './runs/post.js';
import {loadRun, runBuildSel, runList} from './runs/study.js';
import {leaveTab, routeTabs} from './runs/runtabs.js';
import {renderRun, renderRunInnerKeep, renderRunList} from './runs/view.js';
export let hashOpen = false;
// (the page's own headings: the views, the sections of Builds)
export function wireNavIcons() {
  $('#nav-builds').insertAdjacentHTML('afterbegin', ico('builds'));
  $('#nav-run').insertAdjacentHTML('afterbegin', ico('study'));
  $('#nav-config').insertAdjacentHTML('afterbegin', ico('config'));
  { const [h1, h2] = document.querySelectorAll('#v-builds > h2'); h1.insertAdjacentHTML('afterbegin', ico('builds')); h2.insertAdjacentHTML('afterbegin', ico('recent')); }
}

// (the cells looked at in another tab of the browser meanwhile)
export function seenAnew() { readSeen(); }
// a study's runs finished since it was looked at (the server's: its Runs view shown in a page, or Mark all as seen); the one
// shown here, none
export const runsNew = name => { const s = ((state && state.activity || {}).studies || {})[name]; return s ? s.new || {} : {}; };
// The events of a study, machine or code not seen yet (the server's: the log's beside where you left off and its own mark),
// as a small number beside it in its list; red with an item in Needs attention (none new: a red !)
const unreadOf = (kind, name) => (((state && state.unread) || {})[kind] || {})[name] || 0;
const attnOf = (kind, name) => ((((state && state.attention) || {}).of || {})[kind] || {})[name] || 0;
export function unreadHtml(kind, name) {
  const n = unreadOf(kind, name), a = attnOf(kind, name), need = a ? `${a > 1 ? `${a} things need` : 'something needs'} you (Activity: Needs attention)` : '';
  if (!n && !a) return '';
  return `<span class="ucount${a ? ' att' : ''}" title="${esc([n && `${n} new in the log since you last looked (Activity)`, need].filter(Boolean).join('\n'))}">${n || '!'}</span>`;
}
// What a visible page shows is seen: a study's Overview (its events, its runs finished since), the machine or code in its
// editor; said to the server (POST /api/activity/seen) once per what is new of it, so every page and browser has it. The
// Overview's once it is left (another tab, study or view; the page closed) or by its Mark as seen: what was new stays bold while
// it is read
let marked = '', openNew = 0;  // (the runs of the study open finished since, as the server said before they were taken as seen)
let ovSeen = null;  // (the Overview shown: {study, fresh: something new was there})
const onOverview = () => view === 'run' && app.runSel && !app.runNew && app.runTab === 'overview';
function markShown() {
  if (!state || !state.events) return;
  ovLeft();
  if (document.hidden) return;
  if (onOverview()) {
    if (!ovSeen) ovSeen = {study: app.runSel, fresh: 0};
    ovSeen.fresh = ovSeen.fresh || unreadOf('study', app.runSel) || openNew;
    return;
  }
  const s = app.cfgSel, [kind, name] = view === 'config' && s && s.name ? [s.kind === 'machines' ? 'machine' : 'code', s.name] : [];
  if (!kind) return;
  const fresh = unreadOf(kind, name), key = `${kind}:${name}:${state.events.newest}:${fresh}`;
  if (!fresh || key === marked) return;
  marked = key;
  api('/api/activity/seen', {[kind]: name, id: state.events.newest}).catch(() => { marked = ''; });
}
// (the Overview left, or the page closed: what it showed seen, up to the newest of its log)
function ovLeft(closing = false) {
  const s = ovSeen;
  if (!s || !closing && onOverview() && app.runSel === s.study) return;
  ovSeen = null;
  if (s.fresh || unreadOf('study', s.study)) seenOf(s.study, closing);
}
function seenOf(study, closing = false) {
  const upto = ovLogNewest(study);
  if (upto == null) return Promise.resolve(null);  // (its log not shown (not in yet, failed): nothing of it seen, its runs finished since not either)
  ovLogMarked(study, upto);
  return api('/api/activity/seen', {study, id: upto}, {keepalive: closing}).catch(() => null);
}
// Mark as seen (the Overview's): what it shows seen now; it stays shown
export async function ovSeenNow(b) {
  const S = app.runSel;
  if (!S || ovLogNewest(S) == null) return;
  b.classList.add('busy');
  await seenOf(S);
  if (ovSeen && ovSeen.study === S) ovSeen.fresh = 0;
  b.classList.remove('busy');
}
let unreadDrawn = '';  // (the counts the lists were drawn with: anew when they change)
// the number beside a tab (a button: it shows what is under way, in Activity; the tab is a link of its own)
function navAct(id, n, tip) {
  const el = $('#nact-' + id);
  const html = [['running', 'run', '▶'], ['queued', 'queued', '◷'], ['done', 'ok', '✓'], ['failed', 'err', '✕']]
    .filter(([k]) => n[k]).map(([k, c, sym]) => `<span class="${c}">${sym} ${n[k]}</span>`).join('');
  if (el.innerHTML !== html) el.innerHTML = html;
  const parts = [n.running && `${n.running} running`, n.queued && `${n.queued} queued`].filter(Boolean);
  const fin = [n.done && `${n.done} done`, n.failed && `${n.failed} failed`].filter(Boolean);
  el.title = [parts.join(', '), fin.length && `finished since you last looked: ${fin.join(', ')} (${tip})`, 'Click: what is under way, where (Activity)'].filter(Boolean).join('\n');
  el.setAttribute('aria-label', `${parts.join(', ') || 'nothing under way'}${fin.length ? `; finished since you last looked: ${fin.join(', ')}` : ''}: what is under way`);
  return fin.join(', ');  // (what finished: '1 done, 2 failed')
}
let titleRunning = 0, titleFailed = 0;  // (of both tabs: what the title counts)
// the tabs Builds and Runs: what is running, queued, and finished since it was looked at
export function renderNav() {
  const n = countTitle(state.activity, endedOf(state.rows || []));
  const tip = 'the cells with a yellow border; click one';
  navAct('builds', n.builds, tip); navAct('run', n.runs, 'the studies marked in the list; open one');
  const a = state.attention || {n: 0}, el = $('#nav-attn'), said = a.n ? String(a.n) : '';
  if (el.textContent !== said) el.textContent = said;
  el.hidden = !a.n;
  el.title = a.n ? `${a.n} thing${a.n > 1 ? 's' : ''} need${a.n > 1 ? '' : 's'} you: Needs attention` : '';
  if (a.n) $('#nav-activity').setAttribute('aria-label', `Activity, ${el.title}`); else $('#nav-activity').removeAttribute('aria-label');
  markShown(); lookShown();
  const u = JSON.stringify([state.unread || {}, a.of || {}]);
  if (u !== unreadDrawn) {  // (the numbers beside the studies, machines and codes)
    unreadDrawn = u;
    if (view === 'run') renderRunList({poll: true});
    if (view === 'config' && cfgData) renderCfgList(true);
  }
}
// (the title alone: all a hidden page draws, live.js; what it has open is not looked at then)
export function countTitle(activity, ended) {
  syncSeen(ended); openNew = 0;
  for (const [n, s] of Object.entries((activity || {}).studies || {}))  // (the study open in a visible page: looked at; the server's mark follows)
    if (!document.hidden && onOverview() && app.runSel === n) { openNew = sumOf(s.new); s.new = {}; }
  const n = tabCounts(activity, ended, unseen);
  titleRunning = n.builds.running + n.runs.running; titleFailed = n.builds.failed + n.runs.failed;
  setTitle();
  return n;
}
// the header in every view: the configuration's file (~ for the home, cut to fit: whole in its title), and a chip
// when serve runs without a token (as its log says)
export function renderHead(s) {
  const cfg = s.config_path ? `config <code>${esc(shTilde(s.config_path))}</code>` : '', c = $('#cfg');
  if (c.innerHTML !== cfg) c.innerHTML = cfg;
  c.title = s.config_path || '';
  const t = $('#notoken'), html = s.token === false ? `<span class="chip warn" title="${esc('shipyard serve runs without an access token: anyone who can connect may run commands'
    + (s.public ? ' (it listens beyond this computer)' : ''))}">no token${s.public ? ', on all interfaces' : ''}</span>` : '';
  if (t.innerHTML !== html) t.innerHTML = html;
  t.hidden = !html;
}

// The theme: as the system's (auto), light or dark, kept in this browser; on <html> (data-theme; none: auto), where
// theme0.js puts it before the first paint. 'themechange': what is drawn with the colours of then, anew (the plots)
const THEMES = ['auto', 'light', 'dark'], THEME_SIGN = {auto: '◐', light: '☀', dark: '☾'};
export const theme = () => document.documentElement.dataset.theme || 'auto';
const nextTheme = () => THEMES[(THEMES.indexOf(theme()) + 1) % THEMES.length];
function renderTheme() {
  const b = $('#theme'), t = theme(), tip = `Theme: ${t === 'auto' ? 'auto, as the system' : t} (click: ${nextTheme()})`;
  b.textContent = THEME_SIGN[t]; b.title = tip; b.setAttribute('aria-label', tip);
}
export function setTheme(t) {
  if (t === 'auto') delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = t;
  try { localStorage.setItem('shipyard.theme', t); } catch { }
  renderTheme();
  document.dispatchEvent(new Event('themechange'));
}
export function wireTheme() {
  renderTheme();
  $('#theme').addEventListener('click', () => setTheme(nextTheme()));
}

// --- routes: the URL says what is shown (lib/route.js) -----------------------------------------------------------
// What is shown as a route: the view and what is open in it, how it is looked at
function currentRoute() {
  if (view === 'activity') return {view: 'activity', ...app.actFilter};
  if (view === 'run') {
    const st = app.runSel;
    return {view: 'runs', study: st, isNew: !st && app.runNew, tab: app.runTab, step: app.runTab === 'settings' ? app.runFormTab : null,
            run: st && app.runTab === 'run' ? app.runPick : null, batch: st && ['runs', 'run'].includes(app.runTab) ? app.runBatch : null, data: st && DATA_TABS.includes(app.runTab) ? app.dataOf[st] : null,
            open: st ? app.runOpen : null, ...st ? ptRoute() : {}};
  }
  if (view === 'config') {
    const s = app.cfgSel;
    return s ? {view: 'config', kind: s.kind, name: s.name, isNew: !s.name, tab: app.cfgTab, step: app.cfgTab === 'form' ? app.cfgStep : null}
      : app.cfgPage === 'cleanup' ? {view: 'config', kind: 'cleanup', machine: app.cleanFilter} : {view: 'config', kind: app.cfgPage};
  }
  return {view: 'builds', cell: app.sel, build: routeBuild(), tab: app.tab, q: '', st: '', m: '', c: '', ...filterQuery(mv)};
}
// The build the URL names (#/build/ID): one that is not the one the cell opens on (not loaded yet: any, e.g. a Recent
// row's), or of a study (default+…#…: no cell's route)
function routeBuild(id = app.shownBuild) {
  const def = defaultBuild(app.cellData);
  return app.sel && id !== null && (!/^[\w.\/:-]+$/.test(app.sel.variant) || !def || id !== def.id) ? id : null;
}
// the cell or build shown, as the URL's path has it ('#' for none); another build of the cell (id): as it would
export const shownHash = (id = app.shownBuild) => formatRoute({view: 'builds', cell: app.sel, build: routeBuild(id), tab: 'log'});
// The URL to a route (merge: over the route there now): pushed, a new entry (opening something; asked first when
// changes would be lost), or replacing this one (looking at it differently). apply: shown as well (else only the URL,
// what is shown already so); load: and its data fetched. false: refused
export function go(r, {push = true, merge = false, apply = true, load = true} = {}) {
  const h = formatRoute(merge ? {...parseRoute(location.hash), ...r} : r);
  if (h === (location.hash || '#')) return true;
  if (push && apply && !canLeave()) return false;
  const url = h === '#' ? location.pathname + location.search : h;
  if (push) { closeTip(); history.pushState({n: ++app.histN}, '', url); } else history.replaceState({...history.state, n: app.histN}, '', url);
  app.lastHash = location.hash;
  if (!apply) { setTitle(); if (state) markShown(); }  // (another tab: the Overview left)
  if (!apply && view === 'builds') navBuilds(h);
  if (apply) { app.cfgDirty = false; applyRoute(parseRoute(h), {load}); }  // (discarded: not asked again before it is drawn anew)
  return true;
}
// (where the tab Builds leads: from another view back to it as it was left; a phone, a cell's detail on all of its screen: from there
// to the matrix)
let buildsAt = '#/builds';
export function navBuilds(h = buildsAt) {
  buildsAt = h;
  const inCell = isPhone() && view === 'builds' && (app.sel || app.buildWait !== null);
  $('#nav-builds').setAttribute('href', inCell ? formatRoute({view: 'builds', cell: null, build: null, ...filterQuery(mv)}) : h);
}
// the URL as what is shown now (push: a new entry, e.g. a cell opened)
export const syncRoute = ({push = false} = {}) => go(currentRoute(), {push, apply: false});

function applyBuilds(r) {
  if (r.q || r.st || r.m || r.c) setFilter(r);
  const waited = app.buildWait;
  app.buildWait = null;
  // (the cell a route names: it and its detail brought into sight once drawn, also when it was open already, e.g. back
  // from another view, where the matrix's box lost its scroll)
  const want = () => { app.reveal = {key: cellKey(app.sel), block: 'start', cell: true}; };
  const shown = (id, tab) => {  // (the cell open: another of its builds, another tab)
    const d = app.cellData, def = defaultBuild(d), b = id ?? (def ? def.id : null);
    if (b !== app.shownBuild) { app.shownBuild = b; resetLog(); }
    app.tab = tab; want();
    if (d) renderDetail();
  };
  const open = (next, id, tab) => {  // (another cell: its header and 'loading…' at once, then loaded)
    app.sel = next; app.shownBuild = id; resetLog(); app.cellData = null; app.tab = tab; want(); openedElsehow('detail');
    renderDetail();
  };
  if (r.build !== null) {  // (one build, e.g. from a study: its cell, that build shown)
    const id = r.build, d = app.cellData;
    if (app.sel && d && !d.failed && d.builds.some(b => b.id === id)) return shown(id, r.tab);
    // (its cell not known yet: 'loading build ID' in its place till it is looked up)
    app.sel = null; app.cellData = null; app.shownBuild = null; resetLog(); app.buildWait = id; renderDetail();
    if (state) renderMatrix();
    api(`/api/build/${id}`).then(b => {
      if (view !== 'builds' || parseRoute(location.hash).build !== id) return;  // (gone elsewhere meanwhile)
      const next = {code: b.code, machine: b.machine, variant: b.variant};  // (the URL kept: a cell's route would not name it)
      openCell(next, id, {hash: false, tab: r.tab, show: {key: cellKey(next), block: 'start', cell: true}});
    }).catch(e => {
      if (app.buildWait === id) { app.buildWait = null; renderDetail(); }
      toastError(e, `build ${id}: `);
    });
  } else if (r.cell) {
    let alts = r.alts;
    // (an older link code@machine:variant: the reading that is a cell, if the matrix is there yet)
    if (alts.length > 1 && state && state.rows) alts = alts.filter(([c, m, v]) => state.rows.some(x => x.code === c && x.variant === (v || 'default') && x.cells[m])).concat(alts);
    const [c, m, v] = alts[alts.length > 1 && !(state && state.rows) ? 1 : 0], next = {code: c, machine: m, variant: v || 'default'};
    if (app.sel && q(app.sel) === q(next)) shown(null, r.tab); else open(next, null, r.tab);
    hashOpen = alts.length > 1 && !(state && state.rows);  // (read again when the matrix is there)
  } else if (app.sel || waited !== null) {  // (Builds, no cell)
    app.sel = null; app.cellData = null; app.shownBuild = null; resetLog(); renderDetail();
    if (state) renderMatrix();
    if (!cellLeft() && isPhone()) window.scrollTo(0, 0);  // (opened from elsewhere: how far the detail was scrolled says nothing here)
  }
}
function applyRuns(r) {
  if (r.study !== app.runSel || (r.isNew && !app.runNew)) {
    const was = app.runKept.get(r.study);  // (seen before: as it was then, till it is worked out anew)
    leaveTab();  // (its run tab shown: as it is, for when it is shown again)
    app.runSel = r.study; app.runData = was ? was.data : null; app.runHead = null; app.runWorking = was ? {plan: was.at} : {}; app.sfScriptCode = null; app.runResTarget = ''; app.runReps = null; app.runRes = null; app.runPick = null; app.runOpen = []; app.runMore = false; app.tabScroll = {}; app.runBatch = null; app.runChosen = chosenLoad(r.study); app.runOlder.clear(); app.runFolded.clear(); app.runPtLast = null; app.runCellLast = null; runBuildSel.clear(); app.runOn = ''; app.ptData = null; app.ptWhere = {}; app.ptChosen = ptChosenLoad(r.study); app.ptLast = null; app.ptFocus = null; app.ptAsk = app.ptAsk && app.ptAsk.study === r.study ? app.ptAsk : null; app.ptPick = null; app.jobsData = null; app.jobsOpen = new Map(); app.jobOpen = new Set(); app.jobPane = new Map(); app.jobFiles = new Map(); app.runForm = null; app.runFormFor = undefined; app.runFormDirty = false; app.runFormErr = null; app.runShown = null;
    if (r.isNew) { startNewStudy(); app.runPost = null; }
    app.runListReveal = true;
    return true;
  }
  return false;
}
function showView() {
  $('#v-activity').hidden = view !== 'activity';
  $('#v-builds').hidden = view !== 'builds';
  $('#v-config').hidden = view !== 'config';
  $('#v-run').hidden = view !== 'run';
  for (const v of ['activity', 'builds', 'run', 'config']) {
    const a = $('#nav-' + v), on = view === v;
    a.classList.toggle('active', on);
    if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  }
}
// A run by its id alone (#/run/ID): Runs, loading, its study asked for; then its route in place of this one (not
// found: said, and the list of studies)
function applyRunId(r) {
  view = 'run'; app.runIdWait = r.run; showView();
  renderRunInnerKeep();
  const here = () => app.runIdWait === r.run;  // (not gone elsewhere meanwhile; the URL alone may have moved, e.g. Escape)
  api(`/api/run/${r.run}`).then(x => {
    if (!here()) return;
    if (x.attempt) go({view: 'runs', study: x.study, tab: 'point', point: ptTabKey(x.target, x.slug), att: x.attempt}, {push: false});  // (an attempt, or a run converted: its data point's tab)
    else go({view: 'runs', study: x.study, tab: 'points'}, {push: false});  // (a run of before not converted: Data points)
  }, e => {
    if (!here()) return;
    toastError(e); go({view: 'runs'}, {push: false});
  });
}
// What a route says is shown, set (the view's data then fetched, unless load is false: the caller does). exact: a URL as it is
// (Back, Forward, typed in, loaded): the run tabs it names open, no others; else (a link, a command) those open stay
function applyRoute(r, {load = true, exact = false} = {}) {
  closeSheet();  // (a phone's, of builds: also when a link in a dialog above it leads elsewhere)
  if (r.view === 'unknown') { toast(`No such page: #${r.raw}`, {kind: 'error'}); return go({view: 'activity'}, {push: false, load}); }
  if (r.view === 'runid') return applyRunId(r);
  if (r.view === 'runs' && r.study && /^#\/runs\/[^/?]+\/runs(?:[/?]|$)|[?&]batch=/.test(location.hash)) {  // (a link to Runs of before: the URL Data points')
    history.replaceState({...history.state, n: app.histN}, '', formatRoute(r));
    app.lastHash = location.hash;
  }
  app.runIdWait = null; app.cfgFocus = null; app.jobAsk = null;  // (gone on since: the item's opened before takes no focus)
  if ($('#batch-note')) saveNote();  // (being typed, not left: by Back)
  let switched = false, another = false;  // (another study: the list's highlight and its pane, loading, drawn at once)
  app.reveal = null;  // (a cell's route sets it: brought into sight once drawn)
  hashOpen = false;
  if (r.view === 'activity') { view = 'activity'; app.actFilter = {study: r.study, machine: r.machine, code: r.code, who: r.who}; }
  else if (r.view === 'builds') {
    if (isPhone() && view === 'builds' && !app.sel && app.buildWait === null && (r.cell || r.build !== null)) cellKept();
    view = 'builds'; applyBuilds(r);
  }
  else if (r.view === 'runs') {
    view = 'run';
    switched = another = applyRuns(r);
    app.runNew = r.isNew;
    if (r.study) {
      routeTabs(r, {exact, switched});
      routePoints(r, {exact, switched});
      if (['runs', 'run'].includes(r.tab)) app.runBatch = r.batch;
      if (DATA_TABS.includes(app.runTab)) { if (r.data) app.dataOf[r.study] = r.data; else delete app.dataOf[r.study]; }
      if (r.tab === 'settings') app.runFormTab = r.step || 'where';
      if (r.job !== null || r.collect !== null) askJob(r);
    }
  } else {
    view = 'config';
    app.cfgSel = r.kind && !CFG_PAGES[r.kind] && (r.name || r.isNew) ? {kind: r.kind, name: r.name} : null;
    app.cfgPage = CFG_PAGES[r.kind] ? r.kind : null; app.cleanFilter = r.kind === 'cleanup' ? r.machine : null;
    app.cfgTab = r.tab; app.cfgCarry = null;  // (what was carried over: discarded, as leaving)
    if (app.cfgSel) app.cfgStep = r.step || '';  // ('': its first)
  }
  showView();
  if (view === 'builds') buildsAt = formatRoute(r);
  navBuilds();
  if (view === 'builds' && !(state && state.rows)) renderMatrix();  // (its frame, 'loading the builds…')
  if (view === 'config') { if (load) app.cfgShown = null; showConfig(); }  // (from what is known, at once: the list, the editor; asked anew below)
  if (switched) renderRun();  // (with what is known of it)
  // (the same one: its tab, its run at once too, with what is there; the study, seconds for a large one, then anew)
  else if (load && view === 'run' && !app.runNew) renderRunInnerKeep();
  // (another study, its top scrolled away above: brought in under the header, not left off-screen)
  if (another && $('#run-view').getBoundingClientRect().top < (parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--hdr')) || 52))
    reveal($('#run-view'), {block: 'start'});
  if (view === 'config' && app.cfgPage === 'cleanup') cleanOpen();  // (Clean up: as it is now, the machines not looked at yet looked at)
  if (view === 'config' && app.cfgPage === 'settings') settingsOpen();
  if (view === 'activity') renderActivity();  // (with what is known; asked anew below)
  if (view === 'run' && app.runSel && !app.runNew) {  // (the run tabs open, written; a run closed since: Runs)
    const tabs = {tab: app.runTab, run: app.runTab === 'run' ? app.runPick : null, open: app.runOpen, ...ptRoute()};
    if (formatRoute({...r, ...tabs}) !== formatRoute(r)) go(tabs, {push: false, merge: true, apply: false});
  }
  if (state) renderNav(); else setTitle();
  if (!load) return;
  if (view === 'config') loadConfig(); else if (view === 'run') loadRun('open'); else refresh();
}
export const fromHash = () => applyRoute(parseRoute(location.hash), {load: false, exact: true});

// What is open, for the browser tab's title: the cell (and its build, another than the one it opens on), the study (and
// its run), the machine or code, by their titles; called when one of these changes or its title comes, not only by a poll
const cellWhat = () => {
  const {code, machine, variant} = app.sel, def = defaultBuild(app.cellData);
  return `${cT(code)}${variant !== 'default' ? ':' + variant : ''}@${tT(machine)}${app.shownBuild !== null && !(def && def.id === app.shownBuild) ? ` build ${app.shownBuild}` : ''}`;
};
const studyWhat = () => ((Array.isArray(runList) && runList.find(s => s.name === app.runSel)) || {}).title || headNow().title;
export function setTitle() {
  const s = app.cfgSel, kind = s && KINDS[s.kind].toLowerCase();
  const f = app.actFilter, of = f && ['study', 'machine', 'code'].find(k => f[k]);
  const what = view === 'activity' ? of && `${of} ${of === 'study' ? f.study : titleOf(of + 's', f[of])}`
    : view === 'builds' ? app.sel && cellWhat()
    : view === 'run' ? app.runNew ? 'New study' : app.runSel && studyWhat()
    : s ? (s.name ? `${kind} ${titleOf(s.kind, s.name)}` : `new ${kind}`) : app.cfgPage ? CFG_PAGES[app.cfgPage] + (app.cleanFilter ? ` ${titleOf('machines', app.cleanFilter)}` : '') : '';
  const tab = view === 'run' && app.runSel && !app.runNew ? (app.runTab === 'run' && app.runPick !== null ? `#${app.runPick}` : app.runTab === 'point' && app.ptPick ? 'Data point ' + app.ptPick.slice(app.ptPick.lastIndexOf('/') + 1) : tabLabel(app.runTab)) : '';
  const t = pageTitle({view, what: what || '', tab, running: titleRunning, failed: titleFailed});
  if (document.title !== t) document.title = t;
}

export let view = 'activity';

// leaving what is shown with changes not saved (the configuration's editor, a study's form, post-processing or plots): asked
export const dirtyHere = () => (view === 'config' && cfgChanged()) || (view === 'run' && (formDirty() || postDirty() || plotsDirty()));
export function canLeave() {
  if (!dirtyHere()) return true;
  if (!confirm('Discard the changes you have not saved?')) return false;
  if (view === 'run') {  // (gone: not there, nor asked again, on coming back)
    discardPost(); discardPlots();
    if (formDirty()) { app.runFormDirty = false; app.runFormFor = undefined; app.runNew = false; }  // (a new one: begun anew)
  }
  return true;
}

// Back, Forward, a link or a hash typed in. The entries are numbered (state.n): one refused is undone by going back as
// many (Back by Forward, a hash typed in by Back), the entries as they were
function onNavigate() {
  if (app.undoing) {  // (the events of the step refused, then those of the way back: done once there)
    if (location.hash === app.lastHash) { app.undoing = false; app.histN = history.state?.n ?? app.histN; }
    return;
  }
  let n = history.state?.n;
  const fresh = n === undefined;  // (a link, a hash typed in: a new entry; else Back or Forward to one of the page's)
  if (fresh) app.led = {hash: location.hash, at: Date.now()};
  if (fresh) { n = app.histN + 1; history.replaceState({...history.state, n}, ''); }
  if (location.hash === app.lastHash) { app.histN = n; return; }  // (popstate and hashchange of one step; '#' from no hash: a new entry too)
  if (!canLeave()) {
    if (n !== app.histN) { app.undoing = true; history.go(app.histN - n); }
    return;
  }
  app.histN = n; app.lastHash = location.hash; app.cfgDirty = false;  // (discarded: not asked again before it is drawn anew)
  applyRoute(parseRoute(location.hash), {exact: !fresh});  // (a hash typed in, a bookmark: as a link, its run tabs opened)
}
// A link to a route (href="#…") clicked as it is (no new tab or window asked for): through go(), so its entry is
// numbered and leaving is asked before
export const plainClick = ev => ev.button === 0 && !ev.ctrlKey && !ev.metaKey && !ev.shiftKey && !ev.altKey;
function onLink(ev) {
  if (ev.defaultPrevented || !plainClick(ev)) return;
  const a = ev.target.closest && ev.target.closest('a[href^="#"]');
  if (!a || a.target) return;
  ev.preventDefault();
  const item = a.matches('.list a.item');  // (asked before: drawn anew, this one is in no list)
  if (go(parseRoute(a.getAttribute('href'))) && item) focusPicked(a, ev);
}
// An item of a list opened by keyboard (a click of no mouse button: ev.detail 0): the focus on the heading of what it
// shows, Tab goes on there (not again from the top, the item as drawn anew); by the mouse: only that heading in sight, the
// focus stays in the list. The configuration's is drawn once its data is in: then (config/list.js loadConfig)
export function focusPicked(a, ev) {
  if (view === 'config' && !app.cfgShown) app.cfgFocus = {a, keys: !ev.detail};
  else pickShown($(view === 'config' ? '#cfg-editor' : '#run-view'), {a, keys: !ev.detail});
}
export function pickShown(panel, {a, keys}) {
  if (keys) return focusIn(panel, {opener: a, show: true});
  openedElsehow(panel.id);
  const h = headOf(panel);
  if (h) reveal(h);
}

export function startNav() {
  if (history.state?.n === undefined) history.replaceState({n: 0, ...history.state}, '');
  app.histN = history.state.n;
  app.led = {hash: location.hash, at: Date.now()};
  fromHash();
  // (Builds: the filter remembered from last time in the URL at once; not while the cell's reading waits for the matrix)
  if (view === 'builds' && !hashOpen) go({q: '', st: '', m: '', c: '', ...filterQuery(mv)}, {push: false, merge: true, apply: false});
  app.lastHash = location.hash;
  window.addEventListener('popstate', onNavigate);
  window.addEventListener('hashchange', onNavigate);
  document.addEventListener('click', onLink);  // (after the views' own: one that took the click has prevented it)
  window.addEventListener('pagehide', () => ovLeft(true));
}
