// Whether the page is on a phone: the two conditions of css/phone.css, in portrait (or a window as narrow) and in
// landscape (low, and a finger: a low window of a computer has a mouse). The same words there (tests/unit/test_phone_css.py)
const PHONE = '(max-width: 700px), (max-height: 500px) and (pointer: coarse)';
export const isPhone = () => matchMedia(PHONE).matches;
// fn(is it one now) once that changes: the phone turned, the window drawn wider
export function onPhone(fn) { matchMedia(PHONE).addEventListener('change', ev => fn(ev.matches)); }
