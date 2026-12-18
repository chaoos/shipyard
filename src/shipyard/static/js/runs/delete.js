// Delete…: which runs go, asked: of the study (or the points chosen), of one Try or Run, or one run; by Try or Run, the
// largest first, with what each takes here and on its machine; and deleting them
import {app} from '../app.js';
import {oldBadge} from '../history.js';
import {tT} from '../lib/names.js';
import {toast, toastError} from '../lib/toast.js';
import {api, esc, fmtBytes, fmtMem, fmtWhen, itemsHtml} from '../lib/util.js';
import {openDialog} from '../lib/widgets.js';
import {syncRoute} from '../nav.js';
import {accBadge} from './accept.js';
import {copyingBack} from './cell.js';
import {batchLabel} from './chips.js';
import {dataNow, isCurrent} from './data.js';
import {RUN_FAILED, acceptedOf, asideOf, batchOf, batchText, fetching, outdatedOf, repSay, setAside} from './facts.js';
import {closeRuns} from './runtabs.js';
import {UNDER_WAY, loadRun, resultsAnew, runIn, studyTitle, warmBadge} from './study.js';
import {renderRun, runBadge} from './view.js';
export const kbText = k => k == null ? '' : k >= 1e6 ? fmtMem(k) : fmtBytes(k * 1024);
const DAYS = 30;  // (batches older than: at first)
// why a run cannot be deleted now; ''
export const keptNow = x => UNDER_WAY.includes(x.state) ? 'It is under way: Cancel it first' : copyingBack(x) || fetching(x) ? 'Its files are being copied back: a moment' : '';
const isOld = r => !!r.gone || outdatedOf(r).length > 0;
// rows: the runs offered (of the study's plan); what: whose they are, in the heading; on: ticked at first; mine: those chosen
// on Runs (a quick pick of them first). {ids, there: their directories on the machines too}, or null
function askDelete(d, rows, what, on = [], mine = null) {
  return new Promise(res => {
    const one = rows.length === 1, ticked = new Set(on), open = new Set();
    const can = rows.filter(r => !keptNow(r.run)), size = new Map();  // (size: {kb, remote_kb} by run, once looked up)
    let answer = null, chosen = [], days = DAYS;
    const groups = new Map();  // ({batch: its runs})
    for (const r of rows) { const k = r.run.batch ?? ''; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(r); }
    if (groups.size === 1 || rows.length <= 12) for (const k of groups.keys()) open.add(k);
    const sum = (rs, k) => rs.reduce((a, r) => a + ((size.get(r.run.id) || {})[k] || 0), 0), both = rs => sum(rs, 'kb') + sum(rs, 'remote_kb');
    const cell = (rs, k) => { const known = rs.some(r => (size.get(r.run.id) || {})[k] != null); return `<td class="num" data-sort="${known ? sum(rs, k) : -1}">${known ? kbText(sum(rs, k)) || '0' : answer ? '–' : '…'}</td>`; };
    const batchesOf = f => [...groups].filter(([k, rs]) => k !== '' && rs.some(r => !keptNow(r.run)) && f(batchOf(d, {batch: k}), rs)).flatMap(([, rs]) => rs);
    const KINDS = [...mine ? [['chosen', 'the chosen', () => rows.filter(r => mine.has(r.run.id)), 'those chosen on Runs (their runs that are not under way)']] : [],
      ['oldb', 'outdated Tries and Runs', () => batchesOf((b, rs) => rs.some(isOld) && rs.every(r => isOld(r) || RUN_FAILED.includes(r.run.state))), 'those none of whose runs is as it would run now'],
      ['days', null, () => batchesOf(b => b && b.created != null && b.created < Date.now() / 1000 - days * 86400), 'those submitted before'],
      ['data', isCurrent() ? '' : `the data chosen in Results (${dataNow()})`, () => rows.filter(r => chosen.includes(r.run.id)), 'the runs Results, Post-process and Plot show now, and the warm-up ones of them (a run of several points: if all of them are)'],
      ['outdated', 'outdated', () => rows.filter(r => !r.gone && outdatedOf(r).length), 'completed, but not as they would run now'], ['gone', 'no longer in the study', () => rows.filter(r => r.gone), 'of a point, a machine or a run group it no longer has'],
      ['failed', 'failed', () => rows.filter(r => RUN_FAILED.includes(r.run.state)), 'failed, timed out, cancelled, lost, submission failed (sbatch refused them) …'], ['aside', 'not to count', () => rows.filter(setAside), 'unticked, or of a Try or Run that does not count'],
      ['warm', 'warm-up', () => rows.filter(r => r.warm), ''], ['all', 'all', () => rows, '']];
    const pick = f => f().filter(r => !keptNow(r.run));
    const kindsHtml = () => `tick: ${KINDS.map(([k, l, f, t]) => { const n = pick(f).length;
      return k === 'days' ? (can.some(r => r.run.batch != null) ? `<span title="${esc(t)}"><a href="#" data-dkind="days">Tries and Runs older than</a> <input type="number" data-ddays min="0" value="${days}" aria-label="days" style="width:56px"> days (<span data-dn="days">${n}</span>)</span>` : '')
        : l && (n || k === 'all') ? `<a href="#" data-dkind="${k}" title="${esc(t)}">${esc(l)} (${n})</a>` : ''; }).filter(Boolean).join(' · ')} · <a href="#" data-dkind="none">none</a>`;
    const runRow = r => { const x = r.run, why = keptNow(x), t = x.finished || x.started || x.submitted || x.queued;
      return `<tr data-under class="drun${why ? ' off' : ''}"><td></td><td><label title="${esc(why)}"><input type="checkbox" data-did="${x.id}" ${ticked.has(x.id) ? 'checked' : ''} ${why ? 'disabled' : ''}> ${esc(tT(r.target))} · <span class="mono">${esc(r.slug)}</span> ${repSay(r)}${r.rep != null ? ` <span class="meta">#${x.id}</span>` : ''}${x.points ? ` <span class="meta">(${x.points.length} points)</span>` : ''}</label></td>
        <td>${runBadge(x.state, x)}${warmBadge(r)}${outdatedOf(r).length ? ' ' + oldBadge(x.id, outdatedOf(r)) : acceptedOf(r) ? ' ' + accBadge(x.id, acceptedOf(r)) : ''}${r.gone ? ` <span class="badge gone" title="${esc(r.gone)}">not in the study</span>` : ''}${setAside(r) ? ` <span class="badge gone" title="${esc(asideOf(r) || 'unticked')}">not to count</span>` : ''} <span class="meta">${t ? esc(fmtWhen(t)) : ''}</span></td>${cell([r], 'kb')}${cell([r], 'remote_kb')}</tr>`; };
    const listHtml = () => `<table class="runs"><tr><th></th><th>Try or Run</th><th>runs</th><th class="num">here</th><th class="num">there</th></tr>
      ${[...groups].sort(([a, x], [b, y]) => both(y) - both(x) || b - a).map(([k, rs]) => { const b = batchOf(d, {batch: k}), cs = rs.filter(r => !keptNow(r.run)), n = cs.filter(r => ticked.has(r.run.id)).length, sorted = [...rs].sort((x, y) => both([y]) - both([x]) || y.run.id - x.run.id);
        return `<tr class="dbatch"><td><input type="checkbox" data-dbatch="${k}" ${n && n === cs.length ? 'checked' : ''} ${n && n < cs.length ? 'data-some' : ''} ${cs.length ? '' : 'disabled'} aria-label="${esc(`all its runs: ${b ? batchText(b) : 'no Try or Run'}`)}"></td><td data-sort="${k}"><a href="#" data-dopen="${k}" aria-expanded="${open.has(k)}" title="its runs, ${open.has(k) ? 'hidden' : 'shown'}">${open.has(k) ? '▾' : '▸'} ${esc(b ? batchLabel(b) : k === '' ? 'of no Try or Run' : `#${k}`)}</a></td>
          <td data-sort="${rs.length}">${n ? `<b>${n}</b> of ` : ''}${rs.length}${cs.length < rs.length ? ` <span class="meta">(${rs.length - cs.length} under way)</span>` : ''}</td>${cell(rs, 'kb')}${cell(rs, 'remote_kb')}</tr>${open.has(k) ? sorted.map(runRow).join('') : ''}`; }).join('')}</table>`;
    const dl = openDialog(`<form method="dialog"><h4>Delete ${what}</h4>
      <p class="meta">${one ? 'It goes' : 'Each ticked run goes'}, and it cannot be undone: its files copied back (here), its row in the results, its output and state. The shared directory stays. A point then short of its runs: <b>Run…</b> runs it anew.</p>
      <div data-dsaid><p class="meta pulse">what they take: looking here and on the machines…</p></div>
      ${one ? '' : `<div class="dkinds" data-dkinds>${kindsHtml()}</div>`}
      <div class="wrap" data-dlist style="max-height:44vh;overflow:auto">${listHtml()}</div>
      <label class="askopt" style="margin-top:10px"><input type="checkbox" data-dthere><span>${one ? `also its directory on ${esc(tT(rows[0].target))}` : 'also their directories on the machines'} <b data-dtheren></b><span class="meta">not ticked: ${one ? 'it stays' : 'they stay'} there, with all ${one ? 'it' : 'they'} wrote; shipyard then no longer knows of ${one ? 'it' : 'them'}</span></span></label>
      <div class="banner warn" data-dmiss style="margin:8px 0 0" hidden></div>
      <div class="row" style="justify-content:flex-end;margin-top:12px"><span class="meta" data-dsum style="margin-right:auto"></span><button value="no">Cancel</button><button value="ok" class="primary danger" data-ddel disabled>Delete</button></div></form>`, {cls: 'ask wide'});
    const at = s => dl.querySelector(s), sel = () => rows.filter(r => ticked.has(r.run.id)), known = k => [...size.values()].some(x => x[k] != null);
    const upd = () => {
      const rs = sel(), n = rs.filter(r => (size.get(r.run.id) || r.run).fetchable).length, there = at('[data-dthere]').checked, w = at('[data-dmiss]');
      at('[data-ddel]').disabled = !rs.length; at('[data-ddel]').textContent = `Delete ${one ? '' : rs.length || ''}`.trim();
      at('[data-dsum]').textContent = rs.length ? `${rs.length} run${rs.length > 1 ? 's' : ''}${answer ? `: ${kbText(sum(rs, 'kb')) || '0'} here${there ? `, ${known('remote_kb') ? kbText(sum(rs, 'remote_kb')) || '0' : 'not known how much'} on the machines` : ''}` : ''}` : 'tick the runs to delete';
      at('[data-dtheren]').textContent = known('remote_kb') && rs.length ? `(${kbText(sum(rs, 'remote_kb')) || '0'})` : '';
      w.hidden = !n; w.textContent = n ? `${one ? 'It still misses' : `${n} of them still miss${n > 1 ? '' : 'es'}`} files that Fetch could copy back: ${there ? `gone with ${n > 1 ? 'their directories' : 'its directory'} then` : 'once deleted, Fetch no longer can'}` : '';
      for (const x of dl.querySelectorAll('[data-dbatch]')) x.indeterminate = x.hasAttribute('data-some');
    };
    const draw = () => {  // (the list anew, where it was scrolled, the focus where it was)
      const ae = document.activeElement, key = ae && at('[data-dlist]').contains(ae) && ['did', 'dbatch', 'dopen'].find(k => ae.dataset[k] !== undefined), v = key && ae.dataset[key];
      at('[data-dlist]').innerHTML = listHtml();
      const f = key && at(`[data-${key}="${CSS.escape(v)}"]`); if (f) f.focus();
      upd();
    };
    const tick = (rs, v) => { for (const r of rs) if (!keptNow(r.run)) v ? ticked.add(r.run.id) : ticked.delete(r.run.id); };
    const keyOf = v => v === '' ? '' : +v;
    dl.addEventListener('change', ev => {
      const t = ev.target;
      if (t.dataset.did !== undefined) { tick(rows.filter(r => r.run.id === +t.dataset.did), t.checked); draw(); }
      else if (t.dataset.dbatch !== undefined) { tick(groups.get(keyOf(t.dataset.dbatch)), t.checked); draw(); }
      else upd();
    });
    dl.addEventListener('input', ev => { if (ev.target.dataset.ddays !== undefined) { days = Math.max(0, +ev.target.value || 0); at('[data-dn="days"]').textContent = pick(KINDS.find(k => k[0] === 'days')[2]).length; } });
    dl.addEventListener('keydown', ev => { if (ev.key === 'Enter' && ev.target.tagName === 'INPUT') ev.preventDefault(); });  // (not a submit: the Cancel button)
    dl.addEventListener('click', ev => {
      const k = ev.target.closest('[data-dkind]'), o = ev.target.closest('[data-dopen]');
      if (!k && !o) return;
      ev.preventDefault();
      if (o) { const g = keyOf(o.dataset.dopen); if (!open.delete(g)) open.add(g); return draw(); }
      ticked.clear();
      const kind = KINDS.find(x => x[0] === k.dataset.dkind);
      if (kind) tick(kind[2](), true);
      draw();
    });
    dl.addEventListener('close', () => { res(dl.returnValue === 'ok' && ticked.size ? {ids: [...ticked], there: at('[data-dthere]').checked} : null); });
    upd();
    api(`/api/study/${encodeURIComponent(d.name)}/runs`, {runs: can.map(r => r.run.id), ...(one || isCurrent() ? {} : {data: dataNow()})}).then(o => {
      if (!dl.isConnected) return;
      answer = o; chosen = o.chosen || [];
      for (const r of o.runs) size.set(r.id, r);
      at('[data-dsaid]').innerHTML = (one ? '' : `<p class="meta">${can.length} run${can.length === 1 ? '' : 's'} not under way: ${kbText(sum(can, 'kb')) || '0'} here${known('remote_kb') ? `, ${kbText(sum(can, 'remote_kb')) || '0'} on the machines` : ''}.</p>`)
        + ((o.machines || []).length ? `<div class="banner warn" style="margin:4px 0">Not known what they take there, nor can they be deleted there now (they stay, if asked for below too): ${itemsHtml(o.machines.map(m => m.error.startsWith(m.machine) ? m.error : `${tT(m.machine)}: ${m.error}`), esc)}</div>` : '');
      if (!one && chosen.length) at('[data-dkinds]').innerHTML = kindsHtml();
      draw();
    }).catch(e => { if (dl.isConnected) { answer = {}; at('[data-dsaid]').innerHTML = `<div class="banner err">${esc(e.message)}</div>`; draw(); } });
  });
}
// the runs Delete… of the study offers: those chosen (of the machine chosen), else all, also no longer in it
export const deletable = d => app.runChosen.size ? [...d.runs, ...(d.gone || [])].filter(r => r.run && runIn(r)) : app.runOn ? d.runs.filter(r => r.run && runIn(r)) : [...d.runs, ...(d.gone || [])].filter(r => r.run);
// asked, then deleted: runs (of the plan), or of one Try or Run b, or those chosen on Runs ({ids: their runs Delete takes, n:
// how many are chosen}); ticked at first: the one, b's, the chosen's
export async function deleteRuns(act, rows, {what, b = null, chosen = null} = {}, busy) {
  const d = app.runData, name = app.runSel, one = rows.length === 1 && !chosen;
  const head = what || (b ? `${esc(batchText(b))} of ${esc(d.title || d.name)}` : `runs of ${esc(d.title || d.name)}${chosen ? `: the ${chosen.n} chosen` : ''}`);
  const c = await askDelete(d, rows, head, chosen ? chosen.ids : what || b ? rows.filter(r => !keptNow(r.run)).map(r => r.run.id) : [], chosen && new Set(chosen.ids));
  if (!c || !c.ids.length) return;
  const tabs = c.ids.filter(id => app.runOpen.includes(id)).length;  // (their tabs close)
  if (!(one && what) && !confirm(`Delete ${c.ids.length} run${c.ids.length > 1 ? 's' : ''} of ${studyTitle()}${c.there ? ', with their directories on the machines' : ''}? It cannot be undone.${tabs ? ` ${tabs > 1 ? `Their ${tabs} tabs close` : c.ids.length > 1 ? 'The tab of one of them closes' : 'Its tab closes'}.` : ''}`)) return;
  busy.add(act); renderRun();
  try {
    const r = await api(`/api/study/${encodeURIComponent(name)}/runs`, {delete: c.ids, there: c.there, runs: []}), bad = (r.machines || []).filter(m => m.error);
    toast(`${r.deleted} run${r.deleted !== 1 ? 's' : ''} deleted${c.there ? '' : '; on the machines their directories stay'}${bad.length ? `; ${bad.map(m => `${tT(m.machine)}: ${m.error}`).join('; ')}` : ''}`, bad.length ? 10000 : 3000);
    if (app.runSel === name) {
      if (tabs) closeRuns(c.ids);
      if (b && c.ids.length === rows.length && !(d.gone || []).concat(d.runs).some(x => x.run && x.run.batch === b.id && !c.ids.includes(x.run.id))) app.runBatch = null;  // (it is gone)
      syncRoute(); resultsAnew();
    }
  } catch (e) { toastError(e); }
  finally { busy.delete(act); await loadRun(true); }
}
