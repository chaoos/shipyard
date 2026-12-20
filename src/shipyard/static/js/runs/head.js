// The head of a study on its page, the same on every tab and in sight with its tabs: its title, its counts (each a link to
// Runs), Try…, Run…, its tabs; the commands of Builds above its table (Runs': runs/cmdbar.js). Until its plan is in the same with what is
// known (h: headNow), the buttons off: nothing moves then
import {app} from '../app.js';
import {errHtml} from '../form/fields.js';
import {tT} from '../lib/names.js';
import {formatRoute} from '../lib/route.js';
import {esc, ico, itemsHtml} from '../lib/util.js';
import {DONE_CHIP, buildMark, countChips} from './chips.js';
import {TRY_TIP, barChosen, runTitle} from './cmdbar.js';
import {buildsOf, toRun} from './facts.js';
import {isPoints, stateChips} from '../points/facts.js';
import {collectBtnHtml} from '../points/cmdbar.js';
import {CONVERT_BTN} from './convert.js';
import {pointsNow} from '../points/grid.js';
import {headNow, workingHtml} from './parts.js';
import {studyTabsHtml} from './runtabs.js';
import {bOn, bselKey, needsBuild, runBuildSel, runBusy, runIn, runList} from './study.js';
import {verifyTabLabel} from './verify.js';
// the study's tabs, always there, in this order, then the run tabs open (runs/runtabs.js; the browser tab's title says the one shown)
const RUN_TAB_LABELS = {overview: 'Overview', runs: 'Runs', builds: 'Builds', verify: 'Verify', process: 'Post-process', plot: 'Plot', results: 'Results', settings: 'Settings'};
// (a study of data points: Data points in place of Runs)
const POINT_TAB_LABELS = {overview: 'Overview', points: 'Data points', jobs: 'Jobs', builds: 'Builds', verify: 'Verify', process: 'Post-process', plot: 'Plot', results: 'Results', settings: 'Settings'};
export const tabLabel = tab => RUN_TAB_LABELS[tab] || POINT_TAB_LABELS[tab];
// (Copy… needs nothing of the plan: on at once)
const COPY = '<button data-scopy title="A new study of this one\'s settings as saved (study.toml and the files it names) and its pinned commits, nothing else: no runs, results or history (asks first)">Copy…</button>';
const btn = (act, label, title, dis, primary) => `<button data-run="${act}" class="${primary ? 'primary' : ''}${runBusy.has(act) ? ' busy' : ''}" ${dis || runBusy.has(act) ? 'disabled' : ''} title="${esc(title)}">${label}</button>`;
// (on Runs its bar has Try… and Run…: the head's held in their place, not seen, so that nothing moves from tab to tab)
const held = label => `<button class="held" tabindex="-1" aria-hidden="true">${label}</button>`;
const tryBtn = dis => btn('try', 'Try…', TRY_TIP, dis);
// Run…: how many the points are short of (of those chosen), what it does
function runBtn(d) {
  const nNew = d.runs.filter(r => toRun(r) && runIn(r)).length, toBuild = buildsOf(d, r => !r.problem && runIn(r)).filter(needsBuild).length;
  return btn('run', `Run${nNew ? ` ${nNew}` : ''}…`, runTitle(d, nNew, toBuild), !d.runs.length, true);
}
// h: what is known of the study; d: its plan, null: not in yet (failed: it could not be, the body says why)
export function headHtml(h, d, {done = false, failed = false} = {}) {
  const off = (act, label, primary) => btn(act, label, 'Once the study\'s runs are loaded', true, primary);
  const onRuns = app.runTab === 'runs', pts = isPoints(h);
  const acts = pts ? [collectBtnHtml()] : onRuns ? [held('Try…'), held(d ? runBtn(d).replace(/<[^>]*>/g, '') : 'Run…')]
    : d ? [tryBtn(!(d.points || []).length), runBtn(d)] : [off('try', 'Try…'), off('run', 'Run…', true)];
  const runsHref = formatRoute({view: 'runs', study: h.name, tab: pts ? 'points' : 'runs'});
  const pc = pts ? (pointsNow() || {}).counts || headNow(runList).counts : null;  // (of a study of data points: its repeats by state)
  const chips = pts ? pc ? stateChips(pc, {href: runsHref}) : '<span class="chips counts"><span class="meta" title="its data points are being worked out">…</span></span>'
    : h.counts ? countChips(h.counts, {done, href: runsHref}) : '<span class="chips counts"><span class="meta" title="its runs are being worked out">…</span></span>';
  return `<div class="svhead"><div class="row"><h3>${ico('study')}${esc(h.title)}</h3>${h.title !== h.name ? `<span class="meta mono" title="its id: the directory, its runs, its paths on the machines, the CLI">${esc(h.name)}</span>` : ''}${done ? DONE_CHIP : ''}${chips}${workingHtml()}
      <span style="margin-left:auto" class="row">
        ${[...acts, ...(pts ? [] : [CONVERT_BTN]), COPY, d ? btn('poll', '⟳', 'Ask the machines now how the jobs are', false) : off('poll', '⟳')].join('\n        ')}</span></div>
    <div class="tabbar">${studyTabsHtml(Object.entries(pts ? POINT_TAB_LABELS : RUN_TAB_LABELS).map(([k, l]) => [k, k === 'builds' && d ? `Builds (${d.builds.length})` : k === 'verify' ? verifyTabLabel() : l]), d)}</div></div>
    ${d ? problemsHtml(d) : ''}`;
}
// what is wrong with the study, what to look at (Try and Run refuse while it has problems): on every tab
const problemsHtml = d => `${d.problems.length ? `<div class="banner err" style="margin-top:8px">${itemsHtml(d.problems, errHtml)}</div>` : ''}
    ${(d.warnings || []).length ? `<div class="banner warn" style="margin-top:8px">${itemsHtml(d.warnings, errHtml)}</div>` : ''}`;
// (the cells and runs chosen, the machine its table shows only: what Build acts on)
const chosenText = d => [app.runChosen.size ? `${barChosen(d).n} chosen` : '', app.runOn ? 'on ' + tT(app.runOn) : ''].filter(Boolean).join(', ');
// Builds: Build (the builds ticked, else what the runs need, of the points and machine chosen on Runs), or what they are
export function buildsBarHtml(d) {
  for (const k of [...runBuildSel]) if (!d.builds.some(b => bselKey(b) === k)) runBuildSel.delete(k);  // (no longer the study's)
  const chosenB = d.builds.filter(b => runBuildSel.has(bselKey(b)) && bOn(b)), sel = chosenText(d);
  const rel = chosenB.length ? chosenB : buildsOf(d, r => !r.problem && runIn(r)), toBuild = rel.filter(needsBuild).length;
  const building = d.builds.filter(b => (b.active || []).length).length;
  const said = chosenB.length ? `<b>${chosenB.length} build${chosenB.length > 1 ? 's' : ''} chosen</b>: Build builds ${chosenB.length > 1 ? 'them' : 'it'} · <a href="#" data-run="clearbuilds">clear</a>`
    : `<span class="meta">Build builds what the runs need${sel ? ` (${esc(sel)})` : ''}: tick some for those only</span>`;
  return `<div class="cmdbar${chosenB.length ? ' on' : ''}"><span class="said">${said}</span><span class="cmds">
      ${toBuild || runBusy.has('build') ? btn('build', `Build${toBuild ? ` ${toBuild}` : ''}`, chosenB.length ? `Build the ${chosenB.length} chosen (those not up to date), without running them` : `Build what the runs need${sel ? ` (${sel})` : ''} (not up to date), without running them: check the builds, then Run, which uses them; to build only some, tick them`, false)
    : buildMark(rel, chosenB.length ? chosenB : buildsOf(d, runIn), building, chosenB.length)}</span></div>`;
}
