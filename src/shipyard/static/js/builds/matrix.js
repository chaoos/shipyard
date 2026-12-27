// The Builds matrix: its view and filter, the cells and their badges (remotes, new), Recent builds, the connections
import {app} from '../app.js';
import {lookedAt} from '../attention.js';
import {buildBadge} from '../history.js';
import {filterFrom, instKey, parseQuery, queryOk} from '../lib/filter.js';
import {tabsHtml} from '../lib/keys.js';
import {loadingHtml} from '../lib/load.js';
import {buildMsgT, cT, mT, nameHtml, reasonText, specWord, tT, titleOf} from '../lib/names.js';
import {paint} from '../lib/paint.js';
import {isPhone, onPhone} from '../lib/phone.js';
import {fitHeight} from '../lib/reveal.js';
import {cellHash, formatRoute} from '../lib/route.js';
import {mdPlain} from '../lib/md.js';
import {$, ROW_TAB, agoT, agoTip, asBtn, badge, closeBtn, cls, dur, esc, fmtMem, foldBtn, ico, kindOf, partsHtml, pulse, shPath, shaText, shortPath} from '../lib/util.js';
import {refreshSoon, state} from '../live.js';
import {navBuilds, renderNav, syncRoute, view} from '../nav.js';
import {pend, remCheckTotal, remChecking} from './actions.js';
import {btChip, memText, progBar, progText, renderDetail, testChip, warnChip} from './detail.js';
import {closeSheet, drawBar, drawSheet, fitPhone, phoneTable} from './phone.js';
// --- matrix -----------------------------------------------------------------------------------------
// The view (remembered in this browser): rows codes ▸ variants and columns machines ▸ environments, or swapped;
// a filter (the CLI's code@machine%env:variant, with * and ?, several separated by spaces or commas; machines and codes
// by id or title: lib/filter.js; a name clicked: by its title when that is a spec word) and a state;
// collapsed groups (a code's variants, a machine's environments: one summary cell each); compact (squares).
const MV_KEY = 'shipyard.matrix';
export let mv = {q: '', st: 'all', rows: 'code', compact: false, collapsed: {}, ms: [], cs: []};  // (ms, cs: the machines, codes picked)
try { Object.assign(mv, JSON.parse(localStorage.getItem(MV_KEY) || '{}')); } catch { }
if (!Array.isArray(mv.ms)) mv.ms = [];
if (!Array.isArray(mv.cs)) mv.cs = [];
// (a link's filter is for this page: the one remembered stays as it was, until the filter is changed here)
let kept = null;
export function saveMv() { try { localStorage.setItem(MV_KEY, JSON.stringify(kept ? {...mv, ...kept} : mv)); } catch { } }
const FILTER = ['q', 'st', 'ms', 'cs'];  // (changed here: kept dropped, this one remembered)
const ACTIVE_STATES = ['running', 'starting', 'queued'];
// (new: a build finished since the cell was last looked at; one looked at while the chip is on stays shown while it is
// on: newShown)
const ST_CHIPS = [['new', 'new', c => isNew(c) || newShown.has(seenKey(c))], ['stale', 'stale', c => c.state === 'stale'], ['failed', 'failed', c => ['failed', 'lost', 'skipped'].includes(c.state)],
  ['running', 'running', c => ACTIVE_STATES.includes(c.state) || (c.active && c.active.length > 0)], ['never', 'never built', c => c.state === 'never built'],
  ['remote', 'remote ahead', c => !!c.remote_behind]];
// the filter as a link gives it (a route with any of q, st, m, c: the whole filter, as typed; not remembered)
export function setFilter(r) {
  if (!kept) kept = Object.fromEntries(FILTER.map(k => [k, mv[k]]));
  Object.assign(mv, filterFrom(r, ST_CHIPS.map(x => x[0])));
  $('#mq').value = mv.q;
}
const RANK = {failed: 0, lost: 0, skipped: 0, stale: 1, running: 2, starting: 2, queued: 2, 'never built': 3, configured: 4, cleaned: 4, checking: 5, 'up to date': 6};
export const rank = c => RANK[c.state] ?? 5;
const mOf = c => c.machine.split('%')[0];
// what is shown: the filter, the state chip and the machines and codes picked (a name no longer there dropped first);
// one predicate for the matrix's cells, the stale ones its Update takes (app.staleShown) and Recent. Its parts for the
// chips' counts: base (the filter and the state), mOk, cOk (the picks); filtering: any of them on
function shownPred(s = state) {
  const ms = new Set(s.machines.map(m => m.machine || m.name)), cs = new Set(s.rows.map(r => r.code));
  mv.ms = mv.ms.filter(m => ms.has(m)); mv.cs = mv.cs.filter(c => cs.has(c));
  const terms = parseQuery(mv.q), chip = ST_CHIPS.find(x => x[0] === mv.st);
  const base = c => queryOk(c, terms, app.titles) && (!chip || chip[2](c));
  const mOk = c => !mv.ms.length || mv.ms.includes(mOf(c)), cOk = c => !mv.cs.length || mv.cs.includes(c.code);
  return Object.assign(c => base(c) && mOk(c) && cOk(c), {terms, chip, base, mOk, cOk, filtering: !!(terms.length || chip || mv.ms.length || mv.cs.length)});
}
// the two axes: code groups (leaves: its variants) and machine groups (leaves: its environments, or itself)
function matrixAxes(s) {
  const codes = [], machs = [];
  for (const r of s.rows) {
    let g = codes.find(x => x.key === r.code);
    if (!g) codes.push(g = {kind: 'code', key: r.code, leaves: []});
    g.leaves.push({key: r.code + ':' + r.variant, row: r, variant: r.variant});
  }
  for (const m of s.machines) {
    const name = m.machine || m.name;
    let g = machs.find(x => x.key === name);
    if (!g) machs.push(g = {kind: 'machine', key: name, m, leaves: []});
    g.leaves.push({key: m.name, m, env: m.env});
  }
  return {codes, machs};
}
const sub = g => g.kind === 'code' ? g.leaves.length > 1 || g.leaves[0].variant !== 'default' : g.leaves.some(l => l.env);
const isCollapsed = g => !!mv.collapsed[g.kind + ':' + g.key] && g.leaves.length > 1;
export const facts = (name, m) => Object.entries(m.facts || {}).map(([k, v]) => `<span class="fact" title="the var ${esc(k)} of ${esc(tT(name))}: codes choose by it">${esc(k)}=${esc(v)}</span>`).join('');
// a target as one types it in the filter: its machine by title when that is a spec word (lib/names.js specWord)
export const specT = t => { const i = t.indexOf('%'); return i < 0 ? specWord('machines', t) : specWord('machines', t.slice(0, i)) + t.slice(i); };
// a name's tooltip: its id (if not its title), its description (only ever shown there), and what a click on it does
export const idLine = (kind, id) => titleOf(kind, id) === id ? '' : `id ${id}\n`;
const tipOf = (desc, only, idl = '') => esc(idl + (desc ? mdPlain(desc) + '\n' : '') + `(click: only ${only})`);
const tw = g => g.leaves.length > 1 ? `<span class="tw"${foldBtn(!isCollapsed(g), g.kind === 'code' ? cT(g.key) : mT(g.key))} data-k="tw:${esc(g.kind + ':' + g.key)}" data-toggle="${esc(g.kind + ':' + g.key)}" title="${isCollapsed(g) ? 'expand' : 'collapse'}">${isCollapsed(g) ? '▸' : '▾'}</span>` : '';

// the remote of a code's variant (as last checked) and what is only in the clone; full: with words for the detail;
// code: while its remote is being asked (Check remotes), checking… instead of what the last check said; short (compact):
// each its sign and number, the words first in its title
export function remoteBadges(r, full, code, short = false) {
  if (!r || r.kind === 'none') return '';
  const o = esc(r.remote || 'origin'), at = r.remote_sha ? r.remote_sha.slice(0, 10) : '', out = [];
  const rb = (kind, sign, words, tip) => out.push(`<span class="rb ${kind}" title="${short ? words + ': ' : ''}${tip}">${short ? sign : words}</span>`);
  if (code && remChecking.has(code) && ['branch', 'tag'].includes(r.kind))
    rb('none pulse', '…', 'checking…', `asking ${o} for ${esc(r.ref || r.branch || '')}${r.checked ? ` (last checked ${esc(agoTip(r.checked))})` : ''}`);
  else if (r.error) rb('err', '!', r.missing ? 'needs ' + esc(r.need) : r.login ? esc(r.need) + ': log in' : 'remote: error', esc(r.error));
  else if (r.kind === 'pinned') rb('none', '•', 'pinned', `built from the commit ${esc(r.branch)}: nothing on a remote to follow`);
  else if (r.kind === 'detached') rb('none', '•', 'detached', 'the clone has no branch checked out: nothing on a remote to compare with');
  else if (r.absent) rb('err', '!', `${esc(r.ref)} not on ${o}`, `${o} has no ${r.kind} ${esc(r.ref)}`);
  else if (r.behind) rb('down', '↓' + r.behind, `↓ ${r.behind} on ${o}`, `${o}/${esc(r.ref)} (${at}) has ${r.behind} commit(s) the ${r.local ? 'branch ' + esc(r.local) : 'clone'} has not`);
  else if (r.moved) rb('down', '↓', `↓ ${o} moved`, `${o}/${esc(r.ref)} is at ${at}, a commit the clone does not have yet: Fetch to see what changed`);
  else if (r.remote_sha && !r.ahead) rb('ok', '✓', 'in sync', `${o}/${esc(r.ref)} is at ${at}, as here`);
  if (r.ahead) rb('up', '↑' + r.ahead, `↑ ${r.ahead} not pushed`, `commits of ${esc(r.local)} that ${r.no_remote_branch ? `are on no remote (${o} has no branch ${esc(r.ref)})` : `are not on ${o}`}`);
  if (r.changed || r.untracked) {
    const what = [r.changed ? r.changed + ' changed' : '', r.untracked ? r.untracked + ' untracked' : ''].filter(Boolean).join(', ');
    const how = r.builds_changes === 'all' ? 'built: the variant builds the current state of the clone, untracked files too'
      : r.builds_changes === 'tracked' ? 'the changes of tracked files are built (as +changes); untracked files are not'
      : `not built: the variant builds ${r.kind === 'pinned' ? 'the commit' : r.kind === 'tag' ? 'the tag' : 'the branch'} ${esc(r.branch || '')} as committed`;
    rb('edit' + (r.builds_changes === 'none' ? ' dim' : ''), '✎' + ((r.changed || 0) + (r.untracked || 0)), `✎ ${what}${full && r.builds_changes === 'none' ? ' · not built' : ''}`, `uncommitted changes in the working tree of the clone: ${how}`);
  }
  if (!r.checked && ['branch', 'tag'].includes(r.kind) && full) out.push('<span class="meta">remote not checked yet</span>');
  return out.join(' ');
}
export function remoteDetail(r) {
  if (!r || !app.sel) return '';
  const src = r.ref ? `${esc(r.remote)}/${esc(r.ref)}` : '', rk = 'remote:' + app.sel.code + ':' + app.sel.variant;
  const busy = pend.has(rk);
  // the commits of one side (at most 30 of them come, newest first): folded when more than 5, and how many are left out
  const fold = (cs, total, sign, head, log) => {
    const n = Math.max(total || 0, cs.length), k = `rf:${sign}:${esc(`${app.sel.code}:${app.sel.variant}`)}`;
    const rows = !cs.length ? '' : `<div class="rlist" data-keep="${k}">${cs.map(x => `<div>${sign} <span class="mono">${esc(x.sha)}</span>${esc(x.subject)} <span class="meta">— ${esc(x.author || '')}${x.time ? ', ' + agoT(x.time) : ''}</span></div>`).join('')}
      ${n > cs.length ? `<div class="meta">… and ${n - cs.length} more (<code>${log}</code> in the clone)</div>` : ''}</div>`;
    return rows && n > 5 ? `<details class="rfold" data-k="${k}"><summary class="meta">${head}</summary>${rows}</details>` : `<div class="meta">${head}</div>${rows}`;
  };
  let h = `<div class="meta remote">${r.kind === 'none' ? esc(r.why || 'no remote') : r.kind === 'pinned' ? 'a fixed commit' : r.kind === 'detached' ? 'no branch checked out'
      : `${r.kind === 'tag' ? 'tag' : 'remote'} <span class="mono">${src}</span>${r.remote_sha ? ` at <span class="mono">${r.remote_sha.slice(0, 10)}</span>` : ''}`}
    ${remoteBadges(r, true, app.sel.code)}${r.checked ? ` <span>(checked ${agoT(r.checked)}${r.via ? ', logged in with ' + esc(r.via) : ''})</span>` : ''}
    ${['branch', 'tag'].includes(r.kind) ? `<button class="small${busy ? ' busy' : ''}" data-rcheck ${busy ? 'disabled' : ''} title="Ask ${esc(r.remote)} for ${esc(r.ref)} (git ls-remote: nothing changes here)">⟳ Check</button>` : ''}
    ${r.kind === 'branch' ? `<button class="small${busy ? ' busy' : ''}" data-rfetch ${busy ? 'disabled' : ''} title="git fetch ${src}: brings its commits into the clone (${src} moves; no pull, no merge: your branch and files stay)">Fetch</button>` : ''}</div>`;
  if (r.error) h += `<div class="banner err">${esc(r.error)}${r.missing ? `<div class="meta">Install ${esc(r.need)}, then log in once in a terminal:</div><pre>${esc(r.need)} auth login${r.host && !['github.com', 'gitlab.com'].includes(r.host) ? ' --hostname ' + esc(r.host) : ''}</pre>`
    : r.login ? `<pre>${esc(r.need)} auth login${r.host && !['github.com', 'gitlab.com'].includes(r.host) ? ' --hostname ' + esc(r.host) : ''}</pre>` : ''}</div>`;
  if (r.behind) h += `<div class="meta">${r.local ? (r.ahead ? `the branch ${esc(r.local)} and ${src} diverged: <code>git pull --rebase</code> (or merge) in the clone, then Update`
      : `<code>git pull</code> in the clone (the branch ${esc(r.local)}), then Update`) : 'Fetch, then Update builds them'}</div>`
    + fold(r.on_remote || [], r.behind, '↓', `↓ ${r.behind} on ${esc(r.remote)}, not in what is built from`, `git log ${esc(r.local || '') || (r.kind === 'tag' ? esc(r.ref) : src)}..${esc((r.remote_sha || '').slice(0, 10))}`);
  else if (r.moved) h += `<div class="meta">${src} moved to a commit the clone does not have: Fetch to see the commits</div>`;
  if (r.not_pushed && r.not_pushed.length) h += fold(r.not_pushed, r.ahead, '↑', `↑ ${r.ahead} not pushed (built here, but on no remote)`, r.no_remote_branch ? `git log ${esc(r.local)} --not --remotes` : `git log ${src}..${esc(r.local)}`);
  const files = (r.changed_files || []).map(f => `<div>✎ <span class="mono">${esc(f)}</span></div>`).concat((r.untracked_files || []).map(f => `<div>✎ <span class="mono">${esc(f)}</span><span class="meta">untracked</span></div>`));
  if (files.length) h += `<div class="meta">uncommitted (${r.builds_changes === 'all' ? 'built' : r.builds_changes === 'tracked' ? 'tracked files built, untracked not' : 'not built'})</div><div class="rlist">${files.join('')}</div>`;
  return h;
}

// the builds finished since a cell was last looked at (clicked): the newest finished job each cell has been seen
// with, in this browser. A cell met for the first time counts as seen; so does the one shown below the matrix
const SEEN_KEY = 'shipyard.seen';
let seen = null;
export const readSeen = () => { try { seen = JSON.parse(localStorage.getItem(SEEN_KEY) || 'null') ?? seen; } catch { } };
readSeen();
const seenKey = c => `${c.code}@${c.machine}:${c.variant}`;
export const lastDone = c => Math.max(0, ...[c.ok, c.last, c.partial].filter(b => b && b.finished).map(b => b.id));
export const unseen = (k, id) => !!seen && id > (seen[k] || 0);
export const isNew = c => unseen(seenKey(c), lastDone(c));
// each cell's newest finished job and how it ended ({cell: [id, state]}; a hidden page has it from /api/counts)
export const endedOf = rows => Object.fromEntries(rows.flatMap(r => Object.values(r.cells)).map(c => {
  const n = lastDone(c), j = [c.ok, c.last, c.partial].find(b => b && b.id === n);
  return [seenKey(c), [n, j ? j.state : null]];
}));
const newShown = new Set();
export const matrixCell = s => { for (const r of (state && state.rows) || []) for (const c of Object.values(r.cells)) if (c.code === s.code && c.machine === s.machine && c.variant === s.variant) return c; return null; };
export function markUnread(s) {  // (a cell's finished builds as not looked at: new again, yellow, until it is clicked; the server's too)
  const c = matrixCell(s);
  if (!c || !seen) return;
  lookedAt([], [c.ok, c.last, c.partial].filter(b => b && b.finished).map(b => b.id), true);
  seen[seenKey(c)] = 0;
  try { localStorage.setItem(SEEN_KEY, JSON.stringify(seen)); } catch { }
}
export function syncSeen(ended) {
  const first = !seen;
  if (first) seen = {};
  let changed = first;
  for (const [k, [n]] of Object.entries(ended)) {
    const look = !document.hidden && view === 'builds' && app.sel && k === `${app.sel.code}@${app.sel.machine}:${app.sel.variant}`;
    if ((!(k in seen) || look) && seen[k] !== n) {
      if (look && mv.st === 'new' && unseen(k, n)) newShown.add(k);
      seen[k] = n; changed = true;
    }
  }
  if (changed) try { localStorage.setItem(SEEN_KEY, JSON.stringify(seen)); } catch { }
}
export const noUpdate = c => c.stages && c.stages.update;  // (why it cannot be updated: its render failed)
const newTip = c => isNew(c) ? ` · new: build ${lastDone(c)} finished since you last looked (click)` : '';

// what the configuration says of a cell (tip: in full, and what to do); those every cell of a code's variant has alike
// are said once, at its row (or column), a short mark in its cells
function cellNotes(c) {
  const bt = c.build_type, out = [];
  if (c.error) { const text = buildMsgT(c.error); out.push({key: 'error', text, tip: text}); }
  if (bt && bt.unused) { const text = `build_type ${bt.set} not used by any command`; out.push({key: 'build_type', text, tip: text + ': add {cmake_build_type} (or -DCMAKE_BUILD_TYPE={build_type}) to the configure command'}); }
  if (c.missing && c.missing.length) { const text = 'not set: ' + c.missing.join(', '); out.push({key: 'missing', text, tip: text + ' (requires_env: the environment there does not set them)'}); }
  return out;
}
export function sharedNotes(row) {
  const cs = Object.values(row.cells).map(cellNotes);
  return cs.length < 2 ? [] : cs[0].filter(n => cs.every(ns => ns.some(x => x.key === n.key && x.text === n.text)));
}
export const notesTip = ns => esc(ns.map(n => n.tip).join('\n'));

// compact: a square's sign, not its color alone (none: up to date, never built …), and what the squares say
const SQ_GLYPH = {failed: '✗', lost: '✗', skipped: '✗', stale: '↻', running: '▶', starting: '▶', queued: '◷'};
export const glyph = st => SQ_GLYPH[st] ? `<span aria-hidden="true">${SQ_GLYPH[st]}</span>` : '';
const legendHtml = () => [...['up to date', 'stale', 'failed', 'running', 'queued'].map(st => [cls(st), glyph(st), st]), [cls('never built'), '', 'never built / cleaned / configured'],
  ['lnew', '', 'new'], ['lrbh', '', '↓ remote ahead'], [cls('never built'), '<span>3</span>', 'a group: its builds']].map(([k, g, w]) => `<span><span class="sq ${k}">${g}</span> ${w}</span>`).join('')
  + '<span>— not built there</span>';

const cellName = c => `${cT(c.code)}${c.variant !== 'default' ? ':' + c.variant : ''}@${tT(c.machine)}`;
// its Update, and what is below its state (of the matrix's cell, and of a phone's line of it: builds/phone.js): how far it is, what is
// built and when (bid: the build, as a link maybe), why it is stale, what failed; shared: its variant's sharedNotes
export function updateBtn(c) {
  const busy = pend.has('build:' + seenKey(c));
  return `<button class="small${busy ? ' busy' : ''}" data-build aria-label="Update ${esc(cellName(c))}" title="${c.active.length ? 'a job of it is ' + esc(c.active[c.active.length - 1].state) : noUpdate(c) ? esc(noUpdate(c)) : 'Update: ' + esc(c.plan || 'what is needed')}" ${c.active.length || noUpdate(c) || busy ? 'disabled' : ''}>Update</button>`;
}
export function cellInfo(c, bid, shared, act = c.active.length ? c.active[c.active.length - 1] : null) {
  const ok = c.ok;
  return `${act && act.state === 'running' && act.progress ? `${progBar(act.progress)}<div class="meta" style="color:var(--run)">${esc(progText(act.progress))}${act.progress.mem ? ' · ' + memText(act.progress) : ''}${act.progress.counts ? ' ' + warnChip(act) : ''}</div>` : ''}
    ${ok ? `<div class="meta mono">${shaText(ok)}</div><div class="meta">${c.remote_behind ? '<span class="rdown" title="the remote has commits this build has not (as last checked)">↓</span> ' : ''}${bid} · ${agoT(ok.finished)}${c.build_type && (c.build_type.built || c.build_type.next) ? ' ' + btChip(c.build_type, true) : ''} ${warnChip(ok)} ${testChip(c.tests, true)}</div>` : c.build_type && c.build_type.next ? `<div class="meta">${btChip(c.build_type)}</div>` : ''}
    ${c.partial ? `<div class="meta" title="the build directory has these targets built since${ok ? ` build ${ok.id}` : ''}: a test run tests them${ok ? '' : '; nothing else is built (Update builds all)'}"><span class="mono">${esc(c.partial.target)}</span> built only · build ${c.partial.id} · ${agoT(c.partial.finished)} ${warnChip(c.partial)}</div>` : ''}
    ${c.instances ? `<div class="meta" title="builds of this variant for studies (their changes to the build, a pinned commit): in its detail">+${c.instances} study build${c.instances > 1 ? 's' : ''}</div>` : ''}
    ${c.reasons.length ? `<div class="reasons">${c.reasons.map(r => esc(reasonText(r))).join(', ')}</div>` : ''}
    ${c.state !== 'running' && c.last && ['failed', 'lost', 'skipped'].includes(c.last.state) ? `<div class="cellerr" title="${esc(buildMsgT(c.last.error || c.last.state))}">${c.last.target ? kindOf(c.last) : 'build'} ${c.last.id}: ${esc(buildMsgT(c.last.error || c.last.state))} ${c.last.errors ? warnChip({errors: c.last.errors, warnings: 0}) : ''}</div>` : ''}
    ${cellNotes(c).filter(n => !shared.some(x => x.key === n.key)).map(n => `<div class="cellerr" title="${notesTip([n])}">${esc(n.text)}</div>`).join('')}`;
}
// (a cell's link: what the click on the cell does, by keyboard, or in another tab; the one selected is where Tab stops,
// else the first: renderMatrix)
function cellHtml(c, dim, shared) {  // (shared: its variant's sharedNotes)
  const key = `${c.code}@${c.machine}:${c.variant}`;
  const ok = c.ok, act = c.active.length ? c.active[c.active.length - 1] : null;
  const issel = app.sel && key === `${app.sel.code}@${app.sel.machine}:${app.sel.variant}`;
  const data = `data-code="${esc(c.code)}" data-machine="${esc(c.machine)}" data-variant="${esc(c.variant)}"`;
  const state = act ? act.state : c.state, name = esc(cellName(c));
  const link = (html, label = `${name}: ${esc(state)}`) => `<a class="cl" tabindex="${issel ? 0 : -1}" href="${esc(cellHash(c))}" aria-label="${label}">${html}</a>`;
  if (mv.compact) {
    const tip = esc(`${cT(c.code)}@${tT(c.machine)}${c.variant !== 'default' ? ':' + c.variant : ''} · ${state}${ok ? ` · build ${ok.id}, ${agoTip(ok.finished)}` : ''}${c.reasons.length ? ' · ' + c.reasons.map(reasonText).join(', ') : ''}${cellNotes(c).map(n => ' · ' + n.text).join('')}${c.remote_behind ? ' · ↓ the remote has commits this build has not' : ''}${newTip(c)}`);
    return `<td class="cell sqc${issel ? ' sel' : ''}${dim ? ' dim' : ''}${c.remote_behind ? ' rbh' : ''}${isNew(c) ? ' new' : ''}" ${data} data-sort="${rank(c)}" title="${tip}">${link(`<div class="sq ${cls(state)}" role="img" aria-label="${esc(state)}">${glyph(state)}</div>`, tip)}</td>`;
  }
  const onBadge = c.state !== 'stale' || !ok;  // (a stale one's badge says what changed: the link is on its build)
  const bid = ok ? `build ${ok.id}` : '', sb = buildBadge(c.state, c.code, c.machine, c.variant, c.reasons);
  const utd = c.state === 'up to date' && !c.active.length && !pend.has('build:' + key);  // (nothing to update: its button on hover or focus)
  return `<td class="cell${issel ? ' sel' : ''}${dim ? ' dim' : ''}${isNew(c) ? ' new' : ''}${utd ? ' utd' : ''}" ${data} data-sort="${rank(c)}"${isNew(c) ? ` title="${esc(newTip(c).slice(3))}"` : ''}>
    <div class="row">${onBadge ? link(sb) : sb}${act ? `<span class="meta">${esc(act.state === 'running' ? dur(act) : '')}</span>` : ''}
      <span style="margin-left:auto">${updateBtn(c)}</span></div>
    ${cellInfo(c, onBadge ? bid : link(bid), shared)}
    ${shared.length ? `<div class="cellerr" title="${notesTip(shared)}">⚠ config</div>` : ''}</td>`;
}
// a collapsed group's cell: a dot per cell (the shown ones), the worst state, and an Update of its stale ones (none
// shown: na says why)
function groupCellHtml(cs, expand, na) {
  if (!cs.length) return `<td class="na" title="${na}">—</td>`;
  const worst = cs.reduce((a, c) => rank(c) < rank(a) ? c : a, cs[0]);
  const n = cs.filter(c => c.state === worst.state).length, stale = cs.filter(c => c.state === 'stale' && !noUpdate(c));
  const counts = {};
  for (const c of cs) counts[c.state] = (counts[c.state] || 0) + 1;
  const tip = cs.map(c => `${tT(c.machine)}${c.variant !== 'default' ? ':' + c.variant : ''} (${cT(c.code)}): ${c.state}`).join('\n');
  const specs = esc(JSON.stringify(stale.map(c => ({code: c.code, machine: c.machine, variant: c.variant}))));
  const nw = cs.some(isNew) ? ' new' : '';
  if (mv.compact) return `<td class="cell sqc sum${nw}"${ROW_TAB} aria-label="${esc(tip)}; expand" data-expand="${esc(expand)}" data-sort="${rank(worst)}" title="${esc(tip)}"><div class="sq ${cls(worst.state)}">${cs.length > 1 ? `<span>${cs.length}</span>` : glyph(worst.state)}</div></td>`;
  return `<td class="cell sum${nw}"${ROW_TAB} aria-label="${esc(tip)}; expand" data-expand="${esc(expand)}" data-sort="${rank(worst)}" title="${esc(tip + '\n(click: expand)')}">
    <div class="row"><span class="dots">${cs.map(c => `<span class="${cls(c.state)}">●</span>`).join('')}</span>
      <span class="badge ${cls(worst.state)}">${n === cs.length && cs.length > 1 ? 'all ' : n + ' '}${esc(worst.state)}</span>
      ${stale.length ? `<span style="margin-left:auto"><button class="small" data-build-many="${specs}" aria-label="Update ${esc(stale.map(cellName).join(', '))}" title="Update the stale ones">Update ${stale.length}</button></span>` : ''}</div>
    <div class="meta">${Object.entries(counts).filter(([k]) => k !== worst.state).map(([k, v]) => `${v} ${esc(k)}`).join(' · ')}</div></td>`;
}

export function renderMatrix({poll = false} = {}) {
  const s = state, again = () => renderMatrix();  // (a poll's: once the user is done there)
  const phone = isPhone();
  if (!s || !s.rows) return renderFrame();  // (before the first matrix; a filter typed or a cell closed meanwhile: drawn with it)
  renderNav();  // (a cell clicked: looked at)
  $('#banner').innerHTML = (s.config_error ? `<div class="banner err">${esc(s.config_error)}</div>` : '')
    + ((s.no_envs || []).length ? `<div class="banner">${s.no_envs.map(m => `<a href="#/config/machines/${esc(m)}">${nameHtml('machines', m)}</a>`).join(', ')}: no environment, so nothing is built there. A machine's env lines (modules, compilers …) belong to an environment: add one to it.</div>` : '');
  const {codes, machs} = matrixAxes(s);
  const all = s.rows.flatMap(r => Object.values(r.cells));
  const pass = shownPred(s), {terms, chip, base, mOk, cOk, filtering} = pass;
  drawBar(s);
  const inQuery = all.filter(c => queryOk(c, terms, app.titles) && mOk(c) && cOk(c));
  // the machines' and codes' chips: each counted with the other filters (not its own kind's)
  const pick = (kind, name, n, on) => {
    const k = kind === 'ms' ? 'machines' : 'codes';
    return `<button type="button" class="chip${on ? ' on' : ''}${n ? '' : ' zero'}" aria-pressed="${on}" data-mpick="${kind}" data-name="${esc(name)}" title="${esc(idLine(k, name))}${on ? 'shown: click to leave out' : 'click: show it (with the others picked)'}">${ico(k.slice(0, -1))}${esc(titleOf(k, name))} ${n}</button>`;
  };
  const allOf = kind => `<button type="button" class="chip${mv[kind].length ? '' : ' on'}" aria-pressed="${!mv[kind].length}" data-mpick="${kind}" data-name="">all</button>`;
  paint($('#mfilt'), `<span class="chips"><span class="mflabel">${ico('machine')}machines</span>${allOf('ms')}${
      machs.map(g => pick('ms', g.key, all.filter(c => base(c) && cOk(c) && mOf(c) === g.key).length, mv.ms.includes(g.key))).join('')}</span>
    <span class="chips"><span class="mflabel">${ico('code')}codes</span>${allOf('cs')}${
      codes.map(g => pick('cs', g.key, all.filter(c => base(c) && mOk(c) && c.code === g.key).length, mv.cs.includes(g.key))).join('')}</span>`, {poll, again});
  // the bar: the state chips (counted within the query), the layout, compact
  paint($('#mchips'), `<button type="button" class="chip${!chip ? ' on' : ''}" aria-pressed="${!chip}" data-mst="all">all ${inQuery.length}</button>`
    + ST_CHIPS.map(([k, l, f]) => { const n = inQuery.filter(f).length; return phone && !n && mv.st !== k ? '' : `<button type="button" class="chip${mv.st === k ? ' on' : ''}${n ? '' : ' zero'}" aria-pressed="${mv.st === k}" data-mst="${k}">${l} ${n}</button>`; }).join('')
    + (filtering ? '<button type="button" class="chip" data-mclear title="show everything">✕ clear</button>' : ''), {poll, again});
  paint($('#mopts'), optsHtml());
  if (!phone) { $('#mlegend').hidden = !mv.compact; paint($('#mlegend'), mv.compact ? legendHtml() : ''); }
  const [R, C] = mv.rows === 'machine' ? [machs, codes] : [codes, machs];
  const get = (r, c) => { const [cl, ml] = mv.rows === 'machine' ? [c, r] : [r, c]; return cl.row.cells[ml.m.name] || null; };
  // what is shown: the leaves with a cell that passes (everything without a filter)
  const rowLeafOk = l => !filtering || C.some(g => g.leaves.some(o => { const c = get(l, o); return c && pass(c); }));
  const colLeafOk = l => !filtering || R.some(g => g.leaves.some(o => { const c = get(o, l); return c && pass(c); }));
  const rows = R.map(g => ({...g, vis: g.leaves.filter(rowLeafOk)})).filter(g => g.vis.length);
  const cols = C.map(g => ({...g, vis: g.leaves.filter(colLeafOk)})).filter(g => g.vis.length);
  // the shared notes of each variant
  const shared = new Map(codes.flatMap(g => g.leaves.map(l => [l.key, sharedNotes(l.row)])));
  if (phone) {
    phoneTable($('#matrix'), {s, rows, cols, get, filtering, pass, shared}, {poll, again});
    return renderAround(s, all, pass, {poll});
  }
  const folded = g => isCollapsed(g) && g.vis.length > 1;  // (one left by the filter: shown as it is)
  const colsOf = g => folded(g) ? [{group: g, leaves: g.vis}] : g.vis.map(l => ({group: g, leaves: [l]}));
  const flatCols = cols.flatMap(colsOf);
  const twoRows = cols.some(g => sub(g) && !folded(g));
  // the columns of only '—' (no code there, or a code's built nowhere; a filter leaves them out): narrow, the name cut,
  // in full in the title (naHead: its, or its group's); a '—' says what is not built where
  const nas = new Set(C.flatMap(g => g.leaves).filter(o => !R.some(g => g.leaves.some(l => get(l, o)))).map(o => o.key));
  const isNa = ls => ls.every(l => nas.has(l.key));
  const codeName = l => cT(l.row.code) + (l.variant !== 'default' ? ':' + l.variant : '');
  const naHead = (g, l) => `title="${esc(g.kind === 'machine' ? `${tT(l ? l.key : g.key)}: no code is built there` : `${l ? codeName(l) : cT(g.key)}: built on no machine`)}"`;
  const naTitle = (r, c) => {
    const [cl, ml] = mv.rows === 'machine' ? [c, r] : [r, c];
    return esc(`${codeName(cl)} is not built on ${tT(ml.key)} (Configuration → ${cT(cl.row.code)}: Where)`);
  };
  const cellsIn = (rl, cl) => rl.flatMap(r => cl.map(c => get(r, c))).filter(c => c && (!filtering || pass(c)));
  // the selected cell's row and column marked: its variant or code, its environment or machine (a group: when it is one
  // row or column, or folded; a study build's variant: none)
  const sl = app.sel, selLeaf = l => !!sl && (l.row ? l.row.code === sl.code && l.variant === sl.variant : l.m.name === sl.machine);
  const selIn = g => (!sub(g) || folded(g)) && g.vis.some(selLeaf);
  // (a folded group's cells show no notes: its row neither; compact: in the squares' tooltips)
  const rowErr = (g, l) => mv.compact || folded(g) ? '' : shared.get(l.key).map(n => `<div class="cellerr rowerr" title="${notesTip([n])}">${esc(n.text)}</div>`).join('');
  // the header: groups, then (if any has them) environments or variants
  const corner = mv.rows === 'machine' ? 'machine' : 'code';
  const gHead = g => g.kind === 'machine'
    ? `<a${asBtn()} class="focus" data-focus="@${esc(specWord('machines', g.key))}" title="${tipOf(g.m.description, mT(g.key), idLine('machines', g.key))}">${ico('machine')}${esc(mT(g.key))}</a><br><span class="host">${esc(g.m.host || 'this computer')}</span>${sub(g) ? '' : facts(g.key, g.m)}`
    : `<a${asBtn()} class="focus" data-focus="${esc(specWord('codes', g.key))}@" title="${tipOf(g.leaves[0].row.description, cT(g.key), idLine('codes', g.key))}">${ico('code')}${esc(cT(g.key))}</a>${!sub(g) || folded(g) ? `<div class="rbs">${remoteBadges(g.leaves[0].row.remote, false, g.leaves[0].row.code, mv.compact)}</div>` : ''}${sub(g) ? '' : rowErr(g, g.leaves[0])}`;
  const lName = (g, l) => g.kind === 'machine' ? partsHtml(l.env, ico('env') + '%')
    : partsHtml(l.variant, ico('variant') + (l.variant === 'default' ? '' : ':'));
  const lHead = (g, l) => g.kind === 'machine'
    ? `<a${asBtn()} class="focus" data-focus="@${esc(specT(l.key))}" title="${tipOf(l.m.env_description, tT(l.key))}">${lName(g, l)}</a>${facts(l.key, l.m)}`
    : `<a${asBtn()} class="focus" data-focus="${esc(specWord('codes', g.key))}:${esc(l.variant)}" title="${tipOf(l.row.variant_description, cT(g.key) + ':' + l.variant)}">${lName(g, l)}</a><div class="rbs">${remoteBadges(l.row.remote, false, l.row.code, mv.compact)}</div>${rowErr(g, l)}`;
  // two header columns if a row group has variants or environments (the group spans them, like the columns)
  const twoCols = rows.some(g => sub(g) && !folded(g));
  const colgroup = `<colgroup>${twoCols ? '<col class="cg"><col class="cl">' : '<col>'}${flatCols.map(c => isNa(c.leaves) ? '<col class="nacol">' : '<col>').join('')}</colgroup>`;
  let h = colgroup + `<thead><tr><th ${twoRows ? 'rowspan="2"' : ''} class="corner${twoCols ? ' c2' : ''}" ${twoCols ? 'colspan="2"' : ''}>${ico(corner)}${corner}</th>${cols.map(g => {
    const n = colsOf(g).length, two = sub(g) && !folded(g), na = isNa(g.vis), name = tw(g) + gHead(g);
    return `<th class="${two ? 'mgroup' : ''}${folded(g) ? ' collapsed' : ''}${selIn(g) ? ' selcol' : ''}${na ? ' nacol' : ''}" ${na ? naHead(g, !two && !folded(g) ? g.vis[0] : null) : ''} ${two ? `colspan="${n}"` : twoRows ? 'rowspan="2"' : ''}>${two ? `<div class="mglab">${name}</div>` : name}${folded(g) ? `<span class="meta"> · ${g.vis.length} ${g.kind === 'machine' ? 'environments' : 'variants'}</span>` : ''}</th>`;
  }).join('')}</tr>`;
  if (twoRows) h += `<tr>${cols.filter(g => sub(g) && !folded(g)).flatMap(g => g.vis.map(l => `<th class="envh${selLeaf(l) ? ' selcol' : ''}${isNa([l]) ? ' nacol' : ''}" ${isNa([l]) ? naHead(g, l) : ''}>${lHead(g, l)}</th>`)).join('')}</tr>`;
  h += '</thead><tbody>';  // (the header rows stay on top, the code and variant columns on the left, as the matrix scrolls)
  // the rows: the group (machine or code) in the first column, spanning the rows of its environments or
  // variants, each of them alike in the second; a group without them, or folded: one row over both columns
  const line = h => mv.compact ? `<div class="cline">${h}</div>` : h;  // (compact: a row one line high)
  const gCell = (g, span, both) => {
    const n = folded(g) ? `<div class="meta">${g.vis.length} ${g.kind === 'machine' ? 'environments' : 'variants'}</div>` : '';
    let body;
    if (g.kind === 'code') {
      const r = g.vis[0].row;
      body = `<a${asBtn()} class="name focus" data-focus="${esc(specWord('codes', g.key))}@" title="${tipOf(r.description, cT(g.key), idLine('codes', g.key))}">${ico('code')}${esc(cT(g.key))}</a>
        <div class="meta" title="${esc(shPath(r.path))}">${esc(shortPath(r.path))}</div>${n}${both ? leafInfo(g, g.vis[0]) : ''}`;
    } else {
      body = `<a${asBtn()} class="name focus" data-focus="@${esc(specWord('machines', g.key))}" title="${tipOf(g.m.description, mT(g.key), idLine('machines', g.key))}">${ico('machine')}${esc(mT(g.key))}</a>
        <div class="meta">${esc(g.m.host || 'this computer')}</div>${n}${both ? leafInfo(g, g.vis[0]) : ''}`;
    }
    return `<td class="code grp${selIn(g) ? ' selrow' : ''}" data-sort="${esc(titleOf(g.kind + 's', g.key))}" ${span > 1 ? `rowspan="${span}"` : ''} ${both && twoCols ? 'colspan="2"' : ''}>${line(tw(g) + body)}</td>`;
  };
  // what a variant or environment shows: the clone (commit, remote) or the environment's facts
  function leafInfo(g, l) {
    if (g.kind === 'code') {
      const r = l.row, any = Object.values(r.cells)[0], loc = any ? any.local : null;
      return (loc ? (loc.error ? `<div class="cellerr" title="${esc(loc.error)}">${esc(loc.error)}</div>` : `<div class="meta mono">${shaText(loc)}</div>`) : '')
        + `<div class="rbs">${remoteBadges(r.remote, false, r.code, mv.compact)}</div>${rowErr(g, l)}`;
    }
    return `<div>${facts(l.key, l.m)}</div>`;
  }
  const lCell = (g, l) => `<td class="code leaf${selLeaf(l) ? ' selrow' : ''}" data-sort="${esc(g.kind === 'code' ? l.variant : l.env)}">${line((g.kind === 'code'
    ? `<a${asBtn()} class="variant focus" data-focus="${esc(specWord('codes', g.key))}:${esc(l.variant)}" title="${tipOf(l.row.variant_description, cT(g.key) + ':' + l.variant)}">${lName(g, l)}</a>`
    : `<a${asBtn()} class="variant focus" data-focus="@${esc(specT(l.key))}" title="${tipOf(l.m.env_description, tT(l.key))}">${lName(g, l)}</a>`) + leafInfo(g, l))}</td>`;
  for (const g of rows) {
    const split = sub(g) && !folded(g), leaves = folded(g) ? [null] : g.vis;
    for (const [i, l] of leaves.entries()) {
      h += `<tr class="${i === leaves.length - 1 ? 'glast' : 'gin'}">` + (i === 0 ? gCell(g, split ? leaves.length : 1, !split) : '') + (split ? lCell(g, l) : '');
      for (const col of flatCols) {
        const rl = l ? [l] : g.vis, collapsedHere = !l || col.leaves.length > 1;
        if (collapsedHere) { h += groupCellHtml(cellsIn(rl, col.leaves), `${g.kind}:${g.key}|${col.group.kind}:${col.group.key}`,
          rl.some(r => col.leaves.some(o => get(r, o))) ? 'none of them is shown by the filter' : 'none of them is built here'); continue; }
        const c = get(l, col.leaves[0]);
        h += c ? cellHtml(c, filtering && !pass(c), shared.get(`${c.code}:${c.variant}`)) : `<td class="na" title="${naTitle(l, col.leaves[0])}">—</td>`;
      }
      h += '</tr>';
    }
  }
  if (s.rows.length && s.machines.length && !rows.length) h += `<tr><td colspan="${flatCols.length + (twoCols ? 2 : 1)}" class="meta">Nothing matches the filter.</td></tr>`;
  if (!h.includes('<a class="cl" tabindex="0"')) h = h.replace('<a class="cl" tabindex="-1"', '<a class="cl" tabindex="0"');  // (none selected, or not shown)
  const t = $('#matrix');
  paint(t, h + '</tbody>', {poll, again});
  t.classList.remove('phm');
  t.classList.toggle('compact', mv.compact);
  const stick = mv.compact ? (twoCols ? 250 : 200) : twoCols ? 340 : 260, narrow = flatCols.filter(c => isNa(c.leaves)).length;  // (stick: the columns that stay on the left; compact, the codes' columns: as wide as a remote's badge)
  t.style.setProperty('--stickw', stick + 'px');
  t.style.minWidth = `${stick + (mv.compact ? (mv.rows === 'machine' ? 50 : 30) * flatCols.length : 190 * (flatCols.length - narrow) + 64 * narrow)}px`;
  fitMatrix();
  renderAround(s, all, pass, {poll});
}
// what is around the table: the buttons of the heading, Recent; on a phone the sheet of a cell too
function renderAround(s, all, pass, {poll}) {
  const {filtering} = pass, phone = isPhone();
  app.staleShown = all.filter(c => c.state === 'stale' && !noUpdate(c) && (!filtering || pass(c))).map(c => ({code: c.code, machine: c.machine, variant: c.variant}));
  const n = app.staleShown.length;
  paint($('#rchecked'), remChecking.size ? `checking remotes: ${remCheckTotal - remChecking.size} of ${remCheckTotal}…`
    : s.remotes_checked ? `remotes checked ${agoT(s.remotes_checked)}` : '');  // (anew only when it changed: its tooltip stays)
  $('#build-stale').disabled = !n;
  $('#build-stale').classList.toggle('primary', n > 0);
  $('#build-stale').textContent = phone ? `Update ${n} stale` : (filtering ? 'Update stale shown' : 'Update all stale') + (n ? ` (${n})` : '');
  $('#rchecked').classList.toggle('now', remChecking.size > 0);
  // (off until the state is there, with no code to check, and while checking: as pulse left it)
  const rb = $('#check-remotes'), remotes = s.rows.some(x => x.remote && ['branch', 'tag'].includes(x.remote.kind));
  rb.dataset.tip ||= rb.title;
  rb.disabled = !remotes || rb.classList.contains('busy');
  rb.title = remotes ? rb.dataset.tip : 'No code builds from a branch or tag of a remote';
  renderFirst(s);
  renderRecent({poll});  // (the filter's changes too)
  drawSheet({poll});
}
// the layout and compact
const optsHtml = () => tabsHtml([['code', 'codes × machines', 'rows: codes and their variants; columns: machines and their environments'],
    ['machine', 'machines × codes', 'rows: machines and their environments; columns: codes and their variants']], mv.rows === 'machine' ? 'machine' : 'code', 'mrows', {cls: 'seg', label: 'Rows and columns'})
  + tabsHtml([['0', 'detailed'], ['1', 'compact', 'a square per build, the details in its tooltip']], mv.compact ? '1' : '0', 'mcompact', {cls: 'seg', label: 'Cells'});
// Before the first matrix (the page just opened, the server just started): its frame, the chips there but off and without
// their numbers, 'loading the builds…' in a box of a small matrix's height (index.html has it so from the start); Recent too
function renderFrame() {
  drawBar(null);
  const off = (on, html) => `<button type="button" class="chip${on ? ' on' : ''}" disabled>${html}</button>`;
  paint($('#mfilt'), ['machine', 'code'].map(k => `<span class="chips"><span class="mflabel">${ico(k)}${k}s</span>${off(true, 'all')}</span>`).join('\n    '));
  paint($('#mchips'), off(mv.st === 'all', 'all') + ST_CHIPS.filter(([k]) => !isPhone() || mv.st === k).map(([k, l]) => off(mv.st === k, l)).join(''));
  paint($('#mopts'), optsHtml());
  if (!$('#matrix .mload')) paint($('#matrix'), `<tr><td class="mload">${loadingHtml('the builds')}</td></tr>`);
  if (!$('#recent .mload')) paint($('#recent'), '<tr><td class="mload"><p class="meta pulse">loading the last builds…</p></td></tr>');
}
// nothing to build yet (no machine or no code; not a configuration that does not load): the two steps in its place, with
// the filter, the chips and the table hidden, and Recent too while there are no builds (some: their history stays in reach)
function renderFirst(s) {
  const none = !s.config_error && (!s.machines.length || !s.rows.length), v = $('#v-builds');
  v.classList.toggle('unconfigured', none);
  v.classList.toggle('nobuilds', none && !s.builds.length);
  $('#mfirst').hidden = !none;
  if (!none) return paint($('#mfirst'), '');
  const ms = [...new Set([...s.machines.map(m => m.machine), ...(s.no_envs || [])])], cs = [...new Set(s.rows.map(r => r.code))];
  const links = (kind, ids) => ids.map(id => `<a href="#/config/${kind}/${esc(id)}">${nameHtml(kind, id)}</a>`).join(', ');
  const step = (done, what, link) => `<li${done ? ' class="done"' : ''}>${done ? '✓ ' : ''}${what} — ${link}</li>`;
  paint($('#mfirst'), `<div class="banner info"><p>Nothing to build yet:</p><ol class="firststeps">`
    + step(ms.length, 'a machine: where builds run (this computer, or a host over ssh)', ms.length ? links('machines', ms) : '<a href="#/config/machines/_new">Add a machine</a>')
    + step(cs.length, 'a code: a git clone and how to build it', cs.length ? links('codes', cs) : ms.length ? '<a href="#/config/codes/_new">Add a code</a>' : '(after the machine)')
    + '</ol><p>Builds then shows each code × machine.</p></div>');
}
// the matrix's box down to the first screen's bottom, its sideways scrollbar in sight (shown: Builds); a phone's: as high as it is
const fitMatrix = () => { if ($('#v-builds').hidden) return; if (isPhone()) fitPhone(); else fitHeight($('.mwrap')); };
// the view's controls
export function wireMatrix() {
  onPhone(() => { renderMatrix(); renderDetail(); navBuilds(); });  // (another table, a cell's detail in place of it)
  let fitting = false;  // (a resize: fitted again, once a frame)
  window.addEventListener('resize', () => { if (!fitting) { fitting = true; requestAnimationFrame(() => { fitting = false; fitMatrix(); }); } });
  document.addEventListener('click', ev => {
    const t = ev.target;
    const set = (k, v) => { if (FILTER.includes(k)) kept = null; mv[k] = v; saveMv(); renderMatrix(); syncRoute(); };
    const a = t.closest('[data-mst]'); if (a) { newShown.clear(); return set('st', a.dataset.mst === mv.st ? 'all' : a.dataset.mst); }
    if (t.closest('[data-mclear]')) { newShown.clear(); mv.st = 'all'; mv.ms = []; mv.cs = []; $('#mq').value = ''; if (!ev.detail) $($('#mq').offsetParent ? '#mq' : '#mfbtn').focus(); return set('q', ''); }  // (by keyboard: it goes, the focus to the filter)
    const pk = t.closest('[data-mpick]');
    if (pk) {  // (a machine or code: in or out of those shown; all: none picked)
      const k = pk.dataset.mpick, n = pk.dataset.name;
      return set(k, !n ? [] : mv[k].includes(n) ? mv[k].filter(x => x !== n) : [...mv[k], n]);
    }
    const one = t.closest('[data-mone]');  // (a phone: only this machine, or code; the one shown so, or all: all of them)
    if (one) {
      const k = one.dataset.mone, n = one.dataset.name, was = mv[k][0], had = document.activeElement === one;
      set(k, !n || mv[k].length === 1 && was === n ? [] : [n]);
      if (had && !one.isConnected) document.querySelector(mv[k].length ? '#mone .chip.on' : `#matrix thead [data-name="${CSS.escape(n || was)}"]`)?.focus({preventScroll: true});  // (it went: to what says the same)
      return;
    }
    const r = t.closest('[data-mrows]'); if (r) return set('rows', r.dataset.mrows);
    const cp = t.closest('[data-mcompact]'); if (cp) return set('compact', cp.dataset.mcompact === '1');
    const tg = t.closest('[data-toggle]');
    if (tg) { ev.stopPropagation(); mv.collapsed[tg.dataset.toggle] = !mv.collapsed[tg.dataset.toggle]; if (!mv.collapsed[tg.dataset.toggle]) delete mv.collapsed[tg.dataset.toggle]; saveMv(); return renderMatrix(); }
    const rm = t.closest('[data-rmore]');  // (Recent: more of the last builds)
    if (rm) { app.recentLimit += 100; pulse(rm, true); return refreshSoon(); }
    const ra = t.closest('[data-rall]');  // (a phone's Recent: all of those asked for)
    if (ra) { recentAll = true; renderRecent(); if (!ev.detail) document.querySelectorAll('#recent tr[data-id] a.cl')[RECENT_FEW]?.focus(); return; }
    const f = t.closest('#matrix [data-focus], #msheet [data-focus]');
    if (f) { ev.preventDefault(); ev.stopPropagation(); closeSheet(); $('#mq').value = f.dataset.focus; return set('q', f.dataset.focus); }
  }, true);
}
export function wireFilter() {
  let later = null;  // (the URL: once typing paused)
  document.addEventListener('input', ev => {
    if (ev.target.id !== 'mq') return;
    mv.q = ev.target.value; kept = null; saveMv(); renderMatrix();
    clearTimeout(later); later = setTimeout(() => { if (view === 'builds') syncRoute(); }, 300);
  });
  $('#mq').value = mv.q;
}

// the last builds (app.recentLimit), those the matrix's filter shows: a build of a cell (a study's: of its variant's) as
// the cell; one without a cell by its name and the picks, never under a state chip. A phone: the last 5 of them and those under
// way, the others once asked for
const RECENT_FEW = 5;
let recentAll = false;
function renderRecent({poll = false} = {}) {
  const pass = shownPred(), all = state.builds, n = all.length;
  const shown = !pass.filtering ? all : all.filter(b => {
    const k = instKey(b.variant), at = {code: b.code, machine: b.machine, variant: k ? k.base : b.variant}, c = matrixCell(at);
    return c ? pass(c) : !pass.chip && queryOk(at, pass.terms, app.titles) && pass.mOk(at) && pass.cOk(at);
  });
  const few = isPhone() && !recentAll ? shown.filter((b, i) => i < RECENT_FEW || ACTIVE_STATES.includes(b.state)) : shown, more = shown.length - few.length;
  $('#recent').classList.toggle('few', isPhone() && !recentAll);
  $('#recent-n').textContent = pass.filtering ? `${shown.length} of ${n}` : '';
  const what = b => {
    const k = instKey(b.variant), v = k ? k.base : b.variant;
    const of = k && [k.recipe && '+' + k.recipe, k.commit && 'commit ' + k.commit].filter(Boolean).join(', ');
    const tip = k && `a study's build${of ? ': ' + of : ''} (its own build directory)`;
    return `<a class="cl" href="${formatRoute({view: 'builds', build: b.id})}">${esc(cT(b.code))}${v !== 'default' ? ':' + esc(v) : ''}@${esc(tT(b.machine))}</a>${k ? `<span class="partchip" title="${esc(tip)}">study build</span>` : ''}`;
  };
  paint($('#recent'), '<tr><th>#</th><th data-l="">state</th><th data-l="">what</th><th>commit</th><th>when</th><th>took</th><th>error</th></tr>' +
    (few.map(b => `<tr data-id="${b.id}" data-code="${esc(b.code)}" data-machine="${esc(b.machine)}" data-variant="${esc(b.variant)}">
      <td>${b.id}</td><td>${badge(b.state)}</td><td>${what(b)}<span class="meta"> · ${kindOf(b)}${b.kind === 'test' && b.tests_of ? ' of ' + b.tests_of : ''}</span></td>
      <td class="mono">${shaText(b)} ${warnChip(b)} ${testChip(b.tests && {...b.tests})}</td><td>${agoT(b.finished || b.started || b.queued)}</td><td>${dur(b)}${b.progress ? ` <span style="color:var(--run)">${esc(progText(b.progress))}</span>` : ''}${b.progress && b.progress.mem ? ' · ' + memText(b.progress) : b.peak_mem ? ` <span class="meta" title="the most memory its processes used at once">· peak ${fmtMem(b.peak_mem)}</span>` : ''}</td>
      <td class="meta">${esc(buildMsgT(b.error))}</td></tr>`).join('')
    || `<tr><td class="meta" colspan="7">${n ? `None of the last ${n} builds is shown by the filter.` : 'No builds yet.'}</td></tr>`)
    + (more ? `<tr class="rmore"><td colspan="7"><button class="small" data-rall>${more} more</button></td></tr>` : n >= app.recentLimit ? '<tr class="rmore"><td colspan="7"><button class="small" data-rmore>older builds</button></td></tr>' : ''), {poll, again: () => renderRecent()});
}

const connSays = c => c.state === 'checking' ? 'not looked at yet' : c.state;

export function renderConns() {
  const cs = state.connections;
  paint($('#conns'), Object.entries(cs).map(([n, c]) =>
    `<span class="conn"${asBtn()} data-m="${esc(n)}" title="${esc(idLine('machines', n) + (c.error ? endOf(buildMsgT(c.error)) : connSays(c)))}"><span class="dot ${c.state}"></span>${esc(mT(n))}</span>`).join(''));
  if (app.popFor) renderPop({poll: true});
}

// What ssh or a command there said: why it failed is its end, before it what the machine greets with (a login banner of
// many lines): that end, the whole folded (short: as it is)
const endOf = t => { const l = t.trim().split(/\r\n?|\n/).pop().trim(); return l.length > 300 ? '…' + l.slice(-300) : l; };
function connSaid(k, text, of = '') {
  const t = buildMsgT(text).trim().replace(/\r\n?/g, '\n'), n = t.split('\n').length;
  if (n <= 6 && t.length <= 600) return `<pre class="meta">${esc(of + t)}</pre>`;
  return `<pre class="meta">${esc(of + endOf(t))}</pre><details data-k="${esc(k)}"><summary class="meta">all it said${n > 1 ? ` (${n} lines)` : ''}</summary><pre class="meta">${esc(t)}</pre></details>`;
}
// (what it said scrolls in a box of its own: the command and the buttons below it stay in sight)
export function renderPop({poll = false} = {}) {
  const c = state.connections[app.popFor], m = app.popFor;
  if (!c) { $('#pop').innerHTML = ''; app.popFor = null; return; }
  const cmd = 'shipyard connect ' + specWord('machines', m);
  const said = (c.error ? connSaid('conn:' + m, c.error) : '')
    + (c.poll_error && !(c.error && c.poll_error.endsWith(c.error)) ? connSaid('poll:' + m, c.poll_error, 'following builds: ') : '');  // (the same: once)
  paint($('#pop'), `<div class="pop"><div class="row"><b>${nameHtml('machines', m)}</b><span class="meta">${esc(c.host)}</span>${c.state === 'checking' ? `<span class="badge s-checking">${connSays(c)}</span>` : badge(c.state)}
    <span style="margin-left:auto">${closeBtn('data-close')}</span></div>
    ${said ? `<div class="popsaid" data-keep="said:${esc(m)}">${said}</div>` : ''}
    <p class="meta">${c.ok_at ? `last call worked ${agoT(c.ok_at)}. ` : ''}ssh runs without prompts. For a password or MFA, connect in a terminal:</p>
    <div class="row" style="align-items:center;gap:6px"><pre style="margin:0;flex:1">${esc(cmd)}</pre><button class="small" data-copy="${esc(cmd)}" title="Copy the command, to paste it into a terminal">Copy</button></div>
    <div class="row"><button data-act="connect">Connect</button><button data-act="reconnect">Reconnect</button><button data-act="disconnect">Disconnect</button></div></div>`, {poll, again: renderPop});
}
