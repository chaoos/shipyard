// A cell's detail: its builds, the build log in parts, stages, chips, warnings and errors, targets and tests
import {app} from '../app.js';
import {lookBuild} from '../attention.js';
import {explainHtml} from '../config/explain.js';
import {buildBadge, versionRef} from '../history.js';
import {lnWidth, logAppend, logChunks, logFollow, logLine, logOptsHtml, logPlace, logPreCls, logTo, scriptView, textView} from '../lib/log.js';
import {askingHtml, loadingHtml, noAnswerHtml} from '../lib/load.js';
import {ANSI, fmtLog, readPart, wholeLines} from '../lib/logline.js';
import {toastError} from '../lib/toast.js';
import {$, ACTIVE, KIND, STAGE_ICON, ago, agoT, agoTip, api, asBtn, badge, closeBtn, dur, esc, fmtBytes, fmtLeft, fmtMem, ico, kindOf, pathCopy, q, shaText} from '../lib/util.js';
import {openedElsehow, tabsHtml} from '../lib/keys.js';
import {buildMsgT, cT, nameHtml, reasonText, tT, targetHtml} from '../lib/names.js';
import {paint} from '../lib/paint.js';
import {isPhone, oneWindow} from '../lib/phone.js';
import {parseRoute} from '../lib/route.js';
import {reveal, revealSel} from '../lib/reveal.js';
import {combo, comboHtml, comboRender} from '../lib/widgets.js';
import {state} from '../live.js';
import {setTitle, shownHash, syncRoute, view} from '../nav.js';
import {instancesHtml} from '../runs/study.js';
import {cellKey, pend, runTests, settle, stage} from './actions.js';
import {lastDone, matrixCell, remoteDetail, renderMatrix} from './matrix.js';
let logOffset = 0, logBusy = false;
let logWait = null, logErr = null;  // (a running build's log asked of its machine, for a while: {id, on, since}; what that said: {id, e})
// The log of the shown build, split at shipyard's markers into its phases: prep (checkout, clean, environment),
// configure ([shipyard] configure (…)) and build ([shipyard] build). logPane: the part chosen (null: the current one).
const PANES = [['prep', 'Preparation'], ['configure', 'Configure'], ['build', 'Build'], ['install', 'Install'], ['test', 'Test']];
const emptyLog = () => ({prep: '', configure: '', build: '', install: '', test: ''});
let logHtml = emptyLog(), logPending = '', logNote = '', shownPane = null;
export let logPhase = 'prep';
// While a log is loading (the first read, from the machine for a running build, and a long log in chunks),
// the log area says so, and the parts show once it caught up: logLoading = {size} or null.
let logLoading = {size: null};
// Each part of the log has versions of its own: a part the shown job did not run (Build alone: no configure)
// shows the last job before it that ran it, and older versions can be chosen (partVer). otherLogs: those parts,
// loaded from the server ({html, pending, offset, size, busy, ansi, day}, by "id:part").
export let partVer = {};
let otherLogs = {};
function partSource(p) {
  const d = app.cellData || {builds: []}, b = d.builds.find(x => x.id === app.shownBuild);
  if (!b) return null;
  if (partVer[p] && partVer[p] !== app.shownBuild && d.builds.some(x => x.id === partVer[p])) return partVer[p];
  if (p === 'prep' || logHtml[p].trim() || (b.sections && b.sections.includes(p))) return b.id;
  const before = d.builds.find(x => x.id < b.id && x.sections && x.sections.includes(p));
  return before ? before.id : null;
}
// A part is outdated when a job after it (up to the shown one) ran an earlier stage, or cleaned: e.g. the build
// part after a Configure, which it did not run on. (The shown job: also the parts it ran so far.)
const STAGE_ORDER = {configure: 1, build: 2, install: 3, test: 4};
const partsOf = j => [...new Set([...(j.sections || []), ...(j.id === app.shownBuild ? Object.keys(logHtml).filter(k => logHtml[k].trim()) : [])])];
// what a later job changed, said once: "configure 34 (configured again)", "update 40 (configured and built again)"
function oldText(o) {
  const what = o.why === 'cleaned' ? 'removed the build directory'
    : o.why.split(', ').map(q => ({configure: 'configured', build: 'built', install: 'installed'}[q])).join(' and ') + ' again';
  return `${kindOf(o.job)} ${o.job.id} ${what} after it`;
}
// (the cell's answer, or while it is loading the last one there is: what its stages are drawn from)
const cellShown = () => app.cellData || (app.sel && app.cellKept.get(cellKey(app.sel))) || null;
function outdated(p, src, upto = app.shownBuild) {
  if (!STAGE_ORDER[p] || src === null || !cellShown()) return null;
  for (const j of cellShown().builds) {  // (newest first)
    if (j.id > upto || j.id <= src || (ACTIVE.includes(j.state) && j.id !== app.shownBuild)) continue;  // (the shown one: as far as it got)
    if (j.kind === 'clean' && j.state === 'done') return {job: j, why: 'cleaned'};
    const before = partsOf(j).filter(q => STAGE_ORDER[q] && STAGE_ORDER[q] < STAGE_ORDER[p]);
    if (before.length) return {job: j, why: before.join(', ')};
  }
  return null;
}
// The stage buttons: an icon, and how the stage stands now: ✓ its last run succeeded and nothing ran before
// it since, ✗ it failed (tests: some failed), ⚠ outdated by a later earlier stage, ● running; none: never ran.
function stageStatus(p) {
  const bs = cellShown() ? cellShown().builds : [];
  const run = bs.find(x => x.state === 'running' && x.progress && x.progress.phase === p);
  if (run) return {mark: 'run', sign: '●', tip: `${kindOf(run)} ${run.id}: running`};
  const src = bs.find(x => !ACTIVE.includes(x.state) && x.sections && x.sections.includes(p));
  if (!src) return null;
  const when = `${kindOf(src)} ${src.id}, ${agoTip(src.finished)}`;
  if (src.state !== 'done' && src.phase === p) return {mark: 'bad', sign: '✗', tip: `${p} ${src.state === 'cancelled' ? 'cancelled' : 'failed'} (${when})`};
  if (p === 'test' && src.tests && (src.tests.exit !== 0 || src.tests.failed))
    return {mark: 'bad', sign: '✗', tip: `${src.tests.failed ? `${src.tests.failed} of ${src.tests.total} tests failed` : 'tests failed'} (${when})`};
  const old = outdated(p, src.id, Infinity);
  if (!old && p === 'build' && src.target) return {mark: 'part', sign: '◐', tip: `only ${src.target} built (${when}): Build builds all`};
  if (old) return {mark: 'old', sign: '⚠', tip: `ran (${when}), but is not up to date: ${oldText(old)}`};
  return {mark: 'ok', sign: '✓', tip: `${p === 'test' && src.tests && src.tests.total != null ? src.tests.total + ' tests passed' : 'succeeded'} (${when})`};
}
function stageLabel(name, label, part) {
  const st = part ? stageStatus(part) : null;
  return `${STAGE_ICON[name]}${label}${st ? `<span class="sm ${st.mark}" title="${esc(st.tip)}">${st.sign}</span>` : ''}`;
}
const partVersions = p => (app.cellData ? app.cellData.builds : []).filter(x => (x.sections && x.sections.includes(p)) || (x.id === app.shownBuild && logHtml[p].trim()));
async function loadOther(id, p) {
  const k = id + ':' + p, o = otherLogs[k] = otherLogs[k] || {html: '', pending: '', offset: 0, size: null, busy: false, ansi: {}, day: {}};
  if (o.busy || (o.size !== null && o.offset >= o.size)) return;
  o.busy = true;
  try { await readPart(o, `/api/build/${id}/log?part=${p}`); } catch (e) { o.error = e.message; }
  o.busy = false;
  renderDetail();
}

// its log asked of its machine (a running build's), or what that said, above the log as far as it came
const buildLogAskHtml = b => logWait && logWait.id === b.id ? askingHtml(logWait.on, logWait.since) : logErr && logErr.id === b.id ? noAnswerHtml(logErr.e, 'buildlog') : '';
export function resetLog() {
  logOffset = 0; logLoading = {size: null}; logHtml = emptyLog(); logPhase = 'prep'; logPending = ''; app.logPane = null; logNote = ''; app.ansiState = {}; app.tsDays = {};
  partVer = {}; logHit = null;
  const pre = $('#logpre'); if (pre) pre.innerHTML = '';
}
const paneNow = () => app.logPane || logPhase;
// The line of the log gone to (a row of Warnings & errors, '✖ first error'): {build, part, src: the job it is of, at: its
// number in the part, from 0, there: scrolled to it (once), page: the page too}; marked as long as that part is shown
let logHit = null;
export function showLogLine(part, at) {
  if (app.tab !== 'log' && $('#detail').contains(document.activeElement)) document.activeElement.blur();  // (its row is gone: not on '✖ first error', the same line's)
  app.tab = 'log'; app.logPane = part;
  logHit = {build: app.shownBuild, part, src: partSource(part), at, there: false, page: false};
  renderDetail();
}
const onLine = el => { el.tabIndex = -1; el.dataset.k = 'hit'; el.focus({preventScroll: true}); };
function logGoto(pre, hit, held) {  // (held: the focus was on it, before it was drawn anew)
  const el = logLine(pre, hit.at);
  if (!el) return;  // (not loaded yet: at the next draw)
  for (const e of pre.querySelectorAll('.ll.hit')) if (e !== el) e.classList.remove('hit');
  el.classList.add('hit');
  if (held) onLine(el);
  if (hit.there) return;
  if (!hit.page) { hit.page = true; pre.scrollIntoView({block: 'nearest'}); }  // (the page, once; first: only the blocks in sight are drawn)
  logTo(pre, {at: hit.at, off: pre.clientHeight / 3}, () => {
    hit.there = true;
    if (!document.activeElement || document.activeElement === document.body) onLine(el);  // (the row it was opened from is gone: Tab goes on from the line)
  });
}
const hitShown = pane => !!logHit && app.tab === 'log' && logHit.build === app.shownBuild && logHit.part === pane && logHit.src === partSource(pane);
// '✖ first error' of a part shown in the Log tab (src: the finished job it is of)
function firstErrorBtn(src, part) {
  const n = partCounts(part);
  if (!src || ACTIVE.includes(src.state) || (n && !n[1])) return '';
  const at = ((diagOf(src.id) || {}).items || []).filter(x => x.kind === 'error' && (x.phase || 'build') === part && x.at != null).map(x => x.at);
  return at.length ? ` <button class="small" data-logat="${Math.min(...at)}" data-part="${part}" title="go to the first error of this part (all of them: Warnings & errors)">✖ first error</button>` : '';
}
// The part shown as text, and the whole log (src: the job it is of); where it is, of the job shown: here, or while it
// runs on its machine
function logFileRow(src, part, b, full) {
  if (!src || ['queued', 'starting'].includes(src.state)) return '';  // (no log yet)
  const url = `/api/build/${src.id}/log.txt`, of = src.id === b.id ? '' : ` of ${kindOf(src)} ${src.id}`;
  const where = src.id !== b.id || !full ? '' : !ACTIVE.includes(b.state) ? pathCopy(full.log_file, 'the path of the log here')
    : full.jobdir ? `on ${esc(tT(app.sel.machine))}: ${pathCopy(full.jobdir + '/log', 'the path of the log on the machine')}` : '';
  const links = oneWindow() ? '' : `<a href="${url}?part=${part}" target="_blank" title="the ${part} part${of}, without colours (a new tab)">this part</a> · <a href="${url}" target="_blank" title="the whole log${of}, without colours (a new tab)">all</a> · `;  // (a phone's app has no other tab)
  return `<div class="meta logfile">as text: ${links}<code>shipyard log ${src.id} -p ${part}</code>${where ? ' · ' + where : ''}</div>`;
}

// progress of a running build (from its log: cmake [ 48%], ninja [12/400]; the server estimates the time left)
// memory of a running build's processes (with the machine's: free of total, red when little is left)
export function memText(p, long) {
  const m = p && p.mem;
  if (!m) return '';
  const low = m.total && m.avail < 0.1 * m.total;
  return `<span class="mem${low ? ' low' : ''}" title="resident memory of the build's ${m.procs} processes (peak ${fmtMem(m.peak)}); the machine: ${fmtMem(m.avail)} of ${fmtMem(m.total)} available">`
    + `${fmtMem(m.rss)}` + (long ? ` in ${m.procs} processes · peak ${fmtMem(m.peak)} · machine: ${fmtMem(m.avail)} of ${fmtMem(m.total)} free` : '') + '</span>';
}
// the build type (CMAKE_BUILD_TYPE) of a cell: as built, and what the next build configures with if that differs
export function btChip(bt, built) {
  if (!bt || (!bt.built && !bt.next)) return '';
  if ((built || bt.built) && (bt.next || null) !== (bt.built || null))
    return `<span class="bt change" title="built as ${esc(bt.built || '(none)')}; the next build configures as ${esc(bt.next || '(none)')}">${esc(bt.built || '–')} → ${esc(bt.next || '–')}</span>`;
  return `<span class="bt" title="CMAKE_BUILD_TYPE">${esc(bt.built || bt.next)}</span>`;
}
// the result of a build's tests (its own test step, or the latest test run of it)
export function testChip(t, run) {
  if (!t) return '';
  const total = t.total != null ? t.total : null, ok = t.exit === 0 && !t.failed;
  const title = (ok ? (total != null ? `${total} tests passed` : 'tests passed') : t.failed ? `${t.failed} of ${total} tests failed` : `tests failed (exit code ${t.exit})`)
    + (t.failed_tests && t.failed_tests.length ? ': ' + t.failed_tests.map(f => f.name).join(', ') : '') + (run ? ` (${t.kind === 'test' ? 'test run' : 'build'} ${t.run})` : '');
  return `<span class="wn ${ok ? 'zero' : 'err'}" title="${esc(title)}">${ok ? '✓' : '✗'} ${ok ? (total != null ? total : 'tests') : t.failed ? `${t.failed}/${total}` : 'tests'}</span>`;
}
// compiler warnings and errors of a build: distinct ones (same file, line and message), new since the previous
// successful build; while it runs, the warning and error lines so far
export function warnChip(b, zero) {
  if (!b) return '';
  const live = b.progress && b.progress.counts;
  if (live) return (live.errors ? `<span class="wn err" title="error lines so far">✖ ${live.errors}</span> ` : '')
    + (live.warnings ? `<span class="wn" title="warning lines so far">⚠ ${live.warnings}</span>` : '');
  if (b.warnings == null) return '';
  const e = b.errors ? `<span class="wn err" title="${b.errors} distinct compiler errors">✖ ${b.errors}</span> ` : '';
  if (!b.warnings) return e + (zero && !b.errors ? '<span class="wn zero" title="no compiler warnings">⚠ 0</span>' : '');
  return e + `<span class="wn" title="${b.warnings} distinct compiler warnings (${b.warnings_total} warning lines)${b.warnings_new ? `, ${b.warnings_new} new since the previous successful build` : ''}${b.cmake_warnings ? `; ${b.cmake_warnings} CMake warnings` : ''}">⚠ ${b.warnings}${b.warnings_new ? ` · ${b.warnings_new} new` : ''}</span>`;
}
export function progText(p) {
  if (!p) return '';
  if (p.phase === 'configure') return 'configuring';
  if (p.phase === 'install') return 'installing';
  if (p.phase === 'test') return p.total ? `testing ${p.done}/${p.total}` : 'testing';
  if (p.pct === undefined) return 'building';
  return `${Math.floor(p.pct)}%` + (p.total ? ` (${p.done}/${p.total})` : '') + (p.eta != null ? ` · ${p.eta < 60 ? '' : '~'}${fmtLeft(p.eta)} left` : '');
}
export function progBar(p) {
  if (!p) return '';
  const busy = p.pct === undefined;
  return `<div class="pbar${busy ? ' busy' : ''}"><div style="width:${busy ? 30 : p.pct}%"></div></div>`;
}
// --- detail of a cell ---------------------------------------------------------------------------------
// the build a cell opens on: the one running, rather than one that waits; else its newest (a route without a build)
export const defaultBuild = d => (d && (d.builds.find(x => x.state === 'running' || x.state === 'starting') || d.builds[0])) || null;
// A cell opened (id: that build of it): its header, its buttons off and 'loading…' at once, then its data. hash: the
// URL too (a new entry when opened anew); tab: the one it opens on; show: where to bring it into sight (else as a
// click: a matrix cell was in sight to be clicked, a Recent row's maybe off to the side)
export async function openCell(next, id = null, {hash = true, tab = 'log', show = null} = {}) {
  const fresh = !(app.sel && q(app.sel) === q(next)) || !!id;
  app.sel = next; app.buildWait = null; openedElsehow('detail');  // (a click says from where: actions.js)
  if (fresh) { app.shownBuild = id; resetLog(); app.cellData = null; app.tab = tab; }
  app.reveal = show || (fresh ? {key: cellKey(next), block: 'nearest', cell: !!id} : null);
  if (hash) syncRoute({push: fresh});
  if (state) renderMatrix();
  if (fresh) renderDetail();
  await loadCell();
}
export async function loadCell({poll = false} = {}) {
  if (!app.sel) return;
  let next, insts = null, got;
  const asked = q(app.sel), here = () => app.sel && q(app.sel) === asked;  // (another cell chosen meanwhile, e.g. #/build/ID: this answer is not its)
  // (its study builds: asked for beside it when the matrix knows it has some, else once it says so (a study's build, whose
  // cell is not in the matrix); drawn when they are in, the cell not waiting for them: the last known meanwhile)
  const askInsts = () => insts ||= api('/api/instances?' + asked).then(r => r.instances, () => []).then(x => (got = x));
  const mc = matrixCell(app.sel);
  if (mc && mc.instances) askInsts();
  try { next = await api('/api/cell?' + asked); } catch (e) {
    if (!here()) return;
    app.cellData = {failed: e, builds: [], cell: null};  // (404: no such cell, nothing built in it either)
    renderDetail({poll});
    applyReveal();
    return;
  }
  if (!here()) return;
  const before = app.cellData && !app.cellData.failed ? app.cellData : app.cellKept.get(cellKey(app.sel));
  if (insts || (next.cell && next.cell.instances)) {
    askInsts();
    next.instances = got !== undefined ? got : before ? before.instances : undefined;
    if (got === undefined) insts.then(x => {
      if (app.cellData !== next || JSON.stringify(x) === JSON.stringify(next.instances)) return;
      next.instances = x; renderDetail({poll: true});
    });
  }
  const same = app.cellData && $('#detail .detail') && JSON.stringify(next) === JSON.stringify({...app.cellData, full: undefined});
  if (app.cellData && app.cellData.full) next.full = app.cellData.full;
  app.cellData = next;
  keepCell(cellKey(app.sel), next);
  if (settle()) renderMatrix({poll});
  else if (same && app.shownBuild !== null) { if (app.tab === 'log') pollLog(); return; }  // (nothing of this cell changed: no redraw)
  if (app.shownBuild === null || !app.cellData.builds.some(b => b.id === app.shownBuild)) {
    const b = defaultBuild(app.cellData);
    if (b && b.id !== app.shownBuild) { app.shownBuild = b.id; resetLog(); }
  }
  // (the URL: the build shown, now that the cell's are known: the one it opens on, e.g. a Recent row's newest or after
  // an Update, its cell's route; not when it names another meanwhile, e.g. a #/build/ID being looked up)
  const r = parseRoute(location.hash);
  if (view === 'builds' && r.view === 'builds' && (r.build !== null ? next.builds.some(x => x.id === r.build) : !!r.cell)) syncRoute();
  renderDetail({poll});
  applyReveal();
}
// The last answers of the CELLS_KEPT cells seen last (app.cellKept): shown at once on coming back, till the new one is in
const CELLS_KEPT = 8;
function keepCell(key, d) {
  app.cellKept.delete(key);
  app.cellKept.set(key, d);
  for (const k of [...app.cellKept.keys()].slice(0, -CELLS_KEPT)) app.cellKept.delete(k);
}
// the cell opened (app.reveal), once the matrix and its detail are drawn, loaded: the cell in the matrix's sight, the
// detail below the header; once. Another cell chosen meanwhile: dropped
export function applyReveal() {
  const r = app.reveal;
  if (!r || view !== 'builds' || !state || !state.rows) return;
  if (!app.sel || cellKey(app.sel) !== r.key) { app.reveal = null; return; }
  if (!app.cellData || !$('#detail .detail')) return;  // (loading: its detail grows yet)
  app.reveal = null;
  if (r.cell) revealSel();
  reveal($('#detail'), {block: r.block});
}

const paneTabs = (items, pane, more = '') => tabsHtml(items, pane, 'pane', {cls: 'segs' + more, label: 'The part'});  // (of the log, of the warnings)
export function renderDetail({poll = false} = {}) {
  setTitle();
  // (a phone: it has the screen, what else Builds has is not shown: css/phone.css .cellon; its first line goes back to the matrix)
  const back = isPhone() ? '<div class="dback"><button type="button" data-do="close">‹ Builds</button></div>' : '';
  $('#v-builds').classList.toggle('cellon', !!app.sel || app.buildWait !== null);
  if (!app.sel) { paint($('#detail'), app.buildWait !== null ? `<div class="detail">${back}${loadingHtml(`build ${app.buildWait}`)}</div>` : ''); return; }  // (#/build/ID: its cell looked up)
  // loading; failed: could not load it (404: no such cell, and no builds); gone: what it was asked for is not in the
  // configuration (its builds are shown); dead: either, why nothing can be done with it
  const loading = !app.cellData, failed = app.cellData && app.cellData.failed;
  const gone = (app.cellData && app.cellData.gone) || (failed && failed.status === 404 ? failed.message : null);
  const dead = gone || (failed ? 'not loaded: ' + failed.message : null);
  // (loading: the last answer of it there is, else what the matrix knows of it; each part says it is loading)
  const ck = cellKey(app.sel), was = loading ? app.cellKept.get(ck) : null;
  const d = app.cellData && !failed ? app.cellData : was || {builds: []}, c = d.cell || (loading ? matrixCell(app.sel) : null);
  const b = d.builds.find(x => x.id === (loading && app.shownBuild === null ? (defaultBuild(d) || {}).id : app.shownBuild));
  if (!loading && !failed && view === 'builds') lookBuild(b);  // (its log shown: looked at, out of Needs attention)
  // the build whose warnings and errors count: for a test run (nothing compiled) the build it tested
  const wb = b && b.kind === 'test' && b.tests_of
    ? d.builds.find(x => x.id === b.tests_of) || {id: b.tests_of, state: 'done', kind: 'build'} : b;
  const active = loading ? [] : d.builds.filter(x => ACTIVE.includes(x.state));
  // the job buttons: with jobs of it queued or running, a click queues one more after them (they run in order);
  // a stage that cannot run says why; the one clicked pulses until its job shows
  const pb = pend.get('build:' + ck);
  const bbtn = (name, cls, title, label, why) => `<button class="${cls}${pb && pb.btn === name ? ' busy' : ''}" data-do="${name}"
    title="${esc(why || title)}${active.length && !why ? ' (queued after the jobs before it)' : ''}" ${pb || why ? 'disabled' : ''}>${label}</button>`;
  const why = k => dead || (c && c.stages ? c.stages[k] : 'loading');
  const pane = paneNow();
  const place = $('#logpre') && app.tab === 'log' && shownPane === pane ? logPlace($('#logpre')) : null;
  let body = '';
  if (loading) body = loadingHtml(PART_OF[app.tab] || 'the build');
  else if (app.tab === 'log' && b && logLoading) {
    const where = b.state === 'running' ? ` from ${esc(tT(app.sel.machine))}` : '';
    const prog = logLoading.size ? ` · ${fmtBytes(logOffset)} of ${fmtBytes(logLoading.size)}` : '';
    body = `${paneTabs(PANES.map(([p, l]) => [p, l, '', 'empty']), null, ' loading')}
      <pre class="log loadlog"><span class="pulse">Loading the log of ${kindOf(b)} ${b.id}${where}…${prog}</span></pre>`;
  } else if (app.tab === 'log') {
    const label = (p, l) => {
      const note = p === 'configure' && !logHtml.configure.trim() ? (logNote || (b && b.configured === 'skipped' ? 'skipped' : '')) : '';
      const src = partSource(p), other = src !== null && src !== b.id, old = outdated(p, src);
      const empty = !logHtml[p].trim() && !note && !other;
      const tip = p === logPhase && b && ACTIVE.includes(b.state) ? 'running now'
        : (other ? `from ${kindOf(d.builds.find(x => x.id === src))} ${src}` : '') + (old ? `${other ? '; ' : ''}not up to date: ${oldText(old)}` : '');
      return [p, `${l}${other ? ` <span class="meta">· ${src}</span>` : note ? ` <span class="meta">(${note})</span>` : ''}${old ? ' <span class="oldmark">⚠</span>' : ''}${p === logPhase && b && ACTIVE.includes(b.state) ? ' <span class="live">●</span>' : ''}`, tip, `${empty ? 'empty' : ''}${old ? ' old' : ''}`];
    };
    // the part shown: this job's, or the version of another job (the last one that ran it, or the one chosen)
    const src = partSource(pane), srcJob = d.builds.find(x => x.id === src), vers = partVersions(pane);
    let text = logHtml[pane], from = '';
    if (src !== null && src !== b.id) {
      const o = otherLogs[src + ':' + pane];
      if (!o || o.size === null || o.busy) { loadOther(src, pane); text = `<span class="pulse">Loading the ${pane} part of ${kindOf(srcJob)} ${src}…</span>`; }
      else text = o.error ? `<span class="cellerr">${esc(buildMsgT(o.error))}</span>` : o.html;
      from = `${kindOf(srcJob)} ${src}, ${agoT(srcJob.finished || srcJob.started)}` + (partVer[pane] ? '' : ` — ${kindOf(b)} ${b.id} did not run this part${pane === 'configure' && b.configured === 'skipped' ? ' (nothing had changed)' : ''}`);  // (HTML)
    }
    const old = outdated(pane, src);
    const oldNote = old ? `<div class="partold">⚠ Not up to date: ${esc(oldText(old))}, so this ${pane} part ${pane === 'test' ? 'did not test' : 'did not run on'} what is there now. ${pane === 'build' ? 'Build' : pane === 'install' ? 'Install' : pane === 'test' ? 'Test' : 'Configure'} (or Update) runs it again.</div>` : '';
    const verSel = vers.length > 1 || (src !== null && src !== b.id)
      ? `<div class="partver meta">${from ? `<span>${from}</span>` : `<span>this ${kindOf(b)}'s</span>`}
          <select data-partver="${pane}" title="the ${pane} part of other jobs">${vers.map(x => `<option value="${x.id}" ${x.id === src ? 'selected' : ''}>${kindOf(x)} ${x.id} · ${ago(x.finished || x.started || x.queued)}${x.id === b.id ? ' (this one)' : ''}</option>`).join('')}</select></div>` : '';
    const failed = b && b.tests && b.tests.failed_tests && b.tests.failed_tests.length && pane === 'test'
      ? `<div class="cellerr" style="margin-bottom:6px">failed: ${b.tests.failed_tests.map(f => `<code>${esc(f.name)}</code> (${esc(f.why)})`).join(', ')}</div>` : '';
    body = b ? `${paneTabs(PANES.map(([p, l]) => label(p, l)), pane)}${firstErrorBtn(srcJob, pane)}${logFileRow(srcJob, pane, b, d.full && d.full.id === b.id ? d.full : null)}${failed}${verSel}${oldNote}
      ${buildLogAskHtml(b)}<div class="logbox">${logOptsHtml('cs')}<pre class="${logPreCls('cs')}" id="logpre" data-logv="cs">${text ? logChunks(text) : (pane === 'configure' && (logNote || b.configured === 'skipped') ? '<span class="meta">The configure step did not run: ' + (logNote === 'none' ? 'the code has none.' : 'nothing had changed since the last one (Configure runs it anyway).') + '</span>' : '')}</pre></div>`
      : '<p class="meta">Never built.</p>';
  }
  else if (['env', 'configure', 'build', 'install', 'test'].includes(app.tab)) {
    const rec = b && b.id ? (d.full && d.full.id === b.id ? d.full : null) : null;
    const k = app.tab + '_sh', file = app.tab + '.sh';
    const text = rec ? rec[k] : d.preview ? d.preview[k] : '';
    const ran = rec && app.tab === 'configure' && rec.configure_sh ? ({ran: ' It ran in this build.', skipped: ' It was skipped in this build (nothing had changed since the last one).'}[rec.configured] || '') : '';
    body = (rec ? `<p class="meta">as used by build ${rec.id}${rec.wrapper ? `, run inside <code>${esc(rec.wrapper)}</code>` : ''}; written next to the build as <code>${file}</code>.${ran}</p>`
                : `<p class="meta">as the next build would run it${d.preview && d.preview.wrapper ? `, inside <code>${esc(d.preview.wrapper)}</code>` : ''}</p>`)
      + (d.error && !rec ? `<div class="banner err">${esc(buildMsgT(d.error))}</div>` : '')
      + (['configure', 'install', 'test'].includes(app.tab) && !text && !(d.error && !rec)
         ? `<p class="meta">${{configure: 'No configure step (a code without one, e.g. plain make, builds right away).', install: 'No install step.',
                              test: rec ? 'This build did not run tests.' : 'No test step.'}[app.tab]}</p>` : scriptView(text || ''));
  } else if (app.tab === 'conflog') {
    body = b ? confLogHtml(b) : '<p class="meta">Never built.</p>';
  } else if (app.tab === 'why') {
    body = d.error ? `<div class="banner err">${esc(buildMsgT(d.error))}</div>`
      : d.preview && d.preview.explain ? `<p class="meta">How the commands of the next build come about, with the configuration as it is now (edit it under Config: the code's <b>Commands</b> shows them as you type)</p>` + explainHtml(d.preview.explain, {code: app.sel.code, cell: true}) : '';
  } else if (app.tab === 'warn') {
    body = b ? diagParts(b) : '<p class="meta">Never built.</p>';
  } else if (app.tab === 'next') {
    body = d.error ? `<div class="banner err">${esc(buildMsgT(d.error))}</div>` : `<p class="meta">env.sh</p>${scriptView(d.preview.env_sh)}${d.preview.configure_sh ? `<p class="meta">configure.sh (runs when it, the environment or the wrapper changed since the last one, or with Configure)</p>${scriptView(d.preview.configure_sh)}` : ''}<p class="meta">build.sh</p>${scriptView(d.preview.build_sh)}`
      + (d.preview.install_sh ? `<p class="meta">install.sh</p>${scriptView(d.preview.install_sh)}` : '')
      + (d.preview.test_sh ? `<p class="meta">test.sh (with Test, or on every update with test on build${d.preview.test_wrapper ? `; inside <code>${esc(d.preview.test_wrapper)}</code>` : ''})</p>${scriptView(d.preview.test_sh)}` : '');
  } else if (app.tab === 'fp') {
    const rec = d.full && b && d.full.id === b.id ? d.full : null;
    const chk = c && c.check;
    body = `<p class="meta">What build ${b ? b.id : '–'} was made with (after loading its environment). <b>Check</b> compares it with the machine now.</p>
      ${chk ? `<p>${chk.diff ? badge('stale') + ' the environment changed' : badge('up to date') + ' the environment is the same'} <span class="meta">(checked ${agoT(chk.at)})</span></p>
        ${chk.diff ? `<pre class="diff">${chk.diff.split('\n').map(l => `<span class="${l[0] === '+' ? 'add' : 'del'}">${esc(l)}</span>`).join('\n')}</pre><p></p>` : ''}` : ''}
      <pre>${esc(rec ? rec.fingerprint || '(none recorded)' : '')}</pre>`;
  }
  // (what it was built against, made from: on every tab; again as it starts and ends: where its log is)
  if (!loading && b && (!d.full || d.full.id !== b.id || d.full.asked !== b.state)) loadFull(b.id, b.state);
  const deps = (d.full && b && d.full.id === b.id && Object.keys(d.full.deps || {}).length
    ? `<div class="meta">built against ${Object.entries(d.full.deps).map(([k, v]) => `${nameHtml('codes', k)} (build ${v})`).join(', ')}</div>` : '')
    + (d.full && b && d.full.id === b.id && (d.full.settings || []).length
    ? `<div class="meta" title="The settings (configuration) it was made from: each a version in its history">made from ${d.full.settings.map(s => versionRef(s, `${{code: 'code', machine: 'machine', needs: 'needs'}[s.role]} ${s.title || s.shown}`)).join(', ')}</div>` : '');
  const held = !!document.activeElement && document.activeElement.matches('#logpre .ll.hit');
  const wrote = paint($('#detail'), `<div class="detail">${back}
    <div class="row"><h3>${ico('code', 'code')}${nameHtml('codes', app.sel.code)}<span class="dsep">@</span>${ico(app.sel.machine.includes('%') ? 'env' : 'machine', 'machine')}${targetHtml(app.sel.machine)}${app.sel.variant !== 'default' ? `<span class="dsep">:</span>${ico('variant', 'variant')}${esc(app.sel.variant)}` : ''}</h3>${gone ? '<span class="badge s-gone">gone</span>' : c ? buildBadge(c.state, app.sel.code, app.sel.machine, app.sel.variant, c.reasons) : ''}${c && c.partial ? `<span class="partchip" title="build ${c.partial.id} (${esc(agoTip(c.partial.finished))}) built only these targets${c.ok ? `, after build ${c.ok.id} of all` : '; nothing else is built'}: a test run tests the build directory as it is; Update builds all"><span class="mono">${esc(c.partial.target)}</span> built only</span>` : ''}
      ${c && c.reasons.length ? `<span class="reasons">${c.reasons.map(r => esc(reasonText(r))).join(', ')}</span>` : ''}
      <span style="margin-left:auto" class="row">
        ${bbtn('update', 'primary', 'Update: ' + (c && c.plan ? c.plan : 'what is needed'), stageLabel('update', 'Update'), dead || (c && c.stages ? c.stages.update : 'loading'))}
        <span class="stages">${bbtn('configure', '', 'Configure: run the configure step (even if nothing changed), nothing else', stageLabel('configure', 'Configure', 'configure'), why('configure'))}${bbtn('compile', '', 'Build: run the build step only (no configure, no install, not the codes it needs), with the code as it is now', stageLabel('compile', 'Build', 'build'), why('compile'))}${bbtn('install', '', 'Install: run the install step only, of what is built', stageLabel('install', 'Install', 'install'), why('install'))}${bbtn('test', '', 'Test: run the tests against what is built (nothing rebuilt)', stageLabel('test', 'Test', 'test'), why('test'))}${bbtn('clean', 'danger', "Clean: remove the build directory (and untracked files in shipyard's checkout); the install prefix too, if you choose", stageLabel('clean', 'Clean'), why('clean'))}</span>
        <button data-do="check" class="${pend.has('check:' + ck) ? 'busy' : ''}" ${pend.has('check:' + ck) || dead || !c ? 'disabled' : ''} title="${esc(dead || (c ? 'Compare the environment on the machine now with the one of the last build' : 'loading'))}">${pend.has('check:' + ck) ? 'Checking…' : 'Check environment'}</button>
        ${active.length || pend.has('cancel:' + ck) ? `<button data-do="cancel" class="${pend.has('cancel:' + ck) ? 'busy' : ''}" ${pend.has('cancel:' + ck) ? 'disabled' : ''}>${pend.has('cancel:' + ck) ? 'Cancelling…' : `Cancel${active.length > 1 ? ' all' : ''}`}</button>` : ''}
        ${back ? '' : closeBtn('data-do="close"', 'Close', '', 'Close (Esc)')}</span></div>
    ${gone ? `<div class="banner err">${esc(buildMsgT(gone))}</div>` : failed ? `<div class="banner err">Could not load it: ${esc(failed.message)} <button class="small" data-do="reload">Try again</button></div>`
      : c && c.error ? `<div class="banner err">${esc(buildMsgT(c.error))} (<a href="#/config/codes/${esc(app.sel.code)}">edit</a>)</div>` : ''}
    ${c && c.local && !c.local.error ? `<div class="meta">${c.local.checked_out === false ? (c.local.sha.startsWith(c.local.branch) ? 'commit' : 'branch ' + esc(c.local.branch)) + ' of the local clone' : c.local.current ? 'current state of the local clone' : 'local clone'}: <span class="mono">${shaText(c.local)}</span> — ${esc(c.local.subject)}</div>` : ''}
    ${gone ? '' : loading && !d.remote ? remoteSign() : remoteDetail(d.remote)}
    ${active.length ? `<div class="queue">jobs: ${active.slice().sort((x, y) => x.id - y.id).map(x => `<span class="kind">${kindOf(x)}</span> ${x.id} (${esc(x.state)})`).join(' → ')}</div>` : ''}
    ${b ? `<div class="meta">${b.kind === 'test' ? `test run ${b.id} (of build ${b.tests_of || '…'})${b.target ? ` of <b class="mono">${esc(b.target)}</b> only` : ''}` : b.target ? `${KIND[b.kind || 'build']} ${b.id} of <b class="mono">${esc(b.target)}</b> only` : `${kindOf(b)} ${b.id}`}: ${badge(b.state)}${b.tests ? ' ' + testChip(b.tests) : ''} <span class="mono">${shaText(b)}</span> — ${esc(b.subject || '')} · ${agoT(b.finished || b.started || b.queued)}${b.started ? ' · took ' + dur(b) : ''}${b.node ? ' · on ' + esc(b.node) : ''}${b.clean ? ' · clean first' : ''}${warnChip(wb, true) ? ' · ' + warnChip(wb, true) + (wb !== b ? ` <span class="meta">(build ${wb.id})</span>` : '') : ''}${b.peak_mem && b.state !== 'running' ? ` · peak memory ${fmtMem(b.peak_mem)}` : ''}${b.configured ? ` · configure ${b.configured === 'ran' ? 'ran' + (b.reconfigure ? ' (asked for)' : '') : 'skipped'}` : ''}${b.error ? ' · ' + esc(buildMsgT(b.error)) : ''}</div>` : ''}
    ${deps}
    ${d.instances === undefined && c && c.instances ? loadingHtml('the builds of studies') : instancesHtml(d.instances)}
    ${c && c.layers ? `<div class="meta layers" title="the settings of this build, least specific first: the later ones win">settings: ${c.layers.map(n => `<a class="ly${n.startsWith('by ') ? ' by' : ''}" href="#/config/codes/${esc(app.sel.code)}">${esc(n)}</a>`).join('→')}</div>` : ''}
    ${restrictHtml(d.preview)}
    ${btRow(c)}
    ${targetRow(d, why('compile'), pb)}
    ${testRow(d, why('test'), pb)}
    ${b && b.state === 'running' && b.progress ? `<div class="prog">${progBar(b.progress)}<div class="row"><b style="color:var(--run);font-size:13px">${esc(progText(b.progress))}</b>
      <span class="step" style="flex:1;min-width:0">${esc(b.progress.step || '')}</span></div>
      ${b.progress.mem ? `<div class="meta">memory ${memText(b.progress, true)}</div>` : ''}</div>` : ''}
    ${d.preview && d.preview.requires_env && d.preview.requires_env.length ? `<div class="meta">requires the environment variables ${d.preview.requires_env.map(v => `<code>${esc(v)}</code>`).join(' ')}${c && c.missing && c.missing.length ? ` — <span class="cellerr">not set on ${esc(tT(app.sel.machine))}: ${c.missing.map(esc).join(', ')}</span> (set them in the env of the machine or of the code)` : ''}</div>` : ''}
    ${failed ? '' : `<div class="cols"><div>
      ${tabsHtml([['log', 'Log'], ['env', 'env.sh'], ['configure', 'configure.sh'], ['build', 'build.sh'], ['install', 'install.sh'], ['test', 'test.sh'], ...(d.builds.some(x => x.config_log) ? [['conflog', 'config.log']] : []), ['why', 'Commands'], ['warn', 'Warnings & errors' + warnTabCount(b, wb)], ['fp', 'Environment'], ['next', 'Next build']], app.tab, 'tab', {label: 'The build'})}
      ${body}</div>
      <div><h4 class="histh">History${(mc => mc && lastDone(mc) ? ` <button class="small" data-do="unread" title="Mark it as unread: new again (yellow in the matrix) until you click it; closes it">Mark as unread</button>` : '')(matrixCell(app.sel))}</h4><div class="hist">${loading && !was ? loadingHtml('the builds') : d.builds.map(x => `<a href="${esc(shownHash(x.id))}" data-b="${x.id}" data-k="b${x.id}" class="${b && x.id === b.id ? 'on' : ''}">
        <b>${x.id}</b>${badge(x.state)}<span class="meta">${kindOf(x)}</span>${x.tests ? testChip(x.tests) : ''}<span class="mono">${x.sha ? x.sha.slice(0, 10) : ''}${x.dirty ? '+' : ''}</span><span class="meta">${agoT(x.finished || x.started || x.queued)}</span></a>`).join('') || '<span class="meta">none</span>'}</div></div>
    </div>`}</div>`, {poll, again: () => renderDetail()});  // (a target being typed: kept, its caret too)
  if (wrote) {
    if (combo) comboRender();  // (an open list stays open)
    const pre = $('#logpre');
    lnWidth(pre);
    if (pre && place) logTo(pre, place); else if (pre && !(hitShown(pane) && !logHit.there)) logFollow($('#detail'));  // (shown anew: at its top, or its end)
    shownPane = app.tab === 'log' ? pane : null;
  }
  if (hitShown(pane) && shownPane === pane && $('#logpre')) logGoto($('#logpre'), logHit, wrote && held);
  if (app.tab === 'log' && b && !loading) pollLog();
}
// what each tab of a cell waits for while it is loading
const PART_OF = {log: 'the log', env: 'the scripts', configure: 'the scripts', build: 'the scripts', install: 'the scripts', test: 'the scripts',
  conflog: 'the config.log', why: 'the commands', warn: 'the warnings and errors', fp: 'the environment', next: 'the next build'};
// (its remote, while loading: a sign where the matrix knows it has one)
const remoteSign = () => {
  const r = ((state && state.rows) || []).find(x => x.code === app.sel.code && x.variant === app.sel.variant);
  return r && r.remote && r.remote.kind !== 'none' ? loadingHtml('the remote') : '';
};

// The config.log of a build's configure step (autotools: what configure tried, and why it failed), or of the last
// build before it with one (its configure skipped); fetched once per build. confLogs: {build id: {busy, out, error}}
const confLogs = {};
// what an update builds only (the code's targets, a layer's), where that comes from, and its install step
function restrictHtml(p) {
  const r = p && p.restrict;
  if (!r || !r.targets || r.targets_from !== 'layer') return '';
  return `<div class="meta">builds only <b class="mono">${r.targets.map(esc).join(' ')}</b> <span title="the most specific table that says (build only these targets)">(<code>${esc(r.targets_table)}.targets</code>)</span>: ${r.install_target ? 'then its install target' : 'no install step (runs use the build directory, <code>{build}</code>)'}</div>`;
}
function confLogHtml(b) {
  const c = confLogs[b.id];
  if (!c) {
    confLogs[b.id] = {busy: true};
    api(`/api/build/${b.id}/config_log`).then(out => { confLogs[b.id] = {out}; }, e => { confLogs[b.id] = {error: e.message}; })
      .then(() => { if (app.tab === 'conflog' && app.shownBuild === b.id) { renderDetail(); const p = $('#conflog'); if (p) { p.scrollTop = p.scrollHeight; requestAnimationFrame(() => { p.scrollTop = p.scrollHeight; }); } } });  // (again once drawn: its blocks' heights were estimates)
  }
  if (!c || c.busy) return `<p class="meta pulse">Loading the config.log of ${kindOf(b)} ${b.id}…</p>`;
  if (c.error) return `<div class="banner err">${esc(buildMsgT(c.error))}</div>`;
  const o = c.out;
  if (!o.build) return `<p class="meta">No config.log: ${kindOf(b)} ${b.id} ${b.configured === 'skipped' ? 'skipped its configure step, and no build before it kept one' : b.configured === 'ran' ? 'ran a configure step that wrote none (not autotools?)' : 'did not run a configure step'}.</p>`;
  // (red: why configure stopped; its other errors are mostly checks that are meant to fail, e.g. gcc -V)
  const errs = o.text.split('\n').filter(l => /^configure:(\d+:)? error/.test(l)).length;
  const lines = esc(o.text).split('\n').map(l => /^configure:(\d+:)? error/.test(l) ? `<b class="cellerr">${l}</b>` : /^## [-A-Za-z ]+ ##$/.test(l) || /^-{4,}/.test(l) ? `<span class="meta">${l}</span>` : l).join('\n');
  return `<p class="meta">The <code>config.log</code> of ${o.build === b.id ? `this ${kindOf(b)}'s configure step` : `the configure step of build ${o.build} (${kindOf(b)} ${b.id} did not run one: the build directory is as that one configured it)`}: what configure tried, each check with the command and what it printed (errors of checks are often meant: a check that fails)${errs ? `; <span class="cellerr">why it stopped</span> in red, at its end` : ''}. ${fmtBytes(o.size)}${o.cut ? ' (only its end: it is longer)' : ''}; shown from its end.</p>
    ${textView(lines, 'id="conflog" style="max-height:60vh;overflow:auto"')}`;
}
// The Warnings tab, like the log: by part (prep, configure, build, install, test), each part from the job that ran
// it last (partSource, the same versions as the log's); errors first, then warnings (new ones first), filtered by flag.
let diagCache = {}, diagFlag = null, diagFlagPart = null;
function diagOf(id) {  // the diagnostics of a finished job (loaded once)
  if (!(id in diagCache)) {
    diagCache[id] = null;
    api(`/api/build/${id}/diagnostics`).then(d => { diagCache[id] = d; renderDetail(); }).catch(e => { delete diagCache[id]; toastError(e); });
  }
  return diagCache[id];
}
// [warnings, errors] of a part, from the builds list (null: not known yet)
function partCounts(p) {
  const src = partSource(p), j = src !== null && app.cellData ? app.cellData.builds.find(x => x.id === src) : null;
  if (!j || ACTIVE.includes(j.state)) return null;
  const d = diagCache[j.id];
  if (d && d.parts) return d.parts[p] || [0, 0];
  return j.diag_parts ? j.diag_parts[p] || [0, 0] : null;
}
function warnTabCount(b, wb) {
  if (!b) return '';
  const cs = PANES.map(([p]) => partSource(p) === null ? [0, 0] : partCounts(p));
  let w, e;
  if (cs.every(x => x)) { w = cs.reduce((a, x) => a + x[0], 0); e = cs.reduce((a, x) => a + x[1], 0); }
  else if (wb && wb.warnings != null) { w = wb.warnings; e = wb.errors; }
  else return '';
  return (w ? ` <span class="wn">⚠ ${w}</span>` : '') + (e ? ` <span class="wn err">✖ ${e}</span>` : '');
}
// the part shown first: the one chosen (also in the log), else one with errors, else the build, else one with any
function diagPane() {
  if (app.logPane) return app.logPane;
  const cs = Object.fromEntries(PANES.map(([p]) => [p, partCounts(p)]));
  return PANES.map(([p]) => p).find(p => cs[p] && cs[p][1]) || (cs.build && cs.build[0] ? 'build' : null)
    || PANES.map(([p]) => p).find(p => cs[p] && cs[p][0]) || 'build';
}
function diagParts(b) {
  const d = app.cellData, pane = diagPane();
  const segs = paneTabs(PANES.map(([p, l]) => {
    const src = partSource(p), other = src !== null && src !== b.id, old = outdated(p, src), n = partCounts(p);
    const tip = (other ? `from ${kindOf(d.builds.find(x => x.id === src))} ${src}` : '') + (old ? `${other ? '; ' : ''}not up to date: ${oldText(old)}` : '');
    const count = (n && n[0] ? ` <span class="wn" title="${n[0]} distinct warnings">${n[0]}</span>` : '') + (n && n[1] ? ` <span class="wn err" title="${n[1]} errors">${n[1]}</span>` : '');
    return [p, `${l}${other ? ` <span class="meta">· ${src}</span>` : ''}${count}${old ? ' <span class="oldmark">⚠</span>' : ''}`, tip, `${src === null || (n && !n[0] && !n[1]) ? 'empty' : ''}${old ? ' old' : ''}`];
  }), pane);
  const src = partSource(pane), srcJob = src !== null ? d.builds.find(x => x.id === src) : null, vers = partVersions(pane);
  const from = srcJob && src !== b.id ? `${kindOf(srcJob)} ${src}, ${agoT(srcJob.finished || srcJob.started)}` + (partVer[pane] ? '' : ` — ${kindOf(b)} ${b.id} did not run this part`) : '';  // (HTML)
  const verSel = vers.length > 1 || from
    ? `<div class="partver meta">${from ? `<span>${from}</span>` : `<span>this ${kindOf(b)}'s</span>`}
        <select data-partver="${pane}" title="the ${pane} part of other jobs">${vers.map(x => `<option value="${x.id}" ${x.id === src ? 'selected' : ''}>${kindOf(x)} ${x.id} · ${ago(x.finished || x.started || x.queued)}${x.id === b.id ? ' (this one)' : ''}</option>`).join('')}</select></div>` : '';
  const old = outdated(pane, src);
  const oldNote = old ? `<div class="partold">⚠ Not up to date: ${esc(oldText(old))}.</div>` : '';
  return `${segs}${verSel}${oldNote}` + (srcJob ? diagView(srcJob, pane) : `<p class="meta">No job ran the ${pane} part yet.</p>`);
}
function diagView(b, part) {
  if (ACTIVE.includes(b.state)) return `<p class="meta">Warnings and errors are counted when ${kindOf(b)} ${b.id} has ended (the badge shows the lines so far).</p>`;
  const d = diagOf(b.id);
  if (!d) return '<p class="meta">Loading…</p>';
  if (diagFlagPart !== part) { diagFlag = null; diagFlagPart = part; }
  const all = d.items.filter(x => (x.phase || 'build') === part);
  const cm = part === 'configure' && d.cmake_warnings ? `; ${d.cmake_warnings} CMake warnings (see the log)` : '';
  if (!all.length) return `<p class="meta">No compiler warnings or errors in the ${part} part of ${kindOf(b)} ${b.id}${cm}.</p>`;
  const flags = {};
  for (const x of all) if (x.kind === 'warning') flags[x.flag || '(no flag)'] = (flags[x.flag || '(no flag)'] || 0) + 1;
  const nw = all.filter(x => x.kind === 'warning').length, ne = all.length - nw, nn = all.filter(x => x.new).length;
  const items = all.filter(x => !diagFlag || (diagFlag === 'error' ? x.kind === 'error' : diagFlag === 'new' ? x.new : (x.flag || '(no flag)') === diagFlag && x.kind === 'warning'))
    .sort((a, c) => (a.kind !== 'error') - (c.kind !== 'error') || !!c.new - !!a.new || (a.file < c.file ? -1 : a.file > c.file) || (a.line || 0) - (c.line || 0));
  const chip = (k, label, n) => `<a${asBtn(diagFlag === k)} data-dflag="${esc(k)}" class="${diagFlag === k ? 'on' : ''}">${esc(label)} ${n}</a>`;
  return `<div class="diag"><div class="meta">${nw} distinct warnings${nn ? `, ${nn} new since the last successful job that ran this part` : ''}, ${ne} errors${cm}</div>
    <div class="flags">${diagFlag ? '<a role="button" tabindex="0" data-dflag="">all</a>' : ''}${ne ? chip('error', 'errors', ne) : ''}${nn ? chip('new', 'new', nn) : ''}
      ${Object.entries(flags).sort((a, c) => c[1] - a[1]).map(([f, n]) => chip(f, f, n)).join('')}</div>
    <table><tr><th></th><th>where · message</th></tr>${items.slice(0, 500).map(x => `<tr class="${x.kind}"><td>${x.kind === 'error' ? '<span class="wn err">error</span>' : x.new ? '<span class="wn">new</span>' : ''}</td>
      <td><div class="loc">${diagLoc(x, part)}${x.n > 1 ? ` · ×${x.n}` : ''}</div><div class="msg">${esc(x.msg)}</div></td></tr>`).join('')}</table>
    ${items.length > 500 ? `<p class="meta">… and ${items.length - 500} more (shipyard warnings ${b.id} -p ${part})</p>` : ''}</div>`;
}
// where a warning or error is in the sources: a button that shows its line in the log (no file: the linker's, the driver's)
function diagLoc(x, part) {
  const where = esc(x.file) + (x.line ? ':' + x.line : '') + (x.col ? ':' + x.col : '');
  return x.at == null ? where : `<button type="button" class="lnk" data-logat="${x.at}" data-part="${part}" title="show it in the log">${where || 'in the log'}</button>`;
}
export function wireDiagFlags() {
  document.addEventListener('click', ev => {
    const f = ev.target.closest('[data-dflag]');
    if (f) { diagFlag = f.dataset.dflag || null; renderDetail(); }
  });
}

// the build type (set in the configuration: build_type), and an error if no command uses it
// Build of some targets only (the code's build_target command, in the same build directory): a field with the
// targets found (those its configuration names, the rules of its Makefiles, its CMake targets) that also takes any name
export let targetText = {};  // per cell (cellKey): what is typed in
function targetRow(d, whyNot, pb) {
  const p = d.preview;
  if (!app.sel || !p) return '';
  const t = p.targets || {}, seen = new Set(), opts = [], ls = p.listing || {};
  for (const [list, label] of [[t.configured, 'its configuration'], [ls.targets, 'build directory'], [t.make, 'Makefile'], [t.cmake, 'CMake files']])
    for (const x of list || []) if (!seen.has(x)) { seen.add(x); opts.push([x, label]); }
  const edit = `<a href="#/config/codes/${esc(app.sel.code)}">edit</a>`;
  if (!p.build_target)
    return `<div class="btrow meta"><span>To build single targets, give ${esc(cT(app.sel.code))} a <code>build_target</code> command with <code>{build_target}</code> (e.g. <code>make -j {jobs} {build_target}</code>, <code>cmake --build {build} --target {build_target}</code>; ${edit})${opts.length ? ` — ${opts.length} targets found` : ''}</span></div>`;
  const val = targetText[cellKey(app.sel)] || '';
  return `<div class="btrow"><span title="Build only these targets (separated by spaces) with the code's build_target command, in the same build directory: no configure, no install, not the codes it needs; the build stays as it was">build only</span>
    ${comboHtml('bt-target', val, opts, opts.length ? 'pick or type targets' : 'type a target', true)}
    <button data-do="compile-target" ${!val.trim() || pb || whyNot ? 'disabled' : ''} title="${esc(whyNot || 'Build these targets only')}">Build target</button>
    ${listHtml(p, 'targets')}</div>`;
}
// A test run of one test only (the code's test_target command, {test_target} a name or regex): the tests offered
// are the code's test_targets, the tests that failed in the last run, and the CTest tests of the clone
export let testText = {};  // per cell (cellKey): what is typed in
function testRow(d, whyNot, pb) {
  const p = d.preview;
  if (!app.sel || !p || !p.test_sh) return '';
  const t = p.tests || {}, seen = new Set(), opts = [], ls = p.listing || {};
  for (const [list, label] of [[t.configured, 'tests'], [t.failed, 'failed last time'], [ls.tests, 'build directory'], [t.ctest, 'CMake files']])
    for (const x of list || []) if (!seen.has(x)) { seen.add(x); opts.push([x, label]); }
  if (!p.test_target)
    return `<div class="btrow meta"><span>To run single tests, give ${esc(cT(app.sel.code))} a <code>test_target</code> command with <code>{test_target}</code> (e.g. <code>ctest --test-dir {build} --output-on-failure -R {test_target}</code>; <a href="#/config/codes/${esc(app.sel.code)}">edit</a>)${opts.length ? ` — ${opts.length} tests found` : ''}</span></div>`;
  const val = testText[cellKey(app.sel)] || '';
  return `<div class="btrow"><span title="Run only this test (a name or a regex, as the code's test_target command takes it) against what is built; its result is not the build's">test only</span>
    ${comboHtml('ts-target', val, opts, 'pick a test, or type a name or regex')}
    <button data-do="test-target" ${!val.trim() || pb || whyNot ? 'disabled' : ''} title="${esc(whyNot || 'Run this test only')}">Run test</button>
    ${listHtml(p, 'tests')}</div>`;
}
// Where the names come from: the code's list_targets / list_tests, run in the build directory (after each build of
// all, and with List), else only what the sources show
function listHtml(p, kind) {
  const ls = p.listing, cmd = 'list_' + kind, edit = `<a href="#/config/codes/${esc(app.sel.code)}">edit</a>`;
  const busy = pend.has('list:' + cellKey(app.sel));
  if (!(p.lists || []).includes(kind))
    return `<span class="meta">from the sources only; for the ${kind} of the build, give ${esc(cT(app.sel.code))} a <code>${cmd}</code> command (e.g. <code>${kind === 'tests' ? 'ctest --test-dir {build} -N' : 'cmake --build {build} --target help'}</code>; ${edit})</span>`;
  const n = ls && ls[kind] ? ls[kind].length : null;
  return `<button class="small${busy ? ' busy' : ''}" data-do="list-names" ${busy ? 'disabled' : ''} title="Run list_targets and list_tests in the build directory on ${esc(tT(app.sel.machine))} now (they also run after every build and configure)">${busy ? 'Listing…' : 'List'}</button>
    <span class="meta">${n !== null ? `${n} ${kind} in the build directory (${agoT(ls.at)})` : ls ? `${cmd} not run yet` : 'not listed yet'}${ls && ls.error ? ` — <span class="cellerr">${esc(buildMsgT(ls.error))}</span>` : ''}</span>`;
}
const TARGET_FIELDS = {'bt-target': [targetText, 'compile-target', 'compile'], 'ts-target': [testText, 'test-target', 'test']};
export function wireTargetFields() {
  document.addEventListener('input', ev => {
    const f = TARGET_FIELDS[ev.target.id];
    if (!f || !app.sel) return;
    f[0][cellKey(app.sel)] = ev.target.value;
    const b = $(`[data-do="${f[1]}"]`), c = app.cellData && app.cellData.cell;
    if (b) b.disabled = !ev.target.value.trim() || pend.has('build:' + cellKey(app.sel)) || !!(c && c.stages && c.stages[f[2]]);
  });
  document.addEventListener('keydown', ev => {
    if (!TARGET_FIELDS[ev.target.id] || ev.key !== 'Enter' || !app.sel || !ev.target.value.trim()) return;
    ev.preventDefault();
    if (ev.target.id === 'bt-target') stage([app.sel], 'compile', ev.target.value.trim()); else runTests([app.sel], ev.target.value.trim());
  });
}

function btRow(c) {
  if (!app.sel || !c || !c.build_type) return '';
  const bt = c.build_type;
  if (!bt.set && !bt.built && !bt.next && !bt.unused) return '';
  return `<div class="btrow"><span>build type ${btChip(bt, !!c.ok) || '<span class="meta">none</span>'}</span>
    ${bt.unused ? `<span class="cellerr">build_type ${esc(bt.set)} is set, but no command uses it: add <code>{cmake_build_type}</code> (or <code>-DCMAKE_BUILD_TYPE={build_type}</code>) to the configure command (<a href="#/config/codes/${esc(app.sel.code)}">edit</a>)</span>` : ''}</div>`;
}

async function loadFull(id, asked) {  // (asked: its state then)
  const k = id + ':' + asked;
  if (loadFull.busy === k) return;
  loadFull.busy = k;
  try { const r = await api(`/api/build/${id}`); if (app.cellData) { app.cellData.full = {...r, asked}; renderDetail(); } } catch (e) { toastError(e); }
  if (loadFull.busy === k) loadFull.busy = null;
}

// (now: asked though its machine did not answer a moment ago, Retry now)
export async function pollLog(now = false) {
  if (logBusy || app.shownBuild === null) return;
  logBusy = true;
  const id = app.shownBuild, onwait = w => { logWait = {...w, id}; if (id === app.shownBuild) renderDetail({poll: true}); };
  try {
    const r = await api(`/api/build/${id}/log?offset=${logOffset}${now ? '&now=1' : ''}`, undefined, {onwait});
    if (logErr) { logErr = null; renderDetail({poll: true}); }
    if (id === app.shownBuild && (r.text || (logPending && !ACTIVE.includes(r.state)))) {
      const paneBefore = paneNow(), phaseBefore = logPhase, noteBefore = logNote, srcBefore = partSource(paneBefore);
      // complete lines go to the part of the phase they are in (the last one, of a running log or cut off here, waits for its end)
      const [lines, rest] = wholeLines(logPending + r.text, !ACTIVE.includes(r.state) && !(r.offset < r.size));
      logPending = rest; logOffset = r.offset;
      const added = emptyLog();
      for (const line of lines) {
        const plain = line.replace(ANSI, '').replace(/^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d /, '');
        if (plain.startsWith('[shipyard] configure (')) logPhase = 'configure';
        else if (['[shipyard] build', '[shipyard] install', '[shipyard] test'].includes(plain)) logPhase = plain.split(' ')[1];
        else if (/^\[shipyard\] configure: (skipped|none)/.test(plain)) logNote = plain.includes('none') ? 'none' : 'skipped';
        added[logPhase] += fmtLog(line, logPhase) + '\n';
      }
      for (const p in added) logHtml[p] += added[p];
      if (logLoading) { /* (shown when caught up) */ }
      else if (paneNow() !== paneBefore || logPhase !== phaseBefore || logNote !== noteBefore || partSource(paneNow()) !== srcBefore
               || srcBefore !== id) renderDetail({poll: true});  // (other part, labels, or a part that showed another job's version)
      else {
        const pre = $('#logpre');
        if (pre && added[paneNow()]) {  // (only new text moves it: a finished log stays where it is scrolled to)
          logAppend(pre, added[paneNow()]);
          lnWidth(pre);
          logFollow($('#detail'));
        }
      }
    } else if (id === app.shownBuild) logOffset = r.offset;
    if (id === app.shownBuild) {  // (still behind: the next chunk at once; caught up: the parts show)
      const behind = r.size != null && logOffset < r.size && r.text;
      const was = logLoading;
      logLoading = behind ? {size: r.size} : null;
      if (was || logLoading) renderDetail({poll: true});
      if (behind) setTimeout(pollLog, 0);
    }
  } catch (e) { logErr = {id, e}; if (id === app.shownBuild) renderDetail({poll: true}); }  // (the machine may not answer: asked again later)
  if (logWait) { logWait = null; renderDetail({poll: true}); }
  logBusy = false;
}
