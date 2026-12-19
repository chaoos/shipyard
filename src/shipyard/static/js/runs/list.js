// The Runs tab as a list (runs/matrix.js: as a matrix): a row per point on a machine, grouped by point (its row: its tick, its
// values, how many of each state, ▾/▸ folding it, how many chosen in it then); a cell's columns: its tick, the machine, the
// state, the run, its Try or Run, how many count, when, what it does now (never run: why; to run: ~nh), its values, its
// others (opened below it, a row each, with why each is not shown). The same ticks and bar as the matrix's (runs/chosen.js,
// runs/cmdbar.js); a list or a matrix: in the URL (as=list), the last choice kept in this browser
import {app} from '../app.js';
import {errHtml} from '../form/fields.js';
import {mT, msgT, tT, valueTitle} from '../lib/names.js';
import {ago, cls, esc, fmtH} from '../lib/util.js';
import {syncRoute} from '../nav.js';
import {batchLink} from './batches.js';
import {cellOf, infoHtml, neverBadge, neverBtn, nowHtml, runLink, runTick, runTip, runWhen, valuesHtml, whyOf} from './cell.js';
import {cellItem, isRunChosen} from './chosen.js';
import {MIXED, NEVER, batchOf, batchText, countEntries, mixedSteps, repSay, runStateLabel, shownOf} from './facts.js';
import {machineOf, targetShort} from './glance.js';
import {cellsIn, goneHtml, matrixOf, tickOf} from './matrix.js';
import {warmBadge} from './study.js';
import {renderRun, runBadge} from './view.js';
const AS_KEY = 'shipyard.runsas';
// as what Runs shows its runs: the URL's (as=list), else the last choice in this browser, else the matrix
const asKept = () => { try { return localStorage.getItem(AS_KEY) === 'list' ? 'list' : 'matrix'; } catch { return 'matrix'; } };
export const runsAs = () => app.runAs || asKept();
export function asSegHtml() {
  const as = runsAs(), b = (k, label, tip) => `<button type="button" data-runsas="${k}" class="${as === k ? 'on' : ''}" aria-pressed="${as === k}" title="${tip}">${label}</button>`;
  return `<span class="seg asseg" role="group" aria-label="the runs as">${b('matrix', 'Matrix', 'a row per point, a column per machine')}${b('list', 'List', 'a row per point on a machine, grouped by point')}</span>`;
}
// Shown as the other (kept for this browser): the chosen as they were; the point at the top of the page there again
export function showRunsAs(as) {
  if (as === runsAs()) return;
  const bar = document.querySelector('#run-view .cmdbar.rbar'), below = bar ? bar.getBoundingClientRect().bottom : 0;
  const at = window.scrollY > 0 && [...document.querySelectorAll('#rt input[data-ptsel]')].find(i => i.closest('tr').getBoundingClientRect().bottom > below);
  const slug = at && at.dataset.ptsel, y = at && at.closest('tr').getBoundingClientRect().top;
  app.runAs = as;
  try { localStorage.setItem(AS_KEY, as); } catch { }
  syncRoute(); renderRun();
  const now = slug && document.querySelector(`#rt input[data-ptsel="${CSS.escape(slug)}"]`);
  if (now) window.scrollBy(0, now.closest('tr').getBoundingClientRect().top - y);
}
// What a point's cells on the targets shown show: {state: how many} (partially completed, never run, cannot run: problem, to run: new)
function groupStates(row, targets) {
  const by = {};
  for (const t of targets) {
    const c = row.by[t];
    if (!c) continue;
    const x = c.runs.length ? shownOf(c.runs) : null;
    const s = x ? (mixedSteps(x.run) ? MIXED : x.run.state) : c.never ? NEVER : c.todo.some(o => o.problem) ? 'problem' : 'new';
    by[s] = (by[s] || 0) + 1;
  }
  return by;
}
const chipsOf = by => countEntries(by).map(([s, n]) => s === MIXED ? `<span class="badge s-completed mixed"><i>${n} partially</i> <i>completed</i></span>`
  : `<span class="badge ${cls(s)}${s === 'new' ? ' hollow' : ''}">${n} ${esc(s === 'problem' ? 'cannot run' : runStateLabel(s))}</span>`).join('');
// the cells of the list in its order ([target, point]), those of a folded point (folded: their points) left out
export const listCells = (rows, targets, folded = new Set()) => cellsIn(rows.filter(row => !folded.has(row.slug)), targets);
// the cells from a to b, both in, in the list's order (cells); a or b not there: b alone
export function listRange(cells, a, b) {
  const at = c => cells.findIndex(x => x[0] === c[0] && x[1] === c[1]), i = at(a), j = at(b);
  return i < 0 || j < 0 ? [b] : cells.slice(Math.min(i, j), Math.max(i, j) + 1);
}
// how many of a point's cells and runs there are chosen (its runs: by their own ticks)
const chosenOfRow = (row, ts) => ts.filter(t => row.by[t]).reduce((n, t) => n + (app.runChosen.has(cellItem(t, row.slug)) ? 1 : 0)
  + row.by[t].runs.filter(r => isRunChosen(app.runChosen, r.run.id)).length, 0);
const when = x => { const t = x.finished || x.started || x.submitted || x.queued; return `<td class="meta nw" title="${esc(runWhen(x)[1])}">${t ? ago(t) : ''}</td>`; };
const valuesIn = r => valuesHtml(r) || ((r.run.points || []).some(p => Object.keys(p.metrics || {}).length) ? '<span class="meta" title="the values of its points">in Results</span>' : '');
const runIdOf = r => `${runLink(r)}${repSay(r).startsWith('#') ? '' : ` <span class="meta">#${r.run.id}</span>`}`;  // (r1 #385; one that is no repeat: #437)
const COLS = 10;
export function runsList(study) {
  const s = matrixOf(study), {b, d, targets, rows, names} = s;
  if (b && !d.runs.length) return goneHtml(d);
  const short = targetShort(s.every), mach = (t, sub = false) => `<td class="mach${sub ? ' meta' : ''}" title="${esc(tT(t))}">${esc(mT(machineOf(t)))}${short[t] ? ` ${sub ? esc(short[t]) : `<b>${esc(short[t])}</b>`}` : ''}</td>`;
  // (a point: its values that vary; its builds, how many points a run does, plain)
  const pointOf = (row, i) => `<span class="gv mono">${names.map(n => `${esc(valueTitle(n))} ${esc(s.texts[i][n])}`).join(' · ') || esc(row.slug)}</span>${
    [...s.builds ? [`builds ${esc(s.bTexts[i])}`] : [], ...s.one.length && !s.onePts ? [`${s.pts[i]} × <span class="mono">${esc(s.one.join(', '))}</span>`] : []].map(x => ` <span class="meta">· ${x}</span>`).join('')}`;
  const group = (row, i) => {
    const folded = app.runFolded.has(row.slug), k = folded ? chosenOfRow(row, targets) : 0;
    return `<tr class="grp"><td class="ck">${tickOf(cellsIn([row], targets), `data-ptsel="${esc(row.slug)}" title="Choose this point on every machine shown (or none): the buttons above act on the chosen" aria-label="choose ${esc(row.slug)}"`)}</td>
      <td colspan="${COLS - 1}"><button type="button" class="lfold" data-lfold="${esc(row.slug)}" aria-expanded="${!folded}" title="${esc(`${folded ? 'Show' : 'Hide'} its machines' rows\n${row.slug}`)}">${folded ? '▸' : '▾'} ${pointOf(row, i)}</button><span class="chips">${chipsOf(groupStates(row, targets))}</span>${k ? `<span class="meta"> · ${k} chosen</span>` : ''}</td></tr>`;
  };
  const sub = (t, o, x) => {  // (one of a cell's others)
    const on = isRunChosen(app.runChosen, o.run.id), [w, tip] = whyOf(o, x), now = nowHtml(o);
    return `<tr class="lsub rc${app.runPick === o.run.id ? ' sel' : ''}${on ? ' chosen' : ''}" data-rid="${o.run.id}" title="${esc(runTip(o.run))}">${runTick(o.run, on)}${mach(t, true)}
      <td class="st">${runBadge(o.run.state, o.run)}${warmBadge(o)}${now ? ' ' + now : ''}</td><td class="nw">${runIdOf(o)}</td><td class="nw">${batchLink(d, batchOf(d, o.run))}</td><td></td>${when(o.run)}
      <td class="meta inf" data-why title="${esc(tip)}">not shown: ${esc(w)}</td><td class="val">${valuesIn(o)}</td><td></td></tr>`;
  };
  const cell = (row, t) => {
    const f = cellOf(d, t, row);
    if (!f) return '';
    const {c, x, problem, kind, on} = f, est = f.hours ? `${fmtH(f.hours, '~')} nh${f.todo > 1 ? ` (${f.todo} runs)` : ''}` : '';
    const now = x && nowHtml(x);
    const state = x ? `${runBadge(x.run.state, x.run)}${warmBadge(x)}${now ? ' ' + now : ''}${c.never ? ' ' + neverBadge(c.never) : ''}` : kind === 'N' ? neverBadge(c.never) : runBadge(problem ? 'problem' : 'new');
    const info = x ? infoHtml(x) : kind === 'N' ? `<span class="why">${esc(c.never)}</span>` : problem ? `<span class="bad" title="${esc(msgT(problem))}">${errHtml(problem)}</span>` : est ? `<span title="estimate: time limit × nodes">${esc(est)}</span>` : '';
    const trc = [x ? 'rc' : '', kind === 'N' ? 'nvr' : '', f.sel ? 'sel' : '', on ? 'chosen' : ''].filter(Boolean).join(' ');
    return `<tr${trc ? ` class="${trc}"` : ''} data-ct="${esc(t)}" data-cp="${esc(row.slug)}" aria-selected="${on}" aria-label="${esc(f.say)}"${x ? ` data-rid="${x.run.id}" title="${esc(runTip(x.run))}"` : ''}><td class="ck">${f.tick}</td>${mach(t)}
      <td class="st">${state}</td><td class="nw">${x ? runIdOf(x) : ''}</td><td class="nw">${x ? batchLink(d, batchOf(d, x.run)) : ''}</td><td class="nw">${kind === 'N' ? '' : f.count}</td>${x ? when(x.run) : '<td></td>'}
      <td class="meta inf">${info}</td><td class="val">${x ? valuesIn(x) : ''}</td><td class="oth">${f.more ? f.more.slice(3) : ''}${x || problem || kind === 'N' ? '' : neverBtn(t, row.slug)}</td></tr>${f.open ? c.runs.filter(o => o !== x).map(o => sub(t, o, x)).join('') : ''}`;
  };
  const body = rows.map((row, i) => group(row, i) + (app.runFolded.has(row.slug) ? '' : targets.map(t => cell(row, t)).join(''))).join('');
  const head = `<tr><th class="ck">${tickOf(cellsIn(rows, targets), 'data-ptsel-all title="Choose every cell shown (or none)" aria-label="every cell"')}</th><th>machine</th><th>state</th><th>run</th><th>of</th>
    <th title="runs that count of those the study wants of each point">n/of</th><th>when</th><th>info</th><th>values</th><th>others</th></tr>`;
  return `<div class="mband"><table class="runs runlist" role="grid" aria-multiselectable="true" aria-label="the runs: a row per point on a machine, grouped by point" data-nosort><thead>${head}</thead><tbody>${body}${targets.length ? ''
    : `<tr><td colspan="${COLS}" class="meta">No runs${b ? ` of ${batchText(b)}` : ''} on ${esc(tT(app.runOn))} · <a href="#" data-run="clearon">every machine</a></td></tr>`}</tbody></table></div>${goneHtml(d)}`;
}
