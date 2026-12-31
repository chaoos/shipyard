// Which runs of a study its results, plots and Post-process take: a selection as text (the URL's ?data=, the command
// line, a plot's data in study.toml) and as {use, batches | collects | versions, where}: read (parseSel) and written (selText) as
// the server does (studies/selection.py, which says what each is). Pure: no imports, no DOM.
const SPEC = /^(current|latest|all)(\s+where(?!\S)|$)|^(batches|collects|runs|versions)\s*:/i;
export const NUMBERED = ['batches', 'collects'];  // (of batches: Tries, Runs, Runs)
const COND = /\s*([A-Za-z_]\w*)=((?:"(?:[^"\\]|\\[^])*"|[^\s|"])*(?:\|(?:"(?:[^"\\]|\\[^])*"|[^\s|"])*)*)(?=\s|$)/y;
const PART = /("(?:[^"\\]|\\[^])*"|[^|"])*/y;
// whether a text is a selection itself, not the name of a saved one
export const isSpec = text => SPEC.test(String(text ?? '').trim());
// a selection of its text (empty: current); an Error says what is wrong
export function parseSel(text) {
  text = String(text ?? '').trim();
  if (!text) return {use: 'current'};
  if (!isSpec(text)) throw new Error(`${text}: not a selection of runs`);
  const [, head, where, rest = ''] = /^([^]*?)(?:\s+(where)(?:\s+([^]*))?)?$/i.exec(text), i = head.indexOf(':');
  const use = ((u => u === 'runs' ? 'collects' : u)((i < 0 ? head : head.slice(0, i)).trim().toLowerCase())), xs = (i < 0 ? '' : head.slice(i + 1)).split(',').map(x => x.trim()).filter(Boolean), out = {use};
  const bad = why => new Error(`${text}: ${why}`);
  if ((NUMBERED.includes(use) || use === 'versions') && !xs.length) throw bad(`which ${use}?`);
  if (NUMBERED.includes(use)) {
    const odd = xs.find(x => !/^#?\d+$/.test(x));
    if (odd) throw bad(`${odd} is no number of a ${use === 'collects' ? 'Run' : 'Try or Run'}`);
    out[use] = [...new Set(xs.map(x => +x.replace('#', '')))].sort((a, b) => a - b);
  } else if (use === 'versions') {
    const rs = xs.map(x => {
      const m = /^v?(\d+)(?:\s*-\s*v?(\d+))?$/.exec(x);
      if (!m) throw bad(`${x} is no version, nor a range of them`);
      return [+m[1], +(m[2] || m[1])].sort((a, b) => a - b);
    }).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    out.versions = rs.filter((r, k) => !k || String(r) !== String(rs[k - 1]));
  }
  if (where) {
    const tail = rest.trim();
    if (!tail) throw bad('where what?');
    out.where = {};
    for (let at = 0; at < tail.length;) {
      COND.lastIndex = at;
      const m = COND.exec(tail);
      if (!m) throw bad(`${tail.slice(at).trim()} is no NAME=VALUE`);
      out.where[m[1]] = [...new Set([...(Object.hasOwn(out.where, m[1]) ? out.where[m[1]] : []), ...valuesOf(m[2])])];
      at = COND.lastIndex;
    }
  }
  return out;
}
function valuesOf(text) {  // (of a condition: a|"b c"|d)
  for (const out = [], at = {i: 0}; ;) {
    PART.lastIndex = at.i;
    const m = PART.exec(text)[0];
    out.push(m.replace(/"((?:[^"\\]|\\[^])*)"/g, (q, x) => x.replace(/\\([^])/g, '$1')));
    at.i += m.length;
    if (at.i >= text.length) return out;
    at.i++;
  }
}
// a selection as text (parseSel reads it back)
export function selText(sel) {
  const quoted = v => !v || /[\s|"\\]/.test(v) ? `"${v.replace(/["\\]/g, '\\$&')}"` : v;
  const of = NUMBERED.includes(sel.use) ? ':' + sel[sel.use].join(',') : sel.use === 'versions' ? ':' + sel.versions.map(([a, b]) => a === b ? a : `${a}-${b}`).join(',') : '';
  const where = Object.entries(sel.where || {}).map(([k, vs]) => `${k}=${vs.map(quoted).join('|')}`);
  return sel.use + of + (where.length ? ' where ' + where.join(' ') : '');
}
// numbers as ranges: [1, 2, 3, 7] → [[1, 3], [7, 7]]
export function rangesOf(ns) {
  const out = [];
  for (const n of [...new Set(ns)].sort((a, b) => a - b)) if (out.length && out[out.length - 1][1] === n - 1) out[out.length - 1][1] = n; else out.push([n, n]);
  return out;
}
