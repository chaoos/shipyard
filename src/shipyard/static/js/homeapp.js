// The page as an app: opened by its icon, in a window of its own without the browser's bars (web_app.py; its tabs at the bottom:
// css/phone.css [data-app], which theme0.js sets). In a tab of a browser none of this
import {isApp, oneWindow} from './lib/phone.js';
import {toast, toastError} from './lib/toast.js';

// the bar the phone draws above the page (its clock): as the page's header, in the theme shown
function barColour() {
  let m = document.querySelector('meta[name="theme-color"]');
  if (!m) { m = document.createElement('meta'); m.name = 'theme-color'; document.head.append(m); }
  m.content = getComputedStyle(document.querySelector('header')).backgroundColor;
}
// A download, as an iPhone's app: handed to the phone's own sheet (Save to Files, AirDrop, Mail). As a link it would take the only
// window there is, with no way back (WebKit bugs 290847, 236943)
let getting = false;  // (one at a time: a second tap while the file comes asks for none)
async function handOver(a) {
  if (getting) return toast('Getting the file…');
  getting = true;
  const slow = setTimeout(() => toast('Getting the file…'), 700);
  let f;
  try {
    const r = await fetch(a.href);
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `the server answered ${r.status}`);
    const said = /filename="([^"]+)"/.exec(r.headers.get('Content-Disposition') || ''), b = await r.blob();
    f = new File([b], a.download || said && said[1] || 'shipyard', {type: b.type.split(';')[0]});
  } catch (e) { return toastError(e, 'Not downloaded: '); }
  finally { clearTimeout(slow); getting = false; }
  share(f);
}
async function share(f) {
  if (!navigator.canShare({files: [f]})) {  // (a kind of file it does not take: as a link after all)
    const l = document.createElement('a');
    l.href = URL.createObjectURL(f); l.download = f.name; l.click();  // (not in the page: not caught below)
    return void setTimeout(() => URL.revokeObjectURL(l.href), 60000);
  }
  try { await navigator.share({files: [f]}); }
  catch (e) {
    if (['NotAllowedError', 'InvalidStateError'].includes(e.name)) toast(`${f.name} is ready`, {ms: 20000, action: {label: 'Share…', fn: () => share(f)}});  // (the tap is too long ago, or the sheet is open for another file: once more)
    else if (e.name !== 'AbortError') toastError(e, `${f.name}: `);  // (AbortError: closed by the user)
  }
}
export function wireHomeApp() {
  if (!isApp()) return;
  barColour();
  document.addEventListener('themechange', barColour);
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', barColour);
  // (there is no other tab: a link of the page's own opens in it, asked about first where changes are not saved: nav.js)
  document.addEventListener('click', ev => {
    const a = oneWindow() && ev.target.closest && ev.target.closest('a[target="_blank"][href^="#"]');
    if (a) a.removeAttribute('target');
  }, true);
  if (navigator.standalone === true && navigator.canShare) document.addEventListener('click', ev => {
    const a = ev.target.closest && ev.target.closest('a[download]');
    if (a) { ev.preventDefault(); handOver(a); }
  });
  // (not on a computer, whose browser has one worker for its tabs too; on Android they have it with the app)
  if (navigator.serviceWorker && matchMedia('(pointer: coarse)').matches) navigator.serviceWorker.register('/sw.js').catch(() => { });  // (none, over plain http: the browser's own error page then)
}
