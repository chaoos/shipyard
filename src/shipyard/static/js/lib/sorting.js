// How the page's tables sort (lib/widgets.js: every table by its heads; form/points.js: the points' table, by pages): a
// text's value and two values compared, so that both sort alike. Pure (no DOM)
export const sortColl = new Intl.Collator(undefined, {numeric: true, sensitivity: 'base'});
const SORT_UNIT = {b: 1, kb: 1024, kib: 1024, mb: 1024 ** 2, mib: 1024 ** 2, gb: 1024 ** 3, gib: 1024 ** 3, tb: 1024 ** 4, tib: 1024 ** 4};
// a cell's text: numbers, sizes (kB, MB) and times (3m 4s, 2h ago) by their value, else the text; empty (or — -): null
export function textSortVal(text) {
  const t = String(text ?? '').replace(/\s+/g, ' ').trim();
  if (!t || t === '—' || t === '-') return null;
  let m = /^([-+]?(?:\d[\d,']*(?:\.\d*)?|\.\d+)(?:e[-+]?\d+)?)\s*(%|[kmgt]i?b|b)?$/i.exec(t);
  if (m) return parseFloat(m[1].replace(/[,']/g, '')) * (m[2] && m[2] !== '%' ? SORT_UNIT[m[2].toLowerCase()] : 1);
  m = /^(?:(\d+)d ?)?(?:(\d+)h ?)?(?:(\d+)m ?)?(?:(\d+(?:\.\d+)?)s)?(?: ago)?$/.exec(t);
  if (m && (m[1] || m[2] || m[3] || m[4])) return (+m[1] || 0) * 86400 + (+m[2] || 0) * 3600 + (+m[3] || 0) * 60 + (+m[4] || 0);
  return t;
}
export function sortCmp(a, b, dir) {
  if (a === null || b === null) return a === b ? 0 : a === null ? 1 : -1;  // (empty last, either way)
  const na = typeof a === 'number', nb = typeof b === 'number';
  if (na !== nb) return (na ? -1 : 1) * dir;
  return (na ? a - b : sortColl.compare(a, b)) * dir;
}
