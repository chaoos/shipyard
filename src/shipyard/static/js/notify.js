// Desktop notifications (../docs/activity.md, decisions 2, 5, 7), while a shipyard tab is open (also in the background): a Try
// or Run done, a build done or failed (the log's outcomes, GET /api/activity), something new in Needs attention (GET
// /api/attention: not what such an event said already); never what you did. Asked for in Activity's head (Notify me on this
// computer: the browser's permission asked in the click), then on and off per browser (localStorage shipyard.notify). What
// was there when the page came is no news; an event said is not said again by another tab or a reload (shipyard.notified:
// the last said). On a phone opened as an app: push.js. After each state (live.js), a hidden tab's with its counts, once a minute
import {eventAbout, eventLink} from './lib/eventline.js';
import {isPhone, oneWindow} from './lib/phone.js';
import {parseRoute} from './lib/route.js';
import {$, api, esc, q} from './lib/util.js';
import {state} from './live.js';
import {go} from './nav.js';

const ON = 'shipyard.notify', NOTIFIED = 'shipyard.notified';
const SAYS = ['batch_done', 'build_done', 'build_failed'];  // (the events said)
const BY_EVENT = ['failed', 'done', 'build', 'builds'];  // (Needs attention's of a Try, Run or build: its event said it)
const MINE = 180000;  // ms: what is new of a study, machine or code you did something to meanwhile is yours, no news
let noteLast = null, stamp = null, noteItems = null;  // (the log's newest, Needs attention's stamp and items as last looked at; null: not yet)
let noteBusy = false, again = null;
const mine = new Map();  // (kind:name → when the log said you did something to it)
const N = () => window.Notification;
const noteGet = k => { try { return localStorage.getItem(k); } catch { return null; } };
const noteSet = (k, v) => { try { localStorage.setItem(k, v); } catch { } };
const allowed = () => !!N() && window.isSecureContext && N().permission === 'granted';
const notifyOn = () => allowed() && !oneWindow() && noteGet(ON) === '1';

// what the page has now, the new ones as of then
function begin(newest, st) {
  noteLast = newest; stamp = st; noteItems = null;
  if (notifyOn()) newItems().catch(() => null);
}
// (live.js) a state, or a hidden tab's counts: {events: {newest}, attention: {stamp}}; off: only what is there kept
export function notifyCheck(a) {
  if (!a || !a.events) return;  // (a server of before)
  const newest = a.events.newest || 0, st = (a.attention || {}).stamp ?? '';
  if (noteLast === null || !notifyOn() || newest < noteLast) return begin(newest, st);
  if (newest > noteLast || st !== stamp) check(newest, st);
}
async function check(newest, st) {
  if (noteBusy) { again = [newest, st]; return; }
  noteBusy = true;
  const notes = [];
  try {
    if (newest > noteLast) { notes.push(...await newEvents(noteLast)); noteLast = newest; }
    if (st !== stamp) { notes.push(...await newItems()); stamp = st; }
  } catch { }  // (no answer: asked again with the next)
  noteBusy = false;
  say(notes);
  if (again) { const [n, s] = again; again = null; if (n > noteLast || s !== stamp) check(n, s); }
}
const aboutOf = e => [`${e.kind}:${e.subject}`, ...Object.entries(e.of || {}).flatMap(([k, ns]) => ns.map(n => `${k}:${n}`))];
// the log's since: the outcomes to say (oldest first), not said yet by another tab; what you did remembered
async function newEvents(from) {
  const r = await api('/api/activity?' + q({since: from, limit: 200})), now = Date.now();
  for (const e of r.events) if (e.who === 'you') for (const k of aboutOf(e)) mine.set(k, now);
  const said = +noteGet(NOTIFIED) || 0, floor = said <= r.newest ? Math.max(from, said) : from;  // (one said of a database of before: not)
  const out = r.events.filter(e => e.id > floor && e.who === 'shipyard' && SAYS.includes(e.what)).reverse();
  if (out.length) noteSet(NOTIFIED, String(Math.max(said, ...out.map(e => e.id))));
  return out.map(e => ({what: e.what, title: eventAbout(e).replace(/: $/, '') || 'shipyard', body: e.summary, tag: `shipyard-event-${e.id}`, href: eventLink(e)[0]}));
}
// Needs attention's items not there before (none known yet: those now are)
async function newItems() {
  const r = await api('/api/attention'), was = noteItems, now = Date.now();
  noteItems = new Set(r.items.map(x => x.item));
  if (!was) return [];
  const yours = x => Object.entries(x.of || {}).some(([k, ns]) => ns.some(n => now - (mine.get(`${k}:${n}`) ?? -Infinity) < MINE));
  return r.items.filter(x => !was.has(x.item) && !BY_EVENT.includes(x.kind) && !yours(x))
    .map(x => ({title: x.title || 'shipyard', body: x.text, tag: `shipyard-${x.item}`, href: x.href}));
}
// more than three at once: one ('7 builds done, 1 failed'), to Activity
function groupText(notes) {
  const n = w => notes.filter(x => x.what === w).length, b = n('batch_done'), ok = n('build_done'), bad = n('build_failed'), k = notes.filter(x => !x.what).length;
  const s = (i, one, more) => `${i} ${i > 1 ? more : one}`;
  return [b && `${s(b, 'Try or Run', 'Tries and Runs')} done`, ok && `${s(ok, 'build', 'builds')} done${bad ? `, ${bad} failed` : ''}`, !ok && bad && `${s(bad, 'build', 'builds')} failed`,
    k && `${k} new in Needs attention`].filter(Boolean).join('; ');
}
function say(notes) {
  if (!notes.length || !notifyOn()) return;
  if (notes.length > 3) return show('shipyard', groupText(notes), `shipyard-${noteLast}-${stamp}`, '#/activity');
  for (const x of notes) show(x.title, x.body, x.tag, x.href);
}
// one notification (tag: several tabs, the browser shows one); a click: this tab, what it is about
function show(title, body, tag, href) {
  let n;
  try { n = new (N())(title, {body, tag, icon: '/icon.png'}); } catch { return; }  // (a browser that has them only from a service worker: none)
  n.onclick = () => { window.focus(); n.close(); if (href) go(parseRoute(href)); };
}

// Activity's head: Notify me on this computer (asks the browser), then a toggle; denied: where the browser has it; http by the
// host's name: none, said so
const TIP = 'A Try or Run done, a build done or failed, something new in Needs attention, while a shipyard tab is open (one in the background says it up to a minute late); never what you did. In this browser';
let noteDrawn = null;
export function drawNotify() {
  const el = $('#act-notify'), n = N();
  const port = location.port || (location.protocol === 'https:' ? '443' : '80');
  const html = oneWindow() ? ''  // (a phone's app: push.js)
    : window.isSecureContext && (/Android/.test(navigator.userAgent) || isPhone() && matchMedia('(pointer: coarse)').matches)  // (a page there cannot, or only while it is in front)
      ? '<span class="meta">Notifications on a phone: add shipyard to its Home Screen (in the browser\'s menu), open it by the icon and switch them on here</span>'
    : !n ? ''
    : !window.isSecureContext ? `<span class="meta">Desktop notifications: the browser allows them on localhost or https only (a tunnel: <code>ssh -L ${esc(port)}:localhost:${esc(port)} ${esc(location.hostname)}</code>, then http://localhost:${esc(port)})</span>`
    : n.permission === 'denied' ? '<span class="meta">Desktop notifications are blocked for this page: the browser\'s settings of this site allow them again (the icon left of the address)</span>'
    : n.permission === 'granted' ? `<label title="${esc(TIP)}"><input type="checkbox" data-notify${notifyOn() ? ' checked' : ''}> Notify me on this computer</label>`
    : `<button type="button" class="small" data-notify title="${esc(TIP)}">Notify me on this computer</button>`;
  el.hidden = !html;
  if (html !== noteDrawn) el.innerHTML = noteDrawn = html;
}
async function toggle(t) {
  let on = t.type === 'checkbox' ? t.checked : true;
  if (on && N().permission !== 'granted') on = (await N().requestPermission()) === 'granted';  // (in the click: the browser's own question)
  noteSet(ON, on ? '1' : '0');
  drawNotify();
  if (on && state && state.events) begin(state.events.newest || 0, (state.attention || {}).stamp ?? '');
}
export function wireNotify() {
  const el = $('#act-notify');
  el.addEventListener('click', ev => { const b = ev.target.closest('button[data-notify]'); if (b) toggle(b).catch(() => drawNotify()); });
  el.addEventListener('change', ev => { const c = ev.target.closest('input[data-notify]'); if (c) toggle(c).catch(() => drawNotify()); });
  drawNotify();
}
