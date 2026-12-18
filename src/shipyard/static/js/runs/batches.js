// A study's Tries and Runs on its page: the bar above the runs' table (one chosen, its note, whether it counts), and how
// each machine went, under the study's buttons
import {app} from '../app.js';
import {tT} from '../lib/names.js';
import {formatRoute} from '../lib/route.js';
import {toastError} from '../lib/toast.js';
import {$, api, esc} from '../lib/util.js';
import {syncRoute} from '../nav.js';
import {acceptBtns} from './accept.js';
import {giveBtn} from './assume.js';
import {batchLabel, countingText, machineBadge, machineText} from './chips.js';
import {batchOf, batchText, isShort, ofBatch} from './facts.js';
import {fetchBtn} from './fetch.js';
import {planOld} from './parts.js';
import {UNDER_WAY, loadRun, resultsAnew, runIn, runPoints} from './study.js';
import {renderRun, runById} from './view.js';
// the batch chosen (?batch=): null: every run (also: not there any more)
export const batchShown = d => app.runBatch == null ? null : batchOf(d, {batch: app.runBatch}) || null;
// a link to a batch's runs: its short name, the whole in its title
export const batchLink = (d, b) => b ? `<a href="${esc(formatRoute({view: 'runs', study: d.name, batch: b.id}))}" title="${esc(batchLabel(b) + '\nits runs only')}">${batchText(b)}</a>` : '';
const noteTyped = b => !!app.batchNote && !!b && app.batchNote.study === app.runSel && app.batchNote.id === b.id;  // (a note of it, not saved yet)
export function batchBarHtml(d) {
  const all = d.batches || [], b = batchShown(d), typed = noteTyped(b) ? app.batchNote.text : null;
  if (!all.length && app.runBatch == null) return '';
  return `<div class="batchbar"><label class="meta">Show <select id="run-batch" title="The runs of one Try or Run only (each submission is one), or all"><option value="">All runs</option>${all.map(x => `<option value="${x.id}" ${x === b ? 'selected' : ''}>${esc(batchLabel(x))}</option>`).join('')}</select></label>
    ${b ? `<input type="text" id="batch-note" value="${esc(typed ?? b.note ?? '')}" placeholder="a note on this ${b.kind === 'try' ? 'Try' : 'Run'}" aria-label="note on ${batchText(b)}" title="A note, e.g. what it was for: shown in the list (saved as you leave the field or press Enter; Escape: as it was)">
    <label class="meta" title="Its runs count: repeats of their points, in the results. Unticked: none of them but those set to count by themselves (Count of the run; they stay; Run… then runs what is missing)"><input type="checkbox" id="batch-counts" ${b.counts ? 'checked' : ''}> counts</label>${!b.counts && b.counting ? `<span class="meta" id="batch-counting" title="Set to count by themselves (Count of the run): they stay so while it is unticked; ticked, all its runs count">${esc(countingText(b).trim())}</span>` : ''}`
      : app.runBatch != null && planOld() ? `<span class="meta pulse">loading #${app.runBatch}…</span>` : app.runBatch != null ? `<span class="meta">No Try or Run #${app.runBatch} with runs here (deleted?): all runs are shown</span>` : ''}
    ${fetchBtn([...ofBatch(d, b).runs.filter(runIn), ...(b && !runPoints.size && !app.runOn ? ofBatch(d, b).gone : [])], runPoints.size || app.runOn ? 'Fetch missing files of the chosen' : undefined)}
    ${giveBtn(ofBatch(d, b).runs.filter(r => isShort(r) && runIn(r)), 'here')}
    ${acceptBtns(ofBatch(d, b).runs.filter(runIn), runPoints.size || app.runOn ? ' the chosen' : '')}
    ${b ? `<button class="small danger" data-run="delbatch" ${ofBatch(d, b).runs.some(r => runIn(r) && !UNDER_WAY.includes(r.run.state)) || ofBatch(d, b).gone.length ? '' : 'disabled'} title="Delete ${runPoints.size || app.runOn ? 'the chosen of its runs' : 'its runs, and it with them'}: what each takes is listed (asks first)">Delete…</button>` : ''}</div>`;
}
// how it went on each machine: a badge, a link to the run that says so; '' while nothing was ever run
export function machinesHtml(d) {
  const ms = Object.entries(d.machines || {});
  if (!d.runs.some(r => r.run) && !(d.gone || []).length) return '';
  return `<div class="mstates">${ms.map(([t, m]) => (x => m.run ? `<a href="${esc(formatRoute({view: 'runs', study: d.name, run: m.run}))}" title="${esc(machineText(m) + '\nopen that run')}">${x}</a>` : `<span title="${esc(machineText(m))}">${x}</span>`)(`${esc(tT(t))} ${machineBadge(m)}`)).join('')}</div>`;
}
// what the Run dialog says of the machines whose runs (those their rows show) failed, sbatch refused or gave no values (the badges there: of each)
export const machinesSaid = d => Object.entries(d.machines || {}).filter(([, m]) => ['failed', 'submission failed', 'no values'].includes(m.state))
  .map(([t, m]) => `<div class="meta">${esc(tT(t))} ${machineBadge(m)} ${esc(machineText(m))}</div>`).join('');
async function setBatch(name, id, change, opts = {}) {
  try { await api(`/api/study/${encodeURIComponent(name)}/batches`, {id, ...change}, opts); if ('counts' in change && app.runSel === name) resultsAnew(); }
  catch (e) { toastError(e); return false; }
  finally { if (app.runSel === name) await loadRun(true); }
  return true;
}
// (left, Enter, or the page goes elsewhere, by Back too: once; of the study and the batch it was typed at)
export async function saveNote(last = false) {
  const n = app.batchNote;
  if (!n || n.busy) return;
  if (n.text.trim() === n.was) { app.batchNote = null; return; }
  n.busy = true;
  const ok = await setBatch(n.study, n.id, {note: n.text}, {keepalive: last});
  n.busy = false;
  if (ok && app.batchNote === n) { app.batchNote = null; renderRun(); }  // (not saved: as typed, still there)
}
export function wireBatches() {
  const v = $('#run-view');
  v.addEventListener('input', ev => {
    if (ev.target.id !== 'batch-note') return;
    const n = app.batchNote, b = batchShown(app.runData);  // (typed on while it is saved: was not known, saved whatever it is)
    app.batchNote = {study: app.runSel, id: app.runBatch, was: n && noteTyped(b) && (n.busy || n.was === null) ? null : (b || {}).note || '', text: ev.target.value};
  });
  v.addEventListener('focusout', ev => { if (ev.target.id === 'batch-note') saveNote(); });
  window.addEventListener('pagehide', () => { if ($('#batch-note')) saveNote(true); });  // (the page closed or loaded anew)
  v.addEventListener('keydown', ev => {
    if (ev.target.id !== 'batch-note') return;
    if (ev.key === 'Enter') saveNote();
    else if (ev.key === 'Escape' && app.batchNote) { ev.stopPropagation(); app.batchNote = null; renderRun(); }
  });
  v.addEventListener('change', ev => {
    const d = app.runData, t = ev.target;
    if (t.id === 'run-batch') {
      app.runBatch = t.value ? +t.value : null;
      const r = app.runPick != null && runById(d, app.runPick);
      if (app.runBatch != null && r && r.run.batch !== app.runBatch) { app.runPick = null; app.runLog = null; app.runLogTab = null; }  // (the run opened: not of it)
      syncRoute(); renderRun();
    } else if (t.id === 'batch-counts') setBatch(app.runSel, app.runBatch, {counts: t.checked});
  });
}
