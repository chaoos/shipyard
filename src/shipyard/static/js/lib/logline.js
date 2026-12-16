// The lines of a log as HTML: ANSI colours, timestamps, shipyard's own lines and errors marked; a log read in pieces
import {app} from '../app.js';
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
// the lines of a log as HTML; a timestamp with its date where the day changes, else the time (the date in its title):
// app.tsDays has the last day of each dayKey (the parts of a build's log: each begins with the date)
export function fmtLog(text, dayKey = 'log') {
  return text.split('\n').map(l => {
    const ts = l.match(/^(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d )/);
    const rest = ts ? l.slice(ts[0].length) : l;
    const head = !ts ? '' : app.tsDays[dayKey] === ts[1] ? `<span class="ts" data-ts="${ts[2]}" title="${ts[1]}"></span>` : `<span class="ts" data-ts="${ts[0]}"></span>`;
    if (ts) app.tsDays[dayKey] = ts[1];
    const ll = h => `<span class="ll">${h}</span>`;  // (a line: its number is drawn before it)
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
