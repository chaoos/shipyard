// The strips of a phone: the menu, and tabs (a study's, the steps of Settings and Configuration) in one line that scrolls
// sideways (css/phone.css). The one shown is brought into sight as another is chosen; drawn anew by a poll a strip stays
// where the user scrolled it to
import {isPhone, onPhone} from './phone.js';
const STRIP = 'header nav, .tabs[role="tablist"]', STRIP_ON = '[aria-current="page"], [aria-selected="true"]';
const stripSeen = new WeakMap(), places = new Map();  // (strip → the one on when seen last; its name → {on, left, away: scrolled past it}: also of one drawn anew)
const onOf = e => { const t = e.querySelector(STRIP_ON); return t && {el: t, key: t.getAttribute('href') || JSON.stringify({...t.dataset})}; };
const nameOf = s => s.getAttribute('aria-label') || '';

const outOfIt = (strip, el, room = 0) => { const s = strip.getBoundingClientRect(), r = el.getBoundingClientRect(); return r.left < s.left + room || r.right > s.right - room; };
// (in the middle where it can be: what is beside it can be seen too)
function inSight(strip, el) {
  if (outOfIt(strip, el, 24)) strip.scrollLeft += (r => r.left + r.width / 2)(el.getBoundingClientRect()) - (r => r.left + r.width / 2)(strip.getBoundingClientRect());
}
// The strips whose shown one is another now, or that are new, or changed inside (a count, a label: touched(strip)) where the
// user had not scrolled past it; all: every one (the phone turned)
function place(touched, all = false) {
  for (const s of document.querySelectorAll(STRIP)) {
    const on = onOf(s), name = nameOf(s), seen = stripSeen.has(s);
    if (!on || seen && !all && stripSeen.get(s) === on.key && !touched(s) || !s.offsetWidth) continue;  // (hidden: once it is shown)
    const was = places.get(name), same = !all && !!was && was.on === on.key, away = same && was.away;
    if (same && !seen) s.scrollLeft = was.left;
    if (!away) inSight(s, on.el);
    stripSeen.set(s, on.key); places.set(name, {on: on.key, left: s.scrollLeft, away});
  }
}
export function wireStrips() {
  const obs = new MutationObserver(rs => place(s => rs.some(r => s.contains(r.target))));
  const watch = () => {
    obs.disconnect();
    if (!isPhone()) return;
    obs.observe(document.body, {childList: true, subtree: true, attributes: true, attributeFilter: ['aria-current', 'aria-selected', 'hidden']});
    place(null, true);
  };
  watch(); onPhone(watch);
  window.addEventListener('resize', () => { if (isPhone()) place(null, true); });
  document.addEventListener('scroll', ev => {
    const s = ev.target, p = s.matches && s.matches(STRIP) && places.get(nameOf(s)), on = p && s.scrollLeft !== p.left && onOf(s);  // (as placed: not by hand)
    if (on) { p.left = s.scrollLeft; p.away = outOfIt(s, on.el); }
  }, true);
}
