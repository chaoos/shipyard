// A study's counts as chips, read the same in the list of studies and its header (no DOM: the node harness tests it)
import {cls, esc, fmtWhen} from '../lib/util.js';
import {countEntries, runStateLabel} from './facts.js';
// a study with all the data it asks for (the server's study_done): marked so in the list and its header
export const DONE_CHIP = '<span class="badge donechip" title="All the data the study asks for: each point of each machine has its repeats (but the warm-up ones) of completed runs that are not outdated">✓ done</span>';
const OUTDATED_TIP = 'points none of whose runs count on a machine, their newest one outdated: completed, but not as it would run now (the study, the build or the job script changed); not in results.csv; in Results, Post-process and Plot when chosen there (Data)';
const MISSING_TIP = 'completed, and they count, but a file the study copies back is not here (the run says which, and why)';
const GONE_TIP = 'runs kept of a point, a machine or a run group the study no longer has (below the table; those that ended and are not to count: there only)';
const chip = ([k, n]) => k === 'outdated' ? `<span class="badge s-stale" title="${esc(OUTDATED_TIP)}">${n} outdated</span>`
  : k === 'files missing' ? `<span class="badge s-stale" title="${esc(MISSING_TIP)}">${n} with files missing</span>`
  : k === 'gone' ? `<span class="badge gone" title="${esc(GONE_TIP)}">${n} no longer in the study</span>`
  : `<span class="badge ${cls(k)}${k === 'new' ? ' hollow' : ''}">${n} ${esc(runStateLabel(k))}</span>`;
// a study's runs by state (the server's counts: the list and the header the same) in one order; small: the list's
export function countChips(counts, {title = '', small = false} = {}) {
  return `<span class="chips counts${small ? ' small' : ''}"${title ? ` title="${esc(title)}"` : ''}>${countEntries(counts).filter(([, n]) => n).map(chip).join('')}</span>`;
}
// A Try or Run in a line: #12 · Try · P=2 · Beverin mi300 · 1 run ✓ · 15 Dec 14:02 · “its note” · does not count
export const batchLabel = b => [`#${b.id}`, b.kind === 'try' ? 'Try' : 'Run', b.what, fmtWhen(b.created), b.note ? `“${b.note}”` : '', b.counts ? '' : 'does not count'].filter(Boolean).join(' · ');
// how the study went on a machine (d.machines: the server's machine_states), by the newest run of each of its points there
const MACHINE_STATE = {ok: ['done', '✓ ok'], outdated: ['outdated', 'outdated'], failed: ['failed', 'failed'], 'no values': ['failed', 'no values'], 'under way': ['running', 'under way'], none: ['new', 'not run']};
export const machineBadge = m => (([c, l]) => `<span class="badge ${cls(c)}${c === 'new' ? ' hollow' : ''}" title="${esc(m.text)}">${esc(l)}</span>`)(MACHINE_STATE[m.state] || ['new', m.state]);
