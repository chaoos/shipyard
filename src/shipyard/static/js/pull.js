// The page pulled down from its top and let go: loaded again. Only where the browser has no such thing itself: opened by its
// icon on an iPhone's Home Screen (navigator.standalone, Apple's own; since iOS 26 what Add to Home Screen makes is always
// that), where there is no button to reload either. In a tab Safari does it, on Android Chrome: nothing of this there.
// The finger is only watched, nothing is kept from the browser (the page bounces, a tap whose finger slips stays a tap, a
// strip scrolls): iPhones tell of a move of 1 px, and one prevented would take the tap with it
import {outage} from './live.js';
import {app} from './app.js';
import {canLeave} from './nav.js';
import {isTextEntry} from './lib/paint.js';
import {isPhone} from './lib/phone.js';
import {api} from './lib/util.js';
const PULL_FAR = 60, PULL_MAX = 84;  // (px the sign comes down, half the finger's way: let go from there it reloads)
const PULL_SLOP = 10, PULL_SOON = 500;  // (px: less is no move; ms: not moved till then, it is a finger held. As lib/hold.js)
let pull = null;  // (the finger down at the top: {el, x, y, at, on: it pulls, by: px the sign is down})
let pullBox = null, pullAsks = null;  // (its sign; the server being asked before the page is loaded again: an AbortController)

// Whether a finger there may pull: the page at its top, not zoomed in, no text chosen or being edited there (its ends are
// dragged; what is chosen in a field no getSelection() says), and what is touched neither over the page (a dialog, a panel, a
// toast) nor in a box scrolled down, which scrolls back first, or one that keeps its scrolling to itself
function pullable(el) {
  const v = window.visualViewport, field = isTextEntry(document.activeElement) ? document.activeElement : null;
  if (!isPhone() || window.scrollY > 0 || !document.getSelection().isCollapsed || field && field.contains(el)) return false;
  if (v && (v.scale > 1.01 || field && v.offsetTop > 1)) return false;  // (offsetTop: moved for the keyboard)
  for (let e = el; e && e.nodeType === 1 && e !== document.documentElement; e = e.parentNode) {
    const s = getComputedStyle(e);
    if (e.scrollTop > 0 || s.position === 'fixed') return false;
    if (e.scrollHeight > e.clientHeight && /auto|scroll/.test(s.overflowY) && s.overscrollBehaviorY !== 'auto') return false;
  }
  return true;
}
function showPull(by, text) {
  if (!pullBox) {
    pullBox = document.createElement('div');
    pullBox.id = 'pull'; pullBox.setAttribute('role', 'status');
    pullBox.innerHTML = '<span aria-hidden="true">⟳</span><b></b>';
    document.body.append(pullBox);
  }
  pullBox.style.setProperty('--by', `${by}px`); pullBox.style.setProperty('--turn', `${Math.round(by * 4)}deg`);
  pullBox.classList.toggle('far', by >= PULL_FAR);
  const b = pullBox.querySelector('b');
  if (b.textContent !== text) b.textContent = text;
}
// The rest of a finger is heard on what it went down on: drawn anew meanwhile (what is under way changes), that is no longer
// in the page, and nothing of it gets to the document
const pullRest = {touchmove: pullMove, touchend: pullEnd, touchcancel: pullOver};
function pullOver() {
  if (pull) for (const [type, fn] of Object.entries(pullRest)) pull.el.removeEventListener(type, fn);
  pull = null;
  if (pullBox) { pullBox.remove(); pullBox = null; }
}

// The server asked first: with no answer the browser's error page would be all there is, with no way back from it. Signed out
// (401): loaded, it asks for the token. A finger down again meanwhile: the user goes on (a dialog opened, typed in, a Run
// sent), so not loaded again
async function reloadPage() {
  const c = pullAsks = new AbortController(), late = setTimeout(() => c.abort(), 8000);
  showPull(PULL_FAR, 'Reloading…');
  let e = null;
  try { await api('/api/counts', undefined, {signal: c.signal}); } catch (x) { e = x; }
  clearTimeout(late);
  if (pullAsks !== c) return;
  pullAsks = null;
  if (e && (!e.status || e.status >= 500)) outage(e);  // (5xx: Tailscale's, for a server that is not there; gone with the next answer: live.js)
  else if (canLeave()) { app.cfgDirty = false; location.reload(); return; }
  pullOver();
}

function pullStart(ev) {
  if (pullAsks) { const c = pullAsks; pullAsks = null; c.abort(); }
  pullOver();
  if (ev.touches.length !== 1 || !pullable(ev.target)) return;
  const t = ev.touches[0];
  pull = {el: ev.target, x: t.clientX, y: t.clientY, at: ev.timeStamp, on: false, by: 0};
  for (const [type, fn] of Object.entries(pullRest)) pull.el.addEventListener(type, fn, {passive: true});
}
function pullMove(ev) {
  if (!pull) return;
  const t = ev.touches[0], dx = t.clientX - pull.x, dy = t.clientY - pull.y;
  if (!pull.on) {
    if (Math.hypot(dx, dy) <= PULL_SLOP) return;
    if (dy < 1.5 * Math.abs(dx) || ev.timeStamp - pull.at > PULL_SOON) return pullOver();  // (up, sideways, or held first)
    pull.on = true;
  }
  if (window.scrollY > 0) return pullOver();  // (it scrolls after all)
  pull.by = Math.max(0, Math.min(PULL_MAX, dy / 2));
  showPull(pull.by, pull.by >= PULL_FAR ? 'Let go to reload' : 'Pull to reload');
}
function pullEnd() {
  const far = !!pull && pull.on && pull.by >= PULL_FAR && document.getSelection().isCollapsed;
  pullOver();
  if (far) reloadPage();
}

export function wirePull() {
  if (navigator.standalone === true) document.addEventListener('touchstart', pullStart, {passive: true});
}
