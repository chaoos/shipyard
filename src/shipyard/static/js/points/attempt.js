// An attempt's view (../../docs/plan/40-data-points.md §5), in its data point's tab below the repeats: a run's view one level
// down. Its Run and job (the step it is: sy<ID>), the version of the study it ran with, its state and why, whether it
// counts and why not, its errors and history; its stdout, stderr and files, copied back or in its directory on the machine
// (runs/attview.py); Count, Don't count, Accept, Fetch, Cancel of it alone
import {app} from '../app.js';
import {askingHtml} from '../lib/load.js';
import {logLine, logTo, logView} from '../lib/log.js';
import {tT} from '../lib/names.js';
import {toast, toastError} from '../lib/toast.js';
import {api, apiKept, asBtn, badge, esc, fmtH, fmtSecs, fmtSize, fmtWhen, pathCopy, q, shPath, tagOf} from '../lib/util.js';
import {renderRun} from '../runs/view.js';
import {ptAccept} from './accept.js';
import {ptFetch} from './cmdbar.js';
import {slotName} from './facts.js';
import {showJob} from './jobs.js';
const AT_WHERE = {local: 'copied back', machine: 'on the machine', shared: 'shared directory'};
const AT_WHY = {local: 'its files copied back (here)', machine: 'its directory on the machine (all it wrote, also what was not copied back)',
  shared: 'its shared directory on the machine ({shared_dir}: shared with other attempts, never copied back)'};
const AT_UNDER_WAY = ['waiting', 'submitting', 'queued', 'running'];  // (an attempt's states under way: runs/repeats.py)
const attOf = id => { if (!app.ptAtts.has(id)) app.ptAtts.set(id, {pane: 'stdout', dir: '', files: {}}); return app.ptAtts.get(id); };
// (what its pane shows is in, or not yet: in the tag, so that a page drawn as loading… is drawn again once it is)
const paneIn = A => A.pane === 'files' ? !!(A.ls || A.lsErr) : (f => !!f && (f.text !== undefined || !!f.binary || !!f.err))(A.files[`${A.where}:${A.pane === 'file' ? A.open : A.pane}`]);
export const attTag = id => { const A = id && app.ptAtts.get(id); return A ? [tagOf(A.data), A.failed && String(A.failed.message), paneIn(A)] : null; };

// The attempt as it is now (each poll while it is shown; now: after an action), and its pane: stdout and stderr (their ends)
// the first time and when it changed since, Files when it is shown
export async function loadAttempt(id, now = false) {
  const A = attOf(id);
  try {
    const r = await apiKept(`/api/attempt/${id}`, {now});
    if (r.data) {
      const was = A.data;
      A.data = r.data; A.failed = null;
      if (!A.where || !r.data.wheres.includes(A.where)) A.where = r.data.where;
      if (was && (was.state !== r.data.state || was.finished !== r.data.finished || was.copying !== r.data.copying)) A.files = {};  // (it ran on, or was copied back: its files anew)
    }
  } catch (e) { A.failed = e; }
  if (A.data && A.where) await loadPane(id);
}
async function loadPane(id) {
  const A = attOf(id);
  if (A.pane === 'files') return loadLs(id);
  if (A.pane === 'history') return;
  const path = A.pane === 'file' ? A.open : A.pane;
  const f = path && A.files[`${A.where}:${path}`];
  if (path && !f) await loadFile(id, path);
  else if (f && f.busy) await f.going;  // (asked for already: drawn once it is there, not as loading till the next poll)
}
// a file's slice (o: what of it now; else as it was): its end (bytes of it), its start, or around a byte (at); what was
// shown stays meanwhile
function loadFile(id, path, o = {}) {
  const A = attOf(id), k = `${A.where}:${path}`, f = A.files[k] || (A.files[k] = {bytes: 20000, start: false, at: null});
  return f.going = readFile(id, path, A, f, o);
}
async function readFile(id, path, A, f, o) {
  Object.assign(f, o, {busy: true, err: null});
  try {
    const x = await api(`/api/attempt/${id}/file?${q({where: A.where, path, bytes: f.bytes, ...f.at != null ? {at: f.at} : f.start ? {from: 'start'} : {}})}`);
    Object.assign(f, {text: undefined, binary: false, kind: '', from_line: null, at_line: null, marks: null, lost: false}, x);
  } catch (e) { f.err = e.message; }
  f.busy = false;
}
// an error's line (its file, at: its byte, its text): its file opened around it, the line marked and in sight (changed
// since: the line found again by its text, in what was loaded)
async function openAt(id, file, at, text) {
  const A = attOf(id);
  if (A.where === 'shared') { A.where = A.data.where; A.ls = null; A.dir = ''; }  // (an error's file: its own, not the shared directory's)
  if (['stdout', 'stderr'].includes(file)) A.pane = file; else { A.open = file; A.pane = 'file'; }
  renderRun();
  await loadFile(id, file, {at, bytes: 60000, start: false, hit: null, hitThere: false});
  const f = A.files[`${A.where}:${file}`];
  if (f.text !== undefined && f.from_line != null && f.at_line != null) {
    const ls = f.text.split('\n'), want = (text || '').trim();
    let i = f.at_line - f.from_line;
    if (want && !(ls[i] || '').includes(want)) { const j = ls.findIndex(l => l.includes(want)); if (j >= 0) i = j; }
    f.hit = f.from_line + i;
  }
  renderRun();
}
// (after the page is drawn) the line gone to: marked, in sight once
export function attAfter(v) {
  for (const pre of v.querySelectorAll('.attview pre[data-keep^="att:"]')) {
    const [, id, ...rest] = pre.dataset.keep.split(':'), A = app.ptAtts.get(+id), f = A && A.files[`${A.where}:${rest.join(':')}`];
    if (!f || f.hit == null) continue;
    const el = logLine(pre, f.hit);
    if (!el) continue;
    for (const e of pre.querySelectorAll('.ll.hit')) if (e !== el) e.classList.remove('hit');
    el.classList.add('hit');
    if (f.hitThere) continue;
    f.hitThere = true;
    pre.scrollIntoView({block: 'nearest'});
    logTo(pre, {at: f.hit, off: 60});
  }
}
async function loadLs(id, again = false) {
  const A = attOf(id);
  if (A.ls && !again && A.ls.where === A.where && A.ls.dir === A.dir) return;
  A.lsBusy = true;
  try { A.ls = await api(`/api/attempt/${id}/ls?${q({where: A.where, dir: A.dir})}`); A.lsErr = null; }
  catch (e) { A.lsErr = e.message; }
  A.lsBusy = false;
}

// The view (warmup: its study's, its repeat named as the tab's table names it): its head (state, counts, its commands), what it is (Run, job, version, times, directory), its errors, then the
// panes stdout, stderr, Files (a file opened from there: a pane of its own), History
export function attemptHtml(id, warmup) {
  const A = attOf(id), a = A.data;
  if (!a) return A.failed ? `<div class="banner err">${esc(A.failed.message)}</div>` : '<p class="meta pulse">loading the attempt…</p>';
  const rep = `${slotName(a, warmup)}${a.warm ? ' (a warm-up)' : ''}`;
  const counts = a.counts ? '<span class="badge s-collected" title="this attempt counts: its repeat\'s result is its">counts</span>'
    : a.state === 'completed' ? `<span class="meta" title="${esc([...a.why, a.aside, a.dont_count ? 'you said not to count it' : ''].filter(Boolean).join('\n'))}">does not count${a.dont_count ? ' (Don\'t count)' : a.aside ? `: ${esc(a.aside)}` : a.current === 'outdated' ? ': outdated' : ''}</span>` : '';
  const head = `<div class="row atthead"><b id="att-head" tabindex="-1">Attempt #${a.id}</b><span class="meta">${esc(rep)} of ${esc(a.slug)} on ${esc(tT(a.target))}</span>${badge(a.state)}${missBadge(a)}${counts}
    <span style="margin-left:auto" class="row">${attActs(a)}</span></div>`;
  const job = a.job ? `<a href="#" data-attjob="${a.job.id}" title="The job in the tab Jobs: its Run, state, times, history, script and output, its other attempts">job ${a.job.job ? `<span class="mono">${esc(a.job.job)}</span>` : '(not submitted)'}</a>${a.job.state ? ` ${esc(a.job.state)}` : ''}, step <span class="mono">${esc(a.step)}</span>` : 'no job';
  const run = a.collect ? `<a href="#" data-attrun="${a.collect.id}" title="The Run in the tab Jobs: its jobs">Run #${a.collect.id}</a>${a.collect.note ? ` “${esc(a.collect.note)}”` : ''} of ${esc(fmtWhen(a.collect.created))}` : '';
  const facts = [run, job,
    a.settings ? `the study's version ${a.settings}` : '', a.replaces ? `a rerun of #${a.replaces}` : '',
    a.started ? `started ${esc(fmtWhen(a.started))}` : '', a.finished ? `ended ${esc(fmtWhen(a.finished))}` : '', a.elapsed ? `took ${fmtSecs(a.elapsed)}` : '',
    a.node_hours ? `${fmtH(a.node_hours)} node-hours` : ''].filter(Boolean);
  const e = a.errors || {}, why = [a.exit, e.error, e.reason && e.reason !== e.error ? e.reason : '', ...(a.current === 'outdated' ? a.why : [])].filter(Boolean);
  const errs = why.length || (e.problems || []).length ? `<div class="atterrs">${why.map(x => `<div>${esc(x)}</div>`).join('')}${(e.problems || []).map(x => `<div class="meta">${esc(typeof x === 'string' ? x : JSON.stringify(x))}</div>`).join('')}</div>` : '';
  const found = (e.found && e.found.errors) || [], more = Math.max(0, found.length - 8) + ((e.found && e.found.more) || 0), foundHtml = found.length ? `<div class="atterrs">${found.slice(0, 8).map(x => `<div>${esc(x.text.split('\n')[0])}
    <a${asBtn()} class="meta" data-attopen="${esc(x.file)}"${x.at != null ? ` data-attat="${x.at}" data-atttext="${esc(x.text.split('\n')[0])}"` : ''} title="open it${x.line ? ' at this line' : ''}">${esc(shPath(x.file))}${x.line ? `:${x.line}` : ''}</a>${x.n > 1 ? ` <span class="meta">(${x.n} times${x.files > 1 ? `, in ${x.files} files` : ''})</span>` : ''}</div>`).join('')}${more ? `<div class="meta">and ${more} more (shipyard study errors)</div>` : ''}</div>` : '';
  const missing = a.missing.length ? `<p class="meta">Files missing: ${a.missing.map(m => `<code>${esc(m.what)}</code> (${esc(m.why)})`).join(', ')} (Fetch copies them back)</p>` : '';
  const left = (a.left || []).length ? `<p class="meta" title="They are large, and what is looked at is a repeat's. To have them here: collect = [${esc(a.left.map(p => JSON.stringify(p)).join(', '))}] in study.toml (Settings, TOML), then Fetch">Its profiler's reports (${a.left.map(p => `<code>${esc(p)}</code>`).join(', ')}) stay on the machine: a warm-up's are not copied back</p>` : '';
  return `<div class="attview" data-att="${a.id}">${head}<p class="meta attfacts">${facts.join(' · ')}</p>${a.dir ? `<p class="meta">${pathCopy(a.dir, 'its directory on the machine')}</p>` : ''}${errs}${foundHtml}${missing}${left}${panesHtml(id)}</div>`;
}
// 'N files missing' (of one completed): a click, Fetch's dialog of it
const missBadge = a => !a.missing.length ? '' : `<button type="button" class="badge s-stale missb" data-attact="fetch" title="${esc(`What the study copies back, and this attempt has not here:\n${a.missing.map(m => `${m.what}: ${m.why}`).join('\n')}\n(a click: whether it is on the machine, and Fetch)`)}">${a.missing.length} file${a.missing.length > 1 ? 's' : ''} missing</button>`;
// its commands: those that do something to it
function attActs(a) {
  const b = (act, label, title, on) => on ? `<button class="small" data-attact="${act}" title="${esc(title)}">${label}</button>` : '';
  return [b('count', 'Count', 'Count this attempt: its repeat\'s result (also of a Run not to count)', a.state === 'completed' && !a.counts && a.current !== 'outdated'),
    b('dont_count', "Don't count", 'Not to count this attempt: its repeat is to do again (or another attempt of it counts)', a.counts),
    b('accept', 'Accept…', 'What changed since it ran, to accept it: it counts as current', a.current === 'outdated'),
    b('fetch', 'Fetch…', 'Copy its files back again from the machine (what it misses looked at there first)', a.missing.length > 0),
    b('cancel', 'Cancel', 'Cancel it: waiting or queued, skipped; running, its step cancelled', AT_UNDER_WAY.includes(a.state))].join('');
}
function panesHtml(id) {
  const A = attOf(id), a = A.data, tab = (k, label, title) => `<button type="button" role="tab" class="${A.pane === k ? 'on' : ''}" aria-selected="${A.pane === k}" data-attpane="${k}" title="${esc(title)}">${label}</button>`;
  const where = a.wheres.length > 1 ? a.wheres.map(w => `<button class="small${w === A.where ? ' on' : ''}" data-attwhere="${w}" title="${esc(AT_WHY[w])}">${AT_WHERE[w]}</button>`).join('')
    : A.where ? `<span class="meta" title="${esc(AT_WHY[A.where])}">${AT_WHERE[A.where]}</span>` : '';
  const strip = `<div class="row attpanes"><div class="tabs" role="tablist" aria-label="The attempt's output">${tab('stdout', 'stdout', 'its standard output')}${tab('stderr', 'stderr', 'its standard error')}${A.open ? tab('file', esc(shPath(A.open)), 'the file opened from Files') : ''}${tab('files', 'Files', 'its files: copied back, in its directory on the machine, or its shared directory')}${tab('history', `History (${a.history.length})`, 'what happened to it')}</div>
    <span style="margin-left:auto" class="row">${where}<button class="small" data-attref title="Read it anew" aria-label="Read it anew">⟳</button></span></div>`;
  if (A.pane === 'history') return strip + attHistHtml(a.history);
  if (!A.where) return strip + '<p class="meta">No files yet: it has no directory on the machine, and nothing was copied back.</p>';
  if (A.pane === 'files') return strip + lsHtml(id);
  const path = A.pane === 'file' ? A.open : A.pane;
  return strip + attFileHtml(id, A.files[`${A.where}:${path}`], path);
}
export const attHistHtml = hs => hs.length ? `<table class="atthist">${hs.map(h => `<tr><td class="meta nobr">${esc(fmtWhen(h.at))}</td><td class="mono">${esc(h.what)}</td><td>${esc(h.text || '')}</td></tr>`).join('')}</table>` : '<p class="meta">Nothing yet.</p>';
// a file's pane: its end (a long one: the start, the end, more: 4 times as much), or around an error's line
function attFileHtml(id, f, path) {
  if (!f || f.busy && f.text === undefined && !f.binary) return f && f.wait ? askingHtml(f.wait.on, f.wait.since) : '<p class="meta pulse">loading…</p>';
  if (f.err && f.text === undefined) return `<div class="banner err">${esc(f.err)}</div>`;
  const shown = f.text === undefined ? 0 : new Blob([f.text]).size, around = f.at != null && f.from_line != null && f.cut;
  const btn = (attr, label, title) => `<button class="small" ${attr} title="${esc(title)}"${f.busy ? ' disabled' : ''}>${label}</button>`;
  const head = `${f.err ? `<div class="banner err">${esc(f.err)}</div>` : ''}<div class="row meta attfile" style="margin-bottom:4px"><code>${esc(shPath(path))}</code> · ${fmtSize(f.size || 0)}${f.mtime ? ` · modified ${esc(fmtWhen(f.mtime))}` : ''}
    ${around ? ` · <span class="brat">around line ${(f.hit ?? f.at_line) + 1} shown</span> (${fmtSize(shown)})` : f.cut ? ` · ${f.start ? 'its start' : 'its end'} shown (${fmtSize(Math.min(shown, f.size))})` : ''}
    ${around ? btn('data-attfrom="start"', 'the start', 'Its start') + btn('data-attfrom="end"', 'the end', 'Its end') : f.cut ? btn(`data-attfrom="${f.start ? 'end' : 'start'}"`, f.start ? 'the end' : 'the start', f.start ? 'Its end' : 'Its start') : ''}${f.cut && (f.bytes || 0) < 4000000 ? btn('data-attmore', 'more', '4 times as much') : ''}${f.busy ? ' <span class="pulse">…</span>' : ''}</div>`;
  if (f.binary) return head + `<p class="meta">Not text${f.kind ? `: ${esc(f.kind)}` : ''}.</p>`;
  return head + (f.text ? logView(f.text, `data-keep="att:${id}:${esc(path)}"`, f.from_line || 0, f.marks && {...f.marks, t0: f.t0}, f.lost) : '<p class="meta">(empty)</p>');
}
function lsHtml(id) {
  const A = attOf(id), d = A.ls;
  if (!d || d.where !== A.where) return A.lsErr ? `<div class="banner err">${esc(A.lsErr)}</div>` : '<p class="meta pulse">listing…</p>';
  const parts = d.dir ? d.dir.split('/') : [], top = d.root.split('/').filter(Boolean).pop() || d.root, at = p => (d.dir ? d.dir + '/' : '') + p;
  const path = [`<a${asBtn()} data-attdir="" title="${esc(shPath(d.root))}">${esc(shPath(top))}</a>`, ...parts.map((p, i) => `<a${asBtn()} data-attdir="${esc(parts.slice(0, i + 1).join('/'))}">${esc(shPath(p))}</a>`)].join(' / ') + ' /';
  const rows = d.entries.map(e => e.dir ? `<tr tabindex="0" data-attdir="${esc(at(e.name))}"><td class="mono">▸ ${esc(shPath(e.name))}/</td><td class="num meta">${e.n == null ? '' : `${e.n} entr${e.n === 1 ? 'y' : 'ies'}`}</td><td class="meta">${esc(fmtWhen(e.mtime))}</td></tr>`
    : `<tr tabindex="0" data-attopen="${esc(at(e.name))}" title="open it"><td class="mono">${esc(shPath(e.name))}</td><td class="num meta">${e.size == null ? '' : fmtSize(e.size)}</td><td class="meta">${esc(fmtWhen(e.mtime))}</td></tr>`).join('');
  const del = d.where === 'shared' && d.shared_del ? `<button class="small danger" data-attshdel style="margin-left:auto" title="${esc(`Delete ${d.dir ? 'this directory' : 'its shared directory'} on the machine, with all in it: attempts that read it (a tune cache …) then start without`)}">Delete…</button>` : '';
  return `<div class="brpanel"><div class="brbar"><span class="brpath">${path}</span>${A.lsBusy ? ' <span class="meta pulse">…</span>' : ''}${del}</div>${A.lsErr ? `<div class="banner err">${esc(A.lsErr)}</div>` : ''}
    <div class="brlist"><table>${rows ? `<tr><th>name</th><th class="num">size</th><th>modified</th></tr>${rows}` : '<tr><td class="meta">(empty)</td></tr>'}</table>${d.cut ? '<p class="meta">the first entries only: there are more</p>' : ''}</div></div>`;
}

// a click in an attempt's view (true: it was one): a pane, where, a directory, a file, ⟳, a command
export async function attClick(ev, reload) {
  const t = ev.target, v = t.closest('.attview[data-att]');
  if (!v) return false;
  const id = +v.dataset.att, A = attOf(id), go = async () => { renderRun(); await loadPane(id); renderRun(); };
  const p = t.closest('[data-attpane]'), w = t.closest('[data-attwhere]'), d = t.closest('[data-attdir]'), o = t.closest('[data-attopen]'), act = t.closest('[data-attact]');
  const jl = t.closest('[data-attjob], [data-attrun]');
  if (jl) {  // (its job, its Run: in the tab Jobs)
    ev.preventDefault();
    await showJob({collect: A.data && A.data.collect ? A.data.collect.id : null, job: jl.dataset.attjob ? +jl.dataset.attjob : null, att: id});
    return true;
  }
  if (p) { A.pane = p.dataset.attpane; if (A.where === 'shared' && ['stdout', 'stderr'].includes(A.pane)) { A.where = A.data.where; A.ls = null; A.dir = ''; } await go(); return true; }
  // (the shared directory: its Files; its own files, stdout, stderr: not looked for there)
  if (w) { A.where = w.dataset.attwhere; A.dir = ''; A.ls = null; if (A.where === 'shared' && A.pane !== 'history') { A.pane = 'files'; A.open = null; } await go(); return true; }
  if (d) { A.dir = d.dataset.attdir; await go(); return true; }
  if (o && o.dataset.attat) { await openAt(id, o.dataset.attopen, +o.dataset.attat, o.dataset.atttext); return true; }
  if (o) { A.open = o.dataset.attopen; A.pane = 'file'; delete A.files[`${A.where}:${A.open}`]; await go(); return true; }
  const fr = t.closest('[data-attfrom]'), more = t.closest('[data-attmore]');
  if ((fr || more) && ['stdout', 'stderr', 'file'].includes(A.pane)) {  // (its start, its end, more of what is shown)
    const path = A.pane === 'file' ? A.open : A.pane, f = A.files[`${A.where}:${path}`] || {bytes: 20000};
    renderRun();
    await loadFile(id, path, fr ? {start: fr.dataset.attfrom === 'start', at: null, hit: null, bytes: 20000} : {bytes: Math.min(4000000, (f.bytes || 20000) * 4)});
    renderRun();
    return true;
  }
  if (t.closest('[data-attshdel]')) { await sharedDelete(id); return true; }
  if (t.closest('[data-attref]')) { A.files = {}; if (A.pane === 'files') await loadLs(id, true); await loadAttempt(id, true); renderRun(); return true; }
  if (act) { await attAct(id, act, reload); return true; }
  return false;
}
// Delete… of its shared directory, or of the directory of it shown (asked first): the study's shared directories' Delete
// (form/jobs.js: not while attempts are under way on the machine); then the directory above
async function sharedDelete(id) {
  const A = attOf(id), d = A.ls, sd = d && d.shared_del;
  if (!sd) return;
  const path = sd.rel + (d.dir ? '/' + d.dir : ''), full = d.root + (d.dir ? '/' + d.dir : '');
  if (!confirm(`Delete on ${tT(sd.machine)}, with all in it:\n${shPath(full)}\n\nAttempts that read it (a tune cache …) then start without.`)) return;
  A.lsBusy = true; renderRun();
  try {
    await api(`/api/study/${encodeURIComponent(A.data.study)}/shared`, {delete: {machine: sd.machine, paths: [path]}});
    toast(`Deleted ${shPath(path)} on ${tT(sd.machine)}`);
    A.dir = d.dir.split('/').slice(0, -1).join('/'); A.ls = null; A.files = {};
  } catch (e) { toastError(e, 'Delete: '); }
  A.lsBusy = false;
  await loadLs(id, true); renderRun();
}
const looking = new Set();  // (attempts whose Fetch… or Accept… is asked: once at a time)
async function attAct(id, btn, reload) {
  const A = attOf(id), act = btn.dataset.attact;
  if (act === 'fetch' || act === 'accept') {  // (what it misses, what changed: looked at first; not disabled meanwhile: the focus back on it once its dialog closes)
    if (looking.has(id)) return;
    looking.add(id);
    try { await (act === 'fetch' ? ptFetch : ptAccept)(A.data.study, {attempts: [id]}); } catch (e) { toastError(e); } finally { looking.delete(id); }
    return reload();
  }
  btn.disabled = true;
  try {
    const r = await api(`/api/study/${encodeURIComponent(A.data.study)}/attempts`, {act, sel: {attempts: [id]}});
    toast(r.done ? `${btn.textContent}: #${id}` : `${btn.textContent}: nothing to do of #${id}`);
  } catch (e) { toastError(e); }
  btn.disabled = false;
  await reload();
}
