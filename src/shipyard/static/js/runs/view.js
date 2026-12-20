// The Runs view: the list of studies, a study's tabs and tables, a run's output and the browser of its files
import {app} from '../app.js';
import {formCheck, tomlCheckPaint} from '../form/check.js';
import {studyEditorHtml} from '../form/editor.js';
import {errHtml} from '../form/fields.js';
import {buildInfo} from '../form/jobs.js';
import {markFields} from '../form/marks.js';
import {startNewStudy} from '../form/model.js';
import {runPrevBusy, schedulePreview, showFormTab} from '../form/preview.js';
import {formDirty, updateFormHead} from '../form/read.js';
import {buildBadge, deletedHtml, oldBadge, versionRef} from '../history.js';
import {tabsHtml} from '../lib/keys.js';
import {capsOf, captureHead, captureView, logFollow, logPlaces, logView, logsTo} from '../lib/log.js';
import {cT, instT, mT, msgT, nameHtml, shownVal, shownNames, tT, valueTitle} from '../lib/names.js';
import {askingHtml, failedHtml, isFailed, loadingHtml, noAnswerHtml, noAnswerText, placeholder} from '../lib/load.js';
import {findByKey, focusKey, paint, paintAround} from '../lib/paint.js';
import {headWatcher, listReveal, reveal} from '../lib/reveal.js';
import {DATA_TABS, formatRoute} from '../lib/route.js';
import {$, ROW_TAB, agoT, api, asBtn, closeBtn, cls, esc, fmtH, fmtSecs, fmtSize, fmtWhen, fmtWhenS, ico, pathCopy, shPath, sumOf, valText} from '../lib/util.js';
import {codeEnhance} from '../lib/widgets.js';
import {canLeave, go, runsNew, setTitle, unreadHtml, view} from '../nav.js';
import {unitOf} from '../plot/svg.js';
import {plotTabHtml} from '../plot/tab.js';
import {isPoints, pBadge, stateChips} from '../points/facts.js';
import {pointsTabHtml} from '../points/grid.js';
import {pointTabHtml, ptTabKey} from '../points/ptab.js';
import {jobsTabHtml} from '../points/jobs.js';
import {accBadge, acceptBtn1, undoBtn1} from './accept.js';
import {givenLine} from './assume.js';
import {batchBarHtml, batchLink} from './batches.js';
import {runsBarHtml} from './cmdbar.js';
import {copyingBack, pointRunsHtml, runWhen, stepsBadge, submitStep, submitTick, waitsHtml} from './cell.js';
import {DONE_MARK, countChips} from './chips.js';
import {dataBarHtml, isCurrent, resultRows} from './data.js';
import {errorsAfter, errorsHtml, errorsOpen} from './errors.js';
import {RUN_FAILED, acceptedOf, asideOf, batchOf, buildLinks, countOff, fetching, isOutdated, leftOutText, missingText, mixedSteps, mixedTip, neverRan, noCountWhy, notCounted, oldWhy, outdatedOf, repSay, repText, runStateLabel, setAside, stepText, stepTip, studyMatch} from './facts.js';
import {fetchBtn1, missBadge} from './fetch.js';
import {guideHtml} from './guide.js';
import {buildsBarHtml, headHtml} from './head.js';
import {matrixLine, runsTable} from './matrix.js';
import {asSegHtml, runsAs, runsList} from './list.js';
import {studyOverviewHtml} from './overview.js';
import {headNow, planOld} from './parts.js';
import {fitRunTabs, missingRunHtml} from './runtabs.js';
import {postHtml} from './post.js';
import {RUN_ENDED, UNDER_WAY, bOn, bselKey, hasWarm, isWarm, needsBuild, repsHtml, repsOk, repsText, runBuildSel, runList, runMeta, runToml, warmBadge} from './study.js';
import {historyHtml} from './timeline.js';
import {verifyHtml} from './verify.js';
// a run's output: stdout, stderr and the other text files it wrote, one at a time (a failed run: where its reason is)
export const FILES_TAB = '@files';  // (the tab Files: the browser of the run's files)
export const logFileQ = f => f && f !== 'stdout' && f !== 'stderr' && f !== FILES_TAB && !brOf(f) ? `?file=${encodeURIComponent(f)}` : '';
function runLogTabOf(x, L) {  // (the tabs: stdout, stderr, job.sh, the files opened from Files, Files)
  if (app.runLogTab === 'stdout' || app.runLogTab === 'stderr' || app.runLogTab === FILES_TAB) return app.runLogTab;
  if (brOf(app.runLogTab) && app.runBr && app.runBr.run === app.runPick && (app.runBr.tabs.includes(app.runLogTab) || app.runLogTab === scriptKey(L))) return app.runLogTab;
  const failed = RUN_FAILED.includes(x.state);
  return failed && L.stderr ? 'stderr' : !L.stdout && L.stderr ? 'stderr' : 'stdout';
}
// plan: the study's, when it is still asked for: which of its output is shown depends on how the run went. Asked of its machine
// (a run under way): the pane says whom it waits for; its error above what was shown (now: asked though the machine did not
// answer a moment ago, Retry now)
export async function loadRunLog(plan = null, now = false) {
  const pick = app.runPick, runOf = () => (runById(app.runData, pick) || {}).run, here = () => app.runPick === pick;  // (another opened meanwhile: that one's)
  if (app.runData && !isFailed(app.runData) && !planOld() && !runOf()) return;  // (not the study's: deleted, or none of it)
  if (neverRan(runOf())) { app.runLog = {never: true}; return; }  // (nothing on the machine to ask for)
  const url = f => `/api/run/${pick}/log${logFileQ(f)}${now ? (logFileQ(f) ? '&' : '?') + 'now=1' : ''}`;
  const opts = {onwait: w => { if (!here()) return; app.runLogWait = {...w, pick}; renderRunInnerKeep({poll: true}); }};
  try {
    let L;
    try { L = await api(url(app.runLogTab), undefined, opts); }
    catch (e) { if (!logFileQ(app.runLogTab) || !here() || (e.data || {}).again_at) throw e; app.runLogTab = null; L = await api(url(null), undefined, opts); }
    if (!runOf()) await plan;
    if (!here()) return;
    const x = runOf(), tab = x ? runLogTabOf(x, L) : 'stdout';
    if (neverRan(x)) { app.runLog = {never: true}; return; }
    if (logFileQ(tab) && L.file !== tab) L = await api(url(tab), undefined, opts);
    if (!here()) return;
    app.runLog = L; app.runLogErr = null;
    // (a failed run whose reason is in a file of it: that file opened, once, as from Files)
    const m = x && RUN_FAILED.includes(x.state) && /\(in (.+)\)$/.exec(x.error || ''), B = x && brState();
    if (m && !B.auto && (L.files || []).some(f => f.name === m[1])) {
      B.auto = true;
      const k = brKey('local', m[1]);
      if (!B.tabs.includes(k)) B.tabs.push(k);
      app.runLogTab = k;
      await brLoadFile(k);
    }
    // (a completed run with nothing on stdout: the output file its values came from, once, as from Files)
    const f = x && x.state === 'completed' && !L.stdout && !B.auto && (L.files || []).find(e => e.output);
    if (f) {
      B.auto = true;
      const k = brKey(L.more && L.more.where === 'copied back' ? 'local' : 'machine', f.name);
      if (!B.tabs.includes(k)) B.tabs.push(k);
      app.runLogTab = k;
      await brLoadFile(k);
    }
  } catch (e) {
    if (!runOf()) await plan;
    if (!here()) return;
    if (neverRan(runOf())) app.runLog = {never: true};
    else if (app.runLog && !app.runLog.error && !app.runLog.never) app.runLogErr = {pick, e};  // (what was shown stays, the error above it)
    else app.runLog = {error: e.message, failed: e};
  } finally { if (app.runLogWait && app.runLogWait.pick === pick) app.runLogWait = null; }
}
// The list and the study, drawn anew after a click or an answer, which may come once the user is elsewhere in it: its form,
// being filled in, is left alone. What changes the form itself draws it: renderRunInnerKeep
export function renderRun() { renderRunList(); if (!renderRunAround()) renderRunInnerKeep(); }
const sheadWatch = headWatcher(), svhWatch = headWatcher('--svh');  // (the study form's sticky head, as drawn; the study's own, on the page: 0 when hidden)
let formOf = '', formSt = '', formCfg = '';  // (the form drawn last, its study, the configuration it chooses from)
const formKey = () => JSON.stringify([app.runSel, app.runNew, app.runFormSeq, !!(runToml && runToml.on), !!(runToml && runToml.hist)]);
const studyKey = () => JSON.stringify([app.runSel, app.runNew]);
const cfgKey = () => JSON.stringify([runMeta.machines, runMeta.codes, runMeta.titles, runMeta.order, runMeta.locations]);
// The form drawn is that of the study shown (a field's change comes as its form goes, or is hidden: nobody's then)
export const formHere = () => view === 'run' && !!app.runForm && studyKey() === formSt;
// What is around the study's form (or its TOML, its History), that form left as it is; false: not shown, or another now
export function renderRunAround() {
  const v = $('#run-view'), form = v.querySelector('#study-form, #study-toml, #study-hist');
  if (!form || formKey() !== formOf) return false;
  if (formCfg !== cfgKey() && !formDirty()) return false;  // (a code or machine added, renamed …: there to choose)
  if (!app.runNew && !paintAround(v, runInnerHtml(() => '<i data-slot></i>'), form)) return false;  // (a new one: nothing around it)
  svhWatch(document.documentElement, v.querySelector('.svhead'));  // (drawn anew around it)
  fitRunTabs();
  const step = form.querySelector('.stabs [data-sftab].on');
  if (step && step.dataset.sftab !== app.runFormTab) showFormTab(form.querySelector(`.stabs [data-sftab="${app.runFormTab}"]`) ? app.runFormTab : 'where');  // (a route to another of its tabs)
  return true;
}
// What comes before a study (meta: runMeta): a machine and a code, the steps with links; '' when both are there (a
// configuration that does not read: its error). head: html above them (the New study's heading)
export function prereqHtml(meta, head = '') {
  if (meta.config_error) return `<div class="detail firstrun">${head}<div class="banner err">The configuration does not read: ${esc(meta.config_error)}</div><p class="meta"><a href="#/config">Configuration</a></p></div>`;
  const ms = Object.keys(meta.machines || {}), cs = Object.keys(meta.codes || {});
  if (ms.length && cs.length) return '';
  const links = (kind, ids) => ids.map(id => `<a href="${esc(formatRoute({view: 'config', kind, name: id}))}">${nameHtml(kind, id)}</a>`).join(', ');
  const step = (ids, kind, what, add) => `<li${ids.length ? ' class="done"' : ''}>${ids.length ? '✓ ' : ''}${what} — ${ids.length ? links(kind, ids) : `<a href="${formatRoute({view: 'config', kind, isNew: true})}">${add}</a>`}</li>`;
  return `<div class="detail firstrun">${head}<p>A study runs a code configured here, on a machine. First:</p><ol>`
    + step(ms, 'machines', 'a machine: where it runs (this computer, or a host over ssh)', '+ machine')
    + step(cs, 'codes', 'a code: a git clone and how to build it', '+ code')
    + '</ol><p class="meta">then <b>+ New</b>. Run… builds what the runs need.</p></div>';
}
const prereqNow = () => Array.isArray(runList) ? prereqHtml(runMeta) : '';  // (the studies in: runMeta is the configuration's)
export function renderRunList({poll = false} = {}) {
  setTitle();  // (the study's, once it is listed)
  const ph = placeholder(runList, {isEmpty: l => !l.length, empty: prereqNow() ? 'No studies yet.' : 'No studies yet: <b>+ New</b>.', retry: 'studies'});  // (loading, failed, none; none and nothing to make one of: the panel says what first)
  const rn = $('#run-list [data-rnew]');
  if (rn) rn.title = Array.isArray(runList) && !Object.keys(runMeta.codes || {}).length ? 'A study runs a code shipyard builds: add a machine and a code first (Configuration)' : 'Create a study: a directory with a study.toml';
  const q = app.runQ, shown = ph ? [] : runList.filter(st => st.name === app.runSel || studyMatch(st, q, {cT, tT}));  // (the open one stays listed)
  const none = q.trim() && !shown.some(st => st.name !== app.runSel) ? `<p class="meta" style="padding:0 8px">No study matches “${esc(q)}”</p>` : '';
  const stop = shown.find(st => st.name === app.runSel) || shown[0];  // (where Tab stops in it: the arrows from there, lib/keys.js)
  paint($('#run-items'), `${ph ?? shown.map(st => runItemHtml(st, st === stop)).join('') + none}${deletedHtml((runMeta.deleted || []).filter(x => studyMatch(x, q)), {kind: false})}`,
    {poll, again: () => renderRunList()});
  // (the study chosen, in the list's sight: once it is listed and shown; one not in the list asked for before, e.g.
  // made or restored since: when a later one lists it)
  const list = $('#run-list');
  if (app.runListReveal && list.querySelector('a.item.on') && list.offsetParent) {
    app.runListReveal = false;
    listReveal(list, {top: (list.querySelector('.lhead') || {}).offsetHeight || 0});
  }
}
// A study in the list: its title (its name too, when another; ✓: done), then its counts (its codes and machines while it has
// only runs to run); the rest in its title: its codes and machines in full, what is new since it was looked at, its directory
function runItemHtml(st, stop) {
  const codes = (st.codes || [st.code]).filter(Boolean).map(cT), targets = (st.targets || []).map(tT), nw = runsNew(st.name);
  const machines = new Set((st.targets || []).map(t => t.split('%')[0])).size;
  const ran = Object.keys(st.counts || {}).some(k => !['new', 'to do', 'never run'].includes(k));  // (not only runs to run, repeats to do)
  const newText = sumOf(nw) ? `new: ${Object.entries(nw).map(([k, n]) => `${n} ${k}`).join(', ')} since you last looked` : '';
  const tip = [st.title || st.name, st.title && st.title !== st.name ? st.name : '', ...st.error ? [] : [`codes: ${codes.join(', ')}`, `machines: ${targets.join(', ')}`],
    newText, st.dir || st.path || ''].filter(Boolean).join('\n');
  const ttl = `${ico('study')}${esc(st.title || st.name)}${st.title && st.title !== st.name ? ` <span class="meta mono">${esc(st.name)}</span>` : ''}`;
  return `<a class="item${st.name === app.runSel ? ' on' : ''}${st.done ? ' done' : ''}${newText ? ' new' : ''}" tabindex="${stop ? 0 : -1}"${st.name === app.runSel ? ' aria-current="page"' : ''} href="${esc(formatRoute({view: 'runs', study: st.name}))}" title="${esc(tip)}">${unreadHtml('study', st.name)}<span class="ttl">${st.done ? `<span class="tcut">${ttl}</span>${DONE_MARK}` : ttl}</span>
    <span class="meta">${st.error ? `<span class="cellerr">${esc(msgT(st.error))}</span>` : ran || st.done ? st.points ? stateChips(st.counts, {small: true, old: st.working}) : countChips(st.counts, {small: true, done: st.done, old: st.working}) : st.working && !st.counts ? '<span title="its runs are being worked out">…</span>'
      : `${esc(codes.join(', '))} · ${machines} machine${machines > 1 ? 's' : ''}`}</span></a>`;
}
// The study drawn anew (paint: the tables and logs stay where they were scrolled to, one at its end follows it; the
// field in focus keeps it, its caret and selection; caretEnd: the caret at its end, a click's being on the copy gone).
// A poll's waits while the user types or selects there; the user's own action always draws it.
export function renderRunInnerKeep({poll = false, caretEnd = false} = {}) {
  const v = $('#run-view');
  const fk = focusKey(document.activeElement, v), lk = focusKey(app.runLastField, v);
  if (fk && caretEnd) fk.end = true;
  const after = () => {
    for (const x of v.querySelectorAll('input[data-some]')) x.indeterminate = true;  // (a row's, a column's, all: some of their cells chosen, not all)
    codeEnhance(v);  // (the code editors made now: made by their observer later, they would take the focus away again)
    if (!lk) return;  // (where a placeholder clicked goes: that field as drawn now, its caret as it was; before the focus, which may set it)
    const f = app.runLastField = findByKey(v, lk);
    if (f && lk.a != null && f !== document.activeElement) try { f.setSelectionRange(lk.a, lk.b, lk.dir || 'none'); } catch { }
  };
  const logs = logPlaces(v);
  if (!paint(v, runInnerHtml(), {poll, force: !poll, again: () => renderRunInnerKeep(), after, focus: fk, stay: '.svhead > .row > h3'})) return false;
  formOf = formKey(); formSt = studyKey(); formCfg = cfgKey();
  sheadWatch(v, v.querySelector('#study-form > .shead, #study-toml > .shead'));  // (the study's sticky head: --ehead)
  svhWatch(document.documentElement, v.querySelector('.svhead'));  // (the study's head and tabs: --svh)
  logsTo(v, logs); logFollow(v); errorsAfter(v); fitRunTabs();
  // (a run opened: its detail in sight once it has its height (its output loaded, or failed; a file copied back shown in
  // place of the log's end: loaded too), the focus on its heading; a poll's paint keeps it there)
  const det = $('#run-detail'), sk = shownKey(), sf = sk && app.runBr && app.runBr.run === app.runPick && app.runBr.files[sk];
  if (app.runReveal && det && app.runLog != null && !(sf && sf.busy && brOf(sk).where === 'local')) {
    app.runReveal = false;
    const hdr = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--hdr')) || 52;
    reveal(det, {block: det.offsetHeight > innerHeight - hdr - 16 ? 'start' : 'nearest'});
    $('#run-head').focus({preventScroll: true});
  }
  if ($('#study-form') && !app.runPrev && !runPrevBusy) schedulePreview(50);
  if ($('#study-raw')) tomlCheckPaint();
  if ($('#study-form') || $('#study-raw')) formCheck.kick();  // (checked as drawn: the same form not sent again)
  markFields(); updateFormHead();
  return true;
}
function runInnerHtml(formHtml = studyEditorHtml) {
  if (app.runIdWait !== null) return `<div class="detail">${loadingHtml(`run ${app.runIdWait}`)}</div>`;
  if (app.runNew) return formHtml(true);
  if (!app.runSel && Array.isArray(runList) && !runList.length && prereqNow()) return prereqNow();
  if (!app.runSel) return `<div class="detail"><p class="meta">Choose a study, or make one with <b>+ New</b>: a program, where it runs, what varies from run to run (e.g. a strong or weak scaling), the job script and files of a run, and what to take from its output.</p></div>`;
  const failed = isFailed(app.runData) ? app.runData.failed : null, d = failed ? null : app.runData, h = d || headNow(runList);
  if (failed && failed.status === 404) {  // (not there: said so, its versions when it was removed)
    const del = (runMeta.deleted || []).find(x => x.name === app.runSel);
    return `<div class="detail"><h3>${ico('study')}${esc(app.runSel)}</h3><p class="meta">No study <b>${esc(app.runSel)}</b> here: removed or renamed? The studies are on the left.${del ? ` <a href="#" data-hdel="studies" data-hkey="${esc(del.key)}" data-hlabel="${esc('Removed study ' + (del.title || del.name))}">Its versions</a> (Deleted), to restore one.` : ''}</p></div>`;
  }
  if (h.error) return `<div class="detail"><h3>${esc(h.title || h.name)}</h3><div class="banner err" style="margin-top:8px">${errHtml(h.error)}</div>${formHtml(false)}</div>`;
  let body = null;  // (Settings: the form)
  const pts = isPoints(h);
  if (app.runTab === 'overview') body = (failed ? failedHtml(failed, 'studies') : '') + studyOverviewHtml(h, d, !!failed);  // (what is known of it, the error above)
  else if (pts && app.runTab === 'points') body = pointsTabHtml();  // (its own answer: not of the plan)
  else if (pts && app.runTab === 'point') body = pointTabHtml();  // (a data point's tab: its own answer too)
  else if (pts && app.runTab === 'jobs') body = jobsTabHtml();  // (its jobs: their own answer)
  else if (failed && app.runTab !== 'settings') body = failedHtml(failed, 'studies');
  else if (!d && app.runTab !== 'settings' && !(app.runTab === 'verify' && h.codes)) body = loadingHtml({runs: 'the runs', run: `run ${app.runPick}`, builds: 'the builds', verify: ''}[app.runTab] ?? 'the values');  // (one sign: said once)
  else if (app.runTab === 'run') body = runById(d, app.runPick) ? runLogHtml(d) : planOld() ? loadingHtml(`run ${app.runPick}`) : missingRunHtml(app.runPick);  // (the last known has it not: the one being worked out may)
  else if (app.runTab === 'runs') body = runsAs() === 'list' ? runsList(d) : runsTable(d);
  else if (app.runTab === 'builds') body = (multiB => `${buildsBarHtml(d)}<table class="runs blist"><tr><th>${(n => n ? `<input type="checkbox" data-bsel-all ${d.builds.filter(b => bOn(b) && needsBuild(b)).every(b => runBuildSel.has(bselKey(b))) ? 'checked' : ''} title="tick all ${n} that are not built (or untick all)">` : '')(d.builds.filter(b => bOn(b) && needsBuild(b)).length)}</th>${multiB ? '<th>code</th>' : ''}<th>${onFilter(d.builds, 'builds')}</th><th>changes to the build</th><th>state</th><th class="num">runs</th><th></th></tr>${d.builds.filter(bOn).map(b => {
    const id = ((b.active || [])[0] || b.last || {}).id;  // (its log, scripts, diagnostics: in the Builds view)
    return `<tr><td>${b.state === 'error' ? '' : `<input type="checkbox" data-bsel="${esc(bselKey(b))}" aria-label="${esc(`build ${cT(b.code || d.code)}:${b.variant} on ${tT(b.target)}${b.params ? ', ' + b.params : ''}`)}" ${runBuildSel.has(bselKey(b)) ? 'checked' : ''} title="Build: only the builds ticked here${needsBuild(b) ? '' : ` (this one is ${esc(b.state)}: Build leaves it)`}">`}</td>${multiB ? `<td class="mono">${esc(cT(b.code || d.code))}</td>` : ''}<td>${esc(tT(b.target))}</td><td class="mono">${esc(b.params)}</td><td>${buildBadge(b.state, b.code || d.code, b.target, b.variant, b.reasons)} ${buildInfo(b)}</td><td class="num">${b.runs}</td>
      <td>${id ? `<a href="#/build/${id}" title="Build ${id} in the Builds view: its log, scripts and diagnostics">build ${id} →</a>` : ''}</td></tr>`;
  }).join('') || `<tr><td colspan="${multiB ? 7 : 6}" class="meta">none</td></tr>`}</table>`)((d.codes || []).length > 1);
  else if (app.runTab === 'verify') body = verifyHtml(d || h);
  else if (app.runTab === 'results') body = resultsTable(d);
  else if (app.runTab === 'process') body = postHtml();
  else if (app.runTab === 'plot') body = plotTabHtml();
  const done = h.done || Array.isArray(runList) && runList.some(x => x.name === h.name && x.done);
  return `<div class="detail sv">
    ${headHtml(h, d, {done, failed: !!failed})}
    ${d && DATA_TABS.includes(app.runTab) ? `<div class="batchbar" id="databar">${dataBarHtml(d)}</div>` : ''}${body === null ? formHtml(false) : app.runTab === 'overview' ? `<div id="ov">${body}</div>` : pts && app.runTab === 'points' ? `<div id="pg">${body}</div>` : pts && app.runTab === 'point' ? `<div id="ptv">${body}</div>` : pts && app.runTab === 'jobs' ? `<div id="jt">${body}</div>` : app.runTab === 'run' && d ? body : !d && (failed || app.runTab !== 'verify') ? `<div class="wait">${body}</div>` : app.runTab === 'process' ? `<div id="pp">${body}</div>` : app.runTab === 'plot' ? `<div id="pl">${body}</div>` : app.runTab === 'builds' ? `<div id="bt">${body}</div>` : app.runTab === 'runs' ? `${batchBarHtml(d, matrixLine(d) + asSegHtml())}${runsBarHtml(d)}<div id="rt">${body}</div>` : `<div class="wrap" style="max-height:60vh;overflow:auto">${body}</div>`}
    </div>`;
}
export function wireRunList() {
  $('#run-h4').innerHTML = `${ico('study')}Studies <button class="small" data-rnew title="Create a study: a directory with a study.toml">+ New</button>`;
  // the filter: kept for the tab's session; Escape empties it (not more: a run open stays)
  const rq = $('#run-q');
  try { app.runQ = sessionStorage.getItem('shipyard.runq') || ''; } catch { }
  rq.value = app.runQ;
  rq.addEventListener('input', () => {
    app.runQ = rq.value;
    try { sessionStorage.setItem('shipyard.runq', app.runQ); } catch { }
    renderRunList();
  });
  rq.addEventListener('keydown', ev => {
    if (ev.key !== 'Escape' || !rq.value) return;
    ev.stopPropagation();
    rq.value = ''; rq.dispatchEvent(new Event('input'));
  });
  $('#run-list').addEventListener('click', ev => {
    if (!ev.target.closest('[data-rnew]')) return;
    if (!app.runNew || view !== 'run') return go({view: 'runs', isNew: true}, {load: false});  // (drawn now; what is typed stays when the list arrives)
    if (canLeave()) { startNewStudy(); renderRun(); }  // (the new one shown: started again)
  });

  setInterval(() => document.querySelectorAll('[data-since]').forEach(e => { e.textContent = (t => e.dataset.post == null ? t : `${t} · ${e.dataset.post}`)(fmtSecs(Date.now() / 1000 - +e.dataset.since)); }), 1000);
}

// a run's state: 'new' (not run yet) a hollow 'to run' (a cancelled one keeps its filled grey); of the run x, some of its job
// steps failed, not all (mixedSteps): 'partially completed', half red, half green, its title its true state (attrs: in its
// view's head, a click on it opens its failed steps)
export const runBadge = (s, x = null, attrs = '') => mixedSteps(x) ? mixedBadge(x, attrs)
  : `<span class="badge ${cls(s)}${s === 'new' ? ' hollow' : ''}">${esc(runStateLabel(s))}</span>`;
export const mixedBadge = (x, attrs = '') => `<span class="badge ${cls(x.state)} mixed"${attrs} title="${esc(mixedTip(x) + (attrs ? '\n(a click: the steps that failed)' : ''))}"><i>partially</i> <i>completed</i></span>`;
// the tabs Runs and Builds: their machine select is the study's "on" (what the actions act on: they show that)
export function onFilter(items, what) {
  const counts = {};
  for (const x of items) counts[x.target] = (counts[x.target] || 0) + 1;
  if (app.runOn && !counts[app.runOn]) counts[app.runOn] = 0;  // (the machine chosen has none of those shown: still the one chosen)
  return targetFilter(`data-onfilter title="show the ${what} of one machine only; Build, Cancel and Delete… then act on it only (said beside them)"`, counts, app.runOn, 'machine');
}
// a target column's header: a select of the targets (with how many runs each), showing only the runs of one
export function targetFilter(attr, counts, cur, label) {
  const ts = Object.keys(counts), all = ts.reduce((a, t) => a + counts[t], 0);
  if (ts.length < 2) return label;
  return `<select ${attr} class="tfilter" aria-label="${esc(label)}"${attr.includes('title=') ? '' : ` title="show the runs of one ${esc(label)} only"`}>
    <option value="">${esc(label)}: all (${all})</option>${ts.map(t => `<option value="${esc(t)}" ${t === cur ? 'selected' : ''}>${esc(tT(t))} (${counts[t]})</option>`).join('')}</select>`;
}
// the results: the ended runs with their metrics (what the results table holds): completed, and those that did not
// complete with what they have (their state beside the repeat); a value missing: -. The current ones of the study's plan, as
// results.csv has them; of other data chosen (runs/data.js): as the server gives them, each with its Try or Run and version.
// A study of data points: always the server's (its attempts), each with its Collect and a link to its attempt
function resultsTable(d) {
  const pts = isPoints(d), cur = isCurrent(), own = !cur || pts, R = app.runRes, unit = pts ? 'attempt' : 'run';
  if (own && (!R || R.name !== d.name || !(R.out || R.failed))) return loadingHtml();
  if (own && R.failed) return failedHtml(R.failed, 'results');
  const ended = own ? resultRows(d, R.out.rows) : [...d.runs, ...(d.gone || [])].flatMap(pointsOf).filter(r => r.run && RUN_ENDED.includes(r.run.state)), warmup = hasWarm(d);
  const left = cur && !pts ? leftOutText(d.left) : '';  // (the data points Current leaves out)
  const all = cur && !pts ? ended.filter(r => !oldWhy(r).length) : ended;
  const inRes = all.filter(r => r.in !== false && repsOk(r, warmup)), out = all.filter(r => r.in === false).length;
  const nWarm = warmup && !repsOk({warm: true}, warmup) ? new Set(all.filter(r => r.in !== false && isWarm(r)).map(r => r.run.id)).size : 0;
  const counts = {};
  for (const r of inRes) counts[r.target] = (counts[r.target] || 0) + 1;
  const on = counts[app.runResTarget] ? app.runResTarget : '', done = on ? inRes.filter(r => r.target === on) : inRes;
  const dl = (cur && !pts ? d.downloads || [] : ended.length ? R.out.downloads : []).map(n => `<a href="/api/study/${encodeURIComponent(d.name)}/download/${n}${cur ? '' : `?data=${encodeURIComponent(R.data)}`}" download><button class="small" tabindex="-1" title="${n === 'results.zip' ? 'The tables, with the files kept whole (files/)' : n}${cur ? '' : ', of the runs chosen'}">Download ${n}</button></a>`).join(' ');
  const head = `<div class="row" style="margin:8px 0">${dl || (cur ? '<span class="meta">no results.csv yet</span>' : '')}${warmup ? `<span style="margin-left:auto" class="row">${repsHtml(warmup)}</span>` : ''}${nWarm ? `<span class="meta">${nWarm} warm-up ${unit}${nWarm > 1 ? 's' : ''} not shown</span>` : ''}${out ? `<span class="meta">${out} completed ${unit}${out > 1 ? 's' : ''} left out (Post-process → Runs)</span>` : ''}</div>`;
  if (!done.length) return head + `<p class="meta" style="padding:8px">${all.length ? (all.some(r => r.in !== false) ? `None ${repsText().replace(/^without/, 'with')}: see the boxes above.` : `Every completed ${unit} is left out (Post-process → Runs).`) : !cur ? `No ${unit} that ended is one of these (Data above).` : left ? `No current completed runs: ${left}.` : pts ? 'No repeat collected yet (Data points).' : 'No completed runs yet.'}</p>`;
  const names = Object.keys(d.axes).length ? Object.keys(d.axes) : shownNames(Object.keys(done[0].values));
  // (of other runs than Current also what else they have: not the paths of the outputs kept, those are in results.csv)
  const path = v => [v].flat().every(x => typeof x === 'string' && x.startsWith('files/'));
  const filed = new Set(pts ? inRes.flatMap(r => Object.entries(r.run.metrics || {}).filter(([, v]) => path(v)).map(([m]) => m)) : []);  // (a study of data points: not the files kept, by their path, its outputs being among its columns)
  const metrics = [...new Set([...d.metrics, ...inRes.flatMap(r => Object.entries(r.run.metrics || {}).filter(([, v]) => !own || !path(v)).map(([m]) => m))])].filter(m => !filed.has(m));
  return head + `<table class="runs"><tr><th>${targetFilter('data-resfilter', counts, on, 'target')}</th>${names.map(n => `<th>${esc(valueTitle(n))}</th>`).join('')}<th>rep</th>${own ? `<th>of</th><th>version</th>` : ''}<th class="num">elapsed</th><th class="num">node-h</th>${metrics.map(m => `<th class="num" title="${esc(m)}">${esc(colName(m))}${unitOf(m) ? `<br><span class="meta">${esc(unitOf(m))}</span>` : ''}</th>`).join('')}</tr>
    ${done.map(r => `<tr><td>${esc(tT(r.target))}</td>${names.map(n => `<td class="mono">${esc(r.values[n] === undefined ? '' : valText(shownVal(n, r.values[n])))}</td>`).join('')}<td data-sort="${r.rep ?? ''}" style="white-space:nowrap">${pts ? attLink(d, r) : repText(r)}${warmBadge(r)}${pts ? ptNow(r) : nowBadges(r)}${r.run.state !== 'completed' || mixedSteps(r.run) ? ' ' + runBadge(r.run.state, r.run) : ''}</td>
      ${!own ? '' : `<td data-sort="${r.run.batch ?? ''}" style="white-space:nowrap">${pts ? collectLink(d, r.run.batch) : batchLink(d, batchOf(d, r.run))}</td><td data-sort="${r.version ?? ''}">${r.version ? `v${r.version}${(n => n ? ` <span class="meta">“${esc(n)}”</span>` : '')(((d.versions || {}).names || {})[r.version])}` : ''}</td>`}<td class="num">${fmtSecs(r.run.elapsed) || '-'}</td><td class="num">${r.run.node_hours == null ? '-' : fmtH(r.run.node_hours)}</td>${metrics.map(m => `${(v => v === undefined || v === null || v === '' ? `<td class="num meta" title="${esc(missingWhy(r, m))}">-</td>` : `<td class="num mono">${esc(v)}</td>`)(r.run.metrics[m])}`).join('')}</tr>`).join('')}</table>
    <p class="meta" style="padding:6px 8px">${cur ? `The results are in ${esc(shPath(d.results))}/: <code>results.csv</code> (rewritten as runs finish) and <code>files/</code> (the files kept whole).` : `Of the runs chosen (Data above): worked out when asked for, nothing is written; <code>results.csv</code> in ${esc(shPath(d.results))}/ has the current ones.`}</p>`;
}
// of a study of data points: a row's attempt (its repeat; a click: its data point's tab, it shown), its Collect (Jobs), what it is now
const attLink = (d, r) => `<a href="${esc(formatRoute({view: 'runs', study: d.name, tab: 'point', point: ptTabKey(r.target, r.slug), att: r.run.id}))}" title="attempt #${r.run.id}: its data point's tab">${repText(r)}</a>`;
const collectLink = (d, id) => id == null ? '' : `<a href="${esc(formatRoute({view: 'runs', study: d.name, tab: 'jobs'}))}" title="Collect #${id}: its jobs">#${id}</a>`;
const ptNow = r => (c => ['outdated', 'files missing'].includes(c) ? ' ' + pBadge(c) : c === 'not in the study' ? ` <span class="badge gone">${c}</span>` : c === 'accepted' ? ' <span class="badge" title="as current, though it differs from what it would run now">accepted</span>' : '')(r.run.current);
// what a row of the results is now: not in the study, outdated or accepted; and whether it is not to count
function nowBadges(r) {
  const gone = r.gone || (r.run.points && (r.run.subs_gone || []).includes(r.slug) ? 'no longer one of the study\'s points' : '');
  return (gone ? ` <span class="badge gone" title="${esc(gone)}">not in the study</span>` : outdatedOf(r).length ? ' ' + oldBadge(r.run.id, outdatedOf(r)) : acceptedOf(r) ? ' ' + accBadge(r.run.id, acceptedOf(r)) : '')
    + (setAside(r) ? ` <span class="badge gone" title="${esc(asideOf(r) || 'unticked')}">does not count</span>` : '');
}
// why a value of a row of the results is missing: its problem (Post-process could not take it), the run's state
// a column's name without its unit (a name in several units: NAME [UNIT], its unit shown below it)
const colName = m => (u => u && m.endsWith(` [${u}]`) ? m.slice(0, -u.length - 3) : m)(unitOf(m));
function missingWhy(r, m) {
  m = colName(m);
  const pr = (r.run.problems || []).find(x => String(x).startsWith(m + ':'));
  return pr ? String(pr) : r.run.state !== 'completed' ? `no ${m}: the run ${r.run.state}` : `no ${m}`;
}
// a run's values in its detail (several points in one run: theirs are in Results)
function runValsHtml(x) {
  if (x.points) return x.points.some(p => Object.keys(p.metrics || {}).length) ? `<div class="meta runvals">values: of its ${x.points.length} points (Results)</div>` : '';
  const es = Object.entries(x.metrics || {});
  return es.length ? `<div class="meta runvals">values: ${es.map(([k, v]) => `${esc(colName(k))} = ${typeof v === 'number' ? +v.toPrecision(5) : esc(v)}${unitOf(k) ? ' ' + esc(unitOf(k)) : ''}`).join(' · ')}</div>` : '';
}
// A run of the plan as the rows of the results: itself, or (values in one run) one per point, with its values and metrics
export const pointsOf = r => r.run && r.run.points ? r.run.points.map(p => ({...r, slug: p.slug, values: {...r.values, ...p.values, ...(p.computed || {})}, in: p.in, rep: p.rep, warm: p.warm,
  run: {...r.run, metrics: p.metrics || {}, problems: p.problems || []}})) : [r];
// a run of the plan by its id: one of the study's now, or one no longer in it (d.gone)
export const runById = (d, id) => d ? [...(d.runs || []), ...(d.gone || [])].find(x => x.run && x.run.id === id) : undefined;
// what the run is against the study as it is now, in words: outdated and why (or accepted), the files missing, why it does not count; ''
// while it is under way and all right
function nowLine(r) {
  const x = r.run, miss = missingText(x), line = [];
  if (isOutdated(r)) line.push(`${oldBadge(x.id, outdatedOf(r))} ${buildLinks(esc(outdatedOf(r).join('; ')))} (<a href="#" data-outdated="${x.id}">what changed</a>)`);
  else if (acceptedOf(r)) line.push(`${accBadge(x.id, acceptedOf(r))} as current, though ${buildLinks(esc(acceptedOf(r).why.join('; ')))} (<a href="#" data-outdated="${x.id}">what changed</a>) ${undoBtn1(x.id)}`);
  else if (!r.gone && x.current && x.state === 'completed' && !miss.length) line.push('current: as the study would run it now');
  if (miss.length) line.push(`${missBadge(x)} the study copies back, not here: ${esc(miss.join('; '))}`);
  if ((x.stay || []).length) line.push(`files of it are still where they were before, not moved to its directory (shipyard's log says why): ${x.stay.map(p => pathCopy(p, 'where files of this run still are', 70)).join(', ')}`);
  if (notCounted(r)) line.push(`<span class="badge gone">does not count</span> ${esc(noCountWhy(r))}`);
  return line.map(l => `<div class="meta runnow">${l}</div>`).join('');
}
// a run of several points whose places among the runs that count differ: each
function placesLine(r) {
  const of = p => p.rep != null ? `r${p.rep}${p.warm ? ' (warm-up)' : ''}` : 'not counted', ps = r.run.points || [];
  return new Set(ps.map(of)).size > 1 ? `<div class="meta">which of its point's runs it is: ${ps.map(p => `<span class="mono">${esc(p.slug)}</span> ${of(p)}`).join(', ')}</div>` : '';
}
// Don't count, or Count again: the run by itself (one of a Try or Run that does not count: it alone, its Try or Run stays so)
function countBtn(r, b) {
  const off = countOff(r), old = isOutdated(r) ? ' It is outdated: it counts once accepted as current.' : '';
  const why = asideOf(r) ? `Count this run only: its ${b && b.kind === 'run' ? 'Run' : 'Try'} stays not to count.${old}`
    : off ? `Count it again: a repeat of its point when it is current, in the results.${old}` : 'It stays, but is no repeat of its point and not in the results: Run… then runs what is missing';
  return `<button class="small" data-run="count1" title="${esc(why)}">${off ? 'Count' : 'Don\'t count'}</button>`;
}
// a run's tab: its head and its commands, its history, what it is now, its values, its environment, its errors, the runs of its
// point there (each opens its own tab), its output and files
function runLogHtml(d) {
  const r = runById(d, app.runPick), x = r.run, L = app.runLog || {}, never = neverRan(x), b = batchOf(d, x);  // (never: its build failed: no output, files or directory to show)
  return `<div id="run-detail" style="margin-top:12px"><div class="row"><b id="run-head" tabindex="-1">${esc(tT(r.target))} · ${esc(r.slug)} · ${repSay(r)}</b>${warmBadge(r)}${runBadge(x.state, x, `${asBtn()} data-mixed aria-expanded="${errorsOpen(x)}"`)}${stepsBadge(x, x.state === 'completed' ? `${asBtn()} aria-expanded="${!!app.runErrShow}"` : '')}${copyingBack(x) ? ` <span class="badge ${cls('running')} pulse" title="it ended: its files are being copied back (its values are taken then)">copying back</span>` : ''}${fetching(x) ? ` <span class="badge ${cls('running')} pulse" title="its missing files are being copied from the machine (its values are taken then)">fetching</span>` : ''}
      <span class="meta">run ${x.id}${x.attempt > 1 ? ` (attempt ${x.attempt})` : ''}${b ? ` · ${batchLink(d, b)}` : ''}${x.job ? ` · job ${esc(x.job)}` : ''}${x.nodelist ? ` · ${esc(x.nodelist)}` : ''}${x.nnodes ? ` · ${x.nnodes} node${x.nnodes > 1 ? 's' : ''}` : ''}${x.exit_code != null ? ` · exit ${esc(String(x.exit_code).split(":")[0])}` : ''}${x.elapsed ? ` · ${fmtSecs(x.elapsed)}` : ''}${x.settings && d.versions && d.versions.ids[x.settings] ? ` · ${versionRef({kind: 'studies', key: d.name, shown: d.name, n: d.versions.ids[x.settings], now: d.versions.now, name: (d.versions.names || {})[d.versions.ids[x.settings]]}, 'study')}` : ''}${x.error && !RUN_FAILED.includes(x.state) ? ' · ' + esc(x.error) : ''}${(([t, tip]) => t ? ` · <span title="${esc(tip)}">${t}</span>` : '')(runWhen(x))}${stepText(x) ? ` · <span class="stepat" title="${esc(stepTip(x))}">${esc(stepText(x))}</span>` : ''}</span>
      <span style="margin-left:auto" class="row">${(busy => `${r.gone ? `<button class="small" data-run="cancel1" ${UNDER_WAY.includes(x.state) ? '' : 'disabled'} title="${UNDER_WAY.includes(x.state) ? 'Cancel this run' : 'It is not under way'}">Cancel</button>` : `<button class="small" data-run="cancel1" ${UNDER_WAY.includes(x.state) ? '' : 'disabled'} title="${UNDER_WAY.includes(x.state) ? 'Cancel this run (scancel; the shell launcher: skips it)' : 'It is not under way'}">Cancel</button>
        <button class="small" data-run="again1" ${busy || r.problem || r.never ? 'disabled' : ''} title="${busy ? (copyingBack(x) ? 'Its files are being copied back: a moment' : 'It is under way: Cancel it first') : r.problem ? `It cannot run: ${esc(msgT(r.problem))}` : r.never ? `Its point is never run on ${esc(tT(r.target))}: ${esc(r.never)} (a rule of the study: Settings → What runs where)` : 'One new run of its point (of its points the study has), with the study as it is now; this one stays as it ran'}">${b && b.kind === 'try' ? 'Try' : 'Run'} again</button>`}
        ${fetchBtn1(x)}${acceptBtn1(r)}${countBtn(r, b)}${r.gone ? '' : `<button class="small" data-run="never1" title="${r.never ? `Its point is never run on ${esc(tT(r.target))}: ${esc(r.never)} (a rule of the study: Settings → What runs where)` : `Never run its point on ${esc(tT(r.target))} (e.g. sbatch refuses it): a rule of the study that catches it, shown first, to widen there; Try and Run leave it out`}" ${r.never ? 'disabled' : ''}>Never run…</button>`}
        <button class="small danger" data-run="reset1" ${busy ? 'disabled' : ''} title="${busy ? (copyingBack(x) ? 'Its files are being copied back: a moment' : 'It is under way: Cancel it first') : 'Delete this run: its files copied back, its row in the results and its state go, and its directory on the machine if ticked (asks first); the other runs of its point stay; its tab closes'}">Delete…</button>`)(UNDER_WAY.includes(x.state) || copyingBack(x))}</span></div>
    ${historyHtml(x)}${givenLine(r)}${nowLine(r)}${placesLine(r)}${runValsHtml(x)}
    ${copyingBack(x) ? `<div class="banner info" style="margin:6px 0">It ended ${agoT(x.finished || x.copying)}: its files are being copied back (since ${fmtSecs(Date.now() / 1000 - x.copying)}), its values taken then. Until they are here: as they are on the machine.</div>` : ''}
    ${r.gone ? `<div class="banner warn" style="margin:4px 0">No longer in the study: ${esc(r.gone)}. It stays as it ran (its output, its files) until Delete; it cannot be run again as it is${x.lacks ? ', unless it is given what it had (above)' : ''}.</div>` : ''}
    ${x.state === 'waiting' ? `<div class="banner warn waits" style="margin:6px 0">${waitsHtml(x.waits, true, x.after)}${x.reason && !x.reason.startsWith('for the warm-up run') ? ` <span class="meta">(${esc(x.reason)})</span>` : ''}</div>` : ''}
    ${x.state === 'submitting' ? `<div class="banner info pulse" style="margin:6px 0">Submitting: <span${submitTick(x)}>${esc(submitStep(x))}</span></div>` : ''}
    ${x.run_dir ? `<div class="meta pathline">${pathCopy(x.run_dir, 'the run\'s directory on the machine', 70)}${r.instance ? ` <span class="mono" title="the build it ran with: ${esc(instT(r.instance))}">${esc(instT(r.instance))}</span>` : ''}</div>` : ''}
    ${never ? '' : runSourceHtml(r, L.source, L)}
    ${errorsHtml(x, r.never)}
    ${!never && RUN_FAILED.includes(x.state) && (x.problems || []).length ? `<div class="meta">values not taken (it failed): ${esc(x.problems.join('; '))}</div>` : ''}
    ${pointRunsHtml(d, r)}
    ${never ? '<p class="meta">It never ran: nothing on the machine.</p>' : `${logAskHtml(x)}${L.error ? noAnswerHtml(L.failed || new Error(L.error), 'runlog') : app.runLog ? runLogFilesHtml(x, L) : app.runLogWait ? '' : '<p class="meta pulse">loading…</p>'}`}</div>`;
}
// its output being asked of its machine (for a while), or what that said, above the output as last seen
function logAskHtml(x) {
  const W = app.runLogWait, E = app.runLogErr;
  return W && W.pick === x.id ? askingHtml(W.on, W.since) : E && E.pick === x.id && !(app.runLog || {}).error ? noAnswerHtml(E.e, 'runlog') : '';
}
// what to source on the machine for a run's environment as its job had it (in a shell of one's own: a login node or
// an allocation); a uenv it ran in: started first
function runSourceHtml(r, src, L) {
  if (!src || !src.lines) return '';
  const m = esc(mT(String(r.target || '').split(/[%@]/)[0]));
  const g = [...src.uenv ? [{text: src.uenv, why: 'it ran in a uenv: start it first (it opens a shell in the uenv)'}] : [], {text: src.lines.join('\n'), why: 'its environment: source it'}];
  return `<div class="runsrc" style="margin-top:6px"><div class="meta">Its environment, as its job had it before the launch: source it on ${m} (a login node, or your own allocation; it runs nothing)</div>
    ${guideHtml(g)}
    ${src.shared_dir ? `<div class="meta">its shared directory (<code>{shared_dir}</code>, <code>$SHIPYARD_SHARED_DIR</code>): ${pathCopy(src.shared_dir, 'the shared directory')}</div>` : ''}
    <div class="meta">then e.g. <code>ldd</code> the program; <code>$SHIPYARD_LAUNCH</code> is what the job ran in its directory (<code>bash job.sh</code>: the launch is in its ${scriptKey(L) ? `<a href="#" data-logtab="${esc(scriptKey(L))}">job.sh</a>` : '<code>job.sh</code>'})</div></div>`;
}
// A run's files, browsed (below its tabs): one directory at a time, copied back, on the machine or its shared
// directory; a file opened is a tab of its own (@b:WHERE:PATH): its end (or its start) in the log view, below
const BR_WHERE = {local: 'copied back', machine: 'on the machine', shared: 'shared directory'};
const BR_WHY = {local: 'the files copied back (here)', machine: "the run's directory on the machine (all it wrote, also what was not copied back)", shared: 'its shared directory on the machine ({shared_dir}: shared with other runs of the study, never copied back)'};
export const brKey = (w, p) => `@b:${w}:${p}`;
export const brOf = k => { const m = /^@b:(\w+):([\s\S]*)$/.exec(k || ''); return m ? {where: m[1], path: m[2]} : null; };
// the tabs stdout and stderr: shortcuts to the file of that name in Files (copied back, or on the machine while it is
// not: as the log has it), with all it has there; none (null) while the run has no directory yet
export const isStd = t => t === 'stdout' || t === 'stderr';
// its job.sh: a tab of its own (copied back, or on the machine); null: neither (its directory there another run's now, not copied back)
const scriptKey = L => L && L.script ? brKey(L.script, 'job.sh') : null;
export const stdKey = (L, t) => isStd(t) && L && L.more ? brKey(L.more.where === 'copied back' ? 'local' : 'machine', t) : null;
export const shownKey = () => { const r = runById(app.runData, app.runPick), t = r && app.runLog ? runLogTabOf(r.run, app.runLog) : app.runLogTab; return brOf(t) ? t : stdKey(app.runLog, t); };
export function brState() {
  if (!app.runBr || app.runBr.run !== app.runPick) app.runBr = {run: app.runPick, where: null, dir: '', q: '', deep: false, data: null, busy: false, err: null, files: {}, tabs: []};
  return app.runBr;
}
// (asked of the machine, for a while: whom it waits for, x.wait, said where it is shown)
const waitOn = x => ({onwait: w => { x.wait = w; if (app.runBr && app.runBr.run === app.runPick) renderRunInnerKeep({poll: true}); }});
// what the filter of Files looks for: as typed, a backslash before a character taken out (a name copied from the page, escaped as in a shell, finds its file)
const brQ = B => B.q.trim().replace(/\\(.)/g, '$1');
export async function brList() {
  const B = brState(), q = brQ(B);
  B.busy = true;
  try {
    const d = await api(`/api/run/${B.run}/ls?${new URLSearchParams({dir: B.dir, ...(B.where ? {where: B.where} : {}), ...(B.deep && q ? {q, deep: '1'} : {})})}`, undefined, waitOn(B));
    if (app.runBr === B) Object.assign(B, {data: d, where: d.where, dir: d.dir, err: null});
  } catch (e) { if (app.runBr === B) B.err = noAnswerText(e); }
  finally { B.busy = false; B.wait = null; }
}
export async function brLoadFile(k, opts = {}) {
  const B = brState(), o = brOf(k), f = B.files[k] = Object.assign(B.files[k] || {bytes: 20000, start: false}, opts);
  f.busy = true;
  try { const x = await api(`/api/run/${B.run}/file?${new URLSearchParams({where: o.where, path: o.path, bytes: f.bytes, ...f.at != null ? {at: f.at} : f.start ? {from: 'start'} : {}})}`, undefined, waitOn(f)); Object.assign(f, {text: undefined, binary: false, kind: '', from_line: null}, x, {err: null}); }
  catch (e) { f.err = noAnswerText(e); }
  finally { f.busy = false; f.wait = null; }
}
export async function brRefresh() {  // (a run under way: the directory shown and the file open, anew; the server keeps a listing 10 s)
  const r = runById(app.runData, app.runPick);
  if (!r || !(UNDER_WAY.includes(r.run.state) || copyingBack(r.run))) return;
  if (app.runLogTab === FILES_TAB && !(app.runBr.deep && app.runBr.q.trim())) await brList();
  const k = shownKey(), o = brOf(k);
  if (o && o.where !== 'local' && (app.runBr.tabs.includes(k) || isStd(o.path)) && app.runBr.files[k] && !app.runBr.files[k].start) await brLoadFile(k);
}
function brPanelHtml(x) {  // (the tab Files)
  const B = brState();
  const d = B.data;
  if (!d) return `<div class="brpanel">${B.err ? `<div class="banner err" style="margin:0">${esc(B.err)}</div>` : B.wait ? askingHtml(B.wait.on, B.wait.since) : '<p class="meta pulse" style="margin:0">listing…</p>'}</div>`;
  const parts = d.dir ? d.dir.split('/') : [], top = d.root.split('/').filter(Boolean).pop() || d.root;
  const path = [`<a${asBtn()} data-brdir="" title="${esc(shPath(d.root))}">${esc(shPath(top))}</a>`, ...parts.map((p, i) => `<a${asBtn()} data-brdir="${esc(parts.slice(0, i + 1).join('/'))}">${esc(shPath(p))}</a>`)].join(' / ') + ' /';
  return `<div class="brpanel"><div class="brbar">${d.wheres.length > 1 ? d.wheres.map(w => `<button class="small${w === d.where ? ' on' : ''}" data-brwhere="${w}" title="${esc(BR_WHY[w])}">${BR_WHERE[w]}</button>`).join('') : `<span class="meta" title="${esc(BR_WHY[d.where])}">${BR_WHERE[d.where]}:</span>`}
      <span class="brpath">${path}</span>${B.busy ? ' <span class="meta pulse">…</span>' : ''}
      <span style="margin-left:auto" class="row"><input type="text" id="br-q" value="${esc(B.q)}" placeholder="filter names" spellcheck="false" style="width:180px" title="the names of this directory that have this in them (below too: of all below it)">
      <label class="meta" title="search the directories below too (the first ${500} names found)"><input type="checkbox" id="br-deep" ${B.deep ? 'checked' : ''}> below too</label>
      <button class="small" data-brref title="List it anew" aria-label="List it anew">⟳</button></span></div>
    <div class="brfull">${pathCopy(d.root.replace(/\/+$/, '') + (d.dir ? '/' + d.dir : ''), `the directory (${BR_WHERE[d.where]}${d.where === 'local' ? ', on this computer' : ''})`)}</div>
    ${B.wait ? askingHtml(B.wait.on, B.wait.since) : B.err ? `<div class="banner err" style="margin:4px 0">${esc(B.err)}</div>` : ''}<div class="brlist" id="br-list" data-keep="br:${B.run}:${esc(d.where)}:${esc(d.dir)}">${brListHtml()}</div></div>`;  // (where it was scrolled to: kept as it is listed anew)
}
export function brListHtml() {
  const B = app.runBr, d = B && B.data;
  if (!d) return '';
  const q = brQ(B), deep = B.deep && q;
  if (deep && d.q !== q) return '<p class="meta pulse" style="margin:4px">searching…</p>';
  if (!deep && d.q) return '<p class="meta pulse" style="margin:4px">listing…</p>';
  const es = deep ? d.entries : d.entries.filter(e => !q || e.name.toLowerCase().includes(q.toLowerCase()));
  if (!es.length) return `<p class="meta" style="margin:4px">${q ? `No name ${deep ? 'below it ' : ''}has “${esc(B.q.trim())}” in it.` : '(empty)'}</p>`;
  const open = brOf(app.runLogTab), at = p => (d.dir ? d.dir + '/' : '') + p;
  // (sortable by its headers, as the other tables: by size the files by theirs, the directories together by their entries (a text: after the files, the other way before), when changed by the time)
  return `<table id="br-table"><tr><th>name</th><th class="num">size</th><th>modified</th><th></th></tr>${es.map(e => { const p = at(e.name);
    return e.dir ? `<tr${ROW_TAB} data-brdir="${esc(p)}" title="${esc(shPath(p))}/"><td class="mono" data-sort="${esc(e.name)}">▸ ${esc(shPath(e.name))}/</td><td class="num meta" data-sort="${e.n == null ? '' : `${e.n} entries`}">${e.n == null ? '' : `${e.n} entr${e.n === 1 ? 'y' : 'ies'}`}</td><td class="meta" data-sort="${e.mtime ?? ''}" title="${esc(brTimes(e))}">${esc(fmtWhen(e.mtime))}</td><td>${brTags(d.where, e)}</td></tr>`
      : `<tr${ROW_TAB} data-bropen="${esc(p)}" class="${open && open.where === d.where && open.path === p ? 'on' : ''}" title="${esc(shPath(p))}: open it"><td class="mono" data-sort="${esc(e.name)}">${esc(shPath(e.name))}</td><td class="num meta" data-sort="${e.size ?? ''}">${e.size == null ? '' : fmtSize(e.size)}</td><td class="meta" data-sort="${e.mtime ?? ''}" title="${esc(brTimes(e))}">${esc(fmtWhen(e.mtime))}</td><td>${brTags(d.where, e)}${e.local === false ? ' <span class="meta" title="not copied back: only in its directory on the machine">machine only</span>' : ''}</td></tr>`; }).join('')}</table>${d.cut ? `<p class="meta" style="margin:4px">${deep ? `the first ${es.length} found` : `the first ${es.length} entries`}: ${deep ? 'more have it in their name' : 'there are more (filter, or search below)'}</p>` : ''}`;
}
// a file's times: modified; changed, created (of one copied back: the original's, as they were there; –: its file system keeps none)
const brTimes = e => e.mtime == null ? '' : [`modified ${fmtWhenS(e.mtime)}`, ...'ctime_there' in e ? [`changed there ${fmtWhenS(e.ctime_there)}`, `created there ${fmtWhenS(e.btime_there) || '–'}`]
  : e.ctime ? [`changed ${fmtWhenS(e.ctime)}`, `created ${fmtWhenS(e.btime) || '–'}`] : []].join(' · ');
// its marks, as the tabs have them: shared (a file of the shared directory), output (an output file of the study)
const brTags = (where, e) => (where === 'shared' ? `<span class="shared" title="${esc(BR_WHY.shared)}">shared</span>` : '')
  + (e && e.output ? `<span class="shared outtag" title="${esc(`the output file ${e.output} of the study (Settings → Output: ${e.output_path})${e.not_expected ? `: not expected of this run (${e.not_expected})` : ''}`)}">output${e.not_expected ? ', not expected' : ''}</span>` : '')
  + (e && e.here ? `<span class="shared heretag" title="${e.here === 'made' ? (e.dir ? 'nothing in it was copied back by shipyard: made here, after the run (by a script of yours …)' : 'not copied back by shipyard: made here, after the run (by a script of yours …); not on the machine') : 'copied back by shipyard, changed here since'}">${e.here === 'made' ? 'made here' : 'changed here'}</span>` : '');
function brFileHtml(k) {
  const B = app.runBr, o = brOf(k), f = B && B.files[k];
  if (!f || (f.busy && f.text === undefined && !f.binary)) return f && f.wait ? askingHtml(f.wait.on, f.wait.since) : '<p class="meta pulse">loading…</p>';
  const err = f.err ? `<div class="banner err">${esc(f.err)}</div>` : '';  // (above what was shown of it, if anything)
  if (err && f.text === undefined && !f.binary) return err;
  const dl = o.where === 'local' ? `<a href="/api/run/${B.run}/download?${new URLSearchParams({path: o.path})}" download><button class="small" tabindex="-1">Download</button></a>` : '';
  const shown = f.text === undefined ? 0 : new Blob([f.text]).size, around = f.at != null && f.from_line != null && f.cut;  // (around an error's line)
  const head = `${err}<div class="row meta" style="margin-bottom:4px"><code>${esc(shPath(o.path))}</code> · ${BR_WHERE[o.where]} · ${fmtSize(f.size)}${f.mtime ? ` · <span class="brtimes">${esc(brTimes(f))}</span>` : ''}${around ? ` · <span class="brat">around line ${(f.hit ?? f.at_line) + 1} shown</span> (${fmtSize(shown)})` : f.cut ? ` · ${f.start ? 'its start' : 'its end'} shown (${fmtSize(Math.min(shown, f.size))})` : ''}
    ${around ? '<button class="small" data-brfrom="start">the start</button><button class="small" data-brfrom="end">the end</button>' : f.cut ? `<button class="small" data-brfrom="${f.start ? 'end' : 'start'}">${f.start ? 'the end' : 'the start'}</button>` : ''}${f.cut && f.bytes < 4000000 ? `<button class="small" data-brmore title="4 times as much">more</button>` : ''}${f.busy ? ' <span class="pulse">…</span>' : ''}${dl}</div>`;
  if (f.binary) return head + `<p class="meta">Not text${f.kind ? `: ${esc(f.kind)}` : ''}.${o.where === 'local' ? '' : ' Download: only the files copied back.'}</p>`;
  const caps = o.where === 'shared' ? [] : capsOf(app.runLog, o.path), at = `style="max-height:50vh" data-keep="log:${B.run}:${esc(k)}"`;
  const from = f.from_line != null ? f.from_line : 0;  // (its first line's number: a slice around a line)
  if (caps.length) return head + (f.text ? captureView(f.text, caps, at, from) : captureHead(caps) + '<p class="meta">(empty)</p>');
  return head + (f.text ? logView(f.text, at, from) : '<p class="meta">(empty)</p>');
}
// stdout, stderr: as opened from Files (loaded then, once; till then the log's end); '' while the run has no directory
function stdView(tab, L) {
  const k = stdKey(L, tab), B = brState();
  if (!k) return '';
  const f = B.files[k];
  if (!f) { B.files[k] = {bytes: 20000, start: false}; brLoadFile(k).then(() => { if (app.runBr === B) renderRun(); }); }
  if (f && (f.text !== undefined || f.binary || f.err)) return brFileHtml(k);
  return '';  // (loading: the log's text meanwhile)
}
// The tabs: stdout, stderr, the files opened from Files (each with ✕; the one a failed run's reason is in opened at first)
function runLogFilesHtml(x, L) {
  const tab = runLogTabOf(x, L), files = L.files || [], m = RUN_FAILED.includes(x.state) && /\(in (.+)\)$/.exec(x.error || '');
  const text = tab === 'stdout' || tab === 'stderr' ? L[tab] : L.file === tab ? L.text : null, B = brState();
  const own = (L.more || {}).own || 0, nAll = files.length + ((L.more || {}).over || 0) + ((L.more || {}).other || 0) + own, sk = scriptKey(L);
  const reasonIn = k => m && brOf(k) && brOf(k).where === 'local' && brOf(k).path === m[1];  // (where the reason it failed is)
  const tabA = (name, label, title, pre = '') => [name, pre + esc(label), title, reasonIn(name) ? 'bad' : ''], opened = B.tabs.filter(k => k !== sk);
  return `${tabsHtml([tabA('stdout', 'stdout' + (L.stdout ? '' : ' (empty)'), "the run's standard output"), tabA('stderr', 'stderr' + (L.stderr ? '' : ' (empty)'), "the run's standard error"),
      ...sk ? [tabA(sk, 'job.sh', `the job script it ran (its job.sh${L.script === 'local' ? ', copied back)' : ', on the machine)'}`)] : [],
      ...opened.map(k => { const o = brOf(k);
        return tabA(k, shPath(o.path), `${shPath(o.path)}: ${BR_WHY[o.where]}${reasonIn(k) ? ': where the reason it failed is' : ''}`, (o.where === 'machine' ? `<span class="shared" title="${esc(BR_WHY.machine)}">machine</span>` : '') + brTags(o.where, B.files[k])); }),
      tabA(FILES_TAB, `Files${nAll ? ` (${nAll})` : ''}`, `Browse the run's files${own ? ` (${nAll}: ${nAll - own} it wrote, ${own} shipyard's: stdout, stderr, job.sh, shipyard.*)` : ''}: copied back, in its directory on the machine, its shared directory; a file opened is a tab of its own`)], tab, 'logtab',
      {label: 'The output of the run', extra: k => opened.includes(k) ? closeBtn(`data-brclose="${esc(k)}"`, `Close ${shPath(brOf(k).path)}`, 'brx', 'Close this tab') : ''})}
    ${!files.length && RUN_FAILED.concat(['completed']).includes(x.state) && !copyingBack(x) ? `<p class="meta">No other files${x.state === 'completed' || RUN_FAILED.includes(x.state) ? ' copied back: the study\'s collect names the files to copy back; the others stay in its directory on the machine' : ''}.</p>` : ''}
    ${tab === FILES_TAB ? brPanelHtml(x) : brOf(tab) ? brFileHtml(tab) : stdView(tab, L) || (text == null ? '<p class="meta pulse">loading…</p>' : text ? (L.cut && L.file === tab ? '<p class="meta">its end only</p>' : '') + logView(text, `style="max-height:50vh" data-keep="log:${x.id}:${esc(tab)}"`) : '<p class="meta">(empty)</p>')}`;
}
