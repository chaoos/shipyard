// Machines and codes by their titles: the id stays the key (files, routes, the API, data-*), the title is what is shown
import {app} from '../app.js';
import {esc} from './util.js';
// {machines: {id: title}, codes: {id: title}}, as the server sends it (/api/state, /api/config, /api/studies)
export function setTitles(t) {
  if (t) app.titles = {machines: t.machines || {}, codes: t.codes || {}};
}
export const titleOf = (kind, id) => ((app.titles || {})[kind] || {})[id] || id;
// its title, escaped; the id in a tooltip when they differ
export const nameHtml = (kind, id) => titleOf(kind, id) === id ? esc(id) : `<span title="id ${esc(id)}">${esc(titleOf(kind, id))}</span>`;
// the entries of an object keyed by ids, in the server's order (JSON puts number keys first), then any others
export const inOrder = (obj, order) => [...(order || []).filter(k => k in (obj || {})), ...Object.keys(obj || {}).filter(k => !(order || []).includes(k))].map(k => [k, obj[k]]);
export const mT = id => titleOf('machines', id);
export const cT = id => titleOf('codes', id);
// a target (M%E) by its machine's title
export const tT = t => { const i = (t || '').indexOf('%'); return i < 0 ? mT(t) : mT(t.slice(0, i)) + t.slice(i); };
// a build of a study (CODE:VARIANT, CODE:VARIANT@REF) by its code's title
export const buildT = b => { const i = (b || '').indexOf(':'); return i < 0 ? cT(b) : cT(b.slice(0, i)) + b.slice(i); };
export const buildsT = bs => (bs || []).map(buildT).join(' + ');  // (several: a run group's)
// the build a run runs (its instance: VARIANT[…]); of a run group (CODE:VARIANT|CODE:VARIANT) each, by its code's title
export const instT = inst => (inst || '').includes('|') ? buildsT(inst.split('|').filter(Boolean)) : inst || '';
// The scaling's whole problem is {global_size}; size is its name of before, the key that stays (points, runs, saved plots):
// shown as global_size, and global_size beside it left out (the same value). alias: the study has it (the server's size_alias)
const sizeAlias = () => !!(app.runData || {}).size_alias;
export const valueTitle = (n, alias = sizeAlias()) => alias && n === 'size' ? 'global_size' : n;
export const shownNames = (ns, alias = sizeAlias()) => alias && ns.includes('size') ? ns.filter(n => n !== 'global_size') : ns;
// The scaling's two sizes: the one given (strong: the whole problem; weak: the problem per one of over) and the one worked out
// of it (how); {size} is {global_size}'s name of before, the same value
export function sizeNames(sc) {
  const over = ((sc || {}).over || 'nodes').trim() || 'nodes';
  return (sc || {}).kind === 'weak' ? {given: 'local_size', derived: 'global_size', how: `local size × ${over}`}
    : {given: 'global_size', derived: 'local_size', how: `global size / ${over}`};
}
// a value of a point as shown: the value code (a study of several codes) by its title
export const shownVal = (n, v) => n === 'code' && typeof v === 'string' ? cT(v) : v;
// that, escaped, with the machine's id in a tooltip (nameHtml)
export const targetHtml = t => { const i = (t || '').indexOf('%'); return i < 0 ? nameHtml('machines', t) : nameHtml('machines', t.slice(0, i)) + esc(t.slice(i)); };
// What a server's message names by id, of a study's job script: its machines (' for daint, eiger'; 'no machine': the study's
// own with none left), whose it is (' of CODE', ' of run group 2 (A:a + B:b)': one per code and run group), and where a launch
// command or runs are ('on daint', 'daint n=1: …'); as the command line's MSG_NAMES (cli/text.py)
const NAMES = '[^\\s,]+(?:, (?!line \\d|or )[^\\s,]+)*';
export const JOB_FOR = ` for (no machine|${NAMES})`, JOB_OF = ' of (?:(run group \\d+) \\(([^)]*)\\)|((?!run group \\d)[^\\s,:;()]+))';
const MSG_NAMES = new RegExp(`(\\b[Jj]ob script|\\btasks per run\\*?)(?:${JOB_FOR})?(?:${JOB_OF})?`
  + '|(\\bthe (?:launch command|rank wrapper|run env|sbatch option --.+?) on |\\b(?:\\d+ runs|run \\d+) on )(\\S+)'
  + `|(: not on )(${NAMES})(?= \\(no Slurm\\))|(\\bruns have several tasks \\()([^)]*)|^(\\S+)(?= \\S+: )`, 'g');
const namesT = s => s === 'no machine' ? s : s.replace(/[^\s,]+?(?=[:;.)]*(?:[\s,]|$))/g, tT);
// that message with their titles
export const msgT = msg => String(msg ?? '').replace(MSG_NAMES, (all, job, on, group, builds, code, at, where, not, no, tasks, each, point) =>
  job ? job + (on ? ` for ${namesT(on)}` : '') + (group ? ` of ${group} (${builds.split(' + ').map(buildT).join(' + ')})` : code ? ` of ${cT(code)}` : '')
    : tasks ? tasks + each.replace(/[^\s,]+(?=: \d)/g, tT) : (at || not || '') + namesT(where || no || point));
// A build's message with the titles: the builds it names (CODE@M%E:VARIANT), its machine ('failed on M%E: …', 'M: Connection
// closed'), its code ('CODE: circular needs …', 'needs CODE:VARIANT'); only what is an id of one (a path, a host: as it is)
const ID = '([\\w.-]*\\w)', BUILD_NAMES = new RegExp(`(^|[\\s(])${ID}@${ID}|(\\b(?:failed|not set|installed\\)|not built|shipyard) on |^tunnel: )${ID}(?![\\w/])`
  + `|(\\bneeds )${ID}(?=:\\S)|^${ID}(?=: (?:circular needs|vars\\.)| has no (?:variant|list_)|:\\S+ is not built)|^${ID}(?=: | has no environment)`, 'g');
export const buildMsgT = msg => String(msg ?? '').replace(BUILD_NAMES, (all, pre, code, at, on, m, needs, dep, c, first) => {
  const {machines, codes} = app.titles;
  return code ? (code in codes && at in machines ? `${pre}${cT(code)}@${mT(at)}` : all) : m ? on + mT(m) : dep ? needs + cT(dep) : c ? cT(c) : first in machines ? mT(first) : cT(first);
});
// a name as one types it in a spec (the CLI, the filter): its title if that is one word, else its id
export const specWord = (kind, id) => /^[\w.-]+$/.test(titleOf(kind, id)) ? titleOf(kind, id) : id;
// a cell's reason by title: "{code} stale|rebuilt|not built" (the server's, by id: the code mapped)
export const reasonText = r => { const m = /^(\S+)( stale| rebuilt| not built)$/.exec(r); return m ? cT(m[1]) + m[2] : r; };
// Names of one kind (a machine's environments: gpu/mi300/prgenv-gnu/25.07:v12, cpu/mi300/…) each by what tells it from the
// others, short enough for a phone's column: its parts (between / and _) that not all of them have, of those that come
// together only the first; as they are where that says nothing
export function shortNames(names) {
  const parts = names.map(n => [...new Set(n.split(/[\/_]/).filter(Boolean))]), at = new Map(), keep = new Set();
  parts.forEach((ps, i) => { for (const p of ps) at.set(p, (at.get(p) || '') + i + ' '); });
  const seen = new Set([names.map((n, i) => i + ' ').join('')]);  // (in all of them)
  for (const [p, where] of at) if (!seen.has(where)) { seen.add(where); keep.add(p); }
  const out = parts.map(ps => ps.filter(p => keep.has(p)).join(' '));
  return out.every((n, i) => n && out.indexOf(n) === i) ? out : names;
}
