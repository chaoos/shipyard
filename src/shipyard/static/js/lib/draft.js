// The draft check of an editor: one draft call per edit. kick() after each edit (debounced, ms), now() at once; a body
// as last sent is not sent again (apply gets the answer it had); a newer one aborts the request in flight, and an older
// answer is never applied. body() null: nothing to check (no editor); it throws: apply({fail}) with its message, as a
// request that got no answer. Not sent while the page is hidden: once it is shown again.
import {unpressed} from './paint.js';
import {api} from './util.js';
export function drafter({url, body, apply, ms = 500}) {
  let timer = 0, seq = 0, ctl = null, flying = null, last = null, waiting = false;
  const hidden = () => typeof document !== 'undefined' && document.hidden;
  function shown() { if (!hidden()) { document.removeEventListener('visibilitychange', shown); if (waiting) { waiting = false; send(); } } }
  async function send() {
    clearTimeout(timer); timer = 0;
    let b, u;
    try { b = body(); if (b == null) return; u = url(); } catch (e) { cancel(); apply({fail: e.message}, null); return; }
    if (hidden()) { if (!waiting) { waiting = true; document.addEventListener('visibilitychange', shown); } return; }
    const key = u + ' ' + JSON.stringify(b);
    if (flying === key) return;  // (on its way)
    if (last && last.key === key) { drop(); apply(last.result, last.body); return; }  // (one on its way: of a body no longer there)
    drop();
    const n = seq, c = ctl = new AbortController();
    flying = key;
    let r;
    try { r = await api(u, b, {signal: c.signal}); } catch (e) {
      if (e.name === 'AbortError' || n !== seq) return;
      r = {fail: e.message, status: e.status, data: e.data};
    }
    if (n !== seq) return;  // (an older one's)
    ctl = null; flying = null;
    if (!r.fail) last = {key, body: b, result: r};
    apply(r, b);
  }
  function drop() { seq++; if (ctl) ctl.abort(); ctl = null; flying = null; }  // (the one on its way: never applied)
  function cancel() {  // (nothing on its way applied; the next one sent anew)
    clearTimeout(timer); timer = 0; waiting = false; drop(); last = null;
  }
  return {
    kick() { clearTimeout(timer); timer = setTimeout(() => unpressed(send), ms); },
    now: send, cancel,
    get last() { return last; },  // ({key, body, result}: the last answer, and the body it was for)
  };
}
