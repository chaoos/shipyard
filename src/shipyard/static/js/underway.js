// What is under way, beside the tabs Builds and Runs: their number (▶ 1 ◷ 3 …) opens a list of it (GET /api/active), each
// a link: a run running with its study, point, machine, since when and at which job step; those pending, submitting and
// waiting counted by study and machine; the builds. Drawn anew with each state while open; Escape or a click outside
// closes it, the focus back on its number
import {progText} from './builds/detail.js';
import {cT, tT} from './lib/names.js';
import {paint} from './lib/paint.js';
import {formatRoute} from './lib/route.js';
import {$, api, badge, esc, fmtSecs, kindOf} from './lib/util.js';
import {runStateLabel, runsN, stepText, stepTip} from './runs/facts.js';
import {runBadge} from './runs/view.js';

let open = null;  // ('run' or 'builds': whose list is open)
let data = null, err = null, activeAsked = false, again = false;
let finished = {};  // (what finished since it was looked at, as the tab's number says it: builds '1 done (…)', run [[study, done, failed]])
const panel = () => $('#under');
const numBtn = id => $('#nact-' + id);
const secs = t => t ? `<span class="t">${fmtSecs(Date.now() / 1000 - t)}</span>` : '';  // (HTML: how long, in one piece)

// a run running: its study (title; one that does not read: its name), point, machine, how long, its step
function runLine(r) {
  const step = stepText(r);
  return `<li><a href="${esc(formatRoute({view: 'runs', study: r.study, run: r.id}))}" title="${esc(`run ${r.id} of study ${r.study}`)}">${esc(r.title || r.study)}</a>`
    + ` <span class="meta">${esc(r.slug || '')} · ${esc(tT(r.target))}</span> ${runBadge(r.state)} ${secs(r.since)}`
    + `${step ? ` · <span title="${esc(stepTip(r))}">${esc(step)}</span>` : ''}</li>`;
}
// those not running yet: how many, by study, machine and state ('study 2 · beverin: 35 pending, 3h 2m')
function groupLine(g) {
  return `<li><a href="${esc(formatRoute({view: 'runs', study: g.study, tab: 'runs'}))}" title="${esc(`study ${g.study}: its runs`)}">${esc(g.title || g.study)}</a>`
    + ` <span class="meta">· ${esc(tT(g.target))}:</span> ${g.n} ${esc(runStateLabel(g.state))}${g.since ? ` · <span title="the longest so">${secs(g.since)}</span>` : ''}</li>`;
}
function buildLine(b) {
  const v = b.variant !== 'default' ? ':' + b.variant : '', at = b.started || b.queued;
  return `<li><a href="${esc(formatRoute({view: 'builds', build: b.id}))}" title="build ${b.id}">${esc(cT(b.code))}${esc(v)}@${esc(tT(b.machine))}</a>`
    + ` <span class="meta">${kindOf(b)}</span> ${badge(b.state)} ${secs(at)}${b.progress && progText(b.progress) ? ` · ${esc(progText(b.progress))}` : ''}</li>`;
}
function activeHtml() {
  if (err) return `<p class="bad">${esc(err.message)}</p>`;
  if (!data) return '<p class="meta pulse" role="status">loading…</p>';
  if (open === 'builds') {
    const bs = data.builds;
    return bs.length ? `<ul>${bs.map(buildLine).join('')}</ul>` : '<p class="meta">No build under way.</p>';
  }
  // (running in all: all under way but those counted by study; more than 200: those not given)
  const running = data.runs.filter(r => r.state === 'running'), all = data.runs.length + (data.more || 0) - data.groups.reduce((n, g) => n + g.n, 0);
  const more = all > running.length ? `<p class="meta">and ${runsN(all - running.length)} more running</p>` : '';
  return running.length || data.groups.length
    ? `${running.length ? `<ul>${running.map(runLine).join('')}</ul>${more}` : ''}${data.groups.length ? `<ul class="later">${data.groups.map(groupLine).join('')}</ul>` : ''}`
    : '<p class="meta">No run under way.</p>';
}
// what finished since it was looked at: the builds in words, the runs by study, each a link
function finHtml() {
  const f = finished[open], titles = (data && data.titles) || {};
  if (!f || !f.length) return '';
  return `<p class="meta fin">Finished since you last looked: ${open === 'builds' ? esc(f) : f.map(([name, ok, bad]) =>
    `<a href="${esc(formatRoute({view: 'runs', study: name}))}">${esc(titles[name] || name)}</a>${ok ? ` ✓ ${ok}` : ''}${bad ? ` ✕ ${bad}` : ''}`).join(', ')}</p>`;
}
function draw({poll = false} = {}) {
  const p = panel(), b = numBtn(open);
  if (!p || !b) return;
  const what = open === 'builds' ? 'Builds' : 'Runs';
  p.setAttribute('aria-label', `${what} under way`);
  const html = `<h4>${what} under way</h4>${activeHtml()}${finHtml()}`;
  paint(p, html, {poll});  // (a link in focus stays so)
  // (under its number, kept on the screen)
  const r = b.getBoundingClientRect();
  p.style.top = `${Math.round(r.bottom + 6)}px`;
  p.style.left = `${Math.round(Math.max(8, Math.min(r.left, innerWidth - p.offsetWidth - 8)))}px`;
}
// (asked one at a time; asked meanwhile: once more after)
async function askActive() {
  if (activeAsked) { again = true; return; }
  activeAsked = true;
  try { data = await api('/api/active'); err = null; } catch (e) { err = e; }
  activeAsked = false;
  if (open) draw({poll: true});
  if (again && open) { again = false; askActive(); }
}
// with each state (nav.js renderNav): what finished since it was looked at, for each tab (HTML); the open list anew
export function renderUnder(fin) {
  finished = fin;
  if (!open) return;
  draw({poll: true}); askActive();
}
function show(id) {
  if (open && open !== id) closeList();
  open = id;
  const p = panel();
  numBtn(id).after(p);  // (Tab goes on from the number into the list)
  p.hidden = false;
  numBtn(id).setAttribute('aria-expanded', 'true');
  draw(); askActive();
}
function closeList(focus = false) {
  if (!open) return;
  const b = numBtn(open);
  open = null; again = false;
  panel().hidden = true;
  b.setAttribute('aria-expanded', 'false');
  if (focus) b.focus({preventScroll: true});
}
export function wireUnder() {
  const p = document.createElement('div');
  Object.assign(p, {id: 'under', className: 'under', hidden: true});
  p.setAttribute('role', 'region');
  $('#nact-builds').after(p);
  for (const id of ['builds', 'run']) numBtn(id).addEventListener('click', () => open === id ? closeList() : show(id));
  // (a link in it taken: closed, the focus on its number till what it opens takes it)
  p.addEventListener('click', ev => { if (ev.target.closest('a[href]')) closeList(true); });
  document.addEventListener('click', ev => {  // (a click outside it and its number: closed)
    if (open && !p.contains(ev.target) && !numBtn(open).contains(ev.target)) closeList();
  }, true);
  document.addEventListener('keydown', ev => {  // (Escape: closed, before anything else; the focus back on its number if it was there)
    if (ev.key !== 'Escape' || !open) return;
    ev.stopPropagation(); ev.preventDefault();
    closeList(p.contains(document.activeElement) || document.activeElement === numBtn(open));
  }, true);
  window.addEventListener('resize', () => { if (open) draw(); });
}
