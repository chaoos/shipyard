// A cell of the Runs tab's table (runs/matrix.js), a point on a machine: the run that counts there (else the newest), its
// state, how far it is, its values, how many of the point's runs count, its others (opened below the row: olderHtml, in a
// run's tab too); what a cell is (cellKind), what a run is now, when it ran, what it waits for
import {app} from '../app.js';
import {progText} from '../builds/detail.js';
import {errHtml} from '../form/fields.js';
import {oldBadge} from '../history.js';
import {cT, msgT, tT} from '../lib/names.js';
import {formatRoute} from '../lib/route.js';
import {ago, cls, esc, fmtH, fmtSecs, fmtWhen} from '../lib/util.js';
import {accBadge} from './accept.js';
import {cellItem, isRunChosen} from './chosen.js';
import {batchLink} from './batches.js';
import {MIXED, NEVER, RUN_FAILED, acceptedOf, batchOf, countsOf, fetching, mixedSteps, neverRan, neverSome, noCountWhy, notCounted, outdatedOf, pointOf, pointRows, refused, refusedWhy, repSay, runStateLabel, saysWhy, shownOf, stepText, stepTip, stepsText, stepsWhich, trueState, whyNotShown} from './facts.js';
import {fetchBtn, missBadge} from './fetch.js';
import {whereShort} from './runtabs.js';
import {RUN_ENDED, UNDER_WAY, isWarm, warmBadge} from './study.js';
import {runBadge} from './view.js';
const isUnderWay = r => UNDER_WAY.includes(r.run.state);
const runRoute = (id, batch = app.runBatch) => formatRoute({view: 'runs', study: app.runSel, run: id, batch});
// a run's name, a link to it: its place among those of its point that count (r2), or #ID; read out: its id and state too
export const runLink = r => `<a class="rclink" href="${esc(runRoute(r.run.id))}" aria-label="${esc(`${repSay(r)}, run ${r.run.id}: ${mixedSteps(r.run) ? `${MIXED} (${trueState(r.run)})` : runStateLabel(r.run.state)}`)}" title="run ${r.run.id}: its output, files and values">${repSay(r)}</a>`;
// the other runs of a point on a machine, shown below its row: app.runOlder has olderKey(r) once opened
export const olderKey = (target, slug) => target + ' ' + slug;
// What a cell is (a point on a machine, of pointRows), by the run it shows: U under way, C completed (of failed steps
// too), F failed (submission failed too), X cancelled; without a run: N never run, P cannot run (a problem), T to run.
// What a run is (one of a cell's others, or no longer in the study: G), as a cell showing it
const runKind = x => UNDER_WAY.includes(x.state) ? 'U' : x.state === 'completed' ? 'C' : x.state === 'cancelled' ? 'X' : 'F';
export function cellKind(c) {
  if (c.run) return c.gone ? 'G' : runKind(c.run);
  const x = c.runs.length ? shownOf(c.runs) : null;
  return x ? runKind(x.run) : c.never ? 'N' : c.todo.some(t => t.problem) ? 'P' : 'T';
}
// a point never run on a machine ([[never]]): grey, why (its runs there are stay, shown); one to run: a rule of its point made there
const NEVER_CELL = 'a rule of the study (Settings → What runs where: Never run): the machine will not take it; Try and Run leave it out, its runs there are stay';
export const neverBadge = why => `<span class="badge ${cls(NEVER)}" title="${esc(`never run: ${why}\n${NEVER_CELL}`)}">${NEVER}</span>`;
export const neverBtn = (target, slug) => `<button type="button" class="nvadd" data-run="nevercell" data-t="${esc(target)}" data-p="${esc(slug)}" title="Never run this point on ${esc(tT(target))}: a rule of the study that catches it (shown first, to widen there)">never run…</button>`;
// What a cell of a point on a machine shows (row: of pointRows; none there: null): the run there that counts (shownOf: one sbatch
// refused as one that failed), else what is to run, else that it is never run there (why); how many count of those the study
// wants (count); the others (more: ' · N others (…) ▸', how many under way, newer ones that failed: a failure is not hidden
// behind an older run that counts; its title: how many of them sbatch refused); its tick, what it is read out as. The
// matrix's cell (pointCell) and the list's row (runs/list.js) of it
export function cellOf(d, target, row) {
  const c = row.by[target];
  if (!c) return null;
  const x = c.runs.length ? shownOf(c.runs) : null, r = x || c.todo[0] || c.nv, k = olderKey(target, row.slug), open = app.runOlder.has(k), problem = c.todo.map(t => t.problem).find(Boolean);
  const {n, of, warm, each} = countsOf(r, d), todo = c.todo.length, hours = c.todo.reduce((a, t) => a + (t.node_hours || 0), 0);
  const some = neverSome(d, target, row.slug);  // (of a run of several points: those of them never run)
  const tip = [`${n} of ${of} run${of > 1 ? 's' : ''} that count: under way, or completed and not outdated`, d.warmup ? `and ${warm} of ${d.warmup} warm-up` : '', ...each.map(([s, v]) => `${s}: ${v}`),
    todo && !problem ? `to run: ${todo} (Run…)` : '', ...Object.entries(some || {}).map(([s, w]) => `${s}: never run (${w})`)].filter(Boolean).join('\n');
  const others = c.runs.filter(o => o !== x), busy = others.filter(isUnderWay), whys = {};
  const newer = x ? c.runs.slice(0, c.runs.indexOf(x)) : c.runs, failed = newer.filter(o => RUN_FAILED.includes(o.run.state) && o.run.state !== 'cancelled'), sf = failed.filter(o => refused(o.run));
  for (const o of others) (w => { whys[w] = (whys[w] || 0) + 1; })(whyNotShown(o, x));
  const also = [busy.length ? `${busy.length} under way` : '', failed.length ? `<span class="fl"${sf.length ? ` title="${esc(`${sf.length === failed.length ? (sf.length > 1 ? 'all' : 'it') : `${sf.length} of them`}: submission failed (sbatch refused ${sf.length > 1 ? 'them' : 'it'}: ${refusedWhy(sf[0].run)})`)}"` : ''}>${failed.length} failed</span>` : ''].filter(Boolean);
  const count = `<span title="${esc(tip)}">${n}/${of}</span>`;
  const more = others.length ? ` · <button type="button" data-older="${esc(k)}" aria-expanded="${open}" title="${esc(`${open ? 'Hide' : 'Show'} the runs of this point there: the one shown first, then the newest first\nnot shown: ${Object.entries(whys).map(([w, m]) => `${m} ${w}`).join(', ')}`)}">${others.length} other${others.length > 1 ? 's' : ''}${also.length ? ` (${also.join(', ')})` : ''} ${open ? '▾' : '▸'}</button>` : '';
  const kind = cellKind(c), on = app.runChosen.has(cellItem(target, row.slug)), est = hours ? `~${fmtH(hours)} nh` : '';
  const say = `${tT(target)}, ${row.slug}: ${x ? (mixedSteps(x.run) ? MIXED : runStateLabel(x.run.state)) : kind === 'N' ? NEVER : problem ? 'cannot run' : ['to run', est].filter(Boolean).join(', ')}${on ? ', chosen' : ''}`;
  const tick = `<input type="checkbox" class="cb" data-csel${on ? ' checked' : ''} aria-label="${esc(`choose ${tT(target)}, ${row.slug}`)}" title="${esc(x ? 'Choose this cell: with the run it shows now (the commands act on that one)' : 'Choose this cell: its point on this machine (a click on it does too)')}">`;
  const sel = c.runs.some(o => o.run.id === app.runPick && (o === x || !open));
  return {c, x, k, open, problem, todo, hours, count, more, kind, on, say, tick, sel};
}
export function pointCell(d, target, row) {
  const f = cellOf(d, target, row);
  if (!f) return '<td></td>';
  const {c, x, problem, todo, hours, count, more, kind, on, say, tick} = f;
  const bad = problem ? `${runBadge('problem')}<span class="bad" title="${esc(msgT(problem))}">${errHtml(problem)}</span>` : '';
  const td = (c2, more2 = '') => `<td${(k2 => k2 ? ` class="${k2}"` : '')([c2, on ? 'chosen' : ''].filter(Boolean).join(' '))} data-ct="${esc(target)}" data-cp="${esc(row.slug)}" aria-selected="${on}" aria-label="${esc(say)}"${more2}>${tick}`;
  if (kind === 'N') return `${td('nv')}${neverBadge(c.never)} <span class="why">${esc(c.never)}</span>${more ? `<span class="rcnt">${more.slice(3)}</span>` : ''}</td>`;
  if (!x) return `${td('')}${bad || `${runBadge('new')}${hours ? ` <span class="meta" title="estimate${todo > 1 ? ` of ${todo} runs` : ''}: time limit × nodes">${esc(fmtH(hours, '~'))} nh</span>` : ''}`}<span class="rcnt">${count}${more}</span>${problem ? '' : neverBtn(target, row.slug)}</td>`;
  return `${td(`rc${f.sel ? ' sel' : ''}`, ` data-rid="${x.run.id}" title="${esc(runTip(x.run))}"`)}${stateHtml(x)}${c.never ? ' ' + neverBadge(c.never) : ''}${valuesHtml(x)}${bad}
    <span class="rcnt">${runLink(x)} · ${count}${more}</span></td>`;
}
// a run's tick, of a cell's others or no longer in the study (on: chosen)
export const runTick = (x, on) => `<td class="ck"><input type="checkbox" data-rsel="${x.id}"${on ? ' checked' : ''} aria-label="choose run ${x.id}" title="Choose this run: the commands act on it"></td>`;
// all the runs of a point on a machine, a row each: the one its cell shows first, then the newest first, each with why it is not shown
export function olderHtml(d, target, row, b, meta = true) {  // (meta: its line above; not in a run's tab, its summary says it)
  const all = row.by[target].runs, x0 = shownOf(all), runs = [x0, ...all.filter(r => r !== x0)], several = runs.some(r => r.run.points);
  return `${meta ? `<div class="meta">${esc(tT(target))} · <span class="mono">${esc(row.slug)}</span>: its ${runs.length} runs${b ? ` of #${b.id}` : ''}, the one shown first, then the newest first ${fetchBtn(runs)}</div>` : ''}
    <table class="runs"><tr>${meta ? '<th class="ck"></th>' : ''}<th>run</th><th>of</th><th>state</th><th>now</th><th>why not shown</th><th>when</th>${several ? '<th>points</th>' : ''}<th>values</th></tr>
    ${runs.map(r => { const x = r.run, t = x.finished || x.started || x.submitted || x.queued, on = meta && isRunChosen(app.runChosen, x.id); return `<tr class="rc${app.runPick === x.id ? ' sel' : ''}${isWarm(r) ? ' warmrow' : ''}${on ? ' chosen' : ''}" data-rid="${x.id}" title="${esc(runTip(x))}">${meta ? runTick(x, on) : ''}<td data-sort="${x.id}">${runLink(r)}${warmBadge(r)}</td><td>${batchLink(d, batchOf(d, x))}</td>
      <td>${runBadge(x.state, x)} ${infoHtml(r)}</td><td>${nowHtml(r)}</td>${whyCell(r, x0)}<td data-sort="${t || ''}" title="${esc(runWhen(x)[1])}">${t ? ago(t) : ''}</td>${several ? `<td class="meta" title="${esc((x.points || []).map(p => p.slug).join('\n'))}">${(x.points || []).length || ''}</td>` : ''}<td>${valuesHtml(r) || ((x.points || []).some(p => Object.keys(p.metrics || {}).length) ? '<span class="meta">of its points: in Results</span>' : '')}</td></tr>`; }).join('')}</table>`;
}
// In a run's tab: the runs of its point on its machine (of one no longer in the study: those of its point there that are not
// either), as its cell's others are, this one marked; each opens its own tab. None but it: nothing
export function pointRunsHtml(d, r) {
  const runs = r.gone ? (d.gone || []).filter(g => g.target === r.target && g.slug === r.slug).sort((a, b) => b.run.id - a.run.id)
    : ((pointRows(d.runs).find(row => row.slug === pointOf(r)) || {by: {}}).by[r.target] || {runs: []}).runs;
  if (runs.length < 2) return '';
  return `<details class="sub ptruns" data-k="ptruns" open><summary class="meta" title="the one its cell shows first, then the newest first">Runs of this point on ${esc(whereShort(d, r.target))} (${runs.length})</summary><div class="ptwrap">${olderHtml(d, r.target, {slug: r.slug, by: {[r.target]: {runs}}}, null, false)}</div></details>`;
}
// why a run is not the one its point's cell shows (shown: that one, said so), what is behind it in its title
export function whyOf(r, shown) {  // ([why, its title]: '' the one shown)
  const w = whyNotShown(r, shown), x = r.run;
  const tip = !w ? 'the run the point\'s cell shows: the newest that counts (else the newest)' : w === 'outdated' ? outdatedOf(r).join('\n') : w === 'does not count' ? noCountWhy(r)
    : refused(x) ? `sbatch refused it: ${refusedWhy(x)}${r.never ? `; its point is never run there: ${r.never}` : ''}; why, in its view (a click)`
    : RUN_FAILED.includes(x.state) && w === runStateLabel(x.state) ? `${w}: why, in its view (a click)` : w.startsWith('counts too') ? `it counts too, but ${repSay(shown)} is newer` : w;
  return [w, tip];
}
const whyCell = (r, shown) => (([w, tip]) => `<td class="meta" data-why title="${esc(tip)}">${esc(w || 'shown')}</td>`)(whyOf(r, shown));
// what a run waiting for its builds waits for (waits: of the server): each build, its state (building: how far),
// linked to it in Builds; once they are done, the warm-up runs of its point it waits for
// (after); long: a sentence (the run's view), else short (its cell)
const WAIT_STATE = {queued: 'queued', starting: 'starting', done: 'built: it goes in next', none: 'not requested yet'};
const warmUps = (xs, state = false) => `the warm-up run${xs.length > 1 ? 's' : ''} ${xs.map(a => `<a href="${esc(runRoute(a.id, null))}">#${a.id}</a>${state ? ` (${esc(runStateLabel(a.state))})` : ''}`).join(', ')}`;
export function waitsHtml(ws, long = false, after = []) {
  if (after.length && (ws || []).every(w => w.state === 'done')) return `${long ? 'Waiting' : 'waiting'} for ${warmUps(after, true)}${long ? ' of its point: it goes in after it.' : ''}`;
  if (!ws || !ws.length) return long ? 'Waiting for its build.' : 'its build';
  const one = w => {
    const st = w.state === 'running' ? progText(w.progress) || 'building' : WAIT_STATE[w.state] || w.state;
    const after = (w.after || []).length ? ` after build${w.after.length > 1 ? 's' : ''} ${w.after.map(i => `<a href="#/build/${i}">${i}</a>`).join(', ')} (a code it needs)` : '';
    return `${ws.length > 1 || long ? `<b>${esc(cT(w.code))}:${esc(w.variant)}</b> ` : ''}${w.id && w.state !== 'none' ? `<a href="#/build/${w.id}" title="Build ${w.id} in the Builds view: its log and progress">build ${w.id}</a> ` : ''}<span class="${w.state === 'running' ? 'run' : ''}">${esc(st)}</span>${after}`;
  };
  const left = ws.filter(w => w.state !== 'done');
  return long ? `Waiting for ${ws.length > 1 ? `its builds (${left.length} of ${ws.length} not done)` : 'its build'}: ${ws.map(one).join(' · ')}.`
    : `waiting for ${left.length ? left.map(one).join(' · ') : ws.map(one).join(' · ')}`;
}
// (a run that ended, its files being copied back: not here yet, its values not taken yet)
export const copyingBack = x => !!(x && x.copying && !UNDER_WAY.includes(x.state));
// (a run being submitted: what the submission does now (the snapshot of its build, …), for how long so far)
export const submitStep = x => `${x.submitted ? fmtSecs(Date.now() / 1000 - x.submitted) + ' · ' : ''}${x.reason || 'submitting'}…`;
export const submitTick = x => x.state === 'submitting' && x.submitted ? ` data-since="${x.submitted}" data-post="${esc((x.reason || 'submitting') + '…')}"` : '';
// when a run ran, by its state (ended, started, submitted, queued): [text, title with all its times]
export function runWhen(x) {
  const t = RUN_ENDED.includes(x.state) ? ['ended', x.finished] : x.state === 'running' ? ['started', x.started]
    : ['pending', 'submitting'].includes(x.state) ? ['submitted', x.submitted] : x.state === 'waiting' ? ['queued', x.queued] : ['', null];
  return [t[1] ? `${t[0]} ${ago(t[1])}` : '', ['queued', 'submitted', 'started', 'finished'].filter(k => x[k]).map(k => `${k}: ${fmtWhen(x[k])}`).join('\n')];
}
export const runTip = x => `run ${x.id}${x.attempt > 1 ? `, attempt ${x.attempt}` : ''}${x.job ? `, job ${x.job}` : ''}${(w => w ? `, ${w}` : '')(runWhen(x)[0])}: ${neverRan(x) ? 'it never ran: a click, why' : saysWhy(x) ? 'click for its output' : 'click for its output and why it failed'}`;
// some of a run's job steps failed (one that completed counts all the same): how many; which, the first five, the batch's in its title
export function stepsBadge(x, attrs = '') {  // (attrs: of the badge; in the run's head, a completed run's: it opens its errors)
  const t = stepsText(x), s = x.steps;
  if (!t) return '';
  const more = s.failed - (s.first || []).length;
  return ` <span class="badge s-stale stepsb"${attrs} title="${esc(`${stepsWhich(x)}${x.state === 'completed' ? ' (it completed, and counts)' : ''}\n(srun, mpirun … of its job script; ${s.from === 'captures' ? 'as its shipyard_capture calls say' : 'as Slurm says, numbered as Slurm does'}):\n${[...(s.first || []), more > 0 ? `and ${more} more` : '', s.batch ? `batch (the job script itself): ${s.batch}` : ''].filter(Boolean).join('\n')}${x.state === 'completed' ? '\n(a click: its errors)' : ''}`)}">${esc(t)}</span>`;
}
// What a run is against the study as it is now, where that is not simply current: outdated (why; a click: what changed), accepted,
// files missing (of one outdated, or not in the study, its view says it), or not to count; job steps that failed
export function nowHtml(r) {
  const x = r.run, n = x.current === 'files missing' ? x.missing.length : 0;
  return [stepsBadge(x).trim(), outdatedOf(r).length ? oldBadge(x.id, outdatedOf(r)) : '', acceptedOf(r) ? accBadge(x.id, acceptedOf(r)) : '',
    n ? missBadge(x) : '',
    notCounted(r) ? `<span class="badge gone" title="${esc(noCountWhy(r))}">does not count</span>` : ''].filter(Boolean).join(' ');
}
export const stateHtml = r => `${runBadge(r.run.state, r.run)}${warmBadge(r)}${(b => b ? ' ' + b : '')(nowHtml(r))}
    ${infoHtml(r)}`;
const FETCHING = 'fetching its missing files…';
// how far a run is, how long it took (beside its state); of one that failed nothing but its files being copied back (saysWhy)
export function infoHtml(r) {
  const x = r.run;
  if (x.state === 'waiting') return `<span class="why waits">${waitsHtml(x.waits, false, x.after)}</span>`;
  const info = copyingBack(x) ? `copying its files back… (${fmtSecs(Date.now() / 1000 - x.copying)})`
    : fetching(x) ? `${fmtSecs(Date.now() / 1000 - x.fetching)} · ${FETCHING}`
    : !saysWhy(x) ? ''
    : x.state === 'running' ? [x.started ? fmtSecs(Date.now() / 1000 - x.started) : '', stepText(x), x.nodelist].filter(Boolean).join(' · ')
    : x.state === 'submitting' ? submitStep(x)
    : x.state === 'pending' ? (x.reason || '') + (x.est_start ? ` · start ~${String(x.est_start).replace('T', ' ').slice(0, 16)}` : '')
    : x.state === 'completed' ? fmtSecs(x.elapsed) + (x.node_hours >= 0.005 ? ` · ${fmtH(x.node_hours)} nh` : '')
    : '';
  if (!info) return '';
  return `<span class="${copyingBack(x) || fetching(x) || x.state === 'submitting' ? 'why pulse' : ['completed', 'running'].includes(x.state) ? 'why inl' : 'why'}" title="${esc(info + (stepText(x) ? '\n' + stepTip(x) : ''))}"${submitTick(x)}${fetching(x) ? ` data-since="${x.fetching}" data-post="${FETCHING}"` : ''}>${esc(info)}${x.state === 'pending' && (x.after || []).length ? ` · after ${warmUps(x.after)}` : ''}</span>`;
}
// the values a run gave, and those that could not be taken (of one that failed: in its view)
export function valuesHtml(r) {
  const x = r.run, mv = Object.entries(x.metrics || {}).map(([k, v]) => [k, typeof v === 'number' ? +v.toPrecision(5) : v]);
  return `${mv.length ? `<span class="why mono" title="${esc(mv.map(([k, v]) => `${k} = ${v}`).join('\n'))}">${esc(mv.map(([k, v]) => `${k}=${v}`).join(' '))}</span>` : ''}${(x.problems || []).length && saysWhy(x) ? `<span class="bad">${esc(x.problems.join('; '))}</span>` : ''}`;
}
