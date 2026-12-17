// What a view loads, the same way everywhere (runList, cfgData, …): null or undefined while it is loading (not fetched
// yet); {failed: ApiError} when it could not (its message and status kept; 404: not there); else the data, maybe empty.
// A loader's catch sets {failed: e}, not null and not the data of before. placeholder() is what such a view shows instead
// of its data: loading…, the failure (with Retry), or the empty text (with the next step).
import {mT} from './names.js';
import {esc, fmtSecs} from './util.js';
export const isFailed = x => !!x && x.failed instanceof Error;
export const loadingHtml = (what = '') => `<p class="meta pulse" role="status">loading${what ? ' ' + esc(what) : ''}…</p>`;
export function failedHtml(e, retryKey, {missing} = {}) {  // (missing: html said when it is not there, 404)
  return `<div class="banner err" role="alert">${esc(e.message)}${retryKey && e.status !== 404 ? ` <button class="small" data-retry="${esc(retryKey)}">Retry</button>` : ''}${e.status === 404 && missing || ''}</div>`;
}
const emptyHtml = (text, next = '') => `<div class="nodata"><p class="meta">${text}</p>${next}</div>`;  // (text: html)
// null: draw the data. empty: html when isEmpty(x) (next: what to do then); retry: the key of the loader (onRetry)
export function placeholder(x, {empty = '', next = '', isEmpty, retry, missing} = {}) {
  if (x == null) return loadingHtml();
  if (isFailed(x)) return failedHtml(x.failed, retry, {missing});
  if (isEmpty && isEmpty(x)) return emptyHtml(empty, next);
  return null;
}
const retries = {};  // {key: the loader that Retry calls again}
export function onRetry(key, fn) { retries[key] = fn; }
export function wireRetry() {
  document.addEventListener('click', async ev => {
    const b = ev.target.closest('[data-retry]'), fn = b && retries[b.dataset.retry];
    if (!fn || b.disabled) return;
    b.disabled = true; b.classList.add('busy');
    try { await fn(); } finally { b.disabled = false; b.classList.remove('busy'); }
  });
}
// What waits for a machine (lib/util.js api: asked in the background): whom it asks, for how long (the data-since timer)
export const askingHtml = (on, since) => `<p class="meta pulse asking" role="status">asking ${on ? esc(mT(on)) : 'the machines'}… <span data-since="${since}">${fmtSecs(Date.now() / 1000 - since)}</span></p>`;
// An error of what asked a machine: one that did not answer says when, and when it is asked again (left alone till then)
export function noAnswerText(e) {
  const d = (e && e.data) || {}, hm = t => new Date(t * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'}), m = d.on ? mT(d.on) : '';
  if (!d.again_at) return e.message;
  return `${/^no answer within /.test(d.error) ? d.error.replace('no answer', `no answer from ${m}`) : `${m}: ${d.error}`} (${hm(d.at)}): asked again at ${hm(d.again_at)}`;
}
export const noAnswerHtml = (e, retryKey) => `<div class="banner err" role="alert">${esc(noAnswerText(e))} <button class="small" data-retry="${esc(retryKey)}">Retry now</button></div>`;
