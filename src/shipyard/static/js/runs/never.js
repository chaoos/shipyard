// Never run…: a rule of the study for points a machine will not take (studies/never.py), made from a run or a point to run: shown
// first (its machine, a condition that catches that point only, why), to widen there; what it catches, asked as it is typed
import {app} from '../app.js';
import {formDirty} from '../form/read.js';
import {tT} from '../lib/names.js';
import {toast, toastError} from '../lib/toast.js';
import {api, closeBtn, esc} from '../lib/util.js';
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
// Never run… of many (cells: [[target, point]], runs: the ids of the chosen runs, for sbatch's why; busy: how many of them are
// under way; left: what of the chosen it leaves out, and why): a rule per machine drafted to catch the chosen there only (nodes in [32, 64] where one value differs, else or),
// each to change or widen, what each catches and what they do together asked as typed; saved together, one version. true: saved
export async function askNevers(d, cells, runs, {busy = 0, left = ''} = {}) {
  const at = `/api/study/${encodeURIComponent(d.name)}/never`, N = cells.length;
  let x;
  try { x = await api(at, {cells, runs}); } catch (e) { toastError(e); return false; }
  const ts = d.all_targets || [...new Set(d.runs.map(y => y.target))], words = [...new Set([...ts, ...ts.map(t => t.split('%')[0]), ...ts.map(t => t.split('%')[1]).filter(Boolean)])];
  const ruleHtml = (r, i) => `<fieldset class="nvrule" data-nvi="${i}"><legend class="meta"><span data-nvn>rule ${i + 1}</span>${x.rules.length > 1 ? ` ${closeBtn('type="button" data-nvrm', 'Leave this rule out', 'small', 'Leave this rule out (not saved)')}` : ''}</legend>
      <div class="nvform"><label for="nv-m${i}" class="meta">machine</label><input type="text" id="nv-m${i}" data-nv="machine" value="${esc(r.machine)}" list="nv-ms" spellcheck="false" class="mono" title="MACHINE%ENV, the machine or its environment (by id or title); empty: every machine">
        <label for="nv-w${i}" class="meta">only if</label><input type="text" id="nv-w${i}" data-nv="when" value="${esc(r.when)}" spellcheck="false" class="mono" title="a condition over the point's values, as an output file's: and, or, not, ( ), = != < > <= >=, in [1, 2]; empty: every point of the machine">
        <label for="nv-y${i}" class="meta">why</label><input type="text" id="nv-y${i}" data-nv="why" value="${esc(r.why)}" placeholder="QOSMaxNodePerJobLimit" spellcheck="false" title="what the machine said: shown in the matrix"></div>
      <p class="meta" data-nvsays></p><div class="err-inline" data-nverr></div></fieldset>`;
  const dl = openDialog(`<form method="dialog"><h4>Never run: ${N} point${N > 1 ? 's' : ''} on their machines</h4>
    <p class="meta">Points a machine will not take (sbatch refuses them, e.g. QOSMaxNodePerJobLimit): Try and Run leave them out, the matrix shows them grey with why; the runs there are of them stay. A rule for each machine, drafted to catch the chosen there only: widen it here (e.g. <code>nodes >= 32</code>), or later in Settings → What runs where.</p>
    ${busy ? `<p class="meta">${busy} of them ${busy > 1 ? 'are' : 'is'} under way: ${busy > 1 ? 'they go' : 'it goes'} on (Cancel stops ${busy > 1 ? 'them' : 'it'}).</p>` : ''}
    <datalist id="nv-ms">${words.map(w => `<option value="${esc(w)}">${esc(w.includes('%') || ts.some(t => t.split('%')[0] === w) ? tT(w) : w)}</option>`).join('')}</datalist>
    <div class="nvrules">${x.rules.map(ruleHtml).join('')}</div>
    <p class="meta" data-nvall></p><div class="err-inline" data-nverr-all></div>${left ? `<p class="meta bleft"><b>Left out:</b> ${esc(left)}</p>` : ''}
    <div class="row" style="justify-content:flex-end;margin-top:12px"><button value="no">Cancel</button><button value="ok" class="primary" data-nvgo>Save</button></div></form>`, {cls: 'ask wide'});
  const rules = () => [...dl.querySelectorAll('.nvrule')].map(f => Object.fromEntries([...f.querySelectorAll('[data-nv]')].map(e => [e.dataset.nv, e.value.trim()])));
  const show = y => {  // (what each catches alone, they together, of the chosen; one wrong: at it)
    const fs = [...dl.querySelectorAll('.nvrule')], k = fs.length;
    fs.forEach((f, i) => {
      f.querySelector('[data-nvsays]').textContent = y.error ? '' : catchesText({...y.each[i], of: y.of});
      f.querySelector('[data-nverr]').textContent = y.error && y.at === i ? y.error : '';
    });
    dl.querySelector('[data-nverr-all]').textContent = y.error && y.at == null ? y.error : '';
    dl.querySelector('[data-nvall]').textContent = y.error || k < 2 && y.chosen === N ? '' : `${k > 1 ? `Together they catch ${y.catches} of the ${y.of} points on their machines; ` : ''}${y.chosen === N ? `all ${N} chosen` : `${y.chosen} of the ${N} chosen (the others not)`}.`;
    const go = dl.querySelector('[data-nvgo]');
    go.disabled = !!y.error; go.textContent = k > 1 ? `Save ${k} rules` : 'Save';
  };
  show(x);
  let seq = 0, timer = null;
  const look = async () => {  // (as typed; one asked before: not shown)
    const n = ++seq;
    let y;
    try { y = await api(at, {rules: rules(), cells, dry: true}); } catch (e) { y = {error: e.message}; }
    if (n === seq && dl.isConnected) show(y);
  };
  dl.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(look, 250); });
  dl.addEventListener('click', ev => {
    const b = ev.target.closest('[data-nvrm]');
    if (!b) return;
    b.closest('.nvrule').remove();
    dl.querySelectorAll('.nvrule').forEach((f, i) => { f.dataset.nvi = i; f.querySelector('[data-nvn]').textContent = `rule ${i + 1}`; });
    if (dl.querySelectorAll('.nvrule').length < 2) dl.querySelectorAll('[data-nvrm]').forEach(y => y.remove());
    clearTimeout(timer); look();
  });
  dl.addEventListener('keydown', ev => { if (ev.key === 'Enter' && ev.target.tagName === 'INPUT') ev.preventDefault(); });
  const ok = await new Promise(res => dl.addEventListener('close', () => { clearTimeout(timer); res(dl.returnValue === 'ok'); }));
  if (!ok) return false;
  try {
    const y = await api(at, {rules: rules(), cells});
    toast(`Never run: ${y.catches} point${y.catches === 1 ? '' : 's'} left out by Try and Run (${y.each.length} rule${y.each.length > 1 ? 's' : ''})`);
    if (app.runFormFor === d.name && app.runForm && !formDirty()) await loadStudyForm();
    return true;
  } catch (e) { toastError(e); return false; }
}
