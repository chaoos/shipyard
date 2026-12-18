// A run's history in its view: the line of when (queued · submitted · ended …) with a caret; open, below it each state it
// went through with its time, and what was done with it (GET /api/run/ID/history), the first on top. Open or closed for all
// runs (app.runHist); loaded once opened, anew when the run changed (histKey), the last known shown meanwhile
import {app} from '../app.js';
import {api, esc, fmtWhen, fmtWhenS, foldBtn} from '../lib/util.js';
import {mixedSteps} from './facts.js';
import {fetchedText} from './fetch.js';
import {mixedBadge, renderRunInnerKeep} from './view.js';
// what makes the history another: its state, copied back, fetched, counted, accepted
const histKey = x => JSON.stringify([x.id, x.state, x.copied_at, x.fetched && x.fetched.at, x.counts, x.off, x.aside, x.accepted && x.accepted.at, x.dir_gone, x.assumed]);
// when what happened to it, in one line
const whenLine = x => [...[['queued', x.queued], ['submitted', x.submitted], ['started', x.started], ['ended', x.finished], ['copied back', x.copied_at]].filter(([, t]) => t).map(([k, t]) => `${k} ${fmtWhen(t)}`),
  esc(fetchedText(x)), x.accepted ? `accepted as current ${fmtWhen(x.accepted.at)}` : ''].filter(Boolean);
async function loadHistory(x) {
  const key = histKey(x), H = app.runHistOf && app.runHistOf.id === x.id ? app.runHistOf : (app.runHistOf = {id: x.id});
  if (H.busy === key || H.key === key) return;
  H.busy = key;
  try { const d = await api(`/api/run/${x.id}/history`); Object.assign(H, {events: d.events, err: null, key}); }
  catch (e) { Object.assign(H, {err: e.message || String(e), key}); }
  finally { if (H.busy === key) H.busy = null; }
  if (app.runHistOf === H && app.runPick === x.id) renderRunInnerKeep({poll: true});
}
const late = e => e.seen && e.at && e.seen - e.at > 60 ? ` <span class="meta" title="when shipyard saw it: as the machine told it, later">(seen ${esc(fmtWhenS(e.seen))})</span>` : '';
// (its end, of a run some of whose steps failed, not all: 'partially completed', as its state's badge, (what it said))
const histRow = (e, x, mixed) => `<tr class="${e.known ? '' : 'meta'} h-${esc(e.what.replace(/\W+/g, '-'))}${e === mixed ? ' mixed' : ''}"><td class="when">${esc(fmtWhenS(e.at))}</td><td>${e === mixed ? `${mixedBadge(x)} (${esc(e.say)})` : esc(e.say)}${late(e)}</td></tr>`;
// the line, its caret, and (open) the list
export function historyHtml(x) {
  const h = whenLine(x), open = !!app.runHist;
  if (!h.length) return '';
  const H = app.runHistOf && app.runHistOf.id === x.id ? app.runHistOf : null, stale = !H || H.key !== histKey(x);
  if (open && stale && !(H && H.busy)) setTimeout(() => loadHistory(x));
  const kept = H && H.events ? H.events.filter(e => !e.known).length : 0;
  const mixed = H && H.events && mixedSteps(x) ? H.events.findLast(e => e.what === x.state) : null;
  const list = !open ? '' : H && H.err && !stale ? `<div class="banner err" style="margin:4px 0">${esc(H.err)}</div>`
    : H && H.events ? `<table class="runtl${stale ? ' pulse' : ''}" aria-label="its history">${kept ? `<tr class="meta"><td colspan="2">of before, shipyard kept its times only, not each state:</td></tr>` : ''}${H.events.map(e => histRow(e, x, mixed)).join('')}</table>`
    : '<p class="meta pulse runtl-wait">loading…</p>';
  return `<div class="row runhistrow"><a class="jcaret" ${foldBtn(open, 'its history')} data-runhist title="${open ? 'Close its history' : 'Its history: each state it went through, with its time, and what was done with it'}">${open ? '▾' : '▸'}</a><div class="meta runhist">${h.join(' · ')}</div></div>${list}`;
}
