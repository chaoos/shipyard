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
import {buildMsgT, buildT, cT, instT, mT, msgT, nameHtml, shownVal, tT} from '../lib/names.js';
import {failedHtml, isFailed, loadingHtml, placeholder} from '../lib/load.js';
import {findByKey, focusKey, paint, paintAround} from '../lib/paint.js';
import {headWatcher, listReveal, reveal} from '../lib/reveal.js';
import {DATA_TABS, formatRoute} from '../lib/route.js';
import {$, ROW_TAB, agoT, api, asBtn, closeBtn, cls, esc, fmtH, fmtSecs, fmtSize, fmtWhen, ico, itemsHtml, mdBlock, pathCopy, sumOf, valText} from '../lib/util.js';
import {codeEnhance} from '../lib/widgets.js';
import {canLeave, go, runsNew, setTitle, view} from '../nav.js';
import {unitOf} from '../plot/svg.js';
import {plotTabHtml} from '../plot/tab.js';
import {accBadge, acceptBtn1, undoBtn1} from './accept.js';
import {givenLine} from './assume.js';
import {batchBarHtml, batchLink, batchShown, machinesHtml} from './batches.js';
import {DONE_CHIP, DONE_MARK, buildMark, countChips} from './chips.js';
import {dataBarHtml, isCurrent, leftOutText, resultRows} from './data.js';
import {deletable} from './delete.js';
import {RUN_FAILED, acceptedOf, asideOf, batchOf, buildLinks, buildsOf, fetching, isOutdated, missingText, neverRan, nodeHours, notCounted, ofBatch, oldRunCount, oldWhy, outdatedOf, repSay, repText, runStateLabel, runsN, setAside, studyMatch, studyRuns} from './facts.js';
import {fetchBtn1, fetchedText} from './fetch.js';
import {postHtml} from './post.js';
import {RUN_ENDED, UNDER_WAY, bOn, bselKey, hasWarm, isWarm, needsBuild, repsHtml, repsOk, repsText, runBuildSel, runBusy, runGroupsText, runIn, runList, runMeta, runPoints, runToml, warmBadge, workingHtml} from './study.js';
import {copyingBack, noCountWhy, runWhen, runsTable, submitStep, submitTick, waitsHtml} from './table.js';
import {verifyHtml, verifyTabLabel} from './verify.js';
// a run's output: stdout, stderr and the other text files it wrote, one at a time (a failed run: where its reason is)
export const FILES_TAB = '@files';  // (the tab Files: the browser of the run's files)
export const logFileQ = f => f && f !== 'stdout' && f !== 'stderr' && f !== FILES_TAB && !brOf(f) ? `?file=${encodeURIComponent(f)}` : '';
function runLogTabOf(x, L) {  // (the tabs: stdout, stderr, job.sh, the files opened from Files, Files)
  if (app.runLogTab === 'stdout' || app.runLogTab === 'stderr' || app.runLogTab === FILES_TAB) return app.runLogTab;
  if (brOf(app.runLogTab) && app.runBr && app.runBr.run === app.runPick && (app.runBr.tabs.includes(app.runLogTab) || app.runLogTab === scriptKey(L))) return app.runLogTab;
  const failed = RUN_FAILED.includes(x.state);
  return failed && L.stderr ? 'stderr' : !L.stdout && L.stderr ? 'stderr' : 'stdout';
}
export async function loadRunLog() {
  if (neverRan((runById(app.runData, app.runPick) || {}).run)) { app.runLog = {never: true}; return; }  // (nothing on the machine to ask for)
  try {
    let L;
    try { L = await api(`/api/run/${app.runPick}/log${logFileQ(app.runLogTab)}`); }
    catch (e) { if (!logFileQ(app.runLogTab)) throw e; app.runLogTab = null; L = await api(`/api/run/${app.runPick}/log`); }
    const r = runById(app.runData, app.runPick), tab = r ? runLogTabOf(r.run, L) : 'stdout';
    if (logFileQ(tab) && L.file !== tab) L = await api(`/api/run/${app.runPick}/log${logFileQ(tab)}`);
    app.runLog = L;
    // (a failed run whose reason is in a file of it: that file opened, once, as from Files)
    const m = r && RUN_FAILED.includes(r.run.state) && /\(in (.+)\)$/.exec(r.run.error || ''), B = r && brState();
    if (m && !B.auto && (L.files || []).some(f => f.name === m[1])) {
      B.auto = true;
      const k = brKey('local', m[1]);
      if (!B.tabs.includes(k)) B.tabs.push(k);
      app.runLogTab = k;
      await brLoadFile(k);
    }
    // (a completed run with nothing on stdout: the output file its values came from, once, as from Files)
    const f = r && r.run.state === 'completed' && !L.stdout && !B.auto && (L.files || []).find(e => e.output);
    if (f) {
      B.auto = true;
      const k = brKey(L.more && L.more.where === 'copied back' ? 'local' : 'machine', f.name);
      if (!B.tabs.includes(k)) B.tabs.push(k);
      app.runLogTab = k;
      await brLoadFile(k);
    }
  } catch (e) { app.runLog = {error: e.message}; }
}
// The list and the study, drawn anew after a click or an answer, which may come once the user is elsewhere in it: its form,
// being filled in, is left alone. What changes the form itself draws it: renderRunInnerKeep
export function renderRun() { renderRunList(); if (!renderRunAround()) renderRunInnerKeep(); }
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
  const ran = Object.keys(st.counts || {}).some(k => k !== 'new');  // (not only runs to run)
  const newText = sumOf(nw) ? `new: ${Object.entries(nw).map(([k, n]) => `${n} ${k}`).join(', ')} since you last looked` : '';
  const tip = [st.title || st.name, st.title && st.title !== st.name ? st.name : '', ...st.error ? [] : [`codes: ${codes.join(', ')}`, `machines: ${targets.join(', ')}`],
    newText, st.dir || st.path || ''].filter(Boolean).join('\n');
  const ttl = `${ico('study')}${esc(st.title || st.name)}${st.title && st.title !== st.name ? ` <span class="meta mono">${esc(st.name)}</span>` : ''}`;
  return `<a class="item${st.name === app.runSel ? ' on' : ''}${st.done ? ' done' : ''}${newText ? ' new' : ''}" tabindex="${stop ? 0 : -1}"${st.name === app.runSel ? ' aria-current="page"' : ''} href="${esc(formatRoute({view: 'runs', study: st.name}))}" title="${esc(tip)}"><span class="ttl">${st.done ? `<span class="tcut">${ttl}</span>${DONE_MARK}` : ttl}</span>
    <span class="meta">${st.error ? `<span class="cellerr">${esc(msgT(st.error))}</span>` : ran || st.done ? `${countChips(st.counts, {small: true, done: st.done})}` : st.working && !st.counts ? '<span title="its runs are being worked out">…</span>'
      : `${esc(codes.join(', '))} · ${machines} machine${machines > 1 ? 's' : ''}`}</span></a>`;
}
const sheadWatch = headWatcher();  // (the study's sticky head, as drawn)
// The study drawn anew (paint: the tables and logs stay where they were scrolled to, one at its end follows it; the
// field in focus keeps it, its caret and selection; caretEnd: the caret at its end, a click's being on the copy gone).
// A poll's waits while the user types or selects there; the user's own action always draws it.
export function renderRunInnerKeep({poll = false, caretEnd = false} = {}) {
  const v = $('#run-view');
  const fk = focusKey(document.activeElement, v), lk = focusKey(app.runLastField, v);
  if (fk && caretEnd) fk.end = true;
  const after = () => {
    const pa = v.querySelector('[data-ptsel-all]');
    if (pa) pa.indeterminate = runPoints.size > 0 && !pa.checked;  // (some points chosen, not all)
    codeEnhance(v);  // (the code editors made now: made by their observer later, they would take the focus away again)
    if (!lk) return;  // (where a placeholder clicked goes: that field as drawn now, its caret as it was; before the focus, which may set it)
    const f = app.runLastField = findByKey(v, lk);
    if (f && lk.a != null && f !== document.activeElement) try { f.setSelectionRange(lk.a, lk.b, lk.dir || 'none'); } catch { }
  };
  const logs = logPlaces(v);
  if (!paint(v, runInnerHtml(), {poll, force: !poll, again: () => renderRunInnerKeep(), after, focus: fk})) return false;
  formOf = formKey(); formSt = studyKey(); formCfg = cfgKey();
  sheadWatch(v, v.querySelector('#study-form > .shead, #study-toml > .shead'));  // (the study's sticky head: --ehead)
  logsTo(v, logs); logFollow(v);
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
  const d = app.runData;
  if (!d) {  // (loading: its title from the list, no buttons; the studies could not be: nor the study)
    if (isFailed(runList)) return `<div class="detail">${failedHtml(runList.failed, 'studies')}</div>`;
    const st = (runList || []).find(s => s.name === app.runSel);
    return `<div class="detail"><h3>${ico('study')}${esc(st ? st.title || st.name : app.runSel)}</h3>${workingHtml()}${loadingHtml()}</div>`;
  }
  if (isFailed(d)) {  // (not there: said so, its versions when it was removed; else the error, with Retry)
    if (d.failed.status !== 404) return `<div class="detail"><h3>${ico('study')}${esc(app.runSel)}</h3>${failedHtml(d.failed, 'studies')}</div>`;
    const del = (runMeta.deleted || []).find(x => x.name === app.runSel);
    return `<div class="detail"><h3>${ico('study')}${esc(app.runSel)}</h3><p class="meta">No study <b>${esc(app.runSel)}</b> here: removed or renamed? The studies are on the left.${del ? ` <a href="#" data-hdel="studies" data-hkey="${esc(del.key)}" data-hlabel="${esc('Removed study ' + (del.title || del.name))}">Its versions</a> (Deleted), to restore one.` : ''}</p></div>`;
  }
  if (d.error) return `<div class="detail"><h3>${esc(d.title || d.name)}</h3><div class="banner err" style="margin-top:8px">${errHtml(d.error)}</div>${formHtml(false)}</div>`;
  const targetsOf = d.all_targets || [...new Set(d.runs.map(r => r.target))];
  if (app.runOn && !targetsOf.includes(app.runOn)) app.runOn = '';
  const sel = runPoints.size || app.runOn ? ` (${[runPoints.size ? `${runPoints.size} point${runPoints.size > 1 ? 's' : ''}` : '', app.runOn ? 'on ' + tT(app.runOn) : ''].filter(Boolean).join(', ')})` : '';
  const underWay = d.runs.some(r => r.run && UNDER_WAY.includes(r.run.state) && runIn(r));
  const nNew = d.runs.filter(r => !r.run && !r.problem && runIn(r)).length;
  for (const k of [...runBuildSel]) if (!d.builds.some(b => bselKey(b) === k)) runBuildSel.delete(k);  // (no longer the study's)
  const chosenB = d.builds.filter(b => runBuildSel.has(bselKey(b)) && bOn(b));
  const rel = chosenB.length ? chosenB : buildsOf(d, r => !r.problem && runIn(r)), toBuild = rel.filter(needsBuild).length;
  const building = d.builds.filter(b => (b.active || []).length).length;
  const done = !isFailed(runList) && (runList || []).some(x => x.name === d.name && x.done);
  const btn = (act, label, title, dis, primary, danger) => `<button data-run="${act}" class="${primary ? 'primary' : ''}${danger ? ' danger' : ''}${runBusy.has(act) ? ' busy' : ''}" ${dis || runBusy.has(act) ? 'disabled' : ''} title="${esc(title)}">${label}</button>`;
  const pins = Object.entries(d.pins).map(([k, p]) => `${(d.codes || []).length > 1 ? esc(buildT(k)) : esc(cT(d.code)) + ':' + esc(k)} ${p.error ? `<span class="cellerr">${esc(p.error)}</span>` : `<span class="mono">${esc((p.sha || '').slice(0, 12))}</span>${p.pinned && p.now ? ` (pinned; <span title="${esc(`the clone is at ${p.now.slice(0, 12)} now${p.subject ? ': ' + p.subject : ''}; Run… (or Build) can build that one instead`)}">the clone has moved on: <span class="mono">${esc(p.now.slice(0, 12))}</span></span>)` : p.pinned ? ' (pinned)' : d.commit === 'pin' ? ' (pinned on Build or Run)' : k.includes('@') ? ' (follows the branch)' : ' (follows the clone)'}`}`).join(', ');
  let body = '';
  if (app.runTab === 'runs') body = runsTable(d);
  else if (app.runTab === 'builds') body = (multiB => `<table class="runs"><tr><th>${(n => n ? `<input type="checkbox" data-bsel-all ${d.builds.filter(b => bOn(b) && needsBuild(b)).every(b => runBuildSel.has(bselKey(b))) ? 'checked' : ''} title="tick all ${n} that are not built (or untick all)">` : '')(d.builds.filter(b => bOn(b) && needsBuild(b)).length)}</th>${multiB ? '<th>code</th>' : ''}<th>${onFilter(d.builds, 'builds')}</th><th>changes to the build</th><th>state</th><th class="num">runs</th><th></th></tr>${d.builds.filter(bOn).map(b => {
    const id = ((b.active || [])[0] || b.last || {}).id;  // (its log, scripts, diagnostics: in the Builds view)
    return `<tr><td>${b.state === 'error' ? '' : `<input type="checkbox" data-bsel="${esc(bselKey(b))}" aria-label="${esc(`build ${cT(b.code || d.code)}:${b.variant} on ${tT(b.target)}${b.params ? ', ' + b.params : ''}`)}" ${runBuildSel.has(bselKey(b)) ? 'checked' : ''} title="Build: only the builds ticked here${needsBuild(b) ? '' : ` (this one is ${esc(b.state)}: Build leaves it)`}">`}</td>${multiB ? `<td class="mono">${esc(cT(b.code || d.code))}</td>` : ''}<td>${esc(tT(b.target))}</td><td class="mono">${esc(b.params)}</td><td>${buildBadge(b.state, b.code || d.code, b.target, b.variant, b.reasons)} ${buildInfo(b)}</td><td class="num">${b.runs}</td>
      <td>${id ? `<a href="#/build/${id}" title="Build ${id} in the Builds view: its log, scripts and diagnostics">build ${id} →</a>` : ''}</td></tr>`;
  }).join('') || `<tr><td colspan="${multiB ? 7 : 6}" class="meta">none</td></tr>`}</table>`)((d.codes || []).length > 1);
  else if (app.runTab === 'verify') body = verifyHtml(d);
  else if (app.runTab === 'results') body = resultsTable(d);
  else if (app.runTab === 'process') body = postHtml();
  else if (app.runTab === 'plot') body = plotTabHtml();
  else body = null;
  return `<div class="detail">
    <div class="row"><h3>${ico('study')}${esc(d.title)}</h3>${d.title !== d.name ? `<span class="meta mono" title="its id: the directory, its runs, its paths on the machines, the CLI">${esc(d.name)}</span>` : ''}${done ? DONE_CHIP : ''}${countChips(d.counts, {done})}${workingHtml()}
      <span style="margin-left:auto" class="row">
        ${targetsOf.length > 1 ? `<span class="onscope">${onSelect(targetsOf, scopeInTable(d))}</span>` : ''}
        ${toBuild || runBusy.has('build') ? btn('build', `Build${toBuild ? ` ${toBuild}` : ''}`, chosenB.length ? `Build the ${chosenB.length} chosen in the tab Builds (those not up to date), without running them` : `Build what the runs need${sel} (not up to date), without running them: check the builds (tab Builds), then Run, which uses them; to build only some, tick them in the tab Builds`, false) : buildMark(rel, chosenB.length ? chosenB : buildsOf(d, runIn), building, chosenB.length)}
        ${btn('try', 'Try…', 'One run of each of the points on the machines you choose, to check that the study runs and its values come back (asked each time)', !(d.points || []).length)}
        ${btn('run', `Run${nNew ? ` ${nNew}` : ''}…`, `Choose what runs${nNew ? ` (${nNew} the points are short of)` : ''}: the points and machines, each with how many runs it has, and how many go in: up to the study's ${d.repeats - (d.warmup || 0)} run${d.repeats - (d.warmup || 0) > 1 ? 's' : ''} of each (runs that count: under way, or completed and not outdated; failed ones and warm-up ones not), or more of each, warm-up runs first. The runs there are stay: a new one is the next repeat of its point` + (toBuild ? ' (what they need is built first: Build alone only builds)' : ''), !d.runs.length, true)}
        ${btn('cancel', 'Cancel', 'Cancel the runs under way' + sel + ' (scancel; the shell launcher: skips them)', !underWay)}
        ${btn('delruns', 'Delete…', `Delete runs${sel || ' of the study'}: choose them (the outdated ones, those that failed, older than some days …), with what each takes here and on the machine (asks first)`, !deletable(d).some(r => !UNDER_WAY.includes(r.run.state)), false, true)}
        ${btn('poll', '⟳', 'Ask the machines now how the jobs are', false)}</span></div>
    ${machinesHtml(d)}
    ${d.description ? `<div class="sdesc">${mdBlock(d.description)}</div>` : ''}
    <div class="meta">${(d.codes || [d.code]).length > 1 ? `codes ${esc(d.codes.map(cT).join(', '))} (${(d.run_groups || []).length ? runGroupsText(d) : 'a run of each'}) · targets ${esc([...new Set(Object.values(d.targets_of).flatMap(o => Object.values(o).flat()))].map(tT).join(', '))}` : `${esc(cT(d.code))} · targets ${esc(Object.entries(d.targets).map(([v, ts]) => (Object.keys(d.targets).length > 1 || v !== 'default' ? v + ': ' : '') + ts.map(tT).join(', ')).join(' · '))}${(d.run_groups || []).length ? ' (' + runGroupsText(d) + ')' : ''}`} · ${runsN(studyRuns(d))} (${d.repeats} repeat${d.repeats > 1 ? 's' : ''}${d.warmup ? `, the first ${d.warmup > 1 ? d.warmup + ' ' : ''}warm-up` : ''}) in ${d.arrays} job array${d.arrays !== 1 ? 's' : ''}${d.launcher ? ' · launcher ' + esc(d.launcher) : ''}</div>
    <div class="meta">commit: ${pins || esc(d.commit)}${hoursHtml(d)}</div>
    <div class="meta pathline">${pathCopy(d.dir, 'the study\'s directory', 60)} → ${d.results === d.dir + '/results' ? `<span class="mono" title="the results directory: ${esc(d.results)}">results/</span>` : 'results ' + pathCopy(d.results, 'the results directory', 60)}</div>
    ${d.problems.length ? `<div class="banner err" style="margin-top:8px">${itemsHtml(d.problems, errHtml)}</div>` : ''}
    ${(d.warnings || []).length ? `<div class="banner warn" style="margin-top:8px">${itemsHtml(d.warnings, errHtml)}</div>` : ''}
    <div class="tabbar">${tabsHtml([['runs', 'Runs'], ['builds', `Builds (${d.builds.length})`], ['verify', verifyTabLabel()], ['process', 'Post-process'], ['plot', 'Plot'], ['results', 'Results'], ['settings', 'Settings']], app.runTab, 'rtab', {label: 'The study'})}
      ${runPoints.size ? (m => `<span class="meta" style="margin-left:auto">${runPoints.size} point${runPoints.size > 1 ? 's' : ''} chosen (${m} run${m !== 1 ? 's' : ''}): the buttons act on them · <a href="#" data-run="clearpts">clear</a></span>`)(studyRuns(d, runIn)) : ''}
      ${chosenB.length ? `<span class="meta" style="${runPoints.size ? '' : 'margin-left:auto'}">${chosenB.length} build${chosenB.length > 1 ? 's' : ''} chosen: Build builds ${chosenB.length > 1 ? 'them' : 'it'} · <a href="#" data-run="clearbuilds">clear</a></span>` : ''}</div>
    ${DATA_TABS.includes(app.runTab) ? `<div class="batchbar" id="databar">${dataBarHtml(d)}</div>` : ''}${body === null ? formHtml(false) : app.runTab === 'process' ? `<div id="pp">${body}</div>` : app.runTab === 'plot' ? `<div id="pl">${body}</div>` : `${app.runTab === 'runs' ? batchBarHtml(d) : ''}<div class="wrap" style="max-height:60vh;overflow:auto">${body}</div>`}
    ${app.runPick && app.runTab === 'runs' ? runLogHtml(d) : ''}</div>`;  // (the run opened: of the Runs tab, there again on going back)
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

  setInterval(() => document.querySelectorAll('[data-since]').forEach(e => { e.textContent = `${fmtSecs(Date.now() / 1000 - +e.dataset.since)} · ${e.dataset.post}`; }), 1000);
}

// a run's state: 'new' (not run yet) a hollow 'to run' (a cancelled one keeps its filled grey)
export const runBadge = s => `<span class="badge ${cls(s)}${s === 'new' ? ' hollow' : ''}">${esc(runStateLabel(s))}</span>`;
// the node-hours in the study's header: of what is to run, and used; '' while there are none
function hoursHtml(d) {
  const {toRun, used} = nodeHours(d);
  const of = (what, by, pre) => Object.keys(by).length ? `${what} ${Object.entries(by).map(([m, h]) => `${esc(fmtH(h, pre))} on ${esc(mT(m))}`).join(', ')}` : '';
  const parts = [of('to run', toRun, '~'), of('used', used)].filter(Boolean);
  return parts.length ? ` · <span title="to run: the estimate (time limit × nodes) of the runs Run would submit; used: by the runs there are (elapsed × nodes)">node-hours: ${parts.join(' · ')}</span>` : '';
}
// the tabs Runs and Builds: their machine select is the study's "on" (what the actions act on: they show that)
export function onFilter(items, what) {
  const counts = {};
  for (const x of items) counts[x.target] = (counts[x.target] || 0) + 1;
  if (app.runOn && !counts[app.runOn]) counts[app.runOn] = 0;  // (the machine chosen has none of those shown: still the one chosen)
  return targetFilter(`data-onfilter title="show the ${what} of one machine only; Build, Cancel and Delete… then act on it only (said beside them)"`, counts, app.runOn, 'machine');
}
// The study's "on" beside the buttons: a select; where the tab's table has it (inTable), the machine chosen only, in
// the select's place, which stays (held, not seen: the buttons and the tabs would move from tab to tab)
const onSelect = (targets, inTable) => `<label class="meta${inTable ? ' held' : ''}" ${inTable ? 'aria-hidden="true"' : 'title="What Build, Cancel and Delete… act on: every machine, or one (Run… and Try… ask which)"'}>on <select ${inTable ? 'disabled' : 'id="run-on"'} style="width:auto">${
  [['', `all ${targets.length} machines`], ...targets.map(t => [t, tT(t)])].map(([v, l]) => `<option value="${esc(v)}" ${v === app.runOn ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></label>`
  + (inTable && app.runOn ? `<span class="onchip">on <b>${esc(tT(app.runOn))}</b> only ${closeBtn('data-run="clearon"', 'Every machine again')}</span>` : '');
// (whether the tab's table has that select: none in the study's header then)
const scopeInTable = d => (ts => ts.size > 0 && (app.runOn ? ts.add(app.runOn) : ts).size > 1)(new Set((app.runTab === 'runs' ? ofBatch(d, batchShown(d)).runs : app.runTab === 'builds' ? d.builds : []).map(x => x.target)));
// a target column's header: a select of the targets (with how many runs each), showing only the runs of one
export function targetFilter(attr, counts, cur, label) {
  const ts = Object.keys(counts), all = ts.reduce((a, t) => a + counts[t], 0);
  if (ts.length < 2) return label;
  return `<select ${attr} class="tfilter" aria-label="${esc(label)}"${attr.includes('title=') ? '' : ` title="show the runs of one ${esc(label)} only"`}>
    <option value="">${esc(label)}: all (${all})</option>${ts.map(t => `<option value="${esc(t)}" ${t === cur ? 'selected' : ''}>${esc(tT(t))} (${counts[t]})</option>`).join('')}</select>`;
}
// the results: the ended runs with their metrics (what the results table holds): completed, and those that did not
// complete with what they have (their state beside the repeat); a value missing: -. The current ones of the study's plan, as
// results.csv has them; of other data chosen (runs/data.js): as the server gives them, each with its Try or Run and version
function resultsTable(d) {
  const cur = isCurrent(), R = app.runRes;
  if (!cur && (!R || R.name !== d.name || !(R.out || R.failed))) return loadingHtml();
  if (!cur && R.failed) return failedHtml(R.failed, 'results');
  const ended = cur ? [...d.runs, ...(d.gone || [])].flatMap(pointsOf).filter(r => r.run && RUN_ENDED.includes(r.run.state)) : resultRows(d, R.out.rows), warmup = hasWarm(d);
  const nOld = cur ? oldRunCount(ended, oldWhy) : 0;  // (runs not as they would run now, each once)
  const all = cur ? ended.filter(r => !oldWhy(r).length) : ended;
  const inRes = all.filter(r => r.in !== false && repsOk(r, warmup)), out = all.filter(r => r.in === false).length;
  const nWarm = warmup && !repsOk({warm: true}, warmup) ? new Set(all.filter(r => r.in !== false && isWarm(r)).map(r => r.run.id)).size : 0;
  const counts = {};
  for (const r of inRes) counts[r.target] = (counts[r.target] || 0) + 1;
  const on = counts[app.runResTarget] ? app.runResTarget : '', done = on ? inRes.filter(r => r.target === on) : inRes;
  const dl = (cur ? d.downloads || [] : ended.length ? R.out.downloads : []).map(n => `<a href="/api/study/${encodeURIComponent(d.name)}/download/${n}${cur ? '' : `?data=${encodeURIComponent(R.data)}`}" download><button class="small" tabindex="-1" title="${n === 'results.zip' ? 'The tables, with the files kept whole (files/)' : n}${cur ? '' : ', of the runs chosen'}">Download ${n}</button></a>`).join(' ');
  const head = `<div class="row" style="margin:8px 0">${dl || (cur ? '<span class="meta">no results.csv yet</span>' : '')}${warmup ? `<span style="margin-left:auto" class="row">${repsHtml(warmup)}</span>` : ''}${nWarm ? `<span class="meta">${nWarm} warm-up run${nWarm > 1 ? 's' : ''} not shown</span>` : ''}${out ? `<span class="meta">${out} completed run${out > 1 ? 's' : ''} left out (Post-process → Runs)</span>` : ''}</div>`;
  if (!done.length) return head + `<p class="meta" style="padding:8px">${all.length ? (all.some(r => r.in !== false) ? `None ${repsText().replace(/^without/, 'with')}: see the boxes above.` : 'Every completed run is left out (Post-process → Runs).') : !cur ? 'No run that ended is one of these (Data above).' : nOld ? `No current completed runs: ${leftOutText(nOld)}.` : 'No completed runs yet.'}</p>`;
  const names = Object.keys(d.axes).length ? Object.keys(d.axes) : Object.keys(done[0].values);
  // (of other runs than Current also what else they have: not the paths of the outputs kept, those are in results.csv)
  const path = v => [v].flat().every(x => typeof x === 'string' && x.startsWith('files/'));
  const metrics = [...new Set([...d.metrics, ...inRes.flatMap(r => Object.entries(r.run.metrics || {}).filter(([, v]) => cur || !path(v)).map(([m]) => m))])];
  return head + `<table class="runs"><tr><th>${targetFilter('data-resfilter', counts, on, 'target')}</th>${names.map(n => `<th>${esc(n)}</th>`).join('')}<th>rep</th>${cur ? '' : '<th>of</th><th>version</th>'}<th class="num">elapsed</th><th class="num">node-h</th>${metrics.map(m => `<th class="num" title="${esc(m)}">${esc(colName(m))}${unitOf(m) ? `<br><span class="meta">${esc(unitOf(m))}</span>` : ''}</th>`).join('')}</tr>
    ${done.map(r => `<tr><td>${esc(tT(r.target))}</td>${names.map(n => `<td class="mono">${esc(r.values[n] === undefined ? '' : valText(shownVal(n, r.values[n])))}</td>`).join('')}<td data-sort="${r.rep ?? ''}" style="white-space:nowrap">${repText(r)}${warmBadge(r)}${nowBadges(r)}${r.run.state !== 'completed' ? ' ' + runBadge(r.run.state) : ''}</td>
      ${cur ? '' : `<td data-sort="${r.run.batch ?? ''}" style="white-space:nowrap">${batchLink(d, batchOf(d, r.run))}</td><td data-sort="${r.version ?? ''}">${r.version ? `v${r.version}${(n => n ? ` <span class="meta">“${esc(n)}”</span>` : '')(((d.versions || {}).names || {})[r.version])}` : ''}</td>`}<td class="num">${fmtSecs(r.run.elapsed) || '-'}</td><td class="num">${r.run.node_hours == null ? '-' : fmtH(r.run.node_hours)}</td>${metrics.map(m => `${(v => v === undefined || v === null || v === '' ? `<td class="num meta" title="${esc(missingWhy(r, m))}">-</td>` : `<td class="num mono">${esc(v)}</td>`)(r.run.metrics[m])}`).join('')}</tr>`).join('')}</table>
    <p class="meta" style="padding:6px 8px">${cur ? `The results are in ${esc(d.results)}/: <code>results.csv</code> (rewritten as runs finish) and <code>files/</code> (the files kept whole).` : `Of the runs chosen (Data above): worked out when asked for, nothing is written; <code>results.csv</code> in ${esc(d.results)}/ has the current ones.`}</p>`;
}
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
  if (miss.length) line.push(`<span class="badge s-stale">${miss.length} file${miss.length > 1 ? 's' : ''} missing</span> the study copies back, not here: ${esc(miss.join('; '))}`);
  if ((x.stay || []).length) line.push(`files of it are still where they were before, not moved to its directory (shipyard's log says why): ${x.stay.map(p => pathCopy(p, 'where files of this run still are', 70)).join(', ')}`);
  if (notCounted(r)) line.push(`<span class="badge gone">does not count</span> ${esc(noCountWhy(r))}`);
  return line.map(l => `<div class="meta runnow">${l}</div>`).join('');
}
// a run of several points whose places among the runs that count differ: each
function placesLine(r) {
  const of = p => p.rep != null ? `r${p.rep}${p.warm ? ' (warm-up)' : ''}` : 'not counted', ps = r.run.points || [];
  return new Set(ps.map(of)).size > 1 ? `<div class="meta">which of its point's runs it is: ${ps.map(p => `<span class="mono">${esc(p.slug)}</span> ${of(p)}`).join(', ')}</div>` : '';
}
// when what happened to it, in one line
const historyLine = x => (h => h.length ? `<div class="meta runhist">${h.join(' · ')}</div>` : '')(
  [...[['queued', x.queued], ['submitted', x.submitted], ['started', x.started], ['ended', x.finished], ['copied back', x.copied_at]].filter(([, t]) => t).map(([k, t]) => `${k} ${fmtWhen(t)}`), esc(fetchedText(x)), x.accepted ? `accepted as current ${fmtWhen(x.accepted.at)}` : ''].filter(Boolean));
// Don't count, or Count again: the run by itself (one of a Try or Run that does not count: there)
function countBtn(r) {
  const off = r.run.off && !asideOf(r), why = asideOf(r) ? `It does not count: ${asideOf(r)} (tick “counts” of it, above the table)`
    : off ? 'Count it again: a repeat of its point when it is current, in the results' : 'It stays, but is no repeat of its point and not in the results: Run… then runs what is missing';
  return `<button class="small" data-run="count1" ${asideOf(r) ? 'disabled' : ''} title="${esc(why)}">${off ? 'Count' : 'Don\'t count'}</button>`;
}
function runLogHtml(d) {
  const r = runById(d, app.runPick);
  if (!r) return '';
  const x = r.run, L = app.runLog || {}, never = neverRan(x), b = batchOf(d, x);  // (never: its build failed: no output, files or directory to show)
  return `<div id="run-detail" style="margin-top:12px"><div class="row"><b id="run-head" tabindex="-1">${esc(tT(r.target))} · ${esc(r.slug)} · ${repSay(r)}</b>${warmBadge(r)}${runBadge(x.state)}${copyingBack(x) ? ` <span class="badge ${cls('running')} pulse" title="it ended: its files are being copied back (its values are taken then)">copying back</span>` : ''}${fetching(x) ? ` <span class="badge ${cls('running')} pulse" title="its missing files are being copied from the machine (its values are taken then)">fetching</span>` : ''}
      <span class="meta">run ${x.id}${x.attempt > 1 ? ` (attempt ${x.attempt})` : ''}${b ? ` · ${batchLink(d, b)}` : ''}${x.job ? ` · job ${esc(x.job)}` : ''}${x.nodelist ? ` · ${esc(x.nodelist)}` : ''}${x.nnodes ? ` · ${x.nnodes} node${x.nnodes > 1 ? 's' : ''}` : ''}${x.exit_code != null ? ` · exit ${esc(String(x.exit_code).split(":")[0])}` : ''}${x.elapsed ? ` · ${fmtSecs(x.elapsed)}` : ''}${x.settings && d.versions && d.versions.ids[x.settings] ? ` · ${versionRef({kind: 'studies', key: d.name, shown: d.name, n: d.versions.ids[x.settings], now: d.versions.now, name: (d.versions.names || {})[d.versions.ids[x.settings]]}, 'study')}` : ''}${x.error && !RUN_FAILED.includes(x.state) ? ' · ' + esc(x.error) : ''}${(([t, tip]) => t ? ` · <span title="${esc(tip)}">${t}</span>` : '')(runWhen(x))}</span>
      <span style="margin-left:auto" class="row">${(busy => `${r.gone ? `<button class="small" data-run="cancel1" ${UNDER_WAY.includes(x.state) ? '' : 'disabled'} title="${UNDER_WAY.includes(x.state) ? 'Cancel this run' : 'It is not under way'}">Cancel</button>` : `<button class="small" data-run="cancel1" ${UNDER_WAY.includes(x.state) ? '' : 'disabled'} title="${UNDER_WAY.includes(x.state) ? 'Cancel this run (scancel; the shell launcher: skips it)' : 'It is not under way'}">Cancel</button>
        <button class="small" data-run="again1" ${busy || r.problem ? 'disabled' : ''} title="${busy ? (copyingBack(x) ? 'Its files are being copied back: a moment' : 'It is under way: Cancel it first') : r.problem ? `It cannot run: ${esc(msgT(r.problem))}` : 'One new run of its point (of its points the study has), with the study as it is now; this one stays as it ran'}">${b && b.kind === 'try' ? 'Try' : 'Run'} again</button>`}
        ${fetchBtn1(x)}${acceptBtn1(r)}${countBtn(r)}
        <button class="small danger" data-run="reset1" ${busy ? 'disabled' : ''} title="${busy ? (copyingBack(x) ? 'Its files are being copied back: a moment' : 'It is under way: Cancel it first') : 'Delete this run: its files copied back, its row in the results and its state go, and its directory on the machine if ticked (asks first); the other runs of its point stay'}">Delete…</button>`)(UNDER_WAY.includes(x.state) || copyingBack(x))}
        ${closeBtn('data-run="closelog"', 'Close the run', 'small', 'Close (Esc)')}</span></div>
    ${historyLine(x)}${givenLine(r)}${nowLine(r)}${placesLine(r)}${runValsHtml(x)}
    ${copyingBack(x) ? `<div class="banner info" style="margin:6px 0">It ended ${agoT(x.finished || x.copying)}: its files are being copied back (since ${fmtSecs(Date.now() / 1000 - x.copying)}), its values taken then. Until they are here: as they are on the machine.</div>` : ''}
    ${r.gone ? `<div class="banner warn" style="margin:4px 0">No longer in the study: ${esc(r.gone)}. It stays as it ran (its output, its files) until Delete; it cannot be run again as it is${x.lacks ? ', unless it is given what it had (above)' : ''}.</div>` : ''}
    ${x.state === 'waiting' ? `<div class="banner warn waits" style="margin:6px 0">${waitsHtml(x.waits, true, x.after)}${x.reason && !x.reason.startsWith('for the warm-up run') ? ` <span class="meta">(${esc(x.reason)})</span>` : ''}</div>` : ''}
    ${x.state === 'submitting' ? `<div class="banner info pulse" style="margin:6px 0">Submitting: <span${submitTick(x)}>${esc(submitStep(x))}</span></div>` : ''}
    ${x.run_dir ? `<div class="meta pathline">${pathCopy(x.run_dir, 'the run\'s directory on the machine', 70)}${r.instance ? ` <span class="mono" title="the build it ran with: ${esc(instT(r.instance))}">${esc(instT(r.instance))}</span>` : ''}</div>` : ''}
    ${never ? '' : runSourceHtml(r, L.source, L)}
    ${RUN_FAILED.includes(x.state) && x.error ? `<div class="banner err" style="margin-top:6px">${buildLinks(esc(buildMsgT(msgT(x.error)))).replace(/\(in ([^()]+)\)$/, (a, f) => `(in <a href="#" data-logtab="${f}">${f}</a>)`)}</div>` : ''}
    ${!never && RUN_FAILED.includes(x.state) && (x.problems || []).length ? `<div class="meta">values not taken (it failed): ${esc(x.problems.join('; '))}</div>` : ''}
    ${never ? '<p class="meta">It never ran: nothing on the machine.</p>' : L.error ? `<div class="banner err">${esc(L.error)}</div>` : app.runLog ? runLogFilesHtml(x, L) : '<p class="meta pulse">loading…</p>'}</div>`;
}
// what to source on the machine for a run's environment as its job had it (in a shell of one's own: a login node or
// an allocation); a uenv it ran in: started first
function runSourceHtml(r, src, L) {
  if (!src || !src.lines) return '';
  const text = src.lines.join('\n'), m = esc(mT(String(r.target || '').split(/[%@]/)[0]));
  return `<div class="runsrc" style="margin-top:6px"><div class="meta">Its environment, as its job had it before the launch: source it on ${m} (a login node, or your own allocation; it runs nothing)</div>
    ${src.uenv ? `<div class="row" style="margin:3px 0"><span class="meta">1. it ran in a uenv: start it first</span> <code>${esc(src.uenv)}</code> <button class="small" data-copy="${esc(src.uenv)}" title="Copy: run it first (it opens a shell in the uenv)">Copy</button></div>` : ''}
    <div class="row" style="margin:3px 0;align-items:flex-start">${src.uenv ? '<span class="meta">2.</span> ' : ''}<pre class="log" data-lang="sh" data-bare style="margin:0;padding:4px 8px;flex:1;white-space:pre-wrap;word-break:break-all">${esc(text)}</pre><button class="small" data-copy="${esc(text)}" title="Copy, to paste into your shell on ${m}">Copy</button></div>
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
export async function brList() {
  const B = brState(), q = B.q.trim();
  B.busy = true;
  try {
    const d = await api(`/api/run/${B.run}/ls?${new URLSearchParams({dir: B.dir, ...(B.where ? {where: B.where} : {}), ...(B.deep && q ? {q, deep: '1'} : {})})}`);
    if (app.runBr === B) Object.assign(B, {data: d, where: d.where, dir: d.dir, err: null});
  } catch (e) { if (app.runBr === B) B.err = e.message; }
  finally { B.busy = false; }
}
export async function brLoadFile(k, opts = {}) {
  const B = brState(), o = brOf(k), f = B.files[k] = Object.assign(B.files[k] || {bytes: 20000, start: false}, opts);
  f.busy = true;
  try { const x = await api(`/api/run/${B.run}/file?${new URLSearchParams({where: o.where, path: o.path, bytes: f.bytes, ...(f.start ? {from: 'start'} : {})})}`); Object.assign(f, {text: undefined, binary: false, kind: ''}, x, {err: null}); }
  catch (e) { f.err = e.message; }
  finally { f.busy = false; }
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
  if (!d) return `<div class="brpanel">${B.err ? `<div class="banner err" style="margin:0">${esc(B.err)}</div>` : '<p class="meta pulse" style="margin:0">listing…</p>'}</div>`;
  const parts = d.dir ? d.dir.split('/') : [], top = d.root.split('/').filter(Boolean).pop() || d.root;
  const path = [`<a${asBtn()} data-brdir="" title="${esc(d.root)}">${esc(top)}</a>`, ...parts.map((p, i) => `<a${asBtn()} data-brdir="${esc(parts.slice(0, i + 1).join('/'))}">${esc(p)}</a>`)].join(' / ') + ' /';
  return `<div class="brpanel"><div class="brbar">${d.wheres.length > 1 ? d.wheres.map(w => `<button class="small${w === d.where ? ' on' : ''}" data-brwhere="${w}" title="${esc(BR_WHY[w])}">${BR_WHERE[w]}</button>`).join('') : `<span class="meta" title="${esc(BR_WHY[d.where])}">${BR_WHERE[d.where]}:</span>`}
      <span class="brpath">${path}</span>${B.busy ? ' <span class="meta pulse">…</span>' : ''}
      <span style="margin-left:auto" class="row"><input type="text" id="br-q" value="${esc(B.q)}" placeholder="filter names" spellcheck="false" style="width:180px" title="the names of this directory that have this in them (below too: of all below it)">
      <label class="meta" title="search the directories below too (the first ${500} names found)"><input type="checkbox" id="br-deep" ${B.deep ? 'checked' : ''}> below too</label>
      <button class="small" data-brref title="List it anew" aria-label="List it anew">⟳</button></span></div>
    <div class="brfull">${pathCopy(d.root.replace(/\/+$/, '') + (d.dir ? '/' + d.dir : ''), `the directory (${BR_WHERE[d.where]}${d.where === 'local' ? ', on this computer' : ''})`)}</div>
    ${B.err ? `<div class="banner err" style="margin:4px 0">${esc(B.err)}</div>` : ''}<div class="brlist" id="br-list" data-keep="br:${B.run}:${esc(d.where)}:${esc(d.dir)}">${brListHtml()}</div></div>`;  // (where it was scrolled to: kept as it is listed anew)
}
export function brListHtml() {
  const B = app.runBr, d = B && B.data;
  if (!d) return '';
  const q = B.q.trim(), deep = B.deep && q;
  if (deep && d.q !== q) return '<p class="meta pulse" style="margin:4px">searching…</p>';
  if (!deep && d.q) return '<p class="meta pulse" style="margin:4px">listing…</p>';
  const es = deep ? d.entries : d.entries.filter(e => !q || e.name.toLowerCase().includes(q.toLowerCase()));
  if (!es.length) return `<p class="meta" style="margin:4px">${q ? `No name ${deep ? 'below it ' : ''}has “${esc(q)}” in it.` : '(empty)'}</p>`;
  const open = brOf(app.runLogTab), at = p => (d.dir ? d.dir + '/' : '') + p;
  // (sortable by its headers, as the other tables: by size the files by theirs, the directories together by their entries (a text: after the files, the other way before), when changed by the time)
  return `<table id="br-table"><tr><th>name</th><th class="num">size</th><th>changed</th><th></th></tr>${es.map(e => { const p = at(e.name);
    return e.dir ? `<tr${ROW_TAB} data-brdir="${esc(p)}" title="${esc(p)}/"><td class="mono" data-sort="${esc(e.name)}">▸ ${esc(e.name)}/</td><td class="num meta" data-sort="${e.n == null ? '' : `${e.n} entries`}">${e.n == null ? '' : `${e.n} entr${e.n === 1 ? 'y' : 'ies'}`}</td><td class="meta" data-sort="${e.mtime ?? ''}">${esc(fmtWhen(e.mtime))}</td><td>${brTags(d.where, e)}</td></tr>`
      : `<tr${ROW_TAB} data-bropen="${esc(p)}" class="${open && open.where === d.where && open.path === p ? 'on' : ''}" title="${esc(p)}: open it"><td class="mono" data-sort="${esc(e.name)}">${esc(e.name)}</td><td class="num meta" data-sort="${e.size ?? ''}">${e.size == null ? '' : fmtSize(e.size)}</td><td class="meta" data-sort="${e.mtime ?? ''}">${esc(fmtWhen(e.mtime))}</td><td>${brTags(d.where, e)}${e.local === false ? ' <span class="meta" title="not copied back: only in its directory on the machine">machine only</span>' : ''}</td></tr>`; }).join('')}</table>${d.cut ? `<p class="meta" style="margin:4px">${deep ? `the first ${es.length} found` : `the first ${es.length} entries`}: ${deep ? 'more have it in their name' : 'there are more (filter, or search below)'}</p>` : ''}`;
}
// its marks, as the tabs have them: shared (a file of the shared directory), output (an output file of the study)
const brTags = (where, e) => (where === 'shared' ? `<span class="shared" title="${esc(BR_WHY.shared)}">shared</span>` : '')
  + (e && e.output ? `<span class="shared outtag" title="${esc(`the output file ${e.output} of the study (Settings → Output: ${e.output_path})`)}">output</span>` : '')
  + (e && e.here ? `<span class="shared heretag" title="${e.here === 'made' ? (e.dir ? 'nothing in it was copied back by shipyard: made here, after the run (by a script of yours …)' : 'not copied back by shipyard: made here, after the run (by a script of yours …); not on the machine') : 'copied back by shipyard, changed here since'}">${e.here === 'made' ? 'made here' : 'changed here'}</span>` : '');
function brFileHtml(k) {
  const B = app.runBr, o = brOf(k), f = B && B.files[k];
  if (!f || (f.busy && f.text === undefined && !f.binary)) return '<p class="meta pulse">loading…</p>';
  if (f.err) return `<div class="banner err">${esc(f.err)}</div>`;
  const dl = o.where === 'local' ? `<a href="/api/run/${B.run}/download?${new URLSearchParams({path: o.path})}" download><button class="small" tabindex="-1">Download</button></a>` : '';
  const shown = f.text === undefined ? 0 : new Blob([f.text]).size;
  const head = `<div class="row meta" style="margin-bottom:4px"><code>${esc(o.path)}</code> · ${BR_WHERE[o.where]} · ${fmtSize(f.size)}${f.cut ? ` · ${f.start ? 'its start' : 'its end'} shown (${fmtSize(Math.min(shown, f.size))})` : ''}
    ${f.cut ? `<button class="small" data-brfrom="${f.start ? 'end' : 'start'}">${f.start ? 'the end' : 'the start'}</button>${f.bytes < 4000000 ? `<button class="small" data-brmore title="4 times as much">more</button>` : ''}` : ''}${f.busy ? ' <span class="pulse">…</span>' : ''}${dl}</div>`;
  if (f.binary) return head + `<p class="meta">Not text${f.kind ? `: ${esc(f.kind)}` : ''}.${o.where === 'local' ? '' : ' Download: only the files copied back.'}</p>`;
  const caps = o.where === 'shared' ? [] : capsOf(app.runLog, o.path), at = `style="max-height:50vh" data-keep="log:${B.run}:${esc(k)}"`;
  if (caps.length) return head + (f.text ? captureView(f.text, caps, at) : captureHead(caps) + '<p class="meta">(empty)</p>');
  return head + (f.text ? logView(f.text, at) : '<p class="meta">(empty)</p>');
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
        return tabA(k, o.path, `${o.path}: ${BR_WHY[o.where]}${reasonIn(k) ? ': where the reason it failed is' : ''}`, (o.where === 'machine' ? `<span class="shared" title="${esc(BR_WHY.machine)}">machine</span>` : '') + brTags(o.where, B.files[k])); }),
      tabA(FILES_TAB, `Files${nAll ? ` (${nAll})` : ''}`, `Browse the run's files${own ? ` (${nAll}: ${nAll - own} it wrote, ${own} shipyard's: stdout, stderr, job.sh, shipyard.*)` : ''}: copied back, in its directory on the machine, its shared directory; a file opened is a tab of its own`)], tab, 'logtab',
      {label: 'The output of the run', extra: k => opened.includes(k) ? closeBtn(`data-brclose="${esc(k)}"`, `Close ${brOf(k).path}`, 'brx', 'Close this tab') : ''})}
    ${!files.length && RUN_FAILED.concat(['completed']).includes(x.state) && !copyingBack(x) ? `<p class="meta">No other files${x.state === 'completed' || RUN_FAILED.includes(x.state) ? ' copied back: the study\'s collect names the files to copy back; the others stay in its directory on the machine' : ''}.</p>` : ''}
    ${tab === FILES_TAB ? brPanelHtml(x) : brOf(tab) ? brFileHtml(tab) : stdView(tab, L) || (text == null ? '<p class="meta pulse">loading…</p>' : text ? (L.cut && L.file === tab ? '<p class="meta">its end only</p>' : '') + logView(text, `style="max-height:50vh" data-keep="log:${x.id}:${esc(tab)}"`) : '<p class="meta">(empty)</p>')}`;
}
