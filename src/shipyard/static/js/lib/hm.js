// A time limit as three number fields, hours, minutes and seconds (a step's, the longest job, Run…'s of each job): its text
// ("04:30:00"; empty: none) in a hidden field beside them, the one the form or the dialog reads (an input event on it as it
// changes; a change event once a field is left, Enter, an arrow); seconds and minutes past 59 or below 0 carried into the
// minutes and hours; 0 h 0 min 0 s: empty. A text the fields still say (1-00:00:00 as 24 h 0 min 0 s, 10 as 0 h 10 min 0 s)
// is kept as it was. limit (a step's time): a tick "limit" before them, the fields only with it; without: 00:00:00, none of
// its own (0 h 0 min 0 s: the tick off, once a field is left)
import {esc} from './util.js';

// seconds of Slurm's time (minutes, MM:SS, HH:MM:SS, D-HH, D-HH:MM, D-HH:MM:SS); null: none, or not one
function slurmSeconds(t) {
  const m = /^(?:(\d+)-)?(\d+)(?::(\d+))?(?::(\d+))?$/.exec(String(t ?? '').trim());
  if (!m) return null;
  const [d, a, b, c] = m.slice(1).map(x => x === undefined ? undefined : +x), n = x => x || 0;
  return d !== undefined ? d * 86400 + a * 3600 + n(b) * 60 + n(c) : b === undefined ? a * 60 : c === undefined ? a * 60 + b : a * 3600 + b * 60 + c;
}
export const two = x => String(x).padStart(2, '0');
const hmsText = t => `${two(Math.floor(t / 3600))}:${two(Math.floor(t / 60) % 60)}:${two(t % 60)}`;
const split = t => [Math.floor(t / 3600), Math.floor(t / 60) % 60, t % 60];
const parts = t => { const v = slurmSeconds(t); return !v ? ['', '', ''] : split(v); };
const NO_LIMIT = '00:00:00';  // (a step's time without the tick: none of its own)
const HM_ON = '01:00:00';  // (the tick on, its fields empty: what they start at)

// the fields of value (attrs: the hidden field's, e.g. data-s="job_time"; ph: what empty means, as a time: the placeholders;
// limit: the tick before them, on with a time not 0)
export function hmHtml(value, attrs, ph = '', label = 'time limit', {limit = false} = {}) {
  const on = !limit || !!slurmSeconds(value), [h, m, s] = parts(value), [ph1, pm, ps] = parts(ph), off = on ? '' : ' disabled';
  const num = (k, v, p, lo, hi, unit, what) => `<input type="number" data-hm${k} min="${lo}"${hi ? ` max="${hi}"` : ''} step="1" inputmode="numeric" value="${v}" placeholder="${p}" aria-label="${esc(label)}: ${what}"${off}><span class="meta">${unit}</span>`;
  const tick = limit ? `<label class="hmon" title="Ticked: a limit of its own, the time beside it; not: none of its own"><input type="checkbox" data-hmon ${on ? 'checked' : ''} aria-label="${esc(label)}: a limit"> limit</label>` : '';
  return `<span class="hm${on ? '' : ' hmoff'}" data-hm${limit ? ' data-hmlimit' : ''}>${tick}<input type="hidden" ${attrs} value="${esc(limit && !on ? NO_LIMIT : value || '')}">`
    + num('h', h, ph1, 0, 0, 'h', 'hours') + num('m', m, pm, -1, 60, 'min', 'minutes') + num('s', s, ps, -1, 60, 's', 'seconds') + '</span>';
}
const boxParts = box => [box.querySelector('[data-hmh]'), box.querySelector('[data-hmm]'), box.querySelector('[data-hms]'), box.querySelector('input[type="hidden"]')];
// the tick's fields on or off (a limit, of its fields; none: NO_LIMIT)
function hmOn(box, on) {
  const t = box.querySelector('[data-hmon]');
  if (!t) return;
  t.checked = on;
  box.classList.toggle('hmoff', !on);
  for (const f of boxParts(box).slice(0, 3)) f.disabled = !on;
}
// set to a time ('': empty; of a limit, 0 or none: the tick off); its placeholders to what empty means
export function hmSet(box, value) {
  const [h, m, s, hid] = boxParts(box), [a, b, c] = parts(value), lim = 'hmlimit' in box.dataset, on = !!slurmSeconds(value);
  h.value = a; m.value = b; s.value = c; hid.value = lim && !on ? NO_LIMIT : value || '';
  if (lim) hmOn(box, on);
}
export function hmPlaceholder(box, ph) {
  const [h, m, s] = boxParts(box), [a, b, c] = parts(ph);
  h.placeholder = a; m.placeholder = b; s.placeholder = c;
}
// the hidden field after its fields (tidy: carried and written back, a change event)
function hmSync(box, tidy) {
  const [h, m, s, hid] = boxParts(box);
  const lim = 'hmlimit' in box.dataset, on = !lim || box.querySelector('[data-hmon]').checked;
  let text = lim ? NO_LIMIT : '';
  if (on && (h.value !== '' || m.value !== '' || s.value !== '')) {
    const t = Math.max(0, Math.max(0, Math.round(+h.value || 0)) * 3600 + Math.round(+m.value || 0) * 60 + Math.round(+s.value || 0));
    text = !t ? text : slurmSeconds(hid.value) === t ? hid.value : hmsText(t);
    if (tidy) [h.value, m.value, s.value] = t ? split(t) : ['', '', ''];
    if (tidy && !t && lim) hmOn(box, false);  // (0 h 0 min 0 s: no limit)
  }
  if (text !== hid.value) { hid.value = text; hid.dispatchEvent(new Event('input', {bubbles: true})); }
  if (tidy) hid.dispatchEvent(new Event('change', {bubbles: true}));
}
// (an error's field: of these, the hours, shown and focusable, for the hidden one)
export const hmShown = el => el && el.type === 'hidden' && el.closest('[data-hm]') ? el.closest('[data-hm]').querySelector('[data-hmh]') : el;
export function wireHm() {
  const box = ev => ev.target.matches && ev.target.matches('[data-hmh], [data-hmm], [data-hms]') ? ev.target.closest('[data-hm]') : null;
  document.addEventListener('input', ev => { const b = box(ev); if (b) hmSync(b, false); });
  document.addEventListener('change', ev => {
    const t = ev.target.matches && ev.target.matches('[data-hmon]') && ev.target.closest('[data-hm]');
    if (t) {  // (the tick: its fields on, at what they had (else 1 h); off: none of its own, the fields kept for the tick again)
      const [h, m, s] = boxParts(t), on = ev.target.checked;
      hmOn(t, on);
      if (on && h.value === '' && m.value === '' && s.value === '') [h.value, m.value, s.value] = split(slurmSeconds(HM_ON));
      return hmSync(t, true);
    }
    const b = box(ev);
    if (b) hmSync(b, true);
  });
  document.addEventListener('keydown', ev => {  // (Enter: taken, not a form's default button)
    const b = ev.key === 'Enter' && box(ev);
    if (b) { ev.preventDefault(); hmSync(b, true); }
  });
}
