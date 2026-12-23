// The points' table of What varies, drawn (its rows: form/points.js): what varies, then, set apart, what is derived of
// it; a filter above it, only those with a problem, its heads sort, pages below. How one looks at it, not the study:
// app.ptTable, of the study open (another: anew), no field of the form (.notform)
import {app} from '../app.js';
import {msgT, tT} from '../lib/names.js';
import {paint} from '../lib/paint.js';
import {$, esc} from '../lib/util.js';
import {errHtml} from './fields.js';
import {filterPoints, pointTable, sortPoints} from './points.js';

const SIZES = [25, 50, 100, 0];  // (rows on a page; 0: all)
function ptState() {
  const of = app.runNew ? '\0new' : app.runSel;
  if (!app.ptTable || app.ptTable.of !== of) {
    let size = SIZES[0];
    try { const s = localStorage.getItem('shipyard.points'); if (s !== null && SIZES.includes(+s)) size = +s; } catch { }
    app.ptTable = {of, q: '', sort: null, dir: 1, size, page: 0, bad: false};
  }
  return app.ptTable;
}
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
// (the pages to go to: all of up to 9, else the first, the last and two on each side of this one)
function pageNums(page, pages) {
  if (pages <= 9) return [...Array(pages).keys()];
  const out = [];
  for (let i = 0; i < pages; i++) if (i === 0 || i === pages - 1 || Math.abs(i - page) <= 2) out.push(i);
  return out;
}
// {bar, count, table} of the preview's points as app.ptTable has them; null: no points (yet)
function ptView() {
  const p = app.runPrev;
  if (!p || !p.runs || !p.runs.length) return null;
  const S = ptState(), {cols, rows, where} = pointTable(p.runs, app.runForm || {}), first = cols.findIndex(c => c.derived), nd = first < 0 ? 0 : cols.length - first;
  const given = first < 0 ? cols : cols.slice(0, first), der = first < 0 ? [] : cols.slice(first), bads = rows.some(r => r.problem);
  const col = S.sort === 'where' ? (where ? 'where' : null) : S.sort === null ? null : cols.findIndex(c => c.key === S.sort), on = col !== null && col !== -1;
  const f = filterPoints(S.bad && bads ? rows.filter(r => r.problem) : rows, S.q, cols), shown = sortPoints(f.rows, on ? col : null, S.dir);
  const size = S.size || shown.length || 1, pages = Math.max(1, Math.ceil(shown.length / size));
  S.page = Math.max(0, Math.min(S.page, pages - 1));  // (fewer now: the last there is)
  const all = new Set(rows.map(r => r.slug)).size, some = new Set(shown.map(r => r.slug)).size;
  const count = (some === all && rows.length === shown.length ? plural(all, 'point') : `${some} of ${plural(all, 'point')}`)
    + (f.unknown.length ? ` (no value ${f.unknown.map(n => `{${n}}`).join(', ')})` : '');
  const sorted = key => S.sort === key && on;
  const sortTh = (key, label, cls, tip) => `<th class="${cls}${sorted(key) ? (S.dir > 0 ? ' sort-asc' : ' sort-desc') : ''}"${tip ? ` title="${esc(tip)}"` : ''}${sorted(key) ? ` aria-sort="${S.dir > 0 ? 'ascending' : 'descending'}"` : ''}><button type="button" class="ptsort" data-ptsort="${esc(key)}" title="${esc((tip ? tip + '\n' : '') + 'sort by it (again: down, a third time: as the study has them)')}">${label}</button></th>`;
  const th = (c, i) => sortTh(c.key, `{${esc(c.title)}}`, `mono${i === 0 && c.derived ? ' pd' : ''}`, c.tip);
  const td = (x, i) => `<td class="mono${i === first ? ' pd' : ''}">${typeof x === 'object' ? `<span class="meta" title="${esc(x.why)}">${esc(x.why)}</span>` : esc(x)}</td>`;
  const bad = r => `<span class="bad" title="${esc(msgT(r.problem))}">${errHtml(r.problem)}</span>`;
  const whereTd = r => where ? `<td class="ptwhere">${r.where ? r.where.map(w => `<div>${esc(tT(w.target))}${w.unit ? ` <span class="meta">${esc(w.unit)}</span>` : ''}</div>`).join('') : '<span class="meta">each</span>'}</td>` : '';
  const page = shown.slice(S.page * size, (S.page + 1) * size);
  const table = `<div class="ptscroll"><table class="runs ptable" data-nosort>${nd ? `<tr><th colspan="${given.length + (where ? 1 : 0)}"></th><th colspan="${nd}" class="pd"><i>derived</i></th><th></th></tr>` : ''}
    <tr>${given.map(th).join('')}${where ? sortTh('where', 'machine', '', '') : ''}${der.map(th).join('')}<th></th></tr>${page.map(r =>
    `<tr>${r.cells.slice(0, given.length).map(td).join('')}${whereTd(r)}${r.problem && nd ? `<td class="pd" colspan="${nd + 1}">${bad(r)}</td>`
      : `${r.cells.slice(given.length).map((x, i) => td(x, i + given.length)).join('')}<td>${r.problem ? bad(r) : ''}</td>`}</tr>`).join('')}</table></div>
    ${!shown.length ? `<p class="meta">No point is as the filter asks.</p>` : ''}`;
  const pgBtn = (i, label, name, off = '') => `<button type="button" data-ptpage="${i}" aria-label="${name}"${i === S.page ? ' class="on" aria-current="page"' : ''}${off ? ` disabled data-off="${off}"` : ''}>${label}</button>`;
  let last = -1;
  const nums = pageNums(S.page, pages).map(i => { const gap = i > last + 1 ? '<span class="meta">…</span>' : ''; last = i; return gap + pgBtn(i, i + 1, `page ${i + 1}`); }).join('');
  const bar = rows.length > SIZES[0] ? `<div class="mbar ptpages notform"><span class="seg" role="group" aria-label="points on a page">${SIZES.map(n =>
    `<button type="button" data-ptsize="${n}" class="${S.size === n ? 'on' : ''}" aria-pressed="${S.size === n}">${n || 'all'}</button>`).join('')}</span>
    ${pages > 1 ? `<nav class="seg" aria-label="pages of the points">${pgBtn('prev', '‹', 'the page before', S.page === 0 && 'This is the first page')}${nums}${pgBtn('next', '›', 'the next page', S.page === pages - 1 && 'This is the last page')}</nav>` : ''}</div>` : '';
  const head = rows.length > 1 ? `<div class="mbar ptbar notform"><input type="search" id="sf-ptq" value="${esc(S.q)}" placeholder="filter: words, n>=2, SOLVER=cg,gmres" aria-label="filter the points" title="words, each somewhere in a row; a value by its name: NAME=a,b (one of them), !=, <, >, <=, >= (n>=2 n<=8)" spellcheck="false" autocomplete="off">
    ${bads ? `<label class="meta"><input type="checkbox" data-ptbad ${S.bad ? 'checked' : ''}> only with a problem</label>` : ''}
    <span class="meta" role="status" aria-live="polite" data-ptcount>${esc(count)}</span></div>` : '';
  return {head, count, table: table + bar};
}
// The table (with what is built of it), as the preview's points are now
export function pointsHtml() {
  const p = app.runPrev, v = ptView();
  if (!v) return '';
  const insts = new Set(p.runs.filter(r => r.instance && r.instance.includes('+')).map(r => r.target + ' ' + r.instance));
  const builds = insts.size ? `<div class="meta">→ ${insts.size} build${insts.size > 1 ? 's' : ''} (one per combination of the values used at compile time, per machine and variant)</div>` : '';
  return `${builds}${v.head}<div id="sf-pttab">${v.table}</div>`;
}
function redraw() {  // (the table and its pages only: the filter as typed, its caret; the count said)
  const v = ptView(), c = $('#sf-points [data-ptcount]');
  if (!v) return;
  if (c && c.textContent !== v.count) c.textContent = v.count;
  paint($('#sf-pttab'), v.table, {force: true});
}
export function wirePoints() {
  document.addEventListener('input', ev => {
    if (ev.target.id !== 'sf-ptq' || !app.ptTable) return;
    app.ptTable.q = ev.target.value; app.ptTable.page = 0; redraw();
  });
  document.addEventListener('change', ev => {
    if (!ev.target.matches || !ev.target.matches('#sf-points [data-ptbad]') || !app.ptTable) return;
    app.ptTable.bad = ev.target.checked; app.ptTable.page = 0; redraw();
  });
  document.addEventListener('click', ev => {
    const b = ev.target.closest && ev.target.closest('#sf-points :is([data-ptsort], [data-ptsize], [data-ptpage])'), S = app.ptTable;
    if (!b || !S) return;
    if (b.dataset.ptsort !== undefined) {  // (up, down, as the study has them)
      const k = b.dataset.ptsort;
      if (S.sort !== k) { S.sort = k; S.dir = 1; } else if (S.dir > 0) S.dir = -1; else { S.sort = null; S.dir = 1; }
      S.page = 0;
    } else if (b.dataset.ptsize !== undefined) {  // (the first row shown stays in sight)
      const n = +b.dataset.ptsize;
      S.page = n && S.size ? Math.floor(S.page * S.size / n) : 0; S.size = n;
      try { localStorage.setItem('shipyard.points', String(n)); } catch { }
    } else { const to = b.dataset.ptpage; S.page = to === 'prev' ? S.page - 1 : to === 'next' ? S.page + 1 : +to; }
    redraw();
  });
}
