// The page's shortcuts, in one registry: shortcut(spec, when, fn), spec '/', 'Escape' or 'Mod+s' (Mod: Ctrl or Cmd).
// A key goes to the first registered whose when() holds (its default prevented then). Not ours: a key handled
// already (defaultPrevented: #pt-text's own Ctrl+S, Escape on a toast), and any while a dialog is open (its own keys).
// And moving about by keyboard: the tabs of a strip, the items of a list, the cells of the matrix (one of each the Tab
// key stops at, the arrows go on from there), the focus into a panel opened and back where it was once closed.
import {findByKey, focusKey, isTextEntry} from './paint.js';
import {reveal, revealSel} from './reveal.js';
import {esc} from './util.js';

const shortcuts = [];  // ({key, mod, when, fn}), in the order registered
export function shortcut(spec, when, fn) {
  const mod = spec.startsWith('Mod+'), key = mod ? spec.slice(4).toLowerCase() : spec;
  shortcuts.push({key, mod, when, fn});
}
// the focus where keys are text: a field, a textarea, a code editor
export const typing = () => isTextEntry(document.activeElement);
// in a code editor (Escape is its own there: then Tab leaves it)
export const TAB_EDITORS = 'textarea.ced-ta, #pt-text';
export const inEditor = () => !!(document.activeElement && document.activeElement.matches(TAB_EDITORS));
export function wireShortcuts() {  // (after wireCombo: an open list keeps its keys, stopImmediatePropagation)
  document.addEventListener('keydown', ev => {
    if (ev.defaultPrevented || ev.isComposing || ev.altKey || document.querySelector('dialog[open]')) return;
    const mod = ev.ctrlKey || ev.metaKey, key = mod ? ev.key.toLowerCase() : ev.key;
    if (mod && ev.shiftKey) return;
    const s = shortcuts.find(x => x.key === key && x.mod === mod && x.when());
    if (!s) return;
    ev.preventDefault();
    s.fn(ev);
  });
}

// A strip of tabs (or of choices: one of them on): items [key, HTML, title, class], cur the key of the one on (none:
// Tab stops at the first), data-ATTR the key for the click's handler; extra(key): HTML after that tab
export function tabsHtml(items, cur, attr, {label = '', cls = 'tabs', extra = () => ''} = {}) {
  const stop = items.some(([k]) => k === cur) ? cur : (items[0] || [])[0];
  return `<div class="${cls}" role="tablist" aria-label="${esc(label)}">${items.map(([k, html, title, c]) => `<button type="button" role="tab" class="${[c, k === cur && 'on'].filter(Boolean).join(' ')}" aria-selected="${k === cur}" tabindex="${k === stop ? 0 : -1}" data-${attr}="${esc(k)}"${title ? ` title="${esc(title)}"` : ''}>${html}</button>${extra(k)}`).join('')}</div>`;
}
const rove = (all, to) => { for (const e of all) e.tabIndex = e === to ? 0 : -1; };
// Another tab of a strip that stays as it is (its panels shown and hidden): on
export function tabOn(strip, attr, key) {
  const all = [...strip.querySelectorAll('[role="tab"]')], to = all.find(t => t.dataset[attr] === key);
  for (const t of all) { t.classList.toggle('on', t === to); t.setAttribute('aria-selected', t === to); }
  if (to) rove(all, to);
}
// The focus on the tab of data-ATTR that is on, if it is on one of that strip: after one was refused (changes not
// saved, kept), or the strip drawn anew (was: it had the focus)
export const onTab = attr => !!document.activeElement && document.activeElement.matches(`[role="tab"][data-${attr}]`);
export function tabBack(attr, was = onTab(attr)) {
  const on = was && document.querySelector(`[role="tab"][data-${attr}][aria-selected="true"]`);
  if (!on) return;
  rove([...on.parentNode.querySelectorAll('[role="tab"]')], on);
  on.focus({preventScroll: true});
}
const STEP = {ArrowRight: [0, 1], ArrowLeft: [0, -1], ArrowDown: [1, 0], ArrowUp: [-1, 0]};
// Left and right (the steps of a form, numbered: up and down too), Home and End: the tab there, shown at once (one not in
// the line, hidden, passed); Delete: a tab that can be closed (its ✕ after it) closed
function tabKey(ev, tab) {
  const x = tab.nextElementSibling;
  if (ev.key === 'Delete') { if (x && x.matches('button.brx')) { ev.preventDefault(); x.focus({preventScroll: true}); x.click(); } return; }
  const strip = tab.closest('[role="tablist"]'), all = [...strip.querySelectorAll('[role="tab"]')].filter(e => !e.hidden), [dy, dx] = STEP[ev.key] || [0, 0];
  const d = dx || (strip.matches('.stabs') ? dy : 0);
  const to = ev.key === 'Home' ? all[0] : ev.key === 'End' ? all[all.length - 1] : d ? all[(all.indexOf(tab) + d + all.length) % all.length] : null;
  if (!to) return;
  ev.preventDefault();
  if (to === tab) return;
  rove(all, to); to.focus(); to.click();
  if (to.isConnected) return;
  const a = [...to.attributes].find(x => x.name.startsWith('data-'));  // (its strip drawn anew by the click: there again)
  const now = document.querySelector(`[role="tab"][${a.name}="${CSS.escape(a.value)}"]`);
  if (now) now.focus({preventScroll: true});
}
// Up and down, Home and End in a list (data-roving: its items' selector): the item there; Enter opens it, a link
function rovingKey(ev, box) {
  const all = [...box.querySelectorAll(box.dataset.roving)].filter(e => e.checkVisibility()), i = all.indexOf(ev.target);
  const d = (STEP[ev.key] || [0])[0], to = i < 0 ? null : ev.key === 'Home' ? all[0] : ev.key === 'End' ? all[all.length - 1] : d ? all[i + d] || all[i] : null;
  if (!to) return;
  ev.preventDefault();
  rove(all, to); to.focus();
}
// The arrows in the matrix: the link (a phone's: the button) of the next cell that way that has one (not '—', not a folded group), Home and
// End: the row's first and last; in sight, not under the columns and rows that stay
function gridKey(ev, link, grid) {
  const rows = [...grid.tBodies].flatMap(b => [...b.rows]).map(r => [...r.cells].filter(c => !c.matches('.code')).map(c => c.querySelector('.cl'))).filter(r => r.some(Boolean));
  const y = rows.findIndex(r => r.includes(link)), x = y < 0 ? -1 : rows[y].indexOf(link), row = y < 0 ? [] : rows[y].filter(Boolean);
  let to = ev.key === 'Home' ? row[0] : ev.key === 'End' ? row[row.length - 1] : null;
  const s = STEP[ev.key];
  if (!to && !s) return;
  ev.preventDefault();
  if (s) for (let r = y + s[0], c = x + s[1]; !to && rows[r] && c >= 0 && c < rows[r].length; r += s[0], c += s[1]) to = rows[r][c];
  if (!to) return;
  rove(rows.flat().filter(Boolean), to); to.focus({preventScroll: true});
  const cell = to.closest('td');
  revealSel(cell); cell.scrollIntoView({block: 'nearest', inline: 'nearest'});
}
// Enter or space on what is clicked but is neither a link nor a button (asBtn, ROW_TAB: lib/util.js): its click. The
// focus stays on it while that draws it anew, now or once its answer is in, until the user goes on (a key, the mouse,
// the focus elsewhere); of a link to a step (data-sftab, data-cstep) now hidden with its own: on that step's tab
export function wireActKeys() {  // (after wireCombo: an open list keeps its keys)
  let back = null;
  const again = new MutationObserver(() => {
    const e = document.activeElement === document.body && findByKey(document.body, back);
    if (e && e.checkVisibility()) e.focus({preventScroll: true});
  });
  const done = () => { if (back) { back = null; again.disconnect(); } };
  document.addEventListener('pointerdown', done, true);
  document.addEventListener('keydown', done, true);
  document.addEventListener('focusin', ev => { if (back && focusKey(ev.target, document.body).sel !== back.sel) done(); });
  document.addEventListener('keydown', ev => {
    const t = ev.target;
    if (ev.defaultPrevented || !['Enter', ' '].includes(ev.key) || ev.ctrlKey || ev.metaKey || ev.altKey || ev.shiftKey) return;
    if (!t.matches('[role="button"]:not(button, input), tr[tabindex], td[tabindex]') || t.closest('[contenteditable]')) return;
    ev.preventDefault();  // (held down too: space scrolls the page)
    if (ev.repeat) return;
    back = focusKey(t, document.body);
    again.observe(document.body, {childList: true, subtree: true});
    t.click();
    const step = ['sftab', 'cstep'].find(a => t.dataset[a]);
    if (step && !t.checkVisibility()) document.querySelector(`[role="tab"][data-${step}="${CSS.escape(t.dataset[step])}"]`)?.focus({preventScroll: true});
  });
}
export function wireKeys() {
  // (bymouse: the last thing done was a click, the focus a panel's heading gets then is not shown: base.css)
  const by = mouse => document.documentElement.classList.toggle('bymouse', mouse);
  document.addEventListener('pointerdown', () => by(true), true);
  document.addEventListener('keydown', () => by(false), true);
  document.addEventListener('keydown', ev => {
    if (ev.defaultPrevented || ev.isComposing || ev.ctrlKey || ev.metaKey || ev.altKey || ev.shiftKey) return;
    const t = ev.target, grid = t.matches('.cl') && t.closest('[data-grid]'), list = t.closest('[data-roving]');
    if (t.matches('[role="tab"]')) tabKey(ev, t); else if (grid) gridKey(ev, t, grid); else if (list) rovingKey(ev, list);
  });
}

// --- the focus into a panel and back
const openers = new Map();  // (a panel's id → {el: what had the focus when it was opened, sel: a link: it as drawn anew})
export const openedElsehow = id => openers.delete(id);  // (what it shows now was opened by a route: not from there)
export const headOf = panel => panel && panel.querySelector('h3, b[tabindex]');
// (a link as drawn anew: by its box and its URL; asked before what opens the panel draws it anew)
export const linkSel = a => {
  const box = a && a.matches('a[href]') && a.parentElement && a.parentElement.closest('[id]');
  return box && `#${CSS.escape(box.id)} a[href="${CSS.escape(a.getAttribute('href'))}"]`;
};
// A panel opened (by opener: what has the focus; sel: its linkSel): the focus on its heading; show: brought into sight too
export function focusIn(panel, {opener = document.activeElement, sel = linkSel(opener), show = false} = {}) {
  const h = headOf(panel);
  if (!h) return;
  if (opener && opener !== document.body && !panel.contains(opener))
    openers.set(panel.id, {el: opener, sel});
  else openers.delete(panel.id);
  if (!h.hasAttribute('tabindex')) h.tabIndex = -1;
  h.focus({preventScroll: true});
  if (show) reveal(h);
}
// It is closed: the focus back on what opened it, else on what the selector finds; false: neither there
export function focusBack(id, sel) {
  const o = openers.get(id) || {}, find = s => s ? document.querySelector(s) : null;
  const to = [o.el, find(o.sel), find(sel)].find(e => e && e.isConnected && e.checkVisibility());
  openers.delete(id);
  if (to) to.focus({preventScroll: true});
  return !!to;
}
