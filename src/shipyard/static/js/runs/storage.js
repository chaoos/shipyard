// The Overview's Storage, beside its node-hours: what the study takes on disk by machine and environment, here (its files
// copied back and what was made of them here, its results and own files: measured when the Overview is shown and when more
// files were copied back) and on its machines (measured when asked for, each kept with when that was: runs/storage.py)
import {app} from '../app.js';
import {mT, tT} from '../lib/names.js';
import {api, esc, fmtMem, fmtWhen, sumOf} from '../lib/util.js';
import {view} from '../nav.js';
import {runList} from './study.js';
let ovStore = null, storeWant = null, storeN = 0;  // ({study, at: its files_at then, here, there, or failed; asking, errors: {machine: why}}; the study last asked of; of each answer another)
const storeUrl = name => `/api/study/${encodeURIComponent(name)}/storage`;
const filesAt = name => ((Array.isArray(runList) && runList.find(s => s.name === name)) || {}).files_at || 0;
export const ovStorageTag = () => ovStore && `${ovStore.study}:${storeN}`;
export async function loadOvStorage(name, force = false) {
  const at = filesAt(name), had = ovStore && ovStore.study === name ? ovStore : null;
  if (!force && (had ? had.at === at : storeWant === name)) return;  // (nothing new, or being measured)
  storeWant = name;
  if (had) had.at = at;
  let r;
  try { r = await api(storeUrl(name)); } catch (e) { r = {failed: e}; }
  if (storeWant !== name) return;
  const old = ovStore && ovStore.study === name ? ovStore : {};
  ovStore = {study: name, at, asking: old.asking || new Set(), errors: old.errors || {}, ...(r.failed && old.here ? {here: old.here, there: old.there} : r)};
  for (const [m, x] of Object.entries(old.there || {})) if (ovStore.there && x && !(ovStore.there[m] && ovStore.there[m].at >= x.at)) ovStore.there[m] = x;  // (one that answered meanwhile)
  storeN++;
}
export const ovStorageDraw = draw => { if (view === 'run' && app.runTab === 'overview' && ovStore && app.runSel === ovStore.study) draw(); };
// each of its machines asked now, side by side: drawn as each answers
export function ovMeasure(name, draw) {
  const o = ovStore;
  if (!o || o.study !== name || !o.there || o.asking.size) return;
  o.errors = {};
  const said = () => { storeN++; ovStorageDraw(draw); };
  for (const m of Object.keys(o.there)) {
    o.asking.add(m);
    api(storeUrl(name), {machine: m}).then(r => { if (ovStore && ovStore.study === name) ovStore.there = {...ovStore.there, [m]: r}; }, e => { o.errors[m] = e.message; })
      .finally(() => { o.asking.delete(m); said(); });
  }
  said();
}

const kbSaid = kb => kb >= 973 ? fmtMem(kb) : `${kb} kB`;
const listOf = o => Object.entries(o).sort((a, b) => b[1] - a[1]).map(([k, n]) => `${k}: ${kbSaid(n)}`).join('\n');
const baseOf = t => t.split(/[%@]/)[0];  // (a target's machine; a directory's of one it is no longer known to have too)
export function ovStorageHtml(name, ran) {
  const o = ovStore && ovStore.study === name ? ovStore : null, head = (more = '') => `<h4>Storage${more}</h4>`;
  if (!o) return ran ? head() + '<p class="meta pulse" role="status">measuring…</p>' : '';
  if (!o.here) return head() + `<p class="bad">${esc(o.failed.message)}</p>`;
  const {here} = o, ms = Object.keys(o.there), done = ms.filter(m => o.there[m]), there = Object.assign({}, ...done.map(m => o.there[m].targets));
  if (!ran && !done.length && !Object.keys(here.targets).length) return '';  // (a new study: nothing of it yet)
  const two = done.length || o.asking.size, num = (x, tip = '') => `<td class="num"${tip ? ` title="${esc(tip)}"` : ''}>${x}</td>`;
  const on = t => { const m = baseOf(t), x = o.there[m]; return o.asking.has(m) ? num('<span class="meta pulse">asking…</span>') : x ? num(there[t] ? esc(kbSaid(there[t])) : '–', `measured ${fmtWhen(x.at)}`) : num('<span class="meta">not measured</span>', o.errors[m]); };
  const row = (label, a, b, tip = '') => `<tr><td${tip ? ` title="${esc(tip)}"` : ''}>${label}</td>${a}${two ? b : ''}</tr>`;
  const own = here.kb - sumOf(here.targets), all = done.reduce((a, m) => a + o.there[m].kb, 0), rest = all - sumOf(there);
  const rests = Object.assign({}, ...done.map(m => Object.fromEntries(Object.entries(o.there[m].other).map(([k, n]) => [`${k} on ${mT(m)}`, n]))));
  const rows = [...new Set([...Object.keys(here.targets), ...Object.keys(there)])].sort().map(t => row(esc(tT(t)), num(here.targets[t] ? esc(kbSaid(here.targets[t])) : '–'), on(t)));
  if (own > 0) rows.push(row('results, its own files', num(esc(kbSaid(own)), listOf(here.other)), num('–')));
  if (rest > 0) rows.push(row('shared data, jobs …', num('–'), num(esc(kbSaid(rest)), listOf(rests))));
  const left = ms.filter(m => !o.there[m] && !o.asking.has(m)), when = done.length ? fmtWhen(Math.min(...done.map(m => o.there[m].at))) : '';
  const btn = `<span class="r"><button type="button" class="small" data-ovmeasure${o.asking.size ? ' disabled' : ''} title="Asks each of its machines what the study's directory there takes (du): of many files a minute or more">${done.length ? 'Measure the machines again' : 'Measure on the machines'}</button></span>`;
  const errs = Object.entries(o.errors).map(([m, e]) => `<p class="bad">${esc(mT(m))}: ${esc(e)}</p>`).join('');
  return head(ms.length ? btn : '') + `<table class="bym ptstore">${two ? '<tr><th></th><th class="num">here</th><th class="num">on the machine</th></tr>' : ''}${rows.join('')}
      <tr class="sum"><td>in all${two ? '' : ' here'}</td>${num(esc(kbSaid(here.kb)))}${two ? num(done.length ? esc(kbSaid(all)) : '') : ''}</tr></table>`
    + `<p class="meta">${sumOf(here.targets) ? `Here: ${esc(kbSaid(here.copied))} copied back${here.made ? `, ${esc(kbSaid(here.made))} made here from it (${esc(here.made_of.join(', '))})` : ''}.` : ''}${when ? ` On the machines: as of ${esc(when)}${left.length ? `, without ${esc(left.map(mT).join(', '))}` : ''}.` : ''}</p>${errs}`;
}
