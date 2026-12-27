// What was opened brought into sight, clear of the sticky header: --hdr is the header's height (it wraps on a narrow
// page), html's scroll-padding-top keeps scrollIntoView below it.
import {isPhone, onPhone} from './phone.js';
// (smooth unless the system asks for less motion)
export const motion = () => matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';

export function wireHeader() {
  const h = document.querySelector('header'), set = () => document.documentElement.style.setProperty('--hdr', h.offsetHeight + 'px');
  set();
  new ResizeObserver(set).observe(h, {box: 'border-box'});  // (its padding too: what an app leaves free for a notch)
  let w = innerWidth;  // (a phone turned: the field in focus in a dialog in sight again)
  window.addEventListener('resize', () => {
    if (innerWidth === w) return;
    w = innerWidth;
    const e = document.activeElement;
    if (isPhone() && e && e.closest('dialog')) requestAnimationFrame(() => e.scrollIntoView({block: 'nearest'}));
  });
}

// (whether it stays where it is as the page scrolls: a phone's heads scroll away with the page, css/phone.css)
const stays = e => ['sticky', 'fixed'].includes(getComputedStyle(e).position);
// A sticky head's height as --ehead (or the property name) on its box (what sticks or is scrolled to below it: clear of
// it; one that scrolls away: 0): a watch of the head given, as drawn (none: gone)
export function headWatcher(name = '--ehead') {
  let obs = null, seen = null, set = null;
  return (box, head) => {
    if (head && head === seen) return;
    if (obs) { obs.disconnect(); obs = null; }
    if (!set) onPhone(() => set());
    seen = head;
    set = () => { if (head) box.style.setProperty(name, (stays(head) ? head.offsetHeight : 0) + 'px'); else box.style.removeProperty(name); };
    if (!head) return set();
    obs = new ResizeObserver(set);
    obs.observe(head);
  };
}
// a textarea t focused under the sticky head h (the scroll to its caret sees no scroll-margin): below it (wholly
// when it fits below the head, else when it is barely in sight); a head that scrolls away: below the page's header
export function belowHead(t, h) {
  requestAnimationFrame(() => {
    const hb = (stays(h) ? h : document.querySelector('header')).getBoundingClientRect().bottom, r = t.getBoundingClientRect();
    if (r.top < hb && (r.bottom < hb + 24 || r.height < innerHeight - hb - 16)) window.scrollBy(0, r.top - hb - 8);
  });
}

// el (or a selector) scrolled into the page's sight; focus: focused too (made focusable if it is not)
export function reveal(el, {block = 'nearest', focus = false} = {}) {
  if (typeof el === 'string') el = document.querySelector(el);
  if (!el) return;
  el.scrollIntoView({block, inline: 'nearest', behavior: motion()});
  if (focus) {
    if (el.tabIndex < 0 && !el.hasAttribute('tabindex')) el.tabIndex = -1;
    el.focus({preventScroll: true});
  }
}

// A step chosen (strip: the steps, body: what the one chosen shows) on a phone, whose heads take most of a low screen: the
// strip just below the header, if what is shown begins above that or far down
export function stepInSight(strip, body) {
  const t = body.getBoundingClientRect().top;
  if (t < document.querySelector('header').getBoundingClientRect().bottom || t > innerHeight * .6) reveal(strip, {block: 'start'});
}

// The matrix's selected cell (or another of its cells) into its box's sight: right of the sticky code columns, below
// the sticky head. Nothing moves when it is in sight already; only the box scrolls, never the page.
export function revealSel(cell = document.querySelector('.mwrap td.cell.sel')) {
  const wrap = cell && cell.closest('.mwrap');
  if (!cell) return;
  const w = wrap.getBoundingClientRect(), x0 = w.left + wrap.clientLeft, y0 = w.top + wrap.clientTop;
  const r = cell.getBoundingClientRect(), head = wrap.querySelector('thead');
  // (the sticky ones in sight where they stick: their right edge, the head's bottom, from the box's inner edge)
  const stuck = [...wrap.querySelectorAll('th.corner'), ...cell.parentElement.children].filter(c => getComputedStyle(c).position === 'sticky');
  const stickyW = Math.max(0, ...stuck.map(c => c.getBoundingClientRect().right - x0));
  const stickyH = head ? Math.max(0, head.getBoundingClientRect().bottom - y0) : 0;
  const left = r.left - x0, top = r.top - y0;  // (where it is now in the box's sight)
  if (left < stickyW || left + r.width > wrap.clientWidth)
    wrap.scrollLeft += left - stickyW - Math.max(0, (wrap.clientWidth - stickyW - r.width) / 2);
  if (top < stickyH || top + r.height > wrap.clientHeight)
    wrap.scrollTop += top - stickyH - Math.max(0, (wrap.clientHeight - stickyH - r.height) / 2);
}

// el into the sight of box, which scrolls on its own (only box, never the page): below its sticky head (top: its height)
function revealIn(box, el, {top = 0} = {}) {
  if (!box || !el) return;
  const br = box.getBoundingClientRect(), er = el.getBoundingClientRect();
  if (er.top < br.top + top) box.scrollTop -= br.top + top - er.top + 8;
  else if (er.bottom > br.bottom) box.scrollTop += er.bottom - br.bottom + 8;
}
// A list's item chosen (a.item.on) into its box's sight: in a narrow window (the list a short box above what is shown) a
// third down it, else the nearest
export function listReveal(list, {top = 0} = {}) {
  const on = list && list.querySelector('a.item.on');
  if (!on) return;
  if (matchMedia('(max-width: 800px)').matches)
    list.scrollTop += on.getBoundingClientRect().top - list.getBoundingClientRect().top - list.clientHeight / 3;  // (rects: .list is not positioned)
  else revealIn(list, on, {top});
}

// el's max-height: down to the first screen's bottom (gap above it) from where el starts with the page at its top
export function fitHeight(el, {floor = 300, gap = 16} = {}) {
  if (!el) return;
  el.style.maxHeight = Math.max(floor, innerHeight - (el.getBoundingClientRect().top + window.scrollY) - gap) + 'px';
}
