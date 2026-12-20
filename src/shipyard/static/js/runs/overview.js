// A study's Overview, the tab it opens on: its description; what needs you of it (Needs attention's items, its settings'
// problems), its Tries and Runs under way; its builds and Verify, how it went on each machine, its Tries and Runs, its
// node-hours, what it is (folded); since you last looked: its events. Drawn at once from what is known (h: headNow), a grey bar
// (.ph) where what needs its plan (d) comes
import {WHO_SAID, eventAbout, eventIcon, eventLink} from '../lib/eventline.js';
import {isFailed} from '../lib/load.js';
import {buildT, cT, mT, tT} from '../lib/names.js';
import {mdBlock} from '../lib/md.js';
import {formatRoute} from '../lib/route.js';
import {api, esc, fmtH, fmtWhen, fmtWhenS, pathCopy, q, shPath} from '../lib/util.js';
import {state} from '../live.js';
import {estText} from '../underway.js';
import {batchLabel, countChips, countingText, machineBadge, machineText} from './chips.js';
import {nodeHours, runsN, studyRuns} from './facts.js';
import {attnOfStudy, batchNow, buildsSaid, goingOn, machineOf, sinceOf, targetShort, underWayOf, verifySaid} from './glance.js';
import {runGroupsText, runList} from './study.js';
import {verifyKnown} from './verify.js';
import {isPoints} from '../points/facts.js';
import {ovCollectsHtml, ovMachinesHtml, ovPointsText, ovRepeatsHtml} from '../points/overview.js';
const ph = w => `<span class="ph" style="width:${w}"></span>`;
const targetsIn = h => Array.isArray(h.targets) ? h.targets : [...new Set(Object.values(h.targets_of || {}).flatMap(o => Object.values(o).flat()))];  // (the list's entry; the head)
const TRIES_SHOWN = 5;
const route = (h, more) => formatRoute({view: 'runs', study: h.name, ...more});
export function studyOverviewHtml(h, d, failed = false) {
  const codes = (h.codes || [h.code]).filter(Boolean), pts = isPoints(h);  // (a study of data points: its repeats, Collects; points/overview.js)
  const what = pts ? ovPointsText(h) : d ? runsText(d) : '';
  return `${h.description ? `<div class="sdesc">${mdBlock(h.description)}</div>` : ''}
    <div class="ov"><div>
    ${attnHtmlOf(h, d)}
    ${pts ? `<h4>The repeats</h4>${ovRepeatsHtml()}` : `<h4>Under way now</h4>${d ? underHtmlOf(h, d) : `<p class="meta">${failed ? 'Its runs could not be loaded' : ph('40%')}</p>`}`}
    ${sinceHtmlOf(h)}
    </div><div>
    <h4>Builds and Verify</h4>${buildsLine(h, d, failed)}${verifyLine(h)}
    <h4>By machine</h4>${pts ? ovMachinesHtml() : bymHtml(h, d)}
    ${pts ? ovCollectsHtml(ovLog && ovLog.study === h.name && !ovLog.failed ? ovLog.seen_at : null) : d ? triesHtml(h, d) : ''}
    ${pts ? (ptHours(h) ? `<h4>Node-hours</h4><div class="meta">${esc(fmtH(ptHours(h)))} used</div>` : '') : d && hoursHtml(d) ? `<h4>Node-hours</h4><div class="meta">${hoursHtml(d)}</div>` : ''}
    <h4>The study</h4>
    <details class="about" data-k="about"><summary><b>${esc(codes.map(cT).join(', '))}</b> · ${targetsIn(h).length} target${targetsIn(h).length !== 1 ? 's' : ''}${what ? ` · ${what}` : ''}</summary>
      <div class="meta">${h.targets_of ? whatHtml(h) : ph('30%')} · ${what || (failed ? 'its runs could not be loaded' : ph('22em'))}${h.launcher ? ' · launcher ' + esc(h.launcher) : ''}</div>
      <div class="meta">commit: ${d ? pinsHtml(d) : failed ? esc(h.commit || '') : `<span class="mono">${ph('26em')}</span>`}</div>
      <div class="meta pathline">${h.results ? pathsHtml(h) : h.dir ? pathCopy(h.dir, 'the study\'s directory', 60) : ph('30%')}</div>
    </details></div></div>`;
}

// --- Needs attention: Activity's items of this study (GET /api/attention: the same everywhere, asked anew when the state's
// stamp changes), its settings' problems first
let ovAttn = null, ovStamp = null, ovShown = new Map();  // (the answer, or {failed}; the state's stamp it was asked at; the items drawn, of the study)
export async function loadOvAttn(force = false) {
  const stamp = state && state.attention ? state.attention.stamp : null;
  if (!force && ovAttn && !ovAttn.failed && stamp !== null && stamp === ovStamp) return;
  ovStamp = stamp;
  try { ovAttn = await api('/api/attention'); } catch (e) { ovAttn = {failed: e}; }
}
export const ovAttnTag = () => ovAttn && (ovAttn.failed ? 'failed' : ovAttn.stamp);  // (drawn anew when it changes)
export const ovAttnItem = key => ovShown.get(key);  // (as drawn: the builds done, those of the study)
const ATTN_MARK = {failed: ['✕', 'err'], build: ['✕', 'err'], machine: ['✕', 'err'], done: ['✓', 'ok'], builds: ['✓', 'ok'], stuck: ['◷', 'info'], outdated: ['⚠', 'warn'], fetch: ['↓', 'info']};
const ACT_TIP = {open: 'Runs with it in sight (looked at then)', again: 'Each run that failed once more: a new Try (the runs there are stay; asks first)', log: 'Its log',
  plan: 'Runs: the outdated ones say what changed', fetch: 'What is missing and whether it is on the machine, then Fetch', verify: 'The tab Verify',
  connect: 'Connect the machine (one that asks for a password or MFA: shipyard connect in a terminal)', looked: 'All of them looked at: out of this list'};
function attnHtmlOf(h, d) {
  const probs = d && d.problems && d.problems.length ? [`<li><span class="mk err" aria-hidden="true">✕</span><span class="tx">${d.problems.length} problem${d.problems.length > 1 ? 's' : ''} in its settings (said above, each a link to its field): Try and Run refuse until ${d.problems.length > 1 ? 'they are' : 'it is'} put right</span><span class="acts"><button type="button" class="small" data-rtab="settings" title="Its settings">Settings</button></span></li>`] : [];
  if (!ovAttn || ovAttn.failed) return `<h4>Needs attention${probs.length ? ` <span class="meta">${probs.length}</span>` : ''}</h4>${probs.length ? `<ul class="att">${probs.join('')}</ul>` : ''}`
    + (ovAttn ? `<p class="bad">${esc(ovAttn.failed.message)}</p>` : '<p class="meta pulse" role="status">loading…</p>');
  const items = attnOfStudy(ovAttn.items, h.name, {codes: (h.codes || [h.code]).filter(Boolean), targets: d ? d.all_targets || [...new Set(d.runs.map(r => r.target))] : targetsIn(h), going: d ? goingOn(d) : null});
  ovShown = new Map(items.map(x => [x.item, x]));
  const all = [...probs, ...items.map(attnLine)];
  return `<h4>Needs attention${all.length ? ` <span class="meta">${all.length}</span>` : ''}</h4>`
    + (all.length ? `<ul class="att">${all.join('')}</ul>` : '<p class="meta">Nothing needs you.</p>')
    + (ovAttn.unknown.includes(h.name) ? '<p class="meta">Its outdated runs and files to fetch: not worked out yet</p>' : '');
}
// an item: its mark, what it says (its Try or Run a link to its runs; a build's or machine's: whose), its buttons
function attnLine(x) {
  const [mk, c] = x.kind === 'verify' ? ['!', x.red ? 'err' : 'warn'] : ATTN_MARK[x.kind] || ['•', ''];
  const text = esc(x.text).replace(/^((?:Try|Run) )?#\d+/, m => x.href ? `<a href="${esc(x.href)}" title="Its runs">${m}</a>` : m);
  const whose = ['build', 'builds', 'machine'].includes(x.kind) && x.title ? `${esc(x.title)}: ` : '';
  return `<li data-ovitem="${esc(x.item)}"><span class="mk ${c}" aria-hidden="true">${mk}</span><span class="tx">${whose}${text}</span><span class="acts">${x.acts.map(a => `<button type="button" class="small" data-ovattn="${esc(a.act)}" title="${esc(ACT_TIP[a.act] || '')}">${esc(a.label)}</button>`).join('')}</span></li>`;
}

// --- Since you last looked: the study's events (GET /api/activity of it), newest first; those since where you left off (the
// log's or the study's own mark) above its line, the new ones bold, a few seen before under it; Mark as seen. Seen once the
// Overview was shown: marked when it is left (nav.js ovLeft), so what was new stays bold while it is read
const SINCE_ASKED = 30;
let ovLog = null, ovWant = null;  // ({study, events, more, newest, left_off, mark, seen_at}, or {study, failed}; the study last asked of)
const ovUpto = () => Math.max(ovLog.left_off || 0, ovLog.mark || 0, (state && state.events && state.events.left_off) || 0);
// asked when the Overview is shown, then when the log has more (its newest), or the study's count of new ones is not what it shows
// (seen elsewhere meanwhile)
export async function loadOvLog(name, force = false) {
  const ev = state && state.events, had = ovLog && ovLog.study === name && !ovLog.failed ? ovLog : null;
  if (!force && had && (!ev || ev.newest <= had.newest) && !countMoved(had)) return;
  ovWant = name;
  let r;
  try { r = {study: name, ...await api('/api/activity?' + q({kind: 'study', subject: name, limit: SINCE_ASKED}))}; } catch (e) { r = {study: name, failed: e}; }
  if (ovWant === name) ovLog = r;
}
function countMoved(L) {
  if (!state || !state.unread) return false;
  const n = (state.unread.study || {})[L.study] || 0, s = sinceOf(L.events, ovUpto());
  return n !== s.fresh && !(L.more && s.above.length === L.events.length);
}
export const ovLogTag = () => ovLog && (ovLog.failed ? 'failed' : `${ovLog.study}:${ovLog.newest}:${ovUpto()}`);
export const ovLogNewest = name => ovLog && ovLog.study === name && !ovLog.failed ? ovLog.newest : null;  // (what the Overview shows is seen up to)
export function ovLogMarked(name, upto) {  // (said to the server: seen up to upto, now)
  if (ovLog && ovLog.study === name && !ovLog.failed) ovLog = {...ovLog, mark: Math.max(ovLog.mark || 0, upto), seen_at: Date.now() / 1000};
}
const evWhen = t =>  // (today: its time)
  new Date(t * 1000).toDateString() === new Date().toDateString() ? new Date(t * 1000).toLocaleTimeString(undefined, {hour: '2-digit', minute: '2-digit'}) : fmtWhen(t);
function sinceLine(e, name, upto) {
  const [href, label] = eventLink(e), text = esc(e.summary), fresh = e.id > upto && e.who !== 'you', about = eventAbout(e, 'study', name);
  return `<li class="ev ev-${e.group}${fresh ? ' unread' : ''}" data-ev="${e.id}" title="${esc(`${WHO_SAID[e.who] || ''}, ${fmtWhenS(e.at)}`)}"><span class="evmark" aria-hidden="true">${esc(eventIcon(e))}</span>`
    + `<span class="meta evt">${esc(evWhen(e.at))}</span><span class="evs">${about ? `<span class="evabout">${esc(about)}</span>` : ''}${href ? `<a href="${esc(href)}" title="${esc(label ? `Open ${label}` : 'Open it')}">${text}</a>` : text}</span></li>`;
}
function sinceHtmlOf(h) {
  const head = (more = '') => `<h4>Since you last looked${more}</h4>`;
  if (!ovLog || ovLog.study !== h.name) return head() + '<p class="meta pulse" role="status">loading…</p>';
  if (ovLog.failed) return head() + `<p class="bad">${esc(ovLog.failed.message)}</p>`;
  const upto = ovUpto(), {above, fresh, before} = sinceOf(ovLog.events, upto), ul = xs => `<ul class="evlog ovlog">${xs.map(e => sinceLine(e, h.name, upto)).join('')}</ul>`;
  const when = ovLog.seen_at ? ` <span class="meta" title="When you last looked at it (its Overview, or Activity's Mark all as seen)">${esc(fmtWhen(ovLog.seen_at))}</span>` : '';
  const mark = fresh ? '<span class="r"><button type="button" class="small" data-ovseen title="What is new here seen: no longer bold, its count beside the study gone (in every browser; leaving the Overview does so too)">Mark as seen</button></span>' : '';
  const hist = `<p class="meta ovhist"><a href="${esc(route(h, {tab: 'settings'}))}" data-ovhist title="Settings → History: each of its versions, what was done and what came of it">All of the study's history →</a></p>`;
  if (!ovLog.events.length) return head(when) + '<p class="meta">Nothing in its log yet: what you do with it and what comes of it is written there.</p>' + hist;
  return head(when + mark) + (above.length ? ul(above) : '<p class="meta">Nothing since you last looked.</p>')
    + (above.length && before.length ? '<p class="leftoff" role="separator"><span>where you left off</span></p>' : '') + (before.length ? ul(before) : '') + hist;
}

// --- Under way now: each Try and Run with a run under way, how far (ended of all), a link to its runs
function underHtmlOf(h, d) {
  const xs = underWayOf(d);
  if (!xs.length) return '<p class="meta">Nothing under way.</p>';
  return xs.map(x => {
    const name = x.id == null ? 'Runs of before' : `${x.kind === 'try' ? 'Try' : 'Run'} #${x.id}`, pct = x.n ? Math.round(100 * x.ended / x.n) : 0;
    const said = [x.id == null ? `${runsN(x.n)} in no Try or Run` : `${x.ended} of ${x.n} ended`, x.running && `${x.running} running`,
      x.pending && `${x.pending} pending${x.est ? `, start ~${estText(x.est)}` : ''}`, x.waiting && `${x.waiting} waiting`,
      runsWhere(d, x.targets)].filter(Boolean).join(' · ');
    return `<div class="uw"><a href="${esc(route(h, {tab: 'runs', ...(x.id != null ? {batch: x.id} : {})}))}" title="Its runs"><b>${name}</b></a><div class="pbar" role="progressbar" aria-label="${esc(name)}: ${x.ended} of ${x.n} ended" aria-valuenow="${pct}"><div style="width:${pct}%"></div></div><span class="meta" title="${esc(said)}">${esc(said)}</span></div>`;
  }).join('');
}

// where runs (ts, of the study d) are: of one machine, it and its environments by their short names among the study's (jureca
// epyc7742); else how many machines
function runsWhere(d, ts) {
  const ms = new Set(ts.map(machineOf)), short = targetShort([...new Set([...Object.keys(d.machines || {}), ...ts])]);
  return ms.size > 1 ? `${ms.size} machines` : [mT([...ms][0]), ts.map(t => short[t]).filter(Boolean).join(', ')].filter(Boolean).join(' ');
}

// --- Builds and Verify: a line each, a link to the tab
function buildsLine(h, d, failed) {
  const head = `<a href="${esc(route(h, {tab: 'builds'}))}">Builds</a>`;
  if (!d) return `<div class="bv">${head}<span class="meta">${failed ? '' : ph('10em')}</span></div>`;
  const s = buildsSaid(d.builds || []), b = (c, t, tip = '') => `<span class="badge ${c}"${tip ? ` title="${esc(tip)}"` : ''}>${t}</span>`;
  const why = [...new Set((d.builds || []).filter(x => x.state !== 'up to date').flatMap(x => x.reasons || []))].slice(0, 3);
  const parts = [s.building && b('s-running', `building ${s.building}`), s.failed && b('s-failed', `${s.failed} failed`), s.error && b('s-failed', `${s.error} with a config error`),
    s.stale && b('s-stale', `${s.stale} not up to date`, 'Build builds them (in the tab Builds), Run… builds what it needs first'), !s.n ? '<span class="meta">none yet</span>'
      : s.ok === s.n && b('s-up-to-date', `✓ ${s.n} built`, 'Everything the runs need is built')].filter(Boolean);
  return `<div class="bv">${head}<span>${parts.join(' ')}${why.length && (s.stale || s.failed) ? ` <span class="meta">${esc(why.map(String).join(', '))}</span>` : ''}</span></div>`;
}
function verifyLine(h) {
  const head = `<a href="${esc(route(h, {tab: 'verify'}))}">Verify</a>`, v = verifyKnown();
  if (!v) return `<div class="bv">${head}<span class="meta">${ph('10em')}</span></div>`;
  if (isFailed(v)) return `<div class="bv">${head}<span class="meta">could not be asked: ${esc(v.failed.message)}</span></div>`;
  const s = verifySaid(v.units || []), b = (c, t) => `<span class="badge ${c}">${t}</span>`;
  const parts = !s.n ? ['<span class="meta">nothing to verify</span>'] : [s.verified && b('s-verified', `✓ ${s.verified} verified`), s.failed && b('s-failed', `${s.failed} failed`),
    s.outdated && b('s-outdated', `${s.outdated} outdated`), s.not && b('s-not-verified', `${s.not} not verified`), s.offline && `<span class="meta">${s.offline} not connected</span>`].filter(Boolean);
  return `<div class="bv">${head}<span>${parts.join(' ')}</span></div>`;
}

// --- By machine: its targets under each machine by their short names, how the study went there (since something ran): a
// click on the name: Runs, that one only; on how it went: the run that says so
function bymHtml(h, d) {
  const ts = d ? Object.keys(d.machines || {}) : targetsIn(h);
  if (!ts.length) return `<p class="meta">${d ? 'No machine' : ph('30%')}</p>`;
  const short = targetShort(ts), by = new Map(), ran = d && (d.runs.some(r => r.run) || (d.gone || []).length);
  for (const t of ts) { const m = machineOf(t); if (!by.has(m)) by.set(m, []); by.get(m).push(t); }
  const one = t => {
    const m = d && d.machines[t], label = esc(short[t] || mT(machineOf(t)));
    if (!d) return `<span class="bymt">${label} <span class="badge phb"></span></span>`;
    const how = !ran ? '' : m.run ? `<a href="${esc(route(h, {run: m.run}))}" title="${esc(machineText(m) + '\nopen that run')}">${machineBadge(m)}</a>` : machineBadge(m);
    return `<span class="bymt"><a href="${esc(route(h, {tab: 'runs'}))}" data-ovon="${esc(t)}" title="${esc(`${tT(t)}\n(a click: Runs, this machine only)`)}">${label}</a> ${how}</span>`;
  };
  return `<table class="bym">${[...by].map(([m, xs]) => `<tr><td>${esc(mT(m))}</td><td>${xs.map(one).join('')}</td></tr>`).join('')}</table>`;
}

// --- Tries and Runs: the newest few, each a link to its runs; all of them: Runs, its Show
function triesHtml(h, d) {
  const bs = d.batches || [];
  const all = bs.length > TRIES_SHOWN ? `<span class="r"><a href="${esc(route(h, {tab: 'runs'}))}" title="Runs: Show chooses one">all ${bs.length} →</a></span>` : '';
  return `<h4>Tries and Runs${bs.length ? ` <span class="meta">${bs.length}</span>` : ''}${all}</h4>`
    + (bs.length ? bs.slice(0, TRIES_SHOWN).map(b => (x => `<div class="bl"><a href="${esc(route(h, {tab: 'runs', batch: b.id}))}" title="${esc(batchLabel(b) + '\nits runs only')}"><b>${b.kind === 'try' ? 'Try' : 'Run'} #${b.id}</b></a> · <span title="${esc(x.targets.map(tT).join('\n'))}">${esc(runsWhere(d, x.targets))}</span>${x.n > 1 ? ` · ${runsN(x.n)}` : ''} ${countChips(x.counts, {small: true})} <span class="meta">· ${esc(fmtWhen(b.created))}${b.note ? ` · “${esc(b.note)}”` : ''}${b.counts ? '' : ` · does not count${esc(countingText(b))}`}</span></div>`)(batchNow(d, b.id))).join('')
      : '<p class="meta">None yet: Try… or Run… makes one.</p>');
}

// (a study of data points: the node-hours its attempts used, of its summary in the list of studies)
const ptHours = h => ((Array.isArray(runList) && runList.find(s => s.name === h.name)) || {}).node_hours || 0;
const runsText = d => `${runsN(studyRuns(d))} (${d.repeats} repeat${d.repeats > 1 ? 's' : ''}${d.warmup ? `, the first ${d.warmup > 1 ? d.warmup + ' ' : ''}warm-up` : ''}) in ${d.arrays} job array${d.arrays !== 1 ? 's' : ''}`;
const whatHtml = h => `${(h.codes || [h.code]).length > 1 ? `codes ${esc(h.codes.map(cT).join(', '))} (${(h.run_groups || []).length ? runGroupsText(h) : 'a run of each'}) · targets ${esc([...new Set(Object.values(h.targets_of).flatMap(o => Object.values(o).flat()))].map(tT).join(', '))}` : `${esc(cT(h.code))} · targets ${esc(Object.entries(h.targets).map(([v, ts]) => (Object.keys(h.targets).length > 1 || v !== 'default' ? v + ': ' : '') + ts.map(tT).join(', ')).join(' · '))}${(h.run_groups || []).length ? ' (' + runGroupsText(h) + ')' : ''}`}`;
const pathsHtml = h => `${pathCopy(h.dir, 'the study\'s directory', 60)} → ${h.results === h.dir + '/results' ? `<span class="mono" title="the results directory: ${esc(shPath(h.results))}">results/</span>` : 'results ' + pathCopy(h.results, 'the results directory', 60)}`;
// the commits it builds: pinned, or what it follows
const pinsHtml = d => Object.entries(d.pins).map(([k, p]) => `${(d.codes || []).length > 1 ? esc(buildT(k)) : esc(cT(d.code)) + ':' + esc(k)} ${p.error ? `<span class="cellerr">${esc(p.error)}</span>` : `<span class="mono">${esc((p.sha || '').slice(0, 12))}</span>${p.pinned && p.now ? ` (pinned; <span title="${esc(`the clone is at ${p.now.slice(0, 12)} now${p.subject ? ': ' + p.subject : ''}; Run… (or Build) can build that one instead`)}">the clone has moved on: <span class="mono">${esc(p.now.slice(0, 12))}</span></span>)` : p.pinned ? ' (pinned)' : d.commit === 'pin' ? ' (pinned on Build or Run)' : k.includes('@') ? ' (follows the branch)' : ' (follows the clone)'}`}`).join(', ') || esc(d.commit);
// the node-hours: of what is to run, and used, a line each; '' while there are none
function hoursHtml(d) {
  const {toRun, used} = nodeHours(d);
  const of = (what, by, pre) => Object.keys(by).length ? `${what} ${Object.entries(by).map(([m, h]) => `${esc(fmtH(h, pre))} on ${esc(mT(m))}`).join(', ')}` : '';
  const parts = [of('to run', toRun, '~'), of('used', used)].filter(Boolean);
  return parts.length ? `<span title="to run: the estimate (time limit × nodes) of the runs Run would submit; used: by the runs there are (elapsed × nodes)">${parts.join('<br>')}</span>` : '';
}
