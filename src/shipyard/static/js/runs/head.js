// The head of a study on its page, the same on every tab and in sight with its tabs: its title, its counts (each a link to
// Runs), Try…, Run…, its tabs; the commands of Runs and Builds above their tables. Until its plan is in the same with what is
// known (h: headNow), the buttons off: nothing moves then
import {app} from '../app.js';
import {errHtml} from '../form/fields.js';
import {tT} from '../lib/names.js';
import {formatRoute} from '../lib/route.js';
import {esc, ico, itemsHtml} from '../lib/util.js';
import {batchShown} from './batches.js';
import {DONE_CHIP, buildMark, countChips} from './chips.js';
import {chosenSum, resolveChosen} from './chosen.js';
import {deletable} from './delete.js';
import {buildsOf, ofBatch, toRun} from './facts.js';
import {workingHtml} from './parts.js';
import {studyTabsHtml} from './runtabs.js';
import {UNDER_WAY, bOn, bselKey, needsBuild, runBuildSel, runBusy, runIn} from './study.js';
import {verifyTabLabel} from './verify.js';
// the study's tabs, always there, in this order, then the run tabs open (runs/runtabs.js; the browser tab's title says the one shown)
export const RUN_TAB_LABELS = {overview: 'Overview', runs: 'Runs', builds: 'Builds', verify: 'Verify', process: 'Post-process', plot: 'Plot', results: 'Results', settings: 'Settings'};
// (Copy… needs nothing of the plan: on at once)
const COPY = '<button data-scopy title="A new study of this one\'s settings as saved (study.toml and the files it names) and its pinned commits, nothing else: no runs, results or history (asks first)">Copy…</button>';
const btn = (act, label, title, dis, primary, danger) => `<button data-run="${act}" class="${primary ? 'primary' : ''}${danger ? ' danger' : ''}${runBusy.has(act) ? ' busy' : ''}" ${dis || runBusy.has(act) ? 'disabled' : ''} title="${esc(title)}">${label}</button>`;
// (on Runs its bar has Try… and Run…: the head's held in their place, not seen, so that nothing moves from tab to tab)
const held = label => `<button class="held" tabindex="-1" aria-hidden="true">${label}</button>`;
const tryBtn = (dis, title = 'One run of each of the points on the machines you choose, to check that the study runs and its values come back (asked each time)') => btn('try', 'Try…', title, dis);
// Run…: how many the points are short of (of those chosen), what it does
function runBtn(d) {
  const nNew = d.runs.filter(r => toRun(r) && runIn(r)).length, toBuild = buildsOf(d, r => !r.problem && runIn(r)).filter(needsBuild).length;
  return btn('run', `Run${nNew ? ` ${nNew}` : ''}…`, `Choose what runs${nNew ? ` (${nNew} the points are short of)` : ''}: the points and machines, each with how many runs it has, and how many go in: up to the study's ${d.repeats - (d.warmup || 0)} run${d.repeats - (d.warmup || 0) > 1 ? 's' : ''} of each (runs that count: under way, or completed and not outdated; failed ones and warm-up ones not), or more of each, warm-up runs first. The runs there are stay: a new one is the next repeat of its point` + (toBuild ? ' (what they need is built first: Build, in the tab Builds, only builds)' : ''), !d.runs.length, true);
}
// h: what is known of the study; d: its plan, null: not in yet (failed: it could not be, the body says why)
export function headHtml(h, d, {done = false, failed = false} = {}) {
  const off = (act, label, primary) => btn(act, label, 'Once the study\'s runs are loaded', true, primary);
  const onRuns = app.runTab === 'runs';
  const acts = onRuns ? [held('Try…'), held(d ? runBtn(d).replace(/<[^>]*>/g, '') : 'Run…')]
    : d ? [tryBtn(!(d.points || []).length), runBtn(d)] : [off('try', 'Try…'), off('run', 'Run…', true)];
  const runsHref = formatRoute({view: 'runs', study: h.name, tab: 'runs'});
  return `<div class="svhead"><div class="row"><h3>${ico('study')}${esc(h.title)}</h3>${h.title !== h.name ? `<span class="meta mono" title="its id: the directory, its runs, its paths on the machines, the CLI">${esc(h.name)}</span>` : ''}${done ? DONE_CHIP : ''}${h.counts ? countChips(h.counts, {done, href: runsHref}) : '<span class="chips counts"><span class="meta" title="its runs are being worked out">…</span></span>'}${workingHtml()}
      <span style="margin-left:auto" class="row">
        ${[...acts, COPY, d ? btn('poll', '⟳', 'Ask the machines now how the jobs are', false) : off('poll', '⟳')].join('\n        ')}</span></div>
    <div class="tabbar">${studyTabsHtml(Object.entries(RUN_TAB_LABELS).map(([k, l]) => [k, k === 'builds' && d ? `Builds (${d.builds.length})` : k === 'verify' ? verifyTabLabel() : l]), d)}</div></div>
    ${d ? problemsHtml(d) : ''}`;
}
// what is wrong with the study, what to look at (Try and Run refuse while it has problems): on every tab
const problemsHtml = d => `${d.problems.length ? `<div class="banner err" style="margin-top:8px">${itemsHtml(d.problems, errHtml)}</div>` : ''}
    ${(d.warnings || []).length ? `<div class="banner warn" style="margin-top:8px">${itemsHtml(d.warnings, errHtml)}</div>` : ''}`;
// (the cells and runs chosen, the machine its table shows only: what the buttons act on; ch: of chosenHere)
const chosenText = ch => [ch.n ? `${ch.n} chosen` : '', app.runOn ? 'on ' + tT(app.runOn) : ''].filter(Boolean).join(', ');
// the chosen as they are now: how many, what they are, the cells that show newer runs than they were chosen with
function chosenHere(d) {
  if (!app.runChosen.size) return {n: 0, by: [], newer: []};
  const {items, newer} = resolveChosen(app.runChosen, d, ofBatch(d, batchShown(d)));
  return {...chosenSum(items), newer};
}
// Runs: what the buttons above its table act on (the cells and runs ticked, the machine chosen; none: the study), Run…, Try…, Cancel, Delete…
export function runsBarHtml(d) {
  const ch = chosenHere(d), sel = chosenText(ch), of = sel ? ` (${sel})` : '', k = ch.newer.length;
  const underWay = [...d.runs, ...(d.gone || [])].some(r => r.run && UNDER_WAY.includes(r.run.state) && runIn(r));
  const newer = k ? ` · <span class="newer" title="chosen with the run each showed then: the commands act on that one">${k} chosen cell${k > 1 ? 's' : ''} now show${k > 1 ? '' : 's'} ${k > 1 ? 'newer runs' : 'a newer run'}</span> · <a href="#" data-run="choosenewer" title="choose ${k > 1 ? 'them' : 'it'} with the run${k > 1 ? 's' : ''} shown now">choose ${k > 1 ? 'those' : 'that'}</a>` : '';
  const said = app.runChosen.size ? `<b>${ch.n} chosen</b>${ch.by.length ? `: ${ch.by.map(([w, n]) => `${n} ${esc(w)}`).join(' · ')}` : ''}${app.runOn ? ` (on ${esc(tT(app.runOn))} only)` : ''} · <a href="#" data-run="clearsel">clear</a>${newer}`
    : app.runOn ? `<b>${esc(tT(app.runOn))}</b> only: the buttons act on its runs · <a href="#" data-run="clearon">every machine</a>`
    : '<span class="meta">Nothing chosen: tick cells or runs (the buttons act on the whole study meanwhile)</span>';
  return `<div class="cmdbar rbar${sel ? ' on' : ''}"><span class="said">${said}</span><span class="cmds">
      ${runBtn(d)}
      ${tryBtn(!(d.points || []).length)}
      ${btn('cancel', 'Cancel', 'Cancel the runs under way' + of + ' (scancel; the shell launcher: skips them)', !underWay)}
      ${btn('delruns', 'Delete…', `Delete runs${of || ' of the study'}: choose them (the outdated ones, those that failed, older than some days …), with what each takes here and on the machine (asks first)`, !deletable(d).some(r => !UNDER_WAY.includes(r.run.state)), false, true)}</span></div>`;
}
// Builds: Build (the builds ticked, else what the runs need, of the points and machine chosen on Runs), or what they are
export function buildsBarHtml(d) {
  for (const k of [...runBuildSel]) if (!d.builds.some(b => bselKey(b) === k)) runBuildSel.delete(k);  // (no longer the study's)
  const chosenB = d.builds.filter(b => runBuildSel.has(bselKey(b)) && bOn(b)), sel = chosenText(chosenHere(d));
  const rel = chosenB.length ? chosenB : buildsOf(d, r => !r.problem && runIn(r)), toBuild = rel.filter(needsBuild).length;
  const building = d.builds.filter(b => (b.active || []).length).length;
  const said = chosenB.length ? `<b>${chosenB.length} build${chosenB.length > 1 ? 's' : ''} chosen</b>: Build builds ${chosenB.length > 1 ? 'them' : 'it'} · <a href="#" data-run="clearbuilds">clear</a>`
    : `<span class="meta">Build builds what the runs need${sel ? ` (${esc(sel)})` : ''}: tick some for those only</span>`;
  return `<div class="cmdbar${chosenB.length ? ' on' : ''}"><span class="said">${said}</span><span class="cmds">
      ${toBuild || runBusy.has('build') ? btn('build', `Build${toBuild ? ` ${toBuild}` : ''}`, chosenB.length ? `Build the ${chosenB.length} chosen (those not up to date), without running them` : `Build what the runs need${sel ? ` (${sel})` : ''} (not up to date), without running them: check the builds, then Run, which uses them; to build only some, tick them`, false)
    : buildMark(rel, chosenB.length ? chosenB : buildsOf(d, runIn), building, chosenB.length)}</span></div>`;
}
