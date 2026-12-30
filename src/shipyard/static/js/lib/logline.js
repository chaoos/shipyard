// The lines of a log as HTML: ANSI colours, their times, shipyard's own lines and errors marked; a log read in pieces
import {app} from '../app.js';
import {two} from './hm.js';
import {api, esc} from './util.js';
// ANSI escape sequences: SGR (colors, bold, ...) as spans, everything else (erase line, cursor, OSC) dropped.
// The state carries over lines and chunks of the same log (ansiState, reset with the log).
export const ANSI = /\x1b\[([0-9;:?]*)([@-~])|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b[()][A-Za-z0-9]|\x1b[=>78DEHMc]/g;
function ansi256(n) {
  if (n < 16) return `var(--a${n})`;
  if (n >= 232) { const g = 8 + (n - 232) * 10; return `rgb(${g},${g},${g})`; }
  n -= 16; const c = x => x ? 55 + x * 40 : 0;
  return `rgb(${c(Math.floor(n / 36))},${c(Math.floor(n / 6) % 6)},${c(n % 6)})`;
}
function sgr(st, params) {
  const p = params === '' ? [0] : params.split(/[;:]/).map(x => +x || 0);
  for (let i = 0; i < p.length; i++) {
    const n = p[i];
    if (n === 0) st = {};
    else if (n === 1) st.bold = true; else if (n === 2) st.dim = true; else if (n === 3) st.italic = true;
    else if (n === 4) st.under = true; else if (n === 7) st.inv = true; else if (n === 9) st.strike = true;
    else if (n === 22) { delete st.bold; delete st.dim; } else if (n === 23) delete st.italic; else if (n === 24) delete st.under;
    else if (n === 27) delete st.inv; else if (n === 29) delete st.strike;
    else if (n >= 30 && n <= 37) st.fg = `var(--a${n - 30})`; else if (n >= 90 && n <= 97) st.fg = `var(--a${n - 82})`;
    else if (n >= 40 && n <= 47) st.bg = `var(--a${n - 40})`; else if (n >= 100 && n <= 107) st.bg = `var(--a${n - 92})`;
    else if (n === 39) delete st.fg; else if (n === 49) delete st.bg;
    else if (n === 38 || n === 48) {
      const key = n === 38 ? 'fg' : 'bg';
      if (p[i + 1] === 5) { st[key] = ansi256(p[i + 2] || 0); i += 2; }
      else if (p[i + 1] === 2) { st[key] = `rgb(${p[i + 2] || 0},${p[i + 3] || 0},${p[i + 4] || 0})`; i += 4; }
    }
  }
  return st;
}
function ansiStyle(st) {
  let fg = st.fg, bg = st.bg;
  if (st.inv) { fg = st.bg || 'var(--panel)'; bg = st.fg || 'var(--fg)'; }
  const css = [fg && `color:${fg}`, bg && `background:${bg}`, st.bold && 'font-weight:700', st.dim && 'opacity:.7',
    st.italic && 'font-style:italic', (st.under || st.strike) && `text-decoration:${[st.under && 'underline', st.strike && 'line-through'].filter(Boolean).join(' ')}`];
  return css.filter(Boolean).join(';');
}
function ansiLine(line) {
  let out = '', last = 0, m;
  const seg = text => { if (!text) return; const css = ansiStyle(app.ansiState); out += css ? `<span style="${css}">${esc(text)}</span>` : esc(text); };
  ANSI.lastIndex = 0;
  while ((m = ANSI.exec(line))) {
    seg(line.slice(last, m.index));
    if (m[2] === 'm') app.ansiState = sgr({...app.ansiState}, m[1]);
    last = ANSI.lastIndex;
  }
  seg(line.slice(last));
  return out;
}
// A line's time: as seconds since the start (data-s) and as the time of day (data-c); the class of its log says which is
// drawn (.tS, .tC: css/base.css), its title has both. .ss, .sc: the same as the line's before (a phone leaves it out). Where the
// day changes: the day, before the line (drawn with the time of day only)
const longDay = day => new Date(`${day}T00:00`).toLocaleDateString(undefined, {weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'});
function stampHtml(at, s, day, c) {
  const anew = day && day !== at.day, cls = `ts${s === at.s ? ' ss' : ''}${c && c === at.c && !anew ? ' sc' : ''}`;
  Object.assign(at, {s, c, day: day || at.day, w: Math.max(at.w || 0, s.length)});
  return [anew ? `<span class="day" data-day="${esc(longDay(day))}"></span>` : '',
    `<span class="${cls}" data-s="${s}"${c ? ` data-c="${c}"` : ''} title="${day ? `${day} ${c}, ` : ''}${s} s after the start"></span>`];
}
// what shipyard_capture put before a line (capture.py): marks: {time, stream: whether, t0: when its seconds began, if known}
const captureRe = marks => new RegExp(`^${marks.time ? '(?:(\\d+\\.\\d+) )?' : '()'}${marks.stream ? '(?:(out|err)\\+?\\| )?' : '()'}`);
// the lines of a log as HTML. Their times: of a build's log each line's own (its seconds: since the first), of a file of
// shipyard_capture (marks) before each, its stream too, stderr's red. app.tsDays has the last time and day of each dayKey
// (the parts of a build's log)
export function fmtLog(text, dayKey = 'log', marks = null) {
  const at = app.tsDays[dayKey] = app.tsDays[dayKey] || {}, capture = marks && captureRe(marks);
  return text.split('\n').map(l => {
    let rest = l, err = false, day = '', head = '';
    if (capture) {
      const [all, s, stream] = l.match(capture);
      rest = l.slice(all.length); err = stream === 'err';
      const d = s && marks.t0 ? new Date((marks.t0 + +s) * 1000) : null;
      if (s) [day, head] = stampHtml(at, s, ...d ? [`${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`, `${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}`] : ['', '']);
    } else {
      const ts = l.match(/^((\d{4})-(\d\d)-(\d\d)) ((\d\d):(\d\d):(\d\d)) /);
      if (ts) {
        const t = Date.UTC(+ts[2], ts[3] - 1, +ts[4], +ts[6], +ts[7], +ts[8]) / 1000;
        if (at.t0 === undefined) at.t0 = t;
        rest = l.slice(ts[0].length); [day, head] = stampHtml(at, String(t - at.t0), ts[1], ts[5]);
      }
    }
    if (!head && at.s !== undefined) head = '<span class="ts"></span>';  // (a line without one among others: its column empty)
    const ll = h => `${day}<span class="ll">${h}</span>`;  // (a line: its number is drawn before it)
    if (err) return ll(head + `<span class="e">${ansiLine(rest)}</span>`);
    if (/^\[shipyard\]/.test(rest)) return ll(head + `<span class="sy">${esc(rest.replace(ANSI, ''))}</span>`);
    if (!rest.includes('\x1b') && !ansiStyle(app.ansiState) && /\b(?:error|Error|ERROR)\b/.test(rest))
      return ll(head + `<span class="e">${esc(rest)}</span>`);  // (uncolored output: errors in red)
    return ll(head + ansiLine(rest));
  }).join('\n');
}
// text of a log read in pieces, as [its whole lines, the rest: a line whose end is not there yet]; end: no more comes
export function wholeLines(text, end) {
  const lines = text.split('\n'), rest = end ? '' : lines.pop();
  if (end && lines[lines.length - 1] === '') lines.pop();  // (the newline that ends the log: no empty line after it)
  return [lines, rest];
}
// a part of a finished job's log read to its end (url: …?part=), in pieces: o = {html, pending, offset, size, ansi, day}
export async function readPart(o, url) {
  while (o.size === null || o.offset < o.size) {
    const r = await api(`${url}&offset=${o.offset}`), [lines, rest] = wholeLines(o.pending + r.text, !r.text || r.offset >= r.size);
    const keep = [app.ansiState, app.tsDays]; app.ansiState = o.ansi; app.tsDays = o.day;  // (its colors, its days: over its own lines only)
    if (lines.length) o.html += fmtLog(lines.join('\n')) + '\n';
    o.ansi = app.ansiState; [app.ansiState, app.tsDays] = keep;
    o.pending = rest; o.offset = r.offset; o.size = r.size;
    if (!r.text) break;
  }
}
