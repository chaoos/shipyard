// The Overview of a study of data points (../../docs/plan/40-data-points.md §5), its parts that differ from a study of runs'
// (runs/overview.js draws the rest): its repeats as a bar by state and what is under way, by machine, its Collects (those since
// you last looked marked) each by its attempts. A count is a link: Data points with those repeats chosen
import {app} from '../app.js';
import {mT} from '../lib/names.js';
import {formatRoute} from '../lib/route.js';
import {cls, esc, fmtWhen, nfmt} from '../lib/util.js';
import {go, view} from '../nav.js';
import {ptChosenSave} from './choose.js';
import {P_STATES, collectCounts, machineOfT, ovKeys} from './facts.js';
import {pointsNow} from './grid.js';
const COLLECTS_SHOWN = 5;
const jobsHref = P => formatRoute({view: 'runs', study: P.name, tab: 'jobs'});
// a count that chooses: its repeats on Data points (state: the repeat's, or of a Collect its attempt's word; m: a machine; c: a Collect)
const pick = (n, word, {m = null, c = null, tip = ''} = {}) => `<a href="#" class="badge ${cls(word)}" data-ovst="${esc(word)}"${m ? ` data-ovm="${esc(m)}"` : ''}${c != null ? ` data-ovc="${c}"` : ''} title="${esc(`${tip}${tip ? '\n' : ''}(a click: Data points, these chosen)`)}">${nfmt(n)} ${esc(word)}</a>`;
// a bar of the counts by state, each part a link choosing them
function barHtml(counts, m = null) {
  const all = P_STATES.reduce((a, k) => a + (counts[k] || 0), 0);
  if (!all) return '';
  return `<div class="ptov-bar" role="img" aria-label="${esc(P_STATES.filter(k => counts[k]).map(k => `${counts[k]} ${k}`).join(', '))}">${P_STATES.filter(k => counts[k]).map(k =>
    `<a href="#" class="${cls(k)}" data-ovst="${esc(k)}"${m ? ` data-ovm="${esc(m)}"` : ''} style="flex:${counts[k]}" title="${esc(`${counts[k]} ${k}${m ? ` on ${mT(m)}` : ''}\n(a click: Data points, these chosen)`)}" aria-hidden="true" tabindex="-1"></a>`).join('')}</div>`;
}
const ovChipsOf = (counts, m = null) => `<span class="chips counts">${P_STATES.filter(k => counts[k]).map(k => pick(counts[k], k, {m})).join('')}</span>`;

// The repeats: the bar, its counts; what is under way where (a link to Jobs); the machines not connected
export function ovRepeatsHtml() {
  const P = pointsNow();
  if (!P) return '<p class="meta pulse" role="status">loading…</p>';
  const n = P.points.reduce((a, p) => a + p.slots.length, 0);
  if (!n) return '<p class="meta">No data points: Settings says what varies and its steps.</p>';
  const going = {};
  for (const p of P.points) for (const x of p.slots) if (x.state === 'queued' || x.state === 'running') { const m = machineOfT(p.target); (going[m] = going[m] || {})[x.state] = (going[m][x.state] || 0) + 1; }
  const under = Object.entries(going).map(([m, o]) => `${['running', 'queued'].filter(k => o[k]).map(k => `${nfmt(o[k])} ${k}`).join(', ')} on ${esc(mT(m))}${P.offline[m] ? ` <span class="meta">(last known: not connected${P.offline[m].since ? ` since ${esc(fmtWhen(P.offline[m].since))}` : ''})</span>` : ''}`);
  return `${barHtml(P.counts)}<p>${ovChipsOf(P.counts)} <span class="meta">of ${nfmt(n)} repeats</span></p>`
    + `<p class="meta">${under.length ? `Under way: ${under.join('; ')} · <a href="${esc(jobsHref(P))}">Jobs →</a>` : 'Nothing under way.'}</p>`;
}
// By machine: a bar and its counts each
export function ovMachinesHtml() {
  const P = pointsNow();
  if (!P) return '<p class="meta pulse">loading…</p>';
  const by = {};
  for (const [t, c] of Object.entries(P.by_target)) { const m = machineOfT(t), o = by[m] = by[m] || {}; for (const [k, n] of Object.entries(c)) o[k] = (o[k] || 0) + n; }
  return `<table class="bym ptbym">${Object.entries(by).map(([m, c]) => `<tr><td>${esc(mT(m))}</td><td>${barHtml(c, m)}${ovChipsOf(c, m)}</td></tr>`).join('')}</table>`;
}
// Collects: the newest few, those since you last looked (seenAt) marked, each by its attempts ("#105 Thu 17:35: 2,790
// collected, 93 failed, 1,302 not run (warm-up failed), 1,116 queued (daint)")
export function ovCollectsHtml(seenAt) {
  const P = pointsNow();
  if (!P) return '';
  const cs = [...P.collects].sort((a, b) => b.id - a.id), fresh = seenAt ? cs.filter(c => c.created > seenAt).length : 0;
  const line = c => {
    const {words, where, why} = collectCounts(P, c.id), isNew = seenAt && c.created > seenAt;
    const said = Object.entries(words).map(([w, k]) => `${pick(k, w, {c: c.id, tip: `${k} attempt${k === 1 ? '' : 's'} of Collect #${c.id} ${w}`})}${why[w] ? ` <span class="meta">— ${esc(why[w])}</span>` : ''}${where[w] ? ` <span class="meta">(${esc(where[w].map(mT).join(', '))})</span>` : ''}`);
    return `<div class="bl${isNew ? ' new' : ''}"${isNew ? ' title="since you last looked"' : ''}><a href="#" data-ovc="${c.id}" title="Data points: the repeats of this Collect chosen"><b>#${c.id}</b></a> <span class="meta">${esc(fmtWhen(c.created))}${c.note ? ` · “${esc(c.note)}”` : ''}${c.counts ? '' : ' · not to count'}</span> ${said.join(' ') || '<span class="meta">no attempts</span>'}</div>`;
  };
  return `<h4>Collects${cs.length ? ` <span class="meta">${cs.length}${fresh ? `, ${fresh} since you last looked` : ''}</span>` : ''}${cs.length > COLLECTS_SHOWN ? `<span class="r"><a href="${esc(jobsHref(P))}" title="Jobs: all of them, by Collect">all →</a></span>` : ''}</h4>`
    + (cs.length ? cs.slice(0, COLLECTS_SHOWN).map(line).join('') : '<p class="meta">None yet: Collect… makes one.</p>');
}
// what the study is, in a line: its data points, repeats, steps, targets
export function ovPointsText(h) {
  const P = pointsNow(), pts = P ? P.points.length : null, steps = (P && P.steps) || [];  // (a data point: of a target, as Data points counts them)
  return `${pts == null ? '' : `${nfmt(pts)} data point${pts === 1 ? '' : 's'} × `}${h.repeats} repeat${h.repeats === 1 ? '' : 's'}${h.warmup ? ` (${h.warmup} warm-up${h.warmup > 1 ? 's' : ''})` : ''}${steps.length ? ` · ${steps.length} step${steps.length === 1 ? '' : 's'}: ${esc(steps.join(', '))}` : ''}`;
}

// a count clicked: Data points with its repeats chosen (in place of what was chosen)
export function wirePointsOverview() {
  document.querySelector('#run-view').addEventListener('click', ev => {
    const a = view === 'run' && app.runTab === 'overview' && ev.target.closest('#ov [data-ovst], #ov [data-ovc]'), P = a && pointsNow();
    if (!P) return;
    ev.preventDefault();
    const keys = ovKeys(P, {state: a.dataset.ovst || null, machine: a.dataset.ovm || null, collect: a.dataset.ovc ? +a.dataset.ovc : null});
    app.ptChosen = new Set(keys); ptChosenSave();
    go({view: 'runs', study: app.runSel, tab: 'points'});  // (a new entry of the history: Back to the Overview)
  });
}
