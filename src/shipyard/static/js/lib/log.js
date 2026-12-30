// Logs and file views: their lines in blocks, what is chosen over them (the times, line numbers, wrap, autoscroll)
import {app} from '../app.js';
import {partVer, renderDetail} from '../builds/detail.js';
import {fmtLog} from './logline.js';
import {isPhone, onPhone} from './phone.js';
import {closeBtn, esc} from './util.js';
import {openDialog} from './widgets.js';
// what is chosen of the log view (kept in this browser, the same for every log): autoscroll; time (none, s: seconds since the
// start, c: the time of day), ln: line numbers, wrap: long lines wrapped. Not chosen yet: the times as each log has them
// first (timeOf), wrapped on a phone only
let autoScroll = false;
export let logOpt = {};
try { autoScroll = localStorage.getItem('shipyard.autoscroll') === '1'; } catch { }
try {
  const o = JSON.parse(localStorage.getItem('shipyard.logopts') || '{}');
  // (as it was kept before, ts: whether there are times, all three with the first one chosen: what is not as it was at first)
  logOpt = 'ts' in o ? {...o.ts ? {} : {time: 'none'}, ...o.ln ? {ln: true} : {}, ...o.wrap ? {wrap: true} : {}} : o;
} catch { }
const isOn = o => o === 'as' ? autoScroll : o === 'wrap' ? logOpt.wrap ?? isPhone() : !!logOpt.ln;
// ways: how a log's times can be shown, first as they are until one is chosen: 'cs' a build's (each line has its time of
// day), 'sc' a file's of shipyard_capture (seconds; 's': the time it began is not known), '': it has none, LOST: they were asked for, the
// perl where its step ran could not write them (capture.py); ANY: every log's
const ANY = 'any', LOST = '-', noTimes = ways => !ways || ways === LOST;
const hasWay = (ways, k) => ways === ANY || !noTimes(ways) && (k === 'none' || ways.includes(k));
const timeOf = ways => ways === ANY || hasWay(ways, logOpt.time) ? logOpt.time : noTimes(ways) ? 'none' : ways[0];
const whyNone = ways => ways === LOST ? 'the step asked for them, but the perl of its node could not write them' : 'this log has none';
export const logPreCls = ways => `log${{s: ' tS', c: ' tC'}[timeOf(ways)] || ''}${logOpt.ln ? ' lnum' : ''}${isOn('wrap') ? ' wrapped' : ''}`;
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
export const lnWidth = pre => {  // (how wide the numbers are, and the seconds: the last ones are the longest)
  const last = pre && pre.lastElementChild;
  if (!last || !last.classList.contains('lc')) return;
  pre.style.setProperty('--lnw', String(+last.dataset.from + +last.dataset.n).length + 'ch');
  const ts = [...last.querySelectorAll('.ts[data-s]')].pop();
  if (ts) pre.style.setProperty('--tw', ts.dataset.s.length + 'ch');
};
// how the times are shown: one of three (ways: of this log)
const TIMES = [['none', 'no time', 'the lines alone'], ['s', 'seconds', 'the seconds since the start (of a build\'s part: since its first line)'], ['c', 'clock', 'the time of day']];
const timesHtml = (ways, none = 'no time') => `<span class="segs logtime" role="group" aria-label="times" data-ways="${ways}"${noTimes(ways) ? ` title="No times: ${whyNone(ways)}"` : ''}>${TIMES.map(([k, l, tip]) => {
  const on = !noTimes(ways) && timeOf(ways) === k, ok = hasWay(ways, k);
  return `<button type="button" data-logtime="${k}" class="${on ? 'on' : ''}" aria-pressed="${on}" ${!noTimes(ways) ? `title="${esc(ok ? tip : 'when it began is not known')}"` : ''}${ok ? '' : ' disabled'}>${k === 'none' ? none : l}</button>`;
}).join('')}</span>`;
const optHtml = (o, label, title) => `<label title="${title}"><input type="checkbox" data-logopt="${o}" ${isOn(o) ? 'checked' : ''}>${label}</label>`;
const LN = ['ln', 'line numbers', 'the number of each line; not copied with the text'];
// what is chosen over a log (the same in every one: a choice holds for all of them), and in Settings (ANY)
export const logChoiceHtml = (ways = ANY) => `<div class="logopts"><span class="logtl">time ${timesHtml(ways)}</span>
  ${optHtml(...LN)}${optHtml('wrap', 'wrap', 'long lines wrapped: nothing to scroll sideways')}${optHtml('as', 'autoscroll', 'keep the newest lines in view; off: scroll freely')}</div>`;
// on a phone in its place (css/phone.css): one line that says it, and View…, a sheet with the same choices
const logSay = ways => [ways === LOST ? 'times not recorded' : ways && {none: 'no times', s: 'seconds since the start', c: 'clock time'}[timeOf(ways)], isOn('wrap') ? 'long lines wrapped' : 'lines not wrapped', isOn('ln') && 'line numbers', isOn('as') && 'autoscroll'].filter(Boolean).join(' · ');
export const logOptsHtml = ways => `${logChoiceHtml(ways)}<div class="logbar"><span class="meta" data-logsay="${ways}">${logSay(ways)}</span><button type="button" data-logview="${ways}">View…</button></div>`;
function logSheet(ways) {
  const row = (o, label, about) => `<label class="lrow"><span>${label}<span class="meta">${about}</span></span><input type="checkbox" role="switch" data-logopt="${o}" ${isOn(o) ? 'checked' : ''}></label>`;
  const d = openDialog(`<div class="row"><h4 style="margin:0">View of logs</h4><span style="margin-left:auto">${closeBtn('data-lvclose', 'Close', '')}</span></div>
    <div class="lrow times"><span>Times<span class="meta">${noTimes(ways) ? whyNone(ways) : 'seconds since the start, or the time of day'}</span></span>${timesHtml(ways, 'none')}</div>
    ${row('wrap', 'Wrap long lines', 'nothing to scroll sideways')}${row('ln', 'Line numbers', 'not copied with the text')}${row('as', 'Autoscroll', 'the newest lines stay in view')}`, {id: 'logsheet', cls: 'ask logsheet'});
  d.addEventListener('click', ev => {
    const b = d.getBoundingClientRect();
    if (ev.target.closest('[data-lvclose]') || ev.target === d && ev.detail && (ev.clientY < b.top || ev.clientX < b.left || ev.clientX > b.right)) d.close();  // (or beside it)
  });
}
// the line numbers box alone, of a file view (no times, nothing to follow): the same choice as the logs'
export const lnOptsHtml = () => `<div class="logopts">${optHtml(...LN)}</div>`;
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
// a log view: the text of a log (its colours, its times) in blocks, with what is chosen; from: the number of lines before it
// (a tail); attrs: of its pre (an id, data-keep …, a max-height); marks: what shipyard_capture put before its lines (fmtLog);
// lost: whether their times were asked for and could not be written
export function logView(text, attrs = '', from = 0, marks = null, lost = false) {
  const keep = [app.ansiState, app.tsDays]; app.ansiState = {}; app.tsDays = {};  // (its colours, its days: its own)
  const html = fmtLog(text.replace(/\n$/, ''), 'log', marks), {s, w, day} = app.tsDays.log; [app.ansiState, app.tsDays] = keep;
  const n = from + text.replace(/\n$/, '').split('\n').length, ways = s === undefined ? lost ? LOST : '' : !marks ? 'cs' : day ? 'sc' : 's';
  return `<div class="logbox">${logOptsHtml(ways)}<pre class="${logPreCls(ways)}" data-logv="${ways}" style="--lnw:${String(n).length}ch;--tw:${w || 0}ch" ${attrs}>${logChunks(html, from)}</pre></div>`;
}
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
// every log and file shown, and what is chosen over them, as chosen now; the line read stays in view (the heights change)
function logsAnew() {
  const ps = [...document.querySelectorAll('pre[data-logv]')], at = ps.map(logPlace);
  for (const p of ps) p.className = logPreCls(p.dataset.logv);
  if (autoScroll) logFollow(); else ps.forEach((p, i) => logTo(p, {...at[i], off: Math.max(at[i].off, 0)}));
  document.querySelectorAll('pre[data-scriptv]').forEach(p => p.classList.toggle('noln', !logOpt.ln));
  document.querySelectorAll('pre[data-textv]').forEach(p => p.classList.toggle('lnum', !!logOpt.ln));
  document.querySelectorAll('[data-logopt]').forEach(b => { b.checked = isOn(b.dataset.logopt); });
  document.querySelectorAll('.logtime').forEach(g => g.querySelectorAll('[data-logtime]').forEach(b => {
    const on = !noTimes(g.dataset.ways) && timeOf(g.dataset.ways) === b.dataset.logtime;
    b.classList.toggle('on', on); b.setAttribute('aria-pressed', on);
  }));
  document.querySelectorAll('[data-logsay]').forEach(e => { e.textContent = logSay(e.dataset.logsay); });
}
function choose(o, v) {
  if (o === 'as') autoScroll = v; else logOpt[o] = v;
  try { localStorage.setItem(...o === 'as' ? ['shipyard.autoscroll', v ? '1' : '0'] : ['shipyard.logopts', JSON.stringify(logOpt)]); } catch { }
  logsAnew();
}
export function wireLogOptions() {
  document.addEventListener('click', ev => {
    const t = ev.target.closest && ev.target.closest('[data-logtime], [data-logview]');
    if (t) { if (t.dataset.logtime) choose('time', t.dataset.logtime); else logSheet(t.dataset.logview); }
  });
  onPhone(logsAnew);  // (a phone turned: wrapped on one, until chosen)
  document.addEventListener('change', ev => {
    const pv = ev.target.closest && ev.target.closest('[data-partver]');
    if (pv) { partVer[pv.dataset.partver] = +pv.value; renderDetail(); return; }
    const lo = ev.target.dataset && ev.target.dataset.logopt;
    if (lo) choose(lo, ev.target.checked);
  });
}
