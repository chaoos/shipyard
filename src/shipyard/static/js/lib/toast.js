// The toasts: a stack at the bottom, newest last, at most 4. An info toast goes after its ms (not while the mouse or the
// focus is on it); an error stays until closed (✕, or Escape on it). The same text again: that one counts (×2).
import {buildMsgT, msgT} from './names.js';
import {closeBtn, esc} from './util.js';

const MAX = 4;
const shown = [];  // ({el, msg, kind, ms, n, left, since, t, hover, focus}), oldest first

function close(r) {
  clearTimeout(r.t); r.el.remove();
  const i = shown.indexOf(r); if (i >= 0) shown.splice(i, 1);
}
function run(r) {  // (its timer, with the time left: an info toast neither hovered nor focused)
  clearTimeout(r.t); r.t = null;
  if (r.kind === 'error' || r.hover || r.focus) return;
  r.since = Date.now(); r.t = setTimeout(() => close(r), r.left);
}
function hold(r) {
  if (r.t) { clearTimeout(r.t); r.t = null; r.left = Math.max(0, r.left - (Date.now() - r.since)); }
}

// opts: ms (a number, as it was), or {kind: 'info'|'error', ms, action: {label, fn}}
export function toast(msg, opts = 3500) {
  const o = typeof opts === 'number' ? {ms: opts} : opts || {};
  const kind = o.kind === 'error' ? 'error' : 'info', ms = o.ms || 3500;
  msg = String(msg);
  const was = shown.find(r => r.msg === msg && r.kind === kind);
  if (was) {
    was.n++; was.el.querySelector('.tmsg').textContent = `${msg} ×${was.n}`;
    was.left = ms; run(was);  // (its timer anew)
    const b = was.el.querySelector('.tact'); if (b && o.action) b.onclick = () => { close(was); o.action.fn(); };  // (Undo: the last one's)
    return;
  }
  const box = document.getElementById('toasts');
  if (!box) return;
  const el = document.createElement('div');
  el.className = kind === 'error' ? 'toast err' : 'toast';
  el.setAttribute('role', kind === 'error' ? 'alert' : 'status');
  el.innerHTML = `<span class="tmsg">${esc(msg)}</span>${o.action ? `<button class="small tact">${esc(o.action.label)}</button>` : ''}${closeBtn('', 'Close', 'tx')}`;
  const r = {el, msg, kind, ms, n: 1, left: ms, since: 0, t: null, hover: false, focus: false};
  el.querySelector('.tx').onclick = () => close(r);
  if (o.action) el.querySelector('.tact').onclick = () => { close(r); o.action.fn(); };
  el.addEventListener('mouseenter', () => { r.hover = true; hold(r); });
  el.addEventListener('mouseleave', () => { r.hover = false; run(r); });
  el.addEventListener('focusin', () => { r.focus = true; hold(r); });
  el.addEventListener('focusout', ev => { if (!el.contains(ev.relatedTarget)) { r.focus = false; run(r); } });
  el.addEventListener('keydown', ev => { if (ev.key === 'Escape') { ev.preventDefault(); close(r); } });
  while (shown.length >= MAX) close(shown.find(x => x.kind !== 'error') || shown[0]);  // (the oldest info first)
  shown.push(r); box.appendChild(el); run(r);
}
// An error (an ApiError, an Error, a text): stays until closed
export const toastError = (e, prefix = '') => toast(prefix + buildMsgT(msgT(e && e.message || String(e))), {kind: 'error'});
// The errors that begin so, no longer true: gone
export const toastGone = prefix => shown.filter(r => r.kind === 'error' && r.msg.startsWith(prefix)).forEach(close);
