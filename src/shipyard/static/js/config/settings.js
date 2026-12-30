// Configuration: Settings (#/config/settings): shipyard itself, no machine or code: the theme, the notifications (on or off, which kinds of
// news), the phones signed in, how logs are shown, after how long pending is long. Each is kept as it is changed: in this
// browser (a phone's kinds of news: with the phone, push.py), or by the server for all of them (said there)
import {app} from '../app.js';
import {failedHtml} from '../lib/load.js';
import {logChoiceHtml} from '../lib/log.js';
import {paint} from '../lib/paint.js';
import {oneWindow} from '../lib/phone.js';
import {$, api, esc, fileHtml, ico} from '../lib/util.js';
import {connLost, outage} from '../live.js';
import {setTheme, theme, view} from '../nav.js';
import {noteKinds, notifyHtml, notifyOn, setNoteKinds} from '../notify.js';
import {phoneListHtml, signOut} from '../phones.js';
import {pushHtml, pushKinds, pushOn, setPushKinds} from '../push.js';

const THEME_SAID = {auto: 'as the system', light: 'light', dark: 'dark'};
// what the page's tables and boxes remember in this browser (none of what is chosen on this page)
const REMEMBERED = ['sorts', 'points', 'matrix', 'histshow', 'helpOpen', 'cmdw'].map(k => `shipyard.${k}`);
let shipSet = null, setPhones = null, setErr = {}, setHours = null;  // (GET /api/settings, or {failed}; the phones signed in; {part: what went wrong there}; the hours typed, not saved)
const settingsShown = () => view === 'config' && app.cfgPage === 'settings';

// The page opened: what is known at once, asked anew. again: the server is back (what is typed stays)
export async function settingsOpen(again = false) {
  if (!again) { setErr = {}; setHours = null; settingsRender(); }
  const [a, b] = await Promise.all([api('/api/settings').catch(e => ({failed: e})), api('/api/phones').catch(() => null)]);
  if (a.failed && connLost(a.failed)) outage(a.failed); else shipSet = a;
  if (b) setPhones = b.phones;
  settingsRender({poll: true});
}
// poll: not after the user's own action here; force: what the browser shows is not what is so (a tick not kept)
export function settingsRender({poll = false, force = false} = {}) {
  if (settingsShown()) paint($('#cfg-editor'), settingsHtml(), {poll: poll && !!$('#cfg-settings'), force, again: () => settingsRender()});
}
const focusLost = sel => { const e = document.activeElement; if (!e || e === document.body) $(sel)?.focus(); };  // (what had it is gone or off: by keyboard, on from there)
const setPart = (id, title, where, body) => `<section class="setpart" id="set-${id}"><h4>${title} <span class="meta">${where}</span></h4>${body}${setErr[id] ? `<p class="err" role="alert">${esc(setErr[id])}</p>` : ''}</section>`;
function settingsHtml() {
  const head = `<div class="ehead"><div class="row"><h3>${ico('settings')}Settings</h3></div></div>`;
  const themes = `<div class="checks" role="radiogroup" aria-label="Theme">${Object.entries(THEME_SAID).map(([t, said]) => `<label><input type="radio" name="set-theme" value="${t}" ${theme() === t ? 'checked' : ''}>${said}</label>`).join('')}</div>`;
  const phones = `<p class="row"><button type="button" data-phone-open aria-haspopup="dialog">Open on a phone…</button> <span class="meta">a QR code to scan</span></p>
    <div data-phones>${setPhones === null ? '' : phoneListHtml(setPhones) || '<p class="meta">No phone is signed in.</p>'}</div><p class="err" data-phone-err role="alert"></p>`;
  const d = shipSet && !shipSet.failed ? shipSet : null;
  const server = !shipSet ? '<p class="meta pulse" role="status">loading…</p>' : !d ? failedServer()
    : `<form class="row" data-set-pending><label for="set-hours">Say that attempts are pending for long after</label> <input id="set-hours" type="number" min="1" max="720" step="1" inputmode="numeric" value="${esc(setHours ?? d.pending_hours)}" required> <span>h</span>
        <button class="small">Save</button> <span class="meta">in Needs attention, and as a notification; default ${d.pending_default} h</span></form>
      <p class="help">Its files: the configuration ${fileHtml(d.config)} (where studies go, forges, include: by hand), its database, logs and keys in ${fileHtml(d.state)}.</p>`;
  return `<div class="editor" id="cfg-settings">${head}
    ${setPart('theme', 'Theme', 'this browser', themes)}
    ${setPart('notify', 'Notifications', oneWindow() ? 'this phone' : 'this browser', noticesHtml(d))}
    ${setPart('phones', 'Phones', 'signed in to shipyard', phones)}
    ${setPart('logs', 'Logs', 'this browser', `${logChoiceHtml()}<p class="help">How a log opens; the same choice is over each log (on a phone: <i>View…</i>). Until one is chosen the times are the clock's in a build's log, seconds in what a step printed.</p>`)}
    ${setPart('server', 'Shipyard', 'for every browser and phone', server)}
    ${setPart('page', 'What this browser remembers', 'this browser', `<p class="row"><button type="button" data-set-forget>Forget it</button> <span class="meta">how tables are sorted, the filter of Builds, widths, help folded out: as at first (what is chosen on this page stays)</span></p>`)}
  </div>`;
}
// (404: the page is newer than the server that runs)
const failedServer = () => shipSet.failed.status === 404 ? '<div class="banner warn">The shipyard serve that runs is one of before this page: stop it and start it again.</div>' : failedHtml(shipSet.failed, 'settings');
// the switch (the same as in Activity's head), one to try, and which kinds of news
function noticesHtml(d) {
  const app_ = oneWindow(), on = app_ ? pushOn() : notifyOn(), kinds = app_ ? pushKinds() : noteKinds();
  const sw = app_ ? pushHtml() : notifyHtml();
  const top = `<div class="setswitch">${sw || '<span class="meta">This browser has no notifications.</span>'}${on ? ` <button type="button" class="small" ${app_ ? 'data-push-try' : 'data-notify-try'} title="One now, to see that they come">Show one</button>` : ''}</div>`;
  if (!/data-(notify|push)/.test(sw) || !kinds || !d) return top + (shipSet && shipSet.failed ? failedServer() : '');
  const groups = [...new Set(d.kinds.map(k => k.group))];
  return `${top}<p class="help">What you are told${on ? '' : ', once they are on'}; never what you did yourself. More than three at once are one. ${app_ ? '' : 'A phone has its own choice: in the app there, on this page.'}</p>
    <div class="setkinds">${groups.map(g => `<fieldset><legend>${esc(g)}</legend>${d.kinds.filter(k => k.group === g).map(k =>
    `<label><input type="checkbox" data-kind="${esc(k.kind)}" ${kinds[k.kind] ?? k.on ? 'checked' : ''}>${esc(k.label)}${k.kind === 'stuck' ? ` (${d.pending_hours} h)` : ''}</label>`).join('')}</fieldset>`).join('')}</div>
    <p><button type="button" class="small" data-kinds-reset ${Object.keys(kinds).length ? '' : 'disabled'}>Back to the defaults</button></p>`;
}
let kindsTurn = Promise.resolve();  // (a phone's: kept one after the other, as they were ticked)
async function chooseKinds(change) {
  setErr.notify = '';
  if (!oneWindow()) { setNoteKinds(change(noteKinds())); return settingsRender(); }
  kindsTurn = kindsTurn.then(() => setPushKinds(change(pushKinds() || {}))).catch(e => { setErr.notify = `Not kept: ${e.message}`; });
  await kindsTurn;
  settingsRender({force: !!setErr.notify});
}
async function savePending(f) {
  const sent = f.querySelector('input').value;
  try { shipSet = await api('/api/settings', {pending_hours: sent}); setErr.server = ''; if (setHours === sent) setHours = null; } catch (e) { setErr.server = `Not saved: ${e.message}`; }
  settingsRender();
}
async function phonesAnew() {
  const b = await api('/api/phones').catch(() => null);
  if (b) { setPhones = b.phones; settingsRender({poll: true}); }
}
export function wireSettings() {
  document.addEventListener('change', ev => {
    const t = ev.target.closest && ev.target.closest('#cfg-settings input');
    if (!t) return;
    if (t.name === 'set-theme') setTheme(t.value);
    else if (t.dataset.kind) {
      const k = shipSet.kinds.find(x => x.kind === t.dataset.kind), on = t.checked;
      chooseKinds(was => { const now = {...was}; if (on === k.on) delete now[k.kind]; else now[k.kind] = on; return now; });
    }
  });
  document.addEventListener('input', ev => { if (ev.target.id === 'set-hours') setHours = ev.target.value; });
  document.addEventListener('submit', ev => { if (ev.target.matches('[data-set-pending]')) { ev.preventDefault(); savePending(ev.target); } });
  document.addEventListener('click', async ev => {
    const b = ev.target.closest && ev.target.closest('#cfg-settings button');
    if (!b) return;
    if ('kindsReset' in b.dataset) { await chooseKinds(() => ({})); focusLost('#set-notify [data-kind]'); }
    else if (b.dataset.phoneOut) { if (await signOut(b, $('#cfg-settings [data-phone-err]'))) { await phonesAnew(); focusLost($('#set-phones [data-phone-out]') ? '#set-phones [data-phone-out]' : '#set-phones [data-phone-open]'); } }
    else if ('setForget' in b.dataset) { try { REMEMBERED.forEach(k => localStorage.removeItem(k)); } catch { } location.reload(); }
  });
  for (const x of ['themechange', 'noticeschange']) document.addEventListener(x, () => settingsRender({poll: true}));
  document.addEventListener('phoneschange', () => { if (settingsShown()) phonesAnew(); });
}
