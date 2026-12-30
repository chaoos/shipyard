// The tab Jobs of a study of data points (../../docs/plan/40-data-points.md §5): its jobs by Run, the newest first (the
// newest and those with jobs under way unfolded), each job a row: the scheduler's id, where, its kind, shape (sbatch options),
// state (of a machine not connected: what was last known, said so, since when), its steps ended (a bar), times (how long it took, or so far, of its time limit), node-hours, its attempts by state,
// Cancel. Its caret, or a click anywhere in its row, opens it: its tabs below, its attempts (a line each, how long it took of its limit: a click opens
// its data point's tab), its history, its own job.sh, stdout, stderr (on the machine)
import {app} from '../app.js';
import {tabsHtml} from '../lib/keys.js';
import {askingHtml, failedHtml, loadingHtml} from '../lib/load.js';
import {logView} from '../lib/log.js';
import {mT, tT} from '../lib/names.js';
import {isPhone} from '../lib/phone.js';
import {toast, toastError} from '../lib/toast.js';
import {api, apiKept, badge, cls, esc, fmtH, fmtLimit, fmtTook, fmtWhen, q, tagOf} from '../lib/util.js';
import {syncRoute, view} from '../nav.js';
import {showRunTab} from '../runs/events.js';
import {machineOf} from '../runs/glance.js';
import {renderRun} from '../runs/view.js';
import {attHistHtml} from './attempt.js';
import {loadPoints} from './grid.js';
import {ptTabKey, showPoint} from './ptab.js';
const JOB_UNDER_WAY = ['waiting', 'submitting', 'queued', 'running'];
const KIND_SAID = {warm: 'warm-ups', repeat: 'repeats', run: 'a run of before'};
const KIND_TIP = {warm: 'the warm-ups of its data points, each with its first repeat after it', repeat: 'a repeat of each of its data points',
  run: 'a run of before the study was converted to data points'};

export async function loadJobs(now = false) {
  const name = app.runSel;
  try {
    const r = await apiKept(`/api/study/${encodeURIComponent(name)}/jobs`, {now});
    if (app.runSel === name && r.data) { app.jobsData = {name, data: r.data}; seekJob(!r.working); }
  } catch (e) { if (app.runSel === name) app.jobsData = {name, failed: e}; }
  const J = jobsNow();
  for (const j of J ? J.collects.flatMap(c => c.jobs) : []) if (j.dir && app.jobOpen.has(j.id) && isFile(paneOf(j.id)) && !app.jobFiles.has(j.id)) loadJobFile(j.id);  // (opened before it had a directory)
}
const JOB_FILES = ['job.sh', 'stdout', 'stderr'], isFile = p => JOB_FILES.includes(p);
const paneOf = id => app.jobPane.get(id) || 'attempts';
const jobsNow = () => app.jobsData && app.jobsData.name === app.runSel && !app.jobsData.failed ? app.jobsData.data : null;
export const jobsTag = () => app.runTab === 'jobs' && app.jobsData && app.jobsData.name === app.runSel ? [app.jobsData.failed ? String(app.jobsData.failed.message) : tagOf(app.jobsData.data), [...app.jobFiles].map(([id, F]) => [id, F.which, !!F.busy, F.err, tagOf(F.data)])] : null;
// (a Run unfolded: the one the user chose so, else the newest and those with jobs under way)
const collectOpen = (c, i) => app.jobsOpen.has(c.id) ? app.jobsOpen.get(c.id) : i === 0 || c.jobs.some(j => JOB_UNDER_WAY.includes(j.state));

// A job (none: its Run) gone to, by a link (nav.js: #/runs/STUDY/jobs?job=ID, ?run=ID, a notification's) or from an attempt's
// view (att: marked): once it is among the jobs known (now, or as they come in) its Run is unfolded, it opened at its attempts, it
// marked; once drawn (jobInSight) brought into sight. app.jobAsk: {study, job, collect, att, there, at (when first in sight), top, y (where it is on the screen, how far
// the page is scrolled then)}
export function askJob({job = null, collect = null, att = null}) {
  app.jobAsk = {study: app.runSel, job, collect, att, there: false, at: 0, top: 0, y: 0};
  seekJob();
}
function seekJob(all = false) {  // (all: the jobs as they are now: one not among them is gone)
  const A = app.jobAsk, J = jobsNow();
  if (!A || A.there || A.study !== app.runSel || !J) return;
  const c = J.collects.find(c => A.job === null ? c.id === A.collect : c.jobs.some(j => j.id === A.job));
  if (c) {
    A.there = true;
    app.jobFocus = {study: A.study, collect: c.id, job: A.job, att: A.att};
    app.jobsOpen.set(c.id, true);
    if (A.job !== null) { app.jobOpen.add(A.job); app.jobPane.set(A.job, 'attempts'); }
  } else if (all) {
    app.jobAsk = null;
    if (app.runTab === 'jobs') syncRoute();
    if (A.job !== null || A.collect !== null) toast(`${A.job === null ? `Run #${A.collect}` : 'That job'} is no longer there: deleted since`);
  }
}
// (the study drawn, runs/view.js) The one gone to in sight, once; then where it is on the screen while the rest of the study
// comes in above it, till the user does something (wireJobs). The URL is the tab's again: the same link leads there again
export function jobInSight(v) {
  const A = app.jobAsk;
  if (!A || !A.there || A.study !== app.runSel || app.runTab !== 'jobs') return;
  const el = v.querySelector(A.job === null ? `summary[data-jcfold="${A.collect ?? ''}"]` : `tr[data-job="${A.job}"]`);
  if (!el || !el.offsetParent) return;
  const first = !A.at, top = () => el.getBoundingClientRect().top;
  if (first) {
    A.at = Date.now();
    el.scrollIntoView({block: isPhone() && (A.job === null || el.offsetHeight > innerHeight / 2) ? 'start' : 'center'});
  } else window.scrollBy(0, top() - A.top);
  A.top = top(); A.y = window.scrollY;
  if (Date.now() - A.at < 1200) el.classList.add('flash');  // (drawn anew meanwhile: still)
  if (first) syncRoute();
}
export async function showJob(which) {
  askJob(which);
  if (!await showRunTab('jobs', {push: true})) app.jobAsk = null;  // (Back: the attempt again)
}
const focusOf = () => app.jobFocus && app.jobFocus.study === app.runSel ? app.jobFocus : {};

export function jobsTabHtml() {
  if (app.jobsData && app.jobsData.name === app.runSel && app.jobsData.failed) return failedHtml(app.jobsData.failed, 'jobs');
  const J = jobsNow();
  if (!J) return loadingHtml('the jobs');
  if (!J.collects.length) return '<p class="meta">No jobs yet: Run… on Data points submits them.</p>';
  const off = Object.entries(J.offline).map(([m, o]) => `<div class="banner warn">${esc(mT(m))} is not connected${o.since ? ` since ${esc(fmtWhen(o.since))}` : ''}: its jobs under way are shown as last known.</div>`).join('');
  return `${off}${J.collects.map((c, i) => collectHtml(c, collectOpen(c, i), J.offline)).join('')}`;
}
function collectHtml(c, open, offline) {
  const states = Object.entries(c.states).map(([s, n]) => `<span class="badge ${cls(s)}">${n} ${esc(s)}</span>`).join('');
  const head = `<summary data-jcfold="${c.id ?? ''}"><b>${c.id != null ? `Run #${c.id}` : 'Runs of before'}</b>${c.note ? ` “${esc(c.note)}”` : ''}${c.created ? ` <span class="meta">${esc(fmtWhen(c.created))}</span>` : ''}
    <span class="meta">· ${c.jobs.length} job${c.jobs.length === 1 ? '' : 's'}</span> <span class="chips counts">${states}</span>${c.counts ? '' : ' <span class="meta" title="its attempts do not count (but those set to count)">not to count</span>'}</summary>`;
  const shapes = c.jobs.some(j => j.shape.length);  // (none: runs of before: no column of them)
  return `<details class="jcollect"${open ? ' open' : ''}>${head}${open ? `<table class="jobs" data-cards><tr><th>job</th><th>where</th>${shapes ? '<th>shape</th>' : ''}<th>state</th><th>times</th><th class="num" title="node-hours">node-h</th><th>attempts</th></tr>${c.jobs.map(j => jobRowHtml(j, offline, shapes)).join('')}</table>` : ''}</details>`;
}
// a job's progress once it started: its steps (attempts) that ended of all, a bar of them by how they ended (completed,
// failed, not run) and the one running; none before it started (nor of one that never did)
const STEP_ENDS = [['completed', 'jp-ok', 'completed'], ['failed', 'jp-err', 'failed'], ['not run', 'jp-none', 'not run or cancelled']];
const stepEnd = st => st === 'completed' ? 'completed' : ['not run', 'cancelled'].includes(st) ? 'not run' : ['waiting', 'submitting', 'queued', 'running'].includes(st) ? null : 'failed';
// a time that goes on, since then (ticking: runs/view.js); a time beside its limit: it ran out of it, or came close to it
const sinceHtml = t => `<span data-since="${t}" data-took>${fmtTook(Date.now() / 1000 - t)}</span>`;
const nearCls = (t, limit, state) => !limit || t < .9 * limit ? '' : state === 'timeout' ? ' class="lout"' : ' class="lnear"';
const ofLimit = limit => limit ? ` of <span class="nobr">${fmtLimit(limit)}</span>` : '';
function jobProgressHtml(j, off) {
  const n = j.attempts.length;
  const ran = j.started || j.state === 'running' || j.attempts.some(a => !['waiting', 'submitting', 'queued', 'cancelled', 'not run', 'submission failed'].includes(a.state));
  if (!n || !ran) return '';  // (one cancelled before it started: none)
  const by = {completed: 0, failed: 0, 'not run': 0};
  for (const a of j.attempts) { const e = stepEnd(a.state); if (e) by[e]++; }
  const ended = by.completed + by.failed + by['not run'], run = j.attempts.findIndex(a => a.state === 'running'), now = run >= 0 && !off ? j.attempts[run] : {};
  const seg = (k, c) => k ? `<span class="${c}" style="width:${(100 * k / n).toFixed(2)}%"></span>` : '';
  const tip = [...STEP_ENDS.map(([k, , w]) => by[k] ? `${by[k]} ${w}` : ''), run >= 0 ? `step ${run + 1} running` : '', n - ended - (run >= 0) ? `${n - ended - (run >= 0)} to come` : ''].filter(Boolean).join(', ');
  return `<div class="jprog" role="progressbar" aria-valuemin="0" aria-valuemax="${n}" aria-valuenow="${ended}" aria-label="steps ended" title="${esc(tip)}">${STEP_ENDS.map(([k, c]) => seg(by[k], c)).join('')}${run >= 0 ? seg(1, 'jp-run') : ''}</div><div class="meta">${ended} of ${n} step${n === 1 ? '' : 's'} ended${run >= 0 ? ` · step ${run + 1} running${now.since ? `, <span class="nobr">${sinceHtml(now.since)}</span>${ofLimit(now.limit)}` : ''}` : ''}</div>`;
}
// (Slurm's reason of a job waiting, Priority, Resources, None …: of one queued only)
const pendWhy = j => j.reason && !(/^[A-Z][A-Za-z]+$/.test(j.reason) && j.state !== 'queued') ? j.reason : null;
// how long a job took, or so far (not of a machine not connected), of its limit; its limit only, before it started
function jobTimeHtml(j, off) {
  const on = j.state === 'running' && j.started && !off, t = on ? Date.now() / 1000 - j.started : j.elapsed;
  return t ? `<div class="jtime">${on ? '' : 'took '}<b${nearCls(t, j.limit, j.state)}>${on ? sinceHtml(j.started) : fmtTook(t)}</b>${on ? ' so far' : ''}${ofLimit(j.limit)}</div>`
    : j.limit ? `<div class="jtime">limit <b>${fmtLimit(j.limit)}</b></div>` : '';
}
function jobRowHtml(j, offline, shapes = true) {
  const m = machineOf(j.target), off = JOB_UNDER_WAY.includes(j.state) && offline[m];
  const state = `${badge(j.state || 'not submitted')}${off ? ` <span class="meta stale" title="${esc(mT(m))} is not connected: what was last known">last known${off.since ? `; not connected since ${esc(fmtWhen(off.since))}` : ''}</span>` : ''}${pendWhy(j) ? ` <span class="meta">${esc(pendWhy(j))}</span>` : ''}${j.est_start && j.state === 'queued' ? ` <span class="meta">starts ~${esc(j.est_start)}</span>` : ''}${j.error ? `<div class="meta err">${esc(j.error)}</div>` : ''}${jobProgressHtml(j, !!off)}`;
  const times = [j.submitted ? `submitted ${fmtWhen(j.submitted)}` : '', j.started ? `started ${fmtWhen(j.started)}` : '', j.finished ? `ended ${fmtWhen(j.finished)}` : ''].filter(Boolean).join(' · ');
  const by = {};
  for (const a of j.attempts) by[a.state] = (by[a.state] || 0) + 1;
  const going = j.attempts.filter(a => JOB_UNDER_WAY.includes(a.state)), open = app.jobOpen.has(j.id), said = j.job || `#${j.id}`;
  const atts = `<span class="chips">${Object.entries(by).map(([s, n]) => `<span class="badge ${cls(s)}">${n} ${esc(s)}</span>`).join('')}</span>${going.length ? `<div class="jacts"><button class="small" data-jcancel="${j.id}" title="Cancel its ${going.length} attempt${going.length === 1 ? '' : 's'} under way: waiting or queued, skipped; running, its step cancelled">Cancel</button></div>` : ''}`;
  const caret = `<button type="button" class="subtog jcar" data-jopen="${j.id}" aria-expanded="${open}" aria-label="job ${esc(said)}: its attempts, history, script and output" title="${open ? 'Close' : 'Open'}: its attempts, its history, its script and output"></button>`;
  const row = `<tr data-job="${j.id}" class="jrow${open ? ' open' : ''}${focusOf().job === j.id ? ' jfocus' : ''}"><td class="mono" title="job ${j.id} here${j.array ? `, task ${j.task} of the array of job ${j.array}` : ''}${j.after ? `; after job ${j.after}` : ''}">${caret}${j.job ? esc(j.job) : `<span class="meta">#${j.id}</span>`}</td><td>${esc(tT(j.target)).replace(/([%/])/g, '$1<wbr>')}${j.nodes ? ` <span class="meta">${j.nodes} node${j.nodes === 1 ? '' : 's'}${j.nodelist ? `: ${esc(j.nodelist).replace(/,/g, ',<wbr>')}` : ''}</span>` : ''}<div class="meta" title="${esc(KIND_TIP[j.kind] || '')}">${esc(KIND_SAID[j.kind] || j.kind || '')}</div></td>
    ${shapes ? `<td class="mono jshape">${j.shape.map(o => `<span class="nobr">${esc(o)}</span>`).join(' ')}</td>` : ''}<td>${state}</td><td class="meta">${jobTimeHtml(j, off)}${esc(times)}</td><td class="num">${j.node_hours ? fmtH(j.node_hours) : ''}</td><td>${atts}</td></tr>`;
  return row + (open ? `<tr class="jpanel" data-under data-of="${j.id}"><td colspan="${shapes ? 7 : 6}"><div class="jbox">${jobPaneHtml(j, !!off)}</div></td></tr>` : '');
}
// what is below a job opened: its tabs, the one shown (each job its own)
const FILE_TIP = {'job.sh': 'The job\'s own batch script, as shipyard wrote it', stdout: 'What the job itself printed: each attempt\'s own output is in its data point\'s tab', stderr: 'What the job itself printed to stderr: each attempt\'s own is in its data point\'s tab'};
function jobPaneHtml(j, off) {
  const p = paneOf(j.id), key = k => `${j.id}:${k}`, n = k => ` <span class="jn">${k}</span>`;
  const strip = tabsHtml([[key('attempts'), `Attempts${n(j.attempts.length)}`, 'Its steps, in their order'], [key('history'), `History${n(j.history.length)}`, 'What happened to it: made, submitted, queued (and why), running, how it ended, cancel asked'],
    ...JOB_FILES.map(w => [key(w), w, FILE_TIP[w]])], key(p), 'jpane', {label: `Job ${j.job || `#${j.id}`}`, extra: k => k === key('history') ? '<span class="tsep"></span>' : ''});
  return strip + (p === 'attempts' ? jobAttsHtml(j, off) : p === 'history' ? attHistHtml(j.history) : jobFileHtml(j));
}
// how long an attempt took: so far, of one running (ticking: runs/view.js; none of a machine not connected); '–' of one that ran, but how long is
// not known; none of one that did not run
const RAN = ['completed', 'failed', 'timeout', 'oom', 'node_fail'];
const tookHtml = (a, j, off) => a.took != null ? `<span${nearCls(a.took, a.limit, a.state)}>${fmtTook(a.took)}</span>` : a.since ? (off ? '' : a.limit ? `<span${nearCls(Date.now() / 1000 - a.since, a.limit)}>${sinceHtml(a.since)}</span>` : `<span class="meta">${sinceHtml(a.since)} so far</span>`)
  : RAN.includes(a.state) && (j.started || j.elapsed) ? '<span class="meta" title="Not known: of a run of before its study was converted to data points, its job\'s time is">–</span>' : '';
// its limit beside it (none: not known, of a run of before)
const limitHtml = (a, ran) => a.limit ? `${ran ? 'of' : 'limit'} ${fmtLimit(a.limit)}` : a.limit === 0 ? '<span title="None of its own: its job\'s holds">no limit</span>' : '';
// (exit 0:15 of one past its limit: Slurm's doing, its state says so)
const jobAttsHtml = (j, off) => j.attempts.length ? `<table class="jattl">${j.attempts.map(a => [a, tookHtml(a, j, off)]).map(([a, took]) => `<tr${focusOf().att === a.id ? ' class="attfocus"' : ''}><td class="nobr"><a href="#" data-jatt="${a.id}" data-jslug="${esc(a.slug)}" data-jtarget="${esc(j.target)}" title="its data point's tab, this attempt shown">#${a.id}</a></td><td class="mono jslug">${esc(a.slug)}</td><td class="nobr">${a.warm ? 'warm-up' : 'repeat'} ${a.rep}</td><td class="num jtook">${took}</td><td class="meta jlimit">${limitHtml(a, !!took)}</td><td class="jst">${badge(a.state)}${a.exit && a.exit !== '0:0' && !(a.state === 'timeout' && a.exit === '0:15') ? ` <span class="meta">exit ${esc(a.exit)}</span>` : ''}</td></tr>`).join('')}</table>` : '<p class="meta">None.</p>';
function jobFileHtml(j) {
  const F = app.jobFiles.get(j.id), f = F && F.data;
  if (!j.dir) return '<p class="meta">Not there yet: it has no directory on the machine.</p>';
  if (!F || F.busy) return F && F.wait ? askingHtml(F.wait.on, F.wait.since) : '<p class="meta pulse">loading…</p>';
  if (F.err) return `<div class="banner err">${esc(F.err)}</div>`;
  return f && f.text ? `${f.cut ? '<p class="meta">its end only</p>' : ''}${logView(f.text, `style="max-height:40vh" data-keep="job:${j.id}:${F.which}"`)}` : '<p class="meta">(empty)</p>';
}
async function loadJobFile(id) {
  const F = {which: paneOf(id), busy: true}, mine = () => app.jobFiles.get(id) === F;
  app.jobFiles.set(id, F); renderRun();
  try { F.data = await api(`/api/job/${id}/file?${q({which: F.which})}`, undefined, {onwait: w => { F.wait = w; if (mine()) renderRun(); }}); }
  catch (e) { F.err = e.message; }
  F.busy = false;
  if (mine()) renderRun();
}
// a job opened, closed, or (pane) another tab of it: a file of its anew each time
function openJob(j, open, pane = paneOf(j.id)) {
  if (open) app.jobOpen.add(j.id); else app.jobOpen.delete(j.id);
  app.jobPane.set(j.id, pane);
  app.jobFiles.delete(j.id);
  if (open && isFile(pane) && j.dir) loadJobFile(j.id); else renderRun();
}

export function wireJobs() {
  const v = document.querySelector('#run-view');
  // (the user does something, or scrolls without the page being told of it, e.g. a tap on an iPhone's clock: from here on the page is theirs)
  const theirs = ev => { const A = app.jobAsk; if (A && A.at && (ev.type !== 'scroll' || Math.abs(window.scrollY - A.y) > 2)) app.jobAsk = null; };
  for (const e of ['pointerdown', 'wheel', 'keydown', 'scroll']) window.addEventListener(e, theirs, {capture: e !== 'scroll', passive: true});
  v.addEventListener('click', async ev => {
    if (view !== 'run' || app.runTab !== 'jobs') return;
    const t = ev.target, J = jobsNow();
    if (!J) return;
    const s = t.closest('summary[data-jcfold]');
    if (s) {
      ev.preventDefault();
      const i = J.collects.findIndex(c => String(c.id ?? '') === s.dataset.jcfold), c = J.collects[i];
      if (c) { app.jobsOpen.set(c.id, !collectOpen(c, i)); renderRun(); }
      return;
    }
    const jobOf = id => J.collects.flatMap(c => c.jobs).find(j => j.id === +id), p = t.closest('[data-jpane]'), x = t.closest('[data-jcancel]'), at = t.closest('[data-jatt]');
    if (p) { const [id, pane] = p.dataset.jpane.split(':'), j = jobOf(id); if (j) openJob(j, true, pane); return; }
    if (at) { ev.preventDefault(); showPoint(ptTabKey(at.dataset.jtarget, at.dataset.jslug), {att: +at.dataset.jatt}); return; }
    if (x) {
      const j = jobOf(x.dataset.jcancel), ids = j ? j.attempts.filter(a => JOB_UNDER_WAY.includes(a.state)).map(a => a.id) : [];
      x.disabled = true;
      try {
        const r = await api(`/api/study/${encodeURIComponent(app.runSel)}/attempts`, {act: 'cancel', sel: {attempts: ids}});
        toast(`Cancel: ${r.done} attempt${r.done === 1 ? '' : 's'} of job ${j.job || '#' + j.id}`);
      } catch (e) { toastError(e); }
      await Promise.all([loadJobs(true), loadPoints(true)]);
      renderRun();
      return;
    }
    // (its caret, or anywhere in its row but on what does something of its own; not as some of its text is chosen)
    const r = t.closest('tr[data-job]'), c = t.closest('[data-jopen]');
    if (!r || !c && (t.closest('a, button, input') || !document.getSelection().isCollapsed)) return;
    const j = jobOf(r.dataset.job);
    if (j) openJob(j, !app.jobOpen.has(j.id));
  });
}
