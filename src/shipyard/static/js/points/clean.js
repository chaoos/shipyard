// Clean up… (runs/clean.py): the attempts that ended and do not count, away, of the repeats chosen, else of the whole study:
// a tick per kind with how many and their size here; of repeats one of whose attempts counts, and (ticked) of those none
// of whose attempts counts (to do again, their errors gone), of data points the study no longer has; on the machines too
import {toast, toastError} from '../lib/toast.js';
import {api, esc, fmtBytes, ico} from '../lib/util.js';
import {openDialog} from '../lib/widgets.js';

const CL_LABEL = {failed: 'failed', timeout: 'timed out', oom: 'out of memory', node_fail: 'node failure', preempted: 'preempted', lost: 'lost',
  'submission failed': 'submission failed', cancelled: 'cancelled', 'not run': 'not run', replaced: 'completed, replaced'};
const CL_TIP = {replaced: 'completed, but not counting: a newer attempt of its repeat counts (or it is of a data point the study no longer has)',
  'not run': 'its step never started: its warm-up failed, its job ran out of time …', 'submission failed': 'sbatch refused its job'};
const CL_OFF = ['replaced'];  // (results: not ticked at first)
const clSize = b => b < 1024 ? '' : fmtBytes(b);

// the dialog (sel: the chosen; null: the whole study); resolves to how many it deleted (null: none, closed)
export function cleanAsk(name, sel) {
  return new Promise(res => {
    const dl = openDialog(`<form method="dialog"><h4>${ico('study')}Clean up${sel ? ' of the chosen' : ''}</h4>
      <p class="meta">The attempts ${sel ? 'of the repeats chosen' : 'of the study'} that ended and do not count go: their files here, their rows and history. It cannot be undone. Never the attempt that counts, nor one under way.</p>
      <div data-clbody><p class="meta pulse">looking…</p></div>
      <div class="row" style="justify-content:flex-end;margin-top:12px"><button value="no">Cancel</button><button value="ok" class="primary danger" data-clgo data-off="Still looking for what there is" disabled>Clean up</button></div></form>`, {cls: 'ask wide'});
    const at = s => dl.querySelector(s);
    let look = null;
    const pick = () => ({kinds: [...dl.querySelectorAll('[data-clkind]:checked')].map(i => i.dataset.clkind), open: !!(at('[data-clopen]') || {}).checked,
      gone: !!(at('[data-clgone]') || {}).checked, there: !!(at('[data-clthere]') || {}).checked});
    const sum = () => {  // (how many it deletes, and their size here, as ticked)
      if (!look) return;
      at('[data-clgo]').dataset.off = look.kinds.length ? 'Nothing ticked to clean up' : 'Nothing to clean up';
      if (!look.kinds.length) return;  // (said in its place: no ticks, no sum)
      const c = pick(), bs = ['fixed', ...(c.open ? ['open'] : []), ...(c.gone ? ['gone'] : [])];
      let n = 0, b = 0;
      for (const k of look.kinds) if (c.kinds.includes(k.kind)) for (const x of bs) { n += k[x].n; b += k[x].bytes; }
      at('[data-clsum]').textContent = n ? `${n.toLocaleString('en-US')} attempt${n === 1 ? '' : 's'}${clSize(b) ? `, ${clSize(b)} here` : ''}` : 'Nothing ticked to clean up';
      at('[data-clgo]').disabled = !n; at('[data-clgo]').textContent = n ? `Clean up ${n.toLocaleString('en-US')}` : 'Clean up';
      for (const td of dl.querySelectorAll('[data-clcol]')) td.classList.toggle('cloff', !bs.includes(td.dataset.clcol));
    };
    api(`/api/study/${encodeURIComponent(name)}/clean`, {sel, look: true}).then(o => {
      look = o;
      if (!dl.open) return;
      at('[data-clbody]').innerHTML = clBodyHtml(o);
      sum();
    }).catch(e => { if (!dl.open) return; at('[data-clgo]').dataset.off = 'What there is could not be looked up'; at('[data-clbody]').innerHTML = `<div class="banner err">${esc(e.message)}</div>`; });
    dl.addEventListener('change', sum);
    dl.addEventListener('close', async () => {
      if (dl.returnValue !== 'ok' || !look) return res(null);
      try {
        const r = await api(`/api/study/${encodeURIComponent(name)}/clean`, {sel, ...pick()});
        toast(`Cleaned up ${r.deleted} attempt${r.deleted === 1 ? '' : 's'}${clSize(r.bytes) ? ` (${clSize(r.bytes)} here)` : ''}`);
        res(r.deleted);
      } catch (e) { toastError(e, 'Clean up: '); res(null); }
    });
  });
}
function clBodyHtml(o) {
  if (!o.kinds.length) return '<p>Nothing to clean up: every attempt that ended counts, or is under way.</p>';
  const tot = x => o.kinds.reduce((a, k) => a + k[x].n, 0), gone = o.whole && tot('gone') > 0, open = tot('open') > 0;
  const cell = (k, x) => `<td class="num" data-clcol="${x}">${k[x].n ? `${k[x].n.toLocaleString('en-US')}${clSize(k[x].bytes) ? ` <span class="meta">${clSize(k[x].bytes)}</span>` : ''}` : '<span class="meta">–</span>'}</td>`;
  const rows = o.kinds.map(k => `<tr><td><label title="${esc(CL_TIP[k.kind] || '')}"><input type="checkbox" data-clkind="${esc(k.kind)}" ${CL_OFF.includes(k.kind) ? '' : 'checked'}> ${esc(CL_LABEL[k.kind] || k.kind)}</label></td>${cell(k, 'fixed')}${cell(k, 'open')}${gone ? cell(k, 'gone') : ''}</tr>`).join('');
  return `<table class="cltab"><tr><th>attempts</th><th class="num" title="repeats one of whose attempts counts: their result is there">of repeats that succeeded</th><th class="num" title="repeats none of whose attempts counts: to do again once they are gone">of repeats still to do</th>${gone ? '<th class="num" title="attempts of data points the study no longer has (values or steps since changed)">of data points gone</th>' : ''}</tr>${rows}</table>
    <label class="askopt"><input type="checkbox" data-clopen ${open ? '' : 'disabled'}><span>also of the repeats still to do <span class="meta">(none of their attempts counts: they are to do again, and why they failed goes with them)</span></span></label>
    ${gone ? '<label class="askopt"><input type="checkbox" data-clgone><span>also of the data points the study no longer has <span class="meta">(its values or steps changed since)</span></span></label>' : ''}
    <label class="askopt"><input type="checkbox" data-clthere><span>also their directories on the machines</span></label>
    <p><b data-clsum></b></p>`;
}
