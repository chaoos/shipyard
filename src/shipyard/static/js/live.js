// Live updates: the state from the server, fetched again when it says something changed. A render a poll or an event
// starts passes {poll: true} (lib/paint.js: it waits while the user types or selects there); one after the user's own
// action passes nothing. The counters outside the painted parts (#rchecked, #build-stale, the nav) are set each time.
import {app} from './app.js';
import {settle} from './builds/actions.js';
import {applyReveal, loadCell, pollLog, renderDetail} from './builds/detail.js';
import {renderConns, renderMatrix} from './builds/matrix.js';
import {cfgLive} from './config/editor.js';
import {cfgData, loadConfig} from './config/list.js';
import {isFailed} from './lib/load.js';
import {setTitles} from './lib/names.js';
import {$, api, esc, q, setHome} from './lib/util.js';
import {countTitle, fromHash, hashOpen, renderHead, renderNav, rseen, seenAnew, syncRoute, view} from './nav.js';
import {loadRun} from './runs/study.js';
export let state = null;

let lastVersion = null, cfgMtime = null;  // (the configuration's files' newest time, as last seen: changed, loaded again)
// The state, whole for Builds; elsewhere light, without the matrix and the builds (the costly part): the last ones kept
// (the nav counts the finished builds not looked at from them), until a build was added or ended, or the configuration
// changed (a code renamed or gone). whole: that one in every view
async function loadState(whole) {
  const ask = light => api('/api/state?' + q({seen: JSON.stringify(rseen || {}), ...(light ? {light: 1} : {limit: app.recentLimit})}));
  const a = await ask(!!state && view !== 'builds' && !whole);
  if (!a.light) return a;
  if (view === 'builds' || a.builds_stamp !== state.builds_stamp || a.config_mtime !== state.config_mtime) return ask(false);  // (Builds: opened meanwhile)
  return {...state, ...a, light: undefined};
}
export async function refresh(poll = false, whole = false) {
  const first = !state;
  if (counting) counting.abort();  // (its counts older than these)
  try { state = await loadState(whole); } catch (e) { outage(e); return; }
  const back = outage(null);  // (back: the view's data again too, what failed meanwhile)
  const was = cfgMtime ?? (cfgData && !isFailed(cfgData) ? cfgData.config_mtime : null);  // (the first: as the configuration shown was read)
  const cfgMoved = was != null && state.config_mtime !== was; cfgMtime = state.config_mtime;
  setHome(state.home); setTitles(state.titles);
  renderConns(); renderHead(state);  // (every view: before the run's and the config's own)
  if (hashOpen) { fromHash(); syncRoute(); }
  renderNav();
  const settled = settle();
  if (view === 'run') return loadRun(back && 'open');
  if (cfgMoved && view === 'config') return cfgLive();  // (changed on disk or in another page)
  if (back && view === 'config' && !app.cfgDirty) return loadConfig(true);
  if (view !== 'builds') return;
  renderMatrix({poll});  // (and Recent)
  if ((settled || first) && app.sel && app.cellData) renderDetail({poll});  // (first: a cell of the URL, drawn before the matrix: Mark as unread)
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
    : e.status === 401 ? '<div class="banner err">Signed out (a new token?): reload and enter the token shipyard serve printed, or open the address it printed, with ?token=…</div>'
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
// A hidden page: what runs and failed, in the browser tab's title, once a minute (/api/counts: small, no machine asked);
// nothing else is drawn. No answer, signed out: the title as it is, asked again a minute later
let counting = null;  // (under way: aborted by the state asked for, e.g. shown again)
async function countHidden() {
  if (refreshing) return;
  if (counting) counting.abort();  // (no answer in a minute, a server that hangs: asked anew)
  lastRefresh = Date.now();
  const c = counting = new AbortController();
  seenAnew();
  const a = await api('/api/counts?' + q({seen: JSON.stringify(rseen || {})}), undefined, {signal: c.signal}).catch(() => null);
  if (counting === c) counting = null;
  if (a && !c.signal.aborted) countTitle(a.activity, a.ended);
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
