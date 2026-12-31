// Whether the page is on a phone: the two conditions of css/phone.css, in portrait (or a window as narrow) and in
// landscape (low, and a finger: a low window of a computer has a mouse); on paper never. The same words there
// (tests/unit/test_phone_css.py)
const PHONE = 'screen and (max-width: 700px), screen and (max-height: 500px) and (pointer: coarse)';
export const isPhone = () => matchMedia(PHONE).matches;
// Whether it is an app's window, opened by its icon (theme0.js)
export const isApp = () => 'app' in document.documentElement.dataset;
// Whether there is no other window or tab to open: a phone's or a tablet's app (on a computer an app opens one in the browser)
export const oneWindow = () => isApp() && (navigator.standalone === true || matchMedia('(pointer: coarse)').matches);
// A part under its heading, on a phone folded to it (id: open or closed as the user left it, lib/paint.js)
export const phoneFold = (id, title, body) => isPhone() ? `<details class="phfold" id="${id}"><summary><h4>${title}</h4></summary>${body}</details>` : `<h4>${title}</h4>${body}`;
// fn(is it one now) once that changes: the phone turned, the window drawn wider
export function onPhone(fn) { matchMedia(PHONE).addEventListener('change', ev => fn(ev.matches)); }
// The page never zoomed out below its own width on a phone (something wider for a moment, and Chrome's stays so): said in its
// viewport while it is one; as an app also that it goes to the edges of the screen (css/phone.css leaves room for what the phone has
// there). A tablet, whose wide tables the browser fits to the screen, keeps index.html's
export function wireViewport() {
  const m = document.querySelector('meta[name="viewport"]'), was = m.content, set = () => { m.content = was + (isPhone() ? ', minimum-scale=1' + (isApp() ? ', viewport-fit=cover' : '') : ''); };
  if (isPhone()) set();
  onPhone(set);
}
