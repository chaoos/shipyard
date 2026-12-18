// The head of a study on its page: its title and buttons, how it went on each machine, what it is, its tabs. Until its plan is in
// the same with what is known (h: headNow), the buttons off, a grey bar (.ph) where the rest comes: nothing moves then
import {app} from '../app.js';
import {errHtml} from '../form/fields.js';
import {tabsHtml} from '../lib/keys.js';
import {buildT, cT, mT, tT} from '../lib/names.js';
import {mdBlock} from '../lib/md.js';
import {closeBtn, esc, fmtH, ico, itemsHtml, pathCopy, shPath} from '../lib/util.js';
import {batchShown, machinesHtml} from './batches.js';
import {DONE_CHIP, buildMark, countChips} from './chips.js';
import {deletable} from './delete.js';
import {buildsOf, nodeHours, ofBatch, runsN, studyRuns, toRun} from './facts.js';
import {workingHtml} from './parts.js';
import {UNDER_WAY, bOn, bselKey, needsBuild, runBuildSel, runBusy, runGroupsText, runIn, runPoints} from './study.js';
import {verifyTabLabel} from './verify.js';
const ph = w => `<span class="ph" style="width:${w}"></span>`;
const targetsIn = h => Array.isArray(h.targets) ? h.targets : [...new Set(Object.values(h.targets_of || {}).flatMap(o => Object.values(o).flat()))];  // (the list's entry; the head)
// (Copy… needs nothing of the plan: on at once)
const COPY = '<button data-scopy title="A new study of this one\'s settings as saved (study.toml and the files it names) and its pinned commits, nothing else: no runs, results or history (asks first)">Copy…</button>';
const btn = (act, label, title, dis, primary, danger) => `<button data-run="${act}" class="${primary ? 'primary' : ''}${danger ? ' danger' : ''}${runBusy.has(act) ? ' busy' : ''}" ${dis || runBusy.has(act) ? 'disabled' : ''} title="${esc(title)}">${label}</button>`;
// h: what is known of the study; d: its plan, null: not in yet (failed: it could not be, the body says why)
export function headHtml(h, d, {done = false, failed = false} = {}) {
  const x = d ? ofPlan(d) : ofHead(h, failed);
  return `<div class="row"><h3>${ico('study')}${esc(h.title)}</h3>${h.title !== h.name ? `<span class="meta mono" title="its id: the directory, its runs, its paths on the machines, the CLI">${esc(h.name)}</span>` : ''}${done ? DONE_CHIP : ''}${h.counts ? countChips(h.counts, {done}) : '<span class="chips counts"><span class="meta" title="its runs are being worked out">…</span></span>'}${workingHtml()}
      <span style="margin-left:auto" class="row">
        ${x.on}
        <span class="buildslot">${x.build}</span>
        ${x.acts}</span></div>
    ${x.machines}
    ${h.description ? `<div class="sdesc">${mdBlock(h.description)}</div>` : ''}
    <div class="meta">${h.targets_of ? whatHtml(h) : ph('30%')} · ${x.runs}${h.launcher ? ' · launcher ' + esc(h.launcher) : ''}</div>
    <div class="meta">commit: ${x.commit}</div>
    <div class="meta pathline">${h.results ? pathsHtml(h) : h.dir ? pathCopy(h.dir, 'the study\'s directory', 60) : ph('30%')}</div>
    ${x.said}
    <div class="tabbar">${tabsHtml([['runs', 'Runs'], ['builds', x.builds], ['verify', verifyTabLabel()], ['process', 'Post-process'], ['plot', 'Plot'], ['results', 'Results'], ['settings', 'Settings']], app.runTab, 'rtab', {label: 'The study'})}
      ${x.chosen}</div>`;
}
const whatHtml = h => `${(h.codes || [h.code]).length > 1 ? `codes ${esc(h.codes.map(cT).join(', '))} (${(h.run_groups || []).length ? runGroupsText(h) : 'a run of each'}) · targets ${esc([...new Set(Object.values(h.targets_of).flatMap(o => Object.values(o).flat()))].map(tT).join(', '))}` : `${esc(cT(h.code))} · targets ${esc(Object.entries(h.targets).map(([v, ts]) => (Object.keys(h.targets).length > 1 || v !== 'default' ? v + ': ' : '') + ts.map(tT).join(', ')).join(' · '))}${(h.run_groups || []).length ? ' (' + runGroupsText(h) + ')' : ''}`}`;
const pathsHtml = h => `${pathCopy(h.dir, 'the study\'s directory', 60)} → ${h.results === h.dir + '/results' ? `<span class="mono" title="the results directory: ${esc(shPath(h.results))}">results/</span>` : 'results ' + pathCopy(h.results, 'the results directory', 60)}`;
// what its head says before its plan is in: its runs' counts (as last known), no actions
function ofHead(h, failed) {
  const ts = targetsIn(h), off = (act, label, primary, danger) => btn(act, label, 'Once the study\'s runs are loaded', true, primary, danger);
  const ran = h.ran ?? Object.keys(h.counts || {}).some(k => k !== 'new');
  return {on: ts.length > 1 ? `<span class="onscope">${onSelect(ts, app.runTab === 'runs' || app.runTab === 'builds', true)}</span>` : '', build: '<button disabled>Build</button>',
    acts: [off('try', 'Try…'), off('run', 'Run…', true), off('cancel', 'Cancel'), COPY, off('delruns', 'Delete…', false, true), off('poll', '⟳')].join('\n        '),
    machines: ran ? `<div class="mstates">${ts.map(t => `<span>${esc(tT(t))} <span class="badge phb"></span></span>`).join('')}</div>` : '',
    runs: failed ? 'its runs could not be loaded' : ph('22em'), commit: failed ? esc(h.commit || '') : `<span class="mono">${ph('26em')}</span>`, said: '', builds: 'Builds', chosen: ''};
}
function ofPlan(d) {
  const targetsOf = d.all_targets || [...new Set(d.runs.map(r => r.target))];
  if (app.runOn && !targetsOf.includes(app.runOn)) app.runOn = '';
  const sel = runPoints.size || app.runOn ? ` (${[runPoints.size ? `${runPoints.size} point${runPoints.size > 1 ? 's' : ''}` : '', app.runOn ? 'on ' + tT(app.runOn) : ''].filter(Boolean).join(', ')})` : '';
  const underWay = d.runs.some(r => r.run && UNDER_WAY.includes(r.run.state) && runIn(r));
  const nNew = d.runs.filter(r => toRun(r) && runIn(r)).length;
  for (const k of [...runBuildSel]) if (!d.builds.some(b => bselKey(b) === k)) runBuildSel.delete(k);  // (no longer the study's)
  const chosenB = d.builds.filter(b => runBuildSel.has(bselKey(b)) && bOn(b));
  const rel = chosenB.length ? chosenB : buildsOf(d, r => !r.problem && runIn(r)), toBuild = rel.filter(needsBuild).length;
  const building = d.builds.filter(b => (b.active || []).length).length;
  const pins = Object.entries(d.pins).map(([k, p]) => `${(d.codes || []).length > 1 ? esc(buildT(k)) : esc(cT(d.code)) + ':' + esc(k)} ${p.error ? `<span class="cellerr">${esc(p.error)}</span>` : `<span class="mono">${esc((p.sha || '').slice(0, 12))}</span>${p.pinned && p.now ? ` (pinned; <span title="${esc(`the clone is at ${p.now.slice(0, 12)} now${p.subject ? ': ' + p.subject : ''}; Run… (or Build) can build that one instead`)}">the clone has moved on: <span class="mono">${esc(p.now.slice(0, 12))}</span></span>)` : p.pinned ? ' (pinned)' : d.commit === 'pin' ? ' (pinned on Build or Run)' : k.includes('@') ? ' (follows the branch)' : ' (follows the clone)'}`}`).join(', ');
  return {on: targetsOf.length > 1 ? `<span class="onscope">${onSelect(targetsOf, scopeInTable(d))}</span>` : '',
    build: toBuild || runBusy.has('build') ? btn('build', `Build${toBuild ? ` ${toBuild}` : ''}`, chosenB.length ? `Build the ${chosenB.length} chosen in the tab Builds (those not up to date), without running them` : `Build what the runs need${sel} (not up to date), without running them: check the builds (tab Builds), then Run, which uses them; to build only some, tick them in the tab Builds`, false) : buildMark(rel, chosenB.length ? chosenB : buildsOf(d, runIn), building, chosenB.length),
    acts: [btn('try', 'Try…', 'One run of each of the points on the machines you choose, to check that the study runs and its values come back (asked each time)', !(d.points || []).length),
      btn('run', `Run${nNew ? ` ${nNew}` : ''}…`, `Choose what runs${nNew ? ` (${nNew} the points are short of)` : ''}: the points and machines, each with how many runs it has, and how many go in: up to the study's ${d.repeats - (d.warmup || 0)} run${d.repeats - (d.warmup || 0) > 1 ? 's' : ''} of each (runs that count: under way, or completed and not outdated; failed ones and warm-up ones not), or more of each, warm-up runs first. The runs there are stay: a new one is the next repeat of its point` + (toBuild ? ' (what they need is built first: Build alone only builds)' : ''), !d.runs.length, true),
      btn('cancel', 'Cancel', 'Cancel the runs under way' + sel + ' (scancel; the shell launcher: skips them)', !underWay),
      COPY,
      btn('delruns', 'Delete…', `Delete runs${sel || ' of the study'}: choose them (the outdated ones, those that failed, older than some days …), with what each takes here and on the machine (asks first)`, !deletable(d).some(r => !UNDER_WAY.includes(r.run.state)), false, true),
      btn('poll', '⟳', 'Ask the machines now how the jobs are', false)].join('\n        '),
    machines: machinesHtml(d),
    runs: `${runsN(studyRuns(d))} (${d.repeats} repeat${d.repeats > 1 ? 's' : ''}${d.warmup ? `, the first ${d.warmup > 1 ? d.warmup + ' ' : ''}warm-up` : ''}) in ${d.arrays} job array${d.arrays !== 1 ? 's' : ''}`,
    commit: `${pins || esc(d.commit)}${hoursHtml(d)}`,
    said: `${d.problems.length ? `<div class="banner err" style="margin-top:8px">${itemsHtml(d.problems, errHtml)}</div>` : ''}
    ${(d.warnings || []).length ? `<div class="banner warn" style="margin-top:8px">${itemsHtml(d.warnings, errHtml)}</div>` : ''}`,
    builds: `Builds (${d.builds.length})`,
    chosen: `${runPoints.size ? (m => `<span class="meta" style="margin-left:auto">${runPoints.size} point${runPoints.size > 1 ? 's' : ''} chosen (${m} run${m !== 1 ? 's' : ''}): the buttons act on them · <a href="#" data-run="clearpts">clear</a></span>`)(studyRuns(d, runIn)) : ''}
      ${chosenB.length ? `<span class="meta" style="${runPoints.size ? '' : 'margin-left:auto'}">${chosenB.length} build${chosenB.length > 1 ? 's' : ''} chosen: Build builds ${chosenB.length > 1 ? 'them' : 'it'} · <a href="#" data-run="clearbuilds">clear</a></span>` : ''}`};
}
// the node-hours in the study's header: of what is to run, and used; '' while there are none
function hoursHtml(d) {
  const {toRun, used} = nodeHours(d);
  const of = (what, by, pre) => Object.keys(by).length ? `${what} ${Object.entries(by).map(([m, h]) => `${esc(fmtH(h, pre))} on ${esc(mT(m))}`).join(', ')}` : '';
  const parts = [of('to run', toRun, '~'), of('used', used)].filter(Boolean);
  return parts.length ? ` · <span title="to run: the estimate (time limit × nodes) of the runs Run would submit; used: by the runs there are (elapsed × nodes)">node-hours: ${parts.join(' · ')}</span>` : '';
}
// The study's "on" beside the buttons: a select; where the tab's table has it (inTable), the machine chosen only, in
// the select's place, which stays (held, not seen: the buttons and the tabs would move from tab to tab)
const onSelect = (targets, inTable, off = false) => `<label class="meta${inTable ? ' held' : ''}" ${inTable ? 'aria-hidden="true"' : 'title="What Build, Cancel and Delete… act on: every machine, or one (Run… and Try… ask which)"'}>on <select ${inTable || off ? 'disabled' : 'id="run-on"'} style="width:auto">${
  [['', `all ${targets.length} machines`], ...targets.map(t => [t, tT(t)])].map(([v, l]) => `<option value="${esc(v)}" ${v === app.runOn ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></label>`
  + (inTable && app.runOn ? `<span class="onchip">on <b>${esc(tT(app.runOn))}</b> only ${closeBtn('data-run="clearon"', 'Every machine again')}</span>` : '');
// (whether the tab's table has that select: none in the study's header then)
const scopeInTable = d => (ts => ts.size > 0 && (app.runOn ? ts.add(app.runOn) : ts).size > 1)(new Set((app.runTab === 'runs' ? ofBatch(d, batchShown(d)).runs : app.runTab === 'builds' ? d.builds : []).map(x => x.target)));
