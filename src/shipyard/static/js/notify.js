// Desktop notifications (../docs/activity.md, decisions 2, 5, 7), while a shipyard tab is open (also in the background): what is new, as
// the server has it (news.py: a Run done, a build failed, something new in Needs attention …; never what you did), of the kinds chosen in
// Settings (localStorage shipyard.notify.kinds, where it is not as they are anyway). Switched on in Activity's head or in Settings (Notify me
// on this computer: the browser's permission asked in the click), per browser (shipyard.notify). What was there when the page came is no
// news; what was said is not said again by another tab or a reload (shipyard.notified: the last said). On a phone opened as an app:
// push.js. After each state (live.js), a hidden tab's with its counts, once a minute
import {isPhone, oneWindow} from './lib/phone.js';
import {parseRoute} from './lib/route.js';
import {$, api, esc, q} from './lib/util.js';
import {go} from './nav.js';

const ON = 'shipyard.notify', NOTIFIED = 'shipyard.notified', NOTE_KINDS = 'shipyard.notify.kinds';
let noteLast = null, noteBusy = false;  // (the newest news as last looked at; null: not begun)
const N = () => window.Notification;
const noteGet = k => { try { return localStorage.getItem(k); } catch { return null; } };
const noteSet = (k, v) => { try { localStorage.setItem(k, v); } catch { } };
const allowed = () => !!N() && window.isSecureContext && N().permission === 'granted';
export const notifyOn = () => allowed() && !oneWindow() && noteGet(ON) === '1';
// which kinds this browser wants, where it is not as they are anyway: {kind: whether}
export function noteKinds() { try { return JSON.parse(noteGet(NOTE_KINDS) || '{}') || {}; } catch { return {}; } }
export const setNoteKinds = kinds => noteSet(NOTE_KINDS, JSON.stringify(kinds));
// (live.js) what the state is asked with: whether this page tells what is new (new: it did not till now)
export const notifyAsk = () => notifyOn() ? {news: noteLast === null ? 'new' : 'on'} : {};
// (live.js) a state, or a hidden tab's counts: {news: the newest}; none: not asked for, not begun yet, or a server of before
export function notifyCheck(a) {
  if (!notifyOn()) { noteLast = null; return; }
  if (!a || a.news === undefined) return;
  if (noteLast === null || a.news < noteLast) {
    noteLast = a.news;
    if (+noteGet(NOTIFIED) > a.news) noteSet(NOTIFIED, String(a.news));  // (said of a database of before)
  }
  else if (a.news > noteLast && !noteBusy) sayNews();
}
async function sayNews() {
  noteBusy = true;
  try {
    const notified = () => +noteGet(NOTIFIED) || 0, said = notified(), ask = since => api('/api/news?' + q({since, kinds: JSON.stringify(noteKinds())}));
    let r = await ask(Math.max(noteLast, said));
    if (said > r.upto) r = await ask(noteLast);  // (said of a database of before)
    if (notifyOn() && noteLast !== null && notified() === said) {  // (else another tab said something meanwhile: asked again with the next)
      noteLast = r.upto;
      if (said !== r.upto) noteSet(NOTIFIED, String(r.upto));
      for (const x of r.notes) show(x.title, x.body, x.tag, x.href);
    }
  } catch { }  // (no answer: asked again with the next)
  noteBusy = false;
}
// one notification (tag: several tabs, the browser shows one); a click: this tab, what it is about
function show(title, body, tag, href) {
  let n;
  try { n = new (N())(title, {body, tag, icon: '/icon.png'}); } catch { return; }  // (a browser that has them only from a service worker: none)
  n.onclick = () => { window.focus(); n.close(); if (href) go(parseRoute(href)); };
}

// The switch, in Activity's head and in Settings: Notify me on this computer (asks the browser), then a toggle; denied: where the browser has it; http by the
// host's name: none, said so
const TIP = 'What is new (which kinds: Settings), while a shipyard tab is open (one in the background says it up to a minute late); never what you did. In this browser';
export function notifyHtml() {
  const n = N(), port = location.port || (location.protocol === 'https:' ? '443' : '80');
  return oneWindow() ? ''  // (a phone's app: push.js)
    : window.isSecureContext && (/Android/.test(navigator.userAgent) || isPhone() && matchMedia('(pointer: coarse)').matches)  // (a page there cannot, or only while it is in front)
      ? '<span class="meta">Notifications on a phone: add shipyard to its Home Screen (in the browser\'s menu), open it by the icon and switch them on here</span>'
    : !n ? ''
    : !window.isSecureContext ? `<span class="meta">Desktop notifications: the browser allows them on localhost or https only (a tunnel: <code>ssh -L ${esc(port)}:localhost:${esc(port)} ${esc(location.hostname)}</code>, then http://localhost:${esc(port)})</span>`
    : n.permission === 'denied' ? '<span class="meta">Desktop notifications are blocked for this page: the browser\'s settings of this site allow them again (the icon left of the address)</span>'
    : n.permission === 'granted' ? `<label title="${esc(TIP)}"><input type="checkbox" data-notify${notifyOn() ? ' checked' : ''}> Notify me on this computer</label>`
    : `<button type="button" class="small" data-notify title="${esc(TIP)}">Notify me on this computer</button>`;
}
let noteDrawn = null;
export function drawNotify() {
  const html = notifyHtml(), el = $('#act-notify'), said = html + (notifyOn() ? WHICH : '');
  el.hidden = !html;
  if (said !== noteDrawn) { el.innerHTML = noteDrawn = said; document.dispatchEvent(new Event('noticeschange')); }  // (Settings has it too)
}
export const WHICH = ' <a href="#/config/settings" title="Which kinds of news are said: Settings">which…</a>';
async function toggle(t) {
  let on = t.type === 'checkbox' ? t.checked : true;
  if (on && N().permission !== 'granted') on = (await N().requestPermission()) === 'granted';  // (in the click: the browser's own question)
  noteSet(ON, on ? '1' : '0');
  noteLast = null;
  drawNotify();
}
export function wireNotify() {
  document.addEventListener('click', ev => {
    if (ev.target.closest('[data-notify-try]')) return show('shipyard', 'Notifications are on: what is new is said here.', 'shipyard-on', '#/activity');
    const b = ev.target.closest('button[data-notify]');
    if (b) toggle(b).catch(() => drawNotify());
  });
  document.addEventListener('change', ev => { const c = ev.target.closest('input[data-notify]'); if (c) toggle(c).catch(() => drawNotify()); });
  drawNotify();
}
