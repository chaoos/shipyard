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
