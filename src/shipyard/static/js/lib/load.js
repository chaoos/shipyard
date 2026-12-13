// What a view loads, the same way everywhere (runList, cfgData, …): null or undefined while it is loading (not fetched
// yet); {failed: ApiError} when it could not (its message and status kept; 404: not there); else the data, maybe empty.
// A loader's catch sets {failed: e}, not null and not the data of before. placeholder() is what such a view shows instead
// of its data: loading…, the failure (with Retry), or the empty text (with the next step).
import {esc} from './util.js';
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
