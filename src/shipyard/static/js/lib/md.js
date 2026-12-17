// Markdown of a description (machine, code, study), GitHub flavored: paragraphs (a line break stays one), # headings,
// - and 1. lists (nested, - [ ] tasks), > quotes, | tables | (aligned, \| in a cell), ``` and ~~~ blocks, rules,
// **bold**, *italic*, ~~struck~~, `code`, [links](https://…), bare https:// and www. links, \ escapes. No formulas.
// Escaped first: no HTML of its own; links of http, https, mailto and # only; an image is a link (nothing is loaded).
// Pure: blocks, then the inline marks of each.
import {esc} from './util.js';

const FENCE = /^( {0,3})(`{3,}|~{3,})(.*)$/, HEAD = /^ {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$/;
const HR = /^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$/, QUOTE = /^ {0,3}> ?/, SETEXT = /^ {0,3}(=+|-{2,})[ \t]*$/;
const LI = /^( *)([-*+]|\d{1,9}[.)])([ \t]+|$)(.*)$/, DELIM = /^\s*:?-+:?\s*$/;
const PUNCT = /[!-/:-@[-`{-~]/, LINK = /^(?:https?:\/\/|mailto:|#)[^\s\u0000-\u001f]*$/i;

// the cells of a table's row: split at each | that is neither escaped nor in `code`; \| is a |
function cells(l) {
  const out = [];
  let s = l.trim().replace(/^\|/, ''), cur = '';
  for (let i = 0; i < s.length;) {
    if (s[i] === '\\' && s[i + 1] === '|') { cur += '|'; i += 2; continue; }
    if (s[i] === '\\') { cur += s.slice(i, i + 2); i += 2; continue; }
    if (s[i] === '`') {
      const n = s.slice(i).match(/^`+/)[0].length, j = s.indexOf('`'.repeat(n), i + n);
      if (j >= 0) { cur += s.slice(i, j + n).replace(/\\\|/g, '|'); i = j + n; continue; }
      cur += s.slice(i, i + n); i += n; continue;
    }
    if (s[i] === '|') { out.push(cur.trim()); cur = ''; i++; continue; }
    cur += s[i++];
  }
  if (cur.trim() || !/\|\s*$/.test(s)) out.push(cur.trim());
  return out;
}
const isDelim = l => /[|]/.test(l) && /-/.test(l) && cells(l).every(c => DELIM.test(c));
const tableAt = (L, i) => i + 1 < L.length && /\|/.test(L[i]) && isDelim(L[i + 1]) && cells(L[i]).length === cells(L[i + 1]).length;
// a line that ends a paragraph (and starts a block)
const startsBlock = (L, i) => FENCE.test(L[i]) || HEAD.test(L[i]) || HR.test(L[i]) || QUOTE.test(L[i]) || /^ *([-*+]|\d{1,9}[.)])[ \t]+\S/.test(L[i]) || tableAt(L, i);

// the inline marks of a paragraph (its lines joined by \n): code and escapes, then links, then the rest escaped and emphasized
function inline(text) {
  const kept = [], put = (html, raw) => `\u0000${kept.push([html, raw]) - 1}\u0000`;
  const unput = (s, f) => s.replace(/\u0000(\d+)\u0000/g, (m, k) => unput(kept[k][f], f));
  const none = new Set();  // (backtick runs of a length without a closing one after: not looked for again)
  let s = '';
  for (let i = 0; i < text.length;) {
    const c = text[i];
    if (c === '\\' && PUNCT.test(text[i + 1] || '')) { s += put(esc(text[i + 1]), text[i + 1]); i += 2; continue; }
    if (c !== '`') { s += c; i++; continue; }
    const n = text.slice(i).match(/^`+/)[0].length;
    let j = -1;
    for (let p = i + n; !none.has(n);) {
      const k = text.indexOf('`', p);
      if (k < 0) { none.add(n); break; }
      const m = text.slice(k).match(/^`+/)[0].length;
      if (m === n) { j = k; break; }
      p = k + m;
    }
    if (j < 0) { s += text.slice(i, i + n); i += n; continue; }
    let code = text.slice(i + n, j).replace(/\n/g, ' ');
    if (/^ .*\S.* $/.test(code)) code = code.slice(1, -1);
    s += put(`<code>${esc(code)}</code>`, text.slice(i, j + n)); i = j + n;
  }
  const a = (u, x, more = '') => `<a href="${esc(u)}"${more} target="_blank" rel="noopener">${x}</a>`;
  // links, images (as links), <autolinks> and bare ones: kept whole, so that no _ or * of a URL is a mark
  s = s.replace(/(!?)\[((?:[^[\]\u0000]|\u0000\d+\u0000)*)\]\(\s*(<[^<>\n]*>|[^\s()]*(?:\([^\s()]*\)[^\s()]*)*)(?:\s+(?:"[^"\n]*"|'[^'\n]*'))?\s*\)|<((?:https?:\/\/|mailto:)[^\s<>]*)>|(^|[\s(*_~])((?:https?:\/\/|www\.)[^\s<]*)/g,
    (m, img, x, u, auto, pre, bare) => {
      if (auto) return LINK.test(auto) ? put(a(auto, esc(auto)), m) : m;
      if (bare !== undefined) {
        let t = bare.replace(/[?!.,:;*_~'"]+$/, '');
        while (t.endsWith(')') && t.split('(').length < t.split(')').length) t = t.slice(0, -1).replace(/[?!.,:;*_~'"]+$/, '');
        const u = unput(t, 1), href = /^www\./i.test(u) ? 'http://' + u : u;
        return pre + (LINK.test(href) && /\w/.test(u.replace(/^(https?:\/\/|www\.)/i, '')) ? put(a(href, esc(u)), t) : t) + bare.slice(t.length);
      }
      const url = unput(u.replace(/^<|>$/g, ''), 1);
      if (!LINK.test(url)) return m;  // (javascript: and the like: as typed)
      return put(img ? a(url, esc(unput(x, 1)) || esc(url), ' class="mdimg" title="image: ' + esc(url) + '"') : a(url, emph(x) || esc(url)), m);
    });
  return unput(emph(s), 0);
}
// escaped text (with kept parts) emphasized: ***both***, **bold**, __bold__, *italic*, _italic_ (not in a word), ~~struck~~; a line break a <br>
function emph(s) {
  return esc(s).replace(/\*\*\*(?=\S)([^\n]+?)(?<=\S)\*\*\*/g, '<b><i>$1</i></b>').replace(/\*\*(?=[^\s*])([^\n]+?)(?<=[^\s*])\*\*/g, '<b>$1</b>')
    .replace(/(^|[^\w])__(?=\S)([^\n]+?)(?<=\S)__(?!\w)/g, '$1<b>$2</b>').replace(/(^|[^*\w])\*(?=[^\s*])([^*\n]*?[^\s*])\*(?![*\w])/g, '$1<i>$2</i>')
    .replace(/(^|[^\w])_(?=[^\s_])([^_\n]*?[^\s_])_(?!\w)/g, '$1<i>$2</i>').replace(/(^|[^~])(~~?)(?=[^\s~])([^~\n]*?[^\s~])\2(?!~)/g, '$1<del>$3</del>')
    .replace(/\n/g, '<br>');
}

// a list from line i: its items (each its own blocks), a line indented more than its item's marker inside it (nested); [html, the line after it]
function list(L, i, depth) {
  const first = L[i].match(LI), ordered = /\d/.test(first[2]), kind = first[2].slice(-1);
  const same = l => (m => m && !HR.test(l) && /\d/.test(m[2]) === ordered && m[2].slice(-1) === kind)(l.match(LI));
  const items = [];
  let loose = false;
  while (i < L.length && same(L[i])) {
    const m = L[i].match(LI), ind = m[1].length, sp = m[3].length, w = ind + m[2].length + (sp && sp <= 4 ? sp : 1);
    const body = [sp > 4 ? m[3].slice(1) + m[4] : m[4]];
    let blank = false;
    for (i++; i < L.length; i++) {
      const l = L[i], lead = l.match(/^ */)[0].length;
      if (!l.trim()) { body.push(''); blank = true; continue; }
      if (lead > ind && (lead >= w || !blank || LI.test(l))) { body.push(l.slice(Math.min(lead, w))); blank = false; continue; }  // (deeper: its own)
      if (!blank && !LI.test(l) && !startsBlock(L, i)) { body.push(l.trim()); continue; }  // (lazy: the paragraph goes on)
      break;
    }
    while (body.length > 1 && !body[body.length - 1].trim()) body.pop();
    if (body.some((l, k) => k && !l.trim())) loose = true;
    items.push(body);
    if (blank && i < L.length && same(L[i])) loose = true;
  }
  const start = ordered ? parseInt(first[2], 10) : 1;
  const html = items.map(body => {
    const t = body[0].match(/^\[([ xX])\][ \t]+(?=\S)/), inner = blocks(t ? [body[0].slice(t[0].length), ...body.slice(1)] : body, !loose, depth + 1);
    const box = t ? `<input type="checkbox" disabled${t[1] === ' ' ? '' : ' checked'}> ` : '';
    return t ? `<li class="task">${inner.startsWith('<p>') ? '<p>' + box + inner.slice(3) : box + inner}</li>` : `<li>${inner}</li>`;
  }).join('');
  const tag = ordered ? 'ol' : 'ul';
  return [`<${tag}${start !== 1 ? ` start="${start}"` : ''}>${html}</${tag}>`, i];
}

// lines → HTML blocks; tight: a paragraph without <p> (in a list's item); depth: of lists and quotes, none deeper than 16 (else a moment per level)
function blocks(L, tight = false, depth = 0) {
  const out = [];
  for (let i = 0; i < L.length;) {
    const l = L[i];
    let m;
    if (!l.trim()) { i++; continue; }
    if ((m = l.match(FENCE)) && !(m[2][0] === '`' && m[3].includes('`'))) {
      const b = [], close = new RegExp(`^ {0,3}${m[2][0] === '`' ? '`' : '~'}{${m[2].length},}[ \\t]*$`), ind = m[1].length;
      for (i++; i < L.length && !close.test(L[i]); i++) b.push(L[i].replace(new RegExp(`^ {0,${ind}}`), ''));
      i++; out.push(`<pre>${esc(b.join('\n'))}</pre>`); continue;  // (not closed: to the end)
    }
    if ((m = l.match(HEAD))) { out.push(`<div class="mdh mdh${Math.min(m[1].length, 3)}">${inline(m[2] || '')}</div>`); i++; continue; }
    if (HR.test(l)) { out.push('<hr>'); i++; continue; }
    if (QUOTE.test(l) && depth < 16) {
      const q = [];
      for (; i < L.length && (QUOTE.test(L[i]) || L[i].trim() && q.length && q[q.length - 1].trim() && !startsBlock(L, i)); i++) q.push(L[i].replace(QUOTE, ''));
      out.push(`<blockquote>${blocks(q, false, depth + 1)}</blockquote>`); continue;
    }
    if (tableAt(L, i)) {
      const head = cells(l), al = cells(L[i + 1]).map(c => /^:-+:$/.test(c) ? 'center' : /-:$/.test(c) ? 'right' : /^:/.test(c) ? 'left' : ''), rows = [];
      for (i += 2; i < L.length && L[i].trim() && !startsBlock(L, i); i++) rows.push(cells(L[i]));
      const td = (t, c, k) => `<${t}${al[k] ? ` style="text-align:${al[k]}"` : ''}>${inline(c || '')}</${t}>`;
      out.push(`<div class="mdtab"><table>${head.some(Boolean) ? `<tr>${head.map((c, k) => td('th', c, k)).join('')}</tr>` : ''}${rows.map(r => `<tr>${head.map((x, k) => td('td', r[k], k)).join('')}</tr>`).join('')}</table></div>`);
      continue;
    }
    if (LI.test(l) && depth < 16) { const [h, j] = list(L, i, depth); out.push(h); i = j; continue; }
    const p = [l.trim()];
    for (i++; i < L.length && L[i].trim() && !startsBlock(L, i) && !SETEXT.test(L[i]); i++) p.push(L[i].trim());
    const lines = p.map((x, k) => k < p.length - 1 ? x.replace(/\\$/, '') : x).join('\n');
    if (i < L.length && SETEXT.test(L[i])) { out.push(`<div class="mdh mdh${L[i].trim()[0] === '=' ? 1 : 2}">${inline(lines)}</div>`); i++; continue; }
    out.push(tight ? inline(lines) : `<p>${inline(lines)}</p>`);
  }
  return out.join('');
}

function mdHtml(text) {
  return blocks(String(text || '').replace(/\r\n?/g, '\n').replace(/\u0000/g, '\ufffd').split('\n').map(l => l.replace(/^[ \t]+/, w => w.replace(/\t/g, '    ')).trimEnd()));
}
// (as plain text: a tooltip, a line in a list; an escaped mark kept aside meanwhile)
export const mdPlain = t => String(t || '').replace(/\\([!-/:-@[-`{-~])/g, (m, c) => String.fromCharCode(0xe000 + c.charCodeAt(0))).replace(/^ {0,3}(`{3,}|~{3,})[^\n]*\n?/gm, '').replace(/^[ \t]*(?:\|[ \t]*)?:?-{2,}[-|: \t]*\n?/gm, '').replace(/^ {0,3}(=+|([-*_])([ \t]*\2){2,})[ \t]*\n?/gm, '')
  .replace(/^[ \t]*(>[ \t]?)+/gm, '').replace(/^#{1,6}\s+/gm, '').replace(/^\s*[-*+]\s+(\[[ xX]\]\s+)?/gm, '· ')
  .replace(/!?\[([^\]]+)\]\([^)]*\)/g, '$1').replace(/<((?:https?:\/\/|mailto:)[^\s<>]*)>/g, '$1').replace(/\*\*([^*]+)\*\*/g, '$1').replace(/(^|[^*\w])\*([^*\s][^*]*)\*/g, '$1$2')
  .replace(/~~([^~]+)~~/g, '$1').replace(/`([^`]+)`/g, '$1')
  .replace(/^[ \t]*\|(.*)\|[ \t]*$/gm, (m, x) => x.split('|').map(c => c.trim()).join(' · ')).replace(/\n{3,}/g, '\n\n').replace(/[\ue000-\ue07f]/g, c => String.fromCharCode(c.charCodeAt(0) - 0xe000)).trim();
export const mdLine = t => mdPlain(t).split('\n').map(x => x.replace(/^[ ·]+|[ ·]+$/g, '')).find(Boolean) || '';  // (the first with text, without its list's dot)
// one line that Markdown shows as it is (no marks, no link, no list): nothing to preview
const isPlainLine = t => (s => /^[^\n*_`[\]|#<>~\\]*$/.test(s) && !/^([-+]|\d+[.)])\s|^[-=]+$|https?:\/\/|www\./.test(s))(String(t ?? '').trim());
// a description's field: its Markdown as it will look, below it (not of a plain line)
export const mdPrev = t => `<div class="mdprev md${isPlainLine(t) ? ' plain' : ''}">${mdHtml(t)}</div>`;
export const mdBlock = t => String(t || '').trim() ? `<div class="md">${mdHtml(t)}</div>` : '';
export function wireMdPreview() {
  document.addEventListener('input', ev => {  // (as mdPrev drew it)
    if (!ev.target.matches || !ev.target.matches('textarea[data-md]')) return;
    const pv = ev.target.nextElementSibling; if (pv && pv.classList.contains('mdprev')) { pv.innerHTML = mdHtml(ev.target.value); pv.classList.toggle('plain', isPlainLine(ev.target.value)); }
  });
}
