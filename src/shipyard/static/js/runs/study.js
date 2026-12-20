// A study: its repeats and warm-up runs, loading it and its form, its study.toml as text
import {app} from '../app.js';
import {formCheck, formCheckReset, tomlCheckHtml, tomlLineGo} from '../form/check.js';
import {NOT_SAVED} from '../form/editor.js';
import {errHtml} from '../form/fields.js';
import {hadOf} from '../form/had.js';
import {saveStudy, studySaveFailed} from '../form/jobs.js';
import {takeOnlyCode} from '../form/model.js';
import {resetKnown} from '../form/phcheck.js';
import {schedulePreview} from '../form/preview.js';
import {formChanges, formDirty, normForm, readStudyForm} from '../form/read.js';
import {vhistHtml, vhistLoad, vhistOf} from '../history.js';
import {buildT, msgT, setTitles, tT} from '../lib/names.js';
import {isFailed} from '../lib/load.js';
import {belowHead} from '../lib/reveal.js';
import {toast, toastError} from '../lib/toast.js';
import {$, MEANWHILE, agoT, api, apiKept, asBtn, badge, conflictHtml, esc, fmtWhen, ico, same, tagOf} from '../lib/util.js';
import {connLost, outage, refreshSoon} from '../live.js';
import {dirtyHere, go, setTitle, syncRoute, view} from '../nav.js';
import {loadDataTab, loadResults} from './data.js';
import {chosenIn, chosenSave, resolveChosen} from './chosen.js';
import {RUN_FAILED} from './facts.js';
import {fetchAsked} from './fetch.js';
import {loadOvAttn, loadOvLog, ovAttnTag, ovLogTag} from './overview.js';
import {headNow, keepPlan, keepPlansOf, part, workingOf, workingTip} from './parts.js';
import {brRefresh, loadRunLog, renderRun, renderRunAround, renderRunInnerKeep, renderRunList, runBadge} from './view.js';
import {loadVerify} from './verify.js';
import {isPoints} from '../points/facts.js';
import {loadPoints, ptTag} from '../points/grid.js';
import {loadPoint, ptTabTag} from '../points/ptab.js';
import {jobsTag, loadJobs} from '../points/jobs.js';
// a warm-up repeat (the study's warmup = N: its first N repeats): runs before the others, e.g. to fill a tune cache;
// left out of summary.csv and the plots (in results.csv)
const WARM_TIP = 'a warm-up repeat: runs before the other repeats of its point (e.g. to fill a tune cache); left out of summary.csv and the plots, in results.csv';
export const isWarm = x => !!(x && x.warm);  // (each run says whether it is one)
export const hasWarm = d => !!d && !!(d.warmup || [...(d.runs || []), ...(d.gone || [])].some(r => r.warm));  // (a study with warm-up runs)
// which repeats Plot, Results and Post-process use (a study with warm-up repeats): the others (default), the warm-up
// ones, or both. The study's show_repeats (saved with the plots: Plot → Save); summary.csv and results.csv stay as they are
const REPS_OF = {repeats: {warm: false, rep: true}, warmup: {warm: true, rep: false}, both: {warm: true, rep: true}};
const savedReps = () => (app.runData && app.runData.name === app.runSel && app.runData.show_repeats) || 'repeats';
export const repsNow = () => app.runReps || REPS_OF[savedReps()] || REPS_OF.repeats;
export const repsOk = (x, warmup) => !warmup ? true : isWarm(x) ? repsNow().warm : repsNow().rep;
export const repsArg = () => repsNow().warm ? (repsNow().rep ? 'both' : 'warmup') : 'repeats';
export const repsDirty = () => repsArg() !== savedReps();
export const repsText = () => repsNow().warm ? (repsNow().rep ? 'warm-up and repeat runs' : 'only the warm-up runs') : 'without the warm-up runs';
export function repsHtml(warmup) {  // (the two boxes; none without warm-up repeats)
  if (!warmup) return '';
  const box = (k, l, t) => `<label title="${esc(t)}"><input type="checkbox" data-reps="${k}" ${repsNow()[k] ? 'checked' : ''}> ${l}</label>`;
  return `<span class="row meta" style="gap:10px" title="the runs Plot, Results and Post-process use (the same for the three; summary.csv and results.csv stay as they are)">${box('warm', 'warm-up runs', 'the warm-up runs (of each batch of runs of a point: the first ones)')}${box('rep', 'repeat runs', 'the repeats after the warm-up')}${repsDirty() ? `<span class="meta" title="saved with the plots (show_repeats in study.toml)">${app.runTab === 'plot' ? 'not saved yet' : 'not saved yet: Save in Plot'}</span>` : ''}</span>`;
}
export const warmBadge = x => isWarm(x) ? ` <span class="badge warm" title="${esc(WARM_TIP)}">warm-up</span>` : '';
// --- run: studies ---------------------------------------------------------------------------------------
// A study (its study.toml): its points × targets × repeats, the builds they need, their jobs and results.
export let runList = null;
let runAt = 0;
export let runMeta = {locations: [], codes: {}, machines: {}};
export const runBuildSel = new Set();  // (the builds Build is limited to, ticked in the tab Builds: target and instance; none: what the runs need)
export const bselKey = b => (b.code || '') + ' ' + b.target + ' ' + b.variant;  // (not \0: an attribute cannot hold it)
export const needsBuild = b => !['up to date', 'running', 'starting', 'queued', 'error'].includes(b.state);
export const runGroupsText = d => {  // (the study's run groups, and whether other builds run alone)
  const all = Object.entries(d.targets_of || {}).flatMap(([c, o]) => Object.keys(o).map(v => `${c}:${v}`)), n = d.run_groups.flat().length;
  return (d.run_groups.length > 1 ? 'run groups: ' : 'run group: ') + d.run_groups.map(g => g.map(b => esc(buildT(b))).join(' + ')).join('; ') + (n < all.length ? ', the others a run of each' : '');
};
export const runIn = r => (!app.runChosen.size || chosenIn(app.runChosen, r)) && (!app.runOn || r.target === app.runOn);  // (a run the actions are for: of the chosen, else any)
export const chosenKept = () => chosenSave(app.runSel, app.runChosen);  // (kept for this browser tab: runs/chosen.js)
export const bOn = b => !app.runOn || b.target === app.runOn;  // (a build shown in the tab Builds, and that Build may act on)
// (which runs count changed: what Post-process and Plot have of them, asked for anew)
export function resultsAnew() {
  if (app.runPost) { app.runPost.out = null; app.runPost.run = null; app.runPost.realRuns = null; }
  if (app.runPlot) { app.runPlot.out = null; app.runPlot.cache = []; }
}
export const runBusy = new Set();  // (the actions under way: build, missing (Run), failed, cancel, poll)
export const UNDER_WAY = ['waiting', 'submitting', 'pending', 'running'];
export const RUN_ENDED = ['completed', ...RUN_FAILED];  // (ended: the values it has are data, a run that failed too)
export const JOB_WIDE = ['elapsed_s', 'node_hours'];  // (a run's own: of completed runs only)
export function instancesHtml(list) {
  if (!list || !list.length) return '';
  return `<details class="meta"><summary>${list.length} build${list.length > 1 ? 's' : ''} of studies</summary><div class="instlist">${list.map(i =>
    `<div>${badge(i.state)}<span class="mono">${i.recipe ? '+' + esc(i.recipe) : ''}${i.commit ? ' @ ' + esc(i.commit) : ''}</span>
      <span>build ${i.build}${i.finished ? ' · ' + agoT(i.finished) : ''}</span>${i.studies.length ? `<span>studies: ${i.studies.map(n => `<a href="#/runs/${esc(n)}">${esc(n)}</a>`).join(', ')}</span>` : ''}
      <span>last used ${agoT(i.last_used)}</span></div>`).join('')}</div></details>`;
}
let runLater = null;
// What of the study is worked out anew, the last known shown meanwhile: said beside its title (head.js), asked for again
// when the server tells it is there (or soon). r: an answer of apiKept, or none
export function worked(key, r = {}) {
  if (r.working) app.runWorking[key] = r.at || 0; else delete app.runWorking[key];
  const el = $('#run-view [data-working]');
  if (el) Object.assign(el, {hidden: !workingOf().length, title: workingTip()});
  clearTimeout(runSoon);
  if (Object.keys(app.runWorking).length) runSoon = setTimeout(refreshSoon, 2000);
}
let runSoon = null, runOwed = false;  // (owed: what the user asked for was drawn of the last known)
let formBusy = false, outBusy = null;  // (the form is being loaded; the run whose output is)
const runAsked = new Set();  // (what loadRun asked, till it is answered)
// (none of the study asked for any more: its answers waited for, 10 s at most (a study being deleted, app.runDeleting: 404 once it is))
export const runSettled = () => Promise.race([Promise.allSettled([...runAsked]), new Promise(res => setTimeout(res, 10000))]);
const FORM = '#study-form, #study-toml, #study-hist';
// The list of studies, the study chosen and what its tab shows, asked for beside each other, each drawn when it is in
// (runs/parts.js). now: the user asked for it: drawn now, also its form; 'open': only opened (what is known will do, told when it
// is anew); true: after an action (its outcome: waited for longer)
export async function loadRun(now) {
  if (view !== 'run') return;
  const pause = Object.keys(app.runWorking).length ? 500 : 5000;  // (not every 2.5 s; a change meanwhile: then; one being worked out: when it is there)
  if (!now && Date.now() - runAt < pause) {
    clearTimeout(runLater); runLater = setTimeout(refreshSoon, pause - (Date.now() - runAt));
    return;
  }
  clearTimeout(runLater);
  runAt = Date.now();
  for (const k of ['verify', 'results']) if (app.runTab !== k && !(k === 'verify' && app.runTab === 'overview')) delete app.runWorking[k];  // (no longer looked at)
  const want = app.runSel, of = '/api/study/' + encodeURIComponent(want), fresh = {now: now === true};
  if (now === true) runOwed = true;  // (until it is drawn)
  const turn = {now, want, lacked: !app.runData, wasFailed: isFailed(app.runData), planned: false};
  // (a study not there (404): said so, not asked for again while the list does not have it; listed again (restored, made,
  // renamed back): asked for)
  const gone = () => isFailed(app.runData) && app.runData.failed.status === 404 && app.runData.for === want;
  const listed = () => Array.isArray(runList) && runList.some(s => s.name === want);
  const list = part('list', apiKept('/api/studies', fresh), (r, e) => listIn(turn, r, e), {any: true});
  if (app.runNew || !want || app.runDeleting === want) return list;  // (one being deleted: not asked for meanwhile, 404 once it is)
  if (gone()) { await list; if (app.runSel !== want || !listed()) return; }
  // (its form, as soon as the tab is Settings or the study does not read: asked for again when its files changed, by the list)
  const form = async () => {
    if (app.runSel !== want || gone() || app.runFormFor === want || !(app.runTab === 'settings' || (app.runData && app.runData.error))) return;
    formBusy = true;
    await part('form', loadStudyForm(), () => { formBusy = false; drawStudy(turn, {form: true}); }, {any: true});
  };
  const head = turn.lacked || turn.wasFailed ? part('head', api(of + '/head'), (r, e) => headIn(turn, r, e)).then(form) : null;
  const plan = part('plan', apiKept(of, fresh), (r, e) => planIn(turn, r, e));
  const parts = [head, plan.then(form), form(), list.then(form)];
  if (app.runTab === 'verify' || app.runTab === 'overview') parts.push(part('verify', loadVerify(false, fresh.now && app.runTab === 'verify'), () => drawStudy(turn)));  // (built since, the job script changed: outdated; the Overview's line)
  if (app.runTab === 'overview') parts.push(part('attn', loadOvAttn(fresh.now), () => drawStudy(turn)), part('since', loadOvLog(want, fresh.now), () => drawStudy(turn)));  // (Needs attention, its log: when they changed)
  if (app.runTab === 'results') parts.push(part('results', loadResults(fresh.now), () => drawStudy(turn)));  // (of the runs chosen: Data)
  if (['points', 'point', 'jobs'].includes(app.runTab) || isPoints(app.runData) || isPoints(app.runHead) || isPoints(headNow(runList))) turn.points = true, parts.push(part('points', loadPoints(fresh.now), () => drawStudy(turn)));  // (a study of data points: its own answer)
  if (app.runTab === 'jobs') parts.push(part('jobs', loadJobs(fresh.now), () => drawStudy(turn)));  // (its jobs by Collect)
  if (app.runTab === 'point') parts.push(part('point', loadPoint(fresh.now), () => drawStudy(turn)));  // (a data point's tab: its repeats, its attempt shown)
  if (app.runPick && app.runTab === 'run' && outBusy !== app.runPick) {  // (the run tab shown: its output; not waited for: its machine may not answer)
    const pick = outBusy = app.runPick, files = async () => { if (app.runPick === pick && app.runTab === 'run' && app.runBr && app.runBr.run === pick) await brRefresh(); };
    part('log', loadRunLog(plan).then(files), () => drawStudy(turn)).finally(() => { if (outBusy === pick) outBusy = null; });
  }
  const all = Promise.all(parts);
  runAsked.add(all);
  try { await all; } finally { runAsked.delete(all); }
}
function listIn(turn, r, e) {
  const {now} = turn;
  if (e && connLost(e)) { outage(e); return; }  // (no answer, signed out: the banner under the header; the list as it was)
  if (e) runList = {failed: e};  // (the list says so, with Retry: lib/load.js)
  else {
    worked('list', r);
    if (r.data) { runList = r.data.studies; runMeta = r.data; setTitles(r.data.titles); keepPlansOf(runList.map(s => s.name)); } else if (isFailed(runList)) runList = null;  // (none known yet: loading)
  }
  if (app.runNew && !runList) return;
  if (app.runNew) {  // (a new study, maybe opened meanwhile: drawn once the list is in, its form with the only code; then only when asked, what is typed kept)
    renderRunList({poll: !now});
    const there = !!$('#study-form');
    if (now && there) app.runForm = readStudyForm();  // (drawn anew; else not read: a name half typed is a rename once left)
    if (takeOnlyCode() || now || !there) renderRunInnerKeep({poll: !now && !there});
    return;
  }
  if (!(r && r.working)) studyLive();  // (its form loaded again, above; not by the last known while a new one is worked out: its time may be of before a change, Save's own)
  renderRunList({poll: !now});
  if (app.runSel === turn.want) drawStudy(turn);
}
// (what the study is, without its plan: drawn when that is not in yet; one that does not read: as its plan says it)
function headIn(turn, r, e) {
  if (turn.planned && !isFailed(app.runData)) return;  // (the plan in first; one that failed: the head above its error)
  if (e && connLost(e)) { outage(e); return; }
  if (e && e.status !== 404) return;  // (its plan says why)
  if (e) app.runData = {failed: e, for: turn.want};
  else if (r.error) app.runData = r;
  else app.runHead = r;
  pointsTab(r);
  pointsToo(turn, r);
  setTitle();
  drawStudy(turn, {main: true});
}
function planIn(turn, r, e) {
  if (e && connLost(e)) { outage(e); return; }  // (the study as it was)
  worked('plan', r || {});
  if (e) app.runData = {failed: e, for: turn.want};  // (the pane says so: not there, or under its head the error with Retry)
  else if (r.data) { app.runData = app.runHead = r.data; keepPlan(turn.want, r.data, r.at); if (!r.working) chosenGone(r.data); pointsTab(r.data); pointsToo(turn, r.data); }
  else if (isFailed(app.runData)) app.runData = null;
  turn.planned = true;
  drawStudy(turn, {main: true});
  fetchAsked();  // (Activity's Fetch…: its dialog)
}
// (found to be a study of data points, its points not asked for yet by this turn (not known when it began): asked now)
function pointsToo(turn, h) {
  if (!isPoints(h) || turn.points || (app.ptData && app.ptData.name === turn.want)) return;
  turn.points = true;
  part('points', loadPoints(turn.now === true), () => drawStudy(turn));
  if (app.runTab === 'results') part('results', loadResults(turn.now === true, true), () => drawStudy(turn));  // (its Current too: the server's)
}
// (a study of data points shown on Runs, a link of before: on Data points; one of runs on Data points: on Runs)
function pointsTab(h) {
  const to = isPoints(h) ? app.runTab === 'runs' && 'points' : ['points', 'point', 'jobs'].includes(app.runTab) && h && !h.error && 'runs';
  if (to) { app.runTab = to; syncRoute({push: false}); }
}
// (of the chosen, the runs deleted and the points no longer in the study: dropped, said once; of a plan worked out, not the
// last known meanwhile, which may lack runs made since)
function chosenGone(d) {
  if (app.runSel !== d.name || !app.runChosen.size) return;
  const {gone} = resolveChosen(app.runChosen, d);
  if (!gone.length) return;
  for (const k of gone) app.runChosen.delete(k);
  chosenKept();
  toast(`${gone.length} chosen ${gone.length > 1 ? 'are' : 'is'} gone: deleted, or no longer in the study`, {kind: 'info'});
}
// The study drawn as a part of it came in; main: its plan (or head), form: its form. A poll's only when something changed (or
// runs are running: their times), and never its form or while one is in a text field, a list or the editor
function drawStudy(turn, {main = false, form = false} = {}) {
  const {now} = turn, shown = !!document.querySelector(`#run-view :is(${FORM})`);
  if (app.runNew || formBusy && !form && shown) return;  // (the form loaded again: drawn with it)
  if (now === true && app.runData && !turn.planned) return;  // (an action's outcome, not before it is in)
  const ae = document.activeElement, V = app.runVerify, R = app.runRes, d = app.runData;
  const key = JSON.stringify([Array.isArray(runList) ? tagOf(runMeta) : runList, tagOf(d), d && !isFailed(d) ? 0 : app.runHead, app.runLog, app.runLogErr, V && {...V, data: tagOf(V.data)}, R && {...R, out: tagOf(R.out)}, app.runTab === 'verify' && Math.floor(Date.now() / 60000), app.runTab === 'overview' && [ovAttnTag(), ovLogTag()], ptTag(), ptTabTag(), jobsTag()]);  // (Verify: its 'checked … ago')
  const typing = ae && $('#run-view').contains(ae) && (ae.tagName === 'TEXTAREA' || ae.tagName === 'SELECT' || (ae.tagName === 'INPUT' && ae.type !== 'checkbox'));
  const running = d && d.runs && [...d.runs, ...(d.gone || [])].some(r => r.run && r.run.state === 'running');
  // (a failure drawn in place of Post-process or Plot, as the poll found it, and they again once it is over: unless changes
  // not saved are there)
  const failing = (turn.wasFailed || isFailed(d)) && !dirtyHere();
  const own = app.runSel && !failing && (['settings', 'process', 'plot'].includes(app.runTab) || (d && d.error));  // (the form, Post-process, Plot: only when asked)
  const working = workingOf().length || runMeta.working, lacks = app.runTab === 'settings' && !shown && !!app.runForm && Array.isArray(runList);
  const late = !now && (turn.lacked && main || lacks || runOwed && !working && !typing && !dirtyHere());  // (there now: drawn as asked for, e.g. a code added since among the form's)
  runOwed = working ? !!now || runOwed : runOwed && !now && !late;
  const same = key === app.runShown;
  if (now ? same && !main && !form : !form && !late && (own || typing || same && !(main && running))) return;
  app.runShown = key;
  // (asked for, or an action's end: the form as it is, maybe being filled in; one loaded again with a field of it in
  // focus, nothing typed: drawn now, typed into the one before it would be lost. What comes late waits while the user types)
  if (form || !now && !late || !renderRunAround()) renderRunInnerKeep({poll: now !== true && !(form && typing)});
  if (now && main && turn.planned && (app.runTab === 'process' || app.runTab === 'plot')) loadDataTab();  // (another choice of the runs, by its URL)
}
// (sent: {form} or {raw}, just saved: what is typed since stays, not saved)
export async function loadStudyForm(sent = {}) {
  const want = app.runSel, seq = ++app.runFormSeq, late = () => app.runSel !== want || app.runFormSeq !== seq;  // (another study chosen meanwhile, or loaded anew: that one's)
  app.runFormFor = want; if (!sent.form) app.runForm = null; app.runFormInfo = {}; app.runFormDirty = false; app.runFormErr = null; app.runConflict = null; app.runRestore = null; app.runRestoreOf = null;
  app.runPrev = null; app.runPrevPick = null; app.runTest = null;
  if (!sent.form) app.jobOpen = {};  // (saved: the job scripts opened stay so, one being typed in)
  app.runProf = {}; app.runSrc = {busy: false, out: null, sent: null}; app.runProgs = {busy: false, out: null}; app.runPatch = {busy: false, files: null, key: null, err: null, find: '', open: null, browse: false, dirs: new Set(), tree: null}; clearTimeout(app.runBuilds.timer); app.runBuilds = {busy: false, out: null, sent: null, timer: null};
  const tomlOn = !!(runToml && runToml.on && runToml.name === app.runSel);
  runToml = null; formCheckReset(); resetKnown();
  try {
    const r = await api(`/api/study/${encodeURIComponent(want)}/form`);
    if (late()) return;
    const typed = sent.form && $('#study-form') && readStudyForm(), raw = sent.raw !== undefined && $('#study-raw') ? $('#study-raw').value : sent.raw;
    const more = typed && !same(normForm(typed), normForm(sent.form)) || raw !== sent.raw;
    app.runForm = typed && more ? {...typed, was: {}} : r.form;  // (renamed since the study was saved: none)
    app.runFormInfo = r; app.runFormDirty = more; app.runFormOrig = JSON.parse(JSON.stringify(r.form));
    runToml = {name: app.runSel, on: tomlOn || !!r.toml_error, text: more && !typed ? raw : r.raw || '', orig: r.raw || ''};
    if (app.runHistOpen === app.runSel) { app.runHistOpen = null; runToml.hist = true; runToml.on = false; vhistLoad('studies', app.runSel); }
  }
  catch (e) { if (!late()) { app.runForm = null; app.runFormInfo = {loadError: e.message}; } }
}
export const studyTitle = () => (app.runData && app.runData.name === app.runSel && app.runData.title) || headNow(runList).title;  // (the name shown; runSel: its id)
// The study's study.toml as text (Settings → TOML, as a code's or a machine's): comments stay; saved as typed, checked
// as a whole first. runToml: {name, on (shown instead of the form), text (as typed), orig (as in the file), fromForm
// (text: the form's changes, as TOML)}
export let runToml = null;
export const studyTomlSeg = mode => `<span class="segs" style="margin:0 0 0 10px"><a${asBtn(mode === 'form')} class="${mode === 'form' ? 'on' : ''}" data-stoml="form" title="${app.runFormInfo.toml_error ? 'The file does not read as TOML: put it right in the TOML first' : 'The study as a form, step by step'}">Form</a><a${asBtn(mode === 'toml')} class="${mode === 'toml' ? 'on' : ''}" data-stoml="toml" title="study.toml as text: its comments stay">TOML</a><a${asBtn(mode === 'history')} class="${mode === 'history' ? 'on' : ''}" data-stoml="history" title="Its versions: each save one, what it changed, restoring one">History</a></span>`;
export const restoreBanner = () => !app.runRestore ? '' : app.runRestoreOf ? `<div class="banner info" style="margin-top:8px">Version ${app.runRestore} of the removed study ${esc(app.runRestoreOf.split('~')[0])}, not saved: creating it makes it again, a new study (its history goes on; its id the next one).</div>`
  : `<div class="banner info" style="margin-top:8px">Version ${app.runRestore} of the study, not saved: <b>Save</b> makes it the current one (checked as a whole first); <b>Revert</b> goes back to how it is now.</div>`;
export const conflictBox = () => `<div id="sf-conflict">${conflictHtml(app.runConflict)}</div>`;  // (changed since the form was loaded)
// The study's files changed on disk or in another page (its time in the list, against the form's): the form, shown and
// nothing changed in it, loaded again (true); changed in it, nothing anew: a banner (its Save would overwrite that)
function studyLive() {
  const s = app.runSel && !app.runNew && app.runForm && app.runFormFor === app.runSel && !(runToml && runToml.hist)
    && !isFailed(runList) && runList.find(x => x.name === app.runSel);
  if (!s || s.mtime === app.runFormInfo.mtime) return false;
  app.runFormInfo.mtime = s.mtime;  // (said once: its base stays the one loaded, Save refused)
  if (!formDirty()) { app.runFormFor = undefined; return true; }
  studyMeanwhile();
  return false;
}
function studyMeanwhile() {
  if (app.runConflict) return;  // (a Save refused: said so already)
  app.runConflict = MEANWHILE; const b = $('#sf-conflict'); if (b) b.innerHTML = conflictHtml(app.runConflict);
}
export function studyHistHtml() {
  if (!vhistOf('studies', app.runSel)) setTimeout(() => {  // (another's History opened meanwhile, a machine's: it said loading… until reloaded)
    if (runToml && runToml.hist && runToml.name === app.runSel && !vhistOf('studies', app.runSel) && !$('#vhist-dlg[open]')) vhistLoad('studies', app.runSel);
  });
  return `<div class="editor" id="study-hist" style="margin-top:8px">
    <div class="row"><h3>${ico('study')}Settings</h3>${studyTomlSeg('history')}
      <span style="margin-left:auto" class="row"><button data-scopy title="A new study of its settings as saved and its pinned commits, nothing else: no runs, results or history (asks first)">Copy…</button><button class="danger" data-sdelete title="Remove the study, its results and collected outputs">Delete</button></span></div>
    <p class="help">Each save of the study is a version: its study.toml, job script and the files it names (from the form, the TOML, Post-process, Plot, a restore); a change made outside shipyard is kept as one when shipyard next looks; between them what was done (Run, Try, Cancel, Delete, …) and what came of it, each version with what ran with it. <b>Restore</b> loads a version into the form (or the TOML, if only study.toml differs: its comments stay), not saved: <b>Save</b> makes it the current one.</p>
    <div class="vhist">${vhistHtml('studies', app.runSel)}</div></div>`;
}
export function studyTomlHtml() {
  const T = runToml, dirty = T.text !== T.orig, err = app.runFormInfo.toml_error;
  return `<div class="editor" id="study-toml" style="margin-top:8px">
    <div class="shead"><div class="row"><h3>${ico('study')}Settings</h3>${studyTomlSeg('toml')}<span class="unsaved" data-stomlstate>${dirty ? NOT_SAVED : ''}</span>
      <span style="margin-left:auto" class="row"><button data-scopy title="A new study of its settings as saved and its pinned commits, nothing else: no runs, results or history (asks first)">Copy…</button><button class="danger" data-sdelete title="Remove the study, its results and collected outputs">Delete</button>
        <button data-stomlrevert ${dirty ? '' : 'disabled'}>Revert</button><button class="primary" data-stomlsave ${dirty ? '' : 'disabled'}>Save</button></span></div></div>
    ${restoreBanner()}${conflictBox()}
    ${T.fromForm && dirty ? '<div class="banner info" style="margin-top:8px">The form\'s changes, as TOML: the file\'s comments are not in it. <b>Revert</b>: the file as it is.</div>' : ''}
    ${app.runFormErr ? `<div class="banner err" style="margin-top:8px">${errHtml(app.runFormErr)}</div>` : ''}
    ${err ? `<div class="banner err" style="margin-top:8px">${esc(err)}<br>It does not read as TOML, so the form cannot show it: put it right here.</div>` : ''}
    <p class="help">The study's <code>${esc(app.runFormInfo.path || 'study.toml')}</code> as it is in the file: its comments stay (the form's Save writes it anew, without them). <b>Save</b> checks it as a whole first, as the form's (nothing is written if it is wrong), then takes the values anew from the runs' files. Its id <code>${esc(app.runSel)}</code> stays (the name shown: <code>title = "…"</code>); the job script and the files it names are files of their own, next to it.</p>
    <textarea class="raw" id="study-raw" data-lang="toml" spellcheck="false">${esc(T.text)}</textarea>${tomlCheckHtml()}</div>`;
}
function studyTomlMark() {  // (typed: changed or not, without drawing it anew)
  const dirty = runToml.text !== runToml.orig;
  app.runFormDirty = dirty;
  const st = $('[data-stomlstate]'); if (st) st.textContent = dirty ? NOT_SAVED : '';
  for (const b of document.querySelectorAll('[data-stomlsave], [data-stomlrevert]')) b.disabled = !dirty;
}
// The study's settings saved as their Save would (the form's, or the TOML's when that is shown; also Copy…'s Save first):
// whether they were (else said where Save says it)
export async function saveSettings() {
  const toml = runToml && runToml.on, b = $(toml ? '#study-toml [data-stomlsave]' : '#study-form > .shead [data-ssave]') || document.createElement('button');
  await (toml ? saveStudyToml(b) : saveStudy(b));
  return !formDirty();
}
async function saveStudyToml(btn, force = false) {  // (force: Save mine anyway)
  const name = app.runSel, raw = runToml.text, gone = () => app.runSel !== name;  // (another study opened meanwhile)
  btn.disabled = true; btn.classList.add('busy');
  try {
    await api(`/api/study/${encodeURIComponent(name)}/toml`, {raw, restore: app.runRestore, base: app.runFormInfo.base, force});
    if (gone()) return toast(`${name}: saved`);
    app.runFormDirty = false; app.runFormErr = null; toast('Saved');
    await loadStudyForm({raw}); renderRun();
    return loadRun(true);
  } catch (e) { gone() ? toastError(e, `${name}: `) : studySaveFailed(e, '#study-toml', btn); }
}
// The changes not saved, from the form into the TOML (to 'toml') or from the TOML into the form ('form'), as the server
// reads them (/api/studies/check): 'done'. What does not go across is asked first: 'discard' (yes), 'stay' (no)
async function carryOver(to) {
  const T = runToml, want = app.runSel, toToml = to === 'toml';
  const body = toToml ? {name: want, location: app.runLoc, form: $('#study-form') ? readStudyForm() : app.runForm, base: app.runFormInfo.base} : {name: want, raw: T.text};
  let r;
  try { r = await api('/api/studies/check', body); } catch (e) { r = {errors: [{msg: e.message}]}; }
  if (app.runSel !== want || runToml !== T) return 'stay';  // (another study meanwhile)
  const e = (r.errors || [])[0], ask = q => confirm(q) ? 'discard' : 'stay';
  if (toToml) {
    const toml = (app.runFormInfo.path || 'study.toml').split('/').pop(), other = [...new Set((r.files || []).map(x => x.file).filter(f => f !== toml))];
    if (e) return ask(`The form does not give a study.toml (${msgT(e.msg)}): the TOML is the file as saved. Discard the changes?`);
    if (other.length) return ask(`The form also changes ${other.join(', ')}, which the TOML does not hold: Save the form first. Discard the changes?`);
    const had = Object.entries(hadOf(body.form)).map(([n, v]) => `${n} = ${v}`);
    if (had.length) toast(`What the runs there are had (${had.join(', ')}) is not in the TOML: give it to them once saved (Runs: Give them a value…)`, 8000);
    T.on = true; T.text = r.toml; T.fromForm = true;  // (orig: still the file)
  } else {
    if (e) return ask(`The TOML does not read (${msgT(e.msg)}). Discard the changes?`);
    if (!formChanges(r.form).length) return ask('The TOML\'s changes are not values (comments, layout): the form does not hold them. Discard them?');
    T.on = false; app.runForm = r.form; app.runPrev = null;  // (runFormOrig: still the study as saved)
  }
  app.runFormDirty = true; app.runFormErr = null;
  return 'done';
}
let carrying = false;  // (a switch on its way: the clicks meanwhile not)
export function wireStudy() {
  $('#run-view').addEventListener('focusin', ev => {  // (a textarea tabbed to under the study's sticky head: below it)
    const t = ev.target, h = t.matches('textarea') && $('#run-view .shead');
    if (h) belowHead(t, h);
  });
  $('#run-view').addEventListener('input', ev => { if (ev.target.id === 'study-raw' && runToml) { runToml.text = ev.target.value; studyTomlMark(); formCheck.kick(); } });
  $('#run-view').addEventListener('click', async ev => {
    const t = ev.target, sw = t.closest('[data-stoml]');
    if (sw && runToml) {
      const mode = sw.dataset.stoml, cur = runToml.hist ? 'history' : runToml.on ? 'toml' : 'form';
      if (mode === cur || carrying) return;
      if (mode === 'form' && app.runFormInfo.toml_error) return toast('The file does not read as TOML: put it right first (Save), then the form shows it', 6000);
      if (formDirty() && cur !== 'history' && mode !== 'history') {  // (form ↔ TOML: the changes go along)
        carrying = true;
        let how;
        try { how = await carryOver(mode); } finally { carrying = false; }
        if (how === 'stay') return;
        if (how === 'done') { renderRunInnerKeep(); if (mode === 'form') schedulePreview(50); return; }
      } else if (formDirty() && !confirm(cur === 'form' ? 'The form has changes not saved. Discard them?' : 'The TOML has changes not saved. Discard them?')) return;
      runToml.on = mode === 'toml'; app.runFormDirty = false; app.runFormErr = null;
      await loadStudyForm();  // (as in the file now: the form, its TOML)
      runToml.hist = mode === 'history';
      if (runToml.hist) vhistLoad('studies', app.runSel);
      return renderRunInnerKeep();
    }
    const ln = t.closest('[data-stomlline]');
    if (ln) return tomlLineGo(+ln.dataset.stomlline);
    if (t.closest('[data-stomlrevert]') && runToml) { runToml.text = runToml.orig; runToml.fromForm = false; app.runFormErr = null; app.runFormDirty = false; app.runRestore = null; return renderRunInnerKeep(); }
    const sv = t.closest('[data-stomlsave]');
    if (sv && runToml) return saveStudyToml(sv);
    const cf = t.closest('[data-conflict]');
    if (cf && cf.dataset.conflict === 'load') {  // (yours discarded: the study as it is now)
      if (formDirty() && !confirm('Discard the changes you have not saved?')) return;
      await loadStudyForm(); return renderRunInnerKeep();
    }
    if (cf && !cf.classList.contains('busy')) return runToml && runToml.on ? saveStudyToml(cf, true) : saveStudy(cf, true);
  });
}
