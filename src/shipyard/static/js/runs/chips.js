// A study's counts as chips, read the same in the list of studies and its header (no DOM: the node harness tests it)
import {buildMsgT, msgT, reasonText, tT} from '../lib/names.js';
import {cls, esc, fmtWhen} from '../lib/util.js';
import {NEVER, RUN_FAILED, countEntries, runStateLabel} from './facts.js';
// a study with all the data it asks for (the server's study_done): marked so in the list and its header
const DONE_TITLE = 'All the data the study asks for: each point of each machine has its repeats (but the warm-up ones) of completed runs that are not outdated';
export const DONE_CHIP = `<span class="badge donechip" title="${DONE_TITLE}">✓ done</span>`;
export const DONE_MARK = `<span class="donemark" title="${DONE_TITLE}">✓</span>`;  // (the list's, after its title)
const OUTDATED_TIP = 'points none of whose runs count on a machine, their newest one outdated: completed, but not as it would run now (the study, the build or the job script changed); not in results.csv; in Results, Post-process and Plot when chosen there (Data)';
const MISSING_TIP = 'completed, and they count, but a file the study copies back is not here (the run says which, and why)';
const GONE_TIP = 'runs kept of a point, a machine or a run group the study no longer has (below the table; those that ended and are not to count: there only)';
const QUIET_TIP = 'failed runs; each point has its data anyway (Delete… clears them)';
const NEVER_TIP = 'points a machine will not take, by a rule of the study (Settings → What runs where: Never run): Try and Run leave them out; their runs there are stay';
// (small: the list's, narrow: words (n of them) shorter there, the full ones in the title)
const inWords = (cl, n, words, short, tip, small) => `<span class="badge ${cl}" title="${esc(small ? `${n} ${words}: ${tip}` : tip)}">${n} ${small ? short : words}</span>`;
const chip = (done, small) => ([k, n]) => k === 'outdated' ? `<span class="badge s-stale" title="${esc(OUTDATED_TIP)}">${n} outdated</span>`
  : k === 'files missing' ? inWords('s-stale', n, 'with files missing', 'files missing', MISSING_TIP, small)
  : k === 'gone' ? inWords('gone', n, 'no longer in the study', 'not in the study', GONE_TIP, small)
  : k === NEVER ? inWords(cls(k), n, NEVER, NEVER, NEVER_TIP, small)
  : done && RUN_FAILED.includes(k) ? `<span class="badge quiet" title="${esc(QUIET_TIP)}">${n} ${esc(runStateLabel(k))}</span>`
  : `<span class="badge ${cls(k)}${k === 'new' ? ' hollow' : ''}">${n} ${esc(runStateLabel(k))}</span>`;
// a study's runs by state (the server's counts: the list and the header the same) in one order; small: the list's;
// done: a study with all its data, its failed runs muted; old: as last known, being worked out anew: faint; href: each a
// link there (the head's: to Runs)
export function countChips(counts, {title = '', small = false, done = false, old = false, href = ''} = {}) {
  const one = chip(done, small), link = x => x.replace(/^<span class="badge([^"]*)"(?: title="([^"]*)")?>([\s\S]*)<\/span>$/,
    (_, c, t, inner) => `<a href="${esc(href)}" class="badge${c}" title="${t ? t + '&#10;' : ''}(a click: Runs)">${inner}</a>`);
  return `<span class="chips counts${small ? ' small' : ''}${old ? ' old' : ''}"${title ? ` title="${esc(title)}"` : ''}>${countEntries(counts).filter(([, n]) => n).map(e => href ? link(one(e)) : one(e)).join('')}</span>`;
}
// What the builds are, in Build's place when none is to build: so many of the study's under way; those of all (the runs',
// also of runs that cannot run for it) with an error of their configuration; rel (those Build is for) built
export function buildMark(rel, all, building, chosen) {
  const bad = all.filter(b => b.state === 'error' || b.error);
  return building ? `<span class="badge s-running" title="Builds are under way (tab Builds)">building ${building}</span>`
    : bad.length ? `<span class="badge s-failed" title="${esc(bad.map(b => `${tT(b.target)}: ${(b.error && buildMsgT(b.error)) || (b.reasons || []).map(reasonText).join(', ') || 'config error'}`).join('\n'))}">${bad.length} with a config error</span>`
    : rel.length ? `<span class="badge s-up-to-date" title="${chosen ? 'The chosen builds are built' : 'Everything the runs need is built'}">✓ built</span>` : '';
}
// of a Try or Run that does not count, its runs set to count by themselves (Count): ' (1 of its runs counts)'
export const countingText = b => b.counting ? ` (${b.counting} of its runs count${b.counting === 1 ? 's' : ''})` : '';
// A Try or Run in a line: #12 · Try · P=2 · Beverin mi300 · 1 run ✓ · 15 Dec 14:02 · “its note” · does not count
export const batchLabel = b => [`#${b.id}`, b.kind === 'try' ? 'Try' : 'Run', b.what, fmtWhen(b.created), b.note ? `“${b.note}”` : '', b.counts ? '' : 'does not count' + countingText(b)].filter(Boolean).join(' · ');
// how the study went on a machine (d.machines: the server's machine_states), by the run each of its points there shows (that counts, else the newest)
const MACHINE_STATE = {ok: ['done', '✓ ok'], outdated: ['outdated', 'outdated'], failed: ['failed', 'failed'], 'no values': ['failed', 'no values'], 'under way': ['running', 'under way'], none: ['new', 'not run']};
export const machineText = m => buildMsgT(msgT(m.text));  // (what is said of it, by titles)
export const machineBadge = m => (([c, l]) => `<span class="badge ${cls(c)}${c === 'new' ? ' hollow' : ''}" title="${esc(machineText(m))}">${esc(l)}</span>`)(MACHINE_STATE[m.state] || ['new', m.state]);
