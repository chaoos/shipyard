// Tables as cards on a phone: a table with data-cards is drawn a card per row (css/phone.css), each value with its column's
// name before it (data-l on the cell), taken from the table's own header here, so that the two cannot say different things. A
// header's data-l: a shorter name there (empty: none, a value that says what it is); its data-lt: that column is the card's
// title (else the first with a header's text). As display: block takes a table its meaning, table, rows and cells get their
// roles (also those only laid out in another way: a History, .vhlist, .atthist). The header stays: what is sorted by, ticks for all.
// A form's rows of fields (What varies, Never run) get their columns' names the same way, from the line of headings hidden there
import {onWritten} from './paint.js';
import {isPhone, onPhone} from './phone.js';
import {sortTables, thText} from './widgets.js';
const CARD_TABLES = 'table:is([data-cards], .vhlist, .atthist)', dressed = new WeakSet();  // (the rows done: another when drawn anew)

function dressTable(table) {
  const rows = [...table.rows], role = (e, r) => { if (!e.hasAttribute('role')) e.setAttribute('role', r); };
  if (rows.every(tr => dressed.has(tr))) return;
  const heads = rows.length > 1 && [...rows[0].cells].every(c => c.tagName === 'TH') ? [...rows[0].cells] : [];
  const names = heads.map(h => h.dataset.l ?? thText(h)), said = heads.findIndex(h => 'lt' in h.dataset), title = said >= 0 ? said : Math.max(0, heads.findIndex(thText));
  role(table, 'table');
  for (const s of [table.tHead, ...table.tBodies, table.tFoot]) if (s) role(s, 'rowgroup');
  for (const tr of rows) {
    if (dressed.has(tr)) continue;
    dressed.add(tr); role(tr, 'row');
    const head = tr === rows[0] && heads.length, whole = [...tr.cells].reduce((a, c) => a + c.colSpan, 0) === heads.length;
    let at = 0;  // (its column: after one over several)
    [...tr.cells].forEach(c => {
      const i = at;
      at += c.colSpan;
      role(c, c.tagName === 'TD' ? 'cell' : head ? 'columnheader' : 'rowheader');
      if (head || c.colSpan > 1 || (heads.length && !whole)) return;
      if (names[i]) c.dataset.l = names[i];
      if (i === title) c.dataset.lt = '';
    });
  }
}
function dressFields(head) {
  const names = [...head.children].map(e => e.textContent.trim());
  for (let r = head.nextElementSibling; r; r = r.nextElementSibling) {
    if (!r.matches('[data-srow]') || r.dataset.l !== undefined) continue;
    r.dataset.l = names.filter(Boolean).join('\n');
    if (r.matches('.vrow')) names.forEach((n, i) => { if (n && r.children[i]) r.children[i].dataset.l = n; });
  }
}
export function wireCards() {
  // (what paint() writes at once, before its focus and where it was scrolled to are put back: dressed (what sorts,
  // in the header, too) later it is another height, and the page moves under the finger; what others write as it is seen)
  const dress = (el = document) => {
    const up = el.closest && el.closest(CARD_TABLES);
    if (up) dressTable(up);
    el.querySelectorAll(CARD_TABLES).forEach(dressTable);
    el.querySelectorAll('.vrow.vhead, .srow.never.head').forEach(dressFields);
  }, obs = new MutationObserver(() => dress());
  onWritten(el => { if (isPhone()) { sortTables(el); dress(el); } });
  const watch = () => {
    obs.disconnect();
    if (!isPhone()) return;
    obs.observe(document.body, {childList: true, subtree: true});
    dress();
  };
  watch(); onPhone(watch);
}
