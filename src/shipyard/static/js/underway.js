// Activity's Under way now (GET /api/active): the builds; each Try, Run and Collect with a run (attempt) under way, by its
// study (its title), how far it is (n of m runs, by state), its machines, Slurm's estimated start of those pending, and under
// it its runs (attempts) running, each with its point, machine, since when and at which job step. Pure HTML of the answer
import {progText} from './builds/detail.js';
import {cT, tT} from './lib/names.js';
import {formatRoute} from './lib/route.js';
import {badge, esc, fmtSecs, kindOf} from './lib/util.js';
import {ptTabKey} from './points/ptab.js';
import {runStateLabel, runsN, stepText, stepTip} from './runs/facts.js';
import {runBadge} from './runs/view.js';

const secs = t => t ? `<span class="t">${fmtSecs(Date.now() / 1000 - t)}</span>` : '';  // (HTML: how long, in one piece)
const studyLink = (d, name, more = {}, tip = `study ${name}`) => `<a href="${esc(formatRoute({view: 'runs', study: name, ...more}))}" title="${esc(tip)}">${esc(d.titles[name] || name)}</a>`;

// a run running (an attempt: slot, its repeat; its data point's tab): (its study, when it is in no batch,) its point, machine, how long, its step
function runLine(d, r, withStudy) {
  const step = r.slot == null ? stepText(r) : '';
  const to = r.slot == null ? [formatRoute({view: 'runs', study: r.study, run: r.id}), `run ${r.id} of study ${r.study}`]
    : [formatRoute({view: 'runs', study: r.study, tab: 'point', point: ptTabKey(r.target, r.slug), att: r.id}), `attempt #${r.id} of study ${r.study}: its data point's tab`];
  return `<li>${withStudy ? studyLink(d, r.study, {}, `study ${r.study}`) + ' ' : ''}<a href="${esc(to[0])}" title="${esc(to[1])}">${esc(r.slug || `run ${r.id}`)}</a>`
    + ` <span class="meta">· ${esc(tT(r.target))}</span> ${runBadge(r.state)} ${secs(r.since)}`
    + `${step ? ` · <span title="${esc(stepTip(r))}">${esc(step)}</span>` : ''}</li>`;
}
// those not running yet of runs in no batch (runs of before): how many, by study, machine and state
function groupLine(d, g) {
  return `<li>${studyLink(d, g.study, {tab: 'runs'}, `study ${g.study}: its runs`)}`
    + ` <span class="meta">· ${esc(tT(g.target))}:</span> ${g.n} ${esc(runStateLabel(g.state))}${g.since ? ` · <span title="the longest so">${secs(g.since)}</span>` : ''}</li>`;
}
function buildLine(b) {
  const v = b.variant !== 'default' ? ':' + b.variant : '', at = b.started || b.queued;
  return `<li><a href="${esc(formatRoute({view: 'builds', build: b.id}))}" title="build ${b.id}">${esc(cT(b.code))}${esc(v)}@${esc(tT(b.machine))}</a>`
    + ` <span class="meta">${kindOf(b)}</span> ${badge(b.state)} ${secs(at)}${b.progress && progText(b.progress) ? ` · ${esc(progText(b.progress))}` : ''}</li>`;
}
// Slurm's '2026-12-18T14:05:00': the time, the day too when not today
function estText(t) {
  const d = new Date(t);
  if (isNaN(d)) return t;
  const today = d.toDateString() === new Date().toDateString();
  return d.toLocaleString(undefined, today ? {hour: '2-digit', minute: '2-digit'} : {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
}
// a Try, Run or Collect: its study, #id, how far ('12 of 32 runs: 3 running, 17 pending, 10 ✓, 2 failed'; a Collect's
// attempts), its machines; its runs running under it
const BATCH_KIND = {try: 'Try', run: 'Run', collect: 'Collect'};
function batchLine(d, b) {
  const ended = b.done + b.failed + b.cancelled;
  const parts = [b.running && `${b.running} running`, b.pending && `${b.pending} pending`, b.waiting && `${b.waiting} waiting`,
    b.done && `<span class="good">${b.done} ✓</span>`, b.failed && `<span class="bad">${b.failed} failed</span>`, b.cancelled && `${b.cancelled} cancelled`].filter(Boolean);
  const est = b.est_start ? ` · <span title="Slurm's estimated start of the first of those pending">starts ~${esc(estText(b.est_start))}</span>` : '';
  const mine = d.runs.filter(r => r.batch === b.id && r.state === 'running'), more = b.running - mine.length;
  const kind = BATCH_KIND[b.kind] || 'Run', n = b.kind === 'collect' ? `${b.n} attempt${b.n === 1 ? '' : 's'}` : runsN(b.n);
  const to = b.kind === 'collect' ? [{tab: 'points'}, `study ${b.study}: its data points`] : [{tab: 'runs', batch: b.id}, `study ${b.study}: the runs of this ${kind}`];
  return `<li class="nowb" data-nowb="${b.id}">${studyLink(d, b.study, ...to)}`
    + ` <span class="meta">#${b.id} ${kind} · ${esc(b.machines.map(tT).join(', '))}</span>`
    + ` · ${ended} of ${n}: ${parts.join(', ')}${est}`
    + (mine.length ? `<ul>${mine.map(r => runLine(d, r, false)).join('')}${more > 0 ? `<li class="meta">and ${more} more running</li>` : ''}</ul>` : '')
    + '</li>';
}
// all of it; d: the answer, err: why it is not there, null both: loading
export function underHtml(d, err) {
  if (err) return `<p class="bad">${esc(err.message)}</p>`;
  if (!d) return '<p class="meta pulse" role="status">loading…</p>';
  const batches = d.batches || [], loose = d.runs.filter(r => r.batch == null && r.state === 'running');
  const inBatch = new Set(batches.map(b => b.study)), groups = d.groups.filter(g => !inBatch.has(g.study));  // (no batch: runs of before)
  const runs = batches.length || loose.length || groups.length
    ? `${batches.length ? `<ul class="now">${batches.map(b => batchLine(d, b)).join('')}</ul>` : ''}${loose.length ? `<ul class="now">${loose.map(r => runLine(d, r, true)).join('')}</ul>` : ''}`
      + (groups.length ? `<ul class="now later">${groups.map(g => groupLine(d, g)).join('')}</ul>` : '')
    : '<p class="meta">No run under way.</p>';
  const builds = d.builds.length ? `<ul class="now">${d.builds.map(buildLine).join('')}</ul>` : '<p class="meta">No build under way.</p>';
  return `<h3>Runs</h3>${runs}<h3>Builds</h3>${builds}`;
}
