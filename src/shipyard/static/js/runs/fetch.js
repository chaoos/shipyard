// Fetch: the files the study copies back that completed runs miss here, copied from the machines (by hand): of the runs
// shown (a Try or Run, the points chosen), of a point, of one run; what came of it, once it is done
import {app} from '../app.js';
import {mT} from '../lib/names.js';
import {toast, toastError} from '../lib/toast.js';
import {$, api, esc, fmtWhen} from '../lib/util.js';
import {fetching, missingText} from './facts.js';
import {loadRun, resultsAnew} from './study.js';
import {brList, renderRun, runById} from './view.js';
const FETCH_TIP = 'copy the files the study copies back, and not here yet, from the machine, and take the values anew; nothing here is replaced, nothing runs again';
const runsN = n => `${n} run${n > 1 ? 's' : ''}`;
// the button for the runs (rows) that miss files Fetch could copy back; '' none (text: what it is named by)
export function fetchBtn(rows, text = 'Fetch missing files') {
  const ids = rows.filter(r => r.run && r.run.fetchable && !fetching(r.run)).map(r => r.run.id), at = rows.filter(r => r.run && fetching(r.run)).length;
  if (!ids.length) return at ? `<button class="small busy" disabled title="their files are being copied">Fetching (${runsN(at)})</button>` : '';
  return `<button type="button" class="small" data-fetch="${ids.join(',')}" title="${esc(`Of ${runsN(ids.length)} with files missing: ${FETCH_TIP}`)}">${text} (${runsN(ids.length)})</button>`;
}
// a run's own, in its view (also of files said not to be there: looked for again)
export const fetchBtn1 = x => !(x.missing || []).length && !fetching(x) ? ''
  : `<button class="small${fetching(x) ? ' busy' : ''}" data-fetch="${fetching(x) ? '' : x.id}" title="${esc(fetching(x) ? 'its missing files are being copied' : `Its ${x.missing.length} missing: ${FETCH_TIP}`)}">Fetch</button>`;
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
  const wait = ms => new Promise(r => setTimeout(r, ms)), busy = () => here() && mine().some(r => fetching(r.run));
  if (busy()) { await wait(1000); if (here()) await loadRun(true); }  // (a few files: soon)
  while (busy()) await wait(500);  // (then the page's own refresh has it)
  if (!here()) return;
  resultsAnew(); fetchSaid(mine());
  if (got.runs.includes(app.runPick) && app.runBr && app.runBr.run === app.runPick && app.runBr.data) { await brList(); renderRun(); }  // (its files as they were listed: anew)
}
export function wireFetch() {
  $('#run-view').addEventListener('click', async ev => {
    const b = ev.target.closest('[data-fetch]');
    if (!b || !b.dataset.fetch || !app.runData || app.runData.name !== app.runSel) return;
    const ids = b.dataset.fetch.split(',').map(Number);
    b.dataset.fetch = '';  // (until it is drawn again: once)
    await fetchRuns(ids);
    if (document.activeElement === document.body && app.runPick != null && ids.includes(app.runPick) && $('#run-head')) $('#run-head').focus({preventScroll: true});  // (its button is gone)
  });
}
