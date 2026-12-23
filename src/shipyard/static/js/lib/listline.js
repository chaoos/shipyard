// A phone's lists (the studies; Configuration's machines and codes) above what is shown: once one of them is open the list
// is folded to a line that says it (css/phone.css .listline, .folded). A tap on the line opens the list below it, another one
// of it chosen folds it again; how it is stays over the polls that draw it anew. Nothing of it in a wide window
import {isPhone, onPhone} from './phone.js';
import {listReveal} from './reveal.js';
const lines = new Map();  // (each list → {now: {key, html} of the one shown, or null; open: the key it was opened by hand at})

function drawLine(list) {
  const L = lines.get(list), on = isPhone() && !!L.now, open = on && L.open === L.now.key;
  list.classList.toggle('folded', on && !open);
  if (!on) { if (L.line) { L.line.remove(); L.line = null; } return; }
  if (!L.line) {
    L.line = document.createElement('button');
    L.line.type = 'button'; L.line.className = 'listline'; L.line.setAttribute('aria-controls', list.id);
    list.before(L.line);
  }
  if (L.html !== L.now.html || !L.line.firstChild) L.line.innerHTML = L.html = L.now.html;
  L.line.setAttribute('aria-expanded', open);
}
// The list as its view draws it (each time): now, the one shown of it, {key, html: what its line says}; null: none (the list
// is all there is to see: open, no line)
export function listLine(list, now) { lines.set(list, {...lines.get(list), now}); drawLine(list); }
// The list opened, or folded, by the user
export function openList(list, open = true) {
  const L = lines.get(list);
  if (!L || !L.now || !isPhone()) return;
  L.open = open ? L.now.key : null;
  drawLine(list);
  if (open) listReveal(list);
}
export function wireListLines() {
  document.addEventListener('click', ev => {
    const b = ev.target.closest('.listline'), a = !b && ev.target.closest('.list a.item[href]'), list = b ? b.nextElementSibling : a && a.closest('.list');
    if (!list || !lines.has(list)) return;
    openList(list, !!b && b.getAttribute('aria-expanded') !== 'true');  // (one of it chosen, the one shown too: folded)
  });
  onPhone(() => { for (const list of lines.keys()) drawLine(list); });
}
