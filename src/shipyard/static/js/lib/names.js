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
  + '|(\\bthe (?:launch command|rank wrapper|run env|sbatch option --.+?) on |\\b\\d+ runs on )(\\S+)'
  + `|(: not on )(${NAMES})(?= \\(no Slurm\\))|(\\bruns have several tasks \\()([^)]*)|^(\\S+)(?= \\S+: )`, 'g');
const namesT = s => s === 'no machine' ? s : s.replace(/[^\s,]+?(?=[:;.)]*(?:[\s,]|$))/g, tT);
// that message with their titles
export const msgT = msg => String(msg ?? '').replace(MSG_NAMES, (all, job, on, group, builds, code, at, where, not, no, tasks, each, point) =>
  job ? job + (on ? ` for ${namesT(on)}` : '') + (group ? ` of ${group} (${builds.split(' + ').map(buildT).join(' + ')})` : code ? ` of ${cT(code)}` : '')
    : tasks ? tasks + each.replace(/[^\s,]+(?=: \d)/g, tT) : (at || not || '') + namesT(where || no || point));
// a name as one types it in a spec (the CLI, the filter): its title if that is one word, else its id
export const specWord = (kind, id) => /^[\w.-]+$/.test(titleOf(kind, id)) ? titleOf(kind, id) : id;
// a cell's reason by title: "{code} stale|rebuilt|not built" (the server's, by id: the code mapped)
export const reasonText = r => { const m = /^(\S+)( stale| rebuilt| not built)$/.exec(r); return m ? cT(m[1]) + m[2] : r; };
