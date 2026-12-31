// The head of a study on its page, the same on every tab and in sight with its tabs: its title, its repeats by state (each a
// link to Data points), Run…, its tabs; the commands of Builds above its table. Until its plan is in the same with what is
// known (h: headNow), the buttons off: nothing moves then. One its study.toml did not convert at the start: Convert…, Settings
import {app} from '../app.js';
import {errHtml} from '../form/fields.js';
import {footBarHtml} from '../lib/footbar.js';
import {tT} from '../lib/names.js';
import {isPhone} from '../lib/phone.js';
import {formatRoute} from '../lib/route.js';
import {esc, ico, itemsHtml} from '../lib/util.js';
import {DONE_CHIP, buildMark} from './chips.js';
import {buildsOf} from './facts.js';
import {isPoints, stateChips} from '../points/facts.js';
import {cleanBtnHtml, collectBtnHtml} from '../points/cmdbar.js';
import {CONVERT_BTN} from './convert.js';
import {pointsNow} from '../points/grid.js';
import {headNow, workingHtml} from './parts.js';
import {studyTabsHtml} from './runtabs.js';
import {bOn, bselKey, needsBuild, runBuildSel, runBusy, runList} from './study.js';
import {verifyTabLabel} from './verify.js';
// the study's tabs, always there, in this order, then the data points' tabs open (points/ptab.js; the browser tab's title says the one shown)
const POINT_TAB_LABELS = {overview: 'Overview', points: 'Data points', jobs: 'Jobs', builds: 'Builds', verify: 'Verify', process: 'Post-process', plot: 'Plot', results: 'Results', settings: 'Settings'};
export const tabLabel = tab => POINT_TAB_LABELS[tab];
// (Copy… needs nothing of the plan: on at once)
const COPY = '<button data-scopy title="A new study of this one\'s settings as saved (study.toml and the files it names) and its pinned commits, nothing else: no attempts, results or history (asks first)">Copy…</button>';
const btn = (act, label, title, dis, primary) => `<button data-run="${act}" class="${primary ? 'primary' : ''}${runBusy.has(act) ? ' busy' : ''}" ${dis || runBusy.has(act) ? 'disabled' : ''} title="${esc(title)}">${label}</button>`;
// h: what is known of the study; d: its plan, null: not in yet (failed: it could not be, the body says why)
export function headHtml(h, d, {done = false} = {}) {
  const pts = isPoints(h), runsHref = formatRoute({view: 'runs', study: h.name, tab: 'points'});
  const pc = pts ? (pointsNow() || {}).counts || headNow(runList).counts : null;  // (its repeats by state)
  // (on a phone not where the tab says them itself: Data points' choices, the Overview's first lines)
  const chips = !pts || (isPhone() && ['overview', 'points'].includes(app.runTab)) ? '' : pc ? stateChips(pc, {href: runsHref}) : '<span class="chips counts"><span class="meta" title="its data points are being worked out">…</span></span>';
  const acts = pts ? [collectBtnHtml(), cleanBtnHtml(), COPY, d ? btn('poll', '⟳', 'Ask the machines now how the jobs are', false) : btn('poll', '⟳', 'Once the study is loaded', true)] : [CONVERT_BTN, COPY];
  return `<div class="svhead"><div class="row"><h3>${ico('study')}${esc(h.title)}</h3>${h.title !== h.name ? `<span class="meta mono" title="its id: the directory, its attempts, its paths on the machines, the CLI">${esc(h.name)}</span>` : ''}${done ? DONE_CHIP : ''}${chips}${workingHtml()}
      <span style="margin-left:auto" class="row">
        ${acts.join('\n        ')}</span></div>
    <div class="tabbar">${studyTabsHtml(pts ? Object.entries(POINT_TAB_LABELS).map(([k, l]) => [k, k === 'builds' && d ? `Builds (${d.builds.length})` : k === 'verify' ? verifyTabLabel() : l]) : [['settings', 'Settings']])}</div></div>
    ${d && pts ? problemsHtml(d) : ''}`;
}
// what is wrong with the study, what to look at (Try and Run refuse while it has problems): on every tab
const problemsHtml = d => `${d.problems.length ? `<div class="banner err" style="margin-top:8px">${itemsHtml(d.problems, errHtml)}</div>` : ''}
    ${(d.warnings || []).length ? `<div class="banner warn" style="margin-top:8px">${itemsHtml(d.warnings, errHtml)}</div>` : ''}`;
// (the machine its table shows only: what Build acts on)
const chosenText = () => app.runOn ? 'on ' + tT(app.runOn) : '';
// Builds: Build (the builds ticked, else what the data points need, on the machine shown), or what they are
export function buildsBarHtml(d) {
  for (const k of [...runBuildSel]) if (!d.builds.some(b => bselKey(b) === k)) runBuildSel.delete(k);  // (no longer the study's)
  const chosenB = d.builds.filter(b => runBuildSel.has(bselKey(b)) && bOn(b)), sel = chosenText(d);
  const building = d.builds.filter(b => (b.active || []).length).length;
  const cmds = chosen => {  // (Build of these; none: of what the data points need)
    const rel = chosen.length ? chosen : buildsOf(d, r => !r.problem && bOn(r)), toBuild = rel.filter(needsBuild).length;
    return toBuild || runBusy.has('build') ? btn('build', `Build${toBuild ? ` ${toBuild}` : ''}`, chosen.length ? `Build the ${chosen.length} chosen (those not up to date), without running them` : `Build what the data points need${sel ? ` (${sel})` : ''} (not up to date), without running them: check the builds, then Run…, which uses them; to build only some, tick them`, false)
      : buildMark(rel, chosen.length ? chosen : buildsOf(d, bOn), building, chosen.length);
  };
  const n = `<b>${chosenB.length} build${chosenB.length > 1 ? 's' : ''} chosen</b>`;
  const bar = (chosen, said, more = '') => `<div class="cmdbar${more || (chosen.length ? ' on' : '')}"><span class="said">${said}</span><span class="cmds">
      ${cmds(chosen)}</span></div>`;
  const all = `<span class="meta">Build builds what the data points need${sel ? ` (${esc(sel)})` : ''}: tick some for those only</span>`;
  if (!chosenB.length) return bar([], all, isPhone() ? ' still' : '');
  // (a phone: at the bottom of the screen; its place here kept, the cards stay where they are under the finger)
  if (isPhone()) return bar([], all, ' still kept') + footBarHtml(n, '<button type="button" data-run="clearbuilds">Clear</button>', cmds(chosenB), {cls: 'one'});
  return bar(chosenB, `${n}: Build builds ${chosenB.length > 1 ? 'them' : 'it'} · <a href="#" data-run="clearbuilds">clear</a>`);
}
