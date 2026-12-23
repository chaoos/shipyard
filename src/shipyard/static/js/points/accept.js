// Accept as current… of attempts (the bar's, an attempt's): what changed since they ran, those of the same change together,
// each change ticked to accept it (one change: ticked already), as runs' (runs/accept.js); then those accepted
import {outdatedItems} from '../history.js';
import {tT} from '../lib/names.js';
import {toast, toastError} from '../lib/toast.js';
import {api, closeBtn, esc} from '../lib/util.js';
import {openDialog} from '../lib/widgets.js';
const ATTS_NAMED = 12;  // (attempts of a change named, the others counted)
const attsN = n => `${n} attempt${n === 1 ? '' : 's'}`;
const attsOf = as => {  // (by machine: step=a_n=1 r2 #31)
  const by = {};
  for (const a of as.slice(0, ATTS_NAMED)) (by[a.target] = by[a.target] || []).push(`<span class="mono">${esc(a.slug)}</span> r${a.rep} <span class="meta">#${a.id}</span>`);
  return Object.entries(by).map(([t, xs]) => `${esc(tT(t))}: ${xs.join(', ')}`).join('; ') + (as.length > ATTS_NAMED ? `; and ${as.length - ATTS_NAMED} more` : '');
};
// Resolves to how many were accepted (null: none, closed)
export async function ptAccept(name, sel) {
  const got = await api(`/api/study/${encodeURIComponent(name)}/attempts`, {act: 'accept', sel, look: true});
  if (!got.groups.length) { toast('None of them is outdated (any more)'); return null; }
  const gs = got.groups, one = gs.length === 1;
  return new Promise(res => {
    const dl = openDialog(`<div class="row"><h4 style="margin:0">Accept as current</h4><span style="margin-left:auto">${closeBtn('data-paclose', 'Close', '', 'Close (Esc)')}</span></div>
      <p class="meta">What changed since ${one && gs[0].attempts.length === 1 ? 'it' : 'they'} ran. Accept what does not matter for their results (a comment, an echo): they count then as the study is now. Any further change makes them outdated again.</p>
      ${one ? '' : `<div class="row meta">${gs.length} different changes: tick those that do not matter (<a href="#" data-paall="1">all</a> · <a href="#" data-paall="">none</a>)</div>`}
      ${gs.map((g, i) => `<div class="olditem chg"><label><input type="checkbox" data-pag="${i}" ${one ? 'checked' : ''}> <b>${attsN(g.attempts.length)}</b></label> <span class="meta">${attsOf(g.attempts)}</span>
        <details ${i ? '' : 'open'}><summary class="meta">${esc([...new Set(g.items.map(x => x.why))].join('; '))}${g.attempts.length > 1 ? ` (shown: attempt #${g.of}; the others: the same change)` : ''}</summary>${outdatedItems(g.items)}</details></div>`).join('')}
      ${got.other ? `<p class="meta">${attsN(got.other)} of those chosen ${got.other === 1 ? 'is' : 'are'} not outdated: left as ${got.other === 1 ? 'it is' : 'they are'}.</p>` : ''}
      <div class="row oldact"><b data-pasum></b><button data-pago data-off="No change ticked" class="primary"></button></div>`, {id: 'acc-dlg', cls: 'ask wide'});
    const all = () => [...dl.querySelectorAll('[data-pag]')], picked = () => all().filter(x => x.checked).flatMap(x => gs[+x.dataset.pag].attempts.map(a => a.id));
    const upd = () => {
      const n = picked().length, go = dl.querySelector('[data-pago]');
      dl.querySelector('[data-pasum]').textContent = n ? attsN(n) : 'tick a change';
      go.disabled = !n; go.textContent = 'Accept as current';
    };
    let going = false;
    dl.addEventListener('change', upd);
    dl.addEventListener('click', async ev => {
      const a = ev.target.closest('[data-paall]');
      if (a) { ev.preventDefault(); for (const x of all()) x.checked = !!a.dataset.paall; return upd(); }
      if (ev.target.closest('[data-paclose]')) return dl.close();
      if (!ev.target.closest('[data-pago]')) return;
      const ids = picked();
      going = true; dl.close();
      try {
        const r = await api(`/api/study/${encodeURIComponent(name)}/attempts`, {act: 'accept', sel: {attempts: ids}});
        toast(`${attsN(r.done)} accepted as current`);
        res(r.done);
      } catch (e) { toastError(e, 'Accept: '); res(null); }
    });
    dl.addEventListener('close', () => { if (!going) res(null); });
    upd();
  });
}
