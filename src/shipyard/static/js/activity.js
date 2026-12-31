// Activity, the start page: what needs you (attention.js), what is under way now (underway.js), and since you last looked: the log of everything (GET
// /api/activity), newest first, by day, a line where you left off (the server's: the same in every browser and the CLI),
// Mark all as seen; of one study, machine or code and by who (the route's ?study= machine= code= who=), older ones on
// asking. Nothing configured yet: the first steps in its place. Opening it marks nothing by itself
import {app} from './app.js';
import {askAttn, attnHtml} from './attention.js';
import {WHO_SAID, eventIcon, eventLink} from './lib/eventline.js';
import {cT, inOrder, mT} from './lib/names.js';
import {paint} from './lib/paint.js';
import {isPhone} from './lib/phone.js';
import {toastError} from './lib/toast.js';
import {$, api, asBtn, esc, fmtWhenS, ico, q} from './lib/util.js';
import {state} from './live.js';
import {go, view} from './nav.js';
import {drawNotify} from './notify.js';
import {underHtml} from './underway.js';

let now = null, nowErr = null, nowAsked = false, nowAgain = false;  // (Under way now: the last answer, asked one at a time)
// the log as shown: {key (of its filter), events newest first, more (older ones there), newest (the log's), left_off}
let log = null, actErr = null, actAsked = false, actAgain = false;
let drawnKey = null, room = 0;  // (the filter the log was last drawn with; how high its place stays for another: filterTo)
const KIND_OF = {study: 'study', machine: 'machine', code: 'code'};
const WHO_CHIPS = [['', 'everyone', 'What you did, what came of it, what was noticed'], ['you', 'you', 'What you did'],
  ['shipyard', 'shipyard', 'What came of it: batches and builds that ended, Fetch, Verify, the connection'], ['outside', 'outside', 'Files changed or removed outside shipyard']];

// the filter of the route shown: the query asked, its key
const filt = () => app.actFilter || {study: '', machine: '', code: '', who: ''};
function filterQ() {
  const f = filt(), k = ['study', 'machine', 'code'].find(x => f[x]);
  return {...(k ? {kind: k, subject: f[k]} : {}), ...(f.who ? {who: f.who} : {})};
}
const actKey = () => JSON.stringify(filterQ());
const studyT = name => ((now && now.titles) || {})[name] || name;
// what an event is about, before its line: its icon and title of now ('' of none, or of the one filtered by)
function aboutHtml(e) {
  const f = filt();
  if (!e.subject || !KIND_OF[e.kind] || f[e.kind] === e.subject) return '';
  const t = e.kind === 'machine' ? mT(e.subject) : e.kind === 'code' ? cT(e.subject) : studyT(e.subject);
  return `<span class="evabout" title="${esc(`${e.kind} ${e.subject}`)}">${ico(e.kind)}${esc(t)}:</span> `;
}
const dayOf = t => new Date(t * 1000).toDateString();
function dayText(t) {
  const d = new Date(t * 1000), today = new Date(), y = new Date(today - 864e5);
  if (d.toDateString() === today.toDateString()) return 'Today';
  if (d.toDateString() === y.toDateString()) return 'Yesterday';
  return d.toLocaleDateString(undefined, {weekday: 'long', day: 'numeric', month: 'long', ...(d.getFullYear() !== today.getFullYear() ? {year: 'numeric'} : {})});
}
const clock = t => new Date(t * 1000).toLocaleTimeString(undefined, {hour: '2-digit', minute: '2-digit'});
const leftOff = () => Math.max(log ? log.left_off : 0, (state && state.events && state.events.left_off) || 0);
const evNew = e => e.id > leftOff() && e.who !== 'you';  // (your own actions are never news)
function evLine(e) {
  const [href, label] = eventLink(e), text = esc(e.summary);
  return `<li class="ev ev-${e.group}${evNew(e) ? ' unread' : ''}" data-ev="${e.id}" title="${esc(`${WHO_SAID[e.who] || ''}, ${fmtWhenS(e.at)}`)}">`
    + `<span class="evmark" aria-hidden="true">${esc(eventIcon(e))}</span><span class="meta evt">${esc(clock(e.at))}</span>`
    + `<span class="evs">${aboutHtml(e)}${href ? `<a href="${esc(href)}" title="${esc(label ? `Open ${label}` : 'Open it')}">${text}</a>` : text}${evNew(e) ? ' <span class="newmark">new</span>' : ''}</span></li>`;
}
// the events by day, the line where you left off before the first seen (none new: said at the top)
function actLogHtml() {
  if (actErr) return `<p class="bad">${esc(actErr.message)}</p>`;
  if (!log || log.key !== actKey()) return '<p class="meta pulse" role="status">loading…</p>';
  const evs = log.events, lo = leftOff();
  if (!evs.length) return `<p class="meta">${Object.keys(filterQ()).length ? 'Nothing of this in the log.' : 'Nothing in the log yet: what you do and what comes of it is written here.'}</p>`;
  let html = evs[0].id <= lo ? '<p class="meta leftoff" data-leftoff>Nothing new since you last looked.</p>' : '', day = null, open = false;
  for (const e of evs) {
    if (e.id <= lo && html.indexOf('data-leftoff') < 0) {
      if (open) html += '</ul>';
      html += '<p class="leftoff" data-leftoff role="separator"><span>where you left off</span></p>';
      open = false; day = null;
    }
    if (dayOf(e.at) !== day) {
      if (open) html += '</ul>';
      day = dayOf(e.at);
      html += `<h3 class="evday">${esc(dayText(e.at))}</h3><ul class="evlog">`;
      open = true;
    } else if (!open) { html += '<ul class="evlog">'; open = true; }
    html += evLine(e);
  }
  if (open) html += '</ul>';
  return html + (log.more ? `<p><a${asBtn()} data-actolder title="The events before these">older…</a></p>` : '');
}
// the filter: one study, machine or code (or all), and by whom
function filtHtml() {
  const f = filt(), k = ['study', 'machine', 'code'].find(x => f[x]) || '', cur = k ? `${k}:${f[k]}` : '';
  const titles = (state && state.titles) || {machines: {}, codes: {}}, studies = (now && now.titles) || {};
  const opt = (v, t) => `<option value="${esc(v)}"${v === cur ? ' selected' : ''}>${esc(t)}</option>`;
  const group = (label, kind, ids, t) => ids.length ? `<optgroup label="${label}">${ids.map(id => opt(`${kind}:${id}`, t(id))).join('')}</optgroup>` : '';
  const ids = o => inOrder(o, null).map(([id]) => id);
  const known = new Set([...Object.keys(studies).map(s => `study:${s}`), ...ids(titles.machines).map(m => `machine:${m}`), ...ids(titles.codes).map(c => `code:${c}`)]);
  return `<label class="actof">of <select data-actof aria-label="Of which study, machine or code">${opt('', 'everything')}${cur && !known.has(cur) ? opt(cur, `${k} ${f[k]}`) : ''}`
    + `${group('Studies', 'study', Object.keys(studies).sort((a, b) => studyT(a).localeCompare(studyT(b))), studyT)}${group('Machines', 'machine', ids(titles.machines), mT)}${group('Codes', 'code', ids(titles.codes), cT)}</select></label>`
    + `<span class="chips" data-keep="actwho" role="group" aria-label="by whom">${WHO_CHIPS.map(([w, label, tip]) => `<button type="button" class="chip${f.who === w ? ' on' : ''}" aria-pressed="${f.who === w}" data-actwho="${w}" title="${esc(tip)}">${label}</button>`).join('')}</span>`;
}
// nothing configured yet (no machine or no code; not a configuration that does not read): the first steps, as Builds says them
function firstHtml() {
  const t = (state && state.titles) || {machines: {}, codes: {}}, ms = Object.keys(t.machines || {}), cs = Object.keys(t.codes || {});
  if (!state || state.config_error || (ms.length && cs.length)) return '';
  const links = (kind, ids, tt) => ids.map(id => `<a href="#/config/${kind}/${esc(id)}">${esc(tt(id))}</a>`).join(', ');
  const step = (done, what, link) => `<li${done ? ' class="done"' : ''}>${done ? '✓ ' : ''}${what} — ${link}</li>`;
  return '<div class="banner info"><p>Nothing configured yet:</p><ol class="firststeps">'
    + step(ms.length, 'a machine: where builds run (this computer, or a host over ssh)', ms.length ? links('machines', ms, mT) : '<a href="#/config/machines/_new">Add a machine</a>')
    + step(cs.length, 'a code: a git clone and how to build it', cs.length ? links('codes', cs, cT) : ms.length ? '<a href="#/config/codes/_new">Add a code</a>' : '(after the machine)')
    + '</ol><p>Builds then shows each code × machine; a study runs a code on a machine.</p></div>';
}
// the view drawn with what is known (poll: a poll's, waits while one types or selects in it)
export function renderActivity({poll = false} = {}) {
  if (view !== 'activity') return;
  drawNotify();  // (the browser's permission may have changed meanwhile)
  const first = firstHtml(), key = actKey();
  if (key !== drawnKey) { drawnKey = key; $('#act-log-body').style.minHeight = room > 0 ? `${room}px` : ''; }
  $('#act-first').hidden = !first;
  paint($('#act-first'), first, {poll});
  paint($('#act-attn-body'), attnHtml(), {poll});
  paint($('#act-now-body'), underHtml(now, nowErr), {poll});
  paint($('#act-filt'), filtHtml(), {poll});
  paint($('#act-log-body'), actLogHtml(), {poll});
  const n = log && log.key === key ? log.events.filter(evNew).length : 0, newest = (state && state.events && state.events.newest) || (log ? log.newest : 0);
  $('#act-new').textContent = n ? `${n}${log.more && n === log.events.length ? '+' : ''} new` : '';
  $('#act-seen').hidden = !(newest > leftOff());
}
// Another filter. On a phone the page stays where it is, what was tapped under the finger: the log may be shorter then (loading…, a few
// events), its place is as high as it takes for that
function filterTo(f) {
  room = isPhone() ? Math.ceil(window.scrollY + innerHeight - document.documentElement.scrollHeight + $('#act-log-body').offsetHeight) + 1 : 0;
  go({...f, view: 'activity'}, {push: false});
  room = 0;
}
async function askNow() {
  if (nowAsked) { nowAgain = true; return; }
  nowAsked = true;
  try { now = await api('/api/active'); nowErr = null; } catch (e) { nowErr = e; }
  nowAsked = false;
  renderActivity({poll: true});
  if (nowAgain && view === 'activity') { nowAgain = false; askNow(); }
}
// the log: anew for another filter; else what is newer than the newest shown, put before it
async function askLog() {
  if (actAsked) { actAgain = true; return; }
  actAsked = true;
  const key = actKey(), fq = filterQ();
  const anew = async () => {
    const r = await api('/api/activity?' + q({...fq, limit: 100}));
    if (key === actKey()) log = {key, events: r.events, more: r.more, newest: r.newest, left_off: r.left_off};
  };
  try {
    if (!log || log.key !== key) await anew();
    else if (state && state.events && state.events.newest > log.newest) {
      const top = log.events.length ? log.events[0].id : 0, r = await api('/api/activity?' + q({...fq, since: top, limit: 1000}));
      if (r.more) await anew();  // (more than that since: from the top again)
      else if (log.key === key) log = {...log, events: [...r.events, ...log.events], newest: r.newest, left_off: r.left_off};
    }
    actErr = null;
  } catch (e) { actErr = e; }
  actAsked = false;
  renderActivity({poll: true});
  if (actAgain && view === 'activity') { actAgain = false; askLog(); }
}
async function older() {
  const key = log && log.key, oldest = log && log.events.length && log.events[log.events.length - 1].id;
  if (!oldest) return;
  let r;
  try { r = await api('/api/activity?' + q({...filterQ(), before: oldest, limit: 100})); } catch (e) { return toastError(e); }
  if (!log || log.key !== key) return;
  log = {...log, events: [...log.events, ...r.events.filter(e => e.id < oldest)], more: r.more};
  renderActivity();
}
// shown, or the state anew while it is: drawn with what is known, then asked
export function loadActivity() {
  if (view !== 'activity') return;
  renderActivity();
  askAttn(); askNow(); askLog();
}
async function markAll() {
  const b = $('#act-seen');
  b.classList.add('busy');
  try {
    const r = await api('/api/activity/seen', {id: (log && log.newest) || undefined});
    if (log) log.left_off = r.left_off;
    if (state && state.events) state.events.left_off = r.left_off;
  } catch (e) { toastError(e); }
  b.classList.remove('busy');
  renderActivity();
}
// the numbers beside Builds and Runs: what is under way, here (its heading focused)
function showUnderWay() {
  if (view !== 'activity' && !go({view: 'activity', ...filt()})) return;
  const h = $('#act-now-h');
  h.focus({preventScroll: true});
  h.scrollIntoView({block: 'nearest'});
}
export function wireActivity() {
  $('#nav-activity').insertAdjacentHTML('afterbegin', ico('activity'));
  $('#act-now-h').insertAdjacentHTML('afterbegin', ico('activity'));
  $('#act-log-h').insertAdjacentHTML('afterbegin', ico('recent'));
  for (const id of ['builds', 'run']) $('#nact-' + id).addEventListener('click', showUnderWay);
  $('#act-seen').addEventListener('click', markAll);
  const v = $('#v-activity');
  v.addEventListener('change', ev => {
    const s = ev.target.closest('[data-actof]');
    if (!s) return;
    const [k, ...rest] = s.value.split(':'), name = rest.join(':');
    filterTo({study: '', machine: '', code: '', ...(k ? {[k]: name} : {}), who: filt().who});
  });
  v.addEventListener('click', ev => {
    const w = ev.target.closest('[data-actwho]');
    if (w) return filterTo({...filt(), who: w.dataset.actwho});
    if (ev.target.closest('[data-actolder]')) older();
  });
}
