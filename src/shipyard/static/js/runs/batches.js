// A study's Tries and Runs on its page: the bar above the runs' table (one chosen, its note, whether it counts); what the Run
// dialog says of how each machine went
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
import {UNDER_WAY, loadRun, resultsAnew, runIn} from './study.js';
import {renderRun} from './view.js';
// the batch chosen (?batch=): null: every run (also: not there any more)
export const batchShown = d => app.runBatch == null ? null : batchOf(d, {batch: app.runBatch}) || null;
// a link to a batch's runs: its short name, the whole in its title
export const batchLink = (d, b) => b ? `<a href="${esc(formatRoute({view: 'runs', study: d.name, tab: 'runs', batch: b.id}))}" title="${esc(batchLabel(b) + '\nits runs only')}">${batchText(b)}</a>` : '';
const noteTyped = b => !!app.batchNote && !!b && app.batchNote.study === app.runSel && app.batchNote.id === b.id;  // (a note of it, not saved yet)
export function batchBarHtml(d, line = '') {  // (line: what is the same in every point of the table, … after the Try or Run)
  const all = d.batches || [], b = batchShown(d), typed = noteTyped(b) ? app.batchNote.text : null;
  if (!all.length && app.runBatch == null) return line ? `<div class="batchbar">${line}</div>` : '';
  return `<div class="batchbar"><label class="meta">Show <select id="run-batch" title="The runs of one Try or Run only (each submission is one), or all"><option value="">All runs</option>${all.map(x => `<option value="${x.id}" ${x === b ? 'selected' : ''}>${esc(batchLabel(x))}</option>`).join('')}</select></label>
    ${b ? `<input type="text" id="batch-note" value="${esc(typed ?? b.note ?? '')}" placeholder="a note on this ${b.kind === 'try' ? 'Try' : 'Run'}" aria-label="note on ${batchText(b)}" title="A note, e.g. what it was for: shown in the list (saved as you leave the field or press Enter; Escape: as it was)">
    <label class="meta" title="Its runs count: repeats of their points, in the results. Unticked: none of them but those set to count by themselves (Count of the run; they stay; Run… then runs what is missing)"><input type="checkbox" id="batch-counts" ${b.counts ? 'checked' : ''}> counts</label>${!b.counts && b.counting ? `<span class="meta" id="batch-counting" title="Set to count by themselves (Count of the run): they stay so while it is unticked; ticked, all its runs count">${esc(countingText(b).trim())}</span>` : ''}`
      : app.runBatch != null && planOld() ? `<span class="meta pulse">loading #${app.runBatch}…</span>` : app.runBatch != null ? `<span class="meta">No Try or Run #${app.runBatch} with runs here (deleted?): all runs are shown</span>` : ''}${line}
    ${fetchBtn([...ofBatch(d, b).runs.filter(runIn), ...batchGone(d, b)], app.runChosen.size || app.runOn ? 'Fetch missing files of the chosen' : undefined)}
    ${giveBtn(ofBatch(d, b).runs.filter(r => isShort(r) && runIn(r)), 'here')}
    ${acceptBtns(ofBatch(d, b).runs.filter(runIn), app.runChosen.size || app.runOn ? ' the chosen' : '')}
    ${b ? `<button class="small danger" data-run="delbatch" ${ofBatch(d, b).runs.some(r => runIn(r) && !UNDER_WAY.includes(r.run.state)) || batchGone(d, b).length ? '' : 'disabled'} title="Delete ${app.runChosen.size || app.runOn ? 'the chosen of its runs' : 'its runs, and it with them'}: what each takes is listed (asks first)">Delete…</button>` : ''}</div>`;
}
// of a Try or Run shown, its runs no longer in the study the bar's buttons act on: all, or those chosen (none of a machine chosen)
export const batchGone = (d, b) => b && !app.runOn ? ofBatch(d, b).gone.filter(runIn) : [];
// what the Run dialog says of the machines whose runs (those their rows show) failed or gave no values (the badges there: of each)
export const machinesSaid = d => Object.entries(d.machines || {}).filter(([, m]) => ['failed', 'no values'].includes(m.state))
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
      syncRoute(); renderRun();
    } else if (t.id === 'batch-counts') setBatch(app.runSel, app.runBatch, {counts: t.checked});
  });
}
