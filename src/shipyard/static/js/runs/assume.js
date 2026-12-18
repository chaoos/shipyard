// Give them a value…: what runs of before had of a value the study varies since, for the runs chosen (of those no longer
// in the study, or one by itself); a run of it is then a run of its point with that value, its own values as they ran
import {app} from '../app.js';
import {sameTyped} from '../form/had.js';
import {tT} from '../lib/names.js';
import {formatRoute} from '../lib/route.js';
import {toast, toastError} from '../lib/toast.js';
import {$, ago, api, esc, valText} from '../lib/util.js';
import {openDialog} from '../lib/widgets.js';
import {batchShown} from './batches.js';
import {batchOf, batchText, isShort, ofBatch, repSay} from './facts.js';
import {loadRun, resultsAnew, runIn} from './study.js';
import {runBadge, runById} from './view.js';
export const lacksOf = r => (r.run && r.run.lacks) || {};
const isGiven = r => Object.values(lacksOf(r)).some(v => v !== null);
const givenText = r => Object.entries(lacksOf(r)).filter(([, v]) => v !== null).map(([n, v]) => `${n} = ${valText(v)}`).join(', ');
// the button at the runs no longer in the study, if a value would make one of them a run of it; above the table (here): of
// those of it that lack a value put in one run since
export const giveBtn = (rows, here = '') => rows.some(r => Object.keys(lacksOf(r)).length) ? `<button type="button" class="small" data-assume="${here}" title="What these runs had of a value the study varies since: they are then runs of its points with it, current or outdated">Give them a value…</button>` : '';
// in a run's view: what it was given, or that it lacks it
export function givenLine(r) {
  const ns = Object.keys(lacksOf(r)), not = ns.filter(n => lacksOf(r)[n] === null);
  if (!ns.length || !(r.gone || isShort(r) || isGiven(r))) return '';
  return `<div class="meta runnow">${isGiven(r) ? `<span class="mono">${esc(givenText(r))}</span> (given: it ran before the study varied ${ns.length > 1 ? 'them' : 'it'})${not.length ? `, <span class="mono">${esc(not.join(', '))}</span> not known` : ''}` : `It ran before the study varied <span class="mono">${esc(ns.join(', '))}</span>: what it had of ${ns.length > 1 ? 'them' : 'it'} is not known`}
    <button class="small" data-assume="${r.run.id}" title="What it had: it is then a run of the study's point with that value; its own values stay as they ran">${isGiven(r) ? 'Change…' : 'Give it a value…'}</button></div>`;
}
const SHOWN = 12;  // (values of a name offered as a click)
// The dialog: null, or {values: {NAME: value, null: not known again}, runs: [ids]}. one: a single run, chosen already
function askAssume(d, rows, one = false) {
  return new Promise(res => {
    const runs = rows.filter(r => Object.keys(lacksOf(r)).length), names = [...new Set(runs.flatMap(r => Object.keys(lacksOf(r))))], any = runs.some(isGiven);
    const own = [...new Set(runs.flatMap(r => Object.keys(r.values || {})))].filter(n => !names.includes(n));
    // (ticks by what tells the runs apart: the machine, each value of their own)
    const kinds = [['machine', r => tT(r.target)], ...own.map(n => [n, r => valText((r.values || {})[n] ?? '')])].map(([k, f]) => [k, f, [...new Set(runs.map(f))]]).filter(([, , vs]) => vs.length > 1 && vs.length <= SHOWN);
    const valsOf = n => ((d.axes || {})[n] || []).map(valText);
    const dl = openDialog(`<form method="dialog"><h4>${one ? 'Give the run a value' : 'Give runs a value'}</h4>
      <p class="meta">${one ? 'It' : 'They'} ran before the study varied ${names.map(n => `<code>${esc(n)}</code>`).join(', ')}. What did ${one ? 'it' : 'they'} have? ${one ? 'It is' : 'They are'} then ${one ? 'a run of its point' : 'runs of its points'} with that value: current, or outdated if something else changed. ${one ? 'Its' : 'Their'} own values, job script${one ? '' : 's'} and files stay as they ran; it can be changed later.</p>
      <div class="agive">${names.map(n => `<label class="mono" for="av-${esc(n)}">${esc(n)}</label><div><input type="text" id="av-${esc(n)}" data-av="${esc(n)}" class="mono" spellcheck="false" placeholder="${any ? 'as it is' : 'not known'}"><span class="meta">${valsOf(n).slice(0, SHOWN).map(v => `<a href="#" data-aval="${esc(n)}" data-v="${esc(v)}" title="one of the study's values">${esc(v)}</a>`).join(' · ')}${valsOf(n).length > SHOWN ? ' …' : ''}</span>${any ? `<label class="meta" title="take back what was given: not in the study then"><input type="checkbox" data-anone="${esc(n)}"> not known</label>` : ''}</div>`).join('')}</div>
      ${one ? '' : `<div class="row" style="gap:4px 12px">Runs: <span><a href="#" data-atick="all">all (${runs.length})</a> · <a href="#" data-atick="">none</a></span>${kinds.map(([k, f, vs], i) => `<span><span class="meta">${esc(k)}</span> ${vs.map((v, j) => `<a href="#" data-atick="${i},${j}" title="tick these too">${esc(v || '–')} (${runs.filter(r => f(r) === v).length})</a>`).join(' · ')}</span>`).join('')}</div>
      <div class="wrap" style="max-height:44vh;overflow:auto;margin:4px 0 10px"><table class="runs"><tr><th></th><th>run</th><th>machine</th><th>point</th><th>of</th><th>state</th><th>when</th>${any ? '<th>given</th>' : ''}</tr>
      ${runs.map(r => { const x = r.run, b = batchOf(d, x), t = x.finished || x.started || x.submitted || x.queued; return `<tr><td><input type="checkbox" data-arun="${x.id}" aria-label="run ${x.id}"></td><td data-sort="${x.id}"><a href="${esc(formatRoute({view: 'runs', study: d.name, run: x.id}))}" target="_blank" title="its output, files and values (a new tab)">${repSay(r)}</a></td><td>${esc(tT(r.target))}</td><td class="mono">${esc(r.slug)}</td><td title="${esc(b ? b.note || '' : '')}">${batchText(b)}${b && b.note ? ` <span class="meta">“${esc(b.note)}”</span>` : ''}</td><td>${runBadge(x.state, x)}</td><td data-sort="${t || ''}">${t ? ago(t) : ''}</td>${any ? `<td class="mono">${esc(givenText(r))}</td>` : ''}</tr>`; }).join('')}</table></div>`}
      <p><b data-asum></b> <span class="meta" data-awarn></span></p>
      <div class="row" style="justify-content:flex-end"><button value="no">Cancel</button><button value="ok" class="primary" data-ago disabled>Give</button></div></form>`, {cls: 'ask wide'});
    const all = sel => [...dl.querySelectorAll(sel)];
    const pick = () => {
      const none = new Set(all('[data-anone]:checked').map(x => x.dataset.anone));
      return {values: Object.fromEntries(names.map(n => [n, none.has(n) ? null : dl.querySelector(`[data-av="${CSS.escape(n)}"]`).value.trim()]).filter(([, v]) => v !== '')),
        runs: one ? runs.map(r => r.run.id) : all('[data-arun]:checked').map(x => +x.dataset.arun)};
    };
    const upd = () => {
      for (const x of all('[data-anone]')) dl.querySelector(`[data-av="${CSS.escape(x.dataset.anone)}"]`).disabled = x.checked;
      const c = pick(), vs = Object.entries(c.values), n = c.runs.length;
      const why = !vs.length ? `give ${names.length > 1 ? 'one of them' : names[0]} a value` : !n ? 'tick the runs that had it' : '';
      dl.querySelector('[data-asum]').textContent = why || `${vs.map(([k, v]) => v === null ? `${k} not known` : `${k} = ${v}`).join(', ')}: ${n} run${n > 1 ? 's' : ''}`;
      const off = vs.filter(([k, v]) => v !== null && !valsOf(k).some(a => sameTyped(a, v)));
      dl.querySelector('[data-awarn]').textContent = off.length ? `${off.map(([k, v]) => `${v} is not one of the values of ${k}`).join('; ')}: not in the study then` : '';
      dl.querySelector('[data-ago]').disabled = !!why;
    };
    dl.addEventListener('input', upd);
    dl.addEventListener('change', upd);
    dl.addEventListener('click', ev => {
      const v = ev.target.closest('[data-aval]'), k = ev.target.closest('[data-atick]');
      if (!v && !k) return;
      ev.preventDefault();
      if (v) {
        const none = dl.querySelector(`[data-anone="${CSS.escape(v.dataset.aval)}"]`); if (none) none.checked = false;
        dl.querySelector(`[data-av="${CSS.escape(v.dataset.aval)}"]`).value = v.dataset.v;
      } else if (k.dataset.atick.includes(',')) {
        const [i, j] = k.dataset.atick.split(',').map(Number), [, f, vs] = kinds[i], ids = new Set(runs.filter(r => f(r) === vs[j]).map(r => r.run.id));
        for (const x of all('[data-arun]')) if (ids.has(+x.dataset.arun)) x.checked = true;
      } else for (const x of all('[data-arun]')) x.checked = !!k.dataset.atick;
      upd();
    });
    dl.addEventListener('keydown', ev => { if (ev.key === 'Enter' && ev.target.tagName === 'INPUT') { ev.preventDefault(); const b = dl.querySelector('[data-ago]'); if (ev.target.type === 'text' && !b.disabled) b.click(); } });  // (not a submit: the Cancel button)
    dl.addEventListener('close', () => { res(dl.returnValue === 'ok' ? pick() : null); });
    upd();
  });
}
export function wireAssume() {
  $('#run-view').addEventListener('click', async ev => {
    const b = ev.target.closest('[data-assume]'), d = app.runData, name = app.runSel;
    if (!b || !d || d.name !== name) return;
    const t = b.dataset.assume, ids = t.startsWith('ids:') ? t.slice(4).split(',').map(Number) : null, one = t && t !== 'here' && !ids ? runById(d, +t) : null, of = ofBatch(d, batchShown(d));
    const rows = ids ? ids.map(id => runById(d, id)).filter(Boolean) : one ? [one] : t ? of.runs.filter(r => isShort(r) && runIn(r)) : of.gone || [];  // (ids: those chosen, of the bar)
    const c = await askAssume(d, rows, !!one);
    if (!c) return;
    try {
      const r = await api(`/api/study/${encodeURIComponent(name)}/assume`, c);
      const now = Object.entries(r.now).map(([k, n]) => `${n} ${k === 'yes' ? 'current' : k}`).join(', '), why = Object.keys(r.gone);
      toast(r.runs ? `${r.runs} run${r.runs > 1 ? 's' : ''}${Object.values(c.values).some(v => v !== null) ? ' given' : ', not known again'}: ${now}${why.length ? ` (${why.join('; ')})` : ''}` : 'Nothing changed', why.length ? 8000 : 4000);
      resultsAnew();
    } catch (e) { toastError(e); }
    finally { if (app.runSel === name) await loadRun(true); }
  });
}
