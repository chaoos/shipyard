// Why runs are outdated, and Accept as current: what changed since they ran, shown, and accepted by hand where it does not
// matter (a comment, an echo): of one run, or of the runs shown (a Try or Run, the points chosen), those of the same
// change together; undone
import {app} from '../app.js';
import {outdatedItems, versionRef} from '../history.js';
import {tT} from '../lib/names.js';
import {toast, toastError} from '../lib/toast.js';
import {$, agoT, api, asBtn, closeBtn, esc, fmtWhen} from '../lib/util.js';
import {openDialog} from '../lib/widgets.js';
import {RUN_FAILED, acceptedOf, batchOf, batchText, isShort, outdatedOf, repSay, runsN} from './facts.js';
import {loadRun, resultsAnew} from './study.js';
const COUNTS_TIP = 'it counts as the study is now; another change makes it outdated again';
// the badge of a run (id) whose change was accepted (a: {at, why}): click, what changed, and Undo
export const accBadge = (id, a) => `<span class="badge accepted oldb"${asBtn()} data-outdated="${id}" title="${esc(`Accepted as current ${fmtWhen(a.at)}, though: ${a.why.join('; ')}: ${COUNTS_TIP} (click: what changed, Undo)`)}">accepted</span>`;
// (one that failed or was cancelled does not count either way)
const canAccept = r => outdatedOf(r).length > 0 && !isShort(r) && !RUN_FAILED.includes(r.run.state);
// in a run's view: the button of an outdated one
export const acceptBtn1 = r => canAccept(r) ? `<button class="small" data-outdated="${r.run.id}" title="What changed since it ran, and to accept it if it does not matter: ${COUNTS_TIP}">Accept as current…</button>` : '';
export const undoBtn1 = id => `<button class="small" data-unaccept="${id}" title="Not accepted any more: outdated again">Undo</button>`;
// above the table: of the runs (rows) shown those outdated, and those accepted (to undo it); '' none
export function acceptBtns(rows, of = '') {
  const ids = ok => rows.filter(r => r.run && ok(r)).map(r => r.run.id), old = ids(canAccept), acc = ids(acceptedOf);
  return (old.length ? `<button type="button" class="small" data-accept="${old.join(',')}" title="What changed since ${runsN(old.length)} ran, and to accept what does not matter (a comment, an echo): they count then as the study is now; any further change makes them outdated again">Accept${of} as current… (${runsN(old.length)})</button>` : '')
    + (acc.length ? `<button type="button" class="small" data-accept="${acc.join(',')}" data-undo title="What was accepted of them, and Undo">Accepted… (${runsN(acc.length)})</button>` : '');
}
const dialog = title => openDialog(`<div class="row"><h4 style="margin:0" data-oldtitle>${esc(title)}</h4><span style="margin-left:auto">${closeBtn('data-oldclose', 'Close', '', 'Close (Esc)')}</span></div><div class="oldbody"><p class="meta pulse">loading…</p></div>`, {id: 'old-dlg', cls: 'ask wide'});
const body = (dl, html) => { const b = dl.querySelector('.oldbody'); if (b) b.innerHTML = html; };
// the changes ({run: the change as shown}) accepted, or (undo) those of the runs (ids) not any more; whether all were
async function accept(name, arg, undo) {
  const here = () => app.runSel === name, ids = undo ? arg.runs : Object.keys(arg.changes).map(Number);
  let r = null;
  try {
    r = await api(`/api/study/${encodeURIComponent(name)}/accept`, {...arg, undo});
    const n = r.runs.length, bad = [r.changed.length ? `${runsN(r.changed.length)} changed again since: look again` : '', r.unknown.length ? `${runsN(r.unknown.length)} not: how ${r.unknown.length > 1 ? 'they' : 'it'} would run now does not work out` : ''].filter(Boolean);
    const said = [n || !bad.length ? `${runsN(n)} ${undo ? 'outdated again' : `accepted as current${r.count < n ? (r.count ? `, ${r.count} of them count${r.count > 1 ? '' : 's'}` : ', not to count') : ''}`}` : '', ...bad].filter(Boolean).join('; ');
    if (bad.length) toastError(new Error(said)); else toast(said);
    if (n) resultsAnew();
  } catch (e) { toastError(e); }
  finally { if (here()) await loadRun(true); }
  if (here() && document.activeElement === document.body) {  // (its button is gone)
    const f = (ids.includes(app.runPick) && $('#run-head')) || $('#run-batch');
    if (f) f.focus({preventScroll: true});
  }
  return !!r && !r.changed.length;
}
// Why a run is outdated, and of each reason what changed (/api/run/ID/outdated), to accept it; or what was accepted, to undo it
export async function openOutdated(id) {
  const name = app.runSel, dl = dialog(`Run ${id}: why it is outdated`);
  let d;
  try { d = await api(`/api/run/${id}/outdated`); } catch (e) { body(dl, `<div class="err-inline">${esc(e.message)}</div>`); return; }
  const r = d.run, at = d.accepted;
  if (at) dl.querySelector('[data-oldtitle]').textContent = `Run ${id}: accepted as current`;
  const act = at ? `<span class="meta">Accepted ${agoT(at)}: it counts as the study is now, though this changed since it ran. Another change makes it outdated again.</span><button data-go title="Not accepted any more: outdated again">Undo</button>`
    : d.change ? '<span class="meta">This does not matter (a comment, an echo)? Accepted, it counts as the study is now; another change makes it outdated again.</span><button data-go>Accept as current</button>'
    : d.current === 'outdated' && RUN_FAILED.includes(r.state) ? '<span class="meta">It did not complete: it does not count either way.</span>'
    : d.current === 'outdated' && !(d.items || []).some(i => i.kind === 'short') ? '<span class="meta">It cannot be accepted as current: how it would run now does not work out (the study has a problem).</span>' : '';
  body(dl, `<p class="meta">${esc(tT(r.target))} · <code>${esc(r.slug || '')}</code> · ${r.rep ? `repeat ${r.rep}` : `#${r.id}`}${r.submitted ? ` · submitted ${agoT(r.submitted)}` : ''}${r.settings ? ` · ${versionRef(r.settings, 'study')}` : ''}</p>`
    + (d.items.length ? outdatedItems(d.items) : '<p>Not outdated (any more): it is as it would run now.</p>') + (act ? `<div class="row oldact">${act}</div>` : ''));
  const go = dl.querySelector('[data-go]');
  if (go) go.addEventListener('click', async () => {
    dl.close();
    if (!await accept(name, at ? {runs: [id]} : {changes: {[id]: d.change}}, !!at) && !at && app.runSel === name) openOutdated(id);  // (changed again meanwhile: as it is now)
  });
}
const RUNS_NAMED = 12;  // (runs of a change named, the others counted)
function groupRuns(d, rs) {  // (by machine: n=1 r2, n=2 #31)
  const by = {};
  for (const r of rs.slice(0, RUNS_NAMED)) (by[r.target] = by[r.target] || []).push(`<span class="mono">${esc(r.slug)}</span> ${repSay(r)}`);
  const bs = [...new Set(rs.map(r => batchText(batchOf(d, r))).filter(Boolean))];
  return `${Object.entries(by).map(([t, xs]) => `${esc(tT(t))}: ${xs.join(', ')}`).join('; ')}${rs.length > RUNS_NAMED ? `; and ${rs.length - RUNS_NAMED} more` : ''}${bs.length ? ` (of ${esc(bs.slice(0, 4).join(', '))}${bs.length > 4 ? ' …' : ''})` : ''}`;
}
// Of several runs: each change with its runs, ticked, to accept it or undo that (one change: ticked already)
async function openChanges(ids, undo) {
  const name = app.runSel, d = app.runData, dl = dialog(undo ? 'Accepted as current' : 'Accept as current');
  let got;
  try { got = await api(`/api/study/${encodeURIComponent(name)}/outdated`, {runs: ids, accepted: undo}); } catch (e) { body(dl, `<div class="err-inline">${esc(e.message)}</div>`); return; }
  const gs = got.groups.map(g => ({...g, ok: g.runs.filter(r => undo || r.change)})), one = gs.length === 1;
  if (!gs.length) return body(dl, `<p>${undo ? 'None of them is accepted as current (any more).' : 'None of them is outdated (any more).'}</p>`);
  body(dl, `<p class="meta">${undo ? 'What changed since these runs ran, and was accepted: they count as the study is now. Undone, they are outdated again.' : 'What changed since these runs ran. Accept what does not matter for their results (a comment, an echo): they count then as the study is now. Any further change makes them outdated again.'}</p>
    ${one ? '' : `<div class="row meta">${gs.length} different changes: tick those ${undo ? 'to undo' : 'that do not matter'} (<a href="#" data-gall="1">all</a> · <a href="#" data-gall="">none</a>)</div>`}
    ${gs.map((g, i) => `<div class="olditem chg"><label><input type="checkbox" data-gi="${i}" ${one && g.ok.length ? 'checked' : ''} ${g.ok.length ? '' : 'disabled'}> <b>${runsN(g.runs.length)}</b></label> <span class="meta">${groupRuns(d, g.runs)}</span>
      ${g.ok.length < g.runs.length ? `<div class="meta">${runsN(g.runs.length - g.ok.length)} of them cannot be accepted: how ${g.runs.length - g.ok.length > 1 ? 'they' : 'it'} would run now does not work out (the study has a problem)</div>` : ''}
      <details ${i ? '' : 'open'}><summary class="meta">${esc([...new Set(g.items.map(x => x.why))].join('; '))}${g.runs.length > 1 ? ` (shown: run ${g.of}; ${g.sure ? 'the others: the same change' : '<b>how the others ran was not kept: not known to be the same</b>'})` : ''}</summary>${outdatedItems(g.items)}</details></div>`).join('')}
    <div class="row oldact"><b data-gsum></b><button data-go></button></div>`);
  const all = () => [...dl.querySelectorAll('[data-gi]')], picked = () => all().filter(x => x.checked).flatMap(x => gs[+x.dataset.gi].ok);
  const upd = () => {
    const n = picked().length, go = dl.querySelector('[data-go]');
    dl.querySelector('[data-gsum]').textContent = n ? runsN(n) : 'tick a change';
    go.disabled = !n; go.textContent = undo ? 'Undo' : 'Accept as current';
  };
  dl.addEventListener('change', upd);
  dl.addEventListener('click', async ev => {
    const a = ev.target.closest('[data-gall]');
    if (a) { ev.preventDefault(); for (const x of all()) x.checked = !!a.dataset.gall && !x.disabled; return upd(); }
    if (!ev.target.closest('[data-go]')) return;
    const rs = picked();
    dl.close();
    await accept(name, undo ? {runs: rs.map(r => r.id)} : {changes: Object.fromEntries(rs.map(r => [r.id, r.change]))}, undo);
  });
  upd();
}
export function wireAccept() {
  $('#run-view').addEventListener('click', ev => {
    const b = ev.target.closest('[data-accept]'), u = ev.target.closest('[data-unaccept]');
    if (!(b || u) || !app.runData || app.runData.name !== app.runSel) return;
    if (u) { u.disabled = true; accept(app.runSel, {runs: [+u.dataset.unaccept]}, true); }
    else openChanges(b.dataset.accept.split(',').map(Number), 'undo' in b.dataset);
  });
}
