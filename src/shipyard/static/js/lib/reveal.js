// What was opened brought into sight, clear of the sticky header: --hdr is the header's height (it wraps on a narrow
// page), html's scroll-padding-top keeps scrollIntoView below it. No imports.
// (smooth unless the system asks for less motion)
export const motion = () => matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';

export function wireHeader() {
  const h = document.querySelector('header'), set = () => document.documentElement.style.setProperty('--hdr', h.offsetHeight + 'px');
  set();
  new ResizeObserver(set).observe(h);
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

// The matrix's selected cell into its box's sight: right of the sticky code columns, below the sticky head. Nothing
// moves when it is in sight already; only the box scrolls, never the page.
export function revealSel() {
  const wrap = document.querySelector('.mwrap'), cell = wrap && wrap.querySelector('td.cell.sel');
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

// el's max-height: down to the first screen's bottom (gap above it) from where el starts with the page at its top
export function fitHeight(el, {floor = 300, gap = 16} = {}) {
  if (!el) return;
  el.style.maxHeight = Math.max(floor, innerHeight - (el.getBoundingClientRect().top + window.scrollY) - gap) + 'px';
}
