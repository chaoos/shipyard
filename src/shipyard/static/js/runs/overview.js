// A study's Overview, the tab it opens on: its description; what needs you of it (Needs attention's items, its settings'
// problems), its repeats and what is under way; its builds and Verify, how it went on each machine, its Runs, its
// node-hours, what it takes on disk (storage.js), what it is (folded); since you last looked: its events (points/overview.js: the parts of data points). Drawn at once from what is known (h: headNow), a grey bar
// (.ph) where what needs its plan (d) comes
import {WHO_SAID, eventAbout, eventIcon, eventLink} from '../lib/eventline.js';
import {isFailed} from '../lib/load.js';
import {buildT, cT, tT} from '../lib/names.js';
import {mdBlock} from '../lib/md.js';
import {isPhone} from '../lib/phone.js';
import {formatRoute} from '../lib/route.js';
import {api, esc, fmtH, fmtWhen, fmtWhenS, pathCopy, q, shPath} from '../lib/util.js';
import {state} from '../live.js';
import {attnOfStudy, buildsSaid, goingOn, sinceOf, verifySaid} from './glance.js';
import {ovStorageHtml} from './storage.js';
import {runList} from './study.js';
import {verifyKnown} from './verify.js';
import {CONVERTED_BTN, convSeen} from './convert.js';
import {ovCollectsHtml, ovMachinesHtml, ovPointsText, ovRepeatsHtml} from '../points/overview.js';
const ph = w => `<span class="ph" style="width:${w}"></span>`;
const targetsIn = h => Array.isArray(h.targets) ? h.targets : [...new Set(Object.values(h.targets_of || {}).flatMap(o => Object.values(o).flat()))];  // (the list's entry; the head)
const route = (h, more) => formatRoute({view: 'runs', study: h.name, ...more});
export function studyOverviewHtml(h, d, failed = false) {
  const codes = (h.codes || [h.code]).filter(Boolean), what = ovPointsText(h), hours = ptHours(h), hoursBy = Object.entries(ptSummary(h).node_hours_by || {});
  const reps = `<h4>The repeats</h4>${ovRepeatsHtml()}`, first = isPhone();  // (a phone: how it stands before what it is about)
  return `${first ? reps : ''}${h.description ? `<div class="sdesc">${mdBlock(h.description)}</div>` : ''}
    <div class="ov"><div>
    ${attnHtmlOf(h, d)}
    ${first ? '' : reps}
    ${sinceHtmlOf(h)}
    </div><div>
    <h4>Builds and Verify</h4>${buildsLine(h, d, failed)}${verifyLine(h)}
    <h4>By machine</h4>${ovMachinesHtml()}
    ${ovCollectsHtml(ovLog && ovLog.study === h.name && !ovLog.failed ? ovLog.seen_at : null)}
    ${hours ? `<h4>Node-hours</h4>${hoursBy.length ? `<table class="bym ptbyh">${hoursBy.map(([t, x]) => `<tr><td>${esc(tT(t))}</td><td class="num">${esc(fmtH(x))}</td></tr>`).join('')}${hoursBy.length > 1 ? `<tr class="sum"><td>in all</td><td class="num">${esc(fmtH(hours))}</td></tr>` : ''}</table>` : `<div class="meta">${esc(fmtH(hours))} used</div>`}` : ''}
    ${ovStorageHtml(h.name, !!hours)}
    <h4>The study</h4>
    <details class="about" data-k="about"><summary><b>${esc(codes.map(cT).join(', '))}</b> · ${targetsIn(h).length} target${targetsIn(h).length !== 1 ? 's' : ''}${what ? ` · ${what}` : ''}</summary>
      <div class="meta">${h.targets_of ? whatHtml(h) : ph('30%')} · ${what || (failed ? 'its data points could not be loaded' : ph('22em'))}${h.launcher ? ' · launcher ' + esc(h.launcher) : ''}</div>
      <div class="meta">commit: ${d ? pinsHtml(d) : failed ? esc(h.commit || '') : `<span class="mono">${ph('26em')}</span>`}</div>
      <div class="meta pathline">${h.results ? pathsHtml(h) : h.dir ? pathCopy(h.dir, 'the study\'s directory', 60) : ph('30%')}</div>
      ${h.converted != null ? `<div class="meta">converted from a study of runs (a job script): ${CONVERTED_BTN}</div>` : ''}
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
const ACT_TIP = {open: 'Data points with it chosen (looked at then)', run: 'Run… of the attempts that did not run: their repeats chosen, its plan first', log: 'Its log',
  plan: 'Data points: the outdated ones say what changed', fetch: 'What is missing and whether it is on the machine, then Fetch', verify: 'The tab Verify',
  connect: 'Connect the machine (one that asks for a password or MFA: shipyard connect in a terminal)', looked: 'All of them looked at: out of this list'};
function attnHtmlOf(h, d) {
  const conv = h.converted && !convSeen(h.name) ? [`<li data-ovitem="converted"><span class="mk warn" aria-hidden="true">⚠</span><span class="tx">Converted from a study of runs: the conversion said ${h.converted} problem${h.converted > 1 ? 's' : ''} to put right</span><span class="acts">${CONVERTED_BTN}</span></li>`] : [];
  const probs = [...conv, ...(d && d.problems && d.problems.length ? [`<li><span class="mk err" aria-hidden="true">✕</span><span class="tx">${d.problems.length} problem${d.problems.length > 1 ? 's' : ''} in its settings (said above, each a link to its field): Run… refuses until ${d.problems.length > 1 ? 'they are' : 'it is'} put right</span><span class="acts"><button type="button" class="small" data-rtab="settings" title="Its settings">Settings</button></span></li>`] : [])];
  if (!ovAttn || ovAttn.failed) return `<h4>Needs attention${probs.length ? ` <span class="meta">${probs.length}</span>` : ''}</h4>${probs.length ? `<ul class="att">${probs.join('')}</ul>` : ''}`
    + (ovAttn ? `<p class="bad">${esc(ovAttn.failed.message)}</p>` : '<p class="meta pulse" role="status">loading…</p>');
  const items = attnOfStudy(ovAttn.items, h.name, {codes: (h.codes || [h.code]).filter(Boolean), targets: d ? d.all_targets || [...new Set(d.runs.map(r => r.target))] : targetsIn(h), going: d ? goingOn(d) : null});
  ovShown = new Map(items.map(x => [x.item, x]));
  const all = [...probs, ...items.map(attnLine)];
  return `<h4>Needs attention${all.length ? ` <span class="meta">${all.length}</span>` : ''}</h4>`
    + (all.length ? `<ul class="att">${all.join('')}</ul>` : '<p class="meta">Nothing needs you.</p>')
    + (ovAttn.unknown.includes(h.name) ? '<p class="meta">Its outdated repeats and files to fetch: not worked out yet</p>' : '');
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

// (a study of data points: the node-hours its attempts used, of its summary in the list of studies; node_hours_by: of each
// machine and environment)
const ptSummary = h => (Array.isArray(runList) && runList.find(s => s.name === h.name)) || {};
const ptHours = h => ptSummary(h).node_hours || 0;
const whatHtml = h => `${(h.codes || [h.code]).length > 1 ? `codes ${esc(h.codes.map(cT).join(', '))} · targets ${esc([...new Set(Object.values(h.targets_of).flatMap(o => Object.values(o).flat()))].map(tT).join(', '))}` : `${esc(cT(h.code))} · targets ${esc(Object.entries(h.targets).map(([v, ts]) => (Object.keys(h.targets).length > 1 || v !== 'default' ? v + ': ' : '') + ts.map(tT).join(', ')).join(' · '))}`}`;
const pathsHtml = h => `${pathCopy(h.dir, 'the study\'s directory', 60)} → ${h.results === h.dir + '/results' ? `<span class="mono" title="the results directory: ${esc(shPath(h.results))}">results/</span>` : 'results ' + pathCopy(h.results, 'the results directory', 60)}`;
// the commits it builds: pinned, or what it follows
const pinsHtml = d => Object.entries(d.pins).map(([k, p]) => `${(d.codes || []).length > 1 ? esc(buildT(k)) : esc(cT(d.code)) + ':' + esc(k)} ${p.error ? `<span class="cellerr">${esc(p.error)}</span>` : `<span class="mono">${esc((p.sha || '').slice(0, 12))}</span>${p.pinned && p.now ? ` (pinned; <span title="${esc(`the clone is at ${p.now.slice(0, 12)} now${p.subject ? ': ' + p.subject : ''}; Run… (or Build) can build that one instead`)}">the clone has moved on: <span class="mono">${esc(p.now.slice(0, 12))}</span></span>)` : p.pinned ? ' (pinned)' : d.commit === 'pin' ? ' (pinned on Build or Run)' : k.includes('@') ? ' (follows the branch)' : ' (follows the clone)'}`}`).join(', ') || esc(d.commit);
