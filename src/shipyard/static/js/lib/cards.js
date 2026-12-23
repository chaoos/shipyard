// Tables as cards on a phone: a table with data-cards is drawn a card per row (css/phone.css), each value with its column's
// name before it (data-l on the cell), taken from the table's own header here, so that the two cannot say different things. A
// header's data-l: a shorter name there (empty: none, a value that says what it is); its data-lt: that column is the card's
// title (else the first with a header's text). As display: block takes a table its meaning, table, rows and cells get their
// roles (also those only laid out in another way: a History, .vhlist, .atthist). The header stays: what is sorted by, ticks for all
import {isPhone, onPhone} from './phone.js';
import {thText} from './widgets.js';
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
    const head = tr === rows[0] && heads.length;
    [...tr.cells].forEach((c, i) => {
      role(c, c.tagName === 'TD' ? 'cell' : head ? 'columnheader' : 'rowheader');
      if (head || c.colSpan > 1 || tr.cells.length !== (heads.length || tr.cells.length)) return;
      if (names[i]) c.dataset.l = names[i];
      if (i === title) c.dataset.lt = '';
    });
  }
}
export function wireCards() {
  const dress = () => document.querySelectorAll(CARD_TABLES).forEach(dressTable), obs = new MutationObserver(dress);
  const watch = () => {
    obs.disconnect();
    if (!isPhone()) return;
    obs.observe(document.body, {childList: true, subtree: true});
    dress();
  };
  watch(); onPhone(watch);
}
