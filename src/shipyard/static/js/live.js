// Live updates: the state from the server, fetched again when it says something changed. A render a poll or an event
// starts passes {poll: true} (lib/paint.js: it waits while the user types or selects there); one after the user's own
// action passes nothing. The counters outside the painted parts (#rchecked, #build-stale, the nav) are set each time.
import {loadActivity} from './activity.js';
import {app} from './app.js';
import {settle} from './builds/actions.js';
import {applyReveal, loadCell, pollLog, renderDetail} from './builds/detail.js';
import {renderConns, renderMatrix} from './builds/matrix.js';
import {cfgLive} from './config/editor.js';
import {cfgData, loadConfig} from './config/list.js';
import {settingsOpen} from './config/settings.js';
import {isFailed} from './lib/load.js';
import {setTitles} from './lib/names.js';
import {$, api, apiKept, esc, q, setHome} from './lib/util.js';
import {countTitle, fromHash, hashOpen, renderHead, renderNav, seenAnew, syncRoute, view} from './nav.js';
import {notifyAsk, notifyCheck} from './notify.js';
import {loadRun} from './runs/study.js';
export let state = null;

let lastVersion = null, cfgMtime = null;  // (the configuration's files' newest time, as last seen: changed, loaded again)
let matrixAt = null, matrixAsked = 0, matrixHad = 0, matrixSoon = null;  // (what the state said of builds and configuration when the matrix had was asked for; null: anew)
// The matrix and the last builds, beside the state (which is light: no clone and nothing built looked at for it), in it: for
// Builds, and in the other views (the nav counts the finished builds not looked at from them) when a build was added or
// ended, or the configuration changed. The last known while it is worked out anew (told when it is there); none yet: no
// rows in the state. now: after an action of the user's
async function loadMatrix(at, now) {
  const n = ++matrixAsked, r = await apiKept('/api/matrix?' + q({limit: app.recentLimit}), {now});
  if (n < matrixHad) return;  // (one asked for later is there already)
  matrixHad = n;
  matrixAt = r.working ? null : at;
  if (r.data) state = {...state, ...r.data, titles: state.titles, config_error: state.config_error};
  Object.assign($('#mworking'), {hidden: !r.working || !r.data, title: r.at ? `What is shown is as of ${new Date(r.at * 1000).toLocaleTimeString()}; what changed since is being worked out` : ''});
  clearTimeout(matrixSoon);
  if (r.working) matrixSoon = setTimeout(refreshSoon, 2000);
}
// what is drawn in every view (before the run's and the config's own)
function drawHead() {
  setHome(state.home); setTitles(state.titles);
  renderConns(); renderHead(state);
}
// whole: the matrix waited for in every view
export async function refresh(poll = false, whole = false) {
  const lacked = !state || !state.rows;
  if (counting) counting.abort();  // (its counts older than these)
  let a;
  try {
    a = await api('/api/state?' + q({light: 1, ...notifyAsk()}));  // (what was looked at: the server's)
    state = {...state, ...a};
    const at = `${state.builds_stamp} ${state.config_mtime}`;
    if (view === 'builds' || whole) {
      if (lacked) { drawHead(); renderNav(); }
      await loadMatrix(at, !poll);
    } else if (at !== matrixAt) loadMatrix(at, false).then(renderNav, () => {});  // (not waited for)
  } catch (e) { outage(e); return; }
  notifyCheck(a);  // (what is new: the desktop's notifications; of this answer: one without says so)
  const back = outage(null);  // (back: the view's data again too, what failed meanwhile)
  const was = cfgMtime ?? (cfgData && !isFailed(cfgData) ? cfgData.config_mtime : null);  // (the first: as the configuration shown was read)
  const cfgMoved = was != null && state.config_mtime !== was; cfgMtime = state.config_mtime;
  drawHead();
  if (hashOpen && state.rows) { fromHash(); syncRoute(); }
  renderNav();
  const settled = settle();
  if (view === 'run') return loadRun(back && 'open');
  if (view === 'activity') return loadActivity();
  if (back && view === 'config' && app.cfgPage === 'settings') settingsOpen(true);
  if (cfgMoved && view === 'config') return cfgLive();  // (changed on disk or in another page)
  if (back && view === 'config' && !app.cfgDirty) return loadConfig(true);
  if (view !== 'builds') return;
  renderMatrix({poll});  // (and Recent)
  if ((settled || lacked && state.rows) && app.sel && app.cellData) renderDetail({poll});  // (lacked: a cell of the URL, drawn before the matrix: Mark as unread)
  const failed = app.cellData && app.cellData.failed;  // (not loaded: again, till it is; a 404 not)
  if (app.sel && (state.version !== lastVersion || !app.cellData || (failed && failed.status !== 404))) await loadCell({poll});
  else if (app.sel && app.tab === 'log') pollLog();
  lastVersion = state.version;
  applyReveal();  // (a cell the URL opened: its detail may have come before the matrix)
}
// The connection, the same banner under the header in every view: no answer (or the server's own error, 5xx), or
// signed out (401: the token not the one serve has now). null: it is back; true when one was shown till now.
export const connLost = e => !!e && (e.status === 0 || e.status === 401);  // (a view's load: then the banner, its data kept)
let outShown = '';
export function outage(e) {
  const html = !e ? ''
    : e.status === 401 ? '<div class="banner err">Signed out (a new token?): reload and enter the token shipyard serve printed, or open the address it printed, with ?token=…; a phone: reload and show a number, or scan a new QR code (Open on a phone, on the computer)</div>'
    : !e.status || e.status >= 500 ? `<div class="banner err">No answer from shipyard serve${e.status ? ` (${esc(e.message)})` : ''}: trying again… <button class="small" data-retry="refresh">Retry now</button></div>`
    : `<div class="banner err">${esc(e.message)}</div>`;
  const was = outShown;
  if (html !== was) $('#conn-banner').innerHTML = outShown = html;  // (the same: not again, for a screen reader)
  return !!was && !html;
}
// Updates: the server says when something changed (server-sent events, /api/events), and the page then fetches
// it; a refresh asked for while one is under way runs once after it. Polled as well, slowly (clocks, a clone's
// files) or, while the events do not come through, every 2.5 s. A hidden page does not listen: it asks for
// its title's counts alone (countHidden).
let refreshing = null, refreshAgain = false, events = null, eventsOk = false, lastRefresh = 0;
export function refreshSoon() {
  if (refreshing) { refreshAgain = true; return; }
  lastRefresh = Date.now();
  refreshing = refresh(true).finally(() => { refreshing = null; if (refreshAgain) { refreshAgain = false; refreshSoon(); } });
}
// A hidden page: what runs and failed, in the browser tab's title, once a minute (/api/counts: small, no machine asked),
// and the notifications of what is new since; nothing else is drawn. No answer, signed out: the title as it is, asked again a minute later
let counting = null;  // (under way: aborted by the state asked for, e.g. shown again)
async function countHidden() {
  if (refreshing) return;
  if (counting) counting.abort();  // (no answer in a minute, a server that hangs: asked anew)
  lastRefresh = Date.now();
  const c = counting = new AbortController();
  seenAnew();
  const a = await api('/api/counts?' + q(notifyAsk()), undefined, {signal: c.signal}).catch(() => null);
  if (counting === c) counting = null;
  if (a && !c.signal.aborted) { countTitle(a.activity, a.ended); notifyCheck(a); }
}
function listen() {
  if (events || document.hidden || typeof EventSource === 'undefined') return;
  events = new EventSource('/api/events');
  events.onmessage = () => { eventsOk = true; refreshSoon(); };
  events.onerror = () => { eventsOk = false; };  // (it connects again by itself; polled meanwhile)
}
function unlisten() { if (events) { events.close(); events = null; eventsOk = false; } }
export function wireLive() {
  document.addEventListener('visibilitychange', () => { if (document.hidden) unlisten(); else { listen(); refreshSoon(); } });
}
export function startLive() {
  refreshSoon();
  listen();
  setInterval(() => {
    const ago = Date.now() - lastRefresh;
    if (document.hidden) { if (ago >= 57000) countHidden(); }  // (under a minute: a browser may run a hidden page's timers once in one)
    else if (ago >= (eventsOk ? 10000 : 2400)) refreshSoon();
  }, 2500);
}
