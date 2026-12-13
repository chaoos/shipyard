// The header and the hash: the views' tabs and what they say is going on, which view and what in it the URL names
import {app} from './app.js';
import {loadCell, resetLog} from './builds/detail.js';
import {BAD_STATES, isNew, lastDone, renderMatrix, syncSeen} from './builds/matrix.js';
import {cfgChanged} from './config/editor.js';
import {cleanLoad, loadConfig} from './config/list.js';
import {formDirty} from './form/read.js';
import {specSplits} from './lib/filter.js';
import {isFailed} from './lib/load.js';
import {toastError} from './lib/toast.js';
import {$, api, ico} from './lib/util.js';
import {refresh, state} from './live.js';
import {postDirty} from './runs/post.js';
import {loadRun, runBuildSel, runList, runPoints} from './runs/study.js';
import {renderRun} from './runs/view.js';
export let hashOpen = false;
// (the page's own headings: the views, the sections of Builds)
export function wireNavIcons() {
  $('#nav-builds').insertAdjacentHTML('afterbegin', ico('builds'));
  $('#nav-run').insertAdjacentHTML('afterbegin', ico('study'));
  $('#nav-config').insertAdjacentHTML('afterbegin', ico('config'));
  { const [h1, h2] = document.querySelectorAll('#v-builds > h2'); h1.insertAdjacentHTML('afterbegin', ico('builds')); h2.insertAdjacentHTML('afterbegin', ico('recent')); }
}

// a study's runs: when the last of them it was looked at with (open in Runs) finished, in this browser; a study met
// for the first time counts as looked at
const RSEEN_KEY = 'shipyard.seenruns';
export let rseen = null;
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

export function setHash() {
  if (view !== 'builds') return;
  // (code:variant@machine: one reading; a study's build, default[+…]#…: #/build/ID)
  const h = app.sel && app.shownBuild !== null && !/^[\w.\/:-]+$/.test(app.sel.variant) ? `#/build/${app.shownBuild}`
    : app.sel ? `#${app.sel.code}${app.sel.variant !== 'default' ? ':' + app.sel.variant : ''}@${app.sel.machine.replace('%', '%25')}` : ' ';
  history.replaceState(history.state, '', h === ' ' ? location.pathname : h); app.lastHash = location.hash;  // (the entry's number kept)
}
export function fromHash() {
  let h = location.hash.slice(1);
  try { h = decodeURIComponent(h); } catch (e) { /* (a bare % of M%E typed in) */ }
  const c = h.match(/^\/config(?:\/(machines|codes)(?:\/([\w-]+))?)?$/), rm = h.match(/^\/runs?(?:\/([\w.-]+))?$/), bm = h.match(/^\/build\/(\d+)$/);
  let switched = false;  // (another study: the list's highlight and its pane, loading, drawn at once)
  app.revealPending = false;  // (a cell's route sets it: brought into sight once drawn)
  if (bm) {  // (one build, e.g. from a study: its cell, that build shown)
    view = 'builds';
    const id = +bm[1];
    api(`/api/build/${id}`).then(b => {
      app.sel = {code: b.code, machine: b.machine, variant: b.variant}; app.shownBuild = id; resetLog(); app.cellData = null; app.tab = 'log'; app.revealPending = true;
      $('#detail').innerHTML = ''; if (state) renderMatrix(); loadCell();
    }).catch(e => toastError(e, `build ${id}: `));
  } else if (rm) {
    view = 'run';
    if ((rm[1] || null) !== app.runSel) { app.runSel = rm[1] || null; app.runData = null; app.sfScriptCode = null; app.runResTarget = ''; app.runReps = null; app.runPick = null; runPoints.clear(); app.runPtLast = null; runBuildSel.clear(); app.runOn = ''; app.runForm = null; app.runFormFor = undefined; app.runFormDirty = false; app.runFormErr = null; app.runShown = null; if (app.runSel) app.runNew = false; switched = true; }
  } else if (c) {
    view = 'config';
    const was = app.cfgSel;
    app.cfgSel = c[1] ? {kind: c[1], name: c[2] && c[2] !== '_new' ? c[2] : null} : null;
    if (!was || !app.cfgSel || was.kind !== app.cfgSel.kind || was.name !== app.cfgSel.name) app.cfgTab = app.cfgTabNext || 'form';  // (another one: on its Form)
    else if (app.cfgTabNext) app.cfgTab = app.cfgTabNext;
    app.cfgTabNext = null;
  } else {
    view = 'builds';
    let alts = /^[\w.-]+(:[\w.\/:-]+)?@[\w.%\/:-]+$/.test(h) ? specSplits(h) : [];
    // (an older link code@machine:variant: the reading that is a cell, if the matrix is there yet)
    if (alts.length > 1 && state) alts = alts.filter(([c, m, v]) => state.rows.some(r => r.code === c && r.variant === (v || 'default') && r.cells[m])).concat(alts);
    if (alts.length) { const [c, m, v] = alts[alts.length > 1 && !state ? 1 : 0]; app.sel = {code: c, machine: m, variant: v || 'default'}; app.shownBuild = null; resetLog(); app.cellData = null; app.revealPending = true; }
    hashOpen = alts.length > 1 && !state;  // (read again when the matrix is there)
  }
  $('#v-builds').hidden = view !== 'builds';
  $('#v-config').hidden = view !== 'config';
  $('#v-run').hidden = view !== 'run';
  $('#nav-run').classList.toggle('active', view === 'run');
  $('#nav-builds').classList.toggle('active', view === 'builds');
  $('#nav-config').classList.toggle('active', view === 'config');
  if (switched && runList && !isFailed(runList)) renderRun();
  if (view === 'config' && app.cfgSel && app.cfgSel.kind === 'machines' && app.cfgSel.name) cleanLoad(app.cfgSel.name);  // (back: its clean-up as it is now)
  if (state) renderNav();
}

export let view = 'builds';

// leaving what is shown with changes not saved (the configuration's editor, a study's form or post-processing): asked
export const dirtyHere = () => (view === 'config' && cfgChanged()) || (view === 'run' && (formDirty() || postDirty()));
export const canLeave = () => !dirtyHere() || confirm('Discard the changes you have not saved?');

// Back, Forward, a link or a hash typed in. The entries are numbered (state.n): one refused is undone by going back as
// many (Back by Forward, a hash typed in by Back), the entries as they were
function onNavigate() {
  if (app.undoing) {  // (the events of the step refused, then those of the way back: done once there)
    if (location.hash === app.lastHash) { app.undoing = false; app.histN = history.state?.n ?? app.histN; }
    return;
  }
  let n = history.state?.n;
  if (n === undefined) { n = app.histN + 1; history.replaceState({...history.state, n}, ''); }  // (a link, a hash typed in: a new entry)
  if (location.hash === app.lastHash) { app.histN = n; return; }  // (popstate and hashchange of one step; '#' from no hash: a new entry too)
  if (!canLeave()) {
    if (n !== app.histN) { app.undoing = true; history.go(app.histN - n); }
    return;
  }
  app.histN = n; app.lastHash = location.hash; app.cfgDirty = false;  // (discarded: not asked again before it is drawn anew)
  fromHash();
  if (view === 'config') { app.cfgShown = null; loadConfig(); } else if (view === 'run') loadRun(true); else refresh();
}

export function startNav() {
  if (history.state?.n === undefined) history.replaceState({n: 0, ...history.state}, '');
  app.histN = history.state.n;
  fromHash();
  app.lastHash = location.hash;
  window.addEventListener('popstate', onNavigate);
  window.addEventListener('hashchange', onNavigate);
}
