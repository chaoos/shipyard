// Builds on a phone (css/phone.css .phm; a wide window's table: builds/matrix.js): all of the matrix on one screen, a column per
// machine, a small square per environment, always in the same place; what a square is, is said by the sheet that a tap on its
// cell brings up from below (each build whole: its environment, state, error, Update), and by that of a name (its commit, its
// remote, its builds everywhere). A machine's name tapped: that machine alone, a column per environment. Above it one line,
// the states there are; the filter and what is seldom wanted behind two buttons
import {buildBadge} from '../history.js';
import {mdBlock, mdLine, mdPlain} from '../lib/md.js';
import {cT, mT, nameHtml, shortNames, specWord, tT} from '../lib/names.js';
import {paint} from '../lib/paint.js';
import {isPhone, onPhone} from '../lib/phone.js';
import {cellHash} from '../lib/route.js';
import {$, badge, closeBtn, cls, dur, esc, ico, partsHtml, shPath, shTilde, shaText} from '../lib/util.js';
import {openDialog} from '../lib/widgets.js';
import {state} from '../live.js';
import {plainClick} from '../nav.js';
import {openFrom} from './actions.js';
import {cellInfo, facts, glyph, idLine, isNew, mv, noUpdate, notesTip, rank, remoteBadges, sharedNotes, specT, updateBtn} from './matrix.js';

const turned = () => mv.rows === 'machine';  // (rows: machines and environments, columns: codes)
const variantT = (code, variant) => cT(code) + (variant === 'default' ? '' : ':' + variant);
const machineId = m => m.machine || m.name;
const envOf = m => m.env || machineId(m);

// --- the buttons Filter and ⋯ and what they open (index.html has all of it, css/phone.css hides it), the machines to go to
// from the one shown alone
let filtOpen = false, more = false, oneAt = '';  // (open; the one the strip was scrolled to)
export function drawBar(s) {
  const on = isPhone(), v = $('#v-builds'), f = $('#mfbtn'), m = $('#mmore'), n = [mv.q.trim(), mv.ms.length, mv.cs.length].filter(Boolean).length;
  f.hidden = m.hidden = !on;
  v.classList.toggle('mfopen', on && filtOpen); v.classList.toggle('mmopen', on && more);
  f.setAttribute('aria-expanded', filtOpen); m.setAttribute('aria-expanded', more);
  f.textContent = n ? `Filter: ${n} on` : 'Filter'; f.classList.toggle('on', n > 0);
  const kind = turned() ? 'cs' : 'ms', one = on && s && mv[kind].length === 1 ? mv[kind][0] : '', box = $('#mone');
  box.hidden = !one;
  if (!on) return;
  const names = !one ? [] : [...new Set(turned() ? s.rows.map(r => r.code) : s.machines.map(machineId))], chip = (id, text) =>
    `<button type="button" class="chip${id === one ? ' on' : ''}" aria-pressed="${id === one}" data-mone="${kind}" data-name="${esc(id)}">${text}</button>`;
  paint(box, one ? `<div class="mbar"><span class="chips" data-keep="mone">${chip('', `‹ all ${turned() ? 'codes' : 'machines'}`)}${names.map(x => chip(x, esc(turned() ? cT(x) : mT(x)))).join('')}</span></div>` : '');
  const c = box.querySelector('.chip.on'), p = c && c.parentNode;
  if (p && p.clientWidth && one !== oneAt) p.scrollLeft = c.offsetLeft - p.offsetLeft - (p.clientWidth - c.offsetWidth) / 2;  // (in sight)
  if (!p || p.clientWidth) oneAt = one;  // (else below a detail: once that is closed)
  $('#mlegend').hidden = !more;
  const of = !s ? [] : turned() ? s.rows.map(r => r.code) : s.machines.map(machineId);
  paint($('#mlegend'), more ? squaresHtml(of.some(x => of.filter(y => y === x).length > MANY)) : '');
}
const squaresHtml = counted => [...['up to date', 'stale', 'failed', 'running', 'queued'].map(st => [cls(st), glyph(st), st]), [cls('never built'), '', 'never built, cleaned, configured'],
  [cls('up to date') + ' new', '', 'new: finished since you last looked'], [cls('never built') + ' off', '', 'not in the filter'], ['gap', '', `not built in that ${turned() ? 'variant' : 'environment'}`],
  ...counted ? [[cls('never built'), '<span>3</span>', `more than ${MANY} ${turned() ? 'variants' : 'environments'}: how many are so`]] : []].map(([k, g, w]) => `<span><span class="sq ${k}">${g}</span> ${w}</span>`).join('')
  + `<span><span class="rdown">↓</span> the remote has new commits</span><span><span class="pwarn">⚠</span> a problem in the configuration</span><span class="how">Tap squares or a name: what they are. Tap a ${turned() ? 'code' : 'machine'} at the top: only that one.</span>`;
// (the shortcut to the filter's field: its panel opened first)
export function openFilter() { if (isPhone() && !filtOpen) { filtOpen = true; drawBar(state && state.rows ? state : null); } }

// --- the table
// What a cell's builds are, said: '2 up to date, 1 failed', the worst first
function says(cs) {
  const n = new Map();
  for (const c of [...cs].sort((a, b) => rank(a) - rank(b))) n.set(stateOf(c), (n.get(stateOf(c)) || 0) + 1);
  return [...n].map(([st, k]) => `${k} ${st}`).join(', ');
}
const stateOf = c => c.state;  // (one that runs with others waiting behind it: running)
const square = (c, off) => !c ? '<i class="sq gap"></i>' : `<i class="sq ${cls(stateOf(c))}${off ? ' off' : ''}${isNew(c) ? ' new' : ''}">${glyph(stateOf(c))}</i>`;
const MANY = 6;  // (more environments than that: how many of each state)
function squares(cs, isOff) {
  if (cs.length <= MANY) return `<span class="q n${cs.length > 4 ? 6 : Math.min(cs.length, 2)}" aria-hidden="true">${cs.map(c => square(c, c && isOff(c))).join('')}</span>`;
  const by = new Map();
  for (const c of cs.filter(Boolean)) { const k = cls(stateOf(c)) + (isOff(c) ? ' off' : ''); by.set(k, {n: (by.get(k) || {n: 0}).n + 1, c, nw: (by.get(k) || {}).nw || isNew(c)}); }
  return `<span class="q nn" aria-hidden="true">${[...by].sort((a, b) => rank(a[1].c) - rank(b[1].c)).map(([k, x]) => `<i class="sq ${k}${x.nw ? ' new' : ''}">${glyph(stateOf(x.c))}<span>${x.n}</span></i>`).join('')}</span>`;
}
// rows, cols: the groups shown, with their leaves (vis: those the filter shows; builds/matrix.js). A machine's environments are all
// there, also those the filter leaves out (dimmed): a square's place says which it is
export function phoneTable(t, {s, rows, cols, get, filtering, pass, shared}, opts) {
  const isOff = c => filtering && !pass(c), built = (g, l) => rows.some(r => r.vis.some(x => get(x, l)));
  const alone = cols.length === 1 && cols[0].leaves.length > 1 ? cols[0] : null;  // (the only one: a column per environment)
  const leafT = g => { const names = g.leaves.map(l => g.kind === 'machine' ? envOf(l.m) : l.variant), short = g.kind === 'machine' ? shortNames(names) : names; return new Map(g.leaves.map((l, i) => [l.key, short[i]])); };
  const heads = alone ? alone.leaves.filter(l => built(alone, l)).map(l => ({g: alone, leaves: [l]})) : cols.map(g => ({g, leaves: g.leaves}));
  const kind = turned() ? 'cs' : 'ms', picked = mv[kind].length === 1;
  const only = g => `<button type="button" data-mone="${kind}" data-name="${esc(g.key)}" title="${esc(idLine(g.kind + 's', g.key))}Only ${esc(g.kind === 'machine' ? mT(g.key) : cT(g.key))}: a column for each ${g.kind === 'machine' ? 'environment' : 'variant'}">${brk(g.kind === 'machine' ? mT(g.key) : cT(g.key))}</button>`;
  const ofLeaf = (g, l) => g.kind === 'machine' ? {machine: g.key, target: l.m.name} : {code: g.key, variant: l.variant};
  const data = o => `data-sh="${esc(JSON.stringify(o))}"`;
  const named = alone ? leafT(alone) : null, aloneT = alone && (alone.kind === 'machine' ? mT(alone.key) : cT(alone.key)), all = `all ${turned() ? 'codes' : 'machines'}`;
  // (the one chosen, in sight as the page scrolls: which it is, and the way back)
  const corner = `<td class="corner">${alone && picked ? `<button type="button" data-mone="${kind}" data-name="${esc(alone.key)}" aria-label="${esc(aloneT)}: back to ${all}" title="${all}">‹&nbsp;${brk(aloneT)}</button>` : ''}</td>`;
  const head = (alone && !picked ? `<tr>${corner}<th scope="colgroup" colspan="${heads.length}">${only(alone)}</th></tr>` : '')
    + `<tr>${corner}${heads.map(h => `<th scope="col">${alone ? `<button type="button" ${data(ofLeaf(h.g, h.leaves[0]))} aria-haspopup="dialog" title="${esc(h.g.kind === 'machine' ? envOf(h.leaves[0].m) : h.leaves[0].variant)}">${brk(named.get(h.leaves[0].key))}</button>` : only(h.g)}</th>`).join('')}</tr>`;
  // a row's name: its marks (new commits on the remote, a problem of the configuration) are said in its sheet
  const name = (g, l, text, solo) => {
    const r = l.row, m = r && r.remote || {}, notes = r ? shared.get(l.key) || [] : [], down = m.behind || m.moved;
    return `<th scope="row" class="code${solo ? ' solo' : ''}"><button type="button" class="pname" ${data(ofLeaf(g, l))} aria-haspopup="dialog"><span class="pn">${brk(text)}</span>${down ? `<span class="rdown" title="the remote has new commits" aria-label="the remote has new commits">↓</span>` : ''}${notes.length ? `<span class="pwarn" title="${notesTip(notes)}" aria-label="a problem in the configuration">⚠</span>` : ''}</button></th>`;
  };
  const cell = (g, l, h) => {
    const cs = h.leaves.map(o => get(l, o)), there = cs.filter(Boolean), shown = there.filter(c => !isOff(c));
    const row = g.kind === 'machine' ? tT(l.m.name) : variantT(g.key, l.variant), col = h.g.kind === 'machine' ? alone ? tT(h.leaves[0].m.name) : mT(h.g.key) : alone ? variantT(h.g.key, h.leaves[0].variant) : cT(h.g.key);
    const at = turned() ? `${col} on ${row}` : `${row} on ${col}`;
    if (!there.length) return `<td class="na" title="${esc(at)}: not built there">–</td>`;
    const said = `${at}: ${says(shown.length ? shown : there)}${there.length > shown.length && shown.length ? `, ${there.length - shown.length} not in the filter` : ''}${there.some(isNew) ? ', new' : ''}`;
    const tip = there.map(c => `${turned() ? c.variant : tT(c.machine).replace(/^[^%]*%/, '')}: ${stateOf(c)}`).join('\n');
    return `<td class="cell"><button type="button" class="cl" tabindex="-1" ${data({...ofLeaf(g, l), ...(alone ? ofLeaf(h.g, h.leaves[0]) : {[h.g.kind]: h.g.key})})} aria-haspopup="dialog" aria-label="${esc(said)}" title="${esc(tip)}">${squares(cs, isOff)}</button></td>`;
  };
  let body = '';
  for (const g of rows) {
    const many = g.vis.length > 1, names = leafT(g), whole = g.kind === 'machine' ? mT(g.key) : cT(g.key);
    if (many) body += `<tr class="pg"><th scope="rowgroup" class="code" colspan="${heads.length + 1}"><button type="button" class="pname" ${data({[g.kind]: g.key})} aria-haspopup="dialog"><span class="pn">${esc(whole)}</span></button></th></tr>`;
    g.vis.forEach((l, i) => {
      const own = g.kind === 'machine' ? names.get(l.key) : l.variant, text = many ? own : g.kind === 'machine' ? g.leaves.length > 1 ? `${whole} ${own}` : whole : variantT(g.key, l.variant);
      body += `<tr class="${many ? i ? '' : 'pf' : 'pg'}">${name(g, l, text, !many)}${heads.map(h => cell(g, l, h)).join('')}</tr>`;
    });
  }
  if (!rows.length && s.rows.length && s.machines.length) body = '<tr><td class="meta pnone">Nothing matches the filter. <button type="button" class="small" data-mclear>Show all</button></td></tr>';
  body = body.replace('class="cl" tabindex="-1"', 'class="cl" tabindex="0"');  // (where Tab stops: the arrows go on from there)
  t.classList.remove('compact'); t.classList.add('phm'); t.classList.toggle('alone', !!alone);
  paint(t, `<colgroup><col>${heads.map(() => '<col class="pc">').join('')}</colgroup><thead>${rows.length ? head : ''}</thead><tbody>${body}</tbody>`, opts);
  fitPhone();
}
// a name that may break after its - _ / : and nowhere else as long as it fits so
const brk = x => esc(x).replace(/([-_/:])/g, '$1<wbr>');
// The columns as wide as there is room for, a finger's width at least; more of them than that: the table scrolls sideways in its
// box, the names stay (else the box is no box: the machines' names stay at the page's top)
const NAME_W = 114, COL = 37, SIDE = 44, FONT = 10.5;  // (NAME_W, FONT: css/phone.css .phm too)
let pen = null;
function pxWide(text, el) {  // (how wide in FONT)
  pen ||= document.createElement('canvas').getContext('2d');
  pen.font = `600 ${FONT}px ${getComputedStyle(el).fontFamily}`;
  return pen.measureText(text).width;
}
export function fitPhone() {
  const t = $('#matrix'), w = $('.mwrap'), n = t.querySelectorAll('col.pc').length, room = w.clientWidth;
  w.style.maxHeight = '';
  if (!room || !t.matches('.phm')) return;
  const by = n ? Math.floor((room - NAME_W) / n) : 0, side = by < COL, pc = side ? SIDE : Math.min(by, 84);
  w.classList.toggle('sideways', n > 0 && side);
  t.style.setProperty('--pc', `${pc}px`);
  t.style.minWidth = n && side ? `${NAME_W + n * SIDE}px` : '';
  // (a machine's name whole where its column is narrow: in smaller letters rather than broken within a word)
  for (const b of t.querySelectorAll('thead button')) {
    const at = b.closest('.corner'), size = at ? 12 : FONT;  // (the one chosen, at the left)
    b.style.removeProperty('font-size');
    if (b.closest('th[colspan]')) continue;
    const need = Math.max(...b.innerText.split(/(?<=[-_/:])| +/).map(x => pxWide(x, b))), has = (at ? (side ? NAME_W : Math.max(NAME_W, room - n * pc)) - 11 : pc - 3) * FONT / size;
    if (need > has) b.style.setProperty('font-size', `${Math.max(8, Math.floor(size * 10 * has / need) / 10)}px`, 'important');
  }
}

// --- the sheet: of a cell ({code, variant, machine} or, the table turned, {machine, target, code}), of a name ({code} with
// several variants, {code, variant}, {machine}, {machine, target}); drawn with the matrix, what runs moves on in it
let sheet = null;  // ({d: its dialog, of, from: the one it was gone to from})
export function closeSheet() { if (sheet) sheet.d.close(); }
function openSheet(of) {
  closeSheet();
  const d = openDialog(`<div class="row"><button type="button" class="icon" data-shback aria-label="Back" hidden>‹</button><h4 style="margin:0"></h4><span style="margin-left:auto">${closeBtn('data-shclose', 'Close', '')}</span></div><div class="shin"></div>`, {id: 'msheet', cls: 'ask msheet'});
  const mine = sheet = {d, of, from: null};
  d.addEventListener('close', () => { if (sheet === mine) sheet = null; });
  d.addEventListener('click', ev => {
    const t = ev.target, b = d.getBoundingClientRect();
    if (t === d && ev.detail && (ev.clientY < b.top || ev.clientX < b.left || ev.clientX > b.right)) return d.close();  // (beside it)
    if (t.closest('[data-shclose]')) return d.close();
    if (t.closest('[data-shback]')) { mine.of = mine.from; mine.from = null; return anew(); }
    const to = t.closest('[data-sh]');
    if (to) { mine.from = mine.of; mine.of = JSON.parse(to.dataset.sh); return anew(); }
    const a = t.closest('a[href]'), l = t.closest('.shl[data-code]');
    if (a && !plainClick(ev)) return;  // (another tab: the browser's)
    if (a && !a.matches('.cl')) return d.close();  // (elsewhere: nav.js)
    if (!l || t.closest('button, [role="button"]')) return;  // (Update, what is stale: their own)
    ev.preventDefault();
    const {code, machine, variant} = l.dataset, sel = `#matrix [data-sh="${CSS.escape(JSON.stringify(mine.from || mine.of))}"]`;
    d.close();
    openFrom({code, machine, variant}, {opener: document.querySelector(sel), sel});
  });
  const anew = () => { drawSheet(); d.scrollTop = 0; d.querySelector('h4').focus({preventScroll: true}); };
  d.querySelector('h4').tabIndex = -1;
  anew();
}
export function drawSheet({poll = false} = {}) {
  if (!sheet || !sheet.d.isConnected) return;
  const h = state && state.rows && sheetHtml(state, sheet.of);
  if (!h) return sheet.d.close();  // (no longer in the configuration)
  sheet.d.querySelector('[data-shback]').hidden = !sheet.from;
  paint(sheet.d.querySelector('h4'), h.title);
  paint(sheet.d.querySelector('.shin'), h.body, {poll, again: () => drawSheet()});
}
// a build: its name in this sheet, how it is, what is known of it; all of the line opens it
function line(c, name, shared) {
  const act = c.active.find(a => a.state === 'running') || null, st = stateOf(c);
  return `<li class="shl${isNew(c) ? ' new' : ''}" data-code="${esc(c.code)}" data-machine="${esc(c.machine)}" data-variant="${esc(c.variant)}"><div class="shm"><a class="cl shn" href="${esc(cellHash(c))}">${name}</a>
    <div class="row">${buildBadge(st, c.code, c.machine, c.variant, c.reasons)}${act ? `<span class="meta">${esc(dur(act))}</span>` : ''}${isNew(c) ? '<span class="badge newb">new</span>' : ''}</div>
    ${cellInfo(c, c.ok ? `build ${c.ok.id}` : '', shared, act)}</div>${updateBtn(c)}<span class="go" aria-hidden="true">›</span></li>`;
}
// several builds of one name: how many of each state; a tap: that name's own sheet
const sumLine = (o, name, cs, marks = '') => `<li class="shl"><button type="button" class="shm lnk" data-sh="${esc(JSON.stringify(o))}"><span class="shn">${name}</span>${marks}
    <span class="row">${[...new Set(cs.map(stateOf))].sort((a, b) => rank({state: a}) - rank({state: b})).map(st => { const n = cs.filter(c => stateOf(c) === st).length; return badge(st).replace('>', `>${n} `); }).join('')}</span></button><span class="go" aria-hidden="true">›</span></li>`;
// what the configuration says of it; more than a few lines: folded, the builds below it in sight
const sheetNote = (key, d) => !d ? '' : mdPlain(d).length <= 140 ? `<p>${esc(mdPlain(d))}</p>` : `<details class="shnote" data-k="sh:${esc(key)}"><summary>Description<span class="meta"> ${esc(mdLine(d))}</span></summary>${mdBlock(d)}</details>`;
const linesHtml = ls => `<ul class="shls">${ls.join('')}</ul>`;
function sheetHtml(s, o) {
  const rows = s.rows.filter(r => (!o.code || r.code === o.code) && (o.variant === undefined || r.variant === o.variant)), ms = s.machines.filter(m => (!o.machine || machineId(m) === o.machine) && (o.target === undefined || m.name === o.target));
  if (!rows.length || !ms.length) return null;
  const cellsOf = r => ms.map(m => r.cells[m.name]).filter(Boolean), cs = rows.flatMap(cellsOf), shared = new Map(rows.map(r => [r.variant + '@' + r.code, sharedNotes(r)]));
  const of = c => shared.get(c.variant + '@' + c.code), envHtml = m => partsHtml(envOf(m)), mOfCell = c => ms.find(m => m.name === c.machine);
  const codeH = `${nameHtml('codes', rows[0].code)}${rows.length === 1 && rows[0].variant !== 'default' ? ':' + partsHtml(rows[0].variant) : ''}`, machH = nameHtml('machines', machineId(ms[0]));
  const stale = cs.filter(c => c.state === 'stale' && !noUpdate(c) && !c.active.length);
  const foot = stale.length > 1 ? `<div class="row shfoot"><button class="primary" data-build-many="${esc(JSON.stringify(stale.map(c => ({code: c.code, machine: c.machine, variant: c.variant}))))}">Update all ${stale.length} stale</button></div>` : '';
  const acts = (spec, kind, id) => `<div class="row"><button type="button" class="small" data-focus="${esc(spec)}">Show only this</button><a class="btn small" href="#/config/${kind}/${esc(id)}">Configuration</a></div>`;
  if (o.code && o.machine) return {title: `${codeH} <span class="meta">on</span> ${machH}${o.target === undefined || !ms[0].env ? '' : `%${envHtml(ms[0])}`}`,
    body: (cs.length ? linesHtml(cs.map(c => line(c, o.variant === undefined ? partsHtml(c.variant) : envHtml(mOfCell(c)), of(c)))) : '<p class="meta">Not built there.</p>') + foot};
  if (o.code) {
    const r = rows[0], loc = (Object.values(r.cells)[0] || {}).local, one = o.variant !== undefined;
    const info = `<div class="shinfo">${sheetNote(r.code, r.description)}${one ? sheetNote(`${r.code}:${r.variant}`, r.variant_description) + (loc ? loc.error ? `<div class="cellerr">${esc(loc.error)}</div>` : `<div class="meta"><span class="mono">${shaText(loc)}</span>${loc.subject ? ` — ${esc(loc.subject)}` : ''}</div>` : '')
      + `<div class="rbs">${remoteBadges(r.remote, true, r.code)}</div>${of(r).map(n => `<div class="cellerr">${esc(n.tip)}</div>`).join('')}` : ''}<div class="meta mono">${esc(r.path.startsWith('~/') ? '~' + shPath(r.path.slice(1)) : shTilde(r.path))}</div>${acts(specWord('codes', r.code) + (one ? ':' + r.variant : '@'), 'codes', r.code)}</div>`;
    if (!one) return {title: codeH, body: info + linesHtml(rows.map(x => sumLine({code: x.code, variant: x.variant}, partsHtml(x.variant), cellsOf(x), `<span class="rbs">${remoteBadges(x.remote, false, x.code)}</span>`)))};
    const at = [...new Set(ms.map(machineId))].map(m => [m, cs.filter(c => machineId(mOfCell(c)) === m)]).filter(([, x]) => x.length);
    return {title: codeH, body: info + (at.map(([m, x]) => `<h5>${ico('machine')}${nameHtml('machines', m)}</h5>${linesHtml(x.map(c => line(c, envHtml(mOfCell(c)), of(c))))}`).join('') || '<p class="meta">Built on no machine.</p>') + foot};
  }
  const m = ms[0], one = o.target !== undefined, info = `<div class="shinfo">${one ? sheetNote(m.name, m.env_description) : sheetNote(machineId(m), m.description)}<div class="meta">${esc(m.host || 'this computer')}</div>${one ? `<div>${facts(m.name, m)}</div>` : ''}${acts('@' + (one ? specT(m.name) : specWord('machines', machineId(m))), 'machines', machineId(m))}</div>`;
  if (!one) return {title: machH, body: info + linesHtml(ms.map(x => sumLine({machine: machineId(x), target: x.name}, envHtml(x), rows.map(r => r.cells[x.name]).filter(Boolean))))};
  return {title: `${machH}${m.env ? `%${envHtml(m)}` : ''}`, body: info + (cs.length ? linesHtml(cs.map(c => line(c, `${nameHtml('codes', c.code)}${c.variant === 'default' ? '' : ':' + partsHtml(c.variant)}`, of(c)))) : '<p class="meta">Nothing is built there.</p>') + foot};
}

export function wirePhoneMatrix() {
  document.addEventListener('click', ev => {
    const t = ev.target, sh = t.closest('#matrix [data-sh]');
    if (sh) return openSheet(JSON.parse(sh.dataset.sh));
    if (t.closest('#mfbtn')) { filtOpen = !filtOpen; more = false; }
    else if (t.closest('#mmore')) { more = !more; filtOpen = false; }
    else return;
    drawBar(state && state.rows ? state : null);
  });
  for (const e of ['popstate', 'hashchange']) window.addEventListener(e, closeSheet);  // (Back: what is below it changes)
  onPhone(on => { if (!on) closeSheet(); });
}
