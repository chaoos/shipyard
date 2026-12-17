// The names of values a text uses, as the server reads them (studies: keys.py's ANY_PH and EXPR_NAME, script.py's
// ph_names, exprs.py's calc_names): {a}, {a[0]} and each name in arithmetic ({min(a, 8)}, {prod(g) * b[1]}); not a
// function, {sbatch:NAME}, {CODE.prefix}, {{a}} (as it is) nor ${a} (the shell's). Pure
// (no DOM). Less than the server in what does not work out there either: a name after a dot in arithmetic
const W = '\\p{L}\\p{N}_';  // (Python's \w)
const PNAME = `[A-Za-z_][${W}]*`, CODE = `(?:[A-Za-z_][${W}-]*|\\d+)`;
const ONE = `(?:${CODE}:[${W}-]+\\.(?:env|prefix|build|src|variant)|sbatch:${PNAME}|(?:${PNAME}|\\d+)\\.${PNAME}|${PNAME})`;
const IN = `(?:[${W} \\t\\[\\]().,+\\-*\\/%]|(?<=(?<![${W}])sbatch):)*`, EXPR = `${IN}[\\-+*\\/%(]${IN}`;
const PH = new RegExp(`(?<!\\$)\\{\\{${EXPR}\\}\\}|(?<![$\\{])\\{(${EXPR})\\}(?!\\})|(?<!\\$)\\{\\{${ONE}(?:\\[\\d+\\])?\\}\\}|(?<!\\$)\\{(${ONE})(?:\\[(\\d+)\\])?\\}`, 'gu');
const EXPR_NAME = new RegExp(`(?<![${W}.:])((?:sbatch:)?${PNAME})(?:\\[(\\d+)\\])?(?!\\s*\\(|[${W}:])`, 'gu');
const use = (name, i) => ({name, part: i === undefined ? null : +i});
// Of an expression (what is in the braces; a computed value): [{name, part (its [i]; null: the whole)}], sbatch:NAME too
export const exprUses = x => [...String(x ?? '').matchAll(EXPR_NAME)].map(m => use(m[1], m[2]));
const values = us => us.filter(u => !/[.:]/.test(u.name));
export const calcUses = x => values(exprUses(x));
export const phUses = t => values([...String(t ?? '').matchAll(PH)].flatMap(m => m[1] !== undefined ? exprUses(m[1]) : m[2] !== undefined ? [use(m[2], m[3])] : []));
// Of tasks per run: the names in braces, and those around them ({gpus} * 2, gpus * 2)
export const tasksUses = t => [...phUses(t), ...calcUses(String(t ?? '').replace(PH, '1'))];
// Of a line a patch adds: {a}, {a[0]} only, no arithmetic (patches.py's PATCH_PH)
export const patchUses = l => [...String(l ?? '').matchAll(new RegExp(`\\{(${PNAME})(?:\\[(\\d+)\\])?\\}`, 'gu'))].map(m => use(m[1], m[2]));
// Of the computed values ([{name, expr}]): the computed values each name is used in directly ({name: [C, …]}; A → B
// → C: A in B, B in C), a value not in its own
export function viaUses(cs) {
  const out = new Map(), add = (m, n) => out.set(m, [...new Set([...out.get(m) || [], n])]);
  for (const c of cs || []) {
    const n = String(c.name || '').trim();
    if (n) for (const u of calcUses(c.expr)) if (u.name !== n) add(u.name, n);
  }
  return Object.fromEntries(out);
}
// the names used: those used themselves (own, a Set) and those through a computed value that is (via: viaUses; a
// cycle, refused by the server, is not)
export function usedVia(via, own) {
  const used = n => { const seen = new Set(), go = m => own.has(m) || (!seen.has(m) && !!seen.add(m) && (Object.hasOwn(via, m) ? via[m] : []).some(go)); return go(n); };
  return new Set([...Object.keys(via), ...own].filter(used));
}
// The values compiled in, as studies/build.py's build_names: {name: [where]}: those in the fields of the changes to
// the build (f.build: of each code; a computed value there: also what it is made of) and in the lines a patch adds
// (those filled into it: its values, else all; a computed one stays as it is there). code: of that code's only
export function buildNames(f, code = null) {
  const out = {}, codes = ((f.codes || []).length ? f.codes : [f.code]).filter(Boolean), who = c => codes.length > 1 ? ` (${c})` : '';
  const comp = new Map((f.computed || []).map(c => [String(c.name || '').trim(), String(c.expr || '')]).filter(([n]) => n));
  const put = (names, label, deep = true) => {
    const todo = [...names];
    while (todo.length) {
      const n = todo.pop(), had = (out[n] = out[n] || []).includes(label);
      if (had) continue;
      out[n].push(label);
      if (deep && comp.has(n)) todo.push(...[...calcUses(comp.get(n)), ...phUses(comp.get(n))].map(u => u.name));
    }
  };
  const ph = t => phUses(t).map(u => u.name);
  for (const [c, b] of Object.entries(f.build || {})) {
    if (code !== null && c !== code || !codes.includes(c) || !b) continue;
    put(ph(b.ref), 'the branch' + who(c));
    for (const m of b.markers || []) put(ph(m.text), `marker ${String(m.marker || '').trim()} in ${String(m.file || '').trim()}${who(c)}`);
    for (const s of b.scripts || []) put([...(s.values || []), ...(s.src === 'repo' ? ph(s.args) : [])], `script ${s.src === 'repo' && String(s.file || '').trim() || 'on the source'}${who(c)}`);
    for (const [k, label] of [['cmake_args', 'CMake arguments'], ['make_args', 'make arguments']]) put((b[k] || []).flatMap(ph), label + who(c));
  }
  for (const p of f.patches || []) {
    if (code !== null && (p.code || code) !== code) continue;
    const lines = String(p.diff || '').split('\n').filter(l => l.startsWith('+') && !l.startsWith('+++ '));
    const names = [...new Set(lines.flatMap(l => patchUses(l.slice(1)).map(u => u.name)))];
    put(names.filter(n => !Array.isArray(p.values) || p.values.includes(n)), `patch of ${p.file}`, false);
  }
  return out;
}
// The factors of the builds: the study's own values among names (buildNames'), those that go together as one (paired
// values; the scaling's count and grid; {global_size} and {size}): [[names]]
export function buildFactors(f, names) {
  const sc = f.scaling || {}, over = (sc.over || 'nodes').trim() || 'nodes', groups = new Map();
  const keyOf = n => {
    if (sc.kind && [over, over + '_grid'].includes(n)) return 'scale';
    if (sc.kind && ['global_size', 'size'].includes(n)) return 'size';
    if (sc.kind && n === 'local_size') return 'local';
    const a = (f.axes || []).find(x => String(x.name || '').trim() === n);
    return a ? (String(a.zip === true ? 'A' : a.zip || '').trim() ? 'zip:' + String(a.zip === true ? 'A' : a.zip).trim() : 'v:' + n) : null;
  };
  for (const n of names) { const k = keyOf(n); if (k) groups.set(k, [...groups.get(k) || [], n]); }
  return [...groups.values()];
}
