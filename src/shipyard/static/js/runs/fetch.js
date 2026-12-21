// Fetch: the files the study copies back that completed runs miss here, copied from the machines (by hand): of the runs
// shown (a Try or Run, the points chosen), of a point, of one run; first what is missing, whether it is there and what it
// would copy (looked at on each machine), then Fetch; what came of it, once it is done
import {app} from '../app.js';
import {askingHtml} from '../lib/load.js';
import {mT, tT} from '../lib/names.js';
import {toast, toastError} from '../lib/toast.js';
import {$, api, esc, fmtSize, fmtWhen, shPath} from '../lib/util.js';
import {openDialog} from '../lib/widgets.js';
import {fetching, missingN, missingNamed, missingText, repSay, runsN} from './facts.js';
import {planOld} from './parts.js';
import {loadRun, resultsAnew} from './study.js';
import {brList, renderRun, runById} from './view.js';
const FETCH_TIP = 'copy the files the study copies back, and not here yet, from the machine, and take the values anew; nothing here is replaced, nothing runs again';
// the button for the runs (rows) that miss files Fetch could copy back; '' none (text: what it is named by)
export function fetchBtn(rows, text = 'Fetch missing files') {
  const ids = rows.filter(r => r.run && r.run.fetchable && !fetching(r.run)).map(r => r.run.id), at = rows.filter(r => r.run && fetching(r.run)).length;
  if (!ids.length) return at ? `<button class="small busy" disabled title="their files are being copied">Fetching (${runsN(at)})</button>` : '';
  return `<button type="button" class="small" data-fetch="${ids.join(',')}" title="${esc(`Of ${runsN(ids.length)} with files missing: ${FETCH_TIP}`)}">${text} (${runsN(ids.length)})</button>`;
}
// a run's own, in its view (also of files said not to be there: looked for again)
export const fetchBtn1 = x => !(x.missing || []).length && !fetching(x) ? ''
  : `<button class="small${fetching(x) ? ' busy' : ''}" data-fetch="${fetching(x) ? '' : x.id}" title="${esc(fetching(x) ? 'its missing files are being copied' : `Its ${missingN(x)} missing: ${FETCH_TIP}`)}">Fetch</button>`;
// a run's badge 'N files missing': a click, Fetch's dialog of it (also of files said not to be there: looked for again), the
// run not opened; while they are being fetched, only said
export function missBadge(x) {
  const n = missingN(x), t = `${n} file${n > 1 ? 's' : ''} missing`, tip = 'What the study copies back, and this run has not here:\n' + missingNamed(x).join('\n');
  return fetching(x) ? `<span class="badge s-stale" title="${esc(tip + '\n(being fetched)')}">${t}</span>`
    : `<button type="button" class="badge s-stale missb" data-fetch="${x.id}" title="${esc(tip + '\n(click: whether it is on the machine, and Fetch)')}">${t}</button>`;
}
// what the last one did, for the run's history: fetched 16 Dec 10:02 (2 of 3; out.json: the one here stays)
export function fetchedText(x) {
  const f = x.fetched;
  return f ? `fetched ${fmtWhen(f.at)}${f.copied || f.kept.length ? ` (${[f.copied ? `${f.copied} copied` : '', f.kept.length ? `another there, the one here stays: ${f.kept.join(', ')}` : ''].filter(Boolean).join('; ')})` : ''}` : '';
}
function fetchSaid(runs) {  // (done: how many have all their files, what the others still miss)
  const left = runs.filter(r => (r.run.missing || []).length), all = runs.length - left.length;
  const why = [...new Set(left.flatMap(r => missingText(r.run)))];
  toast([all ? `${runsN(all)} ${all > 1 ? 'have' : 'has'} all ${all > 1 ? 'their' : 'its'} files now` : '',
    left.length ? `${runsN(left.length)} still ${left.length > 1 ? 'miss' : 'misses'} some: ${why.slice(0, 2).join('; ')}${why.length > 2 ? ' …' : ''}` : ''].filter(Boolean).join('; '), left.length ? 10000 : 4000);
}
async function fetchRuns(ids) {
  const name = app.runSel, here = () => app.runSel === name && app.runData && app.runData.name === name;
  let got;
  try {
    got = await api(`/api/study/${encodeURIComponent(name)}/fetch`, {runs: ids});
    if (got.machines.length) toastError(new Error(got.machines.map(m => `${mT(m.machine)}: ${m.error}`).join('; ')));
    else if (!got.runs.length) toast('No files missing');
  } catch (e) { toastError(e); }
  if (!here()) return;
  await loadRun(true);
  if (!got || !got.runs.length) return;
  const mine = () => got.runs.map(id => runById(app.runData, id)).filter(Boolean);
  // (its runs as they are now: not of the last known answer, one of before the Fetch, while the new one is worked out)
  const wait = ms => new Promise(r => setTimeout(r, ms)), busy = () => here() && (planOld() || mine().some(r => fetching(r.run)));
  if (busy()) { await wait(1000); if (here()) await loadRun(true); }  // (a few files: soon)
  while (busy()) await wait(500);  // (then the page's own refresh has it)
  if (!here()) return;
  resultsAnew(); fetchSaid(mine());
  if (got.runs.includes(app.runPick) && app.runBr && app.runBr.run === app.runPick && app.runBr.data) { await brList(); renderRun(); }  // (its files as they were listed: anew)
}
// what looking found of a file a run misses (fetch_missing: state), in words
const LOOK_SAYS = {here: 'one of that name is here, it stays', 'directory gone': 'its directory is gone'};
const FOLD = 12;  // (runs of a machine: more, by output)
// Fetch's dialog of runs (ids): what each misses as known here at once, then of each machine (asked side by side) whether it
// is there, what is there and what Fetch would copy. Resolves to the ids to Fetch (the dialog's button), null (closed).
// Of attempts (Data points: given, [{target, slug, rep, run: {id, run_dir, missing}}] of the study name): those
export function fetchDialog(ids, given = null, name = app.runSel) {
  return new Promise(res => {
    const d = app.runData, rows = given || ids.map(id => runById(d, id)).filter(Boolean), by = new Map(), open = new Map();
    for (const r of rows) { const m = r.target.split('%')[0]; if (!by.has(m)) by.set(m, {rows: [], got: null, wait: null, error: null}); by.get(m).rows.push(r); }
    const one = rows.length === 1, manyN = k => given ? `${k} attempt${k === 1 ? '' : 's'}` : runsN(k);
    const fileLine = (r, f) => `<li><code title="${esc(shPath(f.there))}">${esc(shPath(f.there === `${r.run.run_dir}/${f.path}` ? f.path : f.there))}</code> <span class="meta">${fmtSize(f.size)} · ${esc(fmtWhen(f.mtime))}</span>${f.there === `${r.run.run_dir}/${f.path}` ? '' : ` <span class="meta">as ${esc(shPath(f.path))}</span>`}</li>`;
    const saysHtml = (r, e) => e.state == null ? '' : e.state === 'there' ? ` → <b class="ok">there</b>, copied: <ul class="flist">${e.files.map(f => fileLine(r, f)).join('')}</ul>`
      : ` → <b class="warn">${esc(LOOK_SAYS[e.state] || e.state)}</b>${e.said ? ` <span class="meta">(${esc(e.said)})</span>` : ''}${e.kept.length ? `: <span class="mono">${esc(e.kept.map(shPath).join(', '))}</span>` : ''}`;
    const entryHtml = (r, e) => `<li data-fwhat="${esc(e.what)}"><b>${esc(e.what)}</b>${e.point ? ` <span class="mono">${esc(e.point)}</span>` : ''}: <span class="meta">${esc(e.why)}${e.points ? ` (${e.points[0]} of its ${e.points[1]} points)` : ''}</span>${saysHtml(r, e)}</li>`;
    const sizeOf = x => x.missing.reduce((a, e) => a + e.files.reduce((b, f) => b + f.size, 0), 0), nOf = x => x.missing.reduce((a, e) => a + e.files.length, 0);
    const shortOf = (g, x) => g.error ? 'not looked at' : g.got && g.got.offline ? 'not asked' : !x ? (g.got ? 'nothing missing now' : 'looking…') : x.fetching ? 'another Fetch is at it'
      : nOf(x) ? `${nOf(x)} file${nOf(x) > 1 ? 's' : ''} (${fmtSize(sizeOf(x))}) to copy` : 'nothing to copy';
    const listHtml = (r, x) => !x.list || !x.list.length ? '' : `<details data-fkey="l${x.id}"${open.get(`l${x.id}`) ? ' open' : ''}><summary>what is in its directory there (${x.list.length}${x.more ? '+' : ''})</summary>
      <table class="runs flisting">${x.list.map(f => `<tr><td class="mono">${esc(shPath(f.path))}${f.dir ? '/' : ''}</td><td class="num">${f.dir ? '' : fmtSize(f.size)}</td><td class="meta">${esc(fmtWhen(f.mtime))}</td></tr>`).join('')}</table>
      ${x.more ? `<p class="meta">the first ${x.list.length}; all of them: its ${given ? 'Files' : `<a href="#/runs/${encodeURIComponent(name)}/run/${x.id}" data-fgoto>Files</a>`}</p>` : ''}</details>`;
    const lookOf = (g, r) => g.got && g.got.runs ? g.got.runs.find(x => x.id === r.run.id) : undefined;
    const runHtml = (g, r, what) => {
      const x = lookOf(g, r), k = `r${r.run.id}${what ? ':' + what : ''}`, mine = e => !what || e.what === what;
      if (g.got && g.got.runs && !x) return '';  // (deleted meanwhile)
      const es = x ? x.missing.filter(mine) : (r.run.missing || []).filter(mine).map(e => ({...e, state: null}));
      return `<details class="frun" data-fkey="${k}"${open.has(k) ? (open.get(k) ? ' open' : '') : rows.length <= 3 ? ' open' : ''}><summary>${esc(tT(r.target))} · <span class="mono">${esc(r.slug)}</span> ${esc(repSay(r))}${r.rep != null ? ` <span class="meta">#${r.run.id}</span>` : ''} — <span class="meta" data-fshort>${esc(shortOf(g, x))}</span>${x && x.gone ? ' <span class="badge s-stale">directory gone</span>' : ''}</summary>
        <ul class="fmiss">${es.map(e => entryHtml(r, e)).join('') || '<li class="meta">nothing missing now</li>'}</ul>${x ? listHtml(r, x) : ''}</details>`;
    };
    const foldHtml = (g, m) => {  // (many runs: by output, the runs inside)
      const whats = [...new Set(g.rows.flatMap(r => ((lookOf(g, r) || r.run).missing || []).map(e => e.what)))];
      return whats.map(w => { const rs = g.rows.filter(r => ((lookOf(g, r) || r.run).missing || []).some(e => e.what === w)), there = rs.filter(r => (lookOf(g, r) || {missing: []}).missing.some(e => e.what === w && e.files.length)).length, k = `o${m}:${w}`;
        return `<details data-fkey="${esc(k)}"${open.get(k) ? ' open' : ''}><summary><b>${esc(w)}</b>: ${manyN(rs.length)}${g.got && g.got.runs ? `, there: ${there}` : ''}</summary>${rs.map(r => runHtml(g, r, w)).join('')}</details>`; }).join('');
    };
    const machineHtml = ([m, g]) => `<section class="fmachine" data-fm="${esc(m)}"><h5>${esc(mT(m))} <span class="meta">${manyN(g.rows.length)}</span></h5>
      ${g.error ? `<div class="banner err" role="alert">${esc(g.error)} <button type="button" class="small" data-flook="${esc(m)}">Look again</button></div>`
        : g.got && g.got.offline ? `<div class="banner warn">${esc(mT(m))} is not connected (${esc(g.got.offline)}): not looked at, not fetched. <button type="button" class="small" data-fconnect="${esc(m)}">Connect</button></div>`
        : !g.got ? (g.wait ? askingHtml(g.wait.on, g.wait.since) : '<p class="meta pulse" role="status">looking…</p>') : ''}
      ${g.rows.length > FOLD ? foldHtml(g, m) : g.rows.map(r => runHtml(g, r)).join('')}</section>`;
    const todo = () => [...by.values()].filter(g => g.got && g.got.runs).flatMap(g => g.got.runs.filter(x => !x.fetching));
    const dl = openDialog(`<form method="dialog"><h4>Fetch missing files${one ? '' : ` of ${manyN(rows.length)}`}</h4>
      <p class="meta">What ${one ? 'it misses' : 'each misses'} here, and on ${by.size > 1 ? 'the machines' : esc(mT([...by.keys()][0] || ''))} whether it is there and what Fetch would copy. Nothing here is replaced, nothing runs again.</p>
      <div data-flist style="max-height:56vh;overflow:auto"></div>
      <div class="row" style="justify-content:flex-end;margin-top:12px"><span class="meta" data-fsum style="margin-right:auto"></span><button value="no">Cancel</button><button value="ok" class="primary" data-fgo disabled>Fetch</button></div></form>`, {cls: 'ask wide'});
    const at = s => dl.querySelector(s);
    const draw = () => {
      if (!dl.isConnected) return;
      const ae = document.activeElement, key = ae && at('[data-flist]').contains(ae) && ae.closest('[data-fkey]'), k = key && key.dataset.fkey, list = at('[data-flist]'), top = list.scrollTop;
      list.innerHTML = [...by].map(machineHtml).join('') || '<p class="meta">Nothing missing.</p>';
      list.scrollTop = top;
      const f = k && list.querySelector(`[data-fkey="${CSS.escape(k)}"] > summary`); if (f) f.focus();
      const xs = todo(), files = xs.reduce((a, x) => a + nOf(x), 0), bytes = xs.reduce((a, x) => a + sizeOf(x), 0), runs = xs.filter(nOf).length;
      const busy = [...by].filter(([, g]) => !g.got && !g.error).map(([m]) => mT(m)), go = at('[data-fgo]');
      go.disabled = !files; go.textContent = files ? `Fetch ${files} file${files > 1 ? 's' : ''} (${fmtSize(bytes)}) of ${manyN(runs)}` : 'Fetch';
      at('[data-fsum]').textContent = busy.length ? `still looking on ${busy.join(', ')}…` : files ? '' : 'Nothing to copy';
    };
    const look = m => {
      const g = by.get(m);
      g.got = null; g.error = null; g.wait = null; draw();
      api(`/api/study/${encodeURIComponent(name)}/fetch/look`, {machine: m, runs: g.rows.map(r => r.run.id)}, {onwait: w => { g.wait = w; draw(); }})
        .then(o => { g.got = o; }, e => { g.error = e.message; }).finally(draw);  // (closed meanwhile: draw does nothing)
    };
    dl.addEventListener('toggle', ev => { const k = ev.target.dataset && ev.target.dataset.fkey; if (k) open.set(k, ev.target.open); }, true);
    dl.addEventListener('click', async ev => {
      const c = ev.target.closest('[data-fconnect]'), l = ev.target.closest('[data-flook]');
      if (ev.target.closest('[data-fgoto]')) return dl.close();
      if (l) return look(l.dataset.flook);
      if (!c) return;
      c.disabled = true;
      try { await api(`/api/machine/${encodeURIComponent(c.dataset.fconnect)}/connect`, {}); look(c.dataset.fconnect); }
      catch (e) { if (dl.isConnected) { by.get(c.dataset.fconnect).error = e.message; draw(); } }
    });
    dl.addEventListener('close', () => { const xs = todo(); res(dl.returnValue === 'ok' && xs.length ? xs.map(x => x.id) : null); });
    draw();
    for (const m of by.keys()) look(m);
  });
}
// Activity's Fetch…: the study opened, the dialog of those runs once its plan is in (app.runFetchAsk; a minute at most)
export async function fetchAsked() {
  const a = app.runFetchAsk, d = app.runData;
  if (!a || a.study !== app.runSel || !d || d.name !== a.study) return;
  app.runFetchAsk = null;
  if (Date.now() - a.at > 60000) return;
  const ids = a.ids.filter(id => (r => r && r.run.fetchable && !fetching(r.run))(runById(d, id)));
  if (!ids.length) return toast('No files missing that Fetch could copy back');
  const got = await fetchDialog(ids);
  if (got && app.runData && app.runData.name === a.study) await fetchRuns(got);
}
export function wireFetch() {
  $('#run-view').addEventListener('click', async ev => {  // (on the way down: before the click of a run's cell or row)
    const b = ev.target.closest('[data-fetch]');
    if (!b || !b.dataset.fetch) return;
    if (b.closest('[data-rid]')) ev.stopPropagation();  // (its badge: the run not opened too)
    if (!app.runData || app.runData.name !== app.runSel) return;
    const ids = await fetchDialog(b.dataset.fetch.split(',').map(Number));
    if (!ids || !app.runData || app.runData.name !== app.runSel) return;
    if (b.isConnected) b.dataset.fetch = '';  // (until it is drawn again: once)
    await fetchRuns(ids);
    if (document.activeElement === document.body && app.runPick != null && ids.includes(app.runPick) && $('#run-head')) $('#run-head').focus({preventScroll: true});  // (its button is gone)
  }, true);
}
