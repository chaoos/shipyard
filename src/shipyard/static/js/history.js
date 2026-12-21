// What changed: outdated runs and stale builds (their badges and dialogs), the versions of a machine, code or study
import {app} from './app.js';
import {leaveCfg, renderCfgEditor} from './config/editor.js';
import {STUDY_DEFAULTS, startNewStudy} from './form/model.js';
import {schedulePreview} from './form/preview.js';
import {eventAbout, eventIcon, eventLink} from './lib/eventline.js';
import {lnOptsHtml, logOpt} from './lib/log.js';
import {cT, mT, reasonText, tT} from './lib/names.js';
import {paint} from './lib/paint.js';
import {toast, toastError} from './lib/toast.js';
import {$, ROW_TAB, agoT, agoTip, api, asBtn, badge, closeBtn, cls, esc, fmtMem, fmtWhen, ico, pulse, q} from './lib/util.js';
import {openDialog} from './lib/widgets.js';
import {canLeave, go, syncRoute, view} from './nav.js';
import {openOutdated} from './runs/accept.js';
import {loadRun, runToml} from './runs/study.js';
import {renderRun, renderRunInnerKeep} from './runs/view.js';
// the outdated badge of a run: click, what changed (openOutdated; before the run's own click: its output)
export function wireOutdatedBadges() {
  document.addEventListener('click', ev => {
    const b = ev.target.closest('[data-outdated]');
    if (b) { ev.stopPropagation(); ev.preventDefault(); openOutdated(b.dataset.outdated); return; }
    const sb = ev.target.closest('[data-stale]');
    if (sb) { ev.stopPropagation(); ev.preventDefault(); openStale(...JSON.parse(sb.dataset.stale)); return; }
    if (ev.target.closest('#old-dlg [data-oldclose]')) $('#old-dlg').close();
  }, true);
}
// the outdated badge of a run: click, what changed (openOutdated)
// a build's state; stale: click, why (what changed: openStale)
export const buildBadge = (state, code, machine, variant, reasons) => state === 'stale' && code && machine
  ? `<span class="badge ${cls('stale')} staleb"${asBtn()} data-stale="${esc(JSON.stringify([code, machine, variant || 'default']))}" title="${esc('Stale: ' + ((reasons || []).map(reasonText).join(', ') || 'changed since it was built'))} (click: what changed)">stale</span>` : badge(state);
export const oldBadge = (id, why) => `<span class="badge s-stale oldb"${asBtn()} data-outdated="${id}" title="${esc('Not as it would run now: ' + why.join('; '))} (click: what changed)">outdated</span>`;
// --- History: the versions of a machine, code or study (a save each), what each changed, restoring one; in its tab (not
// the dialog's) its log too: what was done and what came of it between them (GET /api/activity), by the toggles shown
// vhist: {kind, name, data ({versions}), sel (a version's n), against (prev: what it changed; now: it against now; n: version n against it), diff, err,
//   log (the tab's: with the events), ev ({events, more}: of it, newest first), evErr, pick (an event's id: its detail shown, not a version's)}
let vhist = null;
const EV_KIND = {studies: 'study', machines: 'machine', codes: 'code'};
const SHOWS = [['change', 'Changes', 'Each save: a version, what it changed'], ['action', 'Actions', 'What was done: Run, Try, Cancel, Delete, Fetch, Verify, Build, …'],
  ['outcome', 'Outcomes', 'What came of it: a batch done, a build, Fetch, Verify, the connection, …']];
let shows = {change: true, action: true, outcome: true};  // (kept in the browser)
try { shows = {...shows, ...JSON.parse(localStorage.getItem('shipyard.histshow') || '{}')}; } catch { }
// from the dialog to its History tab (the version shown there too)
function vhistGoto() {
  const h = vhist, dl = $('#vhist-dlg');
  if (dl) dl.close();
  if (h.kind === 'studies') {
    app.runTab = 'settings';
    if (app.runSel === h.name && runToml && runToml.name === h.name) { runToml.hist = true; runToml.on = false; vhistLoad('studies', h.name); renderRun(); syncRoute(); }
    else {
      app.runHistOpen = h.name;
      if (app.runSel === h.name) { app.runFormFor = undefined; renderRun(); syncRoute(); loadRun(true); }  // (its form not loaded yet: then, at its History)
      else go({view: 'runs', study: h.name, tab: 'settings'});
    }
  } else {
    if (!leaveCfg()) return;
    app.cfgShown = null;
    const s = app.cfgSel;
    if (view === 'config' && s && s.kind === h.kind && s.name === h.name) { app.cfgTab = 'history'; renderCfgEditor(); syncRoute(); } else go({view: 'config', kind: h.kind, name: h.name, tab: 'history'});
  }
}
export async function vhistLoad(kind, name, box) {
  const was = vhist && vhist.kind === kind && vhist.name === name ? vhist : null;
  const h = vhist = {kind, name, box: box || (kind === 'studies' ? '#run-view .vhist' : '#cfg-editor .vhist'), data: was ? was.data : null,
    sel: was ? was.sel : null, against: was ? was.against : 'prev', diff: was ? was.diff : null, err: null, typed: was ? was.typed : null,
    log: !box, ev: was ? was.ev : null, evErr: null, pick: was ? was.pick : null};
  vhistRender();
  const evs = h.log ? api('/api/activity?' + q({kind: EV_KIND[kind], subject: name, group: 'action,outcome'})).catch(e => ({error: e.message})) : null;  // (at once)
  try { h.data = await api(`/api/history/${kind}/${encodeURIComponent(name)}`); }
  catch (e) { h.err = e.message; }
  const ev = evs && await evs;
  if (vhist !== h) return;
  if (ev) { h.ev = ev.error ? null : {events: ev.events, more: ev.more}; h.evErr = ev.error || null; }
  const vs = h.data ? h.data.versions : [];
  if (!vs.some(v => v.n === h.sel)) h.sel = vs.length ? vs[h.data.deleted && vs.length > 1 ? 1 : 0].n : null;  // (a removed one: the version before)
  vhistRender();
  if (h.sel) vhistDiff();
}
// what the version chosen is shown against: as asked, where there is that (the newest: not against now, nor one against itself)
function vhistAgainst(h) {
  const vs = h.data ? h.data.versions : [];
  if (h.against === 'now') return h.data && (h.data.deleted || (vs.length && vs[0].n === h.sel)) ? 'prev' : 'now';
  return h.against !== 'prev' && +h.against !== h.sel && vs.some(v => v.n === +h.against) ? h.against : 'prev';
}
async function vhistOlder() {  // (the events before the oldest shown)
  const h = vhist, evs = h && h.ev && h.ev.events;
  if (!evs || !evs.length || h.ev.busy) return;
  h.ev.busy = true;
  let r;
  try { r = await api('/api/activity?' + q({kind: EV_KIND[h.kind], subject: h.name, group: 'action,outcome', before: evs[evs.length - 1].id})); }
  catch (e) { h.ev.busy = false; return toastError(e); }
  if (vhist !== h) return;
  h.ev = {events: [...evs, ...r.events], more: r.more};
  vhistRender();
}
async function vhistDiff() {
  const h = vhist, against = vhistAgainst(h), want = `${h.sel}/${against}`;
  h.want = want;
  if (!h.diff || h.diff.key !== want) { h.diff = null; vhistRender(); }
  let d;
  try { d = await api(`/api/history/${h.kind}/${encodeURIComponent(h.name)}/${h.sel}/diff?against=${against}`); } catch (e) { d = {error: e.message}; }
  if (vhist !== h || h.want !== want) return;
  h.diff = {...d, key: want};
  vhistRender();
}
function vhistRender() {  // (in the view it is of: the configuration's editor stays in the page, hidden, as the study's)
  const h = vhist, box = h && $(h.box);
  if (box) paint(box, vhistHtml(h.kind, h.name), {force: true});  // (a name being typed keeps the focus)
  const help = h && h.data && $('#vhist-dlg [data-hhelp]'), what = h && (h.kind === 'studies' ? 'study' : h.kind.slice(0, -1));
  if (help) help.innerHTML = h.data.deleted ? `Its versions until it was removed. <b>Restore…</b> loads one into a new ${what}, not saved: creating it makes it again (its history goes on).`
    : `Its versions, each save one. <b>Open in History</b> goes to the ${what}'s History, where one can be restored.`;
}
// whether the History in hand is of this one (not: another's was opened meanwhile, a machine's)
export const vhistOf = (kind, name) => !!vhist && vhist.kind === kind && vhist.name === name;
// a version's note; a copy's names the version it was copied from: a link to it
const vNoteHtml = v => v.source && v.origin === 'copied' ? `copied from ${versionRef(v.source)}` : esc(v.note);
export function vhistHtml(kind, name) {
  const h = vhist;
  if (!h || h.kind !== kind || h.name !== name) return '<p class="meta pulse">loading…</p>';
  if (h.err) return `<div class="err-inline">${esc(h.err)}</div>`;
  if (!h.data) return '<p class="meta pulse">loading…</p>';
  const vs = h.data.versions, newest = vs.length ? vs[0].n : 0, gone = h.data.deleted;
  const evs = h.log && h.ev ? h.ev.events.filter(e => shows[e.group]) : [], pe = h.pick && evs.find(e => e.id === h.pick);  // (an event chosen, shown)
  const sum = v => v.origin === 'deleted' ? 'removed' : !v.changes.length ? '' : esc(v.changes.slice(0, 3).join(' · ')) + (v.changes.length > 3 ? ` <span class="meta">+${v.changes.length - 3} more</span>` : '');
  const vRow = v => `<tr${ROW_TAB} data-hv="${v.n}" class="${v.n === h.sel && !pe ? 'on' : ''}" title="${esc(v.changes.join('\n'))}">
    <td class="vn">${vhistN(v)}</td><td class="meta" style="white-space:nowrap">${esc(fmtWhen(v.at))}</td>
    <td style="white-space:nowrap">${esc(v.how)}${v.n === newest && !gone ? ' <span class="meta">(now)</span>' : ''}${v.note ? ` <span class="meta vhnote" title="${esc(v.note)}">· ${vNoteHtml(v)}</span>` : ''}</td><td class="vhsum">${v.ran ? `<span class="vhran" title="What ran with this version">${ranText(v.ran)}</span>${v.changes.length || v.origin === 'deleted' ? ' · ' : ''}` : ''}${sum(v)}</td></tr>`;
  const items = [...(!h.log || shows.change ? vs.map(v => ({at: v.at, v})) : []), ...evs.map(e => ({at: e.at, e}))].sort((a, b) => b.at - a.at);
  const last = evs.length && h.ev.more ? items.findLastIndex(x => x.e) : -1;  // (older events: after the oldest shown)
  const rows = items.map((x, i) => (x.v ? vRow(x.v) : evRow(h, x.e)) + (i === last ? `<tr class="vhmore"><td colspan="4"><a${asBtn()} data-hmore title="The actions and outcomes before these">older actions and outcomes…</a></td></tr>` : '')).join('');
  const toggles = !h.log ? '' : `<div class="vhshow"><span class="chips" role="group" aria-label="shown in the History">${SHOWS.map(([k, label, tip]) =>
    `<a${asBtn(shows[k])} class="chip${shows[k] ? ' on' : ''}" data-hshow="${k}" title="${esc(tip)} (shown or not)">${label}</a>`).join('')}</span>${h.evErr ? `<span class="err-inline">What was done not known: ${esc(h.evErr)}</span>` : ''}</div>`;
  const list = toggles + (items.length ? `<div class="vhbox"><table class="vhlist" data-roving="tr[tabindex]">${rows}</table></div>` : `<p class="meta">Nothing shown: turn on Changes, Actions or Outcomes.</p>`);
  if (pe) return list + evDetail(h, pe);
  const v = vs.find(x => x.n === h.sel);
  if (!v || (h.log && !shows.change)) return list;
  const against = vhistAgainst(h), isNow = v.n === newest && !gone, others = vs.filter(x => x.n !== v.n && x.origin !== 'deleted');  // (the removal: no files)
  const label = f => f === 'TOML' ? `${v.as_name || h.data.shown}.toml` : f;
  const d = h.diff;
  let body = '<p class="meta pulse">loading…</p>';
  if (d && d.error) body = `<div class="err-inline">${esc(d.error)}</div>`;
  else if (d) {
    const ch = d.files.filter(f => f.status !== 'same'), same = d.files.filter(f => f.status === 'same');
    body = (ch.length ? (against === 'prev' ? '' : `<p class="meta" style="margin:8px 0 0">${against === 'now' ? `− v${v.n}, + now` : `− v${esc(against)}, + v${v.n}`}</p>`) + ch.map(f => `<div class="vhfile"><code>${esc(label(f.name))}</code> <span class="meta">${f.status}${f.status === 'added' && d.a === 'nothing' ? '' : ''}</span>
        ${udiffBox(f.diff)}</div>`).join('')
      : `<p class="meta">${against === 'now' ? 'The same as now.' : against !== 'prev' ? `The same as version ${esc(against)}.` : 'Nothing changed in its files.'}</p>`)
      + (same.length ? `<p class="meta">unchanged: ${same.map(f => esc(label(f.name))).join(', ')}</p>` : '');
  }
  const first = d && d.a === 'nothing';
  return list + `<div><div class="row" style="flex-wrap:wrap;gap:8px"><b>Version ${v.n}</b>${h.kind === 'studies' && !gone ? `<input type="text" data-hname value="${esc(h.typed && h.typed.n === v.n ? h.typed.text : v.name || '')}" placeholder="a name, e.g. added Q" aria-label="name of version ${v.n}" title="A name for this version, shown where its runs say which they ran with (saved as you leave the field or press Enter; Escape: as it was; empty: none)">` : v.name ? `<b>${esc(v.name)}</b>` : ''}<span class="meta">${esc(v.how)}, ${esc(fmtWhen(v.at))} (${agoT(v.at)})${v.note ? ' · ' + vNoteHtml(v) : ''}${v.ran ? ` · ran with it: ${ranText(v.ran)}` : ''}</span>
      <span class="segs" style="margin:0"><a${asBtn(against === 'prev')} class="${against === 'prev' ? 'on' : ''}" data-hagainst="prev" title="Against the version before it">${first && against === 'prev' ? 'Its files' : 'What it changed'}</a>${gone || isNow ? '' : `<a${asBtn(against === 'now')} class="${against === 'now' ? 'on' : ''}" data-hagainst="now" title="What changed since: it against how it is now">Against now</a>`}</span>
      ${others.length ? `<select data-hagainst-n aria-label="against version" title="Against another version: what this one has that it did not"><option value="">against v…</option>${others.map(x => `<option value="${x.n}" ${String(x.n) === against ? 'selected' : ''}>against v${x.n}${x.name ? ' ' + esc(x.name) : ''}${x.n === newest && !gone ? ' (now)' : ''}</option>`).join('')}</select>` : ''}
      <span style="margin-left:auto">${h.box.startsWith('#vhist-dlg') && !gone ? `<button data-hgoto title="The ${h.kind === 'studies' ? 'study' : h.kind.slice(0, -1)}'s History, this version shown">Open in History →</button>` : isNow ? ''
        : `<button data-hrestore="${v.n}" ${v.origin === 'deleted' ? 'disabled title="The removal: restore the one before it"' : `title="${gone ? `Load it into a new ${h.kind.slice(0, -1)}'s editor, not saved: creating it makes it again` : 'Load it into the editor, not saved: Save makes it the current one'}"`}>Restore…</button>`}</span></div>
    ${body}</div>`;
}
const ranText = r => [r.batches ? `${r.batches} batch${r.batches > 1 ? 'es' : ''}` : '', r.runs ? `${r.runs} run${r.runs > 1 ? 's' : ''}` : '',
  r.attempts ? `${r.attempts} attempt${r.attempts > 1 ? 's' : ''}` : ''].filter(Boolean).join(' · ');
const WHO = {you: 'by you', shipyard: 'by shipyard', outside: 'noticed (outside shipyard)'};
// an event's link: where it goes (lib/eventline.js); a version of this one: that row chosen; of another thing: 'open'
function evGo(h, e, about) {
  const [href, label] = eventLink(e), v = e.refs && e.refs.version != null && !about && h.data.versions.find(x => x.id === e.refs.version);
  if (v) return `<a${asBtn()} data-hvgo="${v.n}" title="Version ${v.n}: what it changed">v${v.n}</a>`;
  return href && (label || about) ? `<a href="${esc(href)}" title="Open it">${esc(label || 'open')} →</a>` : '';
}
// an event between the versions: its mark, time, line (who it is about first, if not this one), link
function evRow(h, e) {
  const about = eventAbout(e, EV_KIND[h.kind], h.name);
  return `<tr${ROW_TAB} data-he="${e.id}" class="vhev ev-${e.group}${e.id === h.pick ? ' on' : ''}" title="${esc(`${e.group === 'action' ? 'Action' : 'Outcome'} ${WHO[e.who] || ''}`)}">
    <td class="vn"><span class="evmark" aria-hidden="true">${esc(eventIcon(e))}</span></td><td class="meta" style="white-space:nowrap">${esc(fmtWhen(e.at))}</td>
    <td class="vhsum vhevs" colspan="2">${esc(about + e.summary)} ${evGo(h, e, about)}</td></tr>`;
}
// what the line does not say (its detail, its refs): an event chosen
const DETAIL = {kb: 'size here', runs: 'runs', batches: 'batches', machines: 'directories removed, by machine', stay: 'kept on (not reached)', skipped: 'skipped (there already)',
  never: 'never run', repinned: 'commits pinned anew', error: 'error', ok: '✓', failed: '✗', offline: 'not reached', cancelled: 'cancelled', items: 'items', remote: 'remote',
  variant: 'variant', copy: 'the copy', title: 'its title', n: 'version', origin: 'how', changes: 'what changed'};
const detailVal = (k, x) => k === 'kb' ? fmtMem(x) : Array.isArray(x) ? x.join(', ') : x && typeof x === 'object' ? Object.entries(x).map(([a, b]) => `${k === 'machines' ? mT(a) : a}: ${b}`).join(', ') : String(x);
function evDetail(h, e) {
  const about = eventAbout(e, EV_KIND[h.kind], h.name), r = e.refs || {}, g = e.gone || {}, d = e.detail || {};
  const ids = (k, path) => (r[k] || []).map(i => (g[k] || []).includes(i) ? `${i} <span class="meta">(deleted)</span>` : `<a href="#/${path}/${i}">${i}</a>`).join(', ');
  const rows = [...Object.entries(d).filter(([k, x]) => k !== 'backfilled' && x != null && x !== '' && x !== 0 && !(typeof x === 'object' && !Object.keys(x).length)).map(([k, x]) => [DETAIL[k] || k, esc(detailVal(k, x))]),
    ...(r.batch != null ? [['batch', `#${r.batch}${g.batch ? ' <span class="meta">(deleted)</span>' : ''}`]] : []),
    ...((r.builds || []).length ? [[r.builds.length > 1 ? 'builds' : 'build', ids('builds', 'build')]] : []),
    ...((r.runs || []).length > 1 && r.runs.length <= 20 ? [['its runs', ids('runs', 'run')]] : (r.runs || []).length === 1 ? [['run', ids('runs', 'run')]] : [])];
  return `<div class="vhevd"><div class="row" style="flex-wrap:wrap;gap:8px"><b>${esc(about + e.summary)}</b>
      <span class="meta">${e.group === 'action' ? 'action' : 'outcome'} ${esc(WHO[e.who] || '')}, ${esc(fmtWhen(e.at))} (${agoT(e.at)})${d.backfilled ? ' · written when the log began' : ''}</span>
      <span style="margin-left:auto">${evGo(h, e, about)}</span></div>
    ${rows.length ? `<table class="kv">${rows.map(([k, x]) => `<tr><th>${esc(k)}</th><td>${x}</td></tr>`).join('')}</table>` : ''}</div>`;
}
async function vhistName() {  // (the name typed, left or Enter: once)
  const h = vhist, t = h && h.typed;
  if (!t || t.busy) return;
  const v = h.data && h.data.versions.find(x => x.n === t.n), text = t.text.trim();
  if (!v || text === (v.name || '')) { h.typed = null; return; }
  t.busy = true;
  try { v.name = (await api(`/api/history/studies/${encodeURIComponent(h.name)}/${t.n}/name`, {name: text})).name; } catch (e) { t.busy = false; return toastError(e); }  // (as typed, still there)
  if (h.typed === t) h.typed = null;
  const td = $(`${h.box} tr[data-hv="${v.n}"] .vn`);  // (its row only: the click that left the field may be on another)
  if (td) td.innerHTML = vhistN(v);
}
const vhistN = v => `v${v.n}${v.name ? ` <b title="${esc(v.name)}">${esc(v.name)}</b>` : ''}`;
async function vhistRestore(n) {
  const h = vhist;
  const r = await api(`/api/history/${h.kind}/${encodeURIComponent(h.name)}/${n}/restore`);
  if (h.data.deleted) {  // (a removed one: made again, a new one)
    const dl = $('#vhist-dlg');
    if (h.kind === 'studies') {
      if (!canLeave()) return;
      if (dl) dl.close();
      startNewStudy(); app.runForm = Object.assign(STUDY_DEFAULTS(), r.form); app.runFormDirty = true; app.runRestore = n; app.runRestoreOf = h.name;
      app.runSel = null; app.runData = null; app.runPost = null; syncRoute({push: true});
      renderRun();
    } else {
      if (!leaveCfg()) return;
      if (dl) dl.close();
      app.cfgRestore = {key: `${h.kind}/`, n, raw: r.raw, of: h.name, shown: h.data.title || h.data.shown}; app.cfgCarry = null; app.cfgShown = null; app.cfgDirty = false;
      const s = app.cfgSel;
      if (view === 'config' && s && s.kind === h.kind && !s.name) { app.cfgTab = 'toml'; renderCfgEditor(); syncRoute(); } else go({view: 'config', kind: h.kind, isNew: true, tab: 'toml'});
    }
    return;
  }
  if (h.kind === 'studies') {
    if (app.runSel !== h.name || !runToml) return;
    app.runRestore = n; runToml.hist = false; runToml.fromForm = false; app.runFormErr = null;
    if (r.toml_only) { runToml.on = true; runToml.text = r.raw; app.runFormDirty = runToml.text !== runToml.orig; }
    else { runToml.on = false; app.runForm = r.form; app.runFormDirty = true; }
    renderRunInnerKeep();
    if (!r.toml_only) schedulePreview(50);
    toast(`Version ${n} loaded${r.toml_only ? ' into the TOML (only study.toml differs: its comments stay)' : ' into the form'}: not saved yet`, 5000);
  } else {
    app.cfgRestore = {key: `${h.kind}/${h.name}`, n, raw: r.raw};
    app.cfgTab = 'toml'; app.cfgShown = null; renderCfgEditor(); syncRoute();
  }
}
// the removed machines, codes (the configuration's list) and studies (the studies' list): their histories, to restore one.
// kind: what it was, said too ('code, removed …': the configuration's list has two kinds; the studies' list one)
export const deletedHtml = (xs, {kind = true} = {}) => !(xs || []).length ? '' : `<div class="sep"></div><details class="cfgdel" data-k="deleted"><summary class="meta" style="padding:0 8px;cursor:pointer">Deleted (${xs.length})</summary>${xs.map(x => {
  const what = {machines: 'machine', codes: 'code', studies: 'study'}[x.kind];
  const named = x.title && x.title !== x.name;  // (by its title; the id in the tooltip, a study's beside it)
  const pre = kind ? `${what}, removed ` : 'removed ', note = !x.note ? '' : kind ? ' ' + x.note : ` (${x.note})`;
  return `<a${asBtn()} class="item" data-hdel="${x.kind}" data-hkey="${esc(x.key)}" data-hlabel="${esc(`Removed ${what} ${x.title || x.name}`)}" title="${named ? `id ${esc(x.name)}: ` : ''}Its versions until it was removed; restore one">${ico(what)}${esc(x.title || x.name)}${named && x.kind === 'studies' ? ` <span class="meta mono">${esc(x.name)}</span>` : ''}
    <span class="meta" title="${esc(pre + agoTip(x.at) + note)}">${esc(pre)}${agoT(x.at)}${esc(note)}</span></a>`;
}).join('')}</details>`;
// A unified diff (its lines, without the file lines), each line with the file's line number: of the new file, a
// removed line of the old one's (shown with Line numbers)
export function udiffBox(ls, opts = true) {
  let a = 0, b = 0, w = 1;
  const out = ls.map(l => {
    const m = /^@@ -(\d+)(?:,\d+)? \+(\d+)/.exec(l);
    let n = '';
    if (m) { a = +m[1]; b = +m[2]; }
    else if (l[0] === '-') n = a++;
    else if (l[0] === '+') n = b++;
    else { n = b++; a++; }
    w = Math.max(w, String(n).length);
    return `<span class="${m ? 'dl dh' : l[0] === '+' ? 'da' : l[0] === '-' ? 'dr' : 'dl'}"><span class="dn">${n}</span><span>${esc(l)}</span></span>`;
  });
  return `<div class="logbox">${opts ? lnOptsHtml() : ''}<pre class="log sdiff vdiff${logOpt.ln ? ' lnum' : ''}" data-textv style="--lnw:${w}ch">${out.join('')}</pre></div>`;
}
const commitHtml = c => !c ? '<span class="meta">none (follows the variant)</span>' : `<code>${esc(c.sha.slice(0, 12))}</code>${c.subject ? ` ${esc(c.subject)}` : ''}${c.date ? ` <span class="meta">${esc(c.date)}</span>` : ''}`;
const betweenHtml = b => !b || !b.commits.length ? '' : `<details class="oldbetween"><summary class="meta">${b.commits.length + b.more} commit${b.commits.length + b.more > 1 ? 's' : ''} ${b.back ? 'back (now an older one)' : 'between them'}</summary>
  <div class="mono" style="font-size:12px">${b.commits.map(c => `<div><code>${esc(c.sha)}</code> ${esc(c.subject)} <span class="meta">${esc(c.date)}</span></div>`).join('')}${b.more ? `<div class="meta">… and ${b.more} more</div>` : ''}</div></details>`;
const buildHtml = b => `build <b>${b.id}</b> <span class="meta">${b.finished ? `finished ${agoT(b.finished)}` : ''}${b.sha ? ` · <code>${esc(b.sha.slice(0, 12))}</code>` : ''}${b.subject ? ' ' + esc(b.subject) : ''}</span>`;
// Of each reason a run is outdated what changed (outdated_detail's items): its job script and files, run
// environment, sbatch options (as it ran, against as it would run now), its builds (built anew: their environments;
// another commit, other changes to the build), the study's pin, a point the study no longer has
export function outdatedItems(items) {
  const AS = {recorded: '', submitted: 'As it was submitted (the paths of its build\'s snapshot as <code>snapshots/b…</code>), against as it would be now:',
    none: 'Not known how: the run is from before shipyard kept its job script, and from before the study\'s history.'};
  const box = (ls, none = 'Only the paths differ (its directories, the root): they do not count.') => ls && ls.length ? udiffBox(ls, false) : `<p class="meta">${none}</p>`;
  const item = e => {
    let h = '';
    if (e.kind === 'script') {
      h = e.as === 'there' ? '<p class="meta">As written into its directory on the machine when it was submitted (the paths of its build\'s snapshot as <code>snapshots/b…</code>), against as it would run now:</p>'
        : e.as === 'version' ? `<p class="meta">The job script as the run had it was not kept (runs from before shipyard kept it): the study's files of ${versionRef(e.version, 'study')} it was made from, against now (the job script as written, not as filled in).</p>`
        : e.as === 'none' ? `<p class="meta">${AS.none}</p>` : '<p class="meta">As it ran (filled in), against as it would run now:</p>';
      h += (e.files || []).map(f => `<div class="vhfile"><code>${esc(f.name)}</code> <span class="meta">${f.status === 'added' ? 'new now' : f.status === 'removed' ? 'not there now' : f.status}</span>${box(f.diff, 'Only the paths differ.')}</div>`).join('')
        || (e.as === 'none' ? '' : '<p class="meta">No difference in its files (as kept).</p>');
    } else if (e.kind === 'env' || e.kind === 'sbatch') {
      h = `<p class="meta">${AS[e.as] || (e.kind === 'env' ? 'The lines of its run environment as it ran, against now:' : 'Its sbatch options as it ran, against now:')}</p>${box(e.diff)}`;
    } else if (e.kind === 'build') {
      h = e.builds.map(b => `<div class="vhfile">${esc(cT(b.then.code))}: ${buildHtml(b.then)} → ${b.now ? buildHtml(b.now) : '<span class="meta">none of it now</span>'}
        ${b.diff ? `<p class="meta">The environment of each (modules, compilers, MPI, …), as the build found it: − then, + now</p>${box(b.diff)}` : b.now ? '<p class="meta">Not known how their environments differ: one of them has no fingerprint.</p>' : ''}</div>`).join('');
    } else if (e.kind === 'pin') {
      h = `<div class="vhfile">${esc(cT(e.code))}: ${commitHtml(e.then)} → ${commitHtml(e.now)}${betweenHtml(e.between)}</div>`;
    } else if (e.kind === 'instance') {
      h = e.builds.map(b => `<div class="vhfile"><b>${esc(cT(b.code))}</b> <code>${esc(b.then || '')}</code> → <code>${esc(b.now)}</code>
        ${b.variant ? `<div>variant <code>${esc(b.variant[0] || '')}</code> → <code>${esc(b.variant[1])}</code></div>` : ''}
        ${b.commit ? `<div>commit ${commitHtml(b.commit[0])} → ${commitHtml(b.commit[1])}${betweenHtml(b.between)}</div>` : ''}
        ${b.recipe ? `<div class="meta" style="margin-top:4px">The study's changes to the build (patches, CMake and make settings, …): − then, + now</div>${box(b.recipe, 'The same.')}` : ''}</div>`).join('');
    } else if (e.kind === 'unknown') {
      h = '<p class="meta">Its fingerprint (of its job script, run environment and sbatch options) was not recorded when it was submitted: whether it would run the same now is not known. Run it again to have one that is.</p>';
    } else if (e.kind === 'short') {
      h = '<p class="meta">A value put in one run since: which of the points of a run it is, is not known. Give it the value it had (Runs: Give them a value…, or in its view).</p>';
    } else if (e.kind === 'gone') {
      h = '<p class="meta">Its point, machine or run group is not one of the study\'s now: it stays as it ran (Delete… removes it).</p>';
    }
    return `<div class="olditem"><div class="oldwhy">${esc(e.why)}</div>${h}</div>`;
  };
  return items.map(item).join('');
}
async function openStale(code, machine, variant) {  // (why a build is stale: each reason, what changed)
  const name = `${cT(code)}@${tT(machine)}${variant !== 'default' ? ':' + variant : ''}`;
  const dl = openDialog(`<div class="row"><h4 style="margin:0">${esc(name)}: why it is stale</h4><span style="margin-left:auto">${closeBtn('data-oldclose', 'Close', '', 'Close (Esc)')}</span></div><div class="oldbody"><p class="meta pulse">loading…</p></div>`, {id: 'old-dlg', cls: 'ask wide'});
  let d;
  try { d = await api('/api/stale?' + q({code, machine, variant})); } catch (e) { dl.querySelector('.oldbody').innerHTML = `<div class="err-inline">${esc(e.message)}</div>`; return; }
  const body = dl.querySelector('.oldbody');
  if (body) body.innerHTML = staleHtml(d);
}
function staleHtml(d) {
  const b = d.build;
  const head = `<p class="meta">${b ? `built: ${buildHtml(b)} · <a href="#/build/${b.id}" data-oldclose title="Its log, scripts and diagnostics in the Builds view">its log →</a>` : 'not built'}</p>`;
  if (!d.items.length) return head + `<p>Not stale (any more): ${esc(d.state)}.</p>`;
  const box = ls => ls && ls.length ? udiffBox(ls, false) : '<p class="meta">No difference in the lines (as kept).</p>';
  const bref = x => x ? `build <b>${x.id}</b>${x.finished ? ` <span class="meta">finished ${agoT(x.finished)}</span>` : ''}` : '<span class="meta">none</span>';
  const item = e => {
    let h = '';
    if (e.kind === 'code') {
      h = `<div class="vhfile">${commitHtml(e.then)} → ${commitHtml(e.now)}${e.dirty ? ' <span class="meta">(with the clone\'s uncommitted changes)</span>' : ''}${betweenHtml(e.between)}</div><p class="meta">The code's local clone is at another commit than the one built.</p>`;
    } else if (e.kind === 'scripts') {
      h = `<p class="meta">What the build runs, as build ${e.build || '…'} had it (−) against as it would be now (+): the configuration of machine, environment and code (Configuration).</p>`
        + (e.files.map(f => `<div class="vhfile"><code>${esc(f.name)}</code> <span class="meta">${f.status === 'not kept' ? 'not kept with that build' : f.status === 'new now' ? 'new now' : f.status === 'removed' ? 'not there now' : ''}</span>${f.diff.length ? box(f.diff) : ''}</div>`).join('')
          || '<p class="meta">Its scripts are the same (as kept): what changed is in its prepare step.</p>');
    } else if (e.kind === 'env') {
      h = `<p class="meta">The environment on the machine (modules, compilers, MPI, …), as the build found it (−) against the last check${e.at ? ` (${agoT(e.at)})` : ''} (+):</p>${box(e.diff)}`;
    } else if (e.kind === 'dep') {
      h = `<div class="vhfile">${esc(cT(e.code))}${e.variant !== 'default' ? ':' + esc(e.variant) : ''}: built against ${bref(e.then)} → now ${bref(e.now)}</div>`
        + ((e.reasons || []).length ? `<div class="meta">${esc(cT(e.code))} is stale itself: ${buildBadge('stale', e.code, e.machine, e.variant, e.reasons)} ${esc(e.reasons.map(reasonText).join(', '))}</div>` : '');
    } else if (/^renamed/.test(e.why)) {
      h = '<p class="meta">Built under its old name: its directories on the machine have that name. Update builds it under the new one.</p>';
    } else if (e.why === 'not installed') {
      h = '<p class="meta">Built since it was last installed: the install step has not run for this build.</p>';
    }
    return `<div class="olditem"><div class="oldwhy">${esc(reasonText(e.why))}</div>${h}</div>`;
  };
  return head + d.items.map(item).join('');
}
function openDeletedHist(kind, key, label, sel, against) {  // (a removed one's history; or a version a build or run was made from: sel, against now)
  openDialog(`<div class="row"><h4 style="margin:0">${esc(label)}</h4><span style="margin-left:auto">${closeBtn('data-hclose', 'Close', '', 'Close (Esc)')}</span></div>
    <p class="help" data-hhelp></p><div class="vhist"></div>`, {id: 'vhist-dlg', cls: 'ask wide'});
  if (sel) vhist = {kind, name: key, sel: +sel, against: against || 'prev', data: null, diff: null};  // (vhistLoad keeps them)
  vhistLoad(kind, key, '#vhist-dlg .vhist');
}
// a version a build or run was made from: vN (now vM), a link to it in its history
export const versionRef = (v, what) => !v ? '' : `<a${asBtn()} data-hopen="${v.kind}" data-hkey="${esc(v.key)}" data-hn="${v.n}" data-hlabel="${esc(`${{machines: 'Machine', codes: 'Code', studies: 'Study'}[v.kind]} ${v.title || v.shown}: version ${v.n}`)}" title="${(v.title || v.shown) !== v.shown ? `id ${esc(v.shown)}; ` : ''}${v.deleted ? 'Removed since: its history' : v.n === v.now ? 'As it is now: its history' : `Changed since: now version ${v.now}: its history, this version against now`}">${esc(what || v.title || v.shown)} v${v.n}${v.name ? ` “${esc(v.name)}”` : ''}</a>${v.deleted ? ' <span class="meta">(removed)</span>' : v.n !== v.now ? ` <span class="meta">(now v${v.now})</span>` : ''}`;
export function wireHistory() {
  const named = ev => ev.target.matches && ev.target.matches('[data-hname]') && vhist;
  document.addEventListener('input', ev => { if (named(ev)) vhist.typed = {n: vhist.sel, text: ev.target.value}; });
  document.addEventListener('focusout', ev => { if (named(ev)) vhistName(); });
  document.addEventListener('keydown', ev => {
    if (!named(ev)) return;
    if (ev.key === 'Enter') { ev.preventDefault(); vhistName(); }
    else if (ev.key === 'Escape' && vhist.typed) { ev.stopPropagation(); ev.preventDefault(); ev.target.value = (vhist.data.versions.find(x => x.n === vhist.sel) || {}).name || ''; vhist.typed = null; }
  });
  document.addEventListener('change', ev => {
    const t = ev.target;
    if (vhist && t.matches && t.matches('.vhist [data-hagainst-n]')) { vhist.against = t.value || 'prev'; vhistDiff(); }
  });
  document.addEventListener('click', ev => {
    const t = ev.target, hd = t.closest('[data-hdel]');
    if (hd) { ev.preventDefault(); return openDeletedHist(hd.dataset.hdel, hd.dataset.hkey, hd.dataset.hlabel); }
    const ho = t.closest('[data-hopen]');
    if (ho) { ev.preventDefault(); return openDeletedHist(ho.dataset.hopen, ho.dataset.hkey, ho.dataset.hlabel, ho.dataset.hn, 'now'); }
    const hg = t.closest('#vhist-dlg [data-hgoto]');
    if (hg && vhist) return vhistGoto();
    if (t.closest('#vhist-dlg [data-hclose]')) return $('#vhist-dlg').close();
    if (!vhist || !t.closest('.vhist')) return;
    const sh = t.closest('[data-hshow]');
    if (sh) { shows = {...shows, [sh.dataset.hshow]: !shows[sh.dataset.hshow]}; try { localStorage.setItem('shipyard.histshow', JSON.stringify(shows)); } catch { } return vhistRender(); }
    if (t.closest('[data-hmore]')) return vhistOlder();
    const go = t.closest('[data-hvgo]');
    if (go) { vhist.pick = null; vhist.sel = +go.dataset.hvgo; vhistRender(); return vhistDiff(); }
    if (t.closest('a[href]')) return;  // (an event's link: there)
    const er = t.closest('[data-he]');
    if (er) { vhist.pick = +er.dataset.he; return vhistRender(); }
    const row = t.closest('[data-hv]');
    if (row) { const was = vhist.pick; vhist.pick = null; vhist.sel = +row.dataset.hv; if (was) vhistRender(); return vhistDiff(); }
    const ag = t.closest('[data-hagainst]');
    if (ag) { vhist.against = ag.dataset.hagainst; return vhistDiff(); }
    const rs = t.closest('[data-hrestore]');
    if (rs && !rs.disabled) { pulse(rs, true); vhistRestore(+rs.dataset.hrestore).catch(e => toastError(e)).finally(() => pulse(rs, false)); }
  });
}
