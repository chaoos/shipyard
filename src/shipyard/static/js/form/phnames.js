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
