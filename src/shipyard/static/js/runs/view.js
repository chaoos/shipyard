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
import {buildBadge, deletedHtml, oldBadge} from '../history.js';
import {logFollow, logPlaces, logsTo} from '../lib/log.js';
import {cT, msgT, nameHtml, shownVal, shownNames, tT, valueTitle} from '../lib/names.js';
import {listLine} from '../lib/listline.js';
import {failedHtml, isFailed, loadingHtml, placeholder} from '../lib/load.js';
import {findByKey, focusKey, paint, paintAround} from '../lib/paint.js';
import {isPhone} from '../lib/phone.js';
import {headWatcher, listReveal} from '../lib/reveal.js';
import {DATA_TABS, formatRoute} from '../lib/route.js';
import {$, cls, esc, fmtH, fmtSecs, fmtTook, ico, shPath, sumOf, valText} from '../lib/util.js';
import {codeEnhance} from '../lib/widgets.js';
import {canLeave, go, runsNew, setTitle, unreadHtml, view} from '../nav.js';
import {unitOf} from '../plot/svg.js';
import {plotTabHtml} from '../plot/tab.js';
import {attAfter} from '../points/attempt.js';
import {isPoints, pBadge, stateChips} from '../points/facts.js';
import {pointsTabHtml} from '../points/grid.js';
import {pointTabHtml, ptTabKey} from '../points/ptab.js';
import {jobInSight, jobsTabHtml} from '../points/jobs.js';
import {accBadge} from './accept.js';
import {batchLink} from './batches.js';
import {DONE_MARK, countChips} from './chips.js';
import {dataBarHtml, isCurrent, resultRows} from './data.js';
import {acceptedOf, asideOf, batchOf, leftOutText, mixedSteps, mixedTip, oldWhy, outdatedOf, repText, runStateLabel, setAside, studyMatch} from './facts.js';
import {buildsBarHtml, headHtml} from './head.js';
import {studyOverviewHtml} from './overview.js';
import {headNow} from './parts.js';
import {postHtml} from './post.js';
import {RUN_ENDED, bOn, bselKey, hasWarm, isWarm, needsBuild, repsHtml, repsOk, repsText, runBuildSel, runList, runMeta, runToml, warmBadge} from './study.js';
import {verifyHtml} from './verify.js';
// The list and the study, drawn anew after a click or an answer, which may come once the user is elsewhere in it: its form,
// being filled in, is left alone. What changes the form itself draws it: renderRunInnerKeep
export function renderRun() { renderRunList(); if (!renderRunAround()) renderRunInnerKeep(); }
const sheadWatch = headWatcher(), svhWatch = headWatcher('--svh');  // (the study form's sticky head, as drawn; the study's own, on the page: 0 when hidden)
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
  svhWatch(document.documentElement, v.querySelector('.svhead'));  // (drawn anew around it)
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
    + '</ol><p class="meta">then <b>+ New</b>. Run… builds what its data points need.</p></div>';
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
  const list = $('#run-list'), h = app.runSel && headNow(runList);
  listLine(list, app.runNew ? {key: '+', html: '<b>New study</b>'} : h ? {key: h.name, html: `<span class="meta">Study</span> <b>${esc(h.title)}</b>`} : null);
  // (the study chosen, in the list's sight: once it is listed and shown; one not in the list asked for before, e.g.
  // made or restored since: when a later one lists it)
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
  const ran = Object.keys(st.counts || {}).some(k => !['new', 'to do', 'never run'].includes(k));  // (not only runs to run, repeats to do)
  const newText = sumOf(nw) ? `new: ${Object.entries(nw).map(([k, n]) => `${n} ${k}`).join(', ')} since you last looked` : '';
  const tip = [st.title || st.name, st.title && st.title !== st.name ? st.name : '', ...st.error ? [] : [`codes: ${codes.join(', ')}`, `machines: ${targets.join(', ')}`],
    newText, st.dir || st.path || ''].filter(Boolean).join('\n');
  const ttl = `${ico('study')}${esc(st.title || st.name)}${st.title && st.title !== st.name ? ` <span class="meta mono">${esc(st.name)}</span>` : ''}`;
  return `<a class="item${st.name === app.runSel ? ' on' : ''}${st.done ? ' done' : ''}${newText ? ' new' : ''}" tabindex="${stop ? 0 : -1}"${st.name === app.runSel ? ' aria-current="page"' : ''} href="${esc(formatRoute({view: 'runs', study: st.name}))}" title="${esc(tip)}">${unreadHtml('study', st.name)}<span class="ttl">${st.done ? `<span class="tcut">${ttl}</span>${DONE_MARK}` : ttl}</span>
    <span class="meta">${st.error ? `<span class="cellerr">${esc(msgT(st.error))}</span>` : ran || st.done ? st.points ? stateChips(st.counts, {small: true, old: st.working}) : countChips(st.counts, {small: true, done: st.done, old: st.working}) : st.working && !st.counts ? '<span title="its runs are being worked out">…</span>'
      : `${esc(codes.join(', '))} · ${machines} machine${machines > 1 ? 's' : ''}`}</span></a>`;
}
// The study drawn anew (paint: the tables and logs stay where they were scrolled to, one at its end follows it; the
// field in focus keeps it, its caret and selection; caretEnd: the caret at its end, a click's being on the copy gone).
// A poll's waits while the user types or selects there; the user's own action always draws it.
export function renderRunInnerKeep({poll = false, caretEnd = false} = {}) {
  const v = $('#run-view');
  const fk = focusKey(document.activeElement, v), lk = focusKey(app.runLastField, v);
  if (fk && caretEnd) fk.end = true;
  const after = () => {
    for (const x of v.querySelectorAll('input[data-some]')) x.indeterminate = true;  // (a row's, a column's, all: some of their cells chosen, not all)
    codeEnhance(v);  // (the code editors made now: made by their observer later, they would take the focus away again)
    if (!lk) return;  // (where a placeholder clicked goes: that field as drawn now, its caret as it was; before the focus, which may set it)
    const f = app.runLastField = findByKey(v, lk);
    if (f && lk.a != null && f !== document.activeElement) try { f.setSelectionRange(lk.a, lk.b, lk.dir || 'none'); } catch { }
  };
  const logs = logPlaces(v);
  if (!paint(v, runInnerHtml(), {poll, force: !poll, again: () => renderRunInnerKeep(), after, focus: fk, differ: isPhone() && app.runTab === 'points' && !!v.querySelector('#pg'), stay: '.svhead > .row > h3'})) return false;
  formOf = formKey(); formSt = studyKey(); formCfg = cfgKey();
  sheadWatch(v, v.querySelector('#study-form > .shead, #study-toml > .shead'));  // (the study's sticky head: --ehead)
  svhWatch(document.documentElement, v.querySelector('.svhead'));  // (the study's head and tabs: --svh)
  logsTo(v, logs); logFollow(v); attAfter(v);  // (an attempt's file opened at an error's line: the line marked, in sight once)
  jobInSight(v);  // (a job gone to)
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
  const failed = isFailed(app.runData) ? app.runData.failed : null, d = failed ? null : app.runData, h = d || headNow(runList);
  if (failed && failed.status === 404) {  // (not there: said so, its versions when it was removed)
    const del = (runMeta.deleted || []).find(x => x.name === app.runSel);
    return `<div class="detail"><h3>${ico('study')}${esc(app.runSel)}</h3><p class="meta">No study <b>${esc(app.runSel)}</b> here: removed or renamed? The studies are on the left.${del ? ` <a href="#" data-hdel="studies" data-hkey="${esc(del.key)}" data-hlabel="${esc('Removed study ' + (del.title || del.name))}">Its versions</a> (Deleted), to restore one.` : ''}</p></div>`;
  }
  if (h.error) return `<div class="detail"><h3>${esc(h.title || h.name)}</h3><div class="banner err" style="margin-top:8px">${errHtml(h.error)}</div>${formHtml(false)}</div>`;
  let body = null;  // (Settings: the form)
  if (h.data_points === false) return `<div class="detail sv">${headHtml(h, d, {failed: !!failed})}${notConvertedHtml()}${formHtml(false)}</div>`;  // (one its study.toml did not convert at the start: its Settings, to put it right; not known yet: as one of data points)
  if (app.runTab === 'overview') body = (failed ? failedHtml(failed, 'studies') : '') + studyOverviewHtml(h, d, !!failed);  // (what is known of it, the error above)
  else if (app.runTab === 'points') body = pointsTabHtml();  // (its own answer: not of the plan)
  else if (app.runTab === 'point') body = pointTabHtml();  // (a data point's tab: its own answer too)
  else if (app.runTab === 'jobs') body = jobsTabHtml();  // (its jobs: their own answer)
  else if (failed && app.runTab !== 'settings') body = failedHtml(failed, 'studies');
  else if (!d && app.runTab !== 'settings' && !(app.runTab === 'verify' && h.codes)) body = loadingHtml({builds: 'the builds', verify: ''}[app.runTab] ?? 'the values');  // (one sign: said once)
  else if (app.runTab === 'builds') body = (multiB => `${buildsBarHtml(d)}<table class="runs blist" data-cards="mark line"><tr><th>${(n => n ? `<input type="checkbox" data-bsel-all ${d.builds.filter(b => bOn(b) && needsBuild(b)).every(b => runBuildSel.has(bselKey(b))) ? 'checked' : ''} title="tick all ${n} that are not built (or untick all)">` : '')(d.builds.filter(b => bOn(b) && needsBuild(b)).length)}</th>${multiB ? '<th>code</th>' : ''}<th data-lt>${onFilter(d.builds, 'builds')}</th><th data-l="changes">changes to the build</th><th>state</th><th class="num">runs</th><th></th></tr>${d.builds.filter(bOn).map(b => {
    const id = ((b.active || [])[0] || b.last || {}).id;  // (its log, scripts, diagnostics: in the Builds view)
    return `<tr><td>${b.state === 'error' ? '' : `<input type="checkbox" data-bsel="${esc(bselKey(b))}" aria-label="${esc(`build ${cT(b.code || d.code)}:${b.variant} on ${tT(b.target)}${b.params ? ', ' + b.params : ''}`)}" ${runBuildSel.has(bselKey(b)) ? 'checked' : ''} title="Build: only the builds ticked here${needsBuild(b) ? '' : ` (this one is ${esc(b.state)}: Build leaves it)`}">`}</td>${multiB ? `<td class="mono">${esc(cT(b.code || d.code))}</td>` : ''}<td>${esc(tT(b.target))}</td><td class="mono">${esc(b.params)}</td><td>${buildBadge(b.state, b.code || d.code, b.target, b.variant, b.reasons)} ${buildInfo(b)}</td><td class="num">${b.runs}</td>
      <td>${id ? `<a href="#/build/${id}" title="Build ${id} in the Builds view: its log, scripts and diagnostics">build ${id} →</a>` : ''}</td></tr>`;
  }).join('') || `<tr><td colspan="${multiB ? 7 : 6}" class="meta">none</td></tr>`}</table>`)((d.codes || []).length > 1);
  else if (app.runTab === 'verify') body = verifyHtml(d || h);
  else if (app.runTab === 'results') body = resultsTable(d);
  else if (app.runTab === 'process') body = postHtml();
  else if (app.runTab === 'plot') body = plotTabHtml();
  const done = h.done || Array.isArray(runList) && runList.some(x => x.name === h.name && x.done);
  return `<div class="detail sv">
    ${headHtml(h, d, {done, failed: !!failed})}
    ${d && DATA_TABS.includes(app.runTab) ? `<div class="batchbar" id="databar">${dataBarHtml(d)}</div>` : ''}${body === null ? formHtml(false) : app.runTab === 'overview' ? `<div id="ov">${body}</div>` : app.runTab === 'points' ? `<div id="pg">${body}</div>` : app.runTab === 'point' ? `<div id="ptv">${body}</div>` : app.runTab === 'jobs' ? `<div id="jt">${body}</div>` : !d && (failed || app.runTab !== 'verify') ? `<div class="wait">${body}</div>` : app.runTab === 'process' ? `<div id="pp">${body}</div>` : app.runTab === 'plot' ? `<div id="pl">${body}</div>` : app.runTab === 'builds' ? `<div id="bt">${body}</div>` : `<div class="wrap" style="max-height:60vh;overflow:auto">${body}</div>`}
    </div>`;
}
// (a study whose study.toml did not convert to data points at the start: why, what to do)
const notConvertedHtml = () => `<div class="banner err" style="margin-top:8px">This study is not converted to data points yet: its study.toml did not convert at the start (<b>Convert…</b> shows why). Put it right here in Settings, then Convert… (or restart shipyard).</div>`;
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

  setInterval(() => document.querySelectorAll('[data-since]').forEach(e => { e.textContent = (t => e.dataset.post == null ? t : `${t} · ${e.dataset.post}`)((e.dataset.took == null ? fmtSecs : fmtTook)(Date.now() / 1000 - +e.dataset.since)); }), 1000);
}

// a run's state: 'new' (not run yet) a hollow 'to run' (a cancelled one keeps its filled grey); of the run x, some of its job
// steps failed, not all (mixedSteps): 'partially completed', half red, half green, its title its true state (attrs: in its
// view's head, a click on it opens its failed steps)
export const runBadge = (s, x = null, attrs = '') => mixedSteps(x) ? mixedBadge(x, attrs)
  : `<span class="badge ${cls(s)}${s === 'new' ? ' hollow' : ''}">${esc(runStateLabel(s))}</span>`;
const mixedBadge = (x, attrs = '') => `<span class="badge ${cls(x.state)} mixed"${attrs} title="${esc(mixedTip(x) + (attrs ? '\n(a click: the steps that failed)' : ''))}"><i>partially</i> <i>completed</i></span>`;
// the tab Builds: its machine select is the study's "on" (what the actions act on: they show that)
function onFilter(items, what) {
  const counts = {};
  for (const x of items) counts[x.target] = (counts[x.target] || 0) + 1;
  if (app.runOn && !counts[app.runOn]) counts[app.runOn] = 0;  // (the machine chosen has none of those shown: still the one chosen)
  return targetFilter(`data-onfilter title="show the ${what} of one machine only; Build, Cancel and Delete… then act on it only (said beside them)"`, counts, app.runOn, 'machine');
}
// a target column's header: a select of the targets (with how many runs each), showing only the runs of one
export function targetFilter(attr, counts, cur, label) {
  const ts = Object.keys(counts), all = ts.reduce((a, t) => a + counts[t], 0);
  if (ts.length < 2) return label;
  return `<select ${attr} class="tfilter" aria-label="${esc(label)}"${attr.includes('title=') ? '' : ` title="show the runs of one ${esc(label)} only"`}>
    <option value="">${esc(label)}: all (${all})</option>${ts.map(t => `<option value="${esc(t)}" ${t === cur ? 'selected' : ''}>${esc(tT(t))} (${counts[t]})</option>`).join('')}</select>`;
}
// the results: the ended runs with their metrics (what the results table holds): completed, and those that did not
// complete with what they have (their state beside the repeat); a value missing: -. The current ones of the study's plan, as
// results.csv has them; of other data chosen (runs/data.js): as the server gives them, each with its Try or Run and version.
// A study of data points: always the server's (its attempts), each with its Run and a link to its attempt
function resultsTable(d) {
  const pts = isPoints(d), cur = isCurrent(), own = !cur || pts, R = app.runRes, unit = pts ? 'attempt' : 'run';
  if (own && (!R || R.name !== d.name || !(R.out || R.failed))) return loadingHtml();
  if (own && R.failed) return failedHtml(R.failed, 'results');
  const ended = own ? resultRows(d, R.out.rows) : [...d.runs, ...(d.gone || [])].flatMap(pointsOf).flatMap(eachOf).filter(r => r.run && RUN_ENDED.includes(r.run.state)), warmup = hasWarm(d);
  const left = cur && !pts ? leftOutText(d.left) : '';  // (the data points Current leaves out)
  const all = cur && !pts ? ended.filter(r => !oldWhy(r).length) : ended;
  const inRes = all.filter(r => r.in !== false && repsOk(r, warmup)), once = rs => new Set(rs.map(r => `${r.run.id}\u0000${r.slug}`)).size, out = once(all.filter(r => r.in === false));  // (once: the runs, not a row for each Nf)
  const nWarm = warmup && !repsOk({warm: true}, warmup) ? new Set(all.filter(r => r.in !== false && isWarm(r)).map(r => r.run.id)).size : 0;
  const counts = {};
  for (const t of new Set(inRes.map(r => r.target))) counts[t] = once(inRes.filter(r => r.target === t));
  const on = counts[app.runResTarget] ? app.runResTarget : '', done = on ? inRes.filter(r => r.target === on) : inRes;
  const dl = (cur && !pts ? d.downloads || [] : ended.length ? R.out.downloads : []).map(n => `<a href="/api/study/${encodeURIComponent(d.name)}/download/${n}${cur ? '' : `?data=${encodeURIComponent(R.data)}`}" download><button class="small" tabindex="-1" title="${n === 'results.zip' ? 'The tables, with the files kept whole (files/)' : n}${cur ? '' : ', of the runs chosen'}">Download ${n}</button></a>`).join(' ');
  const head = `<div class="row" style="margin:8px 0">${dl || (cur ? '<span class="meta">no results.csv yet</span>' : '')}${warmup ? `<span style="margin-left:auto" class="row">${repsHtml(warmup)}</span>` : ''}${nWarm ? `<span class="meta">${nWarm} warm-up ${unit}${nWarm > 1 ? 's' : ''} not shown</span>` : ''}${out ? `<span class="meta">${out} completed ${unit}${out > 1 ? 's' : ''} left out (Post-process → Runs)</span>` : ''}</div>`;
  if (!done.length) return head + `<p class="meta" style="padding:8px">${all.length ? (all.some(r => r.in !== false) ? `None ${repsText().replace(/^without/, 'with')}: see the boxes above.` : `Every completed ${unit} is left out (Post-process → Runs).`) : !cur ? `No ${unit} that ended is one of these (Data above).` : left ? `No current completed runs: ${left}.` : pts ? 'No repeat collected yet (Data points).' : 'No completed runs yet.'}</p>`;
  const names = [...new Set([...(Object.keys(d.axes).length ? Object.keys(d.axes) : shownNames(Object.keys(done[0].values))), ...((own ? R.out.by : d.by) || [])])];  // (by: a result for each Nf)
  // (of other runs than Current also what else they have: not the paths of the outputs kept, those are in results.csv)
  const path = v => [v].flat().every(x => typeof x === 'string' && x.startsWith('files/'));
  const filed = new Set(pts ? inRes.flatMap(r => Object.entries(r.run.metrics || {}).filter(([, v]) => path(v)).map(([m]) => m)) : []);  // (a study of data points: not the files kept, by their path, its outputs being among its columns)
  const metrics = [...new Set([...d.metrics, ...inRes.flatMap(r => Object.entries(r.run.metrics || {}).filter(([, v]) => !own || !path(v)).map(([m]) => m))])].filter(m => !filed.has(m));
  return head + `<table class="runs"><tr><th>${targetFilter('data-resfilter', counts, on, 'target')}</th>${names.map(n => `<th>${esc(valueTitle(n))}</th>`).join('')}<th>rep</th>${own ? `<th>of</th><th>version</th>` : ''}<th class="num">elapsed</th><th class="num">node-h</th>${metrics.map(m => `<th class="num" title="${esc(m)}">${esc(colName(m))}${unitOf(m) ? `<br><span class="meta">${esc(unitOf(m))}</span>` : ''}</th>`).join('')}</tr>
    ${done.map(r => `<tr><td>${esc(tT(r.target))}</td>${names.map(n => `<td class="mono">${esc(r.values[n] === undefined ? '' : valText(shownVal(n, r.values[n])))}</td>`).join('')}<td data-sort="${r.rep ?? ''}" style="white-space:nowrap">${pts ? attLink(d, r) : repText(r)}${warmBadge(r)}${pts ? ptNow(r) : nowBadges(r)}${r.run.state !== 'completed' || mixedSteps(r.run) ? ' ' + runBadge(r.run.state, r.run) : ''}</td>
      ${!own ? '' : `<td data-sort="${r.run.batch ?? ''}" style="white-space:nowrap">${pts ? collectLink(d, r.run.batch) : batchLink(d, batchOf(d, r.run))}</td><td data-sort="${r.version ?? ''}">${r.version ? `v${r.version}${(n => n ? ` <span class="meta">“${esc(n)}”</span>` : '')(((d.versions || {}).names || {})[r.version])}` : ''}</td>`}<td class="num">${fmtSecs(r.run.elapsed) || '-'}</td><td class="num">${r.run.node_hours == null ? '-' : fmtH(r.run.node_hours)}</td>${metrics.map(m => `${(v => v === undefined || v === null || v === '' ? `<td class="num meta" title="${esc(missingWhy(r, m))}">-</td>` : `<td class="num mono">${esc(v)}</td>`)(r.run.metrics[m])}`).join('')}</tr>`).join('')}</table>
    <p class="meta" style="padding:6px 8px">${cur ? `The results are in ${esc(shPath(d.results))}/: <code>results.csv</code> (rewritten as runs finish) and <code>files/</code> (the files kept whole).` : `Of the runs chosen (Data above): worked out when asked for, nothing is written; <code>results.csv</code> in ${esc(shPath(d.results))}/ has the current ones.`}</p>`;
}
// of a study of data points: a row's attempt (its repeat; a click: its data point's tab, it shown), its Run (Jobs), what it is now
const attLink = (d, r) => `<a href="${esc(formatRoute({view: 'runs', study: d.name, tab: 'point', point: ptTabKey(r.target, r.slug), att: r.run.id}))}" title="attempt #${r.run.id}: its data point's tab">${repText(r)}</a>`;
const collectLink = (d, id) => id == null ? '' : `<a href="${esc(formatRoute({view: 'runs', study: d.name, tab: 'jobs'}))}" title="Run #${id}: its jobs">#${id}</a>`;
const ptNow = r => (c => ['outdated', 'files missing'].includes(c) ? ' ' + pBadge(c) : c === 'not in the study' ? ` <span class="badge gone">${c}</span>` : c === 'accepted' ? ' <span class="badge" title="as current, though it differs from what it would run now">accepted</span>' : '')(r.run.current);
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
// A run of the plan as the rows of the results: itself, or (values in one run) one per point, with its values and metrics
export const pointsOf = r => r.run && r.run.points ? r.run.points.map(p => ({...r, slug: p.slug, values: {...r.values, ...p.values, ...(p.computed || {})}, in: p.in, rep: p.rep, warm: p.warm,
  run: {...r.run, metrics: p.metrics || {}, problems: p.problems || [], rows: p.rows}})) : [r];
// such a row as those of each of its results (a value with a result for each Nf): Nf among its values
const eachOf = r => r.run && r.run.rows ? r.run.rows.map(x => ({...r, values: {...r.values, ...x.by}, run: {...r.run, metrics: x.metrics}})) : [r];
// a run of the plan by its id: one of the study's now, or one no longer in it (d.gone)
export const runById = (d, id) => d ? [...(d.runs || []), ...(d.gone || [])].find(x => x.run && x.run.id === id) : undefined;
