// A study's Overview, the tab it opens on: its description, how it went on each machine, its node-hours, what it is (folded).
// Drawn at once from what is known (h: headNow), a grey bar (.ph) where what needs its plan (d) comes
import {buildT, cT, mT, tT} from '../lib/names.js';
import {mdBlock} from '../lib/md.js';
import {esc, fmtH, pathCopy, shPath} from '../lib/util.js';
import {machinesHtml} from './batches.js';
import {nodeHours, runsN, studyRuns} from './facts.js';
import {runGroupsText} from './study.js';
const ph = w => `<span class="ph" style="width:${w}"></span>`;
const targetsIn = h => Array.isArray(h.targets) ? h.targets : [...new Set(Object.values(h.targets_of || {}).flatMap(o => Object.values(o).flat()))];  // (the list's entry; the head)
export function studyOverviewHtml(h, d, failed = false) {
  const ts = targetsIn(h), ran = d ? true : h.ran ?? Object.keys(h.counts || {}).some(k => k !== 'new');
  const machines = d ? machinesHtml(d) : ran ? `<div class="mstates">${ts.map(t => `<span>${esc(tT(t))} <span class="badge phb"></span></span>`).join('')}</div>` : '';
  const hours = d ? hoursHtml(d) : '';
  const codes = (h.codes || [h.code]).filter(Boolean);
  return `${h.description ? `<div class="sdesc">${mdBlock(h.description)}</div>` : ''}
    <div class="ov1">
    ${machines ? `<h4>By machine</h4>${machines}` : ''}
    ${hours ? `<h4>Node-hours</h4><div class="meta">${hours}</div>` : ''}
    <h4>The study</h4>
    <details class="about" data-k="about"><summary><b>${esc(codes.map(cT).join(', '))}</b> · ${ts.length} target${ts.length !== 1 ? 's' : ''}${d ? ` · ${runsText(d)}` : ''}</summary>
      <div class="meta">${h.targets_of ? whatHtml(h) : ph('30%')} · ${d ? runsText(d) : failed ? 'its runs could not be loaded' : ph('22em')}${h.launcher ? ' · launcher ' + esc(h.launcher) : ''}</div>
      <div class="meta">commit: ${d ? pinsHtml(d) : failed ? esc(h.commit || '') : `<span class="mono">${ph('26em')}</span>`}</div>
      <div class="meta pathline">${h.results ? pathsHtml(h) : h.dir ? pathCopy(h.dir, 'the study\'s directory', 60) : ph('30%')}</div>
    </details></div>`;
}
const runsText = d => `${runsN(studyRuns(d))} (${d.repeats} repeat${d.repeats > 1 ? 's' : ''}${d.warmup ? `, the first ${d.warmup > 1 ? d.warmup + ' ' : ''}warm-up` : ''}) in ${d.arrays} job array${d.arrays !== 1 ? 's' : ''}`;
const whatHtml = h => `${(h.codes || [h.code]).length > 1 ? `codes ${esc(h.codes.map(cT).join(', '))} (${(h.run_groups || []).length ? runGroupsText(h) : 'a run of each'}) · targets ${esc([...new Set(Object.values(h.targets_of).flatMap(o => Object.values(o).flat()))].map(tT).join(', '))}` : `${esc(cT(h.code))} · targets ${esc(Object.entries(h.targets).map(([v, ts]) => (Object.keys(h.targets).length > 1 || v !== 'default' ? v + ': ' : '') + ts.map(tT).join(', ')).join(' · '))}${(h.run_groups || []).length ? ' (' + runGroupsText(h) + ')' : ''}`}`;
const pathsHtml = h => `${pathCopy(h.dir, 'the study\'s directory', 60)} → ${h.results === h.dir + '/results' ? `<span class="mono" title="the results directory: ${esc(shPath(h.results))}">results/</span>` : 'results ' + pathCopy(h.results, 'the results directory', 60)}`;
// the commits it builds: pinned, or what it follows
const pinsHtml = d => Object.entries(d.pins).map(([k, p]) => `${(d.codes || []).length > 1 ? esc(buildT(k)) : esc(cT(d.code)) + ':' + esc(k)} ${p.error ? `<span class="cellerr">${esc(p.error)}</span>` : `<span class="mono">${esc((p.sha || '').slice(0, 12))}</span>${p.pinned && p.now ? ` (pinned; <span title="${esc(`the clone is at ${p.now.slice(0, 12)} now${p.subject ? ': ' + p.subject : ''}; Run… (or Build) can build that one instead`)}">the clone has moved on: <span class="mono">${esc(p.now.slice(0, 12))}</span></span>)` : p.pinned ? ' (pinned)' : d.commit === 'pin' ? ' (pinned on Build or Run)' : k.includes('@') ? ' (follows the branch)' : ' (follows the clone)'}`}`).join(', ') || esc(d.commit);
// the node-hours: of what is to run, and used; '' while there are none
function hoursHtml(d) {
  const {toRun, used} = nodeHours(d);
  const of = (what, by, pre) => Object.keys(by).length ? `${what} ${Object.entries(by).map(([m, h]) => `${esc(fmtH(h, pre))} on ${esc(mT(m))}`).join(', ')}` : '';
  const parts = [of('to run', toRun, '~'), of('used', used)].filter(Boolean);
  return parts.length ? `<span title="to run: the estimate (time limit × nodes) of the runs Run would submit; used: by the runs there are (elapsed × nodes)">${parts.join(' · ')}</span>` : '';
}
