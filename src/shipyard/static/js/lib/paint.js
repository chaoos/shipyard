// A part of the page drawn anew (paint): only when its HTML changed, and what the user has there kept: the field in
// focus (its caret and selection), the <details> opened or closed (those with an id or data-k), where it is scrolled.
// A render that refresh(), loadRun() or loadConfig() starts from a poll or an event passes {poll: true}: while the
// user types, selects or holds a button down in the part it waits, until the focus leaves, the button is let go or
// the selection is gone. A render after the user's own action passes nothing. Counters outside the painted parts
// (#rchecked, #build-stale's label, the nav's activity) are set directly on every refresh.
const last = new WeakMap();  // el → {html, first: its first node then (another node now: written by someone else)}
const pending = new Map();  // el → what draws it once the user is done there: a function (drawn anew) or its HTML
let down = null;  // (where a pointer button is held down)
// A button, a link or a box pressed, not let go yet (a finger: until its click, which comes after it is let go, as does the
// change of the field just left): a part drawn anew now, or moved, would take it away
// from under the mouse, its click lost. What draws by itself then (a change of the field just left, a timer, the answer
// of a call: api) waits until after the click: unpressed(fn), else fn() at once
let press = false;
const onUp = new Set();
export const pressing = () => press;
export const unpressed = fn => { if (press) onUp.add(fn); else fn(); };

// (a field that takes text: typing in it, its caret)
export const isTextEntry = e => !!e && (e.isContentEditable || e.tagName === 'TEXTAREA' || e.tagName === 'SELECT'
  || (e.tagName === 'INPUT' && !/^(checkbox|radio|button|submit|reset|image|file|range|color)$/.test(e.type)));
function busy(el) {
  const ae = document.activeElement, s = document.getSelection();
  return (isTextEntry(ae) && el.contains(ae)) || (!!s && !s.isCollapsed && (el.contains(s.anchorNode) || el.contains(s.focusNode)))
    || (!!down && el.contains(down));
}

// A field found again in the part drawn anew: by its row of the study form (data-srow, the how-manieth of them), its
// job script (data-jcard), its id, data-k or the attribute that names it (else its tag, name, href and data-*), the
// how-manieth match; with its caret, selection and (a textarea) where it is scrolled to. null: not in root.
const NAMED = ['id', 'data-k', 'data-s', 'data-r', 'data-j', 'data-sl', 'data-tg'];
// not these: put there once drawn (lib/widgets.js, config/steps.js, config/editor.js), another once saved (config/keep.js);
// nor a counted id, another each time it is drawn (fl-: lib/widgets.js fieldRow; cfg-KEY-N: config/layers.js' combo boxes)
const LATER = ['data-sortkey', 'data-t0', 'data-typed', 'data-orig'], COUNTED = /^(fl-|cfg-\w+-\d+$)/;
const attrSel = (n, v) => `[${n}="${CSS.escape(v)}"]`;
function selOf(e) {
  const n = NAMED.find(a => e.hasAttribute(a) && !(a === 'id' && COUNTED.test(e.id)));
  if (n) return attrSel(n, e.getAttribute(n)) + (n === 'data-sl' && e.hasAttribute('value') ? attrSel('value', e.getAttribute('value')) : '');
  return e.tagName.toLowerCase() + [...e.attributes].filter(a => a.name === 'name' || a.name === 'href' || (a.name.startsWith('data-') && !LATER.includes(a.name) && !COUNTED.test(a.value)))
    .map(a => attrSel(a.name, a.value)).sort().join('');
}
const cardOf = e => { const c = e.closest('[data-jcard]'); return c ? c.dataset.jcard : null; };
function matches(root, k) {
  const rows = k.row === null ? null : root.querySelectorAll(attrSel('data-srow', k.row)), row = rows && rows[k.ri];
  if (rows && !row) return [];
  return [...(row || root).querySelectorAll(k.sel)].filter(e => (!row || e.closest('[data-srow]') === row) && cardOf(e) === k.card);
}
const hasCaret = e => typeof e.selectionStart === 'number';  // (text inputs and textareas)
export function focusKey(e, root) {
  if (!e || !root || e === root || !root.contains(e)) return null;
  const r = e.closest('[data-srow]'), row = r && root.contains(r) ? r.dataset.srow : null;
  const k = {row, ri: row === null ? -1 : [...root.querySelectorAll(attrSel('data-srow', row))].indexOf(r), card: cardOf(e), sel: selOf(e)};
  k.n = matches(root, k).indexOf(e);
  if (hasCaret(e)) { k.a = e.selectionStart; k.b = e.selectionEnd; k.dir = e.selectionDirection; }
  if (e.tagName === 'TEXTAREA') k.top = e.scrollTop;
  k.tab = e.getAttribute('tabindex');  // (set on it since it was drawn: a heading focused, lib/keys.js focusIn; a table's header, sortable)
  return k;
}
export function findByKey(root, k) {
  if (!k || !root) return null;
  const m = matches(root, k);
  return m[k.n] || m[m.length - 1] || null;
}
// the field (e: known, moved as it is) focused again, its selection (or, k.end: the caret at its end) and its scroll as they were
export function refocus(root, k, e = findByKey(root, k)) {
  if (!e) return null;
  if (k.tab !== null && e.tabIndex < 0 && !e.hasAttribute('tabindex')) e.tabIndex = k.tab;
  if (document.activeElement !== e) e.focus({preventScroll: true});
  if (k.a != null && hasCaret(e)) {
    try { if (k.end) e.setSelectionRange(e.value.length, e.value.length); else e.setSelectionRange(k.a, k.b, k.dir || 'none'); } catch { }
  }
  if (k.top != null) e.scrollTop = k.top;
  return e;
}

const written = [];
// fn(el) right after each write of a part (lib/cards.js: a phone's cards), before anything is put back in it
export const onWritten = fn => { written.push(fn); };
// el.innerHTML = html, kept as the user has it; whether it wrote. poll: wait while the user is busy there (again: what
// draws it then, else this HTML); force: even the same HTML; after(el): right after the write (before the focus);
// focus: the key of the field to focus (default: the one in focus now); differ: only what differs written
// (writeDiff); stay: what this selector finds (a heading) is left in its place when it is the same there (in focus it stays so: not read out again)
export function paint(el, html, {poll = false, force = false, again = null, after = null, focus, differ = false, stay = ''} = {}) {
  if (!el) return false;
  const was = last.get(el);
  if (!force && was && was.html === html && el.firstChild === was.first) { pending.delete(el); return false; }
  if (poll && busy(el)) { pending.set(el, again || html); return false; }
  pending.delete(el);
  const fk = focus !== undefined ? focus : focusKey(document.activeElement, el);
  const top = el.scrollTop, left = el.scrollLeft, scrolls = new Map(), opened = new Map();
  const scrollKeys = () => { let w = 0; return [...el.querySelectorAll('[data-keep], .wrap')].map(e => [e.dataset.keep !== undefined ? 'k:' + e.dataset.keep : 'w:' + w++, e]); };
  const detailKey = d => d.id ? '#' + d.id : 'k:' + d.dataset.k;
  for (const [k, e] of scrollKeys()) scrolls.set(k, {top: e.scrollTop, left: e.scrollLeft, end: e.scrollTop > 0 && e.scrollTop + e.clientHeight >= e.scrollHeight - 4});
  el.querySelectorAll('details[id], details[data-k]').forEach(d => opened.set(detailKey(d), d.open));
  if (differ) writeDiff(el, html); else if (!stay || !writeAround(el, html, stay)) el.innerHTML = html;
  last.set(el, {html, first: el.firstChild});
  if (after) after(el);
  for (const fn of written) fn(el);
  el.querySelectorAll('details[id], details[data-k]').forEach(d => { const o = opened.get(detailKey(d)); if (o !== undefined && d.open !== o) d.open = o; });  // (as the user left it)
  el.scrollTop = top; el.scrollLeft = left;
  for (const [k, e] of scrollKeys()) { const s = scrolls.get(k); if (s) { e.scrollTop = s.end ? e.scrollHeight : s.top; e.scrollLeft = s.left; } }  // (at its end: follows it)
  if (fk) refocus(el, fk);
  return true;
}
// el as html says it, its nodes kept and only what differs in them written: a long part of which little changed (a phone's
// cards, one square chosen) is not laid out anew, nor does it move under the finger. Boxes as html has them (ticked, some)
function writeDiff(el, html) {
  const t = document.createElement('template');
  t.innerHTML = html;
  const fields = [...t.content.querySelectorAll('input, select')];
  sameKids(el, t.content);
  el.querySelectorAll('input, select').forEach((x, i) => { const y = fields[i]; if (x === y) return; if (x.type === 'checkbox') { x.checked = y.checked; x.indeterminate = false; } else if (x.value !== y.value) x.value = y.value; });
}
function sameKids(was, now) {
  let a = [...was.childNodes], b = [...now.childNodes];
  if (a.length !== b.length || a.some((x, i) => x.nodeName !== b[i].nodeName)) {  // (one more, or gone: those before and after it stay)
    const like = (x, y) => !!x && !!y && x.nodeName === y.nodeName && x.className === y.className;
    let i = 0, k = 0;
    while (like(a[i], b[i])) i++;
    while (k < Math.min(a.length, b.length) - i && like(a[a.length - 1 - k], b[b.length - 1 - k])) k++;
    const next = a[a.length - k] || null;
    for (const x of a.slice(i, a.length - k)) x.remove();
    for (const y of b.slice(i, b.length - k)) was.insertBefore(y, next);
    a = [...a.slice(0, i), ...a.slice(a.length - k)]; b = [...b.slice(0, i), ...b.slice(b.length - k)];
  }
  a.forEach((x, i) => {
    const y = b[i];
    if (x.isEqualNode(y)) return;
    if (x.nodeType !== 1) { x.data = y.data; return; }
    for (const n of x.getAttributeNames()) if (!y.hasAttribute(n)) x.removeAttribute(n);
    for (const n of y.getAttributeNames()) if (x.getAttribute(n) !== y.getAttribute(n)) x.setAttribute(n, y.getAttribute(n));
    sameKids(x, y);
  });
}
// el.innerHTML = html, but for what sel finds there, the same in both: that and the boxes it is in stay, what is around them is
// put anew; false: nothing written (not in both, another text, not as deep)
function writeAround(el, html, sel) {
  const t = document.createElement('template'), up = (e, root) => { const out = []; for (; e && e !== root; e = e.parentNode) out.unshift(e); return out; };
  t.innerHTML = html;
  const was = el.querySelector(sel), now = t.content.querySelector(sel), old = up(was, el), neu = up(now, t.content);
  if (!was || !now || was.innerHTML !== now.innerHTML || old.length !== neu.length || old.some((e, i) => e.tagName !== neu[i].tagName || e.className !== neu[i].className)) return false;
  old.forEach((e, i) => {
    const box = e.parentNode, all = [...neu[i].parentNode.childNodes], k = all.indexOf(neu[i]);
    for (const n of [...box.childNodes]) if (n !== e) n.remove();
    e.before(...all.slice(0, k)); e.after(...all.slice(k + 1));
  });
  return true;
}
// What is around a part of el (keep: a child of its box) drawn anew, the part left as it is (what is typed in it, its
// caret, its undo); html: the whole, a [data-slot] in place of the part. false: nothing written, it has no place there
export function paintAround(el, html, keep) {
  const t = document.createElement('template');
  t.innerHTML = html;
  const slot = t.content.querySelector('[data-slot]');
  if (!slot || slot.parentNode.parentNode !== t.content || keep.parentNode.parentNode !== el) return false;
  const ae = document.activeElement, fk = keep.contains(ae) ? null : focusKey(ae, el), all = [...slot.parentNode.childNodes], i = all.indexOf(slot);
  for (const n of [...keep.parentNode.childNodes]) if (n !== keep) n.remove();
  keep.before(...all.slice(0, i)); keep.after(...all.slice(i + 1));
  last.delete(el);
  for (const fn of written) fn(el);
  if (fk) refocus(el, fk);
  return true;
}
function flush() {  // (the renders that waited: drawn, where the user is done)
  if (!press) for (const fn of onUp) { onUp.delete(fn); fn(); }
  for (const el of [...pending.keys()]) {
    const p = pending.get(el);
    if (p === undefined) continue;  // (drawn meanwhile, by another's)
    if (!el.isConnected) { pending.delete(el); continue; }
    if (busy(el)) continue;
    pending.delete(el);
    if (typeof p === 'function') p(); else paint(el, p);
  }
}
export function wirePaint() {
  let late = 0;  // (a finger let go, its click yet to come; none comes: after a while)
  const up = () => { clearTimeout(late); late = 0; down = null; press = false; setTimeout(flush, 0); };  // (after its click)
  document.addEventListener('pointerdown', ev => { clearTimeout(late); late = 0; down = ev.target; press = ev.button === 0 && !isTextEntry(ev.target); }, true);
  document.addEventListener('pointerup', ev => { if (ev.pointerType === 'touch') late = setTimeout(up, 400); else up(); }, true);
  document.addEventListener('click', () => { if (late) up(); }, true);
  document.addEventListener('pointercancel', up, true);
  document.addEventListener('pointermove', ev => { if (press && !ev.buttons && !late) up(); }, true);  // (let go unseen: a scroll bar, a menu of the browser)
  window.addEventListener('blur', () => { if (press) up(); });
  document.addEventListener('focusout', () => setTimeout(flush, 0));  // (once the focus has moved)
  document.addEventListener('selectionchange', () => { if (pending.size && document.getSelection().isCollapsed) flush(); });
}
