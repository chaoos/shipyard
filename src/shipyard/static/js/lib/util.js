// Small helpers of every view: escaping, Markdown, badges, icons, times and sizes, the API (imports only the toast and lib/paint.js)
import {pressing, unpressed} from './paint.js';
import {toast} from './toast.js';

export const $ = s => document.querySelector(s);
export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
// The items of a banner (problems, warnings): one as it is, several a bulleted list; max: the first so many, then how many more
export const itemsHtml = (items, fmt = esc, max = Infinity) => {
  const xs = items.slice(0, max), more = items.length - xs.length;
  return xs.length === 1 && !more ? fmt(xs[0]) : `<ul class="blist">${xs.map(x => `<li>${fmt(x)}</li>`).join('')}${more ? `<li class="more">… and ${more} more</li>` : ''}</ul>`;
};
export const cls = s => 's-' + String(s).replace(/ /g, '-');
// Markdown of a description (machine, code, study): paragraphs (a line break stays one), # headings, - and 1. lists,
// | tables |, ``` blocks ```, **bold**, *italic*, `code`, [links](https://…) and bare https:// links. Escaped first:
// no HTML of its own.
function mdInline(t) {
  const codes = [];
  let o = esc(t).replace(/`([^`]+)`/g, (m, c) => `\u0000${codes.push(c) - 1}\u0000`);
  o = o.replace(/\[([^\]]+)\]\(((?:https?:\/\/|#)[^\s)]*)\)/g, (m, x, u) => `<a href="${u}" target="_blank" rel="noopener">${x}</a>`)
    .replace(/(^|[\s(])(https?:\/\/[^\s<]*[^\s<.,;:!?)])/g, (m, pre, u) => `${pre}<a href="${u}" target="_blank" rel="noopener">${u}</a>`)
    .replace(/\*\*(?=\S)(.+?)\*\*/g, '<b>$1</b>').replace(/(^|[^*\w])\*(?=\S)([^*]+?)\*(?!\w)/g, '$1<i>$2</i>')
    .replace(/(^|[^\w])_(?=\S)([^_]+?)_(?!\w)/g, '$1<i>$2</i>');
  return o.replace(/\u0000(\d+)\u0000/g, (m, i) => `<code>${codes[i]}</code>`);
}
function mdHtml(text) {
  const L = String(text || '').replace(/\r/g, '').split('\n'), out = [];
  const cells = l => l.trim().replace(/^\||\|$/g, '').split('|').map(c => c.trim());
  const li = /^\s*([-*+]|\d+[.)])\s+/, sep = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;
  for (let i = 0; i < L.length;) {
    const l = L[i];
    if (/^\s*```/.test(l)) {
      const b = []; for (i++; i < L.length && !/^\s*```/.test(L[i]); i++) b.push(L[i]);
      i++; out.push(`<pre>${esc(b.join('\n'))}</pre>`); continue;
    }
    if (!l.trim()) { i++; continue; }
    const m = l.match(/^(#{1,6})\s+(.*)$/);
    if (m) { out.push(`<div class="mdh mdh${Math.min(m[1].length, 3)}">${mdInline(m[2])}</div>`); i++; continue; }
    if (/^\s*\|/.test(l) && i + 1 < L.length && sep.test(L[i + 1])) {
      const head = cells(l), rows = [];
      for (i += 2; i < L.length && /^\s*\|/.test(L[i]); i++) rows.push(cells(L[i]));
      out.push(`<table>${head.some(Boolean) ? `<tr>${head.map(c => `<th>${mdInline(c)}</th>`).join('')}</tr>` : ''}${rows.map(r => `<tr>${r.map(c => `<td>${mdInline(c)}</td>`).join('')}</tr>`).join('')}</table>`);
      continue;
    }
    if (li.test(l)) {
      const ol = /^\s*\d/.test(l), items = [];
      for (; i < L.length && (li.test(L[i]) || (L[i].trim() && /^\s{2,}/.test(L[i]) && items.length)); i++)
        if (li.test(L[i])) items.push([L[i].match(/^\s*/)[0].length, L[i].replace(li, '')]); else items[items.length - 1][1] += '\n' + L[i].trim();
      const base = Math.min(...items.map(x => x[0]));
      out.push(`<${ol ? 'ol' : 'ul'}>${items.map(([ind, x]) => `<li${ind > base ? ' class="mdsub"' : ''}>${x.split('\n').map(mdInline).join('<br>')}</li>`).join('')}</${ol ? 'ol' : 'ul'}>`);
      continue;
    }
    const p = [l];
    for (i++; i < L.length && L[i].trim() && !/^\s*```/.test(L[i]) && !/^#{1,6}\s/.test(L[i]) && !li.test(L[i]) && !/^\s*\|/.test(L[i]); i++) p.push(L[i]);
    out.push(`<p>${p.map(mdInline).join('<br>')}</p>`);
  }
  return out.join('');
}
// (as plain text: a tooltip, a line in a list)
export const mdPlain = t => String(t || '').replace(/```[^\n]*\n?/g, '').replace(/^[ \t]*\|?[ \t]*:?-{2,}[-|: \t]*\n?/gm, '').replace(/^#{1,6}\s+/gm, '').replace(/^\s*[-*+]\s+/gm, '· ')
  .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1').replace(/\*\*([^*]+)\*\*/g, '$1').replace(/(^|[^*\w])\*([^*\s][^*]*)\*/g, '$1$2').replace(/`([^`]+)`/g, '$1')
  .replace(/^[ \t]*\|(.*)\|[ \t]*$/gm, (m, x) => x.split('|').map(c => c.trim()).join(' · ')).replace(/\n{3,}/g, '\n\n').trim();
export const mdLine = t => mdPlain(t).split('\n').map(x => x.replace(/^[ ·]+|[ ·]+$/g, '')).find(Boolean) || '';  // (the first with text, without its list's dot)
// one line that Markdown shows as it is (no marks, no link, no list): nothing to preview
const isPlainLine = t => (s => /^[^\n*_`\[\]|#<>]*$/.test(s) && !/^([-+]|\d+[.)])\s|https?:\/\//.test(s))(String(t ?? '').trim());
// a description's field: its Markdown as it will look, below it (not of a plain line)
export const mdPrev = t => `<div class="mdprev md${isPlainLine(t) ? ' plain' : ''}">${mdHtml(t)}</div>`;
export const mdBlock = t => String(t || '').trim() ? `<div class="md">${mdHtml(t)}</div>` : '';
// what a job did (kind): an update (what is needed), one stage, or a test run
export const KIND = {build: 'update', compile: 'build', configure: 'configure', install: 'install', clean: 'clean', test: 'test run'};
export const kindOf = b => KIND[(b && b.kind) || 'build'] + (b && b.target ? ` of ${esc(b.target)}` : '');  // (HTML: a test may be a regex)
// A name with '/' (an environment, a variant) that breaks only after one, never in a part; lead: HTML before it, in its first part
export const partsHtml = (name, lead = '') => esc(name).split('/').map((p, i, a) => `<span class="ep">${i ? '' : lead}${p}${i < a.length - 1 ? '/' : ''}</span>`).join('<wbr>');
export const badge = s => `<span class="badge ${cls(s)}">${esc(s)}</span>`;
export const ACTIVE = ['queued', 'starting', 'running'];
const svg = d => `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
export const STAGE_ICON = {
  update: svg('<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4v7h-7"/>'),
  configure: svg('<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>'),
  compile: svg('<path d="M13 7l4 4"/><path d="M4 20l9.5-9.5"/><path d="M11 5l3-3 8 8-3 3z"/>'),
  install: svg('<path d="M12 3v12"/><path d="M7 10l5 5 5-5"/><path d="M5 20h14"/>'),
  test: svg('<path d="M9 3h6"/><path d="M10 3v6l-5 9a2 2 0 0 0 1.7 3h10.6a2 2 0 0 0 1.7-3l-5-9V3"/><path d="M7.5 15h9"/>'),
  clean: svg('<path d="M4 7h16"/><path d="M6 7l1 13h10l1-13"/><path d="M10 11v5M14 11v5"/><path d="M9 7V4h6v3"/>'),
};
// What a thing is, as a small icon before its name: a code, a machine, an environment, a variant, a study; the views
const ICON = {
  code: '<path d="M16 18l6-6-6-6"/><path d="M8 6l-6 6 6 6"/>',
  machine: '<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/>',
  env: '<path d="M12 2 2 7l10 5 10-5-10-5z"/><path d="M2 17l10 5 10-5"/><path d="M2 12l10 5 10-5"/>',
  variant: '<path d="M6 3v12"/><circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M18 9a9 9 0 0 1-9 9"/>',
  study: '<path d="M3 3v18h18"/><path d="M7 14l4-4 3 3 6-6"/>',
  builds: '<path d="M13 7l4 4"/><path d="M4 20l9.5-9.5"/><path d="M11 5l3-3 8 8-3 3z"/>',
  config: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
  recent: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  x: '<path d="M18 6 6 18"/><path d="M6 6l12 12"/>',
};
export const ico = (n, title) => `<svg class="nic nic-${n}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${title ? `<title>${esc(title)}</title>` : ''}${ICON[n]}</svg>`;
export function fmtLeft(s) { return s < 60 ? '<1m' : s < 3600 ? `${Math.round(s / 60)}m` : `${Math.floor(s / 3600)}h ${Math.round(s % 3600 / 60)}m`; }
export function fmtBytes(n) { return n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.round(n / 1024)} kB`; }
export function fmtMem(kb) { return kb >= 1048576 * 0.95 ? `${(kb / 1048576).toFixed(1)} GB` : `${Math.round(kb / 1024)} MB`; }
export function ago(t) {
  if (!t) return '';
  const s = Date.now() / 1000 - t;
  return s < 90 ? `${Math.round(s)}s ago` : s < 5400 ? `${Math.round(s / 60)}m ago` : s < 86400 ? `${Math.round(s / 3600)}h ago` : `${Math.round(s / 86400)}d ago`;
}
// the time itself, to the second (a build matched to a Slurm job, a module change)
const fmtStamp = t => t ? new Date(t * 1000).toLocaleString(undefined, {year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit'}) : '';
export const agoT = t => t ? `<span class="when" title="${esc(fmtStamp(t))}">${ago(t)}</span>` : '';  // (HTML: the time in its title)
export const agoTip = t => t ? `${ago(t)} (${fmtStamp(t)})` : '';  // (plain: for a title)
export function dur(b) {
  if (!b || !b.started) return '';
  const s = (b.finished || Date.now() / 1000) - b.started;
  return s < 90 ? `${Math.round(s)}s` : `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`;
}
const onBranch = b => b.branch && !b.sha.startsWith(b.branch) ? ` on ${esc(b.branch)}` : '';  // (none for a commit hash)
export const shaText = b => b && b.sha ? `${b.sha.slice(0, 10)}${onBranch(b)}${b.dirty ? ' +changes' : ''}` : '';
// What is clicked but is neither a link nor a button, by keyboard too (Enter, space: lib/keys.js wireActKeys): on, of a
// choice, whether it is the one; foldBtn: the ▸ or ▾ of something that opens and closes (what: 'the edit'), ROW_TAB: a
// row or a cell of a table, which stays one
export const asBtn = (on = null) => ` role="button" tabindex="0"${on === null ? '' : ` aria-pressed="${!!on}"`}`;
export const foldBtn = (open, what) => `${asBtn()} aria-expanded="${!!open}" aria-label="open or close ${esc(what || 'it')}"`;
export const ROW_TAB = ' tabindex="0"';
// a button that closes something: ✕, named (attrs: its data-… for the handler; title: its key too, 'Close (Esc)')
export const closeBtn = (attrs, label = 'Close', cls = 'small', title = label) => `<button class="${cls} icon" ${attrs} title="${esc(title)}" aria-label="${esc(label)}">${ico('x')}</button>`;
// Changed since it was opened (a Save refused: 409; or seen on disk meanwhile): load it, or save it anyway
export const CHANGED = 'Changed since you opened it (in its files or another page): Save would overwrite that.';
export const MEANWHILE = 'Changed on disk meanwhile (or in another page): Save would overwrite that.';
export const conflictHtml = msg => !msg ? '' : `<div class="banner warn conflict" role="alert" style="margin:8px 0 0">${esc(msg)} <span class="row" style="display:inline-flex">`
  + '<button class="small" data-conflict="load" title="Discard yours: it as it is now">Load it</button>'
  + '<button class="small" data-conflict="force" title="Write yours over it">Save mine anyway</button></span></div>';
// An error of the API: status (0: no answer), data (its JSON: error, and a FieldError's path, step; a 409's conflict, …)
export class ApiError extends Error {
  constructor(msg, status, data) { super(msg); this.name = 'ApiError'; this.status = status; this.data = data || {}; }
}
export async function api(path, body, opts) {
  try { return await ask(path, body, opts); } finally { if (pressing()) await new Promise(unpressed); }  // (a button held down: its click first)
}
// What asks a machine is asked in the background (asks.py): the server says whom it waits for (202 {ask, on, since}), and it
// is asked for again until it is there: the caller gets it as if it had been the answer. onwait({on, since, what}): told it
// waits. Aborted: no longer followed (the machine's work goes on)
async function ask(path, body, {signal, keepalive, onwait} = {}, again = false) {
  const [j, asked] = await answerOf(fetch(path, body === undefined ? {signal, headers: ASKS} : {method: 'POST', headers: {'Content-Type': 'application/json', ...ASKS}, body: JSON.stringify(body), signal, keepalive}));
  if (!asked) return j;
  if (onwait) onwait({on: j.on, since: j.since, what: j.what});
  for (let i = 0; ; i++) {
    await new Promise((ok, no) => {
      const t = setTimeout(ok, ASK_AGAIN[i] ?? 2000);
      if (signal) signal.addEventListener('abort', () => { clearTimeout(t); no(Object.assign(new Error('Aborted'), {name: 'AbortError'})); }, {once: true});
    });
    try {
      const [x, still] = await answerOf(fetch(`/api/ask/${j.ask}`, {signal}));
      if (!still) return x;
    } catch (e) {
      if (!(e instanceof ApiError) || e.status !== 404 || !e.data.ask_gone) throw e;
      if (body === undefined && !again) return ask(path, body, {signal, onwait}, true);  // (shipyard was restarted: asked once more)
      throw new ApiError('shipyard was restarted meanwhile: whether it was done is not known', 404, e.data);
    }
  }
}
const ASKS = {'X-Shipyard-Ask': '1'}, ASK_AGAIN = [300, 600, 1000];  // (ms; then every 2 s)
async function answerOf(fetching) {  // ([its JSON, whether it says whom it waits for]; an error said by the server, or none: an ApiError)
  let r;
  try { r = await fetching; } catch (e) {
    if (e.name === 'AbortError') throw e;  // (aborted: as it was)
    throw new ApiError('No answer from shipyard serve', 0, {});
  }
  const j = await r.json().catch(() => ({error: `HTTP ${r.status}`}));
  if (!r.ok) throw new ApiError(j.error || `HTTP ${r.status}`, r.status, j);
  return [j, r.status === 202 && !!j.ask];
}
// An answer the server keeps (kept.py): {data (null: none known yet), same: it is the one had of it (304: the same object),
// working: it is being worked out anew, at: as of when}; its ETag sent along. now: after an action of the user's, waited for longer
const had = new Map(), tags = new WeakMap();  // ({path: the last answer}, the last 12 asked for; its ETag by the answer)
export async function apiKept(path, {now = false} = {}) {
  const was = had.get(path);
  try {
    let r;
    try { r = await fetch(`${path}${path.includes('?') ? '&' : '?'}kept=1${now ? '&now=1' : ''}`, was ? {headers: {'If-None-Match': tags.get(was)}} : {}); }
    catch (e) { throw new ApiError('No answer from shipyard serve', 0, {}); }
    const of = {working: r.headers.get('X-Shipyard-Working') === '1', at: +r.headers.get('X-Shipyard-At') || null};
    if (r.status === 304) { keep(path, was); return {data: was, same: true, ...of}; }
    const j = await r.json().catch(() => ({error: `HTTP ${r.status}`})), tag = r.headers.get('ETag');
    if (!r.ok) throw new ApiError(j.error || `HTTP ${r.status}`, r.status, j);
    if (r.status === 202) return {data: null, same: false, working: true, at: null};
    if (tag) { tags.set(j, tag); keep(path, j); } else had.delete(path);
    return {data: j, same: false, ...of};
  } finally { if (pressing()) await new Promise(unpressed); }  // (as api)
}
function keep(path, data) {
  had.delete(path); had.set(path, data);
  for (const k of [...had.keys()].slice(0, -12)) had.delete(k);
}
export const tagOf = x => tags.get(x) || x;  // (what an answer is, to compare: its ETag; of another: itself)
export const q = o => new URLSearchParams(o).toString();
export const sumOf = o => Object.values(o || {}).reduce((a, b) => a + b, 0);
export function wireMdPreview() {
  document.addEventListener('input', ev => {  // (as mdPrev drew it)
    if (!ev.target.matches || !ev.target.matches('textarea[data-md]')) return;
    const pv = ev.target.nextElementSibling; if (pv && pv.classList.contains('mdprev')) { pv.innerHTML = mdHtml(ev.target.value); pv.classList.toggle('plain', isPlainLine(ev.target.value)); }
  });
}
// a button busy (off meanwhile: it loses the focus, there again after, unless the user went on)
const pulsed = new WeakSet();
export function pulse(el, on) {
  if (!el) return;
  if (on && document.activeElement === el) pulsed.add(el);
  el.classList.toggle('busy', on); el.disabled = on;
  if (!on && pulsed.delete(el) && document.activeElement === document.body) el.focus({preventScroll: true});
}
export const nfmt = n => Number(n || 0).toLocaleString('en-US');
export const fmtWhen = t => t ? new Date(t * 1000).toLocaleString(undefined, {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'}) : '';
export const fmtWhenS = t => t ? new Date(t * 1000).toLocaleString(undefined, {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit'}) : '';  // (to the second)
// node-hours; pre: what comes before the number (~, ≤), not before a '<0.01'
export const fmtH = (h, pre = '') => h == null ? '' : h > 0 && h < 0.005 ? '<0.01' : pre + (h === 0 ? '0' : h < 10 ? h.toFixed(2) : h.toFixed(1));
export const fmtSecs = s => s == null ? '' : s < 90 ? `${Math.round(s)}s` : s < 5400 ? `${Math.floor(s / 60)}m ${Math.round(s % 60)}s` : `${Math.floor(s / 3600)}h ${Math.round(s / 60 % 60)}m`;
export const valText = v => Array.isArray(v) ? v.join('x') : String(v);
export const sortedJson = v => JSON.stringify(v, (k, x) => x && typeof x === 'object' && !Array.isArray(x) ? Object.fromEntries(Object.keys(x).sort().map(n => [n, x[n]])) : x);
// A path where it would be cut off: ~ for the home directory (the server's: setHome, from /api/state or /api/config);
// a long one (over 28 characters, more than 3 parts) '…/' and its last two parts. Its full text in a title.
let HOME = '';
export function setHome(h) { HOME = h || ''; }
const tildePath = (p, home = HOME) => home && (p === home || p.startsWith(home + '/')) ? '~' + p.slice(home.length) : p;
// a path as Tab in bash types it, to paste into a shell (names.sh_path: the same rule): a backslash before space, tab and
// ! " $ & ' ( ) * : ; < = > ? @ [ \ ` { |, before ~ and # if first; one with a newline (a backslash would lose it) $'…' whole
const SH_RE = /[ \t!"$&'()*:;<=>?@[\\`{|]|^[~#]/g;
export const shPath = p => !p ? '' : p.includes('\n') ? `$'${p.replace(/[\\']/g, '\\$&').replace(/\n/g, '\\n')}'` : p.replace(SH_RE, '\\$&');
// of a path shown (t: as tildePath made it, maybe shortened; raw: the path): escaped, the ~ shipyard put first kept
const shShown = (t, raw) => t === raw || !t.startsWith('~') || raw.startsWith('~') ? shPath(t)
  : t.includes('\n') ? '~/' + shPath(t.slice(2)) : '~' + shPath(t.slice(1));
export const shTilde = p => p ? shShown(tildePath(p), p) : '';
// a file or directory whole, in text: ~ for the home, broken after a '/', not inside a name (nor after its '-', but for
// one that may be longer than the line); its full path in the title; escaped as in a shell (shPath)
export const fileHtml = p => `<code title="${esc(shPath(p))}">${shTilde(p).split('/').map(x => x.includes('-') && x.length <= 36 ? `<span class="nobr">${esc(x)}/</span>` : esc(x) + '/').join('<wbr>').replace(/\/(<\/span>)?$/, '$1')}</code>`;
function tailPath(p, n = 2) {
  const parts = p.split('/');
  return p.length > 28 && parts.length > n + 1 ? (p.startsWith('~/') ? '~/…/' : '…/') + parts.slice(-n).join('/') : p;
}
// (shortened first, then escaped: a cut never falls after a backslash)
export const shortPath = p => p ? shShown(tailPath(tildePath(p)), p) : '';
// a path too long for its line (over max characters, as it is: not escaped): its first part, '/…/', and as many of its
// last as fit (at least one)
function midPath(p, max) {
  const parts = p.split('/'), first = p.startsWith('/') ? 2 : 1;  // (of an absolute path the first is '')
  if (p.length <= max || parts.length < first + 2) return p;
  const head = parts.slice(0, first).join('/') + '/…/';
  let i = parts.length - 1, tail = parts[i];
  while (i > first + 1 && (head + parts[i - 1] + '/' + tail).length <= max) tail = parts[--i] + '/' + tail;
  return head + tail;
}
// a path with a button that copies it (also where the clipboard API is not allowed: plain http); max: shown in at most
// so many characters, its full text in a title (and copied); shown, in the title and copied escaped as in a shell (shPath)
export const pathCopy = (p, what = 'the path', max = 0) => p ? `<span class="mono"${max ? ` title="${esc(shPath(p))}"` : ''}>${esc(shPath(max ? midPath(p, max) : p))}</span> <button class="small" data-copy="${esc(shPath(p))}" title="Copy ${esc(what)} to the clipboard">Copy</button>` : '';
function copyText(text) {
  const ok = () => toast(`Copied: ${text}`);
  const old = () => { const t = document.createElement('textarea'); t.value = text; t.style.position = 'fixed'; t.style.opacity = '0'; document.body.appendChild(t); t.select();
    try { document.execCommand('copy') ? ok() : toast(text); } catch { toast(text); } t.remove(); };
  if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(ok, old); else old();
}
export function wireCopy() {
  document.addEventListener('click', ev => { const b = ev.target.closest('[data-copy]'); if (b) { ev.preventDefault(); copyText(b.dataset.copy); } });
}
export const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
export const fmtSize = n => n < 1024 ? `${n} B` : fmtBytes(n);
