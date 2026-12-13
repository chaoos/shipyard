import {app} from './app.js';
import {settle, wireActions} from './builds/actions.js';
import {loadCell, pollLog, renderDetail, resetLog, wireDiagFlags, wireTargetFields} from './builds/detail.js';
import {BAD_STATES, isNew, lastDone, renderConns, renderMatrix, renderRecent, specSplits, syncSeen, wireFilter, wireMatrix} from './builds/matrix.js';
import {wireBuildSys} from './config/buildsys.js';
import {wireCommands} from './config/commands.js';
import {cfgChanged, wireConfigEditor} from './config/editor.js';
import {wireExplain} from './config/explain.js';
import {wireLayers} from './config/layers.js';
import {cleanLoad, loadConfig} from './config/list.js';
import {wireSteps} from './config/steps.js';
import {wirePatch} from './form/patch.js';
import {wireJobView, wireRanges} from './form/preview.js';
import {formDirty, wireMatchFields} from './form/read.js';
import {wireHistory, wireOutdatedBadges} from './history.js';
import {wireLogOptions} from './lib/log.js';
import {$, api, esc, ico, q, toast, wireCopy, wireMdPreview} from './lib/util.js';
import {wireCombo, wireEditors} from './lib/widgets.js';
import {wirePlot} from './plot/tab.js';
import {wireRunView} from './runs/events.js';
import {postDirty, wirePost} from './runs/post.js';
import {loadRun, runBuildSel, runPoints, wireStudy} from './runs/study.js';
import {wireRunList} from './runs/view.js';
import {wireVerify} from './runs/verify.js';
wireOutdatedBadges();
wireLogOptions();
let hashOpen = false;
export let state = null;
// (the page's own headings: the views, the sections of Builds)
$('#nav-builds').insertAdjacentHTML('afterbegin', ico('builds'));
$('#nav-run').insertAdjacentHTML('afterbegin', ico('study'));
$('#nav-config').insertAdjacentHTML('afterbegin', ico('config'));
{ const [h1, h2] = document.querySelectorAll('#v-builds > h2'); h1.insertAdjacentHTML('afterbegin', ico('builds')); h2.insertAdjacentHTML('afterbegin', ico('recent')); }

// a study's runs: when the last of them it was looked at with (open in Runs) finished, in this browser; a study met
// for the first time counts as looked at
const RSEEN_KEY = 'shipyard.seenruns';
let rseen = null;
try { rseen = JSON.parse(localStorage.getItem(RSEEN_KEY) || 'null'); } catch { }
function syncRunSeen() {
  const st = (state.activity || {}).studies || {};
  const first = !rseen;
  if (first) rseen = {};
  let changed = first;
  for (const [n, s] of Object.entries(st)) {
    const look = view === 'run' && app.runSel === n;
    if ((!(n in rseen) || look) && rseen[n] !== s.last) { rseen[n] = s.last; changed = true; }
    if (look || first) s.new = {};
  }
  if (changed) try { localStorage.setItem(RSEEN_KEY, JSON.stringify(rseen)); } catch { }
}
export const runsNew = name => { const s = ((state && state.activity || {}).studies || {})[name]; return s ? s.new || {} : {}; };
function navAct(id, n, tip) {
  const el = $('#nav-' + id);
  let s = el.querySelector('.nact');
  if (!s) { s = document.createElement('span'); s.className = 'nact'; el.appendChild(s); }
  s.innerHTML = [['running', 'run', '▶'], ['queued', 'queued', '◷'], ['done', 'ok', '✓'], ['failed', 'err', '✕']]
    .filter(([k]) => n[k]).map(([k, c, sym]) => `<span class="${c}">${sym} ${n[k]}</span>`).join('');
  const parts = [n.running && `${n.running} running`, n.queued && `${n.queued} queued`].filter(Boolean);
  const fin = [n.done && `${n.done} done`, n.failed && `${n.failed} failed`].filter(Boolean);
  el.title = [parts.join(', '), fin.length && `finished since you last looked: ${fin.join(', ')} (${tip})`].filter(Boolean).join('\n');
}
// the tabs Builds and Runs: what is running, queued, and finished since it was looked at
export function renderNav() {
  const a = state.activity || {builds: {}, studies: {}}, b = a.builds;
  syncSeen(); syncRunSeen();
  const fresh = (state.rows || []).flatMap(r => Object.values(r.cells)).filter(isNew);
  const bad = c => { const j = [c.ok, c.last, c.partial].find(x => x && x.id === lastDone(c)); return !!j && BAD_STATES.includes(j.state); };
  navAct('builds', {running: (b.running || 0) + (b.starting || 0), queued: b.queued || 0,
                    done: fresh.filter(c => !bad(c)).length, failed: fresh.filter(bad).length},
         'the cells with a yellow border; click one');
  const ss = Object.values(a.studies), act = k => ss.reduce((n, s) => n + (s.active[k] || 0), 0);
  const nw = ss.reduce((o, s) => { for (const [k, v] of Object.entries(s.new || {})) o[k === 'completed' ? 'done' : 'failed'] += v; return o; }, {done: 0, failed: 0});
  navAct('run', {running: act('running'), queued: act('waiting') + act('submitting') + act('pending'), ...nw},
         'the studies marked in the list; open one');
}
wireMatrix();
wireMdPreview();
wireFilter();
wireDiagFlags();
wireCombo();
wireTargetFields();
wireActions();

export function setHash() {
  if (view !== 'builds') return;
  // (code:variant@machine: one reading; a study's build, default[+…]#…: #/build/ID)
  const h = app.sel && app.shownBuild !== null && !/^[\w.\/:-]+$/.test(app.sel.variant) ? `#/build/${app.shownBuild}`
    : app.sel ? `#${app.sel.code}${app.sel.variant !== 'default' ? ':' + app.sel.variant : ''}@${app.sel.machine.replace('%', '%25')}` : ' ';
  history.replaceState(null, '', h === ' ' ? location.pathname : h);
}
function fromHash() {
  let h = location.hash.slice(1);
  try { h = decodeURIComponent(h); } catch (e) { /* (a bare % of M%E typed in) */ }
  const c = h.match(/^\/config(?:\/(machines|codes)(?:\/([\w-]+))?)?$/), rm = h.match(/^\/runs?(?:\/([\w.-]+))?$/), bm = h.match(/^\/build\/(\d+)$/);
  if (bm) {  // (one build, e.g. from a study: its cell, that build shown)
    view = 'builds';
    const id = +bm[1];
    api(`/api/build/${id}`).then(b => {
      app.sel = {code: b.code, machine: b.machine, variant: b.variant}; app.shownBuild = id; resetLog(); app.cellData = null; app.tab = 'log';
      $('#detail').innerHTML = ''; if (state) renderMatrix(); loadCell();
    }).catch(e => toast(`build ${id}: ${e.message}`, 6000));
  } else if (rm) {
    view = 'run';
    if ((rm[1] || null) !== app.runSel) { app.runSel = rm[1] || null; app.runData = null; app.sfScriptCode = null; app.runResTarget = ''; app.runReps = null; app.runPick = null; runPoints.clear(); runBuildSel.clear(); app.runOn = ''; app.runForm = null; app.runFormFor = undefined; app.runFormDirty = false; app.runFormErr = null; if (app.runSel) app.runNew = false; }
  } else if (c) {
    view = 'config';
    app.cfgSel = c[1] ? {kind: c[1], name: c[2] && c[2] !== '_new' ? c[2] : null} : null;
  } else {
    view = 'builds';
    let alts = /^[\w.-]+(:[\w.\/:-]+)?@[\w.%\/:-]+$/.test(h) ? specSplits(h) : [];
    // (an older link code@machine:variant: the reading that is a cell, if the matrix is there yet)
    if (alts.length > 1 && state) alts = alts.filter(([c, m, v]) => state.rows.some(r => r.code === c && r.variant === (v || 'default') && r.cells[m])).concat(alts);
    if (alts.length) { const [c, m, v] = alts[alts.length > 1 && !state ? 1 : 0]; app.sel = {code: c, machine: m, variant: v || 'default'}; app.shownBuild = null; resetLog(); app.cellData = null; }
    hashOpen = alts.length > 1 && !state;  // (read again when the matrix is there)
  }
  $('#v-builds').hidden = view !== 'builds';
  $('#v-config').hidden = view !== 'config';
  $('#v-run').hidden = view !== 'run';
  $('#nav-run').classList.toggle('active', view === 'run');
  $('#nav-builds').classList.toggle('active', view === 'builds');
  $('#nav-config').classList.toggle('active', view === 'config');
  if (view === 'config' && app.cfgSel && app.cfgSel.kind === 'machines' && app.cfgSel.name) cleanLoad(app.cfgSel.name);  // (back: its clean-up as it is now)
  if (state) renderNav();
}

export let view = 'builds';
wireEditors();
wireExplain();
wireCommands();
wireBuildSys();
wireLayers();
wireSteps();
wireConfigEditor();
wireStudy();
wireHistory();
wirePost();
wirePlot();
wireCopy();
wireMatchFields();
wireJobView();
wirePatch();
wireRanges();
wireRunList();
wireVerify();
wireRunView();

fromHash();
app.lastHash = location.hash;
window.addEventListener('hashchange', () => {
  if (view === 'config' && cfgChanged() && !confirm('Discard the changes you have not saved?')) { history.replaceState(null, '', app.lastHash); return; }
  if (view === 'run' && (formDirty() || postDirty()) && !confirm('Discard the changes you have not saved?')) { history.replaceState(null, '', app.lastHash); return; }
  app.lastHash = location.hash;
  fromHash();
  if (view === 'config') { app.cfgShown = null; loadConfig(); } else if (view === 'run') loadRun(true); else refresh();
});
if (view === 'config') loadConfig();
if (view === 'run') loadRun(true);

let lastVersion = null;
export async function refresh() {
  try {
    state = await api('/api/state?' + q({seen: JSON.stringify(rseen || {})}));
  } catch (e) {
    $('#banner').innerHTML = `<div class="banner err">${esc(e.message)} — is shipyard serve running?</div>`;
    return;
  }
  renderConns();
  if (hashOpen) { fromHash(); setHash(); }
  renderNav();
  const settled = settle();
  if (view === 'run') return loadRun();
  if (view !== 'builds') return;
  renderMatrix(); renderRecent();
  if (settled && app.sel && app.cellData) renderDetail();
  if (app.sel && (state.version !== lastVersion || !app.cellData)) await loadCell();
  else if (app.sel && app.tab === 'log') pollLog();
  lastVersion = state.version;
}
// Updates: the server says when something changed (server-sent events, /api/events), and the page then fetches
// it; a refresh asked for while one is under way runs once after it. Polled as well, slowly (clocks, a clone's
// files) or, while the events do not come through, every 2.5 s. A hidden page neither listens nor polls.
let refreshing = null, refreshAgain = false, events = null, eventsOk = false, lastRefresh = 0;
export function refreshSoon() {
  if (refreshing) { refreshAgain = true; return; }
  lastRefresh = Date.now();
  refreshing = refresh().finally(() => { refreshing = null; if (refreshAgain) { refreshAgain = false; refreshSoon(); } });
}
function listen() {
  if (events || document.hidden || typeof EventSource === 'undefined') return;
  events = new EventSource('/api/events');
  events.onmessage = () => { eventsOk = true; refreshSoon(); };
  events.onerror = () => { eventsOk = false; };  // (it connects again by itself; polled meanwhile)
}
function unlisten() { if (events) { events.close(); events = null; eventsOk = false; } }
document.addEventListener('visibilitychange', () => { if (document.hidden) unlisten(); else { listen(); refreshSoon(); } });
refreshSoon();
listen();
setInterval(() => { if (!document.hidden && Date.now() - lastRefresh >= (eventsOk ? 10000 : 2400)) refreshSoon(); }, 2500);
document.documentElement.dataset.ready = '';  // (the page is up: #boot hidden, tests wait for it)
