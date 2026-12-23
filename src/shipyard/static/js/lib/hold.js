// What a mouse is told by a title, by touch: a finger held on something with one (on it or on the nearest around it) shows it
// in a box beside it, and the tap that would follow does nothing; a disabled button tapped says why it is the same way (its
// data-off, which a mouse is not shown, else its title). A tap elsewhere, Escape, scrolling or another page closes it. By a
// finger on any screen, never by a mouse: the browser shows titles then. Text to choose stays so: in a log, a script (but a
// word of it with a title of its own), a field with text
import {isTextEntry} from './paint.js';
const HOLD_MS = 500, SLOP = 10, OFF = ':disabled, [aria-disabled="true"]';
const KEEP = ['-webkit-touch-callout', '-webkit-user-select', 'user-select'];  // (iOS asks these of what is held once it is held as long: no menu of the link, no text chosen)
let finger = false;  // (the pointer that went down last: a finger)
let held = null;  // (the finger down on something that says more: {id, x, y, el, tip, timer, shown, undo})
let tipBox = null, tipAbout = null;  // (the box shown, and what it is about)
let eatUntil = 0;  // (the click that follows a hold, or its menu, not taken until then: ev.timeStamp)
// Whether the click being handled is a finger's (a click's own pointerType is not to be relied on: WebKit says mouse)
export const byFinger = () => finger;

// (a field with text in it, or being typed in: the browser's own hold, to choose, to paste; an empty one says what goes in)
const isText = e => isTextEntry(e) && e.tagName !== 'SELECT' && !e.disabled && (e.value !== '' || e === document.activeElement);
// the title a mouse would be shown there, and whose: {el, text}; null: none, or text to choose
function titleAt(el) {
  for (let e = el; e && e.nodeType === 1; e = e.parentNode) {
    if (e.matches('pre') || isText(e)) return null;
    const t = e.ownerSVGElement !== undefined && [...e.children].find(c => c.nodeName === 'title');
    if (!t && !e.hasAttribute('title')) continue;
    const text = (t ? t.textContent : e.getAttribute('title')).trim();
    return text ? {el: e, text} : null;
  }
  return null;
}
// ... of a disabled control: why it is (data-off; busy: not for that), else its own title, or its label's
function whyOff(el) {
  const d = el.closest(OFF);
  if (d && d.dataset.off && !d.matches('.busy')) return {el: d, text: d.dataset.off};
  const t = d && titleAt(d);
  return t && (t.el === d || t.el === d.closest('label')) ? t : null;
}

export function closeTip() { if (tipBox) { tipBox.remove(); tipBox = tipAbout = null; } }
// The box beside what it is about, off the finger: above it, else below, inside what is seen of the page (zoomed in, a
// keyboard open: visualViewport). In the dialog open, else that would keep it from being touched and read
function showTip({el, text}, x, y) {
  closeTip();
  const b = tipBox = document.createElement('div');
  tipAbout = el;
  b.className = 'xcpop tipbox'; b.setAttribute('role', 'status'); b.setAttribute('popover', 'manual');
  b.style.cssText = 'white-space: pre-wrap; overflow-wrap: anywhere; overflow: auto; overscroll-behavior: contain; font: 14px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; text-align: left; cursor: auto; -webkit-user-select: text; user-select: text; left: 0; top: 0; border-color: color-mix(in srgb, var(--fg) 35%, var(--line))';
  b.addEventListener('click', ev => ev.stopPropagation());  // (not one beside a menu or a dropdown, which would close it)
  ([...document.querySelectorAll('dialog[open]')].pop() || document.body).append(b);
  b.showPopover();
  b.textContent = text;  // (once shown: read out)
  const v = window.visualViewport, r = el.getBoundingClientRect(), gap = 8, near = el.isConnected && r.height < 80;  // (something tall, or drawn anew since: beside the finger)
  const top = Math.min(near ? r.top : y, y - 16) - gap, bottom = Math.max(near ? r.bottom : y, y + 24) + gap;
  const above = top - v.offsetTop - gap, below = v.offsetTop + v.height - gap - bottom;
  b.style.maxWidth = `${Math.min(440, v.width - 2 * gap)}px`;
  const up = b.offsetHeight <= above || above >= below;
  b.style.maxHeight = `${Math.max(60, Math.min(up ? above : below, v.height * .6))}px`;
  const w = b.offsetWidth, h = b.offsetHeight, within = (at, from, size, room) => Math.max(from + gap, Math.min(at, from + room - size - gap));
  b.style.left = `${within(x - w / 2, v.offsetLeft, w, v.width)}px`;
  b.style.top = `${within(up ? top - h : bottom, v.offsetTop, h, v.height)}px`;
}

function letGo() {  // (the finger is up, or it scrolls)
  if (!held) return;
  clearTimeout(held.timer); held.undo(); held = null;
}
function holdShown() {
  if (!held || held.shown || !held.tip) return;
  clearTimeout(held.timer);
  held.shown = true;
  showTip(held.tip, held.x, held.y);
}
// (the menu and the choosing of text kept off what is held, as long as it is)
function hush(el) {
  const had = el.hasAttribute('style'), was = KEEP.map(k => el.style.getPropertyValue(k));
  for (const k of KEEP) el.style.setProperty(k, 'none');
  return () => {
    KEEP.forEach((k, i) => { if (was[i]) el.style.setProperty(k, was[i]); else el.style.removeProperty(k); });
    if (!had && !el.getAttribute('style')) el.removeAttribute('style');
  };
}
function fingerDown(ev) {
  finger = ev.pointerType === 'touch'; eatUntil = 0;
  letGo();  // (a second finger: no hold)
  if (tipBox && tipBox.contains(ev.target)) return;
  closeTip();
  if (!finger || !ev.isPrimary) return;
  const el = document.elementFromPoint(ev.clientX, ev.clientY) || ev.target, tip = whyOff(el) || titleAt(el), a = tip && tip.el.closest('a[href]');  // (what is there, also of a browser that passes over a disabled button)
  if (tip) held = {id: ev.pointerId, x: ev.clientX, y: ev.clientY, el, tip, shown: false, timer: setTimeout(holdShown, HOLD_MS), undo: isTextEntry(tip.el) ? () => { } : hush(a || tip.el)};
}
function fingerUp(ev) {
  const h = held;
  if (!h || ev.pointerId !== h.id) return;
  letGo();
  const why = !h.shown && whyOff(h.el);
  if (why) showTip(why, h.x, h.y);
  if (h.shown || why) eatUntil = ev.timeStamp + 700;
}
const eats = ev => ev.timeStamp < eatUntil;

export function wireHold() {
  // (on window, on the way down: before the page's own)
  const on = (type, fn, opt = {}) => window.addEventListener(type, fn, {capture: true, ...opt});
  on('pointerdown', fingerDown);
  on('pointerup', fingerUp);
  on('pointercancel', ev => { if (held && ev.pointerId === held.id) letGo(); });
  on('pointermove', ev => { if (held && !held.shown && ev.pointerId === held.id && Math.hypot(ev.clientX - held.x, ev.clientY - held.y) > SLOP) letGo(); });
  // (let go after a hold: no click is made of it; where one comes nevertheless, with the presses before it, it goes no further)
  on('touchend', ev => { if (eats(ev) && ev.cancelable) ev.preventDefault(); }, {passive: false});
  for (const t of ['mousedown', 'mouseup', 'click']) on(t, ev => {
    if (!eats(ev) || !ev.isTrusted || !ev.detail) return;  // (detail 0: of the keyboard)
    ev.preventDefault(); ev.stopImmediatePropagation();
    if (t === 'click') eatUntil = 0;
  });
  // (the browser takes it for a hold, maybe before HOLD_MS: the box instead of its menu; Windows has it as the finger is let go)
  on('contextmenu', ev => { if (!held && !eats(ev)) return; ev.preventDefault(); holdShown(); });
  for (const t of ['selectstart', 'dragstart']) on(t, ev => { if (held || eats(ev)) ev.preventDefault(); });
  on('scroll', ev => {  // (what it is about scrolls; not a log that follows its end elsewhere)
    const s = ev.target, over = el => s === document || s.contains(el);
    if (tipBox && s === tipBox) return;
    if (held && over(held.el)) letGo();
    if (tipBox && over(tipAbout)) closeTip();
  });
  on('keydown', ev => {
    if (!tipBox || ev.key !== 'Escape') return;
    ev.preventDefault(); ev.stopImmediatePropagation();  // (the box only: not the dialog it is in)
    closeTip();
  });
  for (const t of ['resize', 'popstate', 'hashchange']) on(t, closeTip);  // (a page opened by the page itself: nav.js go)
}
