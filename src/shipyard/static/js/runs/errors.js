// What went wrong in a run (GET /api/run/ID/errors: studies/errors.py): each error once, with a link to its line (its file's
// tab, loaded around it, the line marked), long ones folded (a caret; those opened in app.runErrOpen, kept over a repaint);
// its failed job steps, each with the errors of its file (folded where there are more than 5), the program's own first.
// A failed run: red; one that completed with failed steps: yellow, behind its badges (app.runErrShow). Closed, one line: how it
// failed, its failed steps, how many error messages; opened (its caret, its badge) it shows them, kept open over a repaint
// (app.runErrOpen). Loaded once the run is opened, anew when it changed (errKey); meanwhile, and where its files say nothing,
// the reason kept with the run (x.error)
import {app} from '../app.js';
import {logLine, logTo} from '../lib/log.js';
import {buildMsgT, msgT} from '../lib/names.js';
import {toast, toastError} from '../lib/toast.js';
import {api, esc, foldBtn, shPath} from '../lib/util.js';
import {RUN_FAILED, buildLinks, errorsLine, refused, stepsText} from './facts.js';
import {brKey, brLoadFile, brState, renderRun, renderRunInnerKeep, shownKey} from './view.js';
// what makes what its files say another: its state, its files copied back or fetched, its steps known
const errKey = x => JSON.stringify([x.id, x.state, x.copying, x.copied_at, x.fetched && x.fetched.at, x.steps && x.steps.from, x.steps && x.steps.failed]);
async function loadErrors(x) {
  const key = errKey(x), E = app.runErrs && app.runErrs.id === x.id ? app.runErrs : (app.runErrs = {id: x.id});
  if (E.busy === key || E.key === key) return;
  E.busy = key;
  try { Object.assign(E, {d: await api(`/api/run/${x.id}/errors`), err: null, key}); }
  catch (e) { Object.assign(E, {err: e.message || String(e), key}); }
  finally { if (E.busy === key) E.busy = null; }
  if (app.runErrs === E && app.runPick === x.id) renderRunInnerKeep({poll: true});
}
// the reason kept with the run, as before (its file a link: that tab)
const reasonHtml = x => `<div class="banner err runerr" style="margin-top:6px;white-space:pre-wrap">${buildLinks(esc(buildMsgT(msgT(x.error)))).replace(/\(in ([^()]+)\)$/, (a, f) => `(in <a href="#" data-logtab="${f}">${f}</a>)`)}</div>`;
// sbatch refused it (submission failed): what it said, whole; nothing ran (never: why its point is never run there now, [[never]])
const refusedHtml = (x, never) => `<div class="banner err runerr" style="margin-top:6px"><b>submission failed</b>: sbatch refused the job, nothing ran${never ? `; its point is never run there: ${esc(never)} (a rule of the study: Settings → What runs where)` : ''}<pre class="errmsg">${esc(msgT(x.error || ''))}</pre></div>`;
const isOpen = k => (app.runErrOpen || (app.runErrOpen = new Set())).has(k);
const boxK = id => `${id}:box`;
// its badge 'N steps failed' (its cell's, its head's): its errors shown (those of a completed run), the block open
export function showErrors(id, on) {
  app.runErrShow = on;
  if (on) isOpen(boxK(id)) || app.runErrOpen.add(boxK(id));
}
// whether its errors are shown, opened (its badge 'partially completed' in its head opens them, or closes them)
export const errorsOpen = x => isOpen(boxK(x.id)) && (x.state !== 'completed' || !!app.runErrShow);
const caret = (k, open, what) => `<a class="jcaret" ${foldBtn(open, what)} data-errfold="${esc(k)}" title="${open ? 'Fold it' : `Open it: ${what}`}">${open ? '▾' : '▸'}</a>`;
const fileName = f => f.split('/').pop();
// a link to the line of a file (copied back): its tab, there
const errLink = (file, line, at, text) => `<a href="#" class="errat mono" data-errline="${esc(file)}" data-at="${at}" data-line="${line ?? ''}" data-text="${esc(text.slice(0, 200))}"
  title="${esc(`${shPath(file)}${line ? ':' + line : ', near its end'}: open it there`)}">${esc(shPath(fileName(file)))}${line ? ':' + line : ''}</a>`;
function errRow(e, file, line, at, k) {
  const ls = e.text.split('\n'), more = e.places.filter(p => p[0] !== file || p[1] !== line);
  const long = ls.length > 2 || e.text.length > 240 || more.length > 0, open = long && isOpen(k);
  const one = ls[0].length > 240 ? ls[0].slice(0, 240) + '…' : ls[0];
  const text = open ? `<pre class="errmsg">${esc(e.text)}${e.cut ? '\n…' : ''}</pre>` : `<span class="errmsg1">${esc(one)}${ls.length > 1 ? ' …' : ''}</span>`;
  const also = e.files > 1 ? ` <span class="meta">(and in ${e.files - 1} other file${e.files > 2 ? 's' : ''})</span>` : e.n > 1 ? ` <span class="meta">(${e.n} times)</span>` : '';
  const places = open && more.length ? `<div class="meta errplaces">also: ${more.slice(0, 40).map(p => errLink(p[0], p[1], p[2], ls[0])).join(', ')}${e.places.length < e.n ? ' …' : ''}</div>` : '';
  return `<div class="errrow e-${e.kind}">${long ? caret(k, open, ls.length > 2 || e.text.length > 240 ? 'the whole message' : 'where else it is') : '<span class="jcaret"></span>'}<div class="errbody">${text} ${errLink(file, line, at, ls[0])}${also}${places}</div></div>`;
}
// what a step ran: its program (and the cd before it), else its file (its capture's)
const stepWhat = s => s.what && s.what !== fileName(s.file || '') ? s.what : s.file ? shPath(s.file) : s.what || '';
// its number as Slurm has it (0, 1 …; batch: the job script itself); without Slurm's steps its place (1, 2 …)
const stepNo = s => /^\d+$/.test(s.job_step || '') ? s.job_step : s.n;
const APART = "a shipyard_capture of the job script in no step of Slurm's (a command the script runs itself, or an srun that failed before Slurm made its step): not counted among its steps";
function stepHtml(x, d, s, many) {
  const k = `${x.id}:s${s.n}`, open = !many || isOpen(k), batch = s.job_step === 'batch', apart = !batch && s.counts === false;
  const no = apart ? `<b class="meta" title="${esc(APART)}">no step</b>` : `<b>step ${stepNo(s)}</b>`;
  if (batch) return `<div class="errstep"><div class="row errsteph">${many ? '<span class="jcaret"></span>' : ''}<b>batch</b> · <span class="meta" title="Slurm's batch step: the job script itself (not counted among its steps); its own output is in stdout and stderr">the job script itself</span> · ${esc(s.how)}</div></div>`;
  const head = `${many ? caret(k, open, apart ? stepWhat(s) : `step ${stepNo(s)}`) : ''}${no}${stepWhat(s) ? ` · <span class="mono">${esc(stepWhat(s))}</span>` : ''} · ${esc(s.how)}${s.errors.length ? '' : ` <span class="meta">(no error message ${s.file ? 'in its file' : 'known: no file of its own'})</span>`}`;
  return `<div class="errstep"><div class="row errsteph">${head}</div>${open ? s.errors.map(([i, line, at]) => errRow(d.errors[i], s.file, line, at, `${k}:${i}`)).join('') : ''}</div>`;
}
// its files not here (not copied back): where they are; a Slurm job whose steps Slurm was not asked for: Ask Slurm
const notHere = (x, d) => d.there ? `<div class="meta">Its files are not here: they are in its directory on the machine (Files); <b>Fetch</b> copies back what it misses.</div>` : '';
const askSlurm = (x, d) => d.ask_slurm ? `<button class="small" data-errslurm="${x.id}" title="Ask Slurm (sacct) now which of its job steps failed, and how: for a run of before, or one Slurm could not tell when it ended (sites keep that for months)">Ask Slurm for its steps</button>` : '';
export function errorsHtml(x, never = '') {
  if (refused(x)) return refusedHtml(x, never);
  const failed = RUN_FAILED.includes(x.state) && x.state !== 'cancelled', steps = x.state === 'completed' && !!stepsText(x);
  if (!failed && !steps) return x.state === 'cancelled' && x.error ? reasonHtml(x) : '';
  if (steps && !app.runErrShow) return '';  // (behind its badge)
  const E = app.runErrs && app.runErrs.id === x.id ? app.runErrs : null, stale = !E || E.key !== errKey(x);
  if (stale && !(E && E.busy)) setTimeout(() => loadErrors(x));
  const old = failed && x.error ? reasonHtml(x) : '', d = E && E.d;
  if (!d) return old || (E && E.err ? `<div class="banner err">${esc(E.err)}</div>` : '<p class="meta pulse">its errors: loading…</p>');
  if (!d.errors.length && !d.steps.length) return `${old}${notHere(x, d)}${askSlurm(x, d) ? `<div class="row" style="margin:4px 0">${askSlurm(x, d)}</div>` : ''}`;
  const inSteps = new Set(d.steps.flatMap(s => s.errors.map(e => e[0]))), rest = d.errors.map((e, i) => [e, i]).filter(([, i]) => !inSteps.has(i));
  const head = errorsLine(x, d), open = isOpen(boxK(x.id));
  return `<details class="banner ${failed ? 'err' : 'warn'} runerrs${stale ? ' pulse' : ''}" data-errbox="${x.id}" style="margin-top:6px" aria-label="its errors"${open ? ' open' : ''}>
    <summary class="row" title="${esc(head)}"><b class="errhead">${esc(head)}</b>${askSlurm(x, d)}</summary>
    ${d.steps.map(s => stepHtml(x, d, s, d.steps.length > 5)).join('')}
    ${rest.length ? `${d.steps.length ? '<div class="errsteph"><b>other errors</b></div>' : ''}${rest.map(([e, i]) => errRow(e, e.file, e.line, e.at, `${x.id}:e${i}`)).join('')}` : ''}
    ${d.more ? `<div class="meta">and ${d.more} more, not shown (Files)</div>` : ''}</details>`;
}
// an error's line: its file's tab, the file loaded around it (at: its byte), the line marked and in sight (changed here
// since: the line found again by its text, in what was loaded)
async function openError(file, at, text) {
  const B = brState(), k = brKey('local', file), std = file === 'stdout' || file === 'stderr';
  if (!std && !B.tabs.includes(k)) B.tabs.push(k);
  app.runLogTab = std ? file : k;
  renderRun();
  await brLoadFile(k, {at, bytes: 60000, start: false, hit: null, hitThere: false});
  const f = B.files[k];
  if (f.text !== undefined && f.from_line != null) {
    const ls = f.text.split('\n'), want = (text || '').trim();
    let i = f.at_line - f.from_line;
    if (want && !(ls[i] || '').includes(want)) { const j = ls.findIndex(l => l.includes(want)); if (j >= 0) i = j; }
    f.hit = f.from_line + i;
  }
  renderRun();
}
// (after the run is drawn) the line gone to: marked, in sight once
export function errorsAfter(v) {
  const B = app.runBr, k = shownKey(), f = B && B.run === app.runPick && k && B.files[k];
  if (!f || f.hit == null) return;
  const pre = [...v.querySelectorAll('#run-detail pre[data-keep]')].find(p => p.dataset.keep === `log:${B.run}:${k}`), el = pre && logLine(pre, f.hit);
  if (!el) return;
  for (const e of pre.querySelectorAll('.ll.hit')) if (e !== el) e.classList.remove('hit');
  el.classList.add('hit');
  if (f.hitThere) return;
  f.hitThere = true;
  pre.scrollIntoView({block: 'nearest'});
  logTo(pre, {at: f.hit, off: 60});
}
export function wireErrors() {
  document.addEventListener('toggle', ev => {  // (its red block opened or closed, also by the browser's Find: so it stays)
    const b = ev.target;
    if (!b.matches || !b.matches('#run-detail details[data-errbox]')) return;
    if (b.open) isOpen(boxK(b.dataset.errbox)) || app.runErrOpen.add(boxK(b.dataset.errbox)); else app.runErrOpen.delete(boxK(b.dataset.errbox));
  }, true);
  document.addEventListener('click', async ev => {
    const t = ev.target;
    if (!t.closest || !t.closest('#run-detail')) return;
    const sm = t.closest('details[data-errbox] > summary');
    if (sm && !t.closest('button')) {  // (its red block, before it opens or closes: so it stays when drawn anew at once)
      const k = boxK(sm.parentElement.dataset.errbox);
      if (sm.parentElement.open) app.runErrOpen.delete(k); else isOpen(k) || app.runErrOpen.add(k);
      return;
    }
    const fo = t.closest('[data-errfold]');
    if (fo) {
      ev.preventDefault();
      const k = fo.dataset.errfold, had = document.activeElement === fo;
      if (!isOpen(k)) app.runErrOpen.add(k); else app.runErrOpen.delete(k);
      renderRun();
      if (had) document.querySelector(`#run-detail [data-errfold="${CSS.escape(k)}"]`)?.focus({preventScroll: true});  // (by keyboard: on it)
      return;
    }
    const go = t.closest('[data-errline]');
    if (go) { ev.preventDefault(); return openError(go.dataset.errline, +go.dataset.at, go.dataset.text); }
    const mx = t.closest('#run-detail > .row [data-mixed]');
    if (mx) {  // (partially completed: its true state and its failed steps, the block opened; again: closed)
      if (mx.getAttribute('aria-expanded') === 'true') { app.runErrOpen.delete(boxK(app.runPick)); app.runErrShow = false; } else showErrors(app.runPick, true);
      return renderRun();
    }
    if (t.closest('#run-detail > .row .stepsb')) { showErrors(app.runPick, !app.runErrShow); return renderRun(); }  // (a completed run's: its errors, or not)
    const sl = t.closest('[data-errslurm]');
    if (sl) {
      sl.disabled = true;
      try {
        const r = await api(`/api/run/${sl.dataset.errslurm}/steps`, {});
        toast(r.found ? `Slurm knows ${r.found} step${r.found === 1 ? '' : 's'} of it` : 'Slurm knows no step of it (any longer)', {kind: 'info'});
      } catch (e) { toastError(e, 'Ask Slurm: '); }
      finally { sl.disabled = false; }
      if (app.runErrs) app.runErrs.key = null;
      renderRun();
    }
  });
}
