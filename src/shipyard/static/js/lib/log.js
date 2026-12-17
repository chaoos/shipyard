// Logs and file views: their lines in blocks, the boxes over them (line numbers, timestamps, wrap, autoscroll)
import {app} from '../app.js';
import {partVer, renderDetail} from '../builds/detail.js';
import {fmtLog} from './logline.js';
import {esc, fmtSecs} from './util.js';
// the options of the log view (kept in the browser): autoscroll, timestamps, line numbers, long lines wrapped; by default
// timestamps only
let autoScroll = false;
export let logOpt = {ts: true, ln: false, wrap: false};
try { autoScroll = localStorage.getItem('shipyard.autoscroll') === '1'; } catch { }
try { logOpt = {...logOpt, ...JSON.parse(localStorage.getItem('shipyard.logopts') || '{}')}; } catch { }
export const logPreCls = () => `log${logOpt.ts ? '' : ' nots'}${logOpt.ln ? ' lnum' : ''}${logOpt.wrap ? ' wrapped' : ''}`;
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
// the boxes of a log view (the same in every one: a choice holds for all of them); ts: whether its lines have timestamps
export const logOptsHtml = (ts = true) => `<div class="logopts">
  <label title="the number of each line; not copied with the text"><input type="checkbox" data-logopt="ln" ${logOpt.ln ? 'checked' : ''}>line numbers</label>
  <label title="${ts ? 'when each line was written; not copied with the text' : 'this log has no timestamps'}"${ts ? '' : ' class="dis"'}><input type="checkbox" data-logopt="ts" ${logOpt.ts ? 'checked' : ''} ${ts ? '' : 'disabled'}>timestamps</label>
  <label title="long lines wrapped: nothing to scroll sideways"><input type="checkbox" data-logopt="wrap" ${logOpt.wrap ? 'checked' : ''}>wrap</label>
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
  const keep = [app.ansiState, app.tsDays]; app.ansiState = {}; app.tsDays = {};  // (its colours, its days: its own)
  const html = fmtLog(text.replace(/\n$/, '')); [app.ansiState, app.tsDays] = keep;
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
export function captureView(text, caps, attrs = '', from = 0) {  // (from: as logView's)
  const c = caps[caps.length - 1];
  if (!c.perl || (c.mode !== 'b' && !c.timestamp)) return captureHead(caps) + logView(text, attrs, from);
  const lines = text.replace(/\n$/, '').split('\n'), re = /^(?:(\d+\.\d+) )?(?:(out|err)(\+?)\| )?/;
  const w = Math.max(0, ...lines.map(l => (re.exec(l)[1] || '').length));
  const html = lines.map(l => {
    const m = re.exec(l), rest = l.slice(m[0].length);
    const ts = m[1] ? `<span class="ts" data-ts="${m[1].padStart(w)} "></span>` : '';
    const mk = m[2] ? `<span class="cap${m[2] === 'err' ? ' e' : ''}">${m[2]}${m[3]}| </span>` : '';
    return `<span class="ll">${ts}${mk}${m[2] === 'err' ? `<span class="e">${esc(rest)}</span>` : esc(rest)}</span>`;
  }).join('\n');
  return captureHead(caps) + `<div class="logbox">${logOptsHtml(!!w)}<pre class="${logPreCls()}" data-logv style="--lnw:${String(from + lines.length).length}ch" ${attrs}>${logChunks(html, from)}</pre></div>`;
}
export const capsOf = (L, path) => ((L && L.captures) || []).filter(c => c.file === path);
export const logLine = (pre, at) => {
  const lc = [...pre.querySelectorAll('.lc')].find(c => +c.dataset.from <= at && at < +c.dataset.from + +c.dataset.n);
  return lc && lc.querySelectorAll('.lci > .ll')[at - lc.dataset.from];
};
// where a log is read, for logTo after what changes its lines' heights (wrapped, its other boxes, drawn anew): {at: the
// number of a line in view (the one gone to, else the first), off: px of it from the log's top, top: how far it is scrolled}
export function logPlace(pre) {
  const r = pre.getBoundingClientRect(), top = pre.scrollTop;
  if (!top) return {top};
  const below = e => e.getBoundingClientRect().bottom > r.top + 5, hit = pre.querySelector('.ll.hit');
  let el = hit && below(hit) && hit.getBoundingClientRect().top < r.bottom ? hit : null;
  const lc = el ? el.closest('.lc') : [...pre.querySelectorAll('.lc')].find(below), ls = lc ? [...lc.querySelectorAll('.lci > .ll')] : [];
  el = el || ls.find(below);
  return el ? {top, at: +lc.dataset.from + ls.indexOf(el), off: el.getBoundingClientRect().top - r.top} : {top};
}
// scrolled so that line is there (none, or not there: top), again until it stays for 3 frames: the heights of blocks not
// drawn yet are estimates; then(): once it does
const going = new WeakMap();  // pre → the last one asked for
export function logTo(pre, {top = 0, at, off}, then = () => {}) {
  const el = at === undefined ? null : logLine(pre, at);
  if (!el) { pre.scrollTop = top; return; }
  el.closest('.lc').style.contentVisibility = 'visible';  // (drawn: else its line may be below the block's estimated end, which then is never in view)
  let still = 0, left = 40;
  const go = () => {
    if (!el.isConnected || going.get(pre) !== go) return;
    const was = pre.scrollTop;
    pre.scrollTop += el.getBoundingClientRect().top - pre.getBoundingClientRect().top - off;
    still = Math.abs(pre.scrollTop - was) > 1 ? 0 : still + 1;
    if (still < 3 && left--) requestAnimationFrame(go); else then();
  };
  going.set(pre, go); go();
}
// the logs of root (data-keep) read on where they were, or at their end, once it is drawn anew
const keptLogs = root => [...root.querySelectorAll('pre[data-logv][data-keep]')].filter(p => p.lastElementChild);
const atEnd = p => p.scrollTop + p.clientHeight >= p.scrollHeight - 4;
export const logPlaces = root => new Map(keptLogs(root).filter(p => p.scrollTop).map(p => [p.dataset.keep, atEnd(p) ? null : logPlace(p)]));
export function logsTo(root, places) {
  if (!autoScroll) for (const p of keptLogs(root).filter(p => places.has(p.dataset.keep))) {
    const {from, n} = p.lastElementChild.dataset;
    logTo(p, places.get(p.dataset.keep) || {at: +from + +n - 1, off: 0});
  }
}
// autoscroll: the newest lines in view, of every log shown (in root); for a few frames: the heights of blocks not drawn
// yet are estimates (wrapped lines: far off)
export function logFollow(root, frames = 5) {
  if (!autoScroll) return;
  (root || document).querySelectorAll('pre[data-logv]').forEach(p => { p.scrollTop = p.scrollHeight; });
  if (frames) requestAnimationFrame(() => logFollow(root, frames - 1));
}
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
    const ps = [...document.querySelectorAll('pre[data-logv]')], at = ps.map(logPlace);
    for (const p of ps) p.className = logPreCls();
    if (autoScroll) logFollow(); else ps.forEach((p, i) => logTo(p, {...at[i], off: Math.max(at[i].off, 0)}));  // (its lines' heights may have changed: the one read stays in view)
    if (lo === 'ln') {
      document.querySelectorAll('pre[data-scriptv]').forEach(p => p.classList.toggle('noln', !on));
      document.querySelectorAll('pre[data-textv]').forEach(p => p.classList.toggle('lnum', on));
    }
  });
}
