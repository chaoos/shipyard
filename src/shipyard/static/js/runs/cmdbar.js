// The bar of commands above Runs' matrix: what is chosen, then always the same buttons in the same places, each with how many
// of the chosen it acts on (runs/bulk.js), off at none with why, what it leaves out said before it acts (in its title, in
// what it asks first). Nothing chosen: what the study's commands did (Run…, Try…, Cancel all under way, Delete… with nothing
// ticked, Build; of a Try or Run shown, or a machine, Fetch…, Accept… and Give a value… of its runs, Delete… its runs ticked)
import {app} from '../app.js';
import {tT} from '../lib/names.js';
import {formatRoute} from '../lib/route.js';
import {toast, toastError} from '../lib/toast.js';
import {api, esc, fmtH} from '../lib/util.js';
import {openDialog} from '../lib/widgets.js';
import {canAccept} from './accept.js';
import {lacksOf} from './assume.js';
import {batchGone, batchShown} from './batches.js';
import {againKind, bulkOf, leftText, noneText} from './bulk.js';
import {chosenSum, resolveChosen} from './chosen.js';
import {deletable, deleteRuns, keptNow} from './delete.js';
import {MIXED, acceptedOf, asideOf, batchText, buildsOf, countsOf, fetching, isShort, mixedSteps, ofBatch, repSay, runStateLabel, runsN, toRun} from './facts.js';
import {askNever, askNevers} from './never.js';
import {openRuns, whereShort} from './runtabs.js';
import {UNDER_WAY, loadRun, needsBuild, resultsAnew, runBusy, runIn, studyTitle} from './study.js';
import {verifyGate} from './verify.js';
const OFF = 'Choose runs or cells first';
export const TRY_TIP = 'One run of each of the points on the machines you choose, to check that the study runs and its values come back (asked each time)';
// Run…'s title: what it does (nNew: how many the points are short of; toBuild: builds it starts first)
export const runTitle = (d, nNew, toBuild) => `Choose what runs${nNew ? ` (${nNew} the points are short of)` : ''}: the points and machines, each with how many runs it has, and how many go in: up to the study's ${d.repeats - (d.warmup || 0)} run${d.repeats - (d.warmup || 0) > 1 ? 's' : ''} of each (runs that count: under way, or completed and not outdated; failed ones and warm-up ones not), or more of each, warm-up runs first. The runs there are stay: a new one is the next repeat of its point` + (toBuild ? ' (what they need is built first: Build, in the tab Builds, only builds)' : '');
// The chosen as they are now (of a machine chosen, those there): the items, how many, what they are, those that show newer runs
export function barChosen(d) {
  if (!app.runChosen.size) return {items: [], n: 0, by: [], newer: []};
  const {items, newer} = resolveChosen(app.runChosen, d, ofBatch(d, batchShown(d)));
  return {...chosenSum(items), items: items.filter(it => !app.runOn || it.t === app.runOn), newer};
}
const s = k => k === 1 ? '' : 's';
// a button of the bar (attrs: data-cmd, the command it is, always; what it acts on): its label, how many it acts on (none: no number), what it does or why it is off
const cbtn = (attrs, label, k, title, dis = false, busy = '') => `<button type="button" class="small${runBusy.has(busy) ? ' busy' : ''}" ${attrs} ${dis || runBusy.has(busy) ? 'disabled' : ''} title="${esc(title)}">${label}${k ? `<span class="n">${k}</span>` : ''}</button>`;
const leftAttr = left => left ? ` data-left="${esc(left)}"` : '';
// Of the chosen: each command's button (busy: its data-run, while it acts; does: what it does, of how many it acts on)
function chosenBtns(d, ch, B) {
  const N = B.n, of = B.of, ids = cmd => of[cmd].ids.join(',');
  const title = (cmd, does) => { const o = of[cmd], l = leftText(o, N); return o.n ? `${does(o.n)}${l ? `; left out: ${l}` : ''}` : noneText(cmd, o, N); };
  const one = (cmd, attrs, label, does, busy = '') => cbtn(`data-cmd="${cmd}" ${attrs}` + leftAttr(leftText(of[cmd], N)), label, of[cmd].n, title(cmd, does), !of[cmd].n, busy);
  const rules = of.rules.n, k = of.delete.n;
  return {
    bar: [one('run', 'data-run="run"', 'Run…', n => `Run the ${n} chosen cell${s(n)} to run: the Run dialog, exactly ${n > 1 ? 'those' : 'that one'} ticked`, 'run'),
      one('try', 'data-run="try"', 'Try…', n => `One run of each of the ${n} chosen cell${s(n)} (a point on a machine): the Try dialog, exactly ${n > 1 ? 'those' : 'that one'}`, 'try'),
      one('again', 'data-run="again"', `${againKind(d, of.again.its)} again`, n => `One new run of each of the ${n}, with the study as it is now (${n > 1 ? 'they stay as they ran; asks first' : 'it stays as it ran'})`, 'again'),
      one('cancel', 'data-run="cancel"', 'Cancel', n => `Cancel the ${n} under way (scancel; the shell launcher: skips them): asks first`, 'cancel'),
      one('count', 'data-run="count"', 'Count', n => `Count the ${n} again: repeats of their points when current, in the results${n > 1 ? ' (asks first)' : ''}`, 'count'),
      one('nocount', 'data-run="nocount"', 'Don\'t count', n => `The ${n} stay, but are no repeats of their points and not in the results: Run… then runs what is missing${n > 1 ? ' (asks first)' : ''}`, 'nocount'),
      one('accept', `data-accept="${ids('accept')}"`, 'Accept…', n => `What changed since the ${n} ran, and to accept what does not matter (a comment, an echo): they count then as the study is now`),
      one('fetch', `data-fetch="${ids('fetch')}"`, 'Fetch…', n => `Of the ${n} with files missing: copy them from the machines, and take the values anew (looked at first)`),
      one('never', 'data-run="never"', 'Never run…', n => n > 1 ? `Rules of the study that catch these ${n} points on their machines, one per machine, drafted first to change or widen there (e.g. nodes >= 32): Try and Run leave them out, their runs stay`
        : 'A rule of the study that catches this point on its machine, shown first, to widen there (e.g. nodes >= 32): Try and Run leave it out'),
      `<button type="button" class="small danger" data-run="delruns" data-cmd="delete"${leftAttr(leftText(of.delete, N))} ${k && !runBusy.has('delruns') ? '' : 'disabled'} title="${esc(title('delete', n => `Delete runs (${N} chosen): the Delete dialog, their ${runsN(n)} ticked; asks first`))}">Delete…${k ? `<span class="n">${k}</span>` : ''}</button>`],
    more: [one('give', `data-assume="ids:${ids('give')}"`, 'Give a value…', n => `What the ${n} had of a value the study varies since: they are then runs of its points with it`),
      buildBtn(d, ch),
      one('open', 'data-run="opentabs"', 'Open in tabs', n => `A tab of its own for each of the ${n}, after those open (Runs stays)`),
      one('unaccept', `data-accept="${ids('unaccept')}" data-undo`, 'Undo accepted…', n => `What was accepted of the ${n} as current, and Undo: outdated again`),
      rules ? `<a class="small" data-cmd="rules" href="${esc(formatRoute({view: 'runs', study: d.name, tab: 'settings'}))}" title="${esc(`The rules that keep ${rules > 1 ? `these ${rules} points off their machines` : 'this point off its machine'}: Settings → What runs where`)}">Rules…<span class="n">${rules}</span></a>` : cbtn('data-cmd="rules"', 'Rules…', 0, noneText('rules', of.rules, N), true),
      cbtn(`data-cmd="copy" data-copy="${of.open.ids.join(' ')}"`, 'Copy run ids', of.open.n, title('open', n => `Copy the ids of the ${runsN(n)} (${of.open.ids.join(' ')}) to the clipboard`), !of.open.n)],
  };
}
// Build what they need (the chosen, else the runs of the machine chosen, else all): what is not up to date
function buildBtn(d, ch) {
  const k = buildsOf(d, r => !r.problem && runIn(r)).filter(needsBuild).length;
  return cbtn('data-cmd="build" data-run="build"', 'Build what they need', k, k ? `Build the ${k} build${s(k)} ${ch.n ? 'the chosen' : 'the runs'} need (not up to date), without running them` : `What ${ch.n ? 'the chosen' : 'the runs'} need is up to date`, !k, 'build');
}
// Nothing chosen: the study's (of the machine chosen: its; of a Try or Run shown, its runs: Fetch…, Accept…, Give a value…, Delete…)
function studyBtns(d, ch) {
  const b = batchShown(d), on = app.runOn ? ` (on ${tT(app.runOn)})` : '', scope = b || app.runOn ? [...ofBatch(d, b).runs.filter(runIn), ...batchGone(d, b)] : null;
  const nNew = d.runs.filter(r => toRun(r) && runIn(r)).length, busy = [...d.runs, ...(d.gone || [])].filter(r => r.run && UNDER_WAY.includes(r.run.state) && runIn(r)).length;
  const whose = b ? `of ${batchText(b)}` : `on ${tT(app.runOn)}`, none = what => scope ? `None of the runs ${whose} ${what}` : OFF;
  const ofScope = (cmd, f, attr, label, does, what) => { const ids = (scope || []).filter(r => r.run && f(r)).map(r => r.run.id); return cbtn(`data-cmd="${cmd}" ${ids.length ? attr(ids) : ''}`, label, ids.length, ids.length ? does(ids.length) : none(what), !ids.length); };
  const dels = b ? scope.filter(r => r.run && !keptNow(r.run)) : null;
  return {
    bar: [cbtn('data-cmd="run" data-run="run"', 'Run…', nNew, runTitle(d, nNew, buildsOf(d, r => !r.problem && runIn(r)).filter(needsBuild).length), !d.runs.length, 'run'),
      cbtn('data-cmd="try" data-run="try"', 'Try…', 0, TRY_TIP, !(d.points || []).length, 'try'),
      cbtn('data-cmd="again" data-run="again"', `${againKind(d, [])} again`, 0, OFF, true), cbtn('data-cmd="cancel" data-run="cancel"', 'Cancel', busy, busy ? `Cancel the runs under way${on} (scancel; the shell launcher: skips them)` : `Nothing is under way${on}`, !busy, 'cancel'),
      cbtn('data-cmd="count" data-run="count"', 'Count', 0, OFF, true), cbtn('data-cmd="nocount" data-run="nocount"', 'Don\'t count', 0, OFF, true),
      ofScope('accept', r => b || !r.gone ? canAccept(r) : false, ids => `data-accept="${ids}"`, 'Accept…', k => `What changed since the ${runsN(k)} ${whose} that are outdated ran, and to accept what does not matter (a comment, an echo)`, 'is outdated'),
      ofScope('fetch', r => r.run.fetchable && !fetching(r.run), ids => `data-fetch="${ids}"`, 'Fetch…', k => `Of the ${runsN(k)} ${whose} with files missing: copy them from the machines (looked at first)`, 'misses files'),
      cbtn('data-cmd="never" data-run="never"', 'Never run…', 0, OFF, true),
      `<button type="button" class="small danger" data-run="delruns" data-cmd="delete" ${(dels ? dels.length : deletable(d).some(r => !keptNow(r.run))) && !runBusy.has('delruns') ? '' : 'disabled'} title="${esc(b ? `Delete runs of ${batchText(b)}${on}: what each takes is listed, its runs ticked (asks first)` : `Delete runs${on || ' of the study'}: choose them (the outdated ones, those that failed, older than some days …), with what each takes here and on the machine (asks first)`)}">Delete…${dels && dels.length ? `<span class="n">${dels.length}</span>` : ''}</button>`],
    more: [ofScope('give', r => !r.gone && isShort(r) && Object.keys(lacksOf(r)).length, () => 'data-assume="here"', 'Give a value…', k => `What the ${runsN(k)} ${whose} had of a value the study varies since: they are then runs of its points with it`, 'lacks a value'),
      buildBtn(d, ch), cbtn('data-cmd="open"', 'Open in tabs', 0, OFF, true),
      ofScope('unaccept', r => !r.gone && !!acceptedOf(r), ids => `data-accept="${ids}" data-undo`, 'Undo accepted…', k => `What was accepted of the ${runsN(k)} ${whose} as current, and Undo`, 'is accepted as current'),
      cbtn('data-cmd="rules"', 'Rules…', 0, OFF, true), cbtn('data-cmd="copy"', 'Copy run ids', 0, OFF, true)],
  };
}
// The bar: what is chosen (their kinds, the cells that show newer runs since), the buttons, ⋯ the rest
export function runsBarHtml(d) {
  const ch = barChosen(d), k = ch.newer.length, b = app.runChosen.size ? bulkOf(ch.items) : null, {bar, more} = b ? chosenBtns(d, ch, b) : studyBtns(d, ch);
  const newer = k ? ` · <span class="newer" title="chosen with the run each showed then: the commands act on that one">${k} chosen cell${s(k)} now show${k > 1 ? '' : 's'} ${k > 1 ? 'newer runs' : 'a newer run'}</span> · <a href="#" data-run="choosenewer" title="choose ${k > 1 ? 'them' : 'it'} with the run${s(k)} shown now">choose ${k > 1 ? 'those' : 'that'}</a>` : '';
  const said = app.runChosen.size ? `<b>${ch.n} chosen</b>${ch.by.length ? `: ${ch.by.map(([w, n]) => `${n} ${esc(w)}`).join(' · ')}` : ''}${app.runOn ? ` (on ${esc(tT(app.runOn))} only)` : ''} · <a href="#" data-run="clearsel">clear</a>${newer}`
    : app.runOn ? `<b>${esc(tT(app.runOn))}</b> only: the buttons act on its runs · <a href="#" data-run="clearon">every machine</a>`
    : '<span class="meta" title="The buttons act on the whole study meanwhile: Run… and Try… ask which, Cancel what is under way, Delete… which to delete">Nothing chosen: tick cells or runs</span>';
  const moreTip = more.map(h => h.replace(/<span class="n">.*?<\/span>/, '').replace(/<[^>]*>/g, '')).join(' · ');
  return `<div class="cmdbar rbar${app.runChosen.size || app.runOn ? ' on' : ''}" role="toolbar" aria-label="${app.runChosen.size ? 'the commands for the chosen' : 'the commands'}"><span class="said">${said}</span><span class="cmds">
      ${bar.join('\n      ')}
      <details class="cmore" id="cmore"><summary class="small" title="${esc(moreTip)}" aria-label="more commands">⋯</summary><div class="cmenu" role="group" aria-label="more commands">${more.join('')}</div></details></span></div>`;
}
// --- what each does, asked first where it says so --------------------------------------------------------------------------
// Of the chosen, the cells Try… (cmd try) or Run… (run) does, ticked in its dialog: {cells: [[target, point]], points, on (theirs)};
// nothing chosen: null (the study's: the dialog as it was)
export function cellsPre(d, cmd) {
  if (!app.runChosen.size) return null;
  const cells = bulkOf(barChosen(d).items).of[cmd].cells;
  return {cells, points: [...new Set(cells.map(c => c[1]))], on: [...new Set(cells.map(c => c[0]))]};
}
// of runs (plan entries), by machine: each with how many of each state, the first of them named
function byMachine(d, rs) {
  const by = new Map(), word = x => mixedSteps(x) ? MIXED : runStateLabel(x.state);
  for (const r of rs) { if (!by.has(r.target)) by.set(r.target, []); by.get(r.target).push(r); }
  return `<ul class="blist">${[...by].map(([t, xs]) => { const st = {}; for (const r of xs) st[word(r.run)] = (st[word(r.run)] || 0) + 1;
    return `<li><b title="${esc(tT(t))}">${esc(whereShort(d, t))}</b>: ${Object.entries(st).map(([w, n]) => `${n} ${esc(w)}`).join(', ')} <span class="meta">${xs.slice(0, 6).map(r => `<span class="mono">${esc(r.slug)}</span> ${esc(repSay(r))}`).join(' · ')}${xs.length > 6 ? ' …' : ''}</span></li>`; }).join('')}</ul>`;
}
// What a command does, asked before it does it: true (with its extra box ticked or not: {extra}), or null
function askBulk({title, says, list = '', extra = '', note = '', left = '', go, danger = false, no = 'Cancel'}) {
  return new Promise(res => {
    const dl = openDialog(`<form method="dialog"><h4>${esc(title)}</h4><p class="meta">${says}</p>${list}${note ? `<p class="meta">${note}</p>` : ''}
      ${extra ? `<label class="askopt"><input type="checkbox" data-bextra><span>${extra}</span></label>` : ''}${left ? `<p class="meta bleft"><b>Left out:</b> ${esc(left)}</p>` : ''}
      <div class="row" style="justify-content:flex-end;margin-top:12px"><button value="no">${esc(no)}</button><button value="ok" class="primary${danger ? ' danger' : ''}" data-bgo>${esc(go)}</button></div></form>`, {cls: 'ask wide'});
    dl.addEventListener('close', () => res(dl.returnValue === 'ok' ? {extra: !!(dl.querySelector('[data-bextra]') || {}).checked} : null));
  });
}
const study = () => encodeURIComponent(app.runSel);
// A command of the bar (act: its data-run, one of BAR_ACTS) for the chosen, else the study's (Cancel, Delete…); what it asks
// first opened at once (the click's left out said there: wireCmdBar)
export const BAR_ACTS = ['again', 'cancel', 'count', 'nocount', 'never', 'delruns', 'opentabs'];
export async function bulkRun(act) {
  const d = app.runData, ch = barChosen(d), cmd = {delruns: 'delete', opentabs: 'open'}[act] || act;
  if (!app.runChosen.size) {  // (nothing chosen: what the study's did)
    if (act === 'cancel') {
      const on = app.runOn ? [app.runOn] : null;
      if (!confirm(`Cancel the runs under way${on ? ` on ${tT(app.runOn)}` : ''} of ${studyTitle()}?`)) return;
      await busyDo(act, async () => toast(`${runsN((await api(`/api/study/${study()}/cancel`, {points: [], on})).cancelled)} cancelled`));
    } else if (act === 'delruns') {
      const b = batchShown(d), of = ofBatch(d, b);
      await (b ? deleteRuns(act, [...of.runs.filter(runIn), ...batchGone(d, b)], {b}, runBusy) : deleteRuns(act, deletable(d), {}, runBusy));
    }
    return;
  }
  const B = bulkOf(ch.items), o = B.of[cmd], N = B.n, left = leftText(o, N), rs = o.its.map(it => it.r);
  if (!o.n) return;
  if (act === 'cancel') {
    const ids = new Set(o.ids), all = [...d.runs, ...(d.gone || [])].filter(r => r.run && UNDER_WAY.includes(r.run.state) && !ids.has(r.run.id));
    const behind = all.filter(r => ch.items.some(it => it.c && it.t === r.target && it.p === (r.point ?? r.slug)));  // (under way behind the chosen cells' others)
    const arrays = new Set(rs.map(r => r.run.array).filter(a => a != null)), sib = all.filter(r => arrays.has(r.run.array) && !behind.includes(r)).length;
    const a = await askBulk({title: `Cancel ${runsN(o.n)} of ${studyTitle()}`, says: `Each stops: a pending one leaves the queue, a running one is ended (scancel; the shell launcher skips those not started yet). What ${o.n > 1 ? 'they' : 'it'} wrote so far stays.`,
      list: byMachine(d, rs), extra: behind.length ? `also the ${runsN(behind.length)} under way behind the others of the chosen cells ${byMachine(d, behind)}` : '',
      note: sib ? `${runsN(sib)} more of the same job array${arrays.size > 1 ? 's' : ''} ${sib > 1 ? 'are' : 'is'} under way: where the shell launcher runs an array, cancelling its running run stops ${sib > 1 ? 'them' : 'it'} too.` : '',
      left, go: `Cancel ${o.n}`, danger: true, no: o.n > 1 ? 'Keep them' : 'Keep it'});
    if (!a) return;
    const want = [...o.ids, ...(a.extra ? behind.map(r => r.run.id) : [])];
    await busyDo(act, async () => { const n = (await api(`/api/study/${study()}/cancel`, {ids: want})).cancelled; toast(!n ? `None cancelled: ${want.length > 1 ? 'they' : 'it'} had ended meanwhile` : `${runsN(n)} cancelled${n < want.length ? `; ${want.length - n} had ended meanwhile` : ''}`); });
  } else if (act === 'again') {
    const kind = againKind(d, o.its), nh = o.its.reduce((x, it) => x + ((d.per_run || {})[it.t + ' ' + it.p] || 0), 0);
    if (o.n > 1 && !await askBulk({title: `${kind} again: ${runsN(o.n)} of ${studyTitle()}`, says: `One new run of each, in one ${kind} of its own, with the study as it is now${nh ? `: ${fmtH(nh, 'about ')} node-hours (time limits)` : ''}. These stay as they ran.`, list: byMachine(d, rs), left, go: `${kind} again ${o.n}`})) return;
    if (!await verifyGate([...new Set(o.its.map(it => it.t))])) return;
    await busyDo(act, async () => {
      const r = await api(`/api/study/${study()}/submit`, {mode: 'again', runs: o.ids});
      toast(`${kind} #${r.batch}: ${runsN(r.runs)}${r.skipped ? `, ${r.skipped} skipped (problems)` : ''}${r.never ? `, ${r.never} never run (left out)` : ''}`);
    });
  } else if (act === 'count' || act === 'nocount') {
    const off = act === 'nocount', aside = rs.filter(r => asideOf(r)).length, short = off ? shortAfter(d, o.its) : 0;
    if (o.n > 1 && !await askBulk({title: `${off ? 'Don\'t count' : 'Count'} ${runsN(o.n)} of ${studyTitle()}`,
      says: off ? 'They stay, but are no repeats of their points and not in the results.' : 'They count again: repeats of their points when current, in the results.', list: byMachine(d, rs),
      note: off ? (short ? `${short} point${s(short)} on ${short > 1 ? 'their machines then fall' : 'its machine then falls'} short of the study's repeats: Run… runs ${short > 1 ? 'them' : 'it'}.` : '') : aside ? `Only these: their Try${aside > 1 ? 's stay' : ' stays'} not to count.` : '',
      left, go: `${off ? 'Don\'t count' : 'Count'} ${o.n}`})) return;
    await busyDo(act, async () => {
      const n = (await api(`/api/study/${study()}/dont_count`, {runs: o.ids.map(id => [id, null]), off})).changed;
      toast(`${runsN(n)} ${off ? 'not to count any more' : 'to count'}${n < o.n ? `; ${o.n - n} ${off ? 'did not count' : 'counted'} already` : ''}`); resultsAnew();
    });
  } else if (act === 'never') {  // (one: its rule, as from its run; many: a rule per machine, saved together)
    const it = o.its[0], busy = o.its.filter(x => x.r && UNDER_WAY.includes(x.r.run.state)).length;
    if (o.n === 1 ? await askNever(d, it.r ? {run: it.r.run.id} : {target: it.t, point: it.p}) : await askNevers(d, o.cells, o.its.filter(x => x.r).map(x => x.r.run.id), {busy, left})) await loadRun(true);
  } else if (act === 'opentabs') {
    if (o.n > 10 && !confirm(`Open ${o.n} tabs?`)) return;
    const k = openRuns(o.ids);
    toast(k ? `${k} tab${s(k)} opened${k < o.n ? ` (${o.n - k} open already)` : ''}` : 'Open already');
  } else if (act === 'delruns') await deleteRuns(act, deletable(d), {chosen: {ids: o.ids, n: N}}, runBusy);
}
// how many points on their machines fall short of the study's repeats once these (items) do not count
function shortAfter(d, its) {
  const by = new Map();
  for (const it of its) if (it.r.run.counts && !it.r.warm) { const k = `${it.t} ${it.p}`; by.set(k, [it.r, (by.get(k) || [null, 0])[1] + 1]); }
  return [...by.values()].filter(([r, k]) => { const c = countsOf(r, d); return c.n - k < c.of; }).length;
}
async function busyDo(act, f) {
  runBusy.add(act);
  try { await f(); } catch (e) { toastError(e); } finally { runBusy.delete(act); await loadRun(true); }
}
// The bar's ⋯ closed by a click outside it, on one of its commands, or Escape; what a command leaves out said in the dialog it
// opens (Run…, Try…, Accept…, Fetch…, Give a value…, Delete…: theirs, opened at once by the click)
export function wireCmdBar() {
  document.addEventListener('click', ev => {
    const m = document.getElementById('cmore');
    if (m && m.open && (!m.contains(ev.target) || ev.target.closest('.cmenu :is(button, a)'))) m.open = false;
    const b = ev.target.closest('#run-view .cmdbar [data-left]');
    if (!b) return;
    const dl = [...document.querySelectorAll('dialog[open]')].pop(), f = dl && (dl.querySelector('form') || dl);
    if (!f || f.querySelector('.bleft')) return;
    const p = document.createElement('p');
    p.className = 'meta bleft'; p.innerHTML = `<b>Left out:</b> ${esc(b.dataset.left)}`;
    f.insertBefore(p, dl.querySelector('form') ? f.lastElementChild : f.querySelector('.oldbody'));
  });
  document.addEventListener('keydown', ev => {
    const m = document.getElementById('cmore');
    if (ev.key !== 'Escape' || !m || !m.open || !m.contains(document.activeElement)) return;
    ev.stopPropagation(); m.open = false; m.querySelector('summary').focus();
  }, true);
}
