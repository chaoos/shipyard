// The pages of a long table: how many rows on one, which to go to. Pure (no DOM)
// (the pages to go to: all of up to 9, else the first, the last and two on each side of this one)
function pageNums(page, pages) {
  if (pages <= 9) return [...Array(pages).keys()];
  const out = [];
  for (let i = 0; i < pages; i++) if (i === 0 || i === pages - 1 || Math.abs(i - page) <= 2) out.push(i);
  return out;
}
// The strips: sizes (0: all) and pages, of page (from 0) with size rows; at: their buttons' attributes data-ATsize="N",
// data-ATpage="N", what: whose rows ("points"). The page asked for by pageTo: its data-ATpage and the one shown
export function pagesHtml({page, pages, size, sizes, at, what}) {
  const btn = (i, label, name, off = '') => `<button type="button" data-${at}page="${i}" aria-label="${name}"${i === page ? ' class="on" aria-current="page"' : ''}${off ? ` disabled data-off="${off}"` : ''}>${label}</button>`;
  let last = -1;
  const nums = pageNums(page, pages).map(i => { const gap = i > last + 1 ? '<span class="meta">…</span>' : ''; last = i; return gap + btn(i, i + 1, `page ${i + 1}`); }).join('');
  return `<span class="seg" role="group" aria-label="${what} on a page">${sizes.map(n =>
    `<button type="button" data-${at}size="${n}" class="${size === n ? 'on' : ''}" aria-pressed="${size === n}">${n || 'all'}</button>`).join('')}</span>
    ${pages > 1 ? `<nav class="seg" aria-label="pages of the ${what}">${btn('prev', '‹', 'the page before', page === 0 && 'This is the first page')}${nums}${btn('next', '›', 'the next page', page === pages - 1 && 'This is the last page')}</nav>` : ''}`;
}
export const pageTo = (to, page) => to === 'prev' ? page - 1 : to === 'next' ? page + 1 : +to;
