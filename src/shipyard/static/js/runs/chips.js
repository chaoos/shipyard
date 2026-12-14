// A study's counts as chips, read the same in the list of studies and its header (no DOM: the node harness tests it)
import {cls, esc} from '../lib/util.js';
import {countEntries, runStateLabel} from './facts.js';
// a study with all the data it asks for (the server's study_done): marked so in the list and its header
export const DONE_CHIP = '<span class="badge donechip" title="All the data the study asks for: each point of each machine has its repeats (but the warm-up ones) of completed runs that are not outdated">✓ done</span>';
const OUTDATED_TIP = 'completed, but not as they would run now (the study, the build or the job script changed): not in results.csv; Results, Post-process and Plot: when ticked';
const OUTDATED_TRIAL_TIP = 'completed, but not as they would run now (the study, the build or the job script changed): in the trial\'s results all the same (as tried)';
const GONE_TIP = 'runs kept of a point, a machine or a run group the study no longer has (below the table)';
const chip = trial => ([k, n]) => k === 'outdated' ? `<span class="badge s-stale" title="${esc(trial ? OUTDATED_TRIAL_TIP : OUTDATED_TIP)}">${n} outdated</span>`
  : k === 'gone' ? `<span class="badge gone" title="${esc(GONE_TIP)}">${n} no longer in the study</span>`
  : `<span class="badge ${cls(k)}${k === 'new' ? ' hollow' : ''}">${n} ${esc(runStateLabel(k))}</span>`;
// a study's runs by state (the server's counts: the list and the header the same) in one order; small: the list's;
// kept (the trial now): its kept trials' runs by state, one muted chip '+N kept'; trial: a trial's (its outdated runs
// in its results all the same)
export function countChips(counts, {title = '', small = false, kept = null, trial = false} = {}) {
  const ks = countEntries(kept).filter(([, n]) => n), nk = ks.reduce((a, [, n]) => a + n, 0);
  return `<span class="chips counts${small ? ' small' : ''}"${title ? ` title="${esc(title)}"` : ''}>${countEntries(counts).filter(([, n]) => n).map(chip(trial)).join('')}${nk
    ? `<span class="badge keptchip" title="${esc(`the kept trials' runs: ${ks.map(([k, n]) => `${n} ${runStateLabel(k)}`).join(', ')}`)}">+${nk} kept</span>` : ''}</span>`;
}
