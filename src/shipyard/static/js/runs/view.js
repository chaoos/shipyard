// The Runs view: the list of studies, a study's tabs and tables, a run's output and the browser of its files
import {app} from '../app.js';
import {progText} from '../builds/detail.js';
import {formCheck, tomlCheckPaint} from '../form/check.js';
import {studyEditorHtml} from '../form/editor.js';
import {errHtml} from '../form/fields.js';
import {buildInfo, buildKey} from '../form/jobs.js';
import {markFields} from '../form/marks.js';
import {startNewStudy} from '../form/model.js';
import {runPrevBusy, schedulePreview, showFormTab} from '../form/preview.js';
import {formDirty, updateFormHead} from '../form/read.js';
import {buildBadge, deletedHtml, oldBadge, oldHtml, versionRef} from '../history.js';
import {capsOf, captureHead, captureView, logFollow, logView} from '../lib/log.js';
import {buildT, cT, instT, mT, nameHtml, shownVal, tT} from '../lib/names.js';
import {failedHtml, isFailed, loadingHtml, placeholder} from '../lib/load.js';
import {findByKey, focusKey, paint, paintAround} from '../lib/paint.js';
import {headWatcher, listReveal, reveal} from '../lib/reveal.js';
import {formatRoute} from '../lib/route.js';
import {$, ago, agoT, api, closeBtn, cls, esc, fmtH, fmtSecs, fmtSize, fmtWhen, ico, itemsHtml, mdBlock, pathCopy, sumOf, valText} from '../lib/util.js';
import {codeEnhance} from '../lib/widgets.js';
import {canLeave, go, runsNew, view} from '../nav.js';
import {unitOf} from '../plot/svg.js';
import {plotTabHtml} from '../plot/tab.js';
import {DONE_CHIP, countChips} from './chips.js';
import {movable, valuesText} from './dialogs.js';
import {RUN_FAILED, buildLinks, neverRan, oldRunCount, oldWhy, outdatedOf, runStateLabel, studyMatch} from './facts.js';
import {postHtml} from './post.js';
import {RUN_ENDED, UNDER_WAY, WARM_TIP, bOn, bselKey, hasWarm, isWarm, keptHtml, manyReps, needsBuild, repsHtml, repsOk, repsText, runBuildSel, runBusy, runGroupsText, runIn, runList, runMeta, runPoints, runToml, trialOn, trialStatesHtml, warmBadge} from './study.js';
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
  const ph = placeholder(runList, {isEmpty: l => !l.length, empty: prereqNow() ? 'No studies yet.' : 'No studies yet: <b>+ New</b>.', retry: 'studies'});  // (loading, failed, none; none and nothing to make one of: the panel says what first)
  const rn = $('#run-list [data-rnew]');
  if (rn) rn.title = Array.isArray(runList) && !Object.keys(runMeta.codes || {}).length ? 'A study runs a code shipyard builds: add a machine and a code first (Configuration)' : 'Create a study: a directory with a study.toml';
  const q = app.runQ, shown = ph ? [] : runList.filter(st => st.name === app.runSel || studyMatch(st, q, {cT, tT}));  // (the open one stays listed)
  const none = q.trim() && !shown.some(st => st.name !== app.runSel) ? `<p class="meta" style="padding:0 8px">No study matches “${esc(q)}”</p>` : '';
  paint($('#run-items'), `${ph ?? shown.map(runItemHtml).join('') + none}${deletedHtml((runMeta.deleted || []).filter(x => studyMatch(x, q)), {kind: false})}`,
    {poll, again: () => renderRunList()});
  // (the study chosen, in the list's sight: once it is listed and shown; one not in the list asked for before, e.g.
  // made or restored since: when a later one lists it)
  const list = $('#run-list');
  if (app.runListReveal && list.querySelector('a.item.on') && list.offsetParent) {
    app.runListReveal = false;
    listReveal(list, {top: (list.querySelector('.lhead') || {}).offsetHeight || 0});
  }
}
// A study in the list: its title (its name too, when another), then its counts (its codes and machines while it has
// only runs to run); the rest in its title: its codes and machines in full, what is new since it was looked at, its directory
function runItemHtml(st) {
  const codes = (st.codes || [st.code]).filter(Boolean).map(cT), targets = (st.targets || []).map(tT), nw = runsNew(st.name);
  const machines = new Set((st.targets || []).map(t => t.split('%')[0])).size;
  const ran = Object.keys(st.counts || {}).some(k => k !== 'new');  // (not only runs to run)
  const newText = sumOf(nw) ? `new: ${Object.entries(nw).map(([k, n]) => `${n} ${k}`).join(', ')} since you last looked` : '';
  const tip = [st.title || st.name, st.title && st.title !== st.name ? st.name : '', ...st.error ? [] : [`codes: ${codes.join(', ')}`, `machines: ${targets.join(', ')}`],
    newText, st.dir || st.path || ''].filter(Boolean).join('\n');
  return `<a class="item${st.name === app.runSel ? ' on' : ''}${st.done ? ' done' : ''}${newText ? ' new' : ''}" href="${esc(formatRoute({view: 'runs', study: st.name, trial: trialOn(st.name)}))}" title="${esc(tip)}"><span class="ttl">${ico('study')}${esc(st.title || st.name)}${st.title && st.title !== st.name ? ` <span class="meta mono">${esc(st.name)}</span>` : ''}</span>
    <span class="meta">${st.error ? `<span class="cellerr">${esc(st.error)}</span>` : ran || st.done ? `${st.done ? `${DONE_CHIP} ` : ''}${countChips(st.counts, {small: true})}`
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
  if (!paint(v, runInnerHtml(), {poll, force: !poll, again: () => renderRunInnerKeep(), after, focus: fk})) return false;
  formOf = formKey(); formSt = studyKey(); formCfg = cfgKey();
  sheadWatch(v, v.querySelector('#study-form > .shead, #study-toml > .shead'));  // (the study's sticky head: --ehead)
  logFollow(v);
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
    return `<div class="detail"><h3>${ico('study')}${esc(st ? st.title || st.name : app.runSel)}</h3>${loadingHtml()}</div>`;
  }
  if (isFailed(d)) {  // (not there: said so, its versions when it was removed; else the error, with Retry)
    if (d.failed.status !== 404) return `<div class="detail"><h3>${ico('study')}${esc(app.runSel)}</h3>${failedHtml(d.failed, 'studies')}</div>`;
    const del = (runMeta.deleted || []).find(x => x.name === app.runSel);
    return `<div class="detail"><h3>${ico('study')}${esc(app.runSel)}</h3><p class="meta">No study <b>${esc(app.runSel)}</b> here: removed or renamed? The studies are on the left.${del ? ` <a href="#" data-hdel="studies" data-hkey="${esc(del.key)}" data-hlabel="${esc('Removed study ' + (del.title || del.name))}">Its versions</a> (Deleted), to restore one.` : ''}</p></div>`;
  }
  if (d.error) return `<div class="detail"><h3>${esc(d.title || d.name)}</h3><div class="banner err" style="margin-top:8px">${errHtml(d.error)}</div>${formHtml(false)}</div>`;
  const trial = !!d.trial, targetsOf = trial ? d.all_targets || [] : [...new Set(d.runs.map(r => r.target))];
  if (app.runOn && !targetsOf.includes(app.runOn)) app.runOn = '';
  const sel = runPoints.size || app.runOn ? ` (${[runPoints.size ? `${runPoints.size} point${runPoints.size > 1 ? 's' : ''}` : '', app.runOn ? 'on ' + tT(app.runOn) : ''].filter(Boolean).join(', ')})` : '';
  const underWay = d.runs.some(r => r.run && UNDER_WAY.includes(r.run.state) && runIn(r));
  const nNew = d.runs.filter(r => !r.run && !r.problem && runIn(r)).length;
  const nDone = d.runs.filter(r => r.run && (r.run.state === 'completed' || RUN_FAILED.includes(r.run.state)) && runIn(r)).length;
  const needed = new Set(d.runs.filter(r => r.instance && !r.problem && runIn(r)).map(r => (r.code || '') + '\u0000' + r.target + '\u0000' + r.instance));
  for (const k of [...runBuildSel]) if (!d.builds.some(b => bselKey(b) === k)) runBuildSel.delete(k);  // (no longer the study's)
  const chosenB = d.builds.filter(b => runBuildSel.has(bselKey(b)) && bOn(b));
  const toBuild = (chosenB.length ? chosenB : d.builds.filter(b => needed.has(buildKey(b)))).filter(needsBuild).length;
  const building = d.builds.filter(b => (b.active || []).length).length;
  const btn = (act, label, title, dis, primary) => `<button data-run="${act}" class="${primary ? 'primary' : ''}${runBusy.has(act) ? ' busy' : ''}" ${dis || runBusy.has(act) ? 'disabled' : ''} title="${esc(title)}">${label}</button>`;
  const pins = Object.entries(d.pins).map(([k, p]) => `${(d.codes || []).length > 1 ? esc(buildT(k)) : esc(cT(d.code)) + ':' + esc(k)} ${p.error ? `<span class="cellerr">${esc(p.error)}</span>` : `<span class="mono">${esc((p.sha || '').slice(0, 12))}</span>${p.pinned && p.now ? ` (pinned; <span title="${esc(`the clone is at ${p.now.slice(0, 12)} now${p.subject ? ': ' + p.subject : ''}; Run… (or Build) can build that one instead`)}">the clone has moved on: <span class="mono">${esc(p.now.slice(0, 12))}</span></span>)` : p.pinned ? ' (pinned)' : d.commit === 'pin' ? ' (pinned on Build or Run)' : k.includes('@') ? ' (follows the branch)' : ' (follows the clone)'}`}`).join(', ');
  let body = '';
  if (app.runTab === 'runs') body = runsTable(d);
  else if (app.runTab === 'builds') body = (multiB => `<table class="runs"><tr><th>${(n => n ? `<input type="checkbox" data-bsel-all ${d.builds.filter(b => bOn(b) && needsBuild(b)).every(b => runBuildSel.has(bselKey(b))) ? 'checked' : ''} title="tick all ${n} that are not built (or untick all)">` : '')(d.builds.filter(b => bOn(b) && needsBuild(b)).length)}</th>${multiB ? '<th>code</th>' : ''}<th>${onFilter(d.builds, 'builds')}</th><th>changes to the build</th><th>state</th><th class="num">runs</th><th></th></tr>${d.builds.filter(bOn).map(b => {
    const id = ((b.active || [])[0] || b.last || {}).id;  // (its log, scripts, diagnostics: in the Builds view)
    return `<tr><td>${b.state === 'error' ? '' : `<input type="checkbox" data-bsel="${esc(bselKey(b))}" ${runBuildSel.has(bselKey(b)) ? 'checked' : ''} title="Build: only the builds ticked here${needsBuild(b) ? '' : ` (this one is ${esc(b.state)}: Build leaves it)`}">`}</td>${multiB ? `<td class="mono">${esc(cT(b.code || d.code))}</td>` : ''}<td>${esc(tT(b.target))}</td><td class="mono">${esc(b.params)}</td><td>${buildBadge(b.state, b.code || d.code, b.target, b.variant, b.reasons)} ${buildInfo(b)}</td><td class="num">${b.runs}</td>
      <td>${id ? `<a href="#/build/${id}" title="Build ${id} in the Builds view: its log, scripts and diagnostics">build ${id} →</a>` : ''}</td></tr>`;
  }).join('') || `<tr><td colspan="${multiB ? 7 : 6}" class="meta">none</td></tr>`}</table>`)((d.codes || []).length > 1);
  else if (app.runTab === 'verify') body = verifyHtml(d);
  else if (app.runTab === 'results') body = resultsTable(d);
  else if (app.runTab === 'process') body = postHtml();
  else if (app.runTab === 'plot') body = plotTabHtml();
  else body = null;
  return `<div class="detail">
    <div class="row"><h3>${ico('study')}${esc(d.title)}</h3>${d.title !== d.name ? `<span class="meta mono" title="its id: the directory, its runs, its paths on the machines, the CLI">${esc(d.name)}</span>` : ''}${!isFailed(runList) && (runList || []).some(x => x.name === d.name && x.done) ? DONE_CHIP : ''}${countChips(d.counts, {kept: d.trial && d.kept == null ? d.kept_counts : null, trial: !!d.trial})}
      <span style="margin-left:auto" class="row">
        ${targetsOf.length > 1 ? `<label class="meta" title="What Build and Cancel act on: every machine, or one (Run… and Try… ask which)">on <select id="run-on" style="width:auto">${[['', `all ${targetsOf.length} machines`], ...targetsOf.map(t => [t, tT(t)])].map(([v, l]) => `<option value="${esc(v)}" ${v === app.runOn ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></label>` : ''}
        ${btn('build', toBuild ? `Build ${toBuild}` : building ? `Building ${building}` : 'Built', toBuild ? (chosenB.length ? `Build the ${chosenB.length} chosen in the tab Builds (those not up to date), without running them` : `Build what the runs need${sel} (not up to date), without running them: check the builds (tab Builds), then Run, which uses them; to build only some, tick them in the tab Builds`) : building ? 'Builds are under way (tab Builds)' : chosenB.length ? 'The chosen builds are built (or under way)' : 'Everything the runs need is built', !toBuild)}
        ${d.kept ? btn('again', 'Try again' + (nDone ? ` ${nDone}` : ''), `Try again the runs of kept trial ${d.kept}${sel || ' (all: tick points to choose)'} as trial runs of the trial now: with the study as it is now, the repeats and warm-up of then (the trial now is kept first, if they replace runs of it)`, !nDone) : trial ? `${btn('try', 'Try…', 'Trial runs: choose the values, the points, the machines and the repeats (asked each time; those of the trial now, or its failed ones: a click). A run tried again replaces the one there was. They run in their own directories and are never in the results of the study', false, true)}
`
        : btn('run', `Run${nNew ? ` ${nNew}` : ''}…`, `Choose what runs${nNew ? ` (${nNew} the points are short of)` : ''}: the points and machines, each with how many runs it has, and how many go in: up to the study's ${d.repeats - (d.warmup || 0)} run${d.repeats - (d.warmup || 0) > 1 ? 's' : ''} of each (runs that count: under way, or completed and not outdated; failed ones and warm-up ones not), or more of each, warm-up runs first. The runs there are stay: a new one is the next repeat of its point` + (toBuild ? ' (what they need is built first: Build alone only builds)' : ''), !d.runs.length, true)}
        ${d.kept ? '' : btn('cancel', 'Cancel', `Cancel the ${trial ? 'trial ' : ''}runs under way` + sel + ' (scancel; the shell launcher: skips them)', !underWay)}
        ${trial ? '' : btn('delruns', 'Delete runs…', 'Delete runs: choose them (the outdated ones, those that failed, …), with what each takes here and on the machine (asks first)', ![...d.runs, ...(d.gone || [])].some(r => r.run && !UNDER_WAY.includes(r.run.state)))}
        ${btn('move', trial ? 'Make real runs…' : 'Make trial runs…', trial ? `Make trial runs real runs: choose them (those that ended${d.kept ? `, of kept trial ${d.kept}` : ''}); each the next repeat of its point in the real runs, in the results (asks first)` : 'Make real runs trial runs of the trial now: choose them (those that ended); out of the results, each the first repeat of its point free in the trial (asks first)', !movable(d).length)}
        ${trial ? btn('deltrials', 'Delete trial data…', 'Delete trial data: the trial now (its runs, their files copied back, their results and their directories on the machines) and the kept trials, those you choose (asks first, with what goes)', !d.trial_runs && !(d.kept_trials || []).length) : ''}
        ${btn('poll', '⟳', 'Ask the machines now how the jobs are', false)}</span></div>
    ${d.description ? `<div class="sdesc">${mdBlock(d.description)}</div>` : ''}
    <div class="meta">${(d.codes || [d.code]).length > 1 ? `codes ${esc(d.codes.map(cT).join(', '))} (${(d.run_groups || []).length ? runGroupsText(d) : 'a run of each'}) · targets ${esc([...new Set(Object.values(d.targets_of).flatMap(o => Object.values(o).flat()))].map(tT).join(', '))}` : `${esc(cT(d.code))} · targets ${esc(Object.entries(d.targets).map(([v, ts]) => (Object.keys(d.targets).length > 1 || v !== 'default' ? v + ': ' : '') + ts.map(tT).join(', ')).join(' · '))}${(d.run_groups || []).length ? ' (' + runGroupsText(d) + ')' : ''}`} · ${trial ? `${d.runs.length} trial run${d.runs.length !== 1 ? 's' : ''} (the last Try: ${d.trial_repeats} repeat${d.trial_repeats > 1 ? 's' : ''}${d.trial_warmup ? `, ${d.trial_warmup} warm-up` : ''})` : `${d.runs.length} runs (${d.repeats} repeat${d.repeats > 1 ? 's' : ''}${d.warmup ? `, the first ${d.warmup > 1 ? d.warmup + ' ' : ''}warm-up` : ''}) in ${d.arrays} job array${d.arrays !== 1 ? 's' : ''}`}${d.launcher ? ' · launcher ' + esc(d.launcher) : ''}</div>
    <div class="meta">commit: ${pins || esc(d.commit)} · node-hours: ${Object.entries(d.node_hours).map(([m, h]) => `${esc(mT(m))} ${fmtH(h)}`).join(', ') || '–'}</div>
    <div class="meta">${pathCopy(d.dir, 'the study\'s directory')} → results <span class="mono">${esc(d.results)}</span></div>
    ${d.problems.length ? `<div class="banner err" style="margin-top:8px">${itemsHtml(d.problems, errHtml)}</div>` : ''}
    ${(d.warnings || []).length ? `<div class="banner warn" style="margin-top:8px">${itemsHtml(d.warnings, errHtml)}</div>` : ''}
    <div class="row rmode"><span class="seg"><a class="${trial ? '' : 'on'}" data-rmode="real" title="The study's runs: its results (results/)">Real runs</a><a class="${trial ? 'on' : ''}" data-rmode="trial" title="Trial runs (Try): to check that the study runs and its values come back; in trial/, never in the study's results">Trials${d.trial_runs ? ` (${d.trial_runs})` : ''}</a></span>
      ${keptHtml(d)}${d.kept ? '' : trialStatesHtml(d)}</div>
    ${d.kept ? `<div class="banner trial">Kept trial ${d.kept}${d.kept_info ? `, kept ${esc(fmtWhen(d.kept_info.at))} ${esc(d.kept_info.why || '')}` : ''}: the trial runs as they were then, as they are (nothing runs in it). Post-process, Plot and Results show them, with the study's post-processing as it is now. Its runs of points the study no longer has are not shown.
      ${d.values_tried ? `<div style="margin-top:4px">Of these values only: <span class="mono">${esc(valuesText(d.values_tried))}</span></div>` : ''}
      ${d.kept_info && d.kept_info.version && d.versions && d.versions.ids[d.kept_info.version] ? `<div style="margin-top:4px">Its settings then: ${versionRef({kind: 'studies', key: d.name, shown: d.name, n: d.versions.ids[d.kept_info.version], now: d.versions.now}, 'study')}</div>` : ''}
      ${d.kept_info && d.kept_info.study ? `<details style="margin-top:4px"><summary>the study.toml then</summary><pre class="log" data-lang="toml" style="max-height:40vh;overflow:auto;white-space:pre-wrap">${esc(d.kept_info.study)}</pre></details>` : ''}</div>`
      : trial ? `<div class="banner trial">Trials: the tabs show and act on the trial runs, their Post-process, Plot and Results as for real runs (results in <code>trial/results/</code>, never in the study's). Trying runs again keeps the trial as it was first (a kept trial, chosen beside <i>Trials</i>); Delete trial data… removes them.${d.values_tried ? `<div style="margin-top:4px">The trial now is of these values only (Try…): <span class="mono">${esc(valuesText(d.values_tried))}</span></div>` : ''}</div>` : ''}
    <div class="tabs">${[['runs', 'Runs'], ['builds', `Builds (${d.builds.length})`], ['verify', verifyTabLabel()], ['process', 'Post-process'], ['plot', 'Plot'], ['results', 'Results'], ['settings', 'Settings']].map(([k, l]) => `<a class="${app.runTab === k ? 'on' : ''}" data-rtab="${k}">${l}</a>`).join('')}
      ${runPoints.size ? (m => `<span class="meta" style="margin-left:auto">${runPoints.size} point${runPoints.size > 1 ? 's' : ''} chosen (${m} run${m !== 1 ? 's' : ''}): the buttons act on them · <a href="#" data-run="clearpts">clear</a></span>`)(d.runs.filter(r => runPoints.has(r.slug) && (!app.runOn || r.target === app.runOn)).length) : ''}
      ${chosenB.length ? `<span class="meta" style="${runPoints.size ? '' : 'margin-left:auto'}">${chosenB.length} build${chosenB.length > 1 ? 's' : ''} chosen: Build builds ${chosenB.length > 1 ? 'them' : 'it'} · <a href="#" data-run="clearbuilds">clear</a></span>` : ''}</div>
    ${body === null ? formHtml(false) : app.runTab === 'process' ? `<div id="pp">${body}</div>` : app.runTab === 'plot' ? `<div id="pl">${body}</div>` : `<div class="wrap" style="max-height:60vh;overflow:auto">${body}</div>`}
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

// the runs: a row per point and repeat, a column per target
function runsTable(d) {
  if (d.trial && !d.runs.length) return `<p class="meta" style="padding:8px">No trial runs ${(d.gone || []).length ? 'of the study as it is now' : 'yet'}: <b>Try…</b> runs the points you choose on the machines you choose (e.g. the smallest point on the cheapest machine), to check that the study runs and its values come back.</p>` + goneHtml(d);
  const every = [...new Set(d.runs.map(r => r.target))], targets = every.filter(t => !app.runOn || t === app.runOn), axes = Object.keys(d.axes);
  const rows = new Map();
  for (const r of d.runs) {
    const k = r.slug + '\u0000' + r.rep;
    if (!rows.has(k)) rows.set(k, {slug: r.slug, rep: r.rep, values: r.values, by: {}});
    rows.get(k).by[r.target] = r;
  }
  const one = d.one_run || [], names = (axes.length ? axes : Object.keys((d.runs[0] || {}).values || {})).filter(n => !one.includes(n));
  for (const row of rows.values()) { const r = Object.values(row.by)[0]; row.npoints = r.npoints; row.subs = r.subs; row.warm = Object.values(row.by).every(x => isWarm(x)); }
  const oneTip = `In one run (What varies): ${one.join(', ')}. Each run goes through all their values, each a point of the results:`;
  const all = rows.size > 0 && [...rows.values()].every(row => runPoints.has(row.slug)), reps = {};
  for (const row of rows.values()) reps[row.slug] = (reps[row.slug] || 0) + 1;  // (the rows of a point: its box ticks them all)
  return `<table class="runs"><tr><th><input type="checkbox" data-ptsel-all title="Choose every point (or none)" aria-label="every point" ${all ? 'checked' : ''}>${every.length > 1 ? onFilter(d.runs, 'runs') : ''}</th>${names.map(n => `<th>${esc(n)}</th>`).join('')}${one.length ? `<th title="${esc(oneTip)}">points</th>` : ''}${manyReps(d) ? '<th>rep</th>' : ''}${targets.map(t => `<th>${esc(tT(t))}</th>`).join('')}</tr>
    ${[...rows.values()].map(row => `<tr${row.warm ? ` class="warmrow" title="${esc(WARM_TIP)}"` : ''}><td><input type="checkbox" data-ptsel="${esc(row.slug)}" ${runPoints.has(row.slug) ? 'checked' : ''} title="${esc(ptselTip(one, reps[row.slug]))}" aria-label="choose ${esc(row.slug)}"></td>
      ${names.map(n => `<td class="vals mono">${esc(row.values[n] === undefined ? '' : valText(shownVal(n, row.values[n])))}</td>`).join('')}${one.length ? `<td class="meta" data-sort="${row.npoints || 0}" title="${esc(oneTip + '\n' + (row.subs || []).join('\n'))}" style="white-space:nowrap">${row.npoints || 0} × <span class="mono">${esc(one.join(', '))}</span></td>` : ''}${manyReps(d) ? `<td data-sort="${row.rep}" style="white-space:nowrap">${row.rep}${row.warm ? warmBadge(row) : ''}</td>` : ''}
      ${targets.map(t => runCell(row.by[t], !row.warm)).join('')}</tr>`).join('')}</table>` + goneHtml(d);
}
// (a row's box: its point, so all its repeats, n rows)
const ptselTip = (one, n) => one.length ? `Choose this run's point${n > 1 ? `, all its ${n} repeats` : ''}: the buttons above act on the runs chosen`
  : `Choose this point${n > 1 ? ` (all its ${n} repeats)` : ''}: the buttons above act on the points chosen`;
// the runs kept that are not the study's now (a point, machine or run group it no longer has): apart, each with why
function goneHtml(d) {
  const g = d.gone || [];
  if (!g.length) return '';
  const tw = d.trial ? 'trial ' : '';
  return `<div class="subhead" style="margin-top:14px">Runs no longer in the study (${g.length}) <span class="help">${tw}runs kept of a point, a machine or a run group the study does not have now (it changed since they ran): ${d.trial ? 'their values are in the trial results while they are kept' : 'outdated: not in results.csv (Results, Post-process and Plot: when ticked)'}; click one for its output, its files and ${d.kept ? 'Delete trial data (from this kept trial)' : d.trial ? 'Delete trial data' : 'Delete'}${d.kept ? '' : `. The study as it is now: ${d.trial ? '<b>Try…</b>' : '<b>Run</b>'}`}</span></div>
    <table class="runs gone"><tr><th>machine</th><th>run</th>${g.some(r => r.rep > 1) ? '<th>rep</th>' : ''}<th>state</th><th>why it is not in the study now</th></tr>
    ${g.map(r => `<tr><td>${esc(tT(r.target))}</td><td class="mono" title="${esc(Object.entries(r.values || {}).map(([k, v]) => `${k} = ${valText(v)}`).join('\n'))}">${esc(r.slug)}${r.run.points ? ` <span class="meta">(${r.run.points.length} points)</span>` : ''}${String(r.variant || '').includes('|') ? `<div class="meta">${esc(r.variant.split('|').filter(Boolean).map(buildT).join(' + '))}</div>` : ''}</td>${g.some(x => x.rep > 1) ? `<td>${r.rep}</td>` : ''}${runCell(r)}<td class="meta">${esc(r.gone)}</td></tr>`).join('')}</table>`;
}
// what a run waiting for its builds waits for (waits: of the server): each build, its state (building: how far),
// linked to it in Builds; long: a sentence (the run's view), else short (its cell)
const WAIT_STATE = {queued: 'queued', starting: 'starting', done: 'built: it goes in next', none: 'not requested yet'};
function waitsHtml(ws, long = false) {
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
// a run's state: 'new' (not run yet) a hollow 'to run' (a cancelled one keeps its filled grey)
export const runBadge = s => `<span class="badge ${cls(s)}${s === 'new' ? ' hollow' : ''}">${esc(runStateLabel(s))}</span>`;
// (a run that ended, its files being copied back: not here yet, its values not taken yet)
export const copyingBack = x => !!(x && x.copying && !UNDER_WAY.includes(x.state));
// (a run being submitted: what the submission does now (the snapshot of its build, …), for how long so far)
const submitStep = x => `${x.submitted ? fmtSecs(Date.now() / 1000 - x.submitted) + ' · ' : ''}${x.reason || 'submitting'}…`;
const submitTick = x => x.state === 'submitting' && x.submitted ? ` data-since="${x.submitted}" data-post="${esc((x.reason || 'submitting') + '…')}"` : '';
function runCell(r, warm) {  // (warm: a warm-up run marked)
  if (!r) return '<td></td>';
  const x = r.run;
  if (!x) return `<td>${r.problem ? `${runBadge('problem')}<span class="bad" title="${esc(r.problem)}">${errHtml(r.problem)}</span>` : `${runBadge('new')}${r.node_hours ? ` <span class="meta">${fmtH(r.node_hours)} nh</span>` : ''}`}</td>`;
  const info = copyingBack(x) ? `copying its files back… (${fmtSecs(Date.now() / 1000 - x.copying)})`
    : x.state === 'running' ? (x.started ? fmtSecs(Date.now() / 1000 - x.started) : '') + (x.nodelist ? ' · ' + x.nodelist : '')
    : x.state === 'submitting' ? submitStep(x)
    : x.state === 'pending' ? (x.reason || '') + (x.est_start ? ` · start ~${String(x.est_start).replace('T', ' ').slice(0, 16)}` : '')
    : x.state === 'completed' ? fmtSecs(x.elapsed) + (x.node_hours ? ` · ${fmtH(x.node_hours)} nh` : '')
    : x.state === 'waiting' ? null : x.error || (x.exit_code != null ? `exit ${esc(String(x.exit_code).split(":")[0])}` : '');
  const mv = Object.entries(x.metrics || {}).map(([k, v]) => [k, typeof v === 'number' ? +v.toPrecision(5) : v]);
  const metrics = mv.map(([k, v]) => `${k}=${v}`).join(' ');
  const old = outdatedOf(r).length ? ' ' + oldBadge(x.id, outdatedOf(r)) : '', never = neverRan(x);
  return `<td class="rc${app.runPick === x.id ? ' sel' : ''}" data-rid="${x.id}" title="run ${x.id}${x.attempt > 1 ? `, attempt ${x.attempt}` : ''}${x.job ? `, job ${x.job}` : ''}: ${never ? 'it never ran' : 'click for its output'}">${runBadge(x.state)}${warm ? warmBadge(r) : ''}${old}
    ${info === null ? `<span class="why waits">${waitsHtml(x.waits)}</span>` : `<span class="${copyingBack(x) || x.state === 'submitting' ? 'why pulse' : RUN_FAILED.includes(x.state) ? 'bad' : 'why'}" title="${esc(info)}"${submitTick(x)}>${RUN_FAILED.includes(x.state) ? buildLinks(esc(info)) : esc(info)}</span>`}${metrics ? `<span class="why mono" title="${esc(mv.map(([k, v]) => `${k} = ${v}`).join('\n'))}">${esc(metrics)}</span>` : ''}${(x.problems || []).length && !never && !(RUN_FAILED.includes(x.state) && x.error) ? `<span class="bad">${esc(x.problems.join('; '))}</span>` : ''}</td>`;
}
// the tabs Runs and Builds: their machine select is the study's "on" (what the actions act on: they show that)
function onFilter(items, what) {
  const counts = {};
  for (const x of items) counts[x.target] = (counts[x.target] || 0) + 1;
  return targetFilter(`data-onfilter title="show the ${what} of one machine only; Build, Run and the others then act on it only (as on beside them)"`, counts, app.runOn, 'machine');
}
// a target column's header: a select of the targets (with how many runs each), showing only the runs of one
export function targetFilter(attr, counts, cur, label) {
  const ts = Object.keys(counts), all = ts.reduce((a, t) => a + counts[t], 0);
  if (ts.length < 2) return label;
  return `<select ${attr} class="tfilter" aria-label="${esc(label)}"${attr.includes('title=') ? '' : ` title="show the runs of one ${esc(label)} only"`}>
    <option value="">${esc(label)}: all (${all})</option>${ts.map(t => `<option value="${esc(t)}" ${t === cur ? 'selected' : ''}>${esc(tT(t))} (${counts[t]})</option>`).join('')}</select>`;
}
// the results: the ended runs with their metrics (what the results table holds): completed, and those that did not
// complete with what they have (their state beside the repeat); a value missing: -
function resultsTable(d) {
  const ended = [...d.runs, ...(d.gone || [])].flatMap(pointsOf).filter(r => r.run && RUN_ENDED.includes(r.run.state)), warmup = hasWarm(d);
  const nOld = d.trial ? 0 : oldRunCount(ended, oldWhy);  // (real runs not as they would run now, each once: unless ticked, not)
  const all = d.trial || app.runOld ? ended : ended.filter(r => !oldWhy(r).length);
  const inRes = all.filter(r => r.in !== false && repsOk(r, warmup)), out = all.filter(r => r.in === false).length;
  const counts = {};
  for (const r of inRes) counts[r.target] = (counts[r.target] || 0) + 1;
  const on = counts[app.runResTarget] ? app.runResTarget : '', done = on ? inRes.filter(r => r.target === on) : inRes;
  const dl = (d.downloads || []).map(n => `<a href="/api/study/${encodeURIComponent(d.name)}/download/${n}${d.kept ? `?trial=kept:${d.kept}` : d.trial ? '?trial=1' : ''}" download><button class="small" tabindex="-1">Download ${n}</button></a>`).join(' ');
  const head = `<div class="row" style="margin:8px 0">${dl || '<span class="meta">no results.csv yet</span>'}<span style="margin-left:auto" class="row">${oldHtml(nOld)}${warmup ? repsHtml(warmup) : ''}</span>${out ? `<span class="meta">${out} completed run${out > 1 ? 's' : ''} left out (Post-process → Runs)</span>` : ''}</div>`;
  if (!done.length) return head + `<p class="meta" style="padding:8px">${all.length ? (all.some(r => r.in !== false) ? `None ${repsText().replace(/^without/, 'with')}: see the boxes above.` : 'Every completed run is left out (Post-process → Runs).') : nOld ? `No current completed runs: the ${nOld} there ${nOld > 1 ? 'are' : 'is'} outdated (tick “${nOld} outdated run${nOld > 1 ? 's' : ''}”).` : 'No completed runs yet.'}</p>`;
  const names = Object.keys(d.axes).length ? Object.keys(d.axes) : Object.keys(done[0].values);
  const metrics = [...new Set([...d.metrics, ...inRes.flatMap(r => Object.keys(r.run.metrics || {}))])];
  return head + `<table class="runs"><tr><th>${targetFilter('data-resfilter', counts, on, 'target')}</th>${names.map(n => `<th>${esc(n)}</th>`).join('')}<th>rep</th><th class="num">elapsed</th><th class="num">node-h</th>${metrics.map(m => `<th class="num" title="${esc(m)}">${esc(colName(m))}${unitOf(m) ? `<br><span class="meta">${esc(unitOf(m))}</span>` : ''}</th>`).join('')}</tr>
    ${done.map(r => `<tr><td>${esc(tT(r.target))}</td>${names.map(n => `<td class="mono">${esc(r.values[n] === undefined ? '' : valText(shownVal(n, r.values[n])))}</td>`).join('')}<td data-sort="${r.rep}" style="white-space:nowrap">${r.rep}${warmBadge(r)}${oldWhy(r).length ? ' ' + oldBadge(r.run.id, oldWhy(r)) : ''}${r.run.state !== 'completed' ? ' ' + runBadge(r.run.state) : ''}</td>
      <td class="num">${fmtSecs(r.run.elapsed) || '-'}</td><td class="num">${r.run.node_hours == null ? '-' : fmtH(r.run.node_hours)}</td>${metrics.map(m => `${(v => v === undefined || v === null || v === '' ? `<td class="num meta" title="${esc(missingWhy(r, m))}">-</td>` : `<td class="num mono">${esc(v)}</td>`)(r.run.metrics[m])}`).join('')}</tr>`).join('')}</table>
    <p class="meta" style="padding:6px 8px">The ${d.trial ? 'trial runs\' ' : ''}results are in ${esc(d.results)}/: <code>results.csv</code> (rewritten as runs finish) and <code>files/</code> (the files kept whole).</p>`;
}
// why a value of a row of the results is missing: its problem (Post-process could not take it), the run's state
// a column's name without its unit (a name in several units: NAME [UNIT], its unit shown below it)
const colName = m => (u => u && m.endsWith(` [${u}]`) ? m.slice(0, -u.length - 3) : m)(unitOf(m));
function missingWhy(r, m) {
  m = colName(m);
  const pr = (r.run.problems || []).find(x => String(x).startsWith(m + ':'));
  return pr ? String(pr) : r.run.state !== 'completed' ? `no ${m}: the run ${r.run.state}` : `no ${m}`;
}
// when a run ran, by its state (ended, started, submitted, queued): [text, title with all its times]
function runWhen(x) {
  const t = RUN_ENDED.includes(x.state) ? ['ended', x.finished] : x.state === 'running' ? ['started', x.started]
    : ['pending', 'submitting'].includes(x.state) ? ['submitted', x.submitted] : x.state === 'waiting' ? ['queued', x.queued] : ['', null];
  return [t[1] ? `${t[0]} ${ago(t[1])}` : '', ['queued', 'submitted', 'started', 'finished'].filter(k => x[k]).map(k => `${k}: ${fmtWhen(x[k])}`).join('\n')];
}
// a run's values in its detail (several points in one run: theirs are in Results)
function runValsHtml(x) {
  if (x.points) return x.points.some(p => Object.keys(p.metrics || {}).length) ? `<div class="meta runvals">values: of its ${x.points.length} points (Results)</div>` : '';
  const es = Object.entries(x.metrics || {});
  return es.length ? `<div class="meta runvals">values: ${es.map(([k, v]) => `${esc(colName(k))} = ${typeof v === 'number' ? +v.toPrecision(5) : esc(v)}${unitOf(k) ? ' ' + esc(unitOf(k)) : ''}`).join(' · ')}</div>` : '';
}
// A run of the plan as the rows of the results: itself, or (values in one run) one per point, with its values and metrics
const pointsOf = r => r.run && r.run.points ? r.run.points.map(p => ({...r, slug: p.slug, values: {...r.values, ...p.values, ...(p.computed || {})}, in: p.in,
  run: {...r.run, metrics: p.metrics || {}, problems: p.problems || []}})) : [r];
// a run of the plan by its id: one of the study's now, or one no longer in it (d.gone)
export const runById = (d, id) => d ? [...(d.runs || []), ...(d.gone || [])].find(x => x.run && x.run.id === id) : undefined;
function runLogHtml(d) {
  const r = runById(d, app.runPick);
  if (!r) return '';
  const x = r.run, L = app.runLog || {}, never = neverRan(x);  // (its build failed: no output, files or directory to show)
  return `<div id="run-detail" style="margin-top:12px"><div class="row"><b id="run-head" tabindex="-1">${esc(tT(r.target))} · ${esc(r.slug)}${manyReps(d) ? ' · rep ' + r.rep : ''}</b>${warmBadge(r)}${runBadge(x.state)}${copyingBack(x) ? ` <span class="badge ${cls('running')} pulse" title="it ended: its files are being copied back (its values are taken then)">copying back</span>` : ''}
      <span class="meta">run ${x.id}${x.attempt > 1 ? ` (attempt ${x.attempt})` : ''}${x.job ? ` · job ${esc(x.job)}` : ''}${x.nodelist ? ` · ${esc(x.nodelist)}` : ''}${x.nnodes ? ` · ${x.nnodes} node${x.nnodes > 1 ? 's' : ''}` : ''}${x.exit_code != null ? ` · exit ${esc(String(x.exit_code).split(":")[0])}` : ''}${x.elapsed ? ` · ${fmtSecs(x.elapsed)}` : ''}${x.settings && d.versions && d.versions.ids[x.settings] ? ` · ${versionRef({kind: 'studies', key: d.name, shown: d.name, n: d.versions.ids[x.settings], now: d.versions.now}, 'study')}` : ''}${x.error && !RUN_FAILED.includes(x.state) ? ' · ' + esc(x.error) : ''}${(([t, tip]) => t ? ` · <span title="${esc(tip)}">${t}</span>` : '')(runWhen(x))}</span>
      <span style="margin-left:auto" class="row">${(busy => `${r.gone && d.kept ? '' : r.gone ? `<button class="small" data-run="cancel1" ${UNDER_WAY.includes(x.state) ? '' : 'disabled'} title="${UNDER_WAY.includes(x.state) ? 'Cancel this run' : 'It is not under way'}">Cancel</button>` : d.kept ? `<button class="small" data-run="again1" title="Try this run again as a trial run of the trial now: with the study as it is now (the trial now is kept first, if it replaces a run of it)">Try again</button>` : `<button class="small" data-run="cancel1" ${UNDER_WAY.includes(x.state) ? '' : 'disabled'} title="${UNDER_WAY.includes(x.state) ? `Cancel this ${d.trial ? 'trial ' : ''}run (scancel; the shell launcher: skips it)` : 'It is not under way'}">Cancel</button>
        <button class="small" data-run="again1" ${busy ? 'disabled' : ''} title="${busy ? (copyingBack(x) ? 'Its files are being copied back: a moment' : 'It is under way: Cancel it first') : d.trial ? 'Submit this trial run again: the new run replaces its data (the files copied back, its values in the results)' : 'Run it once more: a new run of its point (of its points the study has), the next repeat; this one stays as it ran'}">${d.trial ? 'Try again' : 'Run again'}</button>`}
        <button class="small" data-run="move1" ${busy ? 'disabled' : ''} title="${busy ? (copyingBack(x) ? 'Its files are being copied back: a moment' : 'It is under way: Cancel it first') : d.trial ? `Make it a real run: the next repeat of its point in the real runs, in the results; ${d.kept ? 'its files copied back move along (its directory on the machine is the trial\'s now)' : 'its directory on the machine and its files copied back move along'} (asks first)` : 'Make it a trial run of the trial now: out of the results, the first repeat of its point free in the trial; its directory on the machine and its files copied back move along (asks first)'}">${d.trial ? 'Make real run' : 'Make trial run'}</button>
        <button class="small" data-run="reset1" ${busy ? 'disabled' : ''} title="${busy ? (copyingBack(x) ? 'Its files are being copied back: a moment' : 'It is under way: Cancel it first') : d.kept ? `Delete this run from kept trial ${d.kept}: its files copied back here and its values (the trial now and the other kept trials keep theirs)` : d.trial ? 'Delete the trial data of this run: its directory on the machine, its files copied back, its row in the trial results and its state (asks first); the point is new again in the trials' : 'Delete this run: its directory on the machine, its files copied back, its row in the results and its state go (asks first); the other runs of its point stay'}">${d.trial ? 'Delete trial data' : 'Delete'}</button>`)(UNDER_WAY.includes(x.state) || copyingBack(x))}
        ${closeBtn('data-run="closelog"', 'Close the run', 'small', 'Close (Esc)')}</span></div>
    ${runValsHtml(x)}
    ${copyingBack(x) ? `<div class="banner info" style="margin:6px 0">It ended ${agoT(x.finished || x.copying)}: its files are being copied back (since ${fmtSecs(Date.now() / 1000 - x.copying)}), its values taken then. Until they are here: as they are on the machine.</div>` : ''}
    ${r.gone ? `<div class="banner warn" style="margin:4px 0">No longer in the study: ${esc(r.gone)}. It stays as it ran (its output, its files${d.trial ? ', its values in the trial results' : ''}) until ${d.trial ? 'Delete trial data' : 'Delete'}; it cannot be ${d.trial ? 'tried' : 'run'} again as it is.</div>` : ''}
    ${x.state === 'waiting' ? `<div class="banner warn waits" style="margin:6px 0">${waitsHtml(x.waits, true)}${x.reason ? ` <span class="meta">(${esc(x.reason)})</span>` : ''}</div>` : ''}
    ${x.state === 'submitting' ? `<div class="banner info pulse" style="margin:6px 0">Submitting: <span${submitTick(x)}>${esc(submitStep(x))}</span></div>` : ''}
    ${x.run_dir ? `<div class="meta mono">${esc(x.run_dir)}${r.instance ? ' · ' + esc(instT(r.instance)) : ''}</div>` : ''}
    ${never ? '' : runSourceHtml(r, L.source, L)}
    ${RUN_FAILED.includes(x.state) && x.error ? `<div class="banner err" style="margin-top:6px">${buildLinks(esc(x.error)).replace(/\(in ([^()]+)\)$/, (a, f) => `(in <a href="#" data-logtab="${f}">${f}</a>)`)}</div>` : ''}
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
// its job.sh: a tab of its own (copied back, or on the machine); null: neither (a kept trial's not copied back)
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
  const path = [`<a data-brdir="" title="${esc(d.root)}">${esc(top)}</a>`, ...parts.map((p, i) => `<a data-brdir="${esc(parts.slice(0, i + 1).join('/'))}">${esc(p)}</a>`)].join(' / ') + ' /';
  return `<div class="brpanel"><div class="brbar">${d.wheres.length > 1 ? d.wheres.map(w => `<button class="small${w === d.where ? ' on' : ''}" data-brwhere="${w}" title="${esc(BR_WHY[w])}">${BR_WHERE[w]}</button>`).join('') : `<span class="meta" title="${esc(BR_WHY[d.where])}">${BR_WHERE[d.where]}:</span>`}
      <span class="brpath">${path}</span>${B.busy ? ' <span class="meta pulse">…</span>' : ''}
      <span style="margin-left:auto" class="row"><input type="text" id="br-q" value="${esc(B.q)}" placeholder="filter names" spellcheck="false" style="width:180px" title="the names of this directory that have this in them (below too: of all below it)">
      <label class="meta" title="search the directories below too (the first ${500} names found)"><input type="checkbox" id="br-deep" ${B.deep ? 'checked' : ''}> below too</label>
      <button class="small" data-brref title="List it anew">⟳</button></span></div>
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
    return e.dir ? `<tr data-brdir="${esc(p)}" title="${esc(p)}/"><td class="mono" data-sort="${esc(e.name)}">▸ ${esc(e.name)}/</td><td class="num meta" data-sort="${e.n == null ? '' : `${e.n} entries`}">${e.n == null ? '' : `${e.n} entr${e.n === 1 ? 'y' : 'ies'}`}</td><td class="meta" data-sort="${e.mtime ?? ''}">${esc(fmtWhen(e.mtime))}</td><td>${brTags(d.where, e)}</td></tr>`
      : `<tr data-bropen="${esc(p)}" class="${open && open.where === d.where && open.path === p ? 'on' : ''}" title="${esc(p)}: open it"><td class="mono" data-sort="${esc(e.name)}">${esc(e.name)}</td><td class="num meta" data-sort="${e.size ?? ''}">${e.size == null ? '' : fmtSize(e.size)}</td><td class="meta" data-sort="${e.mtime ?? ''}">${esc(fmtWhen(e.mtime))}</td><td>${brTags(d.where, e)}${e.local === false ? ' <span class="meta" title="not copied back: only in its directory on the machine">machine only</span>' : ''}</td></tr>`; }).join('')}</table>${d.cut ? `<p class="meta" style="margin:4px">${deep ? `the first ${es.length} found` : `the first ${es.length} entries`}: ${deep ? 'more have it in their name' : 'there are more (filter, or search below)'}</p>` : ''}`;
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
  const tabA = (name, label, title, pre = '') => `<a href="#" class="${name === tab ? 'on' : ''}${reasonIn(name) ? ' bad' : ''}" data-logtab="${esc(name)}" title="${esc(title)}">${pre}${esc(label)}</a>`;
  return `<div class="tabs" style="flex-wrap:wrap">${tabA('stdout', 'stdout' + (L.stdout ? '' : ' (empty)'), "the run's standard output")}${tabA('stderr', 'stderr' + (L.stderr ? '' : ' (empty)'), "the run's standard error")}${sk ? tabA(sk, 'job.sh', `the job script it ran (its job.sh${L.script === 'local' ? ', copied back)' : ', on the machine)'}`) : ''}
      ${B.tabs.filter(k => k !== sk).map(k => { const o = brOf(k);
          return tabA(k, o.path, `${o.path}: ${BR_WHY[o.where]}${reasonIn(k) ? ': where the reason it failed is' : ''}`, (o.where === 'machine' ? `<span class="shared" title="${esc(BR_WHY.machine)}">machine</span>` : '') + brTags(o.where, B.files[k])) + `<span class="brx" data-brclose="${esc(k)}" title="Close this tab">✕</span>`; }).join('')}
      ${tabA(FILES_TAB, `Files${nAll ? ` (${nAll})` : ''}`, `Browse the run's files${own ? ` (${nAll}: ${nAll - own} it wrote, ${own} shipyard's: stdout, stderr, job.sh, shipyard.*)` : ''}: copied back, in its directory on the machine, its shared directory; a file opened is a tab of its own`)}</div>
    ${!files.length && RUN_FAILED.concat(['completed']).includes(x.state) && !copyingBack(x) ? `<p class="meta">No other files${x.state === 'completed' || RUN_FAILED.includes(x.state) ? ' copied back: the study\'s collect names the files to copy back; the others stay in its directory on the machine' : ''}.</p>` : ''}
    ${tab === FILES_TAB ? brPanelHtml(x) : brOf(tab) ? brFileHtml(tab) : stdView(tab, L) || (text == null ? '<p class="meta pulse">loading…</p>' : text ? (L.cut && L.file === tab ? '<p class="meta">its end only</p>' : '') + logView(text, `style="max-height:50vh" data-keep="log:${x.id}:${esc(tab)}"`) : '<p class="meta">(empty)</p>')}`;
}
