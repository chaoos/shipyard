// Widgets of every view: the combo box, dropdowns of boxes, Markdown fields, code editors and views (highlighted), sortable tables
import {TAB_EDITORS, tabOn, tabsHtml} from './keys.js';
import {lnOptsHtml, logOpt} from './log.js';
import {mdHtml} from './md.js';
import {findByKey, focusKey} from './paint.js';
import {isPhone} from './phone.js';
import {sortCmp, textSortVal} from './sorting.js';
import {$, esc} from './util.js';
// A field of a form with its label: tied to its one control (by its id, else one it gets: fl-…); with none or several
// (boxes, a table, words) the label names the group. after: what comes below (a hint), not looked at for controls. The
// ids go on counting: for what is drawn by the user's actions, not by each poll (its HTML would always be another)
let fieldSeq = 0;
const CONTROL = /<(?:input|textarea|select)\b(?![^>]*\stype="(?:hidden|button|submit)")[^>]*>/g;
export function fieldRow(label, input, after = '') {
  const own = input.replace(/<label\b[^>]*>[\s\S]*?<\/label>/g, '').match(CONTROL) || [];  // (one in a label of its own is named)
  if (own.length !== 1) {
    const id = label ? `fl-${++fieldSeq}` : '';
    return `<label${id && ` id="${id}"`}>${label}</label><div${id && ` role="group" aria-labelledby="${id}"`}>${input}${after}</div>`;
  }
  const has = /\sid="([^"]*)"/.exec(own[0]), id = has ? has[1] : `fl-${++fieldSeq}`;
  return `<label for="${id}">${label}</label><div>${has ? input : input.replace(own[0], t => t.replace(/^<\w+/, `$& id="${id}"`))}${after}</div>`;
}
// A combo box: a text field (any text) with a list of suggestions [[name, group], ...] that opens with ▾, ↓ or
// typing, filters by what is typed (multi: by the last word, and picking replaces that word), and is picked with
// a click, or ↑ ↓ and Enter; Esc closes it. The page re-renders often: its state (combo) survives that.
const comboOpts = {};
export let combo = null;  // {id, hi}: the open list
// o: attrs (more attributes of the field, e.g. data-s="build_target"), cls (its class), full (as wide as its place),
// width (of the field), title, pick (value, field) => …: what a pick does instead of filling the field (e.g. add a value),
// none: what the list says when it has nothing to offer, paths: its group headings are file names (kept as written).
export function comboHtml(id, val, opts, ph, multi = false, o = {}) {
  comboOpts[id] = {opts, multi, pick: o.pick, none: o.none, paths: o.paths};
  return `<span class="combo${o.full ? ' full' : ''}"><input type="text" id="${id}" ${o.attrs || ''} class="${o.cls || 'mono'}" value="${esc(val)}" placeholder="${esc(ph)}" spellcheck="false" autocomplete="off" role="combobox" aria-expanded="false" aria-controls="${id}-pop" aria-autocomplete="list"${o.title ? ` title="${esc(o.title)}"` : ''}${o.width ? ` style="width:${o.width}"` : ''}>`
    + (n => `<button class="combo-btn" data-combo-btn="${id}" tabindex="-1" title="${n} suggestions" aria-label="${n} suggestions" ${n ? '' : 'disabled'}>▾</button>`)(typeof opts === 'function' ? 1 : opts.length)
    + `<div class="combo-pop" id="${id}-pop" role="listbox" aria-label="suggestions" data-combo-pop="${id}" hidden></div></span>`;
}
function comboWord(id) {  // the text the list filters by
  const inp = $('#' + id), o = comboOpts[id];
  if (!inp || !o) return '';
  return o.multi ? inp.value.slice(0, inp.selectionStart ?? inp.value.length).split(/\s+/).pop() : inp.value.trim();
}
const comboList = id => { const o = comboOpts[id]; return !o ? [] : typeof o.opts === 'function' ? o.opts() : o.opts; };  // (opts: a list, or a function giving it now)
function comboMatches(id) {
  const o = comboOpts[id], q = combo && combo.id === id && combo.all ? '' : comboWord(id).toLowerCase();
  if (!o) return [];
  const hits = comboList(id).filter(([x]) => !q || x.toLowerCase().includes(q));
  if (q) hits.sort((a, b) => (a[0].toLowerCase().startsWith(q) ? 0 : 1) - (b[0].toLowerCase().startsWith(q) ? 0 : 1));
  return hits;
}
// A phone's list: above its field where the window, less the bar at its bottom (html's scroll-padding: css/phone.css), ends too
// soon below it and there is more room above; no higher than that room
function comboPlace(pop, inp) {
  pop.classList.remove('up');
  if (pop.style.maxHeight) pop.style.maxHeight = '';
  if (!isPhone()) return;
  const r = inp.getBoundingClientRect(), s = getComputedStyle(document.documentElement);
  const below = innerHeight - parseFloat(s.scrollPaddingBottom) - r.bottom, above = r.top - parseFloat(s.scrollPaddingTop), up = pop.offsetHeight > below && above > below;
  pop.classList.toggle('up', up);
  pop.style.maxHeight = `${Math.max(72, Math.min(340, up ? above : below))}px`;
}
const COMBO_MAX = 300;
export function comboRender() {
  if (!combo) return;
  const pop = $(`[data-combo-pop="${combo.id}"]`), inp = $('#' + combo.id);
  if (!pop || !inp) { combo = null; return; }
  const all = comboMatches(combo.id), hits = all.slice(0, COMBO_MAX), q = combo.all ? '' : comboWord(combo.id).toLowerCase();
  combo.hi = Math.min(combo.hi, hits.length - 1);
  const mark = x => { const i = q ? x.toLowerCase().indexOf(q) : -1; return i < 0 ? esc(x) : esc(x.slice(0, i)) + '<b>' + esc(x.slice(i, i + q.length)) + '</b>' + esc(x.slice(i + q.length)); };
  let html = '', group = null;
  hits.forEach(([x, g, hint], i) => {  // (hint: shown faint after it, e.g. a column's first value)
    if (g !== group && !q) { group = g; html += `<div class="cg${comboOpts[combo.id].paths ? ' path' : ''}">${esc(g)}</div>`; }
    html += `<div class="co${i === combo.hi ? ' hi' : ''}" id="${combo.id}-o${i}" role="option" aria-selected="${i === combo.hi}" data-combo-i="${i}" title="${esc(x)} (${esc(g)})">${mark(x)}${hint ? ` <span class="chint">${esc(hint)}</span>` : ''}</div>`;
  });
  if (all.length > hits.length) html += `<div class="cmore">${all.length - hits.length} more: type to narrow</div>`;
  const none = comboOpts[combo.id].none;
  if (!hits.length && none && !comboList(combo.id).length) html += `<div class="cnone">${esc(none)}</div>`;
  else if (!hits.length) html += `<div class="cnone">no suggestion matches${q ? ` <code>${esc(q)}</code>` : ''}: Enter takes the text as it is</div>`;
  pop.innerHTML = html; pop.hidden = false; inp.setAttribute('aria-expanded', 'true'); combo.pop = pop;
  comboPlace(pop, inp);
  const h = pop.querySelector('.co.hi');
  if (h) { h.scrollIntoView({block: 'nearest'}); inp.setAttribute('aria-activedescendant', h.id); } else inp.removeAttribute('aria-activedescendant');
}
// all: the whole list (opened with ▾ or ↓), the current value marked; typing filters again
function comboOpen(id, hi = -1, all = false) {
  if (combo && combo.id !== id) comboClose();  // (another's, its ▾ pressed while this one is open)
  if (all) { const w = comboWord(id), i = comboList(id).findIndex(([x]) => x === w); if (i >= 0 && i < COMBO_MAX) hi = i; }
  combo = {id, hi, all}; comboRender();
}
function comboClose() {
  if (!combo) return;
  const pop = $(`[data-combo-pop="${combo.id}"]`), inp = $('#' + combo.id);
  if (pop) pop.hidden = true;
  if (inp) { inp.setAttribute('aria-expanded', 'false'); inp.removeAttribute('aria-activedescendant'); }
  combo = null;
}
function comboPick(id, i) {
  const inp = $('#' + id), hit = comboMatches(id)[i], o = comboOpts[id];
  if (!inp || !hit) return;
  if (o.pick) { comboClose(); return o.pick(hit[0], inp); }
  if (o.multi) {  // (replaces the word at the cursor; then a space for the next one)
    const at = inp.selectionStart ?? inp.value.length, before = inp.value.slice(0, at).replace(/\S*$/, ''), after = inp.value.slice(at).replace(/^\S*/, '');
    inp.value = before + hit[0] + (after.trim() ? after : ' ');
    const pos = before.length + hit[0].length + 1;
    inp.setSelectionRange(pos, pos);
  } else inp.value = hit[0];
  comboClose();
  inp.focus();
  inp.dispatchEvent(new Event('input', {bubbles: true}));
  comboClose();  // (the input event would open it again)
}
export function wireCombo() {
  document.addEventListener('mousedown', ev => {  // (mousedown: before the field loses focus)
    const btn = ev.target.closest('[data-combo-btn]'), opt = ev.target.closest('[data-combo-i]');
    if (btn) { ev.preventDefault(); const id = btn.dataset.comboBtn; combo && combo.id === id ? comboClose() : ($('#' + id).focus(), comboOpen(id, -1, true)); return; }
    if (opt) { ev.preventDefault(); return comboPick(opt.closest('[data-combo-pop]').dataset.comboPop, +opt.dataset.comboI); }
    if (combo && !ev.target.closest('.combo')) comboClose();
  });
  document.addEventListener('input', ev => { if (comboOpts[ev.target.id] && document.activeElement === ev.target) comboOpen(ev.target.id, comboWord(ev.target.id) ? 0 : -1); });
  document.addEventListener('focusout', ev => { if (combo && ev.target.id === combo.id) setTimeout(() => { if (combo && document.activeElement && document.activeElement.id !== combo.id) comboClose(); }, 0); });
  document.addEventListener('keydown', ev => {
    const id = ev.target.id;
    if (!comboOpts[id]) return;
    const n = Math.min(comboMatches(id).length, COMBO_MAX);
    if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
      ev.preventDefault();
      if (!combo || combo.id !== id) return comboOpen(id, -1, true);
      if (!n) return;
      combo.hi = ev.key === 'ArrowDown' ? (combo.hi + 1) % n : combo.hi <= 0 ? n - 1 : combo.hi - 1;
      return comboRender();
    }
    if (ev.key === 'Escape' && combo) { ev.preventDefault(); ev.stopImmediatePropagation(); return comboClose(); }
    if ((ev.key === 'Enter' || ev.key === 'Tab') && combo && combo.id === id && combo.hi >= 0) {
      ev.preventDefault(); ev.stopImmediatePropagation(); return comboPick(id, combo.hi);
    }
    if (ev.key === 'Enter' && comboOpts[id].pick && ev.target.value.trim()) {  // (a combo that adds: the text typed)
      ev.preventDefault(); ev.stopImmediatePropagation(); comboClose(); return comboOpts[id].pick(ev.target.value.trim(), ev.target);
    }
    if (ev.key === 'Enter') comboClose();
  }, true);
  // (the page re-renders its parts often: an open list follows its field into the new part)
  new MutationObserver(() => { if (combo && !(combo.pop && combo.pop.isConnected)) comboRender(); }).observe(document.body, {childList: true, subtree: true});
}
// A Markdown field (ta: its textarea's HTML): tabs text | preview over it. Under preview the textarea stays, hidden (read,
// drafts and its errors as before; an error taken to it shows text again: mdText), the preview in its place, as high at
// least. keep: 'FORM:FIELD'; the tab chosen is no change and not kept, a redraw of the same form keeps it
const mdShown = new Map();  // (keep → the field's height as preview was chosen: of one form)
let mdForm = null;
export function mdField(ta, value, keep, label = 'description') {
  const form = keep.slice(0, keep.lastIndexOf(':'));
  if (form !== mdForm) { mdShown.clear(); mdForm = form; }  // (another form: text)
  const h = mdShown.get(keep), on = h !== undefined;
  return `<div class="mdf" data-keep="${esc(keep)}">${tabsHtml([['text', 'text'], ['preview', 'preview']], on ? 'preview' : 'text', 'mdtab', {label: `${label}: Markdown`, cls: 'tabs mdtabs'})}${on ? ta.replace(/^<textarea\b/, '$& hidden') : ta}<div class="mdprev md"${on ? (h ? ` style="min-height:${h}px"` : '') : ' hidden'}>${on ? mdPv(value) : ''}</div></div>`;
}
const mdPv = t => String(t || '').trim() ? mdHtml(t) : '<p class="meta">nothing yet</p>';
function mdTab(f, to, mouse = false) {
  const ta = f.querySelector(':scope > textarea'), pv = f.querySelector(':scope > .mdprev'), keep = f.dataset.keep;
  if (to === 'preview') {
    if (!ta.hidden) { const h = ta.offsetHeight; pv.style.minHeight = h ? h + 'px' : ''; mdShown.set(keep, h); }
    pv.innerHTML = mdPv(ta.value);
  } else mdShown.delete(keep);
  ta.hidden = to === 'preview'; pv.hidden = !ta.hidden;
  tabOn(f.querySelector(':scope > .mdtabs'), 'mdtab', to);
  if (to === 'text' && mouse) ta.focus();  // (its caret where it was; by keys: on the tab)
}
// a field an error is taken to: its text shown (were it a Markdown field under preview)
export function mdText(el) { const f = el && el.hidden && el.parentElement; if (f && f.matches('.mdf')) mdTab(f, 'text'); }
export function wireMdFields() {
  document.addEventListener('click', ev => {
    const t = ev.target.closest && ev.target.closest('.mdf > .mdtabs [data-mdtab]');
    if (t) mdTab(t.closest('.mdf'), t.dataset.mdtab, ev.detail > 0);
  });
}

// --- Syntax highlighting: shell, Python, TOML and text with placeholders; editors and views with line numbers ---
const HL_KW = {
  sh: new Set('if then else elif fi for while until do done case esac in function return exit export source local set unset shift break continue select time readonly declare trap eval exec'.split(' ')),
  py: new Set('def class return if elif else for while in not and or is None True False import from as with try except finally raise pass break continue lambda yield global nonlocal assert del async await'.split(' ')),
  toml: new Set(['true', 'false'])};
const HL_PH = /\{\{?(?:(?:[A-Za-z_][\w-]*|\d+):[\w-]+\.(?:env|prefix|build|src|variant)|(?:(?:[A-Za-z_]\w*|\d+)\.[A-Za-z_]\w*|(?:sbatch:)?[A-Za-z_]\w*)(?:\[\d+\])?|(?=(?:[\w \t\[\]().,+\-*/%]|(?<=\bsbatch):)*[A-Za-z_])(?:[\w \t\[\]().,+\-*/%]|(?<=\bsbatch):)*[-+*/%(](?:[\w \t\[\]().,+\-*/%]|(?<=\bsbatch):)*)\}\}?/y;  // ({name}, {name[0]}, {a[0] * b[0]}, {7.prefix})
const HL_RULES = {  // [class, sticky regex, where: 'line' (at a line's start), 'word' (not after a word character)]
  sh: [['hb', /[ \t]*#SBATCH[^\n]*/y, 'line'], ['hc', /#[^\n]*/y, 'space'], ['hs', /'[^']*'?/y], ['dq', /"(?:\\[\s\S]|[^"\\])*"?/y],
       ['hv', /\$\{[^}\n]*\}?|\$[A-Za-z_]\w*|\$[0-9@#?*$!-]/y], ['hp', HL_PH], ['w', /[A-Za-z_][\w-]*/y, 'word'], ['hn', /\d+(?:\.\d+)?\b/y, 'word']],
  py: [['hc', /#[^\n]*/y], ['hs', /(?:[rRbBuUfF]{1,2})?(?:"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?)/y],
       ['ht', /@[\w.]+/y, 'line'], ['w', /[A-Za-z_]\w*/y, 'word'], ['hn', /\d[\d_]*(?:\.\d*)?(?:[eE][-+]?\d+)?/y, 'word']],
  toml: [['hc', /#[^\n]*/y], ['ht', /[ \t]*\[\[?[^\]\n]*\]\]?/y, 'line'], ['hk', /[ \t]*[A-Za-z0-9_.\-"]+(?=[ \t]*=)/y, 'line'],
         ['hs', /"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)|"(?:\\.|[^"\\\n])*"?|'[^'\n]*'?/y], ['hp', HL_PH], ['w', /[A-Za-z_]\w*/y, 'word'], ['hn', /[-+]?\d[\d_]*(?:\.\d*)?(?:[eE][-+]?\d+)?/y, 'word']],
  text: [['hc', /[ \t]*[#!][^\n]*/y, 'line'], ['hp', HL_PH], ['hv', /\$\{[^}\n]*\}|\$[A-Za-z_]\w*/y], ['hn', /[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?/y, 'word']]};
function hlTokens(text, lang) {  // [[class or '', text]]
  const rules = HL_RULES[lang] || HL_RULES.text, out = [];
  let i = 0, plain = '';
  const flush = () => { if (plain) out.push(['', plain]); plain = ''; };
  while (i < text.length) {
    const prev = i ? text[i - 1] : '\n';
    let hit = null;
    for (const [cls, re, where] of rules) {
      if (where === 'line' && prev !== '\n') continue;
      if (where === 'space' && !/\s/.test(prev)) continue;
      if (where === 'word' && /[\w.$-]/.test(prev)) continue;
      re.lastIndex = i;
      const m = re.exec(text);
      if (m && m[0]) { hit = [cls, m[0]]; break; }
    }
    if (!hit) { plain += text[i++]; continue; }
    flush();
    let [cls, t] = hit;
    if (cls === 'w') cls = (HL_KW[lang] || new Set()).has(t) ? 'hk' : '';
    if (cls === 'dq') {  // (a shell string: its variables and placeholders too)
      for (const [c2, t2] of hlTokens(t, 'dqin')) out.push([c2 || 'hs', t2]);
    } else out.push([cls, t]);
    i += hit[1].length;
  }
  flush();
  return out;
}
HL_RULES.dqin = [['hv', /\$\{[^}\n]*\}?|\$[A-Za-z_]\w*|\$[0-9@#?*$!-]/y], ['hp', HL_PH]];
// [[class, text, as]]: the tokens, a placeholder in a comment or a string a piece of its own as 'hp' (filled all the same)
const PH_IN = new RegExp(`((?<!\\$)${HL_PH.source})`);
export const hlPieces = (text, lang) => hlTokens(text, lang).flatMap(([c, t]) => /^h[csb]$/.test(c)
  ? t.split(PH_IN).map((x, k) => [c, x, k % 2 ? 'hp' : c]).filter(x => x[1]) : [[c, t, c]]);
// the HTML of a text's lines (one .l each, with its number); mark(as, text): a class more for a piece, or ''
function hlLines(text, lang, mark = null) {
  const lines = [['']];
  let cur = lines[0];
  for (const [c0, t, as] of mark ? hlPieces(String(text ?? ''), lang) : hlTokens(String(text ?? ''), lang)) {
    const cls = [c0, mark ? mark(as, t) : ''].filter(Boolean).join(' ');
    t.split('\n').forEach((part, k) => {
      if (k) { cur = ['']; lines.push(cur); }
      if (part) cur[0] += cls ? `<span class="${cls}">${esc(part)}</span>` : esc(part);
    });
  }
  return lines.map((l, i) => `<span class="l" data-n="${i + 1}">${l[0] || ''}</span>`).join('');
}
// The marks of an editor's tokens by its data-hlmark (name → mark(cls, text)); an editor drawn again with them
export const hlMarks = {};
export const cedPaint = ta => { ta.previousElementSibling.innerHTML = hlLines(ta.value, ta.dataset.lang, hlMarks[ta.dataset.hlmark] || null); };
export function cedRepaint(root) { for (const ta of root.querySelectorAll('textarea.ced-ta[data-hlmark]')) cedPaint(ta); }
export const langOf = name => /\.py$/.test(name || '') ? 'py' : /\.(sh|bash|sbatch)$/.test(name || '') ? 'sh' : /\.toml$/.test(name || '') ? 'toml' : 'text';
// An editor enlarged (or made smaller) by its corner, as a textarea: its height kept, by which field it is, while
// the page is open (a form drawn again: as it was)
const cedSizes = new Map();
function cedKey(ta) {
  const a = ['id', 'data-f', 'data-s', 'data-c'].find(k => ta.hasAttribute(k) && !(k === 'id' && ta.id.startsWith('fl-')));  // (fieldRow's: another each time)
  if (a) return `${a}=${ta.getAttribute(a)}`;
  const r = ta.getAttribute('data-r') || '';
  return `r=${r}#${[...document.querySelectorAll(`textarea[data-r="${CSS.escape(r)}"]`)].indexOf(ta)}`;
}
let cedObs = null;  // (made once an editor is: none in node)
const cedObserver = () => cedObs || (cedObs = new ResizeObserver(es => {
  for (const e of es) {
    const w = e.target, ta = w.querySelector('.ced-ta');
    if (ta && w.classList.contains('sized') && w.style.height && w.isConnected) cedSizes.set(cedKey(ta), w.style.height);
  }
}));
export function codeEnhance(root) {  // textarea[data-lang]: an editor; pre[data-lang]: a view
  for (const ta of root.querySelectorAll('textarea[data-lang]:not(.ced-ta)')) {
    const w = document.createElement('div'), inner = document.createElement('div'), hl = document.createElement('pre');
    w.className = 'ced'; inner.className = 'ced-in'; hl.className = 'ced-hl'; hl.setAttribute('aria-hidden', 'true');
    ta.classList.add('ced-ta'); ta.setAttribute('wrap', 'soft'); if (!ta.title) ta.title = 'Tab indents; Esc then Tab leaves';
    ta.setAttribute('aria-describedby', 'ced-keys');
    if (!ta.placeholder) ta.placeholder = ' ';  // (one with no example looks empty too: :placeholder-shown)
    ta.replaceWith(w); w.append(inner); inner.append(hl, ta);
    cedPaint(ta);
    const h = cedSizes.get(cedKey(ta));
    if (h) { w.classList.add('sized'); w.style.height = h; }
    cedObserver().observe(w);
  }
  for (const pre of root.querySelectorAll('pre[data-lang]:not(.cview)')) {
    pre.classList.add('cview');
    pre.innerHTML = hlLines(pre.textContent, pre.dataset.lang);
    if (pre.closest('.logbox') || pre.hasAttribute('data-bare')) continue;  // (a script view: its box already; a one-line command)
    const box = document.createElement('div');  // (a file view: in the box of the logs, with its line numbers box)
    box.className = 'logbox'; box.innerHTML = lnOptsHtml();
    pre.replaceWith(box); box.append(pre);
    pre.setAttribute('data-scriptv', ''); pre.classList.toggle('noln', !logOpt.ln);
  }
}
// Every table with a header row sorts: a click on a column's header sorts its rows by it, again the other way, a
// third time back as they came. Kept (per table, by its headers; in this browser) while the page renders it anew.
// Rows a cell spans (rowspan) move together; empty cells last; numbers, sizes (kB, MB) and times (3m 4s, 2h ago)
// by their value, text by its numbers too (r2 before r10). A cell's data-sort, if any, is its value; rows in a tfoot
// stay last, a row with data-under with the one above it; data-nosort on a table: not sorted.
let tableSorts = {};  // key (the table's headers) → {col: the header, dir: 1 | -1}
try { tableSorts = JSON.parse(localStorage.getItem('shipyard.sorts') || '{}'); } catch { }
function sortVal(td) {
  if (!td) return null;
  const ds = td.dataset.sort;
  if (ds !== undefined) return ds === '' ? null : isNaN(+ds) ? ds : +ds;
  const v = textSortVal(td.textContent);
  if (v === null) { const cb = td.querySelector('input[type=checkbox]'); return cb ? (cb.checked ? 0 : 1) : null; }
  return v;
}
export function thText(th) {  // (a select in it: by its aria-label, not its options; data-sortas: by that, e.g. not its badge's word)
  if (th.dataset.sortas) return th.dataset.sortas;
  if (!th.querySelector('select')) return th.textContent.replace(/\s+/g, ' ').trim();
  const c = th.cloneNode(true);
  c.querySelectorAll('select').forEach(x => x.replaceWith(x.getAttribute('aria-label') || ''));
  return c.textContent.replace(/\s+/g, ' ').trim();
}
function tableHead(table) {  // the leading rows of header cells only (a key/value table, th then td, has none)
  const rows = [...table.rows];
  let n = 0;
  while (n < rows.length && rows[n].cells.length && [...rows[n].cells].every(c => c.tagName === 'TH')) n++;
  if (!n || rows.length - n < 2) return null;
  const grid = [], leaves = [];  // (the column each header starts at; a leaf: none under it)
  for (let r = 0; r < n; r++) {
    let c = 0;
    for (const th of rows[r].cells) {
      while ((grid[r] || [])[c]) c++;
      const rs = th.rowSpan || 1, cs = th.colSpan || 1;
      for (let i = 0; i < rs; i++) for (let j = 0; j < cs; j++) (grid[r + i] = grid[r + i] || [])[c + j] = th;
      if (r + rs >= n) leaves.push({th, col: c, name: thText(th) || `#${c}`});
      c += cs;
    }
  }
  leaves.sort((a, b) => a.col - b.col);
  return {n, leaves, key: (table.id ? table.id + ':' : '') + leaves.map(l => l.name).join('|')};
}
function bodyGroups(table, n) {  // (a row and those its cells span)
  const groups = [];
  let left = 0;
  for (const tr of [...table.rows].slice(n)) {
    if (tr.parentNode.tagName === 'TFOOT') continue;  // (a total: stays last)
    const span = Math.max(1, ...[...tr.cells].map(c => c.rowSpan || 1)) - 1;
    if (groups.length && tr.dataset.under !== undefined) { groups[groups.length - 1].push(tr); continue; }  // (what is opened below a row: with it)
    if (left > 0) { groups[groups.length - 1].push(tr); left = Math.max(left - 1, span); }
    else { groups.push([tr]); left = span; }
  }
  return groups;
}
function cellAt(tr, col) {
  let c = 0;
  for (const td of tr.cells) { if (col < c + (td.colSpan || 1)) return td; c += td.colSpan || 1; }
  return null;
}
function sortTable(table, h) {
  const st = tableSorts[h.key], leaf = st && h.leaves.find(l => l.name === st.col);
  for (const l of h.leaves) {
    l.th.classList.toggle('sort-asc', l === leaf && st.dir > 0); l.th.classList.toggle('sort-desc', l === leaf && st.dir < 0);
    if (l === leaf) l.th.setAttribute('aria-sort', st.dir > 0 ? 'ascending' : 'descending'); else l.th.removeAttribute('aria-sort');
  }
  const head = table.rows[0], want = leaf ? `${leaf.col}:${st.dir}` : '';
  if ((head.dataset.sorted || '') === want) return;
  head.dataset.sorted = want;
  const groups = bodyGroups(table, h.n);
  groups.forEach((g, i) => { if (g[0].dataset.sortoi === undefined) g[0].dataset.sortoi = i; });  // (as it came)
  const vals = new Map(groups.map(g => [g, leaf ? sortVal(cellAt(g[0], leaf.col)) : null]));
  const order = [...groups].sort((a, b) => (leaf ? sortCmp(vals.get(a), vals.get(b), st.dir) : 0) || a[0].dataset.sortoi - b[0].dataset.sortoi);
  if (order.every((g, i) => g === groups[i])) return;
  for (const g of order) for (const tr of g) tr.parentNode.appendChild(tr);
}
export function sortTables(root = document) {
  for (const table of root.querySelectorAll('table:not([data-nosort])')) {
    const head = table.rows[0];
    if (!head || head.dataset.sortkey === '') continue;  // (looked at: not sortable)
    const h = tableHead(table);
    if (!h) { head.dataset.sortkey = ''; continue; }
    if (head.dataset.sortkey === undefined) {
      head.dataset.sortkey = h.key;
      for (const l of h.leaves) { l.th.classList.add('sortable'); l.th.tabIndex = 0; if (!l.th.title) l.th.title = 'sort by it (again: the other way, a third time: as it came)'; }
    }
    if (tableSorts[h.key] || head.dataset.sorted) sortTable(table, h);
  }
}
let sortQueued = false;
// Editors where Escape was the last key (marked: .tabout): the next Tab is the browser's, to the next field
const tabOut = new WeakSet();
const tabMark = (ta, on) => { if (on) tabOut.add(ta); else tabOut.delete(ta); (ta.closest('.ced') || ta).classList.toggle('tabout', on); };
export function editorTabOut(ta) {  // (true: this Tab leaves it, not caught)
  const out = tabOut.has(ta);
  if (out) tabMark(ta, false);
  return out;
}
export function wireEditors() {
  document.addEventListener('focusout', e => { editorTabOut(e.target); });
  document.addEventListener('keydown', e => {
    if (!e.target.matches || !e.target.matches(TAB_EDITORS) || ['Tab', 'Shift'].includes(e.key)) return;
    const on = e.key === 'Escape' && !e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey;
    if (on || tabOut.has(e.target)) tabMark(e.target, on);
  }, true);
  document.addEventListener('pointerdown', e => {  // (the corner: from the height it has, beyond 70vh too)
    const w = e.target.closest && e.target.closest('.ced');
    if (!w || e.button !== 0) return;
    const r = w.getBoundingClientRect();
    if (e.clientX < r.right - 20 || e.clientY < r.bottom - 20) return;
    if (!w.classList.contains('sized')) { w.style.height = r.height + 'px'; w.classList.add('sized'); }
  }, true);
  document.addEventListener('dblclick', e => {  // (a double click on the corner: back to as tall as its text)
    const w = e.target.closest && e.target.closest('.ced');
    if (!w) return;
    const r = w.getBoundingClientRect();
    if (e.clientX < r.right - 20 || e.clientY < r.bottom - 20) return;
    w.classList.remove('sized'); w.style.height = '';
    const ta = w.querySelector('.ced-ta');
    if (ta) cedSizes.delete(cedKey(ta));
  }, true);
  new MutationObserver(muts => {
    for (const m of muts) for (const n of m.addedNodes) {
      if (n.nodeType !== 1) continue;
      if (n.matches('textarea[data-lang], pre[data-lang]') || n.querySelector('textarea[data-lang], pre[data-lang]')) codeEnhance(n.parentNode || n);
    }
  }).observe(document.body, {childList: true, subtree: true});
  new MutationObserver(() => { if (!sortQueued) { sortQueued = true; queueMicrotask(() => { sortQueued = false; sortTables(); }); } })
    .observe(document.body, {childList: true, subtree: true});
  document.addEventListener('keydown', ev => {  // (a header by keyboard: Enter or space sorts by it)
    if (!['Enter', ' '].includes(ev.key) || ev.ctrlKey || ev.metaKey || ev.altKey || ev.shiftKey || !ev.target.matches('th.sortable')) return;
    ev.preventDefault();  // (held down too: space scrolls the page)
    if (!ev.repeat) ev.target.click();
  });
  document.addEventListener('click', ev => {
    const th = ev.target.closest && ev.target.closest('th.sortable');
    if (!th) return;
    for (let e = ev.target; e && e !== th; e = e.parentElement)  // (its links, boxes and toggles: theirs)
      if (/^(A|BUTTON|INPUT|SELECT|TEXTAREA|LABEL|SUMMARY)$/.test(e.tagName) || Object.keys(e.dataset).length) return;
    const table = th.closest('table'), h = tableHead(table), leaf = h && h.leaves.find(l => l.th === th);
    if (!leaf) return;
    const st = tableSorts[h.key];
    if (st && st.col === leaf.name && st.dir < 0) delete tableSorts[h.key];
    else tableSorts[h.key] = {col: leaf.name, dir: st && st.col === leaf.name ? -1 : 1};
    try { localStorage.setItem('shipyard.sorts', JSON.stringify(tableSorts)); } catch { }
    for (const t of document.querySelectorAll('table:not([data-nosort])')) { const h2 = t.rows[0] && t.rows[0].dataset.sortkey === h.key && tableHead(t); if (h2) sortTable(t, h2); }
  });
  for (const ev of ['input', 'change']) document.addEventListener(ev, e => {
    const ta = e.target;
    if (ta.classList && ta.classList.contains('ced-ta')) cedPaint(ta);
  });
  document.addEventListener('keydown', e => {  // (Tab in an editor: two spaces, not the next field; after Escape: the next field)
    const ta = e.target;
    if (!ta.classList || !ta.classList.contains('ced-ta') || e.key !== 'Tab' || e.shiftKey || editorTabOut(ta)) return;
    e.preventDefault();
    const a = ta.selectionStart, b = ta.selectionEnd;
    ta.value = ta.value.slice(0, a) + '  ' + ta.value.slice(b);
    ta.selectionStart = ta.selectionEnd = a + 2;
    ta.dispatchEvent(new Event('input', {bubbles: true}));
  });
}
// A modal dialog of this HTML, shown: named by its first h4 (id: the one there of it goes, cls: its class). Closed it is
// gone (a 'close' of the caller's reads it all the same), the focus back on what opened it; drawn anew meanwhile (a poll),
// or the browser did not: on that as it is now. One that takes the place of the one it was opened in: on what opened that
let dlgSeq = 0;
const dlgFrom = new WeakMap();  // (dialog → {el, key}: what had the focus when it was opened)
export function openDialog(html, {id = '', cls = 'ask'} = {}) {
  const old = id && document.getElementById(id), ae = document.activeElement, key = focusKey(ae, document.body);
  const from = old && old.contains(ae) ? dlgFrom.get(old) : {el: key && ae, key: key && key.sel.includes('[') ? key : null};
  if (old) old.remove();
  const dl = document.createElement('dialog');
  if (id) dl.id = id;
  dl.className = cls; dl.innerHTML = html;
  const h = dl.querySelector('h4');
  if (h) { h.id = `dlg-${++dlgSeq}`; dl.setAttribute('aria-labelledby', h.id); }
  dlgFrom.set(dl, from);
  dl.addEventListener('close', () => {
    dl.remove();
    if (document.activeElement && document.activeElement !== document.body) return;
    const to = [from.el, findByKey(document.body, from.key)].find(e => e && e.isConnected && e.checkVisibility());
    if (to) to.focus({preventScroll: true});
  });
  document.body.append(dl);
  dl.showModal();
  return dl;
}
// A dropdown of boxes: [[value, shown, ticked, how many runs]]; each box attr="id" (data-dv: the Data selector's); pre: of the
// details' id (data-d-ID); more: after it. Closed by a click outside it or Escape (wireDrops)
export const dropHtml = (id, label, title, items, {attr = 'data-dv', more = '', pre = 'data-d-', unit = 'run'} = {}) => `<span class="ddrop"><details class="mval" id="${esc(pre + id)}"><summary title="${esc(title)}">${esc(label)}</summary><div class="mval-list" role="group" aria-label="${esc(title)}">${items.map(([v, l, on, n]) =>
  `<label><input type="checkbox" ${attr}="${esc(id)}" value="${esc(v)}" ${on ? 'checked' : ''}> ${esc(l)}${n === undefined ? '' : ` <span class="meta">${n} ${unit}${n === 1 ? '' : 's'}</span>`}</label>`).join('')}</div></details>${more}</span>`;
export function wireDrops() {
  document.addEventListener('click', ev => {  // (a dropdown closes on a click outside it)
    document.querySelectorAll('.ddrop details[open]').forEach(x => { if (!x.contains(ev.target)) x.open = false; });
  }, true);
  document.addEventListener('keydown', ev => {  // (and on Escape: nothing else)
    const x = ev.key === 'Escape' && ev.target.closest && ev.target.closest('.ddrop details[open]');
    if (x) { ev.stopPropagation(); ev.preventDefault(); x.open = false; x.querySelector('summary').focus(); }
  }, true);
}
// Long help: its first sentence (lead), the rest folded (more…); the ones opened stay open (key, in this browser)
const HELP_KEY = 'shipyard.helpOpen';
function helpOpen() { try { return new Set(JSON.parse(localStorage.getItem(HELP_KEY) || '[]')); } catch { return new Set(); } }
export const helpFold = (key, lead, more, summary = 'more…') =>
  `${lead}${more ? ` <details class="more" data-help="${key}"${helpOpen().has(key) ? ' open' : ''}><summary>${summary}</summary>${more}</details>` : ''}`;
export function wireHelpFold() {
  document.addEventListener('toggle', e => {  // (toggle does not bubble: caught on the way down)
    const d = e.target;
    if (!d.matches || !d.matches('details[data-help]')) return;
    const open = helpOpen(), k = d.dataset.help;
    if (d.open === open.has(k)) return;
    if (d.open) open.add(k); else open.delete(k);
    try { localStorage.setItem(HELP_KEY, JSON.stringify([...open])); } catch { }
  }, true);
}
