// Run…'s Shared data: the study's shared directories ({shared_dir}: a tune cache …) still on the machines its plan runs on,
// each with its size, those ticked deleted first (runs/manage.py study_shared: not while attempts are under way there), as
// the Run… of runs had it; the study form's "On the machines…" lists all of them
import {toast} from '../lib/toast.js';
import {api, esc, fmtBytes, shPath} from '../lib/util.js';
import {tT} from '../lib/names.js';

export const RS_BOX = '<div class="pcshared" data-pcshared hidden><b>Shared data</b> <span class="meta">(<code>{shared_dir}</code>: what attempts leave there for later ones, e.g. a tune cache)</span><div data-pcshbox></div></div>';

// the box of the dialog dl, of the machines ms (sorted names): listed when they changed since (none: hidden)
export function rsLook(dl, name, ms) {
  const box = dl.querySelector('[data-pcshared]');
  if (!box || box.dataset.on === ms.join(',')) return;
  box.dataset.on = ms.join(',');
  box.hidden = !ms.length;
  if (!ms.length) return;
  if (!box.dataset.wired) { box.dataset.wired = '1'; box.addEventListener('click', ev => rsDelete(ev, box, name)); }
  rsAsk(box, name);
}
function rsAsk(box, name, del) {
  const ms = box.dataset.on.split(','), inner = box.querySelector('[data-pcshbox]');
  inner.innerHTML = `<p class="meta pulse">${del ? 'deleting' : 'looking'} on ${ms.map(m => esc(tT(m))).join(', ')}…</p>`;
  api(`/api/study/${encodeURIComponent(name)}/shared`, del ? {delete: del} : {})
    .then(o => { if (box.dataset.on === ms.join(',')) inner.innerHTML = rsHtml(o, ms); if (del) toast(`Deleted ${del.paths.length} on ${tT(del.machine)}`); })
    .catch(e => { if (del) rsAsk(box, name); else inner.innerHTML = ''; inner.insertAdjacentHTML('afterbegin', `<div class="banner err">${esc(e.message)}</div>`); });
}
function rsHtml(o, ms) {
  const of = (o.machines || []).filter(m => ms.includes(m.machine)), any = of.some(m => (m.dirs || []).length);
  return (any ? '<div class="banner warn" style="margin:4px 0">Shared data is still there: the attempts find it (tick and delete what should go first, or run with it).</div>' : '<p class="meta">none on these machines</p>')
    + of.filter(m => m.error || (m.dirs || []).length).map(m => `<div style="margin-top:6px"><b>${esc(tT(m.machine))}</b> <span class="meta mono">${esc(shPath(m.dir || ''))}</span>
      ${m.error ? `<div class="bad">${esc(m.error)}</div>` : `<div class="mono pcshdirs">${m.dirs.map(x => `<label style="padding-left:${(x.depth - 1) * 18}px"><input type="checkbox" data-pcshsel="${esc(m.machine)}" value="${esc(x.path)}"> ${esc(shPath(x.path.split('/').pop()))} <span class="meta">${fmtBytes(x.kb * 1024)}</span></label>`).join('')}</div>
      <button type="button" class="small danger" data-pcshdel="${esc(m.machine)}">Delete ticked</button>`}</div>`).join('');
}
function rsDelete(ev, box, name) {
  const b = ev.target.closest('[data-pcshdel]');
  if (!b) return;
  const m = b.dataset.pcshdel, paths = [...box.querySelectorAll(`[data-pcshsel="${CSS.escape(m)}"]:checked`)].map(x => x.value);
  if (!paths.length) return toast('Tick the directories to delete first');
  if (!confirm(`Delete on ${tT(m)}, with all in ${paths.length > 1 ? 'them' : 'it'}:\n${paths.join('\n')}\n\nAttempts that read ${paths.length > 1 ? 'them' : 'it'} (a tune cache …) then start without.`)) return;
  rsAsk(box, name, {machine: m, paths});
}
