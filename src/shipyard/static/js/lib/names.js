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
// a name as one types it in a spec (the CLI, the filter): its title if that is one word, else its id
export const specWord = (kind, id) => /^[\w.-]+$/.test(titleOf(kind, id)) ? titleOf(kind, id) : id;
// a cell's reason by title: "{code} stale|rebuilt|not built" (the server's, by id: the code mapped)
export const reasonText = r => { const m = /^(\S+)( stale| rebuilt| not built)$/.exec(r); return m ? cT(m[1]) + m[2] : r; };
