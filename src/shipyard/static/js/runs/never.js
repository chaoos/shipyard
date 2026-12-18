// Never run…: a rule of the study for points a machine will not take (studies/never.py), made from a run or a point to run: shown
// first (its machine, a condition that catches that point only, why), to widen there; what it catches, asked as it is typed
import {app} from '../app.js';
import {formDirty} from '../form/read.js';
import {tT} from '../lib/names.js';
import {toast, toastError} from '../lib/toast.js';
import {api, esc} from '../lib/util.js';
import {openDialog} from '../lib/widgets.js';
import {loadStudyForm} from './study.js';
// (what a rule catches: of how many points on their machines; the first named)
const catchesText = x => x.error ? '' : `It catches ${x.catches} of the ${x.of} points on their machines${x.catches ? `: ${x.points.map(p => p.split(' ').map((w, i) => i ? w : tT(w)).join(' ')).join(', ')}${x.catches > x.points.length ? ' …' : ''}` : ' (none)'}${x.some ? `; of ${x.some} run${x.some > 1 ? 's' : ''} of several points some of their points only (those others run)` : ''}.`;
// the dialog (from: {run} or {target, point}): the rule saved, true; else false
export async function askNever(d, from) {
  let x;
  try { x = await api(`/api/study/${encodeURIComponent(d.name)}/never`, from); } catch (e) { toastError(e); return false; }
  const r = x.rule, ts = d.all_targets || [...new Set(d.runs.map(y => y.target))];
  const words = [...new Set([...ts, ...ts.map(t => t.split('%')[0]), ...ts.map(t => t.split('%')[1]).filter(Boolean)])];
  const dl = openDialog(`<form method="dialog"><h4>Never run</h4>
    <p class="meta">Points a machine will not take (sbatch refuses them, e.g. QOSMaxNodePerJobLimit): Try and Run leave them out, the matrix shows them grey with why; the runs there are of them stay. As it is, it catches this point only: widen it here (e.g. <code>nodes >= 32</code>), or later in Settings → What runs where.</p>
    <div class="nvform"><label for="nv-m" class="meta">machine</label><input type="text" id="nv-m" data-nv="machine" value="${esc(r.machine)}" list="nv-ms" spellcheck="false" class="mono" title="MACHINE%ENV, the machine or its environment (by id or title); empty: every machine">
      <datalist id="nv-ms">${words.map(w => `<option value="${esc(w)}">${esc(w.includes('%') || ts.some(t => t.split('%')[0] === w) ? tT(w) : w)}</option>`).join('')}</datalist>
      <label for="nv-w" class="meta">only if</label><input type="text" id="nv-w" data-nv="when" value="${esc(r.when)}" spellcheck="false" class="mono" title="a condition over the point's values, as an output file's: and, or, not, ( ), = != < > <= >=, in [1, 2]; empty: every point of the machine">
      <label for="nv-y" class="meta">why</label><input type="text" id="nv-y" data-nv="why" value="${esc(r.why)}" placeholder="QOSMaxNodePerJobLimit" spellcheck="false" title="what the machine said: shown in the matrix"></div>
    <p class="meta" data-nvsays>${esc(catchesText(x))}</p><div class="err-inline" data-nverr>${esc(x.error || '')}</div>
    <div class="row" style="justify-content:flex-end;margin-top:12px"><button value="no">Cancel</button><button value="ok" class="primary" data-nvgo ${x.error ? 'disabled' : ''}>Save</button></div></form>`, {cls: 'ask wide'});
  const rule = () => Object.fromEntries([...dl.querySelectorAll('[data-nv]')].map(e => [e.dataset.nv, e.value.trim()]));
  let seq = 0, timer = null;
  const look = async () => {  // (what it catches as typed; one asked before: not shown)
    const n = ++seq;
    let y;
    try { y = await api(`/api/study/${encodeURIComponent(d.name)}/never`, {rule: rule(), dry: true}); } catch (e) { y = {error: e.message}; }
    if (n !== seq || !dl.isConnected) return;
    dl.querySelector('[data-nvsays]').textContent = catchesText(y);
    dl.querySelector('[data-nverr]').textContent = y.error || '';
    dl.querySelector('[data-nvgo]').disabled = !!y.error;
  };
  dl.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(look, 250); });
  dl.addEventListener('keydown', ev => { if (ev.key === 'Enter' && ev.target.tagName === 'INPUT') ev.preventDefault(); });
  const ok = await new Promise(res => dl.addEventListener('close', () => { clearTimeout(timer); res(dl.returnValue === 'ok'); }));
  if (!ok) return false;
  try {
    const y = await api(`/api/study/${encodeURIComponent(d.name)}/never`, {rule: rule()});
    toast(`Never run: ${y.catches} point${y.catches === 1 ? '' : 's'} left out by Try and Run`);
    if (app.runFormFor === d.name && app.runForm && !formDirty()) await loadStudyForm();  // (its form as loaded: anew; changed and not saved: Save says the study changed meanwhile)
    return true;
  } catch (e) { toastError(e); return false; }
}
