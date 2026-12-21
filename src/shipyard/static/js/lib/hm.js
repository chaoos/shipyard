// A time limit as two number fields, hours and minutes (Slurm's --time in whole minutes): its text ("04:30:00"; empty: none)
// in a hidden field beside them, the one the form or the dialog reads (an input event on it as it changes; a change event
// once a field is left, Enter, an arrow); minutes past 59 or below 0 carried into the hours; 0 h 0 min: empty. A text the
// fields still say (1-00:00:00 as 24 h 0 min) is kept as it was
import {esc} from './util.js';

// minutes of Slurm's time (minutes, MM:SS, HH:MM:SS, D-HH, D-HH:MM, D-HH:MM:SS; seconds rounded up); null: none, or not one
function slurmMinutes(t) {
  const m = /^(?:(\d+)-)?(\d+)(?::(\d+))?(?::(\d+))?$/.exec(String(t ?? '').trim());
  if (!m) return null;
  const [d, a, b, c] = m.slice(1).map(x => x === undefined ? undefined : +x), n = x => x || 0;
  const secs = d !== undefined ? d * 86400 + a * 3600 + n(b) * 60 + n(c) : b === undefined ? a * 60 : c === undefined ? a * 60 + b : a * 3600 + b * 60 + c;
  return Math.ceil(secs / 60);
}
const hmText = min => `${String(Math.floor(min / 60)).padStart(2, '0')}:${String(min % 60).padStart(2, '0')}:00`;
const parts = t => { const v = slurmMinutes(t); return v == null || !v ? ['', ''] : [Math.floor(v / 60), v % 60]; };

// the fields of value (attrs: the hidden field's, e.g. data-s="job_time"; ph: what empty means, as a time: the placeholders)
export function hmHtml(value, attrs, ph = '', label = 'time limit') {
  const [h, m] = parts(value), [ph1, pm] = parts(ph);
  return `<span class="hm" data-hm><input type="hidden" ${attrs} value="${esc(value || '')}">`
    + `<input type="number" data-hmh min="0" step="1" inputmode="numeric" value="${h}" placeholder="${ph1}" aria-label="${esc(label)}: hours"><span class="meta">h</span>`
    + `<input type="number" data-hmm min="-1" max="60" step="1" inputmode="numeric" value="${m}" placeholder="${pm}" aria-label="${esc(label)}: minutes"><span class="meta">min</span></span>`;
}
const boxParts = box => [box.querySelector('[data-hmh]'), box.querySelector('[data-hmm]'), box.querySelector('input[type="hidden"]')];
// set to a time ('': empty); its placeholders to what empty means
export function hmSet(box, value) {
  const [h, m, hid] = boxParts(box), [a, b] = parts(value);
  h.value = a; m.value = b; hid.value = value || '';
}
export function hmPlaceholder(box, ph) {
  const [h, m] = boxParts(box), [a, b] = parts(ph);
  h.placeholder = a; m.placeholder = b;
}
// the hidden field after its fields (tidy: carried and written back, a change event)
function hmSync(box, tidy) {
  const [h, m, hid] = boxParts(box);
  let text = '';
  if (h.value !== '' || m.value !== '') {
    const t = Math.max(0, Math.max(0, Math.round(+h.value || 0)) * 60 + Math.round(+m.value || 0));
    text = !t ? '' : slurmMinutes(hid.value) === t ? hid.value : hmText(t);
    if (tidy) { h.value = t ? Math.floor(t / 60) : ''; m.value = t ? t % 60 : ''; }
  }
  if (text !== hid.value) { hid.value = text; hid.dispatchEvent(new Event('input', {bubbles: true})); }
  if (tidy) hid.dispatchEvent(new Event('change', {bubbles: true}));
}
export function wireHm() {
  const box = ev => ev.target.matches && ev.target.matches('[data-hmh], [data-hmm]') ? ev.target.closest('[data-hm]') : null;
  document.addEventListener('input', ev => { const b = box(ev); if (b) hmSync(b, false); });
  document.addEventListener('change', ev => { const b = box(ev); if (b) hmSync(b, true); });
  document.addEventListener('keydown', ev => {  // (Enter: taken, not a form's default button)
    const b = ev.key === 'Enter' && box(ev);
    if (b) { ev.preventDefault(); hmSync(b, true); }
  });
}
