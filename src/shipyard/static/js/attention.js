// Activity's Needs attention (GET /api/attention): what failed, what is done and not looked at, outdated runs, files to fetch,
// Verify where runs wait, machines not connected, runs pending long, a machine's failed test; each with what deals with it
// (Open, Try again, Log, Plan, Fetch…, Verify, Connect, Test again) and Dismiss (hidden until it changes). Worked out by the
// server, gone by itself once dealt with; looked at (a study's Runs view with a Try or Run in sight, a build's log, Open) and
// dismissed are the server's: the same in every browser
import {renderActivity} from './activity.js';
import {app} from './app.js';
import {formatRoute, parseRoute} from './lib/route.js';
import {toast, toastError} from './lib/toast.js';
import {$, agoT, api, asBtn, closeBtn, esc, ico} from './lib/util.js';
import {openDialog} from './lib/widgets.js';
import {state} from './live.js';
import {go, view} from './nav.js';
import {verifyGate} from './runs/verify.js';
import {ptAsked} from './points/cmdbar.js';

let attn = null, attnErr = null, attnAsked = false, attnAgain = false, showGone = false;
const folded = new Set();  // (the items folded out: the builds done)
const ICON_OF = {failed: 'study', done: 'study', stuck: 'study', verify: 'study', outdated: 'study', fetch: 'study', build: 'code', builds: 'builds', machine: 'machine', test: 'machine'};
const byItem = key => ((attn && attn.items) || []).find(x => x.item === key);

// one item: what it is about (its title of now), what it says, when; its buttons, Dismiss (or Show again); the builds done folded
function itemHtml(x) {
  const about = x.title ? `<span class="evabout">${ico(ICON_OF[x.kind] || 'activity')}${esc(x.title)}:</span> ` : `<span class="evabout">${ico(ICON_OF[x.kind] || 'activity')}</span>`;
  const acts = x.acts.map(a => `<button type="button" class="small" data-attn="${a.act}" title="${esc(actTip(x, a.act))}">${esc(a.label)}</button>`).join('');
  const off = x.dismissed ? `<button type="button" class="small" data-attnback title="In the list again">Show again</button>`
    : closeBtn('data-attnoff', 'Dismiss', 'small', 'Dismiss: hidden until it changes (in every browser)');
  const fold = x.kind === 'builds' ? `<a${asBtn()} data-attnfold aria-expanded="${folded.has(x.item)}" title="Each of them">${folded.has(x.item) ? 'fewer' : 'which'}</a>` : '';
  const list = x.kind === 'builds' && folded.has(x.item) ? `<ul class="attnb">${x.builds.map(b => `<li><a href="${esc(formatRoute({view: 'builds', build: b.id}))}" data-attnbuild="${b.id}" title="Its log (looked at then)">${esc(b.text)}</a> <span class="meta">${agoT(b.at)}</span></li>`).join('')}</ul>` : '';
  return `<li class="attn${x.red ? ' red' : ''}${x.dismissed ? ' gone' : ''}" data-item="${esc(x.item)}"><span class="evmark" aria-hidden="true">${x.red ? '!' : x.kind === 'done' || x.kind === 'builds' ? '✓' : '•'}</span>`
    + `<span class="evs">${about}${esc(x.text)} <span class="meta">${agoT(x.at)}</span> ${fold}</span><span class="attnacts">${acts}${off}</span>${list}</li>`;
}
function actTip(x, act) {
  return {open: 'Its runs (looked at then)', again: 'Each run that failed once more: a new Try (the runs there are stay)', log: 'Its log', plan: "The study's runs: the outdated ones say what changed",
    fetch: 'What is missing and whether it is on the machine, then Fetch', verify: "The study's tab Verify", connect: `Connect ${x.title} (one that asks for a password or MFA: shipyard connect in a terminal)`,
    test: "The machine's tab Test", looked: 'All of them looked at: out of this list'}[act] || '';
}
// the section's body; '' of nothing; the number in its heading
export function attnHtml() {
  if (attnErr) return `<p class="bad">${esc(attnErr.message)}</p>`;
  if (!attn) return '<p class="meta pulse" role="status">loading…</p>';
  const shown = attn.items.filter(x => !x.dismissed), gone = attn.items.filter(x => x.dismissed);
  const unknown = attn.unknown.length ? `<p class="meta">${esc(attn.unknown.map(n => `study ${n}`).join(', '))}: not worked out yet</p>` : '';
  return (shown.length ? `<ul class="evlog attnl">${shown.map(itemHtml).join('')}</ul>` : '<p class="meta">Nothing needs you.</p>') + unknown
    + (gone.length ? `<p><a${asBtn()} data-attngone aria-expanded="${showGone}" title="Those dismissed: each back once it changes">${gone.length} dismissed</a>${showGone && gone.length > 1 ? ` · <a${asBtn()} data-attnall>Show all again</a>` : ''}</p>` : '')
    + (showGone && gone.length ? `<ul class="evlog attnl">${gone.map(itemHtml).join('')}</ul>` : '');
}
// asked when Activity is shown, and again when the state says it changed (stamp)
export async function askAttn(force = false) {
  if (!force && attn && state && state.attention && state.attention.stamp === attn.stamp) return;
  if (attnAsked) { attnAgain = true; return; }
  attnAsked = true;
  try { attn = await api('/api/attention?dismissed=1'); attnErr = null; } catch (e) { attnErr = e; }
  attnAsked = false;
  attnDrawn();
  if (attnAgain && view === 'activity') { attnAgain = false; askAttn(true); }
}
const attnDrawn = (poll = true) => renderActivity({poll});

const builtSeen = new Set();  // (the builds whose log this page said it showed)
// Batches and builds looked at: said to the server (only those that ended count there); off: not any more (Mark as unread)
export function lookedAt(batches = [], builds = [], off = false) {
  if (off) for (const id of builds) builtSeen.delete(id);
  return batches.length || builds.length ? api('/api/activity/looked', {batches, builds, ...(off ? {off: true} : {})}).catch(() => null) : Promise.resolve(null);
}
let lookedRun = '';  // (a study's Runs view: said once per what it shows and what needs attention)
// (nav.js, after each state) the study open in Runs, visible: the Try or Run chosen, or with none all of its, looked at
export function lookShown() {
  if (document.hidden || view !== 'run' || !app.runSel || app.runTab !== 'runs' || !state || !state.attention) return;
  if (!(state.attention.of.study || {})[app.runSel]) return;
  const d = app.runData;
  if (!d || d.name !== app.runSel || !d.batches) return;
  const ids = app.runBatch != null ? [app.runBatch] : d.batches.map(b => b.id), key = `${app.runSel}:${ids.join(',')}:${state.attention.stamp}`;
  if (key === lookedRun) return;
  lookedRun = key;
  lookedAt(ids);
}
// (builds/detail.js) a build's log shown: looked at, once per build and page
export function lookBuild(b) {
  if (!b || document.hidden || !['done', 'failed', 'cancelled', 'lost', 'skipped'].includes(b.state) || builtSeen.has(b.id)) return;
  builtSeen.add(b.id);
  lookedAt([], [b.id]);
}

// Try again: the runs that failed, each once more, a new Try (asks first; a machine not verified: asked too)
async function tryAgain(x) {
  const n = x.runs.length;
  const ok = await new Promise(res => {
    const dl = openDialog(`<form method="dialog"><h4>Try again</h4><p>${esc(x.title)}: ${esc(x.text)}</p>
      <p>${n === 1 ? 'The run that failed once more: one run of its point on its machine' : `The ${n} runs that failed once more: each one run of its point on its machine`}, as the study is now, a new Try. The runs there are stay.</p>
      <div class="row" style="justify-content:flex-end;margin-top:14px"><button value="no">Cancel</button><button value="ok" class="primary">Try again</button></div></form>`);
    dl.addEventListener('close', () => res(dl.returnValue === 'ok'));
  });
  if (!ok || !(await verifyGate(x.on, x.study))) return;
  lookedAt([x.batch]);  // (dealt with here: not again as done, not looked at)
  try {
    const r = await api(`/api/study/${encodeURIComponent(x.study)}/submit`, {mode: 'again', runs: x.runs});
    toast(`${r.runs} run(s) queued${r.batch ? ` (#${r.batch})` : ''}${r.builds && r.builds.length ? `, ${r.builds.length} build job(s)` : ''}${r.skipped ? `, ${r.skipped} skipped (problems)` : ''}`);
  } catch (e) { toastError(e); }
  askAttn(true);
}
export async function attnAct(x, what, b) {  // (the Overview's too: runs/events.js)
  const route = () => go(parseRoute(x.href));
  if (x.points && ['open', 'rerun', 'plan', 'fetch'].includes(what)) {  // (a study of data points: Data points, those repeats chosen; Rerun…, Fetch then)
    if (what === 'open' && x.batch != null) lookedAt([x.batch]);
    app.ptAsk = {study: x.study, attempts: what === 'plan' ? null : x.runs || null, collect: x.batch ?? null, states: what === 'plan' ? ['outdated'] : null,
      act: what === 'rerun' ? 'rerun' : what === 'fetch' ? 'fetch' : null};
    go({view: 'runs', study: x.study, tab: 'points'});
    return ptAsked();  // (its data points known already: at once)
  }
  if (what === 'open') { if (x.batch != null) lookedAt([x.batch]); return route(); }
  if (what === 'log') { lookedAt([], x.builds); return route(); }
  if (what === 'plan' || what === 'verify' || what === 'test') return route();
  if (what === 'again') return tryAgain(x);
  if (what === 'fetch') { app.runFetchAsk = {study: x.study, ids: x.runs, at: Date.now()}; return go({view: 'runs', study: x.study, tab: 'runs'}); }
  if (what === 'looked') { b.classList.add('busy'); await lookedAt([], x.builds.map(y => y.id)); return askAttn(true); }
  if (what === 'connect') {
    b.classList.add('busy');
    try { const r = await api(`/api/machine/${encodeURIComponent(x.machine)}/connect`, {}); toast(r.output, 6000); }
    catch (e) { toastError(e, `${x.title} not connected (one that asks for a password or MFA: ${x.cmd} in a terminal): `); }
    b.classList.remove('busy');
    return askAttn(true);
  }
}
export function wireAttention() {
  $('#act-attn-h').insertAdjacentHTML('afterbegin', ico('alert'));
  $('#act-attn').addEventListener('click', async ev => {
    const li = ev.target.closest('li[data-item]'), x = li && byItem(li.dataset.item), t = ev.target;
    if (t.closest('[data-attngone]')) { showGone = !showGone; return attnDrawn(false); }
    if (t.closest('[data-attnall]')) { try { await api('/api/attention/undismiss', {}); } catch (e) { toastError(e); } return askAttn(true); }
    if (!x) return;
    const b = t.closest('button');
    if (t.closest('[data-attnfold]')) { if (folded.has(x.item)) folded.delete(x.item); else folded.add(x.item); return attnDrawn(false); }
    if (t.closest('[data-attnbuild]')) return lookedAt([], [+t.closest('[data-attnbuild]').dataset.attnbuild]);  // (the link goes on)
    if (t.closest('[data-attnoff]') || t.closest('[data-attnback]')) {
      b.classList.add('busy');
      try { await api(`/api/attention/${t.closest('[data-attnoff]') ? 'dismiss' : 'undismiss'}`, {item: x.item, sig: x.sig}); } catch (e) { toastError(e); }
      return askAttn(true);
    }
    const a = t.closest('[data-attn]');
    if (a) attnAct(x, a.dataset.attn, a);
  });
}
