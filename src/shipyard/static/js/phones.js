// The header's phone (and Settings'): a QR code that opens shipyard on a phone (one phone per code, for two minutes), the number that phone then
// shows, typed here to let it in, and the phones signed in, each removed by a click (web_phones.py)
import {openDialog} from './lib/widgets.js';
import {$, agoT, api, closeBtn, esc} from './lib/util.js';

let qrShown = null;  // (the id of the code in sight; null: none, or it is over)
let qrTaken = false;  // (it was scanned: its phone waits for its number to be typed)

// the code, or why there is none; box: [data-qr]
async function newCode(dl) {
  const box = dl.querySelector('[data-qr]'), had = box.contains(document.activeElement);
  qrShown = null; qrTaken = false;
  let c;
  try { c = await api('/api/phone/code', {}); } catch (e) {
    c = {why: e.status === 404 ? 'The shipyard serve that runs is one of before this: stop it and start it again.' : e.message};
  }
  if (!dl.isConnected) return;
  box.innerHTML = c.why ? `<div class="banner warn" role="alert">${esc(c.why)}${c.command ? `<div class="row" style="margin-top:8px"><code>${esc(c.command)}</code> <button type="button" class="small" data-copy="${esc(c.command)}" title="Copy the command to the clipboard">Copy</button></div>` : ''}</div>
      <p><button type="button" data-qr-new>Try again</button></p>`
    : `<div class="qrpic">${c.svg}</div><div><p>Scan it with the phone's camera, open the link, press <b>Open shipyard</b>, then type here the number the phone shows. Tailscale must be switched on there.</p>
      <p class="qrlink"><code>${esc(new URL(c.url).host)}</code> <button type="button" class="small" data-copy="${esc(c.url)}" title="Copy the whole link${c.id ? ', with its code' : ''}">Copy link</button></p>
      <p data-qr-say>${c.id ? 'Good for one phone and 2 minutes.' : 'shipyard runs without a token: every device of yours that opens it is in.'}</p>
      <p><button type="button" data-qr-new hidden>New code</button></p></div>`;
  if (had) (box.querySelector('[data-qr-new]:not([hidden])') || dl.querySelector('[data-close]')).focus();
  qrShown = c.id || null;
}
// what became of the code (scanned; then used, its time over, too many wrong numbers), said once: its picture faded, a new one offered
function codeNews(dl, {state, scanned, phone}) {
  if (state === 'waiting' && (!scanned || qrTaken)) return;
  if (scanned) qrTaken = true; else qrShown = null;
  dl.querySelector('[data-qr-say]').innerHTML = state === 'used' ? `<b class="ok">✓ Signed in: ${esc(phone)}</b>`
    : scanned ? `Scanned: ${esc(scanned)}. If your phone shows no number, another one was first: take a new code.`
    : state === 'wrong' ? 'Too many wrong numbers: begin again with a new code.' : 'Its time is over.';
  dl.querySelector('.qrpic').classList.add('over');
  const b = dl.querySelector('[data-qr-new]');
  b.hidden = false; b.textContent = state === 'used' ? 'Code for another phone' : 'New code';
}
// the phones that wait: a field for the number of one (its label alone changes as others come and go: what is typed stays). none
// waits any more: why is said (told: beside the code already), the focus on the heading, where an Enter still under way does nothing
function drawWaiting(dl, names, told) {
  const box = dl.querySelector('[data-phone-num]'), focus = document.activeElement;
  if (!names.length) {
    if (!box.firstChild) return;
    const say = dl.querySelector('[data-phone-in]');
    if (!told && !say.textContent) sayIn(dl, box.querySelector('.err').textContent || 'No phone waits any more. One that is not in: begin again on it.', true);
    if (box.contains(focus)) dl.querySelector('h4').focus();
    box.replaceChildren();
    return;
  }
  if (!box.firstChild) {
    box.innerHTML = `<form class="qrnum"><label for="phone-num"></label>
      <span class="row"><input id="phone-num" inputmode="numeric" autocomplete="off" spellcheck="false" maxlength="9" placeholder="0000"> <button class="primary">Let it in</button></span>
      <p class="err" role="alert"></p></form>`;
    if (!dl.querySelector('[data-phones]').contains(focus)) box.querySelector('input').focus();
  }
  const l = box.querySelector('label'), t = names.length === 1 ? `${names[0]} waits: type the number it shows` : `${names.length} devices wait (${names.join('; ')}): type the number yours shows`;
  if (l.textContent !== t) l.textContent = t;
}
function sayIn(dl, text, err) { const e = dl.querySelector('[data-phone-in]'); e.className = err ? 'err' : 'ok'; e.textContent = text; }
let refused = '';  // (the number sent last, no phone's: not sent again by an Enter after its last digit)
async function sendNumber(dl, form) {
  const f = form.querySelector('input'), b = form.querySelector('button'), number = f.value.replace(/\D/g, ''), say = form.querySelector('.err');
  if (b.disabled || number && number === refused) return;
  if (number.length !== 4) { say.textContent = 'The number has 4 digits.'; f.focus(); return; }
  b.disabled = true; say.textContent = ''; sayIn(dl, '');
  try {
    const {name} = await api('/api/phone/number', {number});
    f.value = '';
    sayIn(dl, `✓ Signed in: ${name}`);
  } catch (e) { say.textContent = e.message; if (e.status === 400) refused = number; f.select(); }
  b.disabled = false;
  look(dl);
}
export const phoneListHtml = phones => phones.length ? `<h5>Signed in</h5><ul class="qrlist">${phones.map(p => `<li><span><b>${esc(p.name)}</b>${p.here ? ' (this one)' : ''}
    <span class="meta">since ${agoT(p.at)}, last seen ${agoT(p.seen)}${p.told ? ', notifications on' : ''}</span></span> <button type="button" class="small danger" data-phone-out="${p.id}"${p.here ? ' data-here' : ''} data-name="${esc(p.name)}" title="Sign it out at once">Remove</button></li>`).join('')}</ul>` : '';
let listed = '';
async function look(dl) {  // (the phones, and what became of the code shown)
  const code = qrShown;
  let a;
  try { a = await api('/api/phones' + (code ? `?code=${code}` : '')); } catch { return; }  // (no answer: the header says so; asked again)
  if (!dl.isConnected) return;
  const box = dl.querySelector('[data-phones]'), html = phoneListHtml(a.phones);
  const key = JSON.stringify(a.phones.map(p => [p.id, p.name, p.at, p.seen, p.here, p.told]));
  if (key !== listed) {  // (its ages: as of when it was drawn; the focus on a button there kept)
    const id = box.contains(document.activeElement) && document.activeElement.dataset.phoneOut;
    box.innerHTML = html; listed = key;
    if (id) (box.querySelector(`[data-phone-out="${id}"]`) || dl.querySelector('[data-close]')).focus();
  }
  const told = !!code && code === qrShown && a.code.state !== 'waiting';  // (beside the code, what became of it)
  if (code && code === qrShown) codeNews(dl, a.code);
  if (told) sayIn(dl, '');
  drawWaiting(dl, (a.waiting || []).map(w => w.name), told);  // (none said: by a server of before)
}
function openPhones() {
  const dl = openDialog(`<div class="row"><h4 style="margin:0" tabindex="-1">Open on a phone</h4><span style="margin-left:auto">${closeBtn('data-close', 'Close', '', 'Close (Esc)')}</span></div>
    <div class="qrbox" data-qr role="status" aria-atomic="false"><p class="meta pulse">asking Tailscale for the address…</p></div><div data-phone-num></div><p class="ok" data-phone-in role="status"></p><div data-phones></div><p class="err" data-phone-err role="alert"></p>`, {id: 'phones-dlg'});
  listed = refused = '';
  newCode(dl);
  look(dl);
  const t = setInterval(() => { if (!document.hidden) look(dl); }, 1500);
  dl.addEventListener('close', () => { clearInterval(t); qrShown = null; document.dispatchEvent(new Event('phoneschange')); });
  dl.addEventListener('submit', e => { e.preventDefault(); sendNumber(dl, e.target); });
  dl.addEventListener('input', e => {
    if (e.target.id !== 'phone-num') return;
    refused = '';
    if (e.target.value.replace(/\D/g, '').length === 4) sendNumber(dl, e.target.form);  // (all of it: no button to press)
  });
  dl.addEventListener('click', async e => {
    const b = e.target.closest('button');
    if (!b) return;
    if ('close' in b.dataset) return dl.close();
    if ('qrNew' in b.dataset) { b.disabled = true; return newCode(dl); }
    if (b.dataset.phoneOut && await signOut(b, dl.querySelector('[data-phone-err]'))) { if ('here' in b.dataset) dl.close(); else look(dl); }  // (this one: the header says it is signed out)
  });
}
// Remove beside a phone (here and in Settings), asked first; say: where it is said that it failed. Whether it is signed out
export async function signOut(b, say) {
  if (!confirm(`Sign out ${b.dataset.name}? It has to be let in again to open shipyard.`)) return false;
  say.textContent = '';
  try { await api(`/api/phone/${b.dataset.phoneOut}/remove`, {}); } catch (err) {
    if (err.status !== 404 && !('here' in b.dataset && err.status === 401)) { say.textContent = `${b.dataset.name} is still signed in: ${err.message}`; return false; }  // (404, of this one 401: gone already)
  }
  return true;
}
export function wirePhones() { document.addEventListener('click', ev => { if (ev.target.closest('#phone-open, [data-phone-open]')) openPhones(); }); }
