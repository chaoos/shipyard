// The header's phone: a QR code that opens shipyard on a phone, signed in (one phone per code, for two minutes), and the
// phones signed in, each removed by a click (web_phones.py)
import {openDialog} from './lib/widgets.js';
import {$, agoT, api, closeBtn, esc} from './lib/util.js';

let qrShown = null;  // (the id of the code in sight; null: none, or it is over)

// the code, or why there is none; box: [data-qr]
async function newCode(dl) {
  const box = dl.querySelector('[data-qr]'), had = box.contains(document.activeElement);
  qrShown = null;
  let c;
  try { c = await api('/api/phone/code', {}); } catch (e) {
    c = {why: e.status === 404 ? 'The shipyard serve that runs is one of before this: stop it and start it again.' : e.message};
  }
  if (!dl.isConnected) return;
  box.innerHTML = c.why ? `<div class="banner warn" role="alert">${esc(c.why)}${c.command ? `<div class="row" style="margin-top:8px"><code>${esc(c.command)}</code> <button type="button" class="small" data-copy="${esc(c.command)}" title="Copy the command to the clipboard">Copy</button></div>` : ''}</div>
      <p><button type="button" data-qr-new>Try again</button></p>`
    : `<div class="qrpic">${c.svg}</div><div><p>Scan it with the phone's camera, open the link, press <b>Open shipyard</b>. Tailscale must be switched on there.</p>
      <p class="qrlink"><code>${esc(new URL(c.url).host)}</code> <button type="button" class="small" data-copy="${esc(c.url)}" title="Copy the whole link${c.id ? ', with its code' : ''}">Copy link</button></p>
      <p data-qr-say>${c.id ? 'Good for one phone and 2 minutes.' : 'shipyard runs without a token: every device of yours that opens it is in.'}</p>
      <p><button type="button" data-qr-new hidden>New code</button></p></div>`;
  if (had) (box.querySelector('[data-qr-new]:not([hidden])') || dl.querySelector('[data-close]')).focus();
  qrShown = c.id || null;
}
// what became of the code (used, its time over), said once: its picture faded, a new one offered
function codeOver(dl, state, phone) {
  qrShown = null;
  const say = dl.querySelector('[data-qr-say]');
  say.innerHTML = state === 'used' ? `<b class="ok">✓ Signed in: ${esc(phone)}</b>` : 'Its time is over.';
  dl.querySelector('.qrpic').classList.add('over');
  const b = dl.querySelector('[data-qr-new]');
  b.hidden = false; b.textContent = state === 'used' ? 'Code for another phone' : 'New code';
}
const phoneListHtml = phones => phones.length ? `<h5>Signed in</h5><ul class="qrlist">${phones.map(p => `<li><span><b>${esc(p.name)}</b>${p.here ? ' (this one)' : ''}
    <span class="meta">since ${agoT(p.at)}, last seen ${agoT(p.seen)}</span></span> <button type="button" class="small danger" data-phone-out="${p.id}"${p.here ? ' data-here' : ''} data-name="${esc(p.name)}" title="Sign it out at once">Remove</button></li>`).join('')}</ul>` : '';
let listed = '';
async function look(dl) {  // (the phones, and what became of the code shown)
  const code = qrShown;
  let a;
  try { a = await api('/api/phones' + (code ? `?code=${code}` : '')); } catch { return; }  // (no answer: the header says so; asked again)
  if (!dl.isConnected) return;
  const box = dl.querySelector('[data-phones]'), html = phoneListHtml(a.phones);
  const key = JSON.stringify(a.phones.map(p => [p.id, p.name, p.at, p.seen, p.here]));
  if (key !== listed) {  // (its ages: as of when it was drawn; the focus on a button there kept)
    const id = box.contains(document.activeElement) && document.activeElement.dataset.phoneOut;
    box.innerHTML = html; listed = key;
    if (id) (box.querySelector(`[data-phone-out="${id}"]`) || dl.querySelector('[data-close]')).focus();
  }
  if (code && code === qrShown && a.code.state !== 'waiting') codeOver(dl, a.code.state, a.code.phone);
}
function openPhones() {
  const dl = openDialog(`<div class="row"><h4 style="margin:0">Open on a phone</h4><span style="margin-left:auto">${closeBtn('data-close', 'Close', '', 'Close (Esc)')}</span></div>
    <div class="qrbox" data-qr role="status" aria-atomic="false"><p class="meta pulse">asking Tailscale for the address…</p></div><div data-phones></div><p class="err" data-phone-err role="alert"></p>`, {id: 'phones-dlg'});
  listed = '';
  newCode(dl);
  look(dl);
  const t = setInterval(() => { if (!document.hidden) look(dl); }, 1500);
  dl.addEventListener('close', () => { clearInterval(t); qrShown = null; });
  dl.addEventListener('click', async e => {
    const b = e.target.closest('button');
    if (!b) return;
    if ('close' in b.dataset) return dl.close();
    if ('qrNew' in b.dataset) { b.disabled = true; return newCode(dl); }
    if (b.dataset.phoneOut && confirm(`Sign out ${b.dataset.name}? It needs a new code to open shipyard again.`)) {
      const say = dl.querySelector('[data-phone-err]'), here = 'here' in b.dataset;
      say.textContent = '';
      try { await api(`/api/phone/${b.dataset.phoneOut}/remove`, {}); } catch (err) {
        if (err.status !== 404 && !(here && err.status === 401)) { say.textContent = `${b.dataset.name} is still signed in: ${err.message}`; return; }  // (404, of this one 401: gone already)
      }
      if (here) dl.close(); else look(dl);  // (this one: the header says it is signed out)
    }
  });
}
export function wirePhones() { $('#phone-open').addEventListener('click', openPhones); }
