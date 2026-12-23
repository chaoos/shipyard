// The command bar of the grid of data points (docs/plan/40-data-points.md §4): what is chosen, and what each command does of
// it (how many, what it leaves out and why): Run…, N more…, Count, Don't count, Accept as current…, Fetch, Cancel, Clean up… (points/clean.js), Delete…,
// Never run…; Run… also in the head (of the chosen, else of all to run), with its plan before it submits (and the shared data
// still on its machines: points/shared.js); of the states ticked
// (to do, failed, not run, outdated; of the chosen also collected, files missing: again)
import {app} from '../app.js';
import {footBarHtml} from '../lib/footbar.js';
import {isPhone} from '../lib/phone.js';
import {toast, toastError} from '../lib/toast.js';
import {hmHtml, hmPlaceholder, hmSet} from '../lib/hm.js';
import {api, esc, ico} from '../lib/util.js';
import {openDialog} from '../lib/widgets.js';
import {fetchDialog} from '../runs/fetch.js';
import {verifyGate} from '../runs/verify.js';
import {renderRun} from '../runs/view.js';
import {ptAccept} from './accept.js';
import {chosenOf, ptChosenSave} from './choose.js';
import {AGAIN, TO_COLLECT, askKeys, cmdCounts, pBadge, slotName} from './facts.js';
import {loadPoints, pointsNow} from './grid.js';
import {ptTabKey, showPoint} from './ptab.js';
import {planHtml, studyLimits, timeLimitHint} from './plan.js';
import {RS_BOX, rsLook} from './shared.js';
import {cleanAsk} from './clean.js';
// the commands: [act, label ({n}: how many), what it does]
const labelOf = (label, n) => label.replace(/ ?\{n\}/, n ? ` ${n}` : '');
const CMDS = [
  ['collect', 'Run {n}…', 'Run the repeats chosen that are to do, failed, not run or outdated (collected ones too, if ticked: a new attempt replacing the one that counts once it succeeds): the plan first, then its jobs go in'],
  ['more', 'More of {n}…', 'More repeats of each data point chosen (slots added), run at once'],
  ['count', 'Count {n}', 'Let their newest completed attempt count (one not to count by you or by its Run)'],
  ['dont_count', 'Don\'t count {n}', 'The attempts that count of the repeats chosen: not to count (the repeat is to do again)'],
  ['accept', 'Accept {n}…', 'Accept as current: what changed since these outdated attempts ran does not matter to them'],
  ['fetch', 'Fetch {n}…', 'Copy back again the files these repeats\' attempts miss (what each misses looked at on the machine first)'],
  ['cancel', 'Cancel {n}', 'Cancel their attempts under way: queued ones skipped, a running step cancelled (a job left with none: cancelled)'],
  ['clean', 'Clean up {n}…', 'Delete the attempts of the repeats chosen that ended and do not count (never the one that counts, nor one under way): by kind, how many first'],
  ['delete', 'Delete {n}…', 'Delete the attempts of the repeats chosen that ended: their files here (and on the machine, if ticked), their rows and history'],
  ['never', 'Never run {n}…', 'A rule of the study that leaves the data points chosen out (a rule per machine)']];
const ptBusy = new Set();
const ofText = (n, of) => `${n} ${n === 1 ? of.replace(/s$/, '').replace(/ie$/, 'y') : of}`;
const ptLeftText = left => Object.entries(left).map(([w, n]) => `${n} ${w}`).join('; ');
// The bar above the grid: P the points view, g what the grid shows (points/grid.js gridOf)
export function pointsBarHtml(P, g) {
  const chosen = chosenOf(P), n = chosen.length, ph = isPhone();
  if (!n && !ph) return `<div class="cmdbar ptbar"><span class="said meta">Choose repeats: a square, a cell, a row's or a machine's tick, a state above, a Run; Shift: from the one clicked last. The commands then act on them.</span></div>`;
  const shown = new Set(g.rows.flatMap(r => g.targets.map(t => r.by[t]).filter(Boolean)));
  const hidden = chosen.filter(([p]) => !shown.has(p)).length, pts = new Set(chosen.map(([p]) => p)).size, c = cmdCounts(P, chosen);
  const btn = ([act, label, tip]) => {
    const x = c[act], n = x.n || x.again || 0, dis = !n || ptBusy.has(act), left = ptLeftText(x.left);  // (Run… of collected ones only: of them, again)
    return `<button data-ptact="${act}" class="${act === 'collect' ? 'primary' : ['delete', 'clean'].includes(act) ? 'danger' : ''}${ptBusy.has(act) ? ' busy' : ''}" ${dis ? 'disabled' : ''} title="${esc(`${tip}.\n${n ? `Of the chosen: ${ofText(n, x.of)}${x.n ? '' : ' (again)'}` : `None of the chosen`}${left ? `; left out: ${left}` : ''}`)}">${esc(labelOf(label, n))}</button>`;
  };
  const said = `<b>${ofText(n, 'repeats')} chosen</b> of ${ofText(pts, 'data points')}${hidden ? ` <span class="meta">(${hidden} not shown: the filter)</span>` : ''}`;
  if (ph) return phoneBarsHtml(n ? said : '', n ? c : null, pts === 1, btn);
  return `<div class="cmdbar ptbar on"><span class="said">${said} · <a href="#" data-ptact="clear">clear</a></span>
    <span class="cmds">${CMDS.map(btn).join('')}</span></div>`;
}
// ... on a phone: how to choose, said where the bar would be (always, so that the cards stay where they are under the finger);
// once something is chosen, or a range is, the bar at the bottom of the screen (lib/footbar.js): Open of the only data point
// chosen (a double click is the mouse's), Select range (Shift's), the commands, those that do nothing of the chosen last
function phoneBarsHtml(said, c, one, btn) {
  const range = '<button type="button" data-ptact="range" title="Choose all between two: tap the first, then the last">Select range</button>', R = app.ptRange;
  const still = `<div class="cmdbar ptbar still"><details class="said meta" id="pt-how"><summary>How to choose</summary>Tap a square to choose a repeat, a machine's name for all of its repeats there, a tick for the whole data point. Hold a finger on anything: what it is.</details>${range}</div>`;
  if (R) return still + footBarHtml(`<b>Select range</b>: tap the ${R.from ? 'last' : 'first'} one <span class="meta">(${R.from ? 'the first is marked' : 'a square, a machine\'s name or a tick'})</span>`,
    '<button type="button" data-ptact="range">Stop selecting</button>', '', {cls: 'ptbar'});
  if (!said) return still;
  const open = one ? '<button type="button" data-ptact="open" title="The data point chosen in a tab of its own: its repeats, their attempts">Open</button>' : '';
  const does = ([act]) => c[act].n || c[act].again ? 0 : 1;
  return still + footBarHtml(said, '<button type="button" data-ptact="clear">Clear</button>', open + range + [...CMDS].sort((a, b) => does(a) - does(b)).map(btn).join(''), {cls: 'ptbar', keep: 'ptcmds'});
}
// Run… of the head: of the chosen (those to run of them), else of all to run; off until the data points are in
export function collectBtnHtml() {
  const P = pointsNow(), chosen = P ? chosenOf(P) : [], x = P && chosen.length ? cmdCounts(P, chosen).collect : null;
  const c = !P ? 0 : x ? x.n || x.again : TO_COLLECT.reduce((a, k) => a + (P.counts[k] || 0), 0);
  const tip = !P ? 'Once the data points are in' : chosen.length ? `Run the ${c} of the chosen that are to do, failed, not run or outdated${x.n ? '' : ' (collected: again)'}: their plan first` : `Run every repeat that is to do, failed, not run or outdated (${c}): the plan first. To run some only, choose them on Data points`;
  return `<button data-ptact="collect" class="primary${ptBusy.has('collect') ? ' busy' : ''}" ${!P ? 'disabled' : ''} title="${esc(tip)}">Run${c ? ` ${c}` : ''}…</button>`;
}
// Clean up… of the head: of the chosen (those that ended and do not count of them), else of the whole study
export function cleanBtnHtml() {
  const P = pointsNow(), chosen = P ? chosenOf(P) : [], n = P && chosen.length ? cmdCounts(P, chosen).clean.n : null;
  const tip = !P ? 'Once the data points are in' : chosen.length ? `Delete the ${n} attempt${n === 1 ? '' : 's'} of the chosen that ended and do not count: by kind, how many first` : 'Delete the attempts of the study that ended and do not count (failed, not run, replaced …; never the one that counts): by kind, how many first. To clean up some only, choose them on Data points';
  return `<button data-ptact="clean" class="${ptBusy.has('clean') ? 'busy' : ''}" ${!P || n === 0 ? 'disabled' : ''} title="${esc(tip)}">Clean up${n ? ` ${n}` : ''}…</button>`;
}
// the selection the server takes of the chosen (curate.py chosen_slots: slots)
const ptSelOf = chosen => ({slots: chosen.map(([p, x]) => [p.target, p.slug, x.rep])});
// which repeats of each data point Run… runs: every one to run, only the next, up to N (of the study's repeats, its warm-ups
// among them: 1 … R); the slots N is (w1 r1 …)
const upToSlots = (n, w) => Array.from({length: n}, (_, i) => slotName({rep: i + 1}, w)).join(' ');
function whichHtml(R, w, n) {
  const opt = (v, body, more = '') => `<label class="askopt"><input type="radio" name="pcwhich" data-pcwhich="${v}" ${v === 'all' ? 'checked' : ''} ${more}><span>${body}</span></label>`;
  return opt('all', 'every one of them')
    + opt('next', 'only the next of each data point <span class="meta">(its warm-up, else its next repeat)</span>', 'data-pcnext')
    + (R > 1 ? opt('upto', `up to <input type="number" data-pcupto min="1" max="${R}" value="${n}" style="width:56px" aria-label="how many repeats of each data point"> repeats of each data point <span class="meta">(of the study's ${R}${w ? ', its warm-ups among them' : ''}: <span class="mono" data-pcuptoof>${upToSlots(n, w)}</span>)</span>`) : '');
}
// the states Run… takes, a tick each, how many there are (ks: those there are of them; of the chosen: collected, files missing
// too: again; on: those ticked)
function statesHtml(ks, counts, on) {
  if (!ks.length) return '';
  const again = ks.filter(k => AGAIN.includes(k)).length, old = ks.includes('outdated');
  return `<div class="pcstates" role="group" aria-label="the states it runs"><b>Of the states</b>${ks.map(k => `<label><input type="checkbox" data-pcstate="${esc(k)}" ${on.includes(k) ? 'checked' : ''}> ${pBadge(k)} <span class="meta">${counts[k].toLocaleString('en-US')}</span></label>`).join('')}
    ${old || again ? `<span class="meta">${[old ? 'outdated: a new attempt each (Accept… them instead, if what changed does not matter to them)' : '', again ? 'collected, files missing: again, the new attempt replacing the one that counts once it succeeds' : ''].filter(Boolean).join('; ')}</span>` : ''}</div>`;
}
// Run… (the head's, of the chosen if any, else of all to run): its plan asked for, shown, then submitted; of the states ticked
// (statesHtml); which of each data point (whichHtml); the time limit of each job (jt; empty: the study's longest job of each
// machine), changed: the plan again
async function collectAsk() {
  const P = pointsNow(), chosen = P ? chosenOf(P) : [], sel = chosen.length ? ptSelOf(chosen) : null, name = app.runSel;
  const H = app.runData || app.runHead || {}, R = +H.repeats || 1, W = +H.warmup || 0;
  const counts = chosen.length ? chosen.reduce((o, [, x]) => ({...o, [x.state]: (o[x.state] || 0) + 1}), {}) : (P && P.counts) || {};
  const ks = [...TO_COLLECT, ...(chosen.length ? AGAIN : [])].filter(k => counts[k]);
  let which = 'all', upTo = Math.min(R, W + 1), plan = null, seq = 0, jt = '', states = ks.filter(k => TO_COLLECT.includes(k));
  if (!states.length) states = ks;  // (of the chosen only collected ones: those, again)
  const dl = openDialog(`<form method="dialog"><h4>${ico('study')}Run${chosen.length ? ` of the ${chosen.length} chosen` : ''}</h4>
    <p class="meta">${chosen.length ? 'Those of the chosen' : 'Every repeat of the study'} of the states ticked: the jobs shipyard would submit, a warm-up first where a data point needs one (its repeats wait for it). The builds they need are built first.</p>
    ${statesHtml(ks, counts, states)}
    <div class="pcwhich">${whichHtml(R, W, upTo)}</div>
    <div class="pjt"><span class="pjtrow"><b>Time limit of each job</b>${hmHtml('', 'data-pcjt', '', 'time limit of each job')}</span><span class="meta" data-pcjth></span>
      <span class="meta">every job and array task gets it as its --time, as many data points in each as fit (each step at 1.5 × what it took before, else its time limit). Empty: the study's longest job of each machine, each job its steps' sum.</span></div>
    <div data-pcplan><p class="meta pulse">working out the plan…</p></div>
    ${RS_BOX}
    <label style="display:block;margin-top:10px">Note <input type="text" data-pcnote maxlength="200" placeholder="what it is for (shown with it)" style="width:100%"></label>
    <div class="row" style="justify-content:flex-end;margin-top:12px"><button value="no">Cancel</button><button value="ok" class="primary" data-pcgo disabled>Run</button></div></form>`, {cls: 'ask wide'});
  const at = s => dl.querySelector(s);
  const off = why => { at('[data-pcgo]').disabled = !!why; at('[data-pcgo]').dataset.off = why; };  // (why it is: said when it is tapped)
  const draw = async () => {
    const mine = ++seq;
    off('The plan is still being worked out'); at('[data-pcplan]').innerHTML = '<p class="meta pulse">working out the plan…</p>';
    if (ks.length && !states.length) { plan = null; off('No state ticked: nothing to run'); at('[data-pcplan]').innerHTML = '<p class="meta">No state ticked: nothing to run.</p>'; return; }
    let p;
    try { p = await api(`/api/study/${encodeURIComponent(name)}/plan`, {sel, ...whichArg(), job_time: jt}); }
    catch (e) { if (mine === seq) plan = null; if (dl.open && mine === seq) { off('No plan: why is said above'); at('[data-pcplan]').innerHTML = `<div class="banner err">${esc(e.message)}</div>`; } return; }
    if (!dl.open || mine !== seq) return;  // (an older plan, a field changed since)
    plan = p;
    const n = plan.repeats + plan.warmups;
    const one = new Set(Object.values(plan.time_limit.study)).size === 1 ? Object.values(plan.time_limit.study)[0] : '';
    hmPlaceholder(at('.pjt [data-hm]'), one || ''); at('[data-pcjth]').innerHTML = timeLimitHint(plan);
    at('[data-pcplan]').innerHTML = planHtml(plan);
    rsLook(dl, name, plan.machines || []);  // (the shared data still on its machines: to delete first)
    off(n ? '' : 'Nothing to run'); at('[data-pcgo]').textContent = n ? `Run ${n}` : 'Run';
  };
  const whichArg = () => ({next: which === 'next', up_to: which === 'upto' ? upTo : null, states: ks.length ? states : null});
  const setUpTo = i => {
    const n = Math.max(1, Math.min(R, Math.round(+i.value) || 1)), was = which === 'upto' && n === upTo;
    i.value = n; upTo = n; which = 'upto'; at('[data-pcwhich="upto"]').checked = true; at('[data-pcuptoof]').textContent = upToSlots(n, W);
    if (!was) draw();
  };
  let jtWait = null;
  const setJt = v => { clearTimeout(jtWait); if (v != null) hmSet(at('.pjt [data-hm]'), v); const now = at('[data-pcjt]').value; if (now === jt) return; jt = now; draw(); };
  dl.addEventListener('change', ev => {
    if (ev.target.matches('[data-pcstate]')) { states = [...dl.querySelectorAll('[data-pcstate]:checked')].map(i => i.dataset.pcstate); draw(); }
    else if (ev.target.matches('[data-pcwhich]')) { which = ev.target.dataset.pcwhich; draw(); }
    else if (ev.target.matches('[data-pcupto]')) setUpTo(ev.target);
    else if (ev.target.matches('[data-pcjt]')) { clearTimeout(jtWait); jtWait = setTimeout(setJt, 450); }  // (the arrows held: once, after)
  });
  dl.addEventListener('keydown', ev => {  // (Enter: the field taken, not the form's Cancel)
    if (ev.key !== 'Enter') return;
    if (ev.target.matches('[data-pcupto]')) { ev.preventDefault(); setUpTo(ev.target); }
  });
  dl.addEventListener('click', ev => {
    const a = ev.target.closest('[data-pcjtset]');
    if (!a) return;
    ev.preventDefault();
    setJt(a.dataset.pcjtset);
  });
  dl.addEventListener('close', async () => {
    if (dl.returnValue !== 'ok' || !plan) return;
    if (!(await verifyGate(plan.machines, name))) return;  // (a machine whose step scripts are not verified: asked first)
    try {
      const r = await api(`/api/study/${encodeURIComponent(name)}/collect`, {sel, ...whichArg(), job_time: jt, note: at('[data-pcnote]').value.trim()});
      toast(r.batch ? `Run #${r.batch}: ${r.attempts} attempt${r.attempts === 1 ? '' : 's'} in ${r.jobs} job${r.jobs === 1 ? '' : 's'}${r.builds && r.builds.length ? `, ${r.builds.length} build${r.builds.length === 1 ? '' : 's'} first` : ''}` : 'Nothing to run');
    } catch (e) { toastError(e, 'Run: '); }
    await loadPoints(true); renderRun();
  });
  draw();
}
// what the commands ask first: [question, more fields]; none: done at once
async function askFirst(act, x) {
  const n = ofText(x.n, x.of), left = ptLeftText(x.left);
  const q = (title, body, ok, danger = false) => new Promise(res => {
    const dl = openDialog(`<form method="dialog"><h4>${esc(title)}</h4>${body}${left ? `<p class="meta">Left out: ${esc(left)}.</p>` : ''}
      <div class="row" style="justify-content:flex-end;margin-top:12px"><button value="no">Cancel</button><button value="ok" class="primary${danger ? ' danger' : ''}">${esc(ok)}</button></div></form>`, {cls: 'ask'});
    dl.addEventListener('close', () => res(dl.returnValue === 'ok' ? Object.fromEntries([...dl.querySelectorAll('[data-pf]')].map(i => [i.dataset.pf, i.type === 'checkbox' ? i.checked : i.value])) : null));
  });
  if (act === 'more') return q(`More repeats of ${n}`, '<p class="meta">Slots added to each data point, run at once (a Run of its own).</p><label>How many more of each <input type="number" data-pf="n" min="1" value="1" style="width:70px"></label> <label style="display:block;margin-top:8px">Note <input type="text" data-pf="note" style="width:100%"></label>', 'Run');
  if (act === 'delete') return q(`Delete ${n}`, `<p class="meta">They go, and it cannot be undone: their files copied back, their rows and history. A repeat left without an attempt is to do again.</p><label class="askopt"><input type="checkbox" data-pf="there"><span>also their directories on the machines</span></label>`, 'Delete', true);
  if (act === 'never') return q(`Never run ${n}`, '<p class="meta">A rule of the study (Settings → What runs where: Never run), a rule per machine, that catches them: Run… leaves them out. Their attempts stay.</p><label style="display:block">Why <input type="text" data-pf="why" placeholder="e.g. too large for this machine" style="width:100%"></label>', 'Add the rule');
  return {};
}
// Fetch of attempts (sel: the chosen, or {attempts: [id]}): what they miss, looked at on the machines first (runs' dialog), then
// those fetched; resolves to how many (null: none, or closed)
export async function ptFetch(name, sel) {
  const r = await api(`/api/study/${encodeURIComponent(name)}/attempts`, {act: 'fetch', sel, look: true});
  if (!r.rows.length) { toast('No files missing that Fetch could copy back'); return null; }
  const rows = r.rows.map(a => ({target: a.target, slug: a.slug, rep: a.rep, run: {id: a.id, run_dir: a.run_dir, missing: a.missing, fetching: a.fetching}}));
  const ids = await fetchDialog(rows.map(x => x.run.id), rows, name);
  if (!ids) return null;
  const got = await api(`/api/study/${encodeURIComponent(name)}/attempts`, {act: 'fetch', sel: {attempts: ids}});
  toast(`Fetch: ${got.done} attempt${got.done === 1 ? '' : 's'}`);
  return got.done;
}
// Open: the tab of the only data point chosen; the attempt shown in it: of the only repeat chosen, else of the square tapped last
function openChosen(P) {
  const chosen = chosenOf(P), L = app.ptLast, p = chosen.length && chosen[0][0];
  if (!p || chosen.some(([q]) => q !== p)) return;
  const x = (chosen.length === 1 ? chosen[0] : chosen.find(([, s]) => L && L.row === p.key && L.target === p.target && L.rep === s.rep) || [])[1];
  showPoint(ptTabKey(p.target, p.slug), {att: x ? x.attempt || x.newest || null : null});
}
// a command of the bar on the chosen
async function ptAct(act, b) {
  const P = pointsNow(), name = app.runSel;
  if (!P) return;
  if (act === 'range') { app.ptRange = app.ptRange ? null : {from: null}; return renderRun(); }  // (a phone's)
  if (act === 'open') return openChosen(P);
  if (act === 'clear') { app.ptChosen.clear(); ptChosenSave(); return renderRun(); }
  const chosen = chosenOf(P), x = cmdCounts(P, chosen)[act];
  if (act === 'collect') return collectAsk();
  if (act === 'clean') {  // (of the chosen, else of the whole study: the head's)
    if (chosen.length && !(x && x.n)) return;
    if (ptBusy.has(act)) return;
    ptBusy.add(act);
    try { if (await cleanAsk(name, chosen.length ? ptSelOf(chosen) : null)) await loadPoints(true); } finally { ptBusy.delete(act); }
    return renderRun();
  }
  if (!x || !x.n) return;
  if (act === 'fetch' || act === 'accept') {  // (looked at first, in a dialog of their own)
    ptBusy.add(act); if (b) b.classList.add('busy');
    let done = null;
    try { done = await (act === 'fetch' ? ptFetch : ptAccept)(name, ptSelOf(chosen)); } catch (e) { toastError(e, `${act === 'fetch' ? 'Fetch' : 'Accept'}: `); } finally { ptBusy.delete(act); }
    if (done != null) await loadPoints(true);
    return renderRun();
  }
  const more = await askFirst(act, x);
  if (!more) return;
  ptBusy.add(act); if (b) b.classList.add('busy');
  try {
    const r = await api(`/api/study/${encodeURIComponent(name)}/attempts`, {act, sel: ptSelOf(chosen), ...more, n: +(more.n || 1)});
    toast(r.batch ? `#${r.batch}: ${r.done} attempt${r.done === 1 ? '' : 's'} in ${r.jobs} job${r.jobs === 1 ? '' : 's'}` : `${labelOf(CMDS.find(c => c[0] === act)[1], 0).replace('…', '')}: ${r.done}${r.kept ? ` (${r.kept} under way kept: Cancel them first)` : ''}`);
  } catch (e) { toastError(e, `${act}: `); }
  finally { ptBusy.delete(act); }
  await loadPoints(true); renderRun();
}
// What Needs attention asked of Data points (app.ptAsk: {study, attempts, collect, states, act}), once its data points are in:
// those repeats chosen (in place of what was), its command then (Run…, Fetch)
export function ptAsked() {
  const A = app.ptAsk, P = pointsNow();
  if (!A || !P || A.study !== app.runSel) return;
  app.ptAsk = null;
  app.ptChosen = new Set(askKeys(P, A)); ptChosenSave();
  renderRun();
  if (A.act) ptAct(A.act, null);
}
export function wirePointBar() {
  document.querySelector('#run-view').addEventListener('click', ev => {
    const b = ev.target.closest('[data-ptact]');
    if (!b || b.disabled) return;
    ev.preventDefault();
    ptAct(b.dataset.ptact, b);
  });
}
