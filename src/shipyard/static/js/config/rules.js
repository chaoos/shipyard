// The configuration editor's own checks of a value as it is typed, in the server's words (forms.py, names.py, the
// title's rule of editing.py): each the problem, null if none; and the server's message as its field shows it. No
// imports: node tests them (tests/unit/test_page_logic.py)

// How many [ ] and { } are open at the end of text, outside of strings and # comments (forms.bracket_depth)
function bracketDepth(text) {
  let depth = 0, q = null, comment = false;
  for (const ch of text) {
    if (comment) comment = ch !== '\n';
    else if (q) { if (ch === q) q = null; }
    else if (ch === '"' || ch === "'") q = ch;
    else if (ch === '[' || ch === '{') depth++;
    else if (ch === ']' || ch === '}') depth--;
    else if (ch === '#') comment = true;
  }
  return depth;
}
// vars as name = value lines (forms.parse_vars; a list over several lines one entry): [{line, msg}], every problem
export function varsProblems(text) {
  const entries = [], out = [], first = {};
  let cur = null;
  String(text || '').split('\n').forEach((line, i) => {
    if (cur && bracketDepth(cur[1]) > 0) { cur[1] += '\n' + line; return; }  // (a list or table that goes on)
    if (cur) { entries.push(cur); cur = null; }
    if (line.trim() && !line.trim().startsWith('#')) cur = [i + 1, line];
  });
  if (cur) entries.push(cur);
  for (const [n, line] of entries) {
    const at = line.indexOf('=');
    if (at < 0) { out.push({line: n, msg: 'expected name = value'}); continue; }
    const k = line.slice(0, at).trim();
    if (!/^[A-Za-z_]\w*$/.test(k)) out.push({line: n, msg: `'${k}' is no name (letters, digits, _)`});
    else if (k in first) out.push({line: n, msg: `${k} again (first on line ${first[k]})`});
    else first[k] = n;
  }
  return out;
}
// a count (max_builds, runs at once): empty, or 1 or more
export const countProblem = text => { const t = String(text || '').trim(); return !t || (/^\d+$/.test(t) && +t >= 1) ? null : 'a number, 1 or more'; };
// the title of machine or code id (kind: machines, codes), among titles {id: its title or id} of that kind: one line
// of at most 80, no other's id nor another's title (without case); isNew: one is needed
export function titleProblem(text, kind, id, titles, isNew) {
  const t = String(text || '').trim(), what = kind.slice(0, -1), low = t.toLowerCase();
  if (!t) return isNew ? `a title: the name shown (the id is given: ${id})` : null;
  if (t.length > 80 || /[\x00-\x1f\x7f]/.test(t)) return 'one line of text, at most 80 characters';
  const ids = Object.keys(titles || {}).filter(j => j !== id);
  const j = ids.find(j => j.toLowerCase() === low);
  if (j !== undefined) return `"${t}" is the id of ${what} ${j} (titles are unique, and no other's id)`;
  const k = ids.find(j => String(titles[j]).toLowerCase() === low);
  return k !== undefined ? `"${t}" is also the title of ${what} ${k} (titles are unique)` : null;
}
// an environment's name (names.VARIANT_RE, in VARIANT_RULE's words)
const VARIANT_RULE = 'letters, digits, _, -, . and : (not first), parts separated by /';
const VARIANT_RE = /^[\p{L}\p{N}_-][\p{L}\p{N}_.:-]*(?:\/[\p{L}\p{N}_-][\p{L}\p{N}_.:-]*)*$/u;
export const envNameProblem = text => { const t = String(text || '').trim(); return !t ? 'a name: ' + VARIANT_RULE : VARIANT_RE.test(t) ? null : VARIANT_RULE; };
// a server's message at its field: without the machine or code (and block) it names ('machines.local flags, line 1:
// …': 'flags, line 1: …'); a block's name has no spaces, but may have : and / (gnu:12, a100/st26)
export const fieldMessage = msg => String(msg || '').replace(/^(machines|codes)\.[\w-]+(\.(envs|on|variants)\.\S+|\.by\.[^\s.]+\.\S+|\.title)?(:\s*|\s+)/, '');
