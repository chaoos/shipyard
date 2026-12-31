// Notifications of a phone's app, also when it is closed (push.py; the worker shows them: web_app.py): the switch in Activity's
// head and in Settings. The browser's address for them is made here (its push service's: Apple's, Google's) and looked at each time the app
// is opened: a phone loses it by itself now and then. On or off is this browser's (localStorage shipyard.push). In a browser's
// tab and on a computer: notify.js
import {app} from './app.js';
import {isPhone, oneWindow} from './lib/phone.js';
import {parseRoute} from './lib/route.js';
import {$, api, esc} from './lib/util.js';
import {go} from './nav.js';
import {WHICH} from './notify.js';

const PUSH_ON = 'shipyard.push', HERE = () => isPhone() ? 'phone' : 'device';
const PUSH_TIP = 'What is new (which kinds: Settings), also when shipyard is closed here. Never what you did. The computer must be awake and run shipyard serve';
let push = null, switching = false, saying = '';  // (the server's: {key, on, error} or {why}; being switched; what came of it)
const wanted = () => { try { return localStorage.getItem(PUSH_ON) === '1'; } catch { return false; } };
const want = on => { try { localStorage.setItem(PUSH_ON, on ? '1' : '0'); } catch { } };
const can = () => oneWindow() && 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
const PUSH_WAIT = 10000;  // ms
const inTime = (p, why) => { let t; return Promise.race([p, new Promise((_, no) => { t = setTimeout(() => no(new Error(why)), PUSH_WAIT); })]).finally(() => clearTimeout(t)); };
const worker = () => inTime(navigator.serviceWorker.ready, 'its background part does not start: close shipyard and open it again');
const bytes = b64 => Uint8Array.from(atob(b64.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));

export function pushHtml() {
  const html = !push ? ''
    : window.Notification.permission === 'denied' ? `<span class="meta">Notifications of shipyard are switched off on this ${HERE()}: its Settings, Notifications, Shipyard allow them again</span>`
    : push.why ? `<span class="meta">No notifications here: ${esc(push.why)}${push.number ? ' <a href="/phone">Show a number</a> and type it on the computer, under Open on a phone' : ''}</span>`
    : `<label title="${esc(PUSH_TIP)}"><input type="checkbox" data-push${push.on ? ' checked' : ''}${switching ? ' disabled' : ''}> Notify me on this ${HERE()}</label>`;
  const more = push && !push.why && (push.on && push.error ? `<span class="err">The last one did not go out: ${esc(push.error)}</span>` : saying);
  return html + (more ? `<div class="meta pushsay" role="status">${more}</div>` : '');
}
function drawPush() {
  const el = $('#act-push'), html = pushHtml();
  el.hidden = !html;
  el.innerHTML = html + (push && push.on ? WHICH : '');
  document.dispatchEvent(new Event('noticeschange'));  // (Settings has it too)
}
// (Settings) which kinds this phone wants, where it is not as they are anyway; null: it has none to choose
export const pushKinds = () => push && push.key && push.kinds || null;
export const pushOn = () => !!push && push.on;
export async function setPushKinds(kinds) { push = {...push, ...await api('/api/push/kinds', {kinds})}; }
async function showOne() {
  try {
    push = {...push, ...await api('/api/push/show', {})};
    saying = push.error ? '' : 'One is on its way';
  } catch (e) { saying = `<span class="err">${esc(e.message)}</span>`; }
  drawPush();
}
const otherKey = s => { const k = s && s.options && s.options.applicationServerKey; return !!k && String(new Uint8Array(k)) !== String(bytes(push.key)); };
// the worker as the server has it now: one of before would show nothing of a signal, and an iPhone allows that three times only
async function newest() {
  const r = await worker();
  await r.update();
  const w = r.installing || r.waiting;
  if (w) await inTime(new Promise(done => { const see = () => { if (w.state === 'activated') done(); }; w.addEventListener('statechange', see); see(); }), 'shipyard was updated: close it and open it again');
  return r;
}
// the address of now, made for this server's key (anew: another one, the one there is no longer good)
async function address(anew) {
  const m = (await newest()).pushManager;
  let s = await m.getSubscription();
  if (s && (anew || otherKey(s))) { await s.unsubscribe(); s = null; }
  return s || m.subscribe({userVisibleOnly: true, applicationServerKey: bytes(push.key)});
}
async function switchPush(on) {
  const asked = on && window.Notification.permission !== 'granted' ? window.Notification.requestPermission() : null;  // (in the tap itself, before anything is waited for: the phone's own question)
  switching = true; saying = '';
  if (!on) want(false);  // (first: whatever comes, it is not switched on again by itself)
  drawPush();
  await lookUnder;
  try {
    if (asked && await asked !== 'granted') on = false;
    if (on) {
      push = await api('/api/push/on', {endpoint: (await address()).endpoint});
      want(true);
      saying = push.error ? '' : 'On: a first notification is on its way';
    } else {
      push = {...push, ...await api('/api/push/off', {})};
      worker().then(w => w.pushManager.getSubscription()).then(s => s && s.unsubscribe()).catch(() => { });  // (the server sends none any more)
    }
  } catch (e) {
    if (!on) want(push.on);
    saying = `<span class="err">Not switched ${on ? 'on' : 'off'}: ${esc(e.message)}</span>`;
  }
  switching = false; drawPush();
}
// the app is opened or in front again: is it on still; if the address is not the server's any more, or for another key, a new one.
// What is new is in sight here: not said again. A tap on the switch meanwhile: it stops, the switch waits for that
async function lookNow() {
  try {
    const w = await worker(), s = await w.pushManager.getSubscription(), may = window.Notification.permission === 'granted';
    let p = push = await api('/api/push', {endpoint: s ? s.endpoint : ''});
    if (switching) return;
    if (p.on && !may) p = {...p, ...await api('/api/push/off', {})};
    else if (wanted() && may && p.key && (!p.on || !s || otherKey(s))) {
      const {endpoint} = await address(true);
      if (switching) return;
      p = await api('/api/push/on', {endpoint, again: true});
    }
    push = p;
    if (!p.on || switching) return;
    await api('/api/push/told', {});
    for (const n of await w.getNotifications()) if ((n.data || {}).tag === 'shipyard-away') n.close();
  } catch { }  // (no answer, a server of before: the switch as it was; with the next look)
}
let lookUnder = null;
function lookPush() {
  if (lookUnder || switching || document.hidden) return;
  saying = '';  // (of a tap before)
  lookUnder = lookNow().then(() => { lookUnder = null; if (!switching) drawPush(); });
}
// A notification tapped: the worker leads the page to its address, which an iPhone before iOS 26 may not do, but open the app where it
// starts (WebKit bug 263687). So the page looks which one it was (the worker keeps it), after a moment to be led there, and goes there itself
const TAP_LOOKS = [1000, 3000], TAP_KEPT = 60000;  // ms
let tapLook = null;
async function tapped() {
  const now = Date.now();
  for (const ms of TAP_LOOKS) {
    await new Promise(done => setTimeout(done, now + ms - Date.now()));
    const c = await window.caches.open('shipyard-tap'), r = await c.match('/tap');
    if (!r) continue;
    const {href, at} = await r.json();
    await c.delete('/tap');
    if (Date.now() - at < TAP_KEPT && !(app.led.at >= at && app.led.hash === href)) go(parseRoute(href));  // (led there: also where it was not left, changes not saved)
    return;
  }
}
function lookTap() { if (!tapLook && !document.hidden) tapLook = tapped().catch(() => { }).then(() => { tapLook = null; }); }
export function wirePush() {
  if (!can()) return;
  document.addEventListener('visibilitychange', lookTap);
  window.addEventListener('focus', lookTap);
  lookTap();
  document.addEventListener('change', ev => { if (ev.target.dataset && 'push' in ev.target.dataset) switchPush(ev.target.checked); });
  document.addEventListener('click', ev => { if (ev.target.closest('[data-push-try]')) showOne(); });
  document.addEventListener('visibilitychange', lookPush);
  lookPush();
}
