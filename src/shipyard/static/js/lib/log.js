// Logs and file views: their lines in blocks, the boxes over them (line numbers, timestamps, autoscroll); ANSI colours
import {app} from '../app.js';
import {partVer, renderDetail} from '../builds/detail.js';
import {esc, fmtSecs} from './util.js';
// the options of the log view (kept in the browser): autoscroll, timestamps, line numbers; by default timestamps only
export let autoScroll = false, logOpt = {ts: true, ln: false};
try { autoScroll = localStorage.getItem('shipyard.autoscroll') === '1'; } catch { }
try { logOpt = {...logOpt, ...JSON.parse(localStorage.getItem('shipyard.logopts') || '{}')}; } catch { }
export const logPreCls = () => `log${logOpt.ts ? '' : ' nots'}${logOpt.ln ? ' lnum' : ''}`;
// the log in blocks of LOGCHUNK lines (html: lines of fmtLog, each ending with a newline), numbered on from `from`
const LOGCHUNK = 250;
const chunk = (lines, from) => `<span class="lc" data-from="${from}" data-n="${lines.length}" style="--n:${lines.length}"><span class="lci" style="counter-reset:ln ${from}">${lines.join('\n')}</span></span>`;
export function logChunks(html, from = 0) {
  const lines = html.split('\n'); if (lines.length > 1 && lines[lines.length - 1] === '') lines.pop();
  let out = '';
  for (let i = 0; i < lines.length; i += LOGCHUNK) out += chunk(lines.slice(i, i + LOGCHUNK), from + i);
  return out;
}
export function logAppend(pre, html) {  // (new lines: the last block filled up, then new ones)
  const lines = html.split('\n'); if (lines[lines.length - 1] === '') lines.pop();
  if (!lines.length) return;
  const last = pre.lastElementChild && pre.lastElementChild.classList.contains('lc') ? pre.lastElementChild : null;
  let from = last ? +last.dataset.from + +last.dataset.n : 0, i = 0;
  if (last && +last.dataset.n < LOGCHUNK) {
    i = LOGCHUNK - +last.dataset.n;
    const n = +last.dataset.n + Math.min(i, lines.length);
    last.firstElementChild.insertAdjacentHTML('beforeend', '\n' + lines.slice(0, i).join('\n'));
    last.dataset.n = n; last.style.setProperty('--n', n); from = +last.dataset.from + n;
  }
  if (i < lines.length) pre.insertAdjacentHTML('beforeend', logChunks(lines.slice(i).join('\n'), from));
}
export const lnWidth = pre => {
  const last = pre && pre.lastElementChild;
  if (last && last.classList.contains('lc')) pre.style.setProperty('--lnw', String(+last.dataset.from + +last.dataset.n).length + 'ch');
};
// the boxes of a log view (the same three in every one: a choice holds for all of them); ts: whether its lines have timestamps
export const logOptsHtml = (ts = true) => `<div class="logopts">
  <label title="the number of each line; not copied with the text"><input type="checkbox" data-logopt="ln" ${logOpt.ln ? 'checked' : ''}>line numbers</label>
  <label title="${ts ? 'when each line was written; not copied with the text' : 'this log has no timestamps'}"${ts ? '' : ' class="dis"'}><input type="checkbox" data-logopt="ts" ${logOpt.ts ? 'checked' : ''} ${ts ? '' : 'disabled'}>timestamps</label>
  <label title="keep the newest lines in view; off: scroll freely"><input type="checkbox" data-logopt="as" ${autoScroll ? 'checked' : ''}>autoscroll</label></div>`;
// the line numbers box alone, of a file view (no timestamps, nothing to follow): the same choice as the logs'
export const lnOptsHtml = () => `<div class="logopts"><label title="the number of each line; not copied with the text"><input type="checkbox" data-logopt="ln" ${logOpt.ln ? 'checked' : ''}>line numbers</label></div>`;
// a script view (the build's env.sh, configure.sh …): highlighted, with the line numbers box of the logs (the same choice)
export const scriptView = (text, lang = 'sh') => `<div class="logbox">${lnOptsHtml()}<pre data-lang="${lang}" data-scriptv class="${logOpt.ln ? '' : 'noln'}">${esc(text)}</pre></div>`;
// html (escaped text, its marks) in lines: a tag open at a line's end closed there and opened again on the next line
function htmlLines(html) {
  const out = [], open = []; let cur = '';
  for (const t of html.match(/<[^>]*>|\n|[^<\n]+/g) || []) {
    if (t === '\n') { out.push(cur + open.map(o => `</${o.n}>`).reverse().join('')); cur = open.map(o => o.t).join(''); }
    else if (t.startsWith('</')) { open.pop(); cur += t; }
    else if (t[0] === '<' && !t.endsWith('/>')) { open.push({t, n: (t.match(/^<(\w+)/) || [, 'span'])[1]}); cur += t; }
    else cur += t;
  }
  out.push(cur);
  if (out.length > 1 && out[out.length - 1].replace(/<[^>]*>/g, '') === '') out.pop();  // (the newline at the end of a file)
  return out;
}
// a file view (plain text: config.log, a run's file in Post-process, a script's output): html of its text in blocks,
// with the line numbers box; attrs: of its pre (an id, a max-height); cls: more classes of it
export function textView(html, attrs = '', cls = '') {
  const ls = htmlLines(html);
  return `<div class="logbox">${lnOptsHtml()}<pre class="log${logOpt.ln ? ' lnum' : ''}${cls ? ' ' + cls : ''}" data-textv style="--lnw:${String(ls.length).length}ch" ${attrs}>${logChunks(ls.map(l => `<span class="ll">${l}</span>`).join('\n'))}</pre></div>`;
}
// a log view: the text of a log (its colours, its timestamps) in blocks, with the boxes; from: the number of lines before it
// (a tail); attrs: of its pre (an id, data-keep …, a max-height)
export function logView(text, attrs = '', from = 0) {
  const keep = app.ansiState; app.ansiState = {};  // (its colours: its own)
  const html = fmtLog(text.replace(/\n$/, '')); app.ansiState = keep;
  const n = from + text.replace(/\n$/, '').split('\n').length;
  return `<div class="logbox">${logOptsHtml(html.includes('class="ts"'))}<pre class="${logPreCls()}" data-logv style="--lnw:${String(n).length}ch" ${attrs}>${logChunks(html, from)}</pre></div>`;
}
// a file shipyard_capture wrote (caps: its calls, of the run's shipyard.capture): with -b each line marked out| or
// err| (err: red; out+| err+|: the rest of a line the other stream broke), with -t each with its time (s since the run
// started: the timestamps box); -o or -e alone, or no perl on the node: as plain as a redirect writes it
const CAP_MODE = {o: 'stdout', e: 'stderr', b: 'stdout and stderr'};
export function captureHead(caps) {
  const c = caps[caps.length - 1], plain = !c.perl || (c.mode !== 'b' && !c.timestamp);
  const flags = c => ['-' + c.mode, c.append && '-a', c.timestamp && '-t', c.unbuffered && '-u'].filter(Boolean).join(' ');
  const call = c => `${c.exit == null ? '<span class="pulse">under way</span>' : c.exit === 0 ? 'exit 0' : `<span class="cellerr">exit ${esc(String(c.exit))}</span>`}${c.start != null ? ` · from ${c.start.toFixed(1)} s${c.end != null ? ` to ${c.end.toFixed(1)} s (${(d => d < 90 ? d.toFixed(d < 10 ? 2 : 1) + ' s' : fmtSecs(d))(c.end - c.start)})` : ''}` : ''}`;
  const how = !c.perl ? ' · <span class="warn" title="perl (with IO::Select and Time::HiRes) was not there on the node: a plain redirect wrote it">no perl: plain, no marks, no times</span>'
    : c.mode === 'b' ? ` · each line: ${c.timestamp ? 'its time, ' : ''}<code>out|</code> or <code>err|</code>` : c.timestamp ? ' · each line: its time' : '';
  return `<div class="meta capmeta" title="written by shipyard_capture (the run's shipyard.capture)"><b>shipyard_capture</b> ${esc(flags(c))}: ${CAP_MODE[c.mode] || ''}${how}
    · ${caps.length > 1 ? `${caps.length} calls (the last: ${call(c)})` : call(c)}</div>`;
}
export function captureView(text, caps, attrs = '') {
  const c = caps[caps.length - 1];
  if (!c.perl || (c.mode !== 'b' && !c.timestamp)) return captureHead(caps) + logView(text, attrs);
  const lines = text.replace(/\n$/, '').split('\n'), re = /^(?:(\d+\.\d+) )?(?:(out|err)(\+?)\| )?/;
  const w = Math.max(0, ...lines.map(l => (re.exec(l)[1] || '').length));
  const html = lines.map(l => {
    const m = re.exec(l), rest = l.slice(m[0].length);
    const ts = m[1] ? `<span class="ts" data-ts="${m[1].padStart(w)} "></span>` : '';
    const mk = m[2] ? `<span class="cap${m[2] === 'err' ? ' e' : ''}">${m[2]}${m[3]}| </span>` : '';
    return `<span class="ll">${ts}${mk}${m[2] === 'err' ? `<span class="e">${esc(rest)}</span>` : esc(rest)}</span>`;
  }).join('\n');
  return captureHead(caps) + `<div class="logbox">${logOptsHtml(!!w)}<pre class="${logPreCls()}" data-logv style="--lnw:${String(lines.length).length}ch" ${attrs}>${logChunks(html)}</pre></div>`;
}
export const capsOf = (L, path) => ((L && L.captures) || []).filter(c => c.file === path);
export const logFollow = root => { if (autoScroll) (root || document).querySelectorAll('pre[data-logv]').forEach(p => { p.scrollTop = p.scrollHeight; }); };
export function wireLogOptions() {
  document.addEventListener('change', ev => {
    const pv = ev.target.closest && ev.target.closest('[data-partver]');
    if (pv) { partVer[pv.dataset.partver] = +pv.value; renderDetail(); return; }
    const lo = ev.target.dataset && ev.target.dataset.logopt;
    if (!lo) return;
    const on = ev.target.checked;
    document.querySelectorAll(`[data-logopt="${lo}"]`).forEach(b => { b.checked = on; });  // (every log view shown)
    if (lo === 'as') {
      autoScroll = on;
      try { localStorage.setItem('shipyard.autoscroll', on ? '1' : '0'); } catch { }
      return logFollow();
    }
    logOpt[lo] = on;
    try { localStorage.setItem('shipyard.logopts', JSON.stringify(logOpt)); } catch { }
    document.querySelectorAll('pre[data-logv]').forEach(p => { p.className = logPreCls(); });
    if (lo === 'ln') {
      document.querySelectorAll('pre[data-scriptv]').forEach(p => p.classList.toggle('noln', !on));
      document.querySelectorAll('pre[data-textv]').forEach(p => p.classList.toggle('lnum', on));
    }
  });
}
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
export function fmtLog(text) {
  return text.split('\n').map(l => {
    const ts = l.match(/^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d /);
    const rest = ts ? l.slice(ts[0].length) : l;
    const head = ts ? `<span class="ts" data-ts="${ts[0]}"></span>` : '';
    const ll = h => `<span class="ll">${h}</span>`;  // (a line: its number is drawn before it)
    if (/^\[shipyard\]/.test(rest)) return ll(head + `<span class="sy">${esc(rest.replace(ANSI, ''))}</span>`);
    if (!rest.includes('\x1b') && !ansiStyle(app.ansiState) && /\b(?:error|Error|ERROR)\b/.test(rest))
      return ll(head + `<span class="e">${esc(rest)}</span>`);  // (uncolored output: errors in red)
    return ll(head + ansiLine(rest));
  }).join('\n');
}
