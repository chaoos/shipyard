// A study's Tries and Runs on its page: the bar above the runs' table (one shown, its note, whether it counts; its commands:
// runs/cmdbar.js); what the Run dialog says of how each machine went
import {app} from '../app.js';
import {formatRoute} from '../lib/route.js';
import {toastError} from '../lib/toast.js';
import {api, esc} from '../lib/util.js';
import {batchLabel} from './chips.js';
import {batchOf, batchText} from './facts.js';
import {loadRun, resultsAnew} from './study.js';
import {renderRun} from './view.js';
// the batch chosen (?batch=): null: every run (also: not there any more)
export const batchShown = d => app.runBatch == null ? null : batchOf(d, {batch: app.runBatch}) || null;
// a link to a batch's runs: its short name, the whole in its title
export const batchLink = (d, b) => b ? `<a href="${esc(formatRoute({view: 'runs', study: d.name, tab: 'runs', batch: b.id}))}" title="${esc(batchLabel(b) + '\nits runs only')}">${batchText(b)}</a>` : '';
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
