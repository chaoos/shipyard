import {app} from './app.js';
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
// The items of a banner (problems, warnings): one as it is, several a bulleted list; max: the first so many, then how many more
const itemsHtml = (items, fmt = esc, max = Infinity) => {
  const xs = items.slice(0, max), more = items.length - xs.length;
  return xs.length === 1 && !more ? fmt(xs[0]) : `<ul class="blist">${xs.map(x => `<li>${fmt(x)}</li>`).join('')}${more ? `<li class="more">… and ${more} more</li>` : ''}</ul>`;
};
const cls = s => 's-' + String(s).replace(/ /g, '-');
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
const mdPlain = t => String(t || '').replace(/```[^\n]*\n?/g, '').replace(/^[ \t]*\|?[ \t]*:?-{2,}[-|: \t]*\n?/gm, '').replace(/^#{1,6}\s+/gm, '').replace(/^\s*[-*+]\s+/gm, '· ')
  .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1').replace(/\*\*([^*]+)\*\*/g, '$1').replace(/(^|[^*\w])\*([^*\s][^*]*)\*/g, '$1$2').replace(/`([^`]+)`/g, '$1')
  .replace(/^[ \t]*\|(.*)\|[ \t]*$/gm, (m, x) => x.split('|').map(c => c.trim()).join(' · ')).replace(/\n{3,}/g, '\n\n').trim();
const mdLine = t => mdPlain(t).split('\n').find(x => x.trim()) || '';
const mdBlock = t => String(t || '').trim() ? `<div class="md">${mdHtml(t)}</div>` : '';
// what a job did (kind): an update (what is needed), one stage, or a test run
const KIND = {build: 'update', compile: 'build', configure: 'configure', install: 'install', clean: 'clean', test: 'test run'};
const kindOf = b => KIND[(b && b.kind) || 'build'] + (b && b.target ? ` of ${esc(b.target)}` : '');  // (HTML: a test may be a regex)
const badge = s => `<span class="badge ${cls(s)}">${esc(s)}</span>`;
// a warm-up repeat (the study's warmup = N: its first N repeats): runs before the others, e.g. to fill a tune cache;
// left out of summary.csv and the plots (in results.csv)
const WARM_TIP = 'a warm-up repeat: runs before the other repeats of its point (e.g. to fill a tune cache); left out of summary.csv and the plots, in results.csv';
const isWarm = x => !!(x && x.warm);  // (each run says whether it is one)
const manyReps = d => !!d && (d.repeats > 1 || [...(d.runs || []), ...(d.gone || [])].some(r => r.rep > 1));  // (a rep column, a run's rep)
const hasWarm = d => !!d && !!(d.warmup || [...(d.runs || []), ...(d.gone || [])].some(r => r.warm));  // (a study with warm-up runs)
// which repeats Plot, Results and Post-process use (a study with warm-up repeats): the others (default), the warm-up
// ones, or both. The study's show_repeats (saved with the plots: Plot → Save); summary.csv and results.csv stay as they are
const REPS_OF = {repeats: {warm: false, rep: true}, warmup: {warm: true, rep: false}, both: {warm: true, rep: true}};
const savedReps = () => (app.runData && app.runData.name === app.runSel && app.runData.show_repeats) || 'repeats';
const repsNow = () => app.runReps || REPS_OF[savedReps()] || REPS_OF.repeats;
const repsOk = (x, warmup) => !warmup ? true : isWarm(x) ? repsNow().warm : repsNow().rep;
const repsArg = () => repsNow().warm ? (repsNow().rep ? 'both' : 'warmup') : 'repeats';
const repsDirty = () => repsArg() !== savedReps();
const repsText = () => repsNow().warm ? (repsNow().rep ? 'warm-up and repeat runs' : 'only the warm-up runs') : 'without the warm-up runs';
function repsHtml(warmup) {  // (the two boxes; none without warm-up repeats)
  if (!warmup) return '';
  const box = (k, l, t) => `<label title="${esc(t)}"><input type="checkbox" data-reps="${k}" ${repsNow()[k] ? 'checked' : ''}> ${l}</label>`;
  return `<span class="row meta" style="gap:10px" title="the runs Plot, Results and Post-process use (the same for the three; summary.csv and results.csv stay as they are)">${box('warm', 'warm-up runs', 'the warm-up runs (of each batch of runs of a point: the first ones)')}${box('rep', 'repeat runs', 'the repeats after the warm-up')}${repsDirty() ? `<span class="meta" title="saved with the plots (show_repeats in study.toml)">${app.runTab === 'plot' ? 'not saved yet' : 'not saved yet: Save in Plot'}</span>` : ''}</span>`;
}
const warmBadge = x => isWarm(x) ? ` <span class="badge warm" title="${esc(WARM_TIP)}">warm-up</span>` : '';
// The real runs not as they would run now (outdated: the study, its build or its job script changed since; a point the
// study no longer has): kept, but Results, Post-process and Plot leave them out unless ticked (runOld, not saved)
const oldWhy = r => !r || !r.run ? [] : r.gone ? [r.gone] : [...(r.run.outdated || []), ...(r.run.points && (r.run.subs_gone || []).includes(r.slug) ? ['no longer one of the study\'s points'] : [])];
// the outdated badge of a run: click, what changed (openOutdated; before the run's own click: its output)
document.addEventListener('click', ev => {
  const b = ev.target.closest('[data-outdated]');
  if (b) { ev.stopPropagation(); ev.preventDefault(); openOutdated(b.dataset.outdated); return; }
  const sb = ev.target.closest('[data-stale]');
  if (sb) { ev.stopPropagation(); ev.preventDefault(); openStale(...JSON.parse(sb.dataset.stale)); return; }
  if (ev.target.closest('#old-dlg [data-oldclose]')) $('#old-dlg').close();
}, true);
// the outdated badge of a run: click, what changed (openOutdated)
// a build's state; stale: click, why (what changed: openStale)
const buildBadge = (state, code, machine, variant, reasons) => state === 'stale' && code && machine
  ? `<span class="badge ${cls('stale')} staleb" data-stale="${esc(JSON.stringify([code, machine, variant || 'default']))}" title="${esc('Stale: ' + ((reasons || []).join(', ') || 'changed since it was built'))} (click: what changed)">stale</span>` : badge(state);
const oldBadge = (id, why) => `<span class="badge s-stale oldb" data-outdated="${id}" title="${esc('Not as it would run now: ' + why.join('; '))} (click: what changed)">outdated</span>`;
const oldHtml = n => n ? `<label class="meta" title="the runs not as they would run now (the study, their build or their job script changed since; a point the study no longer has): left out of results.csv and, unless ticked, of Results, Post-process and Plot"><input type="checkbox" data-runold ${app.runOld ? 'checked' : ''}> ${n} outdated run${n > 1 ? 's' : ''}</label>` : '';
const ACTIVE = ['queued', 'starting', 'running'];
// the options of the log view (kept in the browser): autoscroll, timestamps, line numbers; by default timestamps only
let autoScroll = false, logOpt = {ts: true, ln: false};
try { autoScroll = localStorage.getItem('shipyard.autoscroll') === '1'; } catch { }
try { logOpt = {...logOpt, ...JSON.parse(localStorage.getItem('shipyard.logopts') || '{}')}; } catch { }
const logPreCls = () => `log${logOpt.ts ? '' : ' nots'}${logOpt.ln ? ' lnum' : ''}`;
// the log in blocks of LOGCHUNK lines (html: lines of fmtLog, each ending with a newline), numbered on from `from`
const LOGCHUNK = 250;
const chunk = (lines, from) => `<span class="lc" data-from="${from}" data-n="${lines.length}" style="--n:${lines.length}"><span class="lci" style="counter-reset:ln ${from}">${lines.join('\n')}</span></span>`;
function logChunks(html, from = 0) {
  const lines = html.split('\n'); if (lines.length > 1 && lines[lines.length - 1] === '') lines.pop();
  let out = '';
  for (let i = 0; i < lines.length; i += LOGCHUNK) out += chunk(lines.slice(i, i + LOGCHUNK), from + i);
  return out;
}
function logAppend(pre, html) {  // (new lines: the last block filled up, then new ones)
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
const lnWidth = pre => {
  const last = pre && pre.lastElementChild;
  if (last && last.classList.contains('lc')) pre.style.setProperty('--lnw', String(+last.dataset.from + +last.dataset.n).length + 'ch');
};
// the boxes of a log view (the same three in every one: a choice holds for all of them); ts: whether its lines have timestamps
const logOptsHtml = (ts = true) => `<div class="logopts">
  <label title="the number of each line; not copied with the text"><input type="checkbox" data-logopt="ln" ${logOpt.ln ? 'checked' : ''}>line numbers</label>
  <label title="${ts ? 'when each line was written; not copied with the text' : 'this log has no timestamps'}"${ts ? '' : ' class="dis"'}><input type="checkbox" data-logopt="ts" ${logOpt.ts ? 'checked' : ''} ${ts ? '' : 'disabled'}>timestamps</label>
  <label title="keep the newest lines in view; off: scroll freely"><input type="checkbox" data-logopt="as" ${autoScroll ? 'checked' : ''}>autoscroll</label></div>`;
// the line numbers box alone, of a file view (no timestamps, nothing to follow): the same choice as the logs'
const lnOptsHtml = () => `<div class="logopts"><label title="the number of each line; not copied with the text"><input type="checkbox" data-logopt="ln" ${logOpt.ln ? 'checked' : ''}>line numbers</label></div>`;
// a script view (the build's env.sh, configure.sh …): highlighted, with the line numbers box of the logs (the same choice)
const scriptView = (text, lang = 'sh') => `<div class="logbox">${lnOptsHtml()}<pre data-lang="${lang}" data-scriptv class="${logOpt.ln ? '' : 'noln'}">${esc(text)}</pre></div>`;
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
function textView(html, attrs = '', cls = '') {
  const ls = htmlLines(html);
  return `<div class="logbox">${lnOptsHtml()}<pre class="log${logOpt.ln ? ' lnum' : ''}${cls ? ' ' + cls : ''}" data-textv style="--lnw:${String(ls.length).length}ch" ${attrs}>${logChunks(ls.map(l => `<span class="ll">${l}</span>`).join('\n'))}</pre></div>`;
}
// a log view: the text of a log (its colours, its timestamps) in blocks, with the boxes; from: the number of lines before it
// (a tail); attrs: of its pre (an id, data-keep …, a max-height)
function logView(text, attrs = '', from = 0) {
  const keep = app.ansiState; app.ansiState = {};  // (its colours: its own)
  const html = fmtLog(text.replace(/\n$/, '')); app.ansiState = keep;
  const n = from + text.replace(/\n$/, '').split('\n').length;
  return `<div class="logbox">${logOptsHtml(html.includes('class="ts"'))}<pre class="${logPreCls()}" data-logv style="--lnw:${String(n).length}ch" ${attrs}>${logChunks(html, from)}</pre></div>`;
}
// a file shipyard_capture wrote (caps: its calls, of the run's shipyard.capture): with -b each line marked out| or
// err| (err: red; out+| err+|: the rest of a line the other stream broke), with -t each with its time (s since the run
// started: the timestamps box); -o or -e alone, or no perl on the node: as plain as a redirect writes it
const CAP_MODE = {o: 'stdout', e: 'stderr', b: 'stdout and stderr'};
function captureHead(caps) {
  const c = caps[caps.length - 1], plain = !c.perl || (c.mode !== 'b' && !c.timestamp);
  const flags = c => ['-' + c.mode, c.append && '-a', c.timestamp && '-t', c.unbuffered && '-u'].filter(Boolean).join(' ');
  const call = c => `${c.exit == null ? '<span class="pulse">under way</span>' : c.exit === 0 ? 'exit 0' : `<span class="cellerr">exit ${esc(String(c.exit))}</span>`}${c.start != null ? ` · from ${c.start.toFixed(1)} s${c.end != null ? ` to ${c.end.toFixed(1)} s (${(d => d < 90 ? d.toFixed(d < 10 ? 2 : 1) + ' s' : fmtSecs(d))(c.end - c.start)})` : ''}` : ''}`;
  const how = !c.perl ? ' · <span class="warn" title="perl (with IO::Select and Time::HiRes) was not there on the node: a plain redirect wrote it">no perl: plain, no marks, no times</span>'
    : c.mode === 'b' ? ` · each line: ${c.timestamp ? 'its time, ' : ''}<code>out|</code> or <code>err|</code>` : c.timestamp ? ' · each line: its time' : '';
  return `<div class="meta capmeta" title="written by shipyard_capture (the run's shipyard.capture)"><b>shipyard_capture</b> ${esc(flags(c))}: ${CAP_MODE[c.mode] || ''}${how}
    · ${caps.length > 1 ? `${caps.length} calls (the last: ${call(c)})` : call(c)}</div>`;
}
function captureView(text, caps, attrs = '') {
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
const capsOf = (L, path) => ((L && L.captures) || []).filter(c => c.file === path);
const logFollow = root => { if (autoScroll) (root || document).querySelectorAll('pre[data-logv]').forEach(p => { p.scrollTop = p.scrollHeight; }); };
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
let hashOpen = false, state = null, logOffset = 0, logBusy = false;
// The log of the shown build, split at shipyard's markers into its phases: prep (checkout, clean, environment),
// configure ([shipyard] configure (…)) and build ([shipyard] build). logPane: the part chosen (null: the current one).
const PANES = [['prep', 'Preparation'], ['configure', 'Configure'], ['build', 'Build'], ['install', 'Install'], ['test', 'Test']];
const emptyLog = () => ({prep: '', configure: '', build: '', install: '', test: ''});
let logHtml = emptyLog(), logPhase = 'prep', logPending = '', logNote = '', shownPane = null;
// While a log is loading (the first read, from the machine for a running build, and a long log in chunks),
// the log area says so, and the parts show once it caught up: logLoading = {size} or null.
let logLoading = {size: null};
// Each part of the log has versions of its own: a part the shown job did not run (Build alone: no configure)
// shows the last job before it that ran it, and older versions can be chosen (partVer). otherLogs: those parts,
// loaded from the server ({html, offset, size, busy, ansi}, by "id:part").
let partVer = {}, otherLogs = {};
function partSource(p) {
  const d = app.cellData || {builds: []}, b = d.builds.find(x => x.id === app.shownBuild);
  if (!b) return null;
  if (partVer[p] && partVer[p] !== app.shownBuild && d.builds.some(x => x.id === partVer[p])) return partVer[p];
  if (p === 'prep' || logHtml[p].trim() || (b.sections && b.sections.includes(p))) return b.id;
  const before = d.builds.find(x => x.id < b.id && x.sections && x.sections.includes(p));
  return before ? before.id : null;
}
// A part is outdated when a job after it (up to the shown one) ran an earlier stage, or cleaned: e.g. the build
// part after a Configure, which it did not run on. (The shown job: also the parts it ran so far.)
const STAGE_ORDER = {configure: 1, build: 2, install: 3, test: 4};
const partsOf = j => [...new Set([...(j.sections || []), ...(j.id === app.shownBuild ? Object.keys(logHtml).filter(k => logHtml[k].trim()) : [])])];
// what a later job changed, said once: "configure 34 (configured again)", "update 40 (configured and built again)"
function oldText(o) {
  const what = o.why === 'cleaned' ? 'removed the build directory'
    : o.why.split(', ').map(q => ({configure: 'configured', build: 'built', install: 'installed'}[q])).join(' and ') + ' again';
  return `${kindOf(o.job)} ${o.job.id} ${what} after it`;
}
function outdated(p, src, upto = app.shownBuild) {
  if (!STAGE_ORDER[p] || src === null || !app.cellData) return null;
  for (const j of app.cellData.builds) {  // (newest first)
    if (j.id > upto || j.id <= src || (ACTIVE.includes(j.state) && j.id !== app.shownBuild)) continue;  // (the shown one: as far as it got)
    if (j.kind === 'clean' && j.state === 'done') return {job: j, why: 'cleaned'};
    const before = partsOf(j).filter(q => STAGE_ORDER[q] && STAGE_ORDER[q] < STAGE_ORDER[p]);
    if (before.length) return {job: j, why: before.join(', ')};
  }
  return null;
}
// The stage buttons: an icon, and how the stage stands now: ✓ its last run succeeded and nothing ran before
// it since, ✗ it failed (tests: some failed), ⚠ outdated by a later earlier stage, ● running; none: never ran.
const svg = d => `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
const STAGE_ICON = {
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
};
const ico = (n, title) => `<svg class="nic nic-${n}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${title ? `<title>${esc(title)}</title>` : ''}${ICON[n]}</svg>`;
// (the page's own headings: the views, the sections of Builds)
$('#nav-builds').insertAdjacentHTML('afterbegin', ico('builds'));
$('#nav-run').insertAdjacentHTML('afterbegin', ico('study'));
$('#nav-config').insertAdjacentHTML('afterbegin', ico('config'));
{ const [h1, h2] = document.querySelectorAll('#v-builds > h2'); h1.insertAdjacentHTML('afterbegin', ico('builds')); h2.insertAdjacentHTML('afterbegin', ico('recent')); }
function stageStatus(p) {
  const bs = app.cellData ? app.cellData.builds : [];
  const run = bs.find(x => x.state === 'running' && x.progress && x.progress.phase === p);
  if (run) return {mark: 'run', sign: '●', tip: `${kindOf(run)} ${run.id}: running`};
  const src = bs.find(x => !ACTIVE.includes(x.state) && x.sections && x.sections.includes(p));
  if (!src) return null;
  const when = `${kindOf(src)} ${src.id}, ${ago(src.finished)}`;
  if (src.state !== 'done' && src.phase === p) return {mark: 'bad', sign: '✗', tip: `${p} ${src.state === 'cancelled' ? 'cancelled' : 'failed'} (${when})`};
  if (p === 'test' && src.tests && (src.tests.exit !== 0 || src.tests.failed))
    return {mark: 'bad', sign: '✗', tip: `${src.tests.failed ? `${src.tests.failed} of ${src.tests.total} tests failed` : 'tests failed'} (${when})`};
  const old = outdated(p, src.id, Infinity);
  if (!old && p === 'build' && src.target) return {mark: 'part', sign: '◐', tip: `only ${src.target} built (${when}): Build builds all`};
  if (old) return {mark: 'old', sign: '⚠', tip: `ran (${when}), but is not up to date: ${oldText(old)}`};
  return {mark: 'ok', sign: '✓', tip: `${p === 'test' && src.tests && src.tests.total != null ? src.tests.total + ' tests passed' : 'succeeded'} (${when})`};
}
function stageLabel(name, label, part) {
  const st = part ? stageStatus(part) : null;
  return `${STAGE_ICON[name]}${label}${st ? `<span class="sm ${st.mark}" title="${esc(st.tip)}">${st.sign}</span>` : ''}`;
}
const partVersions = p => (app.cellData ? app.cellData.builds : []).filter(x => (x.sections && x.sections.includes(p)) || (x.id === app.shownBuild && logHtml[p].trim()));
async function loadOther(id, p) {
  const k = id + ':' + p, o = otherLogs[k] = otherLogs[k] || {html: '', offset: 0, size: null, busy: false, ansi: {}};
  if (o.busy || (o.size !== null && o.offset >= o.size)) return;
  o.busy = true;
  try {
    while (o.size === null || o.offset < o.size) {
      const r = await api(`/api/build/${id}/log?offset=${o.offset}&part=${p}`);
      const keep = app.ansiState; app.ansiState = o.ansi;  // (its colors carry over its own lines only)
      if (r.text) o.html += fmtLog(r.text.replace(/\n$/, '')) + '\n';
      o.ansi = app.ansiState; app.ansiState = keep;
      o.offset = r.offset; o.size = r.size;
      if (!r.text) break;
    }
  } catch (e) { o.error = e.message; }
  o.busy = false;
  renderDetail();
}

function resetLog() {
  logOffset = 0; logLoading = {size: null}; logHtml = emptyLog(); logPhase = 'prep'; logPending = ''; app.logPane = null; logNote = ''; app.ansiState = {};
  partVer = {};
  const pre = $('#logpre'); if (pre) pre.innerHTML = '';
}
const paneNow = () => app.logPane || logPhase;

// progress of a running build (from its log: cmake [ 48%], ninja [12/400]; the server estimates the time left)
function fmtLeft(s) { return s < 60 ? '<1m' : s < 3600 ? `${Math.round(s / 60)}m` : `${Math.floor(s / 3600)}h ${Math.round(s % 3600 / 60)}m`; }
function fmtBytes(n) { return n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.round(n / 1024)} kB`; }
function fmtMem(kb) { return kb >= 1048576 * 0.95 ? `${(kb / 1048576).toFixed(1)} GB` : `${Math.round(kb / 1024)} MB`; }
// memory of a running build's processes (with the machine's: free of total, red when little is left)
function memText(p, long) {
  const m = p && p.mem;
  if (!m) return '';
  const low = m.total && m.avail < 0.1 * m.total;
  return `<span class="mem${low ? ' low' : ''}" title="resident memory of the build's ${m.procs} processes (peak ${fmtMem(m.peak)}); the machine: ${fmtMem(m.avail)} of ${fmtMem(m.total)} available">`
    + `${fmtMem(m.rss)}` + (long ? ` in ${m.procs} processes · peak ${fmtMem(m.peak)} · machine: ${fmtMem(m.avail)} of ${fmtMem(m.total)} free` : '') + '</span>';
}
// the build type (CMAKE_BUILD_TYPE) of a cell: as built, and what the next build configures with if that differs
function btChip(bt, built) {
  if (!bt || (!bt.built && !bt.next)) return '';
  if ((built || bt.built) && (bt.next || null) !== (bt.built || null))
    return `<span class="bt change" title="built as ${esc(bt.built || '(none)')}; the next build configures as ${esc(bt.next || '(none)')}">${esc(bt.built || '–')} → ${esc(bt.next || '–')}</span>`;
  return `<span class="bt" title="CMAKE_BUILD_TYPE">${esc(bt.built || bt.next)}</span>`;
}
// the result of a build's tests (its own test step, or the latest test run of it)
function testChip(t, run) {
  if (!t) return '';
  const total = t.total != null ? t.total : null, ok = t.exit === 0 && !t.failed;
  const title = (ok ? (total != null ? `${total} tests passed` : 'tests passed') : t.failed ? `${t.failed} of ${total} tests failed` : `tests failed (exit code ${t.exit})`)
    + (t.failed_tests && t.failed_tests.length ? ': ' + t.failed_tests.map(f => f.name).join(', ') : '') + (run ? ` (${t.kind === 'test' ? 'test run' : 'build'} ${t.run})` : '');
  return `<span class="wn ${ok ? 'zero' : 'err'}" title="${esc(title)}">${ok ? '✓' : '✗'} ${ok ? (total != null ? total : 'tests') : t.failed ? `${t.failed}/${total}` : 'tests'}</span>`;
}
// compiler warnings and errors of a build: distinct ones (same file, line and message), new since the previous
// successful build; while it runs, the warning and error lines so far
function warnChip(b, zero) {
  if (!b) return '';
  const live = b.progress && b.progress.counts;
  if (live) return (live.errors ? `<span class="wn err" title="error lines so far">✖ ${live.errors}</span> ` : '')
    + (live.warnings ? `<span class="wn" title="warning lines so far">⚠ ${live.warnings}</span>` : '');
  if (b.warnings == null) return '';
  const e = b.errors ? `<span class="wn err" title="${b.errors} distinct compiler errors">✖ ${b.errors}</span> ` : '';
  if (!b.warnings) return e + (zero && !b.errors ? '<span class="wn zero" title="no compiler warnings">⚠ 0</span>' : '');
  return e + `<span class="wn" title="${b.warnings} distinct compiler warnings (${b.warnings_total} warning lines)${b.warnings_new ? `, ${b.warnings_new} new since the previous successful build` : ''}${b.cmake_warnings ? `; ${b.cmake_warnings} CMake warnings` : ''}">⚠ ${b.warnings}${b.warnings_new ? ` · ${b.warnings_new} new` : ''}</span>`;
}
function progText(p) {
  if (!p) return '';
  if (p.phase === 'configure') return 'configuring';
  if (p.phase === 'install') return 'installing';
  if (p.phase === 'test') return p.total ? `testing ${p.done}/${p.total}` : 'testing';
  if (p.pct === undefined) return 'building';
  return `${Math.floor(p.pct)}%` + (p.total ? ` (${p.done}/${p.total})` : '') + (p.eta != null ? ` · ${p.eta < 60 ? '' : '~'}${fmtLeft(p.eta)} left` : '');
}
function progBar(p) {
  if (!p) return '';
  const busy = p.pct === undefined;
  return `<div class="pbar${busy ? ' busy' : ''}"><div style="width:${busy ? 30 : p.pct}%"></div></div>`;
}
function ago(t) {
  if (!t) return '';
  const s = Date.now() / 1000 - t;
  return s < 90 ? `${Math.round(s)}s ago` : s < 5400 ? `${Math.round(s / 60)}m ago` : s < 129600 ? `${Math.round(s / 3600)}h ago` : `${Math.round(s / 86400)}d ago`;
}
function dur(b) {
  if (!b || !b.started) return '';
  const s = (b.finished || Date.now() / 1000) - b.started;
  return s < 90 ? `${Math.round(s)}s` : `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`;
}
const onBranch = b => b.branch && !b.sha.startsWith(b.branch) ? ` on ${esc(b.branch)}` : '';  // (none for a commit hash)
const shaText = b => b && b.sha ? `${b.sha.slice(0, 10)}${onBranch(b)}${b.dirty ? ' +changes' : ''}` : '';
function toast(msg, ms = 3500) {
  const t = $('#toast'); t.textContent = msg; t.style.display = 'block';
  clearTimeout(toast.t); toast.t = setTimeout(() => t.style.display = 'none', ms);
}
async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const j = await r.json().catch(() => ({error: `HTTP ${r.status}`}));
  if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}
const q = o => new URLSearchParams(o).toString();

// --- matrix -----------------------------------------------------------------------------------------
// The view (remembered in this browser): rows codes ▸ variants and columns machines ▸ environments, or swapped;
// a filter (the CLI's code@machine%env:variant, with * and ?, several separated by spaces or commas) and a state;
// collapsed groups (a code's variants, a machine's environments: one summary cell each); compact (squares).
const MV_KEY = 'shipyard.matrix';
let mv = {q: '', st: 'all', rows: 'code', compact: false, collapsed: {}, ms: [], cs: []};  // (ms, cs: the machines, codes picked)
try { Object.assign(mv, JSON.parse(localStorage.getItem(MV_KEY) || '{}')); } catch { }
if (!Array.isArray(mv.ms)) mv.ms = [];
if (!Array.isArray(mv.cs)) mv.cs = [];
function saveMv() { try { localStorage.setItem(MV_KEY, JSON.stringify(mv)); } catch { } }
const ACTIVE_STATES = ['running', 'starting', 'queued'];
// (new: a build finished since the cell was last looked at; one looked at while the chip is on stays shown while it is
// on: newShown)
const ST_CHIPS = [['new', 'new', c => isNew(c) || newShown.has(seenKey(c))], ['stale', 'stale', c => c.state === 'stale'], ['failed', 'failed', c => ['failed', 'lost', 'skipped'].includes(c.state)],
  ['running', 'running', c => ACTIVE_STATES.includes(c.state) || (c.active && c.active.length > 0)], ['never', 'never built', c => c.state === 'never built'],
  ['remote', 'remote ahead', c => !!c.remote_behind]];
const RANK = {failed: 0, lost: 0, skipped: 0, stale: 1, running: 2, starting: 2, queued: 2, 'never built': 3, configured: 4, cleaned: 4, checking: 5, 'up to date': 6};
const rank = c => RANK[c.state] ?? 5;
const globRe = p => new RegExp('^' + p.replace(/[.+^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '.*').replace(/\?/g, '.') + '$');
// the readings of code@machine:variant or code:variant@machine (each part may be left out): names may have
// colons (gnu:12), so code@daint%gnu:12:debug is daint%gnu with 12:debug, or daint%gnu:12 with debug
function specSplits(t) {
  const at = t.indexOf('@'), left = at < 0 ? t : t.slice(0, at), right = at < 0 ? '' : t.slice(at + 1);
  const c = left.indexOf(':'), code = c < 0 ? left : left.slice(0, c), variant = c < 0 ? '' : left.slice(c + 1);
  if (c >= 0 || at < 0) return [[code, right, variant]];
  const out = [[code, right, '']];
  for (let i = 0; i < right.length; i++) if (right[i] === ':') out.push([code, right.slice(0, i), right.slice(i + 1)]);
  return out;
}
function parseTerm(t) {  // (a list: any reading matches)
  return specSplits(t).map(([code, machine, variant]) => ({code: code ? globRe(code) : null, machine: machine ? globRe(machine) : null, variant: variant ? globRe(variant) : null}));
}
function queryOk(c, terms) {
  return !terms.length || terms.some(t => (!t.code || t.code.test(c.code)) && (!t.variant || t.variant.test(c.variant))
    && (!t.machine || t.machine.test(c.machine) || t.machine.test(c.machine.split('%')[0])));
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
const facts = (name, m) => Object.entries(m.facts || {}).map(([k, v]) => `<span class="fact" title="the var ${esc(k)} of ${esc(name)}: codes choose by it">${esc(k)}=${esc(v)}</span>`).join('');
// a name's tooltip: its description (only ever shown there), and what a click on it does
const tipOf = (desc, only) => esc((desc ? mdPlain(desc) + '\n' : '') + `(click: only ${only})`);
const tw = g => g.leaves.length > 1 ? `<span class="tw" data-toggle="${esc(g.kind + ':' + g.key)}" title="${isCollapsed(g) ? 'expand' : 'collapse'}">${isCollapsed(g) ? '▸' : '▾'}</span>` : '';

// the remote of a code's variant (as last checked) and what is only in the clone; full: with words for the detail;
// code: while its remote is being asked (Check remotes), checking… instead of what the last check said
let remChecking = new Set(), remCheckTotal = 0;
function remoteBadges(r, full, code) {
  if (!r || r.kind === 'none') return '';
  const o = esc(r.remote || 'origin'), at = r.remote_sha ? r.remote_sha.slice(0, 10) : '', out = [];
  if (code && remChecking.has(code) && ['branch', 'tag'].includes(r.kind))
    out.push(`<span class="rb none pulse" title="asking ${o} for ${esc(r.ref || r.branch || '')}${r.checked ? ` (last checked ${ago(r.checked)})` : ''}">checking…</span>`);
  else if (r.error) out.push(`<span class="rb err" title="${esc(r.error)}">${r.missing ? 'needs ' + esc(r.need) : r.login ? esc(r.need) + ': log in' : 'remote: error'}</span>`);
  else if (r.kind === 'pinned') out.push(`<span class="rb none" title="built from the commit ${esc(r.branch)}: nothing on a remote to follow">pinned</span>`);
  else if (r.kind === 'detached') out.push(`<span class="rb none" title="the clone has no branch checked out: nothing on a remote to compare with">detached</span>`);
  else if (r.absent) out.push(`<span class="rb err" title="${o} has no ${r.kind} ${esc(r.ref)}">${esc(r.ref)} not on ${o}</span>`);
  else if (r.behind) out.push(`<span class="rb down" title="${o}/${esc(r.ref)} (${at}) has ${r.behind} commit(s) the ${r.local ? 'branch ' + esc(r.local) : 'clone'} has not">↓ ${r.behind} on ${o}</span>`);
  else if (r.moved) out.push(`<span class="rb down" title="${o}/${esc(r.ref)} is at ${at}, a commit the clone does not have yet: Fetch to see what changed">↓ ${o} moved</span>`);
  else if (r.remote_sha && !r.ahead) out.push(`<span class="rb ok" title="${o}/${esc(r.ref)} is at ${at}, as here">in sync</span>`);
  if (r.ahead) out.push(`<span class="rb up" title="commits of ${esc(r.local)} that ${r.no_remote_branch ? `are on no remote (${o} has no branch ${esc(r.ref)})` : `are not on ${o}`}">↑ ${r.ahead} not pushed</span>`);
  if (r.changed || r.untracked) {
    const what = [r.changed ? r.changed + ' changed' : '', r.untracked ? r.untracked + ' untracked' : ''].filter(Boolean).join(', ');
    const how = r.builds_changes === 'all' ? 'built: the variant builds the current state of the clone, untracked files too'
      : r.builds_changes === 'tracked' ? 'the changes of tracked files are built (as +changes); untracked files are not'
      : `not built: the variant builds ${r.kind === 'pinned' ? 'the commit' : r.kind === 'tag' ? 'the tag' : 'the branch'} ${esc(r.branch || '')} as committed`;
    out.push(`<span class="rb edit${r.builds_changes === 'none' ? ' dim' : ''}" title="uncommitted changes in the working tree of the clone: ${how}">✎ ${what}${full && r.builds_changes === 'none' ? ' · not built' : ''}</span>`);
  }
  if (!r.checked && ['branch', 'tag'].includes(r.kind) && full) out.push('<span class="meta">remote not checked yet</span>');
  return out.join(' ');
}
function remoteDetail(r) {
  if (!r || !app.sel) return '';
  const src = r.ref ? `${esc(r.remote)}/${esc(r.ref)}` : '', rk = 'remote:' + app.sel.code + ':' + app.sel.variant;
  const busy = pend.has(rk), list = (cs, sign) => cs && cs.length ? `<div class="rlist">${cs.map(x => `<div>${sign} <span class="mono">${esc(x.sha)}</span>${esc(x.subject)} <span class="meta">— ${esc(x.author || '')}${x.time ? ', ' + ago(x.time) : ''}</span></div>`).join('')}</div>` : '';
  let h = `<div class="meta remote">${r.kind === 'none' ? esc(r.why || 'no remote') : r.kind === 'pinned' ? 'a fixed commit' : r.kind === 'detached' ? 'no branch checked out'
      : `${r.kind === 'tag' ? 'tag' : 'remote'} <span class="mono">${src}</span>${r.remote_sha ? ` at <span class="mono">${r.remote_sha.slice(0, 10)}</span>` : ''}`}
    ${remoteBadges(r, true, app.sel.code)}${r.checked ? ` <span>(checked ${ago(r.checked)}${r.via ? ', logged in with ' + esc(r.via) : ''})</span>` : ''}
    ${['branch', 'tag'].includes(r.kind) ? `<button class="small${busy ? ' busy' : ''}" data-rcheck ${busy ? 'disabled' : ''} title="Ask ${esc(r.remote)} for ${esc(r.ref)} (git ls-remote: nothing changes here)">⟳ Check</button>` : ''}
    ${r.kind === 'branch' ? `<button class="small${busy ? ' busy' : ''}" data-rfetch ${busy ? 'disabled' : ''} title="git fetch ${src}: brings its commits into the clone (${src} moves; no pull, no merge: your branch and files stay)">Fetch</button>` : ''}</div>`;
  if (r.error) h += `<div class="banner err">${esc(r.error)}${r.missing ? `<div class="meta">Install ${esc(r.need)}, then log in once in a terminal:</div><pre>${esc(r.need)} auth login${r.host && !['github.com', 'gitlab.com'].includes(r.host) ? ' --hostname ' + esc(r.host) : ''}</pre>`
    : r.login ? `<pre>${esc(r.need)} auth login${r.host && !['github.com', 'gitlab.com'].includes(r.host) ? ' --hostname ' + esc(r.host) : ''}</pre>` : ''}</div>`;
  if (r.behind) h += `<div class="meta">↓ on ${esc(r.remote)}, not in what is built from: ${r.local ? (r.ahead ? `the branch ${esc(r.local)} and ${src} diverged: <code>git pull --rebase</code> (or merge) in the clone, then Update`
      : `<code>git pull</code> in the clone (the branch ${esc(r.local)}), then Update`) : 'Fetch, then Update builds them'}</div>` + list(r.on_remote, '↓');
  else if (r.moved) h += `<div class="meta">${src} moved to a commit the clone does not have: Fetch to see the commits</div>`;
  if (r.not_pushed && r.not_pushed.length) h += `<div class="meta">↑ not pushed (built here, but on no remote)</div>` + list(r.not_pushed, '↑');
  const files = (r.changed_files || []).map(f => `<div>✎ <span class="mono">${esc(f)}</span></div>`).concat((r.untracked_files || []).map(f => `<div>✎ <span class="mono">${esc(f)}</span><span class="meta">untracked</span></div>`));
  if (files.length) h += `<div class="meta">uncommitted (${r.builds_changes === 'all' ? 'built' : r.builds_changes === 'tracked' ? 'tracked files built, untracked not' : 'not built'})</div><div class="rlist">${files.join('')}</div>`;
  return h;
}

// the builds finished since a cell was last looked at (clicked): the newest finished job each cell has been seen
// with, in this browser. A cell met for the first time counts as seen; so does the one shown below the matrix
const SEEN_KEY = 'shipyard.seen';
let seen = null;
try { seen = JSON.parse(localStorage.getItem(SEEN_KEY) || 'null'); } catch { }
const seenKey = c => `${c.code}@${c.machine}:${c.variant}`;
const lastDone = c => Math.max(0, ...[c.ok, c.last, c.partial].filter(b => b && b.finished).map(b => b.id));
const isNew = c => !!seen && lastDone(c) > (seen[seenKey(c)] || 0);
const newShown = new Set();
const matrixCell = s => { for (const r of (state && state.rows) || []) for (const c of Object.values(r.cells)) if (c.code === s.code && c.machine === s.machine && c.variant === s.variant) return c; return null; };
function markUnread(s) {  // (a cell's finished builds as not looked at: new again, yellow, until it is clicked)
  const c = matrixCell(s);
  if (!c || !seen) return;
  seen[seenKey(c)] = 0;
  try { localStorage.setItem(SEEN_KEY, JSON.stringify(seen)); } catch { }
}
function syncSeen() {
  const first = !seen;
  if (first) seen = {};
  let changed = first;
  for (const r of state.rows || []) for (const c of Object.values(r.cells)) {
    const k = seenKey(c), n = lastDone(c);
    const look = view === 'builds' && app.sel && k === `${app.sel.code}@${app.sel.machine}:${app.sel.variant}`;
    if ((!(k in seen) || look) && seen[k] !== n) {
      if (look && mv.st === 'new' && isNew(c)) newShown.add(k);
      seen[k] = n; changed = true;
    }
  }
  if (changed) try { localStorage.setItem(SEEN_KEY, JSON.stringify(seen)); } catch { }
}
// a study's runs: when the last of them it was looked at with (open in Runs) finished, in this browser; a study met
// for the first time counts as looked at
const RSEEN_KEY = 'shipyard.seenruns';
let rseen = null;
try { rseen = JSON.parse(localStorage.getItem(RSEEN_KEY) || 'null'); } catch { }
function syncRunSeen() {
  const st = (state.activity || {}).studies || {};
  const first = !rseen;
  if (first) rseen = {};
  let changed = first;
  for (const [n, s] of Object.entries(st)) {
    const look = view === 'run' && app.runSel === n;
    if ((!(n in rseen) || look) && rseen[n] !== s.last) { rseen[n] = s.last; changed = true; }
    if (look || first) s.new = {};
  }
  if (changed) try { localStorage.setItem(RSEEN_KEY, JSON.stringify(rseen)); } catch { }
}
const sumOf = o => Object.values(o || {}).reduce((a, b) => a + b, 0);
const runsNew = name => { const s = ((state && state.activity || {}).studies || {})[name]; return s ? s.new || {} : {}; };
function navAct(id, n, tip) {
  const el = $('#nav-' + id);
  let s = el.querySelector('.nact');
  if (!s) { s = document.createElement('span'); s.className = 'nact'; el.appendChild(s); }
  s.innerHTML = [['running', 'run', '▶'], ['queued', 'queued', '◷'], ['done', 'ok', '✓'], ['failed', 'err', '✕']]
    .filter(([k]) => n[k]).map(([k, c, sym]) => `<span class="${c}">${sym} ${n[k]}</span>`).join('');
  const parts = [n.running && `${n.running} running`, n.queued && `${n.queued} queued`].filter(Boolean);
  const fin = [n.done && `${n.done} done`, n.failed && `${n.failed} failed`].filter(Boolean);
  el.title = [parts.join(', '), fin.length && `finished since you last looked: ${fin.join(', ')} (${tip})`].filter(Boolean).join('\n');
}
// the tabs Builds and Runs: what is running, queued, and finished since it was looked at
function renderNav() {
  const a = state.activity || {builds: {}, studies: {}}, b = a.builds;
  syncSeen(); syncRunSeen();
  const fresh = (state.rows || []).flatMap(r => Object.values(r.cells)).filter(isNew);
  const bad = c => { const j = [c.ok, c.last, c.partial].find(x => x && x.id === lastDone(c)); return !!j && BAD_STATES.includes(j.state); };
  navAct('builds', {running: (b.running || 0) + (b.starting || 0), queued: b.queued || 0,
                    done: fresh.filter(c => !bad(c)).length, failed: fresh.filter(bad).length},
         'the cells with a yellow border; click one');
  const ss = Object.values(a.studies), act = k => ss.reduce((n, s) => n + (s.active[k] || 0), 0);
  const nw = ss.reduce((o, s) => { for (const [k, v] of Object.entries(s.new || {})) o[k === 'completed' ? 'done' : 'failed'] += v; return o; }, {done: 0, failed: 0});
  navAct('run', {running: act('running'), queued: act('waiting') + act('submitting') + act('pending'), ...nw},
         'the studies marked in the list; open one');
}
const BAD_STATES = ['failed', 'cancelled', 'lost', 'skipped'];
const newTip = c => isNew(c) ? ` · new: build ${lastDone(c)} finished since you last looked (click)` : '';

function cellHtml(c, dim) {
  const key = `${c.code}@${c.machine}:${c.variant}`;
  const ok = c.ok, act = c.active.length ? c.active[c.active.length - 1] : null;
  const issel = app.sel && key === `${app.sel.code}@${app.sel.machine}:${app.sel.variant}`;
  const data = `data-code="${esc(c.code)}" data-machine="${esc(c.machine)}" data-variant="${esc(c.variant)}"`;
  if (mv.compact) {
    const tip = `${c.code}@${c.machine}${c.variant !== 'default' ? ':' + c.variant : ''} · ${c.state}${ok ? ` · build ${ok.id}, ${ago(ok.finished)}` : ''}${c.reasons.length ? ' · ' + c.reasons.join(', ') : ''}${c.error ? ' · ' + c.error : ''}`;
    return `<td class="cell sqc${issel ? ' sel' : ''}${dim ? ' dim' : ''}${c.remote_behind ? ' rbh' : ''}${isNew(c) ? ' new' : ''}" ${data} data-sort="${rank(c)}" title="${esc(tip + (c.remote_behind ? ' · ↓ the remote has commits this build has not' : '') + newTip(c))}"><div class="sq ${cls(act ? act.state : c.state)}"></div></td>`;
  }
  return `<td class="cell${issel ? ' sel' : ''}${dim ? ' dim' : ''}${isNew(c) ? ' new' : ''}" ${data} data-sort="${rank(c)}"${isNew(c) ? ` title="${esc(newTip(c).slice(3))}"` : ''}>
    <div class="row">${buildBadge(c.state, c.code, c.machine, c.variant, c.reasons)}${act ? `<span class="meta">${esc(act.state === 'running' ? dur(act) : '')}</span>` : ''}
      <span style="margin-left:auto"><button class="small${pend.has('build:' + key) ? ' busy' : ''}" data-build title="${c.active.length ? 'a job of it is ' + esc(c.active[c.active.length - 1].state) : 'Update: ' + esc(c.plan || 'what is needed')}" ${c.active.length || pend.has('build:' + key) ? 'disabled' : ''}>Update</button></span></div>
    ${act && act.state === 'running' && act.progress ? `${progBar(act.progress)}<div class="meta" style="color:var(--run)">${esc(progText(act.progress))}${act.progress.mem ? ' · ' + memText(act.progress) : ''}${act.progress.counts ? ' ' + warnChip(act) : ''}</div>` : ''}
    ${ok ? `<div class="meta mono">${shaText(ok)}</div><div class="meta">${c.remote_behind ? '<span class="rdown" title="the remote has commits this build has not (as last checked)">↓</span> ' : ''}build ${ok.id} · ${ago(ok.finished)}${c.build_type && (c.build_type.built || c.build_type.next) ? ' ' + btChip(c.build_type, true) : ''} ${warnChip(ok)} ${testChip(c.tests, true)}</div>` : c.build_type && c.build_type.next ? `<div class="meta">${btChip(c.build_type)}</div>` : ''}
    ${c.partial ? `<div class="meta" title="the build directory has these targets built since${ok ? ` build ${ok.id}` : ''}: a test run tests them${ok ? '' : '; nothing else is built (Update builds all)'}"><span class="mono">${esc(c.partial.target)}</span> built only · build ${c.partial.id} · ${ago(c.partial.finished)} ${warnChip(c.partial)}</div>` : ''}
    ${c.instances ? `<div class="meta" title="builds of this variant for studies (their changes to the build, a pinned commit): in its detail">+${c.instances} study build${c.instances > 1 ? 's' : ''}</div>` : ''}
    ${c.reasons.length ? `<div class="reasons">${c.reasons.map(esc).join(', ')}</div>` : ''}
    ${c.state !== 'running' && c.last && ['failed', 'lost', 'skipped'].includes(c.last.state) ? `<div class="cellerr">${c.last.target ? kindOf(c.last) : 'build'} ${c.last.id}: ${esc(c.last.error || c.last.state)} ${c.last.errors ? warnChip({errors: c.last.errors, warnings: 0}) : ''}</div>` : ''}
    ${c.error ? `<div class="cellerr">${esc(c.error)}</div>` : ''}
    ${c.build_type && c.build_type.unused ? `<div class="cellerr" title="add {cmake_build_type} (or -DCMAKE_BUILD_TYPE={build_type}) to the configure command">build_type ${esc(c.build_type.set)} not used by any command</div>` : ''}
    ${c.missing && c.missing.length ? `<div class="cellerr" title="requires_env: the environment there does not set them">not set: ${c.missing.map(esc).join(', ')}</div>` : ''}</td>`;
}
// a collapsed group's cell: a dot per cell (the shown ones), the worst state, and an Update of its stale ones
function groupCellHtml(cs, expand) {
  if (!cs.length) return `<td class="na">—</td>`;
  const worst = cs.reduce((a, c) => rank(c) < rank(a) ? c : a, cs[0]);
  const n = cs.filter(c => c.state === worst.state).length, stale = cs.filter(c => c.state === 'stale');
  const counts = {};
  for (const c of cs) counts[c.state] = (counts[c.state] || 0) + 1;
  const tip = cs.map(c => `${c.machine}${c.variant !== 'default' ? ':' + c.variant : ''} (${c.code}): ${c.state}`).join('\n');
  const specs = esc(JSON.stringify(stale.map(c => ({code: c.code, machine: c.machine, variant: c.variant}))));
  const nw = cs.some(isNew) ? ' new' : '';
  if (mv.compact) return `<td class="cell sqc sum${nw}" data-expand="${esc(expand)}" data-sort="${rank(worst)}" title="${esc(tip)}"><div class="sq ${cls(worst.state)}">${cs.length > 1 ? `<span>${cs.length}</span>` : ''}</div></td>`;
  return `<td class="cell sum${nw}" data-expand="${esc(expand)}" data-sort="${rank(worst)}" title="${esc(tip + '\n(click: expand)')}">
    <div class="row"><span class="dots">${cs.map(c => `<span class="${cls(c.state)}">●</span>`).join('')}</span>
      <span class="badge ${cls(worst.state)}">${n === cs.length && cs.length > 1 ? 'all ' : n + ' '}${esc(worst.state)}</span>
      ${stale.length ? `<span style="margin-left:auto"><button class="small" data-build-many="${specs}" title="Update the stale ones">Update ${stale.length}</button></span>` : ''}</div>
    <div class="meta">${Object.entries(counts).filter(([k]) => k !== worst.state).map(([k, v]) => `${v} ${esc(k)}`).join(' · ')}</div></td>`;
}

function renderMatrix() {
  const s = state;
  renderNav();  // (a cell clicked: looked at)
  $('#cfg').innerHTML = `config <code>${esc(s.config_path)}</code>`;
  $('#banner').innerHTML = (s.config_error ? `<div class="banner err">${esc(s.config_error)}</div>` : '')
    + ((s.no_envs || []).length ? `<div class="banner">${s.no_envs.map(m => `<a href="#/config/machines/${esc(m)}">${esc(m)}</a>`).join(', ')}: no environment, so nothing is built there. A machine's env lines (modules, compilers …) belong to an environment: add one to it.</div>` : '');
  const {codes, machs} = matrixAxes(s);
  const all = s.rows.flatMap(r => Object.values(r.cells));
  const terms = mv.q.split(/[\s,]+/).filter(Boolean).flatMap(parseTerm);
  const inQuery = all.filter(c => queryOk(c, terms) && (!mv.ms.length || mv.ms.includes(c.machine.split('%')[0])) && (!mv.cs.length || mv.cs.includes(c.code)));
  const chip = ST_CHIPS.find(x => x[0] === mv.st);
  // the machines and codes picked (none: all of them); a name no longer there is dropped
  const mOf = c => c.machine.split('%')[0];
  mv.ms = mv.ms.filter(m => machs.some(g => g.key === m)); mv.cs = mv.cs.filter(c => codes.some(g => g.key === c));
  const mOk = c => !mv.ms.length || mv.ms.includes(mOf(c)), cOk = c => !mv.cs.length || mv.cs.includes(c.code);
  const base = c => queryOk(c, terms) && (!chip || chip[2](c));
  const pass = c => base(c) && mOk(c) && cOk(c);
  const filtering = terms.length || chip || mv.ms.length || mv.cs.length;
  // the machines' and codes' chips: each counted with the other filters (not its own kind's)
  const pick = (kind, name, n, on) => `<a class="chip${on ? ' on' : ''}${n ? '' : ' zero'}" data-mpick="${kind}" data-name="${esc(name)}" title="${on ? 'shown: click to leave out' : 'click: show it (with the others picked)'}">${ico(kind === 'ms' ? 'machine' : 'code')}${esc(name)} ${n}</a>`;
  $('#mfilt').innerHTML = `<span class="chips"><span class="mflabel">${ico('machine')}machines</span><a class="chip${mv.ms.length ? '' : ' on'}" data-mpick="ms" data-name="">all</a>${
      machs.map(g => pick('ms', g.key, all.filter(c => base(c) && cOk(c) && mOf(c) === g.key).length, mv.ms.includes(g.key))).join('')}</span>
    <span class="chips"><span class="mflabel">${ico('code')}codes</span><a class="chip${mv.cs.length ? '' : ' on'}" data-mpick="cs" data-name="">all</a>${
      codes.map(g => pick('cs', g.key, all.filter(c => base(c) && mOk(c) && c.code === g.key).length, mv.cs.includes(g.key))).join('')}</span>`;
  // the bar: the state chips (counted within the query), the layout, compact
  $('#mchips').innerHTML = `<a class="chip${!chip ? ' on' : ''}" data-mst="all">all ${inQuery.length}</a>`
    + ST_CHIPS.map(([k, l, f]) => { const n = inQuery.filter(f).length; return `<a class="chip${mv.st === k ? ' on' : ''}${n ? '' : ' zero'}" data-mst="${k}">${l} ${n}</a>`; }).join('')
    + (filtering ? '<a class="chip" data-mclear title="show everything">✕ clear</a>' : '');
  $('#mopts').innerHTML = `<span class="seg"><a class="${mv.rows === 'code' ? 'on' : ''}" data-mrows="code" title="rows: codes and their variants; columns: machines and their environments">codes × machines</a><a class="${mv.rows === 'machine' ? 'on' : ''}" data-mrows="machine" title="rows: machines and their environments; columns: codes and their variants">machines × codes</a></span>
    <span class="seg"><a class="${mv.compact ? '' : 'on'}" data-mcompact="0">detailed</a><a class="${mv.compact ? 'on' : ''}" data-mcompact="1" title="a square per build, the details in its tooltip">compact</a></span>`;
  const [R, C] = mv.rows === 'machine' ? [machs, codes] : [codes, machs];
  const get = (r, c) => { const [cl, ml] = mv.rows === 'machine' ? [c, r] : [r, c]; return cl.row.cells[ml.m.name] || null; };
  // what is shown: the leaves with a cell that passes (everything without a filter)
  const rowLeafOk = l => !filtering || C.some(g => g.leaves.some(o => { const c = get(l, o); return c && pass(c); }));
  const colLeafOk = l => !filtering || R.some(g => g.leaves.some(o => { const c = get(o, l); return c && pass(c); }));
  const rows = R.map(g => ({...g, vis: g.leaves.filter(rowLeafOk)})).filter(g => g.vis.length);
  const cols = C.map(g => ({...g, vis: g.leaves.filter(colLeafOk)})).filter(g => g.vis.length);
  const folded = g => isCollapsed(g) && g.vis.length > 1;  // (one left by the filter: shown as it is)
  const colsOf = g => folded(g) ? [{group: g, leaves: g.vis}] : g.vis.map(l => ({group: g, leaves: [l]}));
  const flatCols = cols.flatMap(colsOf);
  const twoRows = cols.some(g => sub(g) && !folded(g));
  const cellsIn = (rl, cl) => rl.flatMap(r => cl.map(c => get(r, c))).filter(c => c && (!filtering || pass(c)));
  // the header: groups, then (if any has them) environments or variants
  const corner = mv.rows === 'machine' ? 'machine' : 'code';
  const gHead = g => g.kind === 'machine'
    ? `<a class="focus" data-focus="@${esc(g.key)}" title="${tipOf(g.m.description, g.key)}">${ico('machine')}${esc(g.key)}</a><br><span class="host">${esc(g.m.host || 'this machine')}</span>${sub(g) ? '' : facts(g.key, g.m)}`
    : `<a class="focus" data-focus="${esc(g.key)}" title="${tipOf(g.leaves[0].row.description, g.key)}">${ico('code')}${esc(g.key)}</a>${!sub(g) || folded(g) ? `<div class="rbs">${remoteBadges(g.leaves[0].row.remote, false, g.leaves[0].row.code)}</div>` : ''}`;
  const lHead = (g, l) => g.kind === 'machine'
    ? `<a class="focus" data-focus="@${esc(l.key)}" title="${tipOf(l.m.env_description, l.key)}">${ico('env')}%${esc(l.env)}</a>${facts(l.key, l.m)}`
    : `<a class="focus" data-focus="${esc(g.key)}:${esc(l.variant)}" title="${tipOf(l.row.variant_description, g.key + ':' + l.variant)}">${ico('variant')}${l.variant === 'default' ? 'default' : ':' + esc(l.variant)}</a><div class="rbs">${remoteBadges(l.row.remote, false, l.row.code)}</div>`;
  // two header columns if a row group has variants or environments (the group spans them, like the columns)
  const twoCols = rows.some(g => sub(g) && !folded(g));
  const colgroup = `<colgroup>${twoCols ? '<col class="cg"><col class="cl">' : '<col>'}${flatCols.map(() => '<col>').join('')}</colgroup>`;
  let h = colgroup + `<thead><tr><th ${twoRows ? 'rowspan="2"' : ''} class="corner${twoCols ? ' c2' : ''}" ${twoCols ? 'colspan="2"' : ''}>${ico(corner)}${corner}</th>${cols.map(g => {
    const n = colsOf(g).length, two = sub(g) && !folded(g);
    return `<th class="${two ? 'mgroup' : ''}${folded(g) ? ' collapsed' : ''}" ${two ? `colspan="${n}"` : twoRows ? 'rowspan="2"' : ''}>${tw(g)}${gHead(g)}${folded(g) ? `<span class="meta"> · ${g.vis.length} ${g.kind === 'machine' ? 'environments' : 'variants'}</span>` : ''}</th>`;
  }).join('')}</tr>`;
  if (twoRows) h += `<tr>${cols.filter(g => sub(g) && !folded(g)).flatMap(g => g.vis.map(l => `<th class="envh">${lHead(g, l)}</th>`)).join('')}</tr>`;
  h += '</thead><tbody>';  // (the header rows stay on top, the code and variant columns on the left, as the matrix scrolls)
  // the rows: the group (machine or code) in the first column, spanning the rows of its environments or
  // variants, each of them alike in the second; a group without them, or folded: one row over both columns
  const gCell = (g, span, both) => {
    const n = folded(g) ? `<div class="meta">${g.vis.length} ${g.kind === 'machine' ? 'environments' : 'variants'}</div>` : '';
    let body;
    if (g.kind === 'code') {
      const r = g.vis[0].row;
      body = `<a class="name focus" data-focus="${esc(g.key)}" title="${tipOf(r.description, g.key)}">${ico('code')}${esc(g.key)}</a>
        <div class="meta" title="${esc(r.path)}">${esc(r.path)}</div>${n}${both ? leafInfo(g, g.vis[0]) : ''}`;
    } else {
      body = `<a class="name focus" data-focus="@${esc(g.key)}" title="${tipOf(g.m.description, g.key)}">${ico('machine')}${esc(g.key)}</a>
        <div class="meta">${esc(g.m.host || 'this machine')}</div>${n}${both ? leafInfo(g, g.vis[0]) : ''}`;
    }
    return `<td class="code grp" data-sort="${esc(g.key)}" ${span > 1 ? `rowspan="${span}"` : ''} ${both && twoCols ? 'colspan="2"' : ''}>${tw(g)}${body}</td>`;
  };
  // what a variant or environment shows: the clone (commit, remote) or the environment's facts
  function leafInfo(g, l) {
    if (g.kind === 'code') {
      const r = l.row, any = Object.values(r.cells)[0], loc = any ? any.local : null;
      return (loc ? (loc.error ? `<div class="cellerr">${esc(loc.error)}</div>` : `<div class="meta mono">${shaText(loc)}</div>`) : '')
        + `<div class="rbs">${remoteBadges(r.remote, false, r.code)}</div>`;
    }
    return `<div>${facts(l.key, l.m)}</div>`;
  }
  const lCell = (g, l) => `<td class="code leaf" data-sort="${esc(g.kind === 'code' ? l.variant : l.env)}">${g.kind === 'code'
    ? `<a class="variant focus" data-focus="${esc(g.key)}:${esc(l.variant)}" title="${tipOf(l.row.variant_description, g.key + ':' + l.variant)}">${ico('variant')}${l.variant === 'default' ? 'default' : ':' + esc(l.variant)}</a>`
    : `<a class="variant focus" data-focus="@${esc(l.key)}" title="${tipOf(l.m.env_description, l.key)}">${ico('env')}%${esc(l.env)}</a>`}${leafInfo(g, l)}</td>`;
  for (const g of rows) {
    const split = sub(g) && !folded(g), leaves = folded(g) ? [null] : g.vis;
    for (const [i, l] of leaves.entries()) {
      h += `<tr class="${i === leaves.length - 1 ? 'glast' : 'gin'}">` + (i === 0 ? gCell(g, split ? leaves.length : 1, !split) : '') + (split ? lCell(g, l) : '');
      for (const col of flatCols) {
        const rl = l ? [l] : g.vis, collapsedHere = !l || col.leaves.length > 1;
        if (collapsedHere) { h += groupCellHtml(cellsIn(rl, col.leaves), `${g.kind}:${g.key}|${col.group.kind}:${col.group.key}`); continue; }
        const c = get(l, col.leaves[0]);
        h += c ? cellHtml(c, filtering && !pass(c)) : '<td class="na">—</td>';
      }
      h += '</tr>';
    }
  }
  if (!s.rows.length || !s.machines.length) h += `<tr><td colspan="${flatCols.length + (twoCols ? 2 : 1)}" class="meta">No ${s.machines.length ? 'codes' : 'machines'} configured yet: add them under <a href="#/config">Configuration</a>.</td></tr>`;
  else if (!rows.length) h += `<tr><td colspan="${flatCols.length + (twoCols ? 2 : 1)}" class="meta">Nothing matches the filter.</td></tr>`;
  const t = $('#matrix');
  t.innerHTML = h + '</tbody>';
  t.classList.toggle('compact', mv.compact);
  t.style.minWidth = mv.compact ? `${(twoCols ? 250 : 200) + 30 * flatCols.length}px` : `${(twoCols ? 340 : 260) + 190 * flatCols.length}px`;
  const stale = all.filter(c => c.state === 'stale' && (!filtering || pass(c)));
  $('#rchecked').textContent = remChecking.size ? `checking remotes: ${remCheckTotal - remChecking.size} of ${remCheckTotal}…`
    : s.remotes_checked ? `remotes checked ${ago(s.remotes_checked)}` : '';
  $('#build-stale').disabled = !stale.length;
  $('#build-stale').textContent = (filtering ? 'Update stale shown' : 'Update all stale') + (stale.length ? ` (${stale.length})` : '');
}
// the view's controls
document.addEventListener('click', ev => {
  const t = ev.target;
  const set = (k, v) => { mv[k] = v; saveMv(); renderMatrix(); };
  const a = t.closest('[data-mst]'); if (a) { newShown.clear(); return set('st', a.dataset.mst === mv.st ? 'all' : a.dataset.mst); }
  if (t.closest('[data-mclear]')) { newShown.clear(); mv.st = 'all'; mv.ms = []; mv.cs = []; $('#mq').value = ''; return set('q', ''); }
  const pk = t.closest('[data-mpick]');
  if (pk) {  // (a machine or code: in or out of those shown; all: none picked)
    const k = pk.dataset.mpick, n = pk.dataset.name;
    return set(k, !n ? [] : mv[k].includes(n) ? mv[k].filter(x => x !== n) : [...mv[k], n]);
  }
  const r = t.closest('[data-mrows]'); if (r) return set('rows', r.dataset.mrows);
  const cp = t.closest('[data-mcompact]'); if (cp) return set('compact', cp.dataset.mcompact === '1');
  const tg = t.closest('[data-toggle]');
  if (tg) { ev.stopPropagation(); mv.collapsed[tg.dataset.toggle] = !mv.collapsed[tg.dataset.toggle]; if (!mv.collapsed[tg.dataset.toggle]) delete mv.collapsed[tg.dataset.toggle]; saveMv(); return renderMatrix(); }
  const f = t.closest('#matrix [data-focus]');
  if (f) { ev.preventDefault(); ev.stopPropagation(); $('#mq').value = f.dataset.focus; return set('q', f.dataset.focus); }
}, true);
document.addEventListener('input', ev => {  // (a description: its Markdown as it will look, below it)
  if (!ev.target.matches || !ev.target.matches('textarea[data-md]')) return;
  const pv = ev.target.nextElementSibling; if (pv && pv.classList.contains('mdprev')) pv.innerHTML = mdHtml(ev.target.value);
});
document.addEventListener('input', ev => { if (ev.target.id === 'mq') { mv.q = ev.target.value; saveMv(); renderMatrix(); } });
$('#mq').value = mv.q;

function renderRecent() {
  $('#recent').innerHTML = '<tr><th>#</th><th>state</th><th>what</th><th>commit</th><th>when</th><th>took</th><th></th></tr>' +
    (state.builds.map(b => `<tr data-id="${b.id}" data-code="${esc(b.code)}" data-machine="${esc(b.machine)}" data-variant="${esc(b.variant)}">
      <td>${b.id}</td><td>${badge(b.state)}</td><td>${esc(b.code)}@${esc(b.machine)}${b.variant !== 'default' ? ':' + esc(b.variant) : ''}<span class="meta"> · ${kindOf(b)}${b.kind === 'test' && b.tests_of ? ' of ' + b.tests_of : ''}</span></td>
      <td class="mono">${shaText(b)} ${warnChip(b)} ${testChip(b.tests && {...b.tests})}</td><td>${ago(b.finished || b.started || b.queued)}</td><td>${dur(b)}${b.progress ? ` <span style="color:var(--run)">${esc(progText(b.progress))}</span>` : ''}${b.progress && b.progress.mem ? ' · ' + memText(b.progress) : b.peak_mem ? ` <span class="meta" title="the most memory its processes used at once">· peak ${fmtMem(b.peak_mem)}</span>` : ''}</td>
      <td class="meta">${esc(b.error || '')}</td></tr>`).join('') || '<tr><td class="meta" colspan="7">No builds yet.</td></tr>');
}

function renderConns() {
  const cs = state.connections;
  $('#conns').innerHTML = Object.entries(cs).map(([n, c]) =>
    `<span class="conn" data-m="${esc(n)}" title="${esc(c.error || c.state)}"><span class="dot ${c.state}"></span>${esc(n)}</span>`).join('');
  if (app.popFor) renderPop();
}

function renderPop() {
  const c = state.connections[app.popFor];
  if (!c) { $('#pop').innerHTML = ''; app.popFor = null; return; }
  $('#pop').innerHTML = `<div class="pop"><div class="row"><b>${esc(app.popFor)}</b><span class="meta">${esc(c.host)}</span>${badge(c.state)}
    <span style="margin-left:auto"><button class="small" data-close>✕</button></span></div>
    ${c.error ? `<pre class="meta">${esc(c.error)}</pre>` : ''}${c.poll_error ? `<pre class="meta">following builds: ${esc(c.poll_error)}</pre>` : ''}
    <p class="meta">${c.ok_at ? `last call worked ${ago(c.ok_at)}. ` : ''}ssh runs without prompts. For a password or MFA, connect in a terminal:</p>
    <div class="row" style="align-items:center;gap:6px"><pre style="margin:0;flex:1">shipyard connect ${esc(app.popFor)}</pre><button class="small" data-copy="${esc('shipyard connect ' + app.popFor)}" title="Copy the command, to paste it into a terminal">Copy</button></div>
    <div class="row"><button data-act="connect">Connect</button><button data-act="reconnect">Reconnect</button><button data-act="disconnect">Disconnect</button></div></div>`;
}

// --- detail of a cell ---------------------------------------------------------------------------------
async function loadCell() {
  if (!app.sel) return;
  let next;
  const asked = q(app.sel);  // (another cell chosen meanwhile, e.g. #/build/ID: this answer is not its)
  try { next = await api('/api/cell?' + asked); } catch (e) { next = {error: e.message, builds: [], cell: null}; }
  if (next.cell && next.cell.instances) {
    try { next.instances = (await api('/api/instances?' + asked)).instances; } catch (e) { next.instances = []; }
  }
  if (!app.sel || q(app.sel) !== asked) return;
  const same = app.cellData && $('#detail .detail') && JSON.stringify(next) === JSON.stringify({...app.cellData, full: undefined});
  if (app.cellData && app.cellData.full) next.full = app.cellData.full;
  app.cellData = next;
  if (settle()) renderMatrix();
  else if (same && app.shownBuild !== null) { if (app.tab === 'log') pollLog(); return; }  // (nothing of this cell changed: no redraw)
  if (app.shownBuild === null || !app.cellData.builds.some(b => b.id === app.shownBuild)) {
    const b = app.cellData.builds.find(x => x.state === 'running' || x.state === 'starting') || app.cellData.builds[0];  // (rather what runs than what waits)
    if (b && b.id !== app.shownBuild) { app.shownBuild = b.id; resetLog(); }
  }
  renderDetail();
}

// ANSI escape sequences: SGR (colors, bold, ...) as spans, everything else (erase line, cursor, OSC) dropped.
// The state carries over lines and chunks of the same log (ansiState, reset with the log).
const ANSI = /\x1b\[([0-9;:?]*)([@-~])|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b[()][A-Za-z0-9]|\x1b[=>78DEHMc]/g;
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
function fmtLog(text) {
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

function renderDetail() {
  if (!app.sel) { $('#detail').innerHTML = ''; return; }
  const d = app.cellData || {builds: []}, c = d.cell;
  const b = d.builds.find(x => x.id === app.shownBuild);
  // the build whose warnings and errors count: for a test run (nothing compiled) the build it tested
  const wb = b && b.kind === 'test' && b.tests_of
    ? d.builds.find(x => x.id === b.tests_of) || {id: b.tests_of, state: 'done', kind: 'build'} : b;
  const active = d.builds.filter(x => ACTIVE.includes(x.state));
  // the job buttons: with jobs of it queued or running, a click queues one more after them (they run in order);
  // a stage that cannot run says why; the one clicked pulses until its job shows
  const ck = cellKey(app.sel), pb = pend.get('build:' + ck);
  const bbtn = (name, cls, title, label, why) => `<button class="${cls}${pb && pb.btn === name ? ' busy' : ''}" data-do="${name}"
    title="${esc(why || title)}${active.length && !why ? ' (queued after the jobs before it)' : ''}" ${pb || why ? 'disabled' : ''}>${label}</button>`;
  const why = k => c && c.stages ? c.stages[k] : 'loading';
  const pane = paneNow();
  const keepScroll = $('#logpre') && app.tab === 'log' && shownPane === pane ? $('#logpre').scrollTop : null;
  let body = '';
  if (app.tab === 'log' && b && logLoading) {
    const where = b.state === 'running' ? ` from ${esc(app.sel.machine)}` : '';
    const prog = logLoading.size ? ` · ${fmtBytes(logOffset)} of ${fmtBytes(logLoading.size)}` : '';
    body = `<div class="segs loading">${PANES.map(([, l]) => `<a class="empty">${l}</a>`).join('')}</div>
      <pre class="log loadlog"><span class="pulse">Loading the log of ${kindOf(b)} ${b.id}${where}…${prog}</span></pre>`;
  } else if (app.tab === 'log') {
    const label = (p, l) => {
      const note = p === 'configure' && !logHtml.configure.trim() ? (logNote || (b && b.configured === 'skipped' ? 'skipped' : '')) : '';
      const src = partSource(p), other = src !== null && src !== b.id, old = outdated(p, src);
      const empty = !logHtml[p].trim() && !note && !other;
      const tip = p === logPhase && b && ACTIVE.includes(b.state) ? 'running now'
        : (other ? `from ${kindOf(d.builds.find(x => x.id === src))} ${src}` : '') + (old ? `${other ? '; ' : ''}not up to date: ${oldText(old)}` : '');
      return `<a class="${pane === p ? 'on' : ''}${empty ? ' empty' : ''}${old ? ' old' : ''}" data-pane="${p}" title="${esc(tip)}">${l}${other ? ` <span class="meta">· ${src}</span>` : note ? ` <span class="meta">(${note})</span>` : ''}${old ? ' <span class="oldmark">⚠</span>' : ''}${p === logPhase && b && ACTIVE.includes(b.state) ? ' <span class="live">●</span>' : ''}</a>`;
    };
    // the part shown: this job's, or the version of another job (the last one that ran it, or the one chosen)
    const src = partSource(pane), srcJob = d.builds.find(x => x.id === src), vers = partVersions(pane);
    let text = logHtml[pane], from = '';
    if (src !== null && src !== b.id) {
      const o = otherLogs[src + ':' + pane];
      if (!o || o.size === null || o.busy) { loadOther(src, pane); text = `<span class="pulse">Loading the ${pane} part of ${kindOf(srcJob)} ${src}…</span>`; }
      else text = o.error ? `<span class="cellerr">${esc(o.error)}</span>` : o.html;
      from = `${kindOf(srcJob)} ${src}, ${ago(srcJob.finished || srcJob.started)}` + (partVer[pane] ? '' : ` — ${kindOf(b)} ${b.id} did not run this part${pane === 'configure' && b.configured === 'skipped' ? ' (nothing had changed)' : ''}`);
    }
    const old = outdated(pane, src);
    const oldNote = old ? `<div class="partold">⚠ Not up to date: ${esc(oldText(old))}, so this ${pane} part ${pane === 'test' ? 'did not test' : 'did not run on'} what is there now. ${pane === 'build' ? 'Build' : pane === 'install' ? 'Install' : pane === 'test' ? 'Test' : 'Configure'} (or Update) runs it again.</div>` : '';
    const verSel = vers.length > 1 || (src !== null && src !== b.id)
      ? `<div class="partver meta">${from ? `<span>${esc(from)}</span>` : `<span>this ${kindOf(b)}'s</span>`}
          <select data-partver="${pane}" title="the ${pane} part of other jobs">${vers.map(x => `<option value="${x.id}" ${x.id === src ? 'selected' : ''}>${kindOf(x)} ${x.id} · ${ago(x.finished || x.started || x.queued)}${x.id === b.id ? ' (this one)' : ''}</option>`).join('')}</select></div>` : '';
    const failed = b && b.tests && b.tests.failed_tests && b.tests.failed_tests.length && pane === 'test'
      ? `<div class="cellerr" style="margin-bottom:6px">failed: ${b.tests.failed_tests.map(f => `<code>${esc(f.name)}</code> (${esc(f.why)})`).join(', ')}</div>` : '';
    body = b ? `<div class="segs">${PANES.map(([p, l]) => label(p, l)).join('')}</div>${failed}${verSel}${oldNote}
      <div class="logbox">${logOptsHtml()}<pre class="${logPreCls()}" id="logpre" data-logv>${text ? logChunks(text) : (pane === 'configure' && (logNote || b.configured === 'skipped') ? '<span class="meta">The configure step did not run: ' + (logNote === 'none' ? 'the code has none.' : 'nothing had changed since the last one (Configure runs it anyway).') + '</span>' : '')}</pre></div>`
      : '<p class="meta">Never built.</p>';
  }
  else if (['env', 'configure', 'build', 'install', 'test'].includes(app.tab)) {
    const rec = b && b.id ? (d.full && d.full.id === b.id ? d.full : null) : null;
    const k = app.tab + '_sh', file = app.tab + '.sh';
    const text = rec ? rec[k] : d.preview ? d.preview[k] : '';
    const ran = rec && app.tab === 'configure' && rec.configure_sh ? ({ran: ' It ran in this build.', skipped: ' It was skipped in this build (nothing had changed since the last one).'}[rec.configured] || '') : '';
    body = (rec ? `<p class="meta">as used by build ${rec.id}${rec.wrapper ? `, run inside <code>${esc(rec.wrapper)}</code>` : ''}; written next to the build as <code>${file}</code>.${ran}</p>`
                : `<p class="meta">as the next build would run it${d.preview && d.preview.wrapper ? `, inside <code>${esc(d.preview.wrapper)}</code>` : ''}</p>`)
      + (d.error && !rec ? `<div class="banner err">${esc(d.error)}</div>` : '')
      + (['configure', 'install', 'test'].includes(app.tab) && !text && !(d.error && !rec)
         ? `<p class="meta">${{configure: 'No configure step (a code without one, e.g. plain make, builds right away).', install: 'No install step.',
                              test: rec ? 'This build did not run tests.' : 'No test step.'}[app.tab]}</p>` : scriptView(text || ''));
    if (b && (!d.full || d.full.id !== b.id)) loadFull(b.id);
  } else if (app.tab === 'conflog') {
    body = b ? confLogHtml(b) : '<p class="meta">Never built.</p>';
  } else if (app.tab === 'why') {
    body = d.error ? `<div class="banner err">${esc(d.error)}</div>`
      : d.preview && d.preview.explain ? `<p class="meta">How the commands of the next build come about, with the configuration as it is now (edit it under Config: the code's <b>Commands</b> shows them as you type)</p>` + explainHtml(d.preview.explain, {code: app.sel.code, cell: true}) : '';
  } else if (app.tab === 'warn') {
    body = b ? diagParts(b) : '<p class="meta">Never built.</p>';
  } else if (app.tab === 'next') {
    body = d.error ? `<div class="banner err">${esc(d.error)}</div>` : `<p class="meta">env.sh</p>${scriptView(d.preview.env_sh)}${d.preview.configure_sh ? `<p class="meta">configure.sh (runs when it, the environment or the wrapper changed since the last one, or with Configure)</p>${scriptView(d.preview.configure_sh)}` : ''}<p class="meta">build.sh</p>${scriptView(d.preview.build_sh)}`
      + (d.preview.install_sh ? `<p class="meta">install.sh</p>${scriptView(d.preview.install_sh)}` : '')
      + (d.preview.test_sh ? `<p class="meta">test.sh (with Test, or on every update with test on build${d.preview.test_wrapper ? `; inside <code>${esc(d.preview.test_wrapper)}</code>` : ''})</p>${scriptView(d.preview.test_sh)}` : '');
  } else if (app.tab === 'fp') {
    const rec = d.full && b && d.full.id === b.id ? d.full : null;
    if (b && !rec) loadFull(b.id);
    const chk = c && c.check;
    body = `<p class="meta">What build ${b ? b.id : '–'} was made with (after loading its environment). <b>Check</b> compares it with the machine now.</p>
      ${chk ? `<p>${chk.diff ? badge('stale') + ' the environment changed' : badge('up to date') + ' the environment is the same'} <span class="meta">(checked ${ago(chk.at)})</span></p>
        ${chk.diff ? `<pre class="diff">${chk.diff.split('\n').map(l => `<span class="${l[0] === '+' ? 'add' : 'del'}">${esc(l)}</span>`).join('\n')}</pre><p></p>` : ''}` : ''}
      <pre>${esc(rec ? rec.fingerprint || '(none recorded)' : '')}</pre>`;
  }
  if (b && (!d.full || d.full.id !== b.id)) loadFull(b.id);  // (what it was built against, made from: on every tab)
  const deps = (d.full && b && d.full.id === b.id && Object.keys(d.full.deps || {}).length
    ? `<div class="meta">built against ${Object.entries(d.full.deps).map(([k, v]) => `${esc(k)} (build ${v})`).join(', ')}</div>` : '')
    + (d.full && b && d.full.id === b.id && (d.full.settings || []).length
    ? `<div class="meta" title="The settings (configuration) it was made from: each a version in its history">made from ${d.full.settings.map(s => versionRef(s, `${{code: 'code', machine: 'machine', needs: 'needs'}[s.role]} ${s.shown}`)).join(', ')}</div>` : '');
  const fo = document.activeElement && ['bt-target', 'ts-target', 'xc-filter'].includes(document.activeElement.id) ? document.activeElement : null;  // (typing a target: kept)
  const foId = fo && fo.id;
  const foSel = fo ? [fo.selectionStart, fo.selectionEnd] : null;
  $('#detail').innerHTML = `<div class="detail">
    <div class="row"><h3>${ico('code', 'code')}${esc(app.sel.code)}<span class="dsep">@</span>${ico(app.sel.machine.includes('%') ? 'env' : 'machine', 'machine')}${esc(app.sel.machine)}${app.sel.variant !== 'default' ? `<span class="dsep">:</span>${ico('variant', 'variant')}${esc(app.sel.variant)}` : ''}</h3>${c ? buildBadge(c.state, app.sel.code, app.sel.machine, app.sel.variant, c.reasons) : ''}${c && c.partial ? `<span class="partchip" title="build ${c.partial.id} (${esc(ago(c.partial.finished))}) built only these targets${c.ok ? `, after build ${c.ok.id} of all` : '; nothing else is built'}: a test run tests the build directory as it is; Update builds all"><span class="mono">${esc(c.partial.target)}</span> built only</span>` : ''}
      ${c && c.reasons.length ? `<span class="reasons">${c.reasons.map(esc).join(', ')}</span>` : ''}
      <span style="margin-left:auto" class="row">
        ${bbtn('update', 'primary', 'Update: ' + (c && c.plan ? c.plan : 'what is needed'), stageLabel('update', 'Update'), c && c.stages ? c.stages.update : null)}
        <span class="stages">${bbtn('configure', '', 'Configure: run the configure step (even if nothing changed), nothing else', stageLabel('configure', 'Configure', 'configure'), why('configure'))}${bbtn('compile', '', 'Build: run the build step only (no configure, no install, not the codes it needs), with the code as it is now', stageLabel('compile', 'Build', 'build'), why('compile'))}${bbtn('install', '', 'Install: run the install step only, of what is built', stageLabel('install', 'Install', 'install'), why('install'))}${bbtn('test', '', 'Test: run the tests against what is built (nothing rebuilt)', stageLabel('test', 'Test', 'test'), why('test'))}${bbtn('clean', '', "Clean: remove the build directory (and untracked files in shipyard's checkout); the install prefix too, if you choose", stageLabel('clean', 'Clean'), why('clean'))}</span>
        <button data-do="check" class="${pend.has('check:' + ck) ? 'busy' : ''}" ${pend.has('check:' + ck) ? 'disabled' : ''} title="Compare the environment on the machine now with the one of the last build">${pend.has('check:' + ck) ? 'Checking…' : 'Check environment'}</button>
        ${active.length || pend.has('cancel:' + ck) ? `<button data-do="cancel" class="${pend.has('cancel:' + ck) ? 'busy' : ''}" ${pend.has('cancel:' + ck) ? 'disabled' : ''}>${pend.has('cancel:' + ck) ? 'Cancelling…' : `Cancel${active.length > 1 ? ' all' : ''}`}</button>` : ''}
        ${(mc => mc && lastDone(mc) ? `<button data-do="unread" title="Mark it as unread: new again (yellow in the matrix) until you click it; closes it">Mark as unread</button>` : '')(matrixCell(app.sel))}
        <button data-do="close">✕</button></span></div>
    ${c && c.local && !c.local.error ? `<div class="meta">${c.local.checked_out === false ? (c.local.sha.startsWith(c.local.branch) ? 'commit' : 'branch ' + esc(c.local.branch)) + ' of the local clone' : c.local.current ? 'current state of the local clone' : 'local clone'}: <span class="mono">${shaText(c.local)}</span> — ${esc(c.local.subject)}</div>` : ''}
    ${remoteDetail(d.remote)}
    ${active.length ? `<div class="queue">jobs: ${active.slice().sort((x, y) => x.id - y.id).map(x => `<span class="kind">${kindOf(x)}</span> ${x.id} (${esc(x.state)})`).join(' → ')}</div>` : ''}
    ${b ? `<div class="meta">${b.kind === 'test' ? `test run ${b.id} (of build ${b.tests_of || '…'})${b.target ? ` of <b class="mono">${esc(b.target)}</b> only` : ''}` : b.target ? `${KIND[b.kind || 'build']} ${b.id} of <b class="mono">${esc(b.target)}</b> only` : `${kindOf(b)} ${b.id}`}: ${badge(b.state)}${b.tests ? ' ' + testChip(b.tests) : ''} <span class="mono">${shaText(b)}</span> — ${esc(b.subject || '')} · ${ago(b.finished || b.started || b.queued)}${b.started ? ' · took ' + dur(b) : ''}${b.node ? ' · on ' + esc(b.node) : ''}${b.clean ? ' · clean first' : ''}${warnChip(wb, true) ? ' · ' + warnChip(wb, true) + (wb !== b ? ` <span class="meta">(build ${wb.id})</span>` : '') : ''}${b.peak_mem && b.state !== 'running' ? ` · peak memory ${fmtMem(b.peak_mem)}` : ''}${b.configured ? ` · configure ${b.configured === 'ran' ? 'ran' + (b.reconfigure ? ' (asked for)' : '') : 'skipped'}` : ''}${b.error ? ' · ' + esc(b.error) : ''}</div>` : ''}
    ${deps}
    ${instancesHtml(d.instances)}
    ${c && c.layers ? `<div class="meta layers" title="the settings of this build, least specific first: the later ones win">settings: ${c.layers.map(n => `<a class="ly${n.startsWith('by ') ? ' by' : ''}" href="#/config/codes/${esc(app.sel.code)}">${esc(n)}</a>`).join('→')}</div>` : ''}
    ${restrictHtml(d.preview)}
    ${btRow(c)}
    ${targetRow(d, why('compile'), pb)}
    ${testRow(d, why('test'), pb)}
    ${b && b.state === 'running' && b.progress ? `<div class="prog">${progBar(b.progress)}<div class="row"><b style="color:var(--run);font-size:13px">${esc(progText(b.progress))}</b>
      <span class="step" style="flex:1;min-width:0">${esc(b.progress.step || '')}</span></div>
      ${b.progress.mem ? `<div class="meta">memory ${memText(b.progress, true)}</div>` : ''}</div>` : ''}
    ${d.preview && d.preview.requires_env && d.preview.requires_env.length ? `<div class="meta">requires the environment variables ${d.preview.requires_env.map(v => `<code>${esc(v)}</code>`).join(' ')}${c && c.missing && c.missing.length ? ` — <span class="cellerr">not set on ${esc(app.sel.machine)}: ${c.missing.map(esc).join(', ')}</span> (set them in the env of the machine or of the code)` : ''}</div>` : ''}
    <div class="cols"><div>
      <div class="tabs">${[['log', 'Log'], ['env', 'env.sh'], ['configure', 'configure.sh'], ['build', 'build.sh'], ['install', 'install.sh'], ['test', 'test.sh'], ...(d.builds.some(x => x.config_log) ? [['conflog', 'config.log']] : []), ['why', 'Commands'], ['warn', 'Warnings & errors' + warnTabCount(b, wb)], ['fp', 'Environment'], ['next', 'Next build']].map(([k, l]) => `<a class="${app.tab === k ? 'on' : ''}" data-tab="${k}">${l}</a>`).join('')}
</div>
      ${body}</div>
      <div><div class="tabs"><a class="on">History</a></div><div class="hist">${d.builds.map(x => `<div data-b="${x.id}" class="${x.id === app.shownBuild ? 'on' : ''}">
        <b>${x.id}</b>${badge(x.state)}<span class="meta">${kindOf(x)}</span>${x.tests ? testChip(x.tests) : ''}<span class="mono">${x.sha ? x.sha.slice(0, 8) : ''}${x.dirty ? '+' : ''}</span><span class="meta">${ago(x.finished || x.started || x.queued)}</span></div>`).join('') || '<span class="meta">none</span>'}</div></div>
    </div></div>`;
  if (foSel && $('#' + foId)) { $('#' + foId).focus(); $('#' + foId).setSelectionRange(...foSel); }
  if (combo) comboRender();  // (an open list stays open)
  const pre = $('#logpre');
  lnWidth(pre);
  if (pre) pre.scrollTop = keepScroll !== null ? keepScroll : autoScroll ? pre.scrollHeight : 0;
  shownPane = app.tab === 'log' ? pane : null;
  if (app.tab === 'log' && b) pollLog();
}

// The config.log of a build's configure step (autotools: what configure tried, and why it failed), or of the last
// build before it with one (its configure skipped); fetched once per build. confLogs: {build id: {busy, out, error}}
const confLogs = {};
// what an update builds only (the code's targets, a layer's), where that comes from, and its install step
function restrictHtml(p) {
  const r = p && p.restrict;
  if (!r || !r.targets || r.targets_from !== 'layer') return '';
  return `<div class="meta">builds only <b class="mono">${r.targets.map(esc).join(' ')}</b> <span title="the most specific table that says (build only these targets)">(<code>${esc(r.targets_table)}.targets</code>)</span>: ${r.install_target ? 'then its install target' : 'no install step (runs use the build directory, <code>{build}</code>)'}</div>`;
}
function confLogHtml(b) {
  const c = confLogs[b.id];
  if (!c) {
    confLogs[b.id] = {busy: true};
    api(`/api/build/${b.id}/config_log`).then(out => { confLogs[b.id] = {out}; }, e => { confLogs[b.id] = {error: e.message}; })
      .then(() => { if (app.tab === 'conflog' && app.shownBuild === b.id) { renderDetail(); const p = $('#conflog'); if (p) { p.scrollTop = p.scrollHeight; requestAnimationFrame(() => { p.scrollTop = p.scrollHeight; }); } } });  // (again once drawn: its blocks' heights were estimates)
  }
  if (!c || c.busy) return `<p class="meta pulse">Loading the config.log of ${kindOf(b)} ${b.id}…</p>`;
  if (c.error) return `<div class="banner err">${esc(c.error)}</div>`;
  const o = c.out;
  if (!o.build) return `<p class="meta">No config.log: ${kindOf(b)} ${b.id} ${b.configured === 'skipped' ? 'skipped its configure step, and no build before it kept one' : b.configured === 'ran' ? 'ran a configure step that wrote none (not autotools?)' : 'did not run a configure step'}.</p>`;
  // (red: why configure stopped; its other errors are mostly checks that are meant to fail, e.g. gcc -V)
  const errs = o.text.split('\n').filter(l => /^configure:(\d+:)? error/.test(l)).length;
  const lines = esc(o.text).split('\n').map(l => /^configure:(\d+:)? error/.test(l) ? `<b class="cellerr">${l}</b>` : /^## [-A-Za-z ]+ ##$/.test(l) || /^-{4,}/.test(l) ? `<span class="meta">${l}</span>` : l).join('\n');
  return `<p class="meta">The <code>config.log</code> of ${o.build === b.id ? `this ${kindOf(b)}'s configure step` : `the configure step of build ${o.build} (${kindOf(b)} ${b.id} did not run one: the build directory is as that one configured it)`}: what configure tried, each check with the command and what it printed (errors of checks are often meant: a check that fails)${errs ? `; <span class="cellerr">why it stopped</span> in red, at its end` : ''}. ${fmtBytes(o.size)}${o.cut ? ' (only its end: it is longer)' : ''}; shown from its end.</p>
    ${textView(lines, 'id="conflog" style="max-height:60vh;overflow:auto"')}`;
}
// The Warnings tab, like the log: by part (prep, configure, build, install, test), each part from the job that ran
// it last (partSource, the same versions as the log's); errors first, then warnings (new ones first), filtered by flag.
let diagCache = {}, diagFlag = null, diagFlagPart = null;
function diagOf(id) {  // the diagnostics of a finished job (loaded once)
  if (!(id in diagCache)) {
    diagCache[id] = null;
    api(`/api/build/${id}/diagnostics`).then(d => { diagCache[id] = d; renderDetail(); }).catch(e => { delete diagCache[id]; toast(e.message); });
  }
  return diagCache[id];
}
// [warnings, errors] of a part, from the builds list (null: not known yet)
function partCounts(p) {
  const src = partSource(p), j = src !== null && app.cellData ? app.cellData.builds.find(x => x.id === src) : null;
  if (!j || ACTIVE.includes(j.state)) return null;
  const d = diagCache[j.id];
  if (d && d.parts) return d.parts[p] || [0, 0];
  return j.diag_parts ? j.diag_parts[p] || [0, 0] : null;
}
function warnTabCount(b, wb) {
  if (!b) return '';
  const cs = PANES.map(([p]) => partSource(p) === null ? [0, 0] : partCounts(p));
  let w, e;
  if (cs.every(x => x)) { w = cs.reduce((a, x) => a + x[0], 0); e = cs.reduce((a, x) => a + x[1], 0); }
  else if (wb && wb.warnings != null) { w = wb.warnings; e = wb.errors; }
  else return '';
  return ` (${w}${e ? ` · <span class="tab-err">${e}</span>` : ''})`;
}
// the part shown first: the one chosen (also in the log), else one with errors, else the build, else one with any
function diagPane() {
  if (app.logPane) return app.logPane;
  const cs = Object.fromEntries(PANES.map(([p]) => [p, partCounts(p)]));
  return PANES.map(([p]) => p).find(p => cs[p] && cs[p][1]) || (cs.build && cs.build[0] ? 'build' : null)
    || PANES.map(([p]) => p).find(p => cs[p] && cs[p][0]) || 'build';
}
function diagParts(b) {
  const d = app.cellData, pane = diagPane();
  const segs = PANES.map(([p, l]) => {
    const src = partSource(p), other = src !== null && src !== b.id, old = outdated(p, src), n = partCounts(p);
    const tip = (other ? `from ${kindOf(d.builds.find(x => x.id === src))} ${src}` : '') + (old ? `${other ? '; ' : ''}not up to date: ${oldText(old)}` : '');
    const count = (n && n[0] ? ` <span class="wn" title="${n[0]} distinct warnings">${n[0]}</span>` : '') + (n && n[1] ? ` <span class="wn err" title="${n[1]} errors">${n[1]}</span>` : '');
    return `<a class="${pane === p ? 'on' : ''}${src === null || (n && !n[0] && !n[1]) ? ' empty' : ''}${old ? ' old' : ''}" data-pane="${p}" title="${esc(tip)}">${l}${other ? ` <span class="meta">· ${src}</span>` : ''}${count}${old ? ' <span class="oldmark">⚠</span>' : ''}</a>`;
  }).join('');
  const src = partSource(pane), srcJob = src !== null ? d.builds.find(x => x.id === src) : null, vers = partVersions(pane);
  const from = srcJob && src !== b.id ? `${kindOf(srcJob)} ${src}, ${ago(srcJob.finished || srcJob.started)}` + (partVer[pane] ? '' : ` — ${kindOf(b)} ${b.id} did not run this part`) : '';
  const verSel = vers.length > 1 || from
    ? `<div class="partver meta">${from ? `<span>${esc(from)}</span>` : `<span>this ${kindOf(b)}'s</span>`}
        <select data-partver="${pane}" title="the ${pane} part of other jobs">${vers.map(x => `<option value="${x.id}" ${x.id === src ? 'selected' : ''}>${kindOf(x)} ${x.id} · ${ago(x.finished || x.started || x.queued)}${x.id === b.id ? ' (this one)' : ''}</option>`).join('')}</select></div>` : '';
  const old = outdated(pane, src);
  const oldNote = old ? `<div class="partold">⚠ Not up to date: ${esc(oldText(old))}.</div>` : '';
  return `<div class="segs">${segs}</div>${verSel}${oldNote}` + (srcJob ? diagView(srcJob, pane) : `<p class="meta">No job ran the ${pane} part yet.</p>`);
}
function diagView(b, part) {
  if (ACTIVE.includes(b.state)) return `<p class="meta">Warnings and errors are counted when ${kindOf(b)} ${b.id} has ended (the badge shows the lines so far).</p>`;
  const d = diagOf(b.id);
  if (!d) return '<p class="meta">Loading…</p>';
  if (diagFlagPart !== part) { diagFlag = null; diagFlagPart = part; }
  const all = d.items.filter(x => (x.phase || 'build') === part);
  const cm = part === 'configure' && d.cmake_warnings ? `; ${d.cmake_warnings} CMake warnings (see the log)` : '';
  if (!all.length) return `<p class="meta">No compiler warnings or errors in the ${part} part of ${kindOf(b)} ${b.id}${cm}.</p>`;
  const flags = {};
  for (const x of all) if (x.kind === 'warning') flags[x.flag || '(no flag)'] = (flags[x.flag || '(no flag)'] || 0) + 1;
  const nw = all.filter(x => x.kind === 'warning').length, ne = all.length - nw, nn = all.filter(x => x.new).length;
  const items = all.filter(x => !diagFlag || (diagFlag === 'error' ? x.kind === 'error' : diagFlag === 'new' ? x.new : (x.flag || '(no flag)') === diagFlag && x.kind === 'warning'))
    .sort((a, c) => (a.kind !== 'error') - (c.kind !== 'error') || !!c.new - !!a.new || (a.file < c.file ? -1 : a.file > c.file) || (a.line || 0) - (c.line || 0));
  const chip = (k, label, n) => `<a data-dflag="${esc(k)}" class="${diagFlag === k ? 'on' : ''}">${esc(label)} ${n}</a>`;
  return `<div class="diag"><div class="meta">${nw} distinct warnings${nn ? `, ${nn} new since the last successful job that ran this part` : ''}, ${ne} errors${cm}</div>
    <div class="flags">${diagFlag ? '<a data-dflag="">all</a>' : ''}${ne ? chip('error', 'errors', ne) : ''}${nn ? chip('new', 'new', nn) : ''}
      ${Object.entries(flags).sort((a, c) => c[1] - a[1]).map(([f, n]) => chip(f, f, n)).join('')}</div>
    <table><tr><th></th><th>where · message</th></tr>${items.slice(0, 500).map(x => `<tr class="${x.kind}"><td>${x.kind === 'error' ? '<span class="wn err">error</span>' : x.new ? '<span class="wn">new</span>' : ''}</td>
      <td><div class="loc">${esc(x.file)}${x.line ? ':' + x.line : ''}${x.col ? ':' + x.col : ''}${x.n > 1 ? ` · ×${x.n}` : ''}</div><div class="msg">${esc(x.msg)}</div></td></tr>`).join('')}</table>
    ${items.length > 500 ? `<p class="meta">… and ${items.length - 500} more (shipyard warnings ${b.id} -p ${part})</p>` : ''}</div>`;
}
document.addEventListener('click', ev => {
  const f = ev.target.closest('[data-dflag]');
  if (f) { diagFlag = f.dataset.dflag || null; renderDetail(); }
});

// the build type (set in the configuration: build_type), and an error if no command uses it
// Build of some targets only (the code's build_target command, in the same build directory): a field with the
// targets found (those its configuration names, the rules of its Makefiles, its CMake targets) that also takes any name
let targetText = {};  // per cell (cellKey): what is typed in
function targetRow(d, whyNot, pb) {
  const p = d.preview;
  if (!app.sel || !p) return '';
  const t = p.targets || {}, seen = new Set(), opts = [], ls = p.listing || {};
  for (const [list, label] of [[t.configured, 'its configuration'], [ls.targets, 'build directory'], [t.make, 'Makefile'], [t.cmake, 'CMake files']])
    for (const x of list || []) if (!seen.has(x)) { seen.add(x); opts.push([x, label]); }
  const edit = `<a href="#/config/codes/${esc(app.sel.code)}">edit</a>`;
  if (!p.build_target)
    return `<div class="btrow meta">To build single targets, give ${esc(app.sel.code)} a <code>build_target</code> command with <code>{build_target}</code> (e.g. <code>make -j {jobs} {build_target}</code>, <code>cmake --build {build} --target {build_target}</code>; ${edit})${opts.length ? ` — ${opts.length} targets found` : ''}</div>`;
  const val = targetText[cellKey(app.sel)] || '';
  return `<div class="btrow"><span title="Build only these targets (separated by spaces) with the code's build_target command, in the same build directory: no configure, no install, not the codes it needs; the build stays as it was">build only</span>
    ${comboHtml('bt-target', val, opts, opts.length ? 'pick or type targets' : 'type a target', true)}
    <button data-do="compile-target" ${!val.trim() || pb || whyNot ? 'disabled' : ''} title="${esc(whyNot || 'Build these targets only')}">Build target</button>
    ${listHtml(p, 'targets')}</div>`;
}
// A test run of one test only (the code's test_target command, {test_target} a name or regex): the tests offered
// are the code's test_targets, the tests that failed in the last run, and the CTest tests of the clone
let testText = {};  // per cell (cellKey): what is typed in
function testRow(d, whyNot, pb) {
  const p = d.preview;
  if (!app.sel || !p || !p.test_sh) return '';
  const t = p.tests || {}, seen = new Set(), opts = [], ls = p.listing || {};
  for (const [list, label] of [[t.configured, 'tests'], [t.failed, 'failed last time'], [ls.tests, 'build directory'], [t.ctest, 'CMake files']])
    for (const x of list || []) if (!seen.has(x)) { seen.add(x); opts.push([x, label]); }
  if (!p.test_target)
    return `<div class="btrow meta">To run single tests, give ${esc(app.sel.code)} a <code>test_target</code> command with <code>{test_target}</code> (e.g. <code>ctest --test-dir {build} --output-on-failure -R {test_target}</code>; <a href="#/config/codes/${esc(app.sel.code)}">edit</a>)${opts.length ? ` — ${opts.length} tests found` : ''}</div>`;
  const val = testText[cellKey(app.sel)] || '';
  return `<div class="btrow"><span title="Run only this test (a name or a regex, as the code's test_target command takes it) against what is built; its result is not the build's">test only</span>
    ${comboHtml('ts-target', val, opts, 'pick a test, or type a name or regex')}
    <button data-do="test-target" ${!val.trim() || pb || whyNot ? 'disabled' : ''} title="${esc(whyNot || 'Run this test only')}">Run test</button>
    ${listHtml(p, 'tests')}</div>`;
}
// Where the names come from: the code's list_targets / list_tests, run in the build directory (after each build of
// all, and with List), else only what the sources show
function listHtml(p, kind) {
  const ls = p.listing, cmd = 'list_' + kind, edit = `<a href="#/config/codes/${esc(app.sel.code)}">edit</a>`;
  const busy = pend.has('list:' + cellKey(app.sel));
  if (!(p.lists || []).includes(kind))
    return `<span class="meta">from the sources only; for the ${kind} of the build, give ${esc(app.sel.code)} a <code>${cmd}</code> command (e.g. <code>${kind === 'tests' ? 'ctest --test-dir {build} -N' : 'cmake --build {build} --target help'}</code>; ${edit})</span>`;
  const n = ls && ls[kind] ? ls[kind].length : null;
  return `<button class="small${busy ? ' busy' : ''}" data-do="list-names" ${busy ? 'disabled' : ''} title="Run list_targets and list_tests in the build directory on ${esc(app.sel.machine)} now (they also run after every build and configure)">${busy ? 'Listing…' : 'List'}</button>
    <span class="meta">${n !== null ? `${n} ${kind} in the build directory (${ago(ls.at)})` : ls ? `${cmd} not run yet` : 'not listed yet'}${ls && ls.error ? ` — <span class="cellerr">${esc(ls.error)}</span>` : ''}</span>`;
}
// A combo box: a text field (any text) with a list of suggestions [[name, group], ...] that opens with ▾, ↓ or
// typing, filters by what is typed (multi: by the last word, and picking replaces that word), and is picked with
// a click, or ↑ ↓ and Enter; Esc closes it. The page re-renders often: its state (combo) survives that.
const comboOpts = {};
let combo = null;  // {id, hi}: the open list
// o: attrs (more attributes of the field, e.g. data-s="build_target"), cls (its class), full (as wide as its place),
// width (of the field), title, pick (value, field) => …: what a pick does instead of filling the field (e.g. add a value),
// none: what the list says when it has nothing to offer, paths: its group headings are file names (kept as written).
function comboHtml(id, val, opts, ph, multi = false, o = {}) {
  comboOpts[id] = {opts, multi, pick: o.pick, none: o.none, paths: o.paths};
  return `<span class="combo${o.full ? ' full' : ''}"><input type="text" id="${id}" ${o.attrs || ''} class="${o.cls || 'mono'}" value="${esc(val)}" placeholder="${esc(ph)}" spellcheck="false" autocomplete="off" role="combobox" aria-expanded="false"${o.title ? ` title="${esc(o.title)}"` : ''}${o.width ? ` style="width:${o.width}"` : ''}>`
    + (n => `<button class="combo-btn" data-combo-btn="${id}" tabindex="-1" title="${n} suggestions" ${n ? '' : 'disabled'}>▾</button>`)(typeof opts === 'function' ? 1 : opts.length)
    + `<div class="combo-pop" data-combo-pop="${id}" hidden></div></span>`;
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
const COMBO_MAX = 300;
function comboRender() {
  if (!combo) return;
  const pop = $(`[data-combo-pop="${combo.id}"]`), inp = $('#' + combo.id);
  if (!pop || !inp) { combo = null; return; }
  const all = comboMatches(combo.id), hits = all.slice(0, COMBO_MAX), q = combo.all ? '' : comboWord(combo.id).toLowerCase();
  combo.hi = Math.min(combo.hi, hits.length - 1);
  const mark = x => { const i = q ? x.toLowerCase().indexOf(q) : -1; return i < 0 ? esc(x) : esc(x.slice(0, i)) + '<b>' + esc(x.slice(i, i + q.length)) + '</b>' + esc(x.slice(i + q.length)); };
  let html = '', group = null;
  hits.forEach(([x, g, hint], i) => {  // (hint: shown faint after it, e.g. a column's first value)
    if (g !== group && !q) { group = g; html += `<div class="cg${comboOpts[combo.id].paths ? ' path' : ''}">${esc(g)}</div>`; }
    html += `<div class="co${i === combo.hi ? ' hi' : ''}" data-combo-i="${i}" title="${esc(x)} (${esc(g)})">${mark(x)}${hint ? ` <span class="chint">${esc(hint)}</span>` : ''}</div>`;
  });
  if (all.length > hits.length) html += `<div class="cmore">${all.length - hits.length} more: type to narrow</div>`;
  const none = comboOpts[combo.id].none;
  if (!hits.length && none && !comboList(combo.id).length) html += `<div class="cnone">${esc(none)}</div>`;
  else if (!hits.length) html += `<div class="cnone">no suggestion matches${q ? ` <code>${esc(q)}</code>` : ''}: Enter takes the text as it is</div>`;
  pop.innerHTML = html; pop.hidden = false; inp.setAttribute('aria-expanded', 'true'); combo.pop = pop;
  const h = pop.querySelector('.co.hi');
  if (h) h.scrollIntoView({block: 'nearest'});
}
// all: the whole list (opened with ▾ or ↓), the current value marked; typing filters again
function comboOpen(id, hi = -1, all = false) {
  if (all) { const w = comboWord(id), i = comboList(id).findIndex(([x]) => x === w); if (i >= 0 && i < COMBO_MAX) hi = i; }
  combo = {id, hi, all}; comboRender();
}
function comboClose() {
  if (!combo) return;
  const pop = $(`[data-combo-pop="${combo.id}"]`), inp = $('#' + combo.id);
  if (pop) pop.hidden = true;
  if (inp) inp.setAttribute('aria-expanded', 'false');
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
const TARGET_FIELDS = {'bt-target': [targetText, 'compile-target', 'compile'], 'ts-target': [testText, 'test-target', 'test']};
document.addEventListener('input', ev => {
  const f = TARGET_FIELDS[ev.target.id];
  if (!f || !app.sel) return;
  f[0][cellKey(app.sel)] = ev.target.value;
  const b = $(`[data-do="${f[1]}"]`), c = app.cellData && app.cellData.cell;
  if (b) b.disabled = !ev.target.value.trim() || pend.has('build:' + cellKey(app.sel)) || !!(c && c.stages && c.stages[f[2]]);
});
document.addEventListener('keydown', ev => {
  if (!TARGET_FIELDS[ev.target.id] || ev.key !== 'Enter' || !app.sel || !ev.target.value.trim()) return;
  ev.preventDefault();
  if (ev.target.id === 'bt-target') stage([app.sel], 'compile', ev.target.value.trim()); else runTests([app.sel], ev.target.value.trim());
});

function btRow(c) {
  if (!app.sel || !c || !c.build_type) return '';
  const bt = c.build_type;
  if (!bt.set && !bt.built && !bt.next && !bt.unused) return '';
  return `<div class="btrow"><span>build type ${btChip(bt, !!c.ok) || '<span class="meta">none</span>'}</span>
    ${bt.unused ? `<span class="cellerr">build_type ${esc(bt.set)} is set, but no command uses it: add <code>{cmake_build_type}</code> (or <code>-DCMAKE_BUILD_TYPE={build_type}</code>) to the configure command (<a href="#/config/codes/${esc(app.sel.code)}">edit</a>)</span>` : ''}</div>`;
}

async function loadFull(id) {
  if (loadFull.busy === id) return;
  loadFull.busy = id;
  try { const r = await api(`/api/build/${id}`); if (app.cellData) { app.cellData.full = r; renderDetail(); } } catch (e) { toast(e.message); }
  loadFull.busy = null;
}

async function pollLog() {
  if (logBusy || app.shownBuild === null) return;
  logBusy = true;
  const id = app.shownBuild;
  try {
    const r = await api(`/api/build/${id}/log?offset=${logOffset}`);
    if (id === app.shownBuild && (r.text || (logPending && !ACTIVE.includes(r.state)))) {
      const paneBefore = paneNow(), phaseBefore = logPhase, noteBefore = logNote, srcBefore = partSource(paneBefore);
      // complete lines go to the part of the phase they are in (a running log's last line waits for its end)
      const lines = (logPending + r.text).split('\n');
      logPending = ACTIVE.includes(r.state) ? lines.pop() : '';
      if (!ACTIVE.includes(r.state) && lines.length && lines[lines.length - 1] === '') lines.pop();  // (the newline that ends the log: no empty line after it)
      logOffset = r.offset;
      const added = emptyLog();
      for (const line of lines) {
        const plain = line.replace(ANSI, '').replace(/^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d /, '');
        if (plain.startsWith('[shipyard] configure (')) logPhase = 'configure';
        else if (['[shipyard] build', '[shipyard] install', '[shipyard] test'].includes(plain)) logPhase = plain.split(' ')[1];
        else if (/^\[shipyard\] configure: (skipped|none)/.test(plain)) logNote = plain.includes('none') ? 'none' : 'skipped';
        added[logPhase] += fmtLog(line) + '\n';
      }
      for (const p in added) logHtml[p] += added[p];
      if (logLoading) { /* (shown when caught up) */ }
      else if (paneNow() !== paneBefore || logPhase !== phaseBefore || logNote !== noteBefore || partSource(paneNow()) !== srcBefore
               || srcBefore !== id) renderDetail();  // (other part, labels, or a part that showed another job's version)
      else {
        const pre = $('#logpre');
        if (pre && added[paneNow()]) {  // (only new text moves it: a finished log stays where it is scrolled to)
          logAppend(pre, added[paneNow()]);
          lnWidth(pre);
          if (autoScroll) pre.scrollTop = pre.scrollHeight;
        }
      }
    } else if (id === app.shownBuild) logOffset = r.offset;
    if (id === app.shownBuild) {  // (still behind: the next chunk at once; caught up: the parts show)
      const behind = r.size != null && logOffset < r.size && r.text;
      const was = logLoading;
      logLoading = behind ? {size: r.size} : null;
      if (was || logLoading) renderDetail();
      if (behind) setTimeout(pollLog, 0);
    }
  } catch (e) { /* the machine may be unreachable: try again later */ }
  logBusy = false;
}

// --- actions ------------------------------------------------------------------------------------------
// Actions under way: the button that started one pulses and takes no second click, and the buttons it
// would collide with are off, until its effect is seen: a build until it shows up (queued or later), a
// cancel until the build is no longer active, everything else until the server answered.
// Keys: build:<cell>, cancel:<cell>, check:<cell>, bt:<cell>, with <cell> = code@machine:variant.
const pend = new Map();
const cellKey = c => `${c.code}@${c.machine}:${c.variant || 'default'}`;
function buildStates() {
  const m = new Map();
  for (const b of (state && state.builds) || []) m.set(b.id, b.state);
  for (const b of (app.cellData && app.cellData.builds) || []) m.set(b.id, b.state);
  return m;
}
function settle() {  // whether an action's effect showed (its buttons change)
  const st = buildStates();
  let changed = false;
  for (const [k, p] of pend) {
    if ((p.kind === 'build' && p.ids && p.ids.every(i => st.has(i))) ||
        (p.kind === 'cancel' && p.ids.every(i => !ACTIVE.includes(st.get(i))))) { pend.delete(k); changed = true; }
  }
  return changed;
}
function rerender() { if (view === 'builds' && state) renderMatrix(); if (app.sel) renderDetail(); }
function pulse(el, on) { if (el) { el.classList.toggle('busy', on); el.disabled = on; } }

async function runTests(specs, target) {
  const keys = specs.map(s => 'build:' + cellKey(s)), btn = target ? 'test-target' : 'test';
  for (const k of keys) pend.set(k, {kind: 'build', btn, ids: null});
  rerender();
  try {
    const r = await api('/api/test', {builds: specs, ...(target ? {target} : {})});
    keys.forEach((k, i) => r.ids[i] ? pend.set(k, {kind: 'build', btn, ids: [r.ids[i]]}) : pend.delete(k));
    toast(`Queued: test run ${r.ids.join(', ')}${target ? ' of ' + target : ''}`);
  } catch (e) { keys.forEach(k => pend.delete(k)); toast(e.message, 6000); }
  await refresh(); if (app.sel) { app.shownBuild = null; await loadCell(); }
  settle(); rerender();
}

// queue jobs: an update (what is needed), or one stage (configure, compile, install, clean)
async function build(specs, btn = 'update') { return queueJobs(specs, btn, '/api/build', {deps: true}, 'update'); }
async function stage(specs, name, target, install) {
  return target ? queueJobs(specs, 'compile-target', '/api/stage', {stage: name, target}, `build of ${target}`)
    : queueJobs(specs, name, '/api/stage', {stage: name, ...(install ? {install: true} : {})}, KIND[name] + (install ? ' (with the install prefix)' : ''));
}
// Clean: what goes (the build directory; the install prefix only if ticked), as a dialog: null (cancelled) or {install}
function askClean(s) {
  const name = `${s.code}@${s.machine}${s.variant !== 'default' ? ':' + s.variant : ''}`;
  const pre = (((app.cellData || {}).preview || {}).explain || {}).placeholders, prefix = pre && pre.prefix ? pre.prefix.value : '';
  return new Promise(res => {
    const d = document.createElement('dialog');
    d.className = 'ask';
    d.innerHTML = `<form method="dialog"><h4>Clean ${esc(name)}</h4>
      <p>Removes its build directory (and untracked files in shipyard's checkout) on ${esc(s.machine)}: the next Update configures and builds from scratch.</p>
      <label class="askopt"><input type="checkbox" data-inst> <span>Also the install directory${prefix ? ` <code>${esc(prefix)}</code>` : ' (the install prefix)'}
        <span class="meta">What an earlier install left there stays otherwise, and a configure may find it again instead of building it
        (<code>find_package</code> searches the install prefix: e.g. a dependency FetchContent would build). Codes built against this one
        do not find it there until it is installed again.</span></span></label>
      <div class="row" style="justify-content:flex-end;margin-top:14px"><button value="no">Cancel</button><button value="ok" class="primary">Clean</button></div></form>`;
    document.body.append(d);
    d.addEventListener('close', () => { res(d.returnValue === 'ok' ? {install: d.querySelector('[data-inst]').checked} : null); d.remove(); });
    d.showModal();
  });
}
async function queueJobs(specs, btn, url, extra, label) {
  const keys = specs.map(s => 'build:' + cellKey(s));
  for (const k of keys) pend.set(k, {kind: 'build', btn, ids: null});
  rerender();
  try {
    const r = await api(url, {builds: specs, ...extra});
    keys.forEach((k, i) => r.ids[i] ? pend.set(k, {kind: 'build', btn, ids: [r.ids[i]]}) : pend.delete(k));  // (ids: one per spec)
    toast(`Queued: ${label} ${r.ids.filter(x => x).join(', ') || '(nothing to do)'}`);
  } catch (e) { keys.forEach(k => pend.delete(k)); toast(e.message, 6000); }
  await refresh(); if (app.sel) { app.shownBuild = null; await loadCell(); }
  settle(); rerender();
}

document.addEventListener('click', async ev => {
  const t = ev.target;
  const many = t.closest('[data-build-many]');
  if (many) { ev.stopPropagation(); return build(JSON.parse(many.dataset.buildMany), 'cell'); }
  const ex = t.closest('td[data-expand]');
  if (ex) { for (const k of ex.dataset.expand.split('|')) delete mv.collapsed[k]; saveMv(); return renderMatrix(); }
  if (t.closest('[data-build]')) {
    const td = t.closest('td.cell');
    ev.stopPropagation();
    return build([{code: td.dataset.code, machine: td.dataset.machine, variant: td.dataset.variant}], 'cell');
  }
  const cell = t.closest('td.cell, .recent tr[data-id]');
  if (cell) {
    const next = {code: cell.dataset.code, machine: cell.dataset.machine, variant: cell.dataset.variant};
    const same = app.sel && q(app.sel) === q(next);
    app.sel = next;
    const id = cell.dataset.id ? +cell.dataset.id : null;
    if (!same || id) { app.shownBuild = id; resetLog(); app.cellData = null; app.tab = 'log'; $('#detail').innerHTML = ''; }
    setHash(); renderMatrix(); await loadCell();
    if (!same) $('#detail').scrollIntoView({behavior: 'smooth', block: 'nearest'});
    return;
  }
  const hb = t.closest('.hist [data-b]');
  if (hb) { app.shownBuild = +hb.dataset.b; resetLog(); app.tab = 'log'; return renderDetail(); }
  const tb = t.closest('[data-tab]');
  if (tb && tb.dataset.tab) { app.tab = tb.dataset.tab; return renderDetail(); }
  const pn = t.closest('[data-pane]');
  if (pn) { app.logPane = pn.dataset.pane === logPhase && app.cellData && app.cellData.builds.some(x => x.id === app.shownBuild && ACTIVE.includes(x.state)) ? null : pn.dataset.pane; return renderDetail(); }
  const rc = t.closest('[data-rcheck], [data-rfetch]');
  if (rc && app.sel) {
    const s0 = {...app.sel}, key = 'remote:' + s0.code + ':' + s0.variant, fetch_ = rc.hasAttribute('data-rfetch');
    if (pend.has(key)) return;
    pend.set(key, {kind: 'call'}); renderDetail();
    try {
      if (fetch_) { await api('/api/remote/fetch', {code: s0.code, variant: s0.variant}); toast(`Fetched ${s0.code}`); }
      else {
        remChecking.add(s0.code); renderDetail(); renderMatrix();
        try { const r = await api('/api/remotes/check', {codes: [s0.code]}); const bad = r.results.filter(x => x.error); if (bad.length) toast(bad[0].error, 8000); }
        finally { remChecking.delete(s0.code); }
      }
    } catch (e) { toast(e.message, 8000); }
    pend.delete(key); await refresh(); await loadCell();
    return;
  }
  const act = t.closest('[data-do]');
  if (act && app.sel) {
    const what = act.dataset.do;
    if (what === 'close' || what === 'unread') { if (what === 'unread') markUnread(app.sel); app.sel = null; app.cellData = null; setHash(); renderDetail(); return renderMatrix(); }
    if (what === 'update') return build([app.sel], what);
    if (what === 'test') return runTests([app.sel]);
    if (what === 'clean') { const s0 = {...app.sel}, a = await askClean(s0); return a ? stage([s0], 'clean', undefined, a.install) : undefined; }
    if (['configure', 'compile', 'install', 'clean'].includes(what)) return stage([app.sel], what);
    if (what === 'compile-target') return stage([app.sel], 'compile', (targetText[cellKey(app.sel)] || '').trim());
    if (what === 'list-names') {
      const key = 'list:' + cellKey(app.sel), s = app.sel;
      pend.set(key, {}); renderDetail();
      try { const r = await api('/api/list', s); toast(`Listed: ${(r.targets || []).length} targets, ${(r.tests || []).length} tests${r.error ? ' — ' + r.error : ''}`, r.error ? 8000 : 3000); }
      catch (e) { toast(e.message, 8000); }
      pend.delete(key); return loadCell();
    }
    if (what === 'test-target') return runTests([app.sel], (testText[cellKey(app.sel)] || '').trim());
    if (what === 'cancel') {
      const ids = app.cellData.builds.filter(x => ACTIVE.includes(x.state)).map(x => x.id), key = 'cancel:' + cellKey(app.sel);
      pend.set(key, {kind: 'cancel', ids}); renderDetail();
      for (const id of ids) {
        try { await api(`/api/build/${id}/cancel`, {}); } catch (e) { toast(e.message); }
      }
      await refresh(); await loadCell();
      return;
    }
    if (what === 'check') {
      const key = 'check:' + cellKey(app.sel);
      pend.set(key, {kind: 'call'}); renderDetail();
      try {
        const r = await api('/api/check', app.sel);
        toast((r.missing.length ? `Not set there: ${r.missing.join(', ')}. ` : r.requires_env.length ? 'The required variables are set. ' : '')
          + (r.build === null ? 'Never built: nothing to compare with' : r.diff.length ? `The environment changed since build ${r.build}` : `The environment is as for build ${r.build}`), 6000);
        pend.delete(key); app.tab = 'fp'; await loadCell(); renderDetail();
      } catch (e) { pend.delete(key); toast(e.message, 6000); renderDetail(); }
      return;
    }
  }
  const cn = t.closest('.conn');
  if (cn) { app.popFor = app.popFor === cn.dataset.m ? null : cn.dataset.m; return app.popFor ? renderPop() : ($('#pop').innerHTML = ''); }
  if (t.closest('[data-close]')) { app.popFor = null; $('#pop').innerHTML = ''; return; }
  const ca = t.closest('#pop [data-act]');
  if (ca) {
    if (ca.classList.contains('busy')) return;
    pulse(ca, true);
    try { const r = await api(`/api/machine/${encodeURIComponent(app.popFor)}/${ca.dataset.act}`, {}); toast(r.output, 6000); }
    catch (e) { toast(e.message, 8000); }
    pulse(ca, false);
    return refresh();
  }
});

// Check remotes: a request per code (a few at once), each code's badges "checking…" until its answer is in, then
// what it says (the page refreshed as they come)
let remRefreshing = null, remRefreshAgain = false;
async function remRefresh() {  // (one refresh at a time: one more after it if asked meanwhile)
  if (remRefreshing) { remRefreshAgain = true; return remRefreshing; }
  remRefreshing = (async () => { do { remRefreshAgain = false; await refresh(); } while (remRefreshAgain); })();
  try { await remRefreshing; } finally { remRefreshing = null; }
}
$('#check-remotes').onclick = async () => {
  const b = $('#check-remotes');
  if (b.classList.contains('busy')) return;
  const codes = [...new Set((state.rows || []).filter(x => x.remote && ['branch', 'tag'].includes(x.remote.kind)).map(x => x.code))];
  if (!codes.length) return toast('No code builds from a branch or tag of a remote', 5000);
  pulse(b, true);
  remChecking = new Set(codes); remCheckTotal = codes.length;
  renderMatrix(); if (app.sel && app.cellData) renderDetail();
  const results = [], queue = [...codes];
  const worker = async () => {
    for (let c; (c = queue.shift());) {
      try { results.push(...(await api('/api/remotes/check', {codes: [c]})).results); }
      catch (e) { results.push({codes: [c], error: e.message}); }
      remChecking.delete(c);
      await remRefresh();
    }
  };
  await Promise.all(Array.from({length: Math.min(6, codes.length)}, worker));
  remChecking.clear(); remCheckTotal = 0;
  await remRefresh();
  const bad = results.filter(x => x.error), now = new Set(state.rows.filter(x => x.remote && (x.remote.behind || x.remote.moved)).map(x => x.code));
  toast(bad.length ? `${bad.length} of ${results.length} remote(s) could not be checked: ${bad[0].codes.join(', ')}: ${bad[0].error}`
    : now.size ? `New commits on the remote of ${[...now].join(', ')}` : `${codes.length} code(s) checked: nothing new`, bad.length ? 10000 : 5000);
  if (app.sel) await loadCell();
  pulse(b, false);
};

$('#build-stale').onclick = async () => {
  const b = $('#build-stale');
  if (b.classList.contains('busy')) return;
  pulse(b, true);
  try {
    const terms = mv.q.split(/[\s,]+/).filter(Boolean).flatMap(parseTerm), chip = ST_CHIPS.find(x => x[0] === mv.st);
    await build(state.rows.flatMap(r => Object.values(r.cells)).filter(c => c.state === 'stale' && queryOk(c, terms) && (!chip || chip[2](c)))
      .map(c => ({code: c.code, machine: c.machine, variant: c.variant})), 'stale');
  } finally { b.classList.remove('busy'); renderMatrix(); }
};

function setHash() {
  if (view !== 'builds') return;
  // (code:variant@machine: one reading; a study's build, default[+…]#…: #/build/ID)
  const h = app.sel && app.shownBuild !== null && !/^[\w.\/:-]+$/.test(app.sel.variant) ? `#/build/${app.shownBuild}`
    : app.sel ? `#${app.sel.code}${app.sel.variant !== 'default' ? ':' + app.sel.variant : ''}@${app.sel.machine.replace('%', '%25')}` : ' ';
  history.replaceState(null, '', h === ' ' ? location.pathname : h);
}
function fromHash() {
  let h = location.hash.slice(1);
  try { h = decodeURIComponent(h); } catch (e) { /* (a bare % of M%E typed in) */ }
  const c = h.match(/^\/config(?:\/(machines|codes)(?:\/([\w-]+))?)?$/), rm = h.match(/^\/runs?(?:\/([\w.-]+))?$/), bm = h.match(/^\/build\/(\d+)$/);
  if (bm) {  // (one build, e.g. from a study: its cell, that build shown)
    view = 'builds';
    const id = +bm[1];
    api(`/api/build/${id}`).then(b => {
      app.sel = {code: b.code, machine: b.machine, variant: b.variant}; app.shownBuild = id; resetLog(); app.cellData = null; app.tab = 'log';
      $('#detail').innerHTML = ''; if (state) renderMatrix(); loadCell();
    }).catch(e => toast(`build ${id}: ${e.message}`, 6000));
  } else if (rm) {
    view = 'run';
    if ((rm[1] || null) !== app.runSel) { app.runSel = rm[1] || null; app.runData = null; app.sfScriptCode = null; app.runResTarget = ''; app.runReps = null; app.runPick = null; runPoints.clear(); runBuildSel.clear(); app.runOn = ''; app.runForm = null; app.runFormFor = undefined; app.runFormDirty = false; app.runFormErr = null; if (app.runSel) app.runNew = false; }
  } else if (c) {
    view = 'config';
    app.cfgSel = c[1] ? {kind: c[1], name: c[2] && c[2] !== '_new' ? c[2] : null} : null;
  } else {
    view = 'builds';
    let alts = /^[\w.-]+(:[\w.\/:-]+)?@[\w.%\/:-]+$/.test(h) ? specSplits(h) : [];
    // (an older link code@machine:variant: the reading that is a cell, if the matrix is there yet)
    if (alts.length > 1 && state) alts = alts.filter(([c, m, v]) => state.rows.some(r => r.code === c && r.variant === (v || 'default') && r.cells[m])).concat(alts);
    if (alts.length) { const [c, m, v] = alts[alts.length > 1 && !state ? 1 : 0]; app.sel = {code: c, machine: m, variant: v || 'default'}; app.shownBuild = null; resetLog(); app.cellData = null; }
    hashOpen = alts.length > 1 && !state;  // (read again when the matrix is there)
  }
  $('#v-builds').hidden = view !== 'builds';
  $('#v-config').hidden = view !== 'config';
  $('#v-run').hidden = view !== 'run';
  $('#nav-run').classList.toggle('active', view === 'run');
  $('#nav-builds').classList.toggle('active', view === 'builds');
  $('#nav-config').classList.toggle('active', view === 'config');
  if (view === 'config' && app.cfgSel && app.cfgSel.kind === 'machines' && app.cfgSel.name) cleanLoad(app.cfgSel.name);  // (back: its clean-up as it is now)
  if (state) renderNav();
}

// --- configuration ---------------------------------------------------------------------------------------
let view = 'builds', cfgData = null;
const KINDS = {machines: 'Machine', codes: 'Code'};

async function loadConfig() {
  try { cfgData = await api('/api/config'); } catch (e) { $('#cfg-banner').innerHTML = `<div class="banner err">${esc(e.message)}</div>`; return; }
  renderCfgList(); renderCfgEditor();
}

function cfgHash(kind, name) { location.hash = kind ? `#/config/${kind}/${name || '_new'}` : '#/config'; }

function renderCfgList() {
  const d = cfgData;
  $('#cfg-banner').innerHTML = (d.error ? `<div class="banner err">${esc(d.error)}\n\nFix it in the file by hand (it is read again when it changes).</div>` : '')
    + (!d.error && !Object.keys(d.machines).length ? `<div class="banner info">Nothing configured yet. Add the machines (one without a host is this machine), then the codes. Or start from <code>${esc(d.example)}</code>: copy it to <code>${esc(d.path)}</code>.</div>` : '');
  const item = (kind, n, e) => `<a class="item ${app.cfgSel && app.cfgSel.kind === kind && app.cfgSel.name === n ? 'on' : ''}" href="#/config/${kind}/${esc(n)}">${ico(kind === 'machines' ? 'machine' : 'code')}${esc(n)}
      <span class="meta">${esc(kind === 'machines' ? (e.form.host || 'this machine') : (mdLine(e.form.description) || e.form.path))}</span></a>`;
  $('#cfg-list').innerHTML = `
    <h4>${ico('machine')}Machines <button class="small" data-cfg-new="machines">+ Add</button></h4>
    ${Object.entries(d.machines).map(([n, e]) => item('machines', n, e)).join('') || '<div class="meta" style="padding:0 8px">none</div>'}
    <div class="sep"></div>
    <h4>${ico('code')}Codes <button class="small" data-cfg-new="codes" ${Object.keys(d.machines).length ? '' : 'disabled title="Add a machine first"'}>+ Add</button></h4>
    ${Object.entries(d.codes).map(([n, e]) => item('codes', n, e)).join('') || '<div class="meta" style="padding:0 8px">none</div>'}
    ${deletedHtml(d.deleted)}
    <div class="sep"></div>
    <div class="help">Files in <code>${esc(d.dir)}</code>: each machine and code in its own (<code>machines/NAME.toml</code>, <code>codes/NAME.toml</code>). Each save is a version of it: its History.</div>`;
}

// The environments of a machine (its form's), and what is built on: a machine, or each of its environments (M%E).
const envsOf = m => Object.keys(((cfgData.machines[m] || {}).form || {}).envs || {});
const targetsOf = m => envsOf(m).length ? envsOf(m).map(e => `${m}%${e}`) : [m];
const allEnvs = () => [...new Set(Object.keys(cfgData.machines).flatMap(envsOf))];
// machines (all its environments) and single environments of them (M%E)
const machineChecks = (key, chosen) => `<div class="checks" data-f="${key}" data-multi>${Object.keys(cfgData.machines).map(m =>
  `<label><input type="checkbox" value="${esc(m)}" ${(chosen || []).includes(m) ? 'checked' : ''}>${esc(m)}</label>`
  + (envsOf(m).length ? `<span class="envs" title="only this environment of ${esc(m)}">${envsOf(m).map(e => `<label><input type="checkbox" value="${esc(m + '%' + e)}" ${(chosen || []).includes(m + '%' + e) ? 'checked' : ''}>%${esc(e)}</label>`).join('')}</span>` : '')).join('')}</div>`;
// the environments a code (variant) is built in, on the machines that have them; none checked: all
const envChecks = (chosen, inherit) => allEnvs().length ? fld('environments', 'envs', '', {html: `<div class="checks" data-f="envs" data-multi>${allEnvs().map(e =>
  `<label><input type="checkbox" value="${esc(e)}" ${(chosen || []).includes(e) ? 'checked' : ''}>${esc(e)}</label>`).join('')}</div>`,
  hint: `on machines with environments, built in these; none checked: ${inherit ? 'as for the code' : 'in all of them'}`}) : '';

// --- Syntax highlighting: shell, Python, TOML and text with placeholders; editors and views with line numbers ---
const HL_KW = {
  sh: new Set('if then else elif fi for while until do done case esac in function return exit export source local set unset shift break continue select time readonly declare trap eval exec'.split(' ')),
  py: new Set('def class return if elif else for while in not and or is None True False import from as with try except finally raise pass break continue lambda yield global nonlocal assert del async await'.split(' ')),
  toml: new Set(['true', 'false'])};
const HL_PH = /\{\{?(?:[A-Za-z_][\w-]*:[\w-]+\.(?:env|prefix|build|src|variant)|(?:sbatch:)?[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?(?:\[\d+\])?|(?=(?:[\w \t\[\]().,+\-*/%]|(?<=\bsbatch):)*[A-Za-z_])(?:[\w \t\[\]().,+\-*/%]|(?<=\bsbatch):)*[-+*/%(](?:[\w \t\[\]().,+\-*/%]|(?<=\bsbatch):)*)\}\}?/y;  // ({name}, {name[0]}, {a[0] * b[0]})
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
function hlLines(text, lang) {  // the HTML of a text's lines (one .l each, with its number)
  const lines = [['']];
  let cur = lines[0];
  for (const [cls, t] of hlTokens(String(text ?? ''), lang)) {
    t.split('\n').forEach((part, k) => {
      if (k) { cur = ['']; lines.push(cur); }
      if (part) cur[0] += cls ? `<span class="${cls}">${esc(part)}</span>` : esc(part);
    });
  }
  return lines.map((l, i) => `<span class="l" data-n="${i + 1}">${l[0] || ''}</span>`).join('');
}
const langOf = name => /\.py$/.test(name || '') ? 'py' : /\.(sh|bash|sbatch)$/.test(name || '') ? 'sh' : /\.toml$/.test(name || '') ? 'toml' : 'text';
// An editor enlarged (or made smaller) by its corner, as a textarea: its height kept, by which field it is, while
// the page is open (a form drawn again: as it was)
const cedSizes = new Map();
function cedKey(ta) {
  const a = ['id', 'data-f', 'data-s', 'data-c'].find(k => ta.hasAttribute(k));
  if (a) return `${a}=${ta.getAttribute(a)}`;
  const r = ta.getAttribute('data-r') || '';
  return `r=${r}#${[...document.querySelectorAll(`textarea[data-r="${CSS.escape(r)}"]`)].indexOf(ta)}`;
}
const cedObserver = new ResizeObserver(es => {
  for (const e of es) {
    const w = e.target, ta = w.querySelector('.ced-ta');
    if (ta && w.classList.contains('sized') && w.style.height && w.isConnected) cedSizes.set(cedKey(ta), w.style.height);
  }
});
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
function codeEnhance(root) {  // textarea[data-lang]: an editor; pre[data-lang]: a view
  for (const ta of root.querySelectorAll('textarea[data-lang]:not(.ced-ta)')) {
    const w = document.createElement('div'), inner = document.createElement('div'), hl = document.createElement('pre');
    w.className = 'ced'; inner.className = 'ced-in'; hl.className = 'ced-hl'; hl.setAttribute('aria-hidden', 'true');
    ta.classList.add('ced-ta'); ta.setAttribute('wrap', 'soft');
    ta.replaceWith(w); w.append(inner); inner.append(hl, ta);
    hl.innerHTML = hlLines(ta.value, ta.dataset.lang);
    const h = cedSizes.get(cedKey(ta));
    if (h) { w.classList.add('sized'); w.style.height = h; }
    cedObserver.observe(w);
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
new MutationObserver(muts => {
  for (const m of muts) for (const n of m.addedNodes) {
    if (n.nodeType !== 1) continue;
    if (n.matches('textarea[data-lang], pre[data-lang]') || n.querySelector('textarea[data-lang], pre[data-lang]')) codeEnhance(n.parentNode || n);
  }
}).observe(document.body, {childList: true, subtree: true});
// Every table with a header row sorts: a click on a column's header sorts its rows by it, again the other way, a
// third time back as they came. Kept (per table, by its headers; in this browser) while the page renders it anew.
// Rows a cell spans (rowspan) move together; empty cells last; numbers, sizes (kB, MB) and times (3m 4s, 2h ago)
// by their value, text by its numbers too (r2 before r10). A cell's data-sort, if any, is its value; rows in a tfoot
// stay last; data-nosort on a table: not sorted.
let tableSorts = {};  // key (the table's headers) → {col: the header, dir: 1 | -1}
try { tableSorts = JSON.parse(localStorage.getItem('shipyard.sorts') || '{}'); } catch { }
const sortColl = new Intl.Collator(undefined, {numeric: true, sensitivity: 'base'});
const SORT_UNIT = {b: 1, kb: 1024, kib: 1024, mb: 1024 ** 2, mib: 1024 ** 2, gb: 1024 ** 3, gib: 1024 ** 3, tb: 1024 ** 4, tib: 1024 ** 4};
function sortVal(td) {
  if (!td) return null;
  const ds = td.dataset.sort;
  if (ds !== undefined) return ds === '' ? null : isNaN(+ds) ? ds : +ds;
  const t = td.textContent.replace(/\s+/g, ' ').trim();
  if (!t || t === '—' || t === '-') { const cb = td.querySelector('input[type=checkbox]'); return cb ? (cb.checked ? 0 : 1) : null; }
  let m = /^([-+]?(?:\d[\d,']*(?:\.\d*)?|\.\d+)(?:e[-+]?\d+)?)\s*(%|[kmgt]i?b|b)?$/i.exec(t);
  if (m) return parseFloat(m[1].replace(/[,']/g, '')) * (m[2] && m[2] !== '%' ? SORT_UNIT[m[2].toLowerCase()] : 1);
  m = /^(?:(\d+)d ?)?(?:(\d+)h ?)?(?:(\d+)m ?)?(?:(\d+(?:\.\d+)?)s)?(?: ago)?$/.exec(t);
  if (m && (m[1] || m[2] || m[3] || m[4])) return (+m[1] || 0) * 86400 + (+m[2] || 0) * 3600 + (+m[3] || 0) * 60 + (+m[4] || 0);
  return t;
}
function sortCmp(a, b, dir) {
  if (a === null || b === null) return a === b ? 0 : a === null ? 1 : -1;  // (empty last, either way)
  const na = typeof a === 'number', nb = typeof b === 'number';
  if (na !== nb) return (na ? -1 : 1) * dir;
  return (na ? a - b : sortColl.compare(a, b)) * dir;
}
function thText(th) {  // (a select in it: by its aria-label, not its options)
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
  for (const l of h.leaves) { l.th.classList.toggle('sort-asc', l === leaf && st.dir > 0); l.th.classList.toggle('sort-desc', l === leaf && st.dir < 0); }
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
function sortTables(root = document) {
  for (const table of root.querySelectorAll('table:not([data-nosort])')) {
    const head = table.rows[0];
    if (!head || head.dataset.sortkey === '') continue;  // (looked at: not sortable)
    const h = tableHead(table);
    if (!h) { head.dataset.sortkey = ''; continue; }
    if (head.dataset.sortkey === undefined) {
      head.dataset.sortkey = h.key;
      for (const l of h.leaves) { l.th.classList.add('sortable'); if (!l.th.title) l.th.title = 'sort by it (again: the other way, a third time: as it came)'; }
    }
    if (tableSorts[h.key] || head.dataset.sorted) sortTable(table, h);
  }
}
let sortQueued = false;
new MutationObserver(() => { if (!sortQueued) { sortQueued = true; queueMicrotask(() => { sortQueued = false; sortTables(); }); } })
  .observe(document.body, {childList: true, subtree: true});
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
  if (ta.classList && ta.classList.contains('ced-ta')) ta.previousElementSibling.innerHTML = hlLines(ta.value, ta.dataset.lang);
});
document.addEventListener('keydown', e => {  // (Tab in an editor: two spaces, not the next field)
  const ta = e.target;
  if (e.key !== 'Tab' || e.shiftKey || !ta.classList || !ta.classList.contains('ced-ta')) return;
  e.preventDefault();
  const a = ta.selectionStart, b = ta.selectionEnd;
  ta.value = ta.value.slice(0, a) + '  ' + ta.value.slice(b);
  ta.selectionStart = ta.selectionEnd = a + 2;
  ta.dispatchEvent(new Event('input', {bubbles: true}));
});

// How a build's commands come about (render(explain=True), /api/cell's preview.explain, /api/config/explain): each
// command with every part in the colour of the layer it comes from (hover: how that value came about), the layers in
// their order of precedence (and those that do not apply, and why), each value's history, the placeholders.
// o: {code, form: in the code's form (layers scroll to their block; Customise), target: M%E of the build}
const XCOL = ['--a7', '--a4', '--a5', '--a3', '--a6', '--a2', '--a1', '--a13'];
const xcol = n => n === null || n === undefined ? '--muted' : XCOL[n % XCOL.length];
const MAIN_CMDS = ['configure', 'build', 'install', 'test'];
let xplFilled = false;
// (details kept open across the re-renders of the view: data-keep)
const xOpen = new Set(), keepOpen = k => `data-keep="${k}" ${xOpen.has(k) ? 'open' : ''}`;
document.addEventListener('toggle', ev => { const k = ev.target.dataset && ev.target.dataset.keep; if (k) ev.target.open ? xOpen.add(k) : xOpen.delete(k); }, true);  // (the commands with the placeholders filled in, or as written)
const xval = (key, v) => v === null || v === undefined ? '(removed)' : key === 'install' || key === 'tests' ? (v ? 'yes' : 'no')
  : Array.isArray(v) ? (v.length ? v.join(' ') : '(empty)') : String(v);
function xlayer(x, n, short) {  // a layer's number in its colour (hover: its name)
  if (n === null || n === undefined) return `<span class="xn" style="--c:var(--muted)" title="the default of build system cmake">default</span>`;
  const l = x.layers[n];
  return `<span class="xn" style="--c:var(${xcol(n)})" title="${esc(l.name + (l.table ? ' — [' + l.table + ']' : ''))}">${n}${short ? '' : ' ' + esc(l.name)}</span>`;
}
function xevent(x, key, e, last) {
  const v = s => `<code>${esc(s)}</code>`, ly = xlayer(x, e.layer, true), why = e.why ? ` <span class="meta">(${esc(e.why)})</span>` : '';
  const old = last ? '' : ' old';
  switch (e.action) {
    case 'default': return `<span class="xev${old}">${v(xval(key, e.value))} ${ly}${why}</span>`;
    case 'set': return `<span class="xev${old}">${v(xval(key, e.value))} ${ly}${why}</span>`;
    case 'same': return `<span class="xev${old}">${v(xval(key, e.value))} again ${ly}${why}</span>`;
    case 'change': return `<span class="xev${old}"><s>${esc(xval(key, e.before))}</s> → ${v(xval(key, e.value))} ${ly} <b class="xchg">changed</b>${why}</span>`;
    case 'unset': return `<span class="xev${old}">${e.before !== null && e.before !== undefined ? `<s>${esc(xval(key, e.before))}</s> ` : ''}removed ${ly}${why}</span>`;
    case 'append': return `<span class="xev">+ ${v(xval(key, e.value))} ${ly}</span>`;
    case 'reset': return `<span class="xev">${e.before && e.before.length ? `<s>${esc(e.before.join(' '))}</s> ` : ''}reset ${ly} <b class="xchg">dropped</b></span>`;
    case 'expand': return `<span class="xev">no option ${ly}${why}</span>`;
    case 'note': return `<span class="xev"><span class="xst" style="--c:var(--warn)">note</span> ${esc(e.why || e.value || '')}</span>`;
    case 'preset': return `<span class="xev${old}">${v(xval(key, e.value))} <span class="xn" style="--c:var(--a14)" title="CMakePresets.json">CMakePresets</span>${why}</span>`;
  }
  return `<span class="xev">${esc(e.action)} ${ly}</span>`;
}
const xhist = (x, key) => {  // (the history of a value, as text: a part's tooltip)
  const v = x.values.find(y => y.key === key);
  if (!v) return '';
  const n = i => i === null || i === undefined ? 'the preset' : `${i} ${x.layers[i].name}`;
  return `${key}:\n` + v.events.map(e => `  ${e.action}${e.before !== null && e.before !== undefined && e.action !== 'append' ? ' ' + xval(key, e.before) + ' →' : ''}`
    + `${e.value !== null && e.value !== undefined ? ' ' + xval(key, e.value) : ''} (${n(e.layer)})${e.why ? ': ' + e.why : ''}`).join('\n');
};
function xref(x, l, o) {  // a layer's table: in the form, scrolls to its block; else opens the config
  if (!l.table) return '';
  const r = l.ref || [];
  const href = r[0] === 'machine' ? `#/config/machines/${encodeURIComponent(r[1])}` : `#/config/codes/${encodeURIComponent(o.code)}`;
  return `<a class="mono xtable" ${o.form && r[0] !== 'machine' ? `data-xref="${esc(JSON.stringify(r))}"` : `href="${href}"`} title="${esc(l.file)}">[${esc(l.table)}]</a>`;
}
// A command (or a part of one) with each {placeholder} in the colour of where its value comes from (hover: value and
// source), as written or filled in; filled in only where that gives exactly the text the build runs (else that text).
const PH_RE = /(^|[^$])\{([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?)\}/g;
function xph(x, tmpl, text) {
  tmpl = String(tmpl || '');
  if (xplFilled) {
    const plain = tmpl.replace(PH_RE, (all, pre, n) => n in x.placeholders ? pre + x.placeholders[n].value : all);
    if (plain.trim() !== String(text || '').trim()) return esc(text || '');
  }
  return esc(tmpl).replace(PH_RE, (all, pre, n) => {
    const p = x.placeholders[n];
    return p ? `${pre}<span class="tk ph" data-xph="${esc(n)}" style="--c:var(${xcol(p.layer)})" title="${esc(`{${n}} = ${p.value === '' ? '(empty)' : p.value}\n${p.source}\n(click: where it is set, under Placeholders)`)}">${esc(xplFilled ? p.value : `{${n}}`)}</span>` : all;
  });
}
function explainHtml(x, o = {}) {
  if (!x) return '';
  const cmds = Object.entries(x.commands).filter(([k, c]) => c.template || ['configure', 'build', 'install', 'test'].includes(k));
  const cmdHtml = ([k, c]) => {
    if (!c.template) return `<div class="xcmd"><div class="row"><b>${esc(k)}</b><span class="meta">not run: ${esc(c.why || '')}</span></div></div>`;
    const src = c.source === 'generated' ? `generated (build system ${esc(x.build_system)})` : `written by hand in ${xref(x, x.layers[c.layer], o)} ${xlayer(x, c.layer)}`;
    const body = c.tokens
      ? c.tokens.map(t => `<span class="tk${t.key ? '' : ' fixed'}" style="--c:var(${t.key ? xcol(t.layer) : '--muted'})" title="${esc(t.key ? xhist(x, t.key) : 'build system ' + x.build_system)}">${xph(x, t.template, t.text)}</span>`
          + esc(t.sep ?? (k === 'configure' ? ' \\\n  ' : ' '))).join('')
      : xph(x, c.template, c.text);
    const cust = o.form && c.source === 'generated' && o.target
      ? `<button class="small" data-xcustom="${esc(k)}" title="Copy this generated command (as written, with its placeholders) into the ${esc(k)} field of “on ${esc(o.target)}”, to change it by hand there: for this build only; the others keep the generated one">Write by hand…</button>` : '';
    return `<div class="xcmd"><div class="row"><b>${esc(k)}</b><span class="meta">${src}</span>
      <span style="margin-left:auto" class="row">${cust}<button class="small" data-copy="${esc(c.text)}" title="Copy the command (placeholders filled in)">Copy</button></span></div>
      ${(w => w ? `<div class="meta">${esc(w)}</div>` : '')(c.source === 'generated' ? c.why : (c.why || '').split('; ').slice(1).join('; '))}
      <pre class="xtok">${body}</pre>
      ${c.generated ? `<details class="xgen" ${keepOpen('gen-' + k)}><summary class="meta">instead of the generated one</summary><pre>${esc(c.generated)}</pre></details>` : ''}</div>`;
  };
  const lrow = l => `<tr class="${l.empty ? 'xempty' : ''}"><td>${xlayer(x, l.n, true)}</td><td><b>${esc(l.name)}</b>${l.empty && l.name !== '(no environment)' ? ' <span class="meta">(nothing set)</span>' : ''}<div class="meta">${esc(l.why || '')}</div><div>${xref(x, l, o)}</div></td><td>${(l.decides || []).map(d => `<span class="xdec">${esc(d)}</span>`).join(' ')}</td></tr>`;
  const layers = `<table class="xtab"><tr><th></th><th>layer (a later one wins), why it applies, its table</th><th>decides</th></tr>
    ${x.layers.filter(l => l.name !== '(no environment)').map(lrow).join('')}
    ${x.inactive.map(l => `<tr class="xoff"><td><span class="xn" style="--c:var(--muted)">–</span></td><td><b>${esc(l.name)}</b><div class="meta">${esc(l.why)}</div><div>${xref(x, l, o)}</div></td><td></td></tr>`).join('')}</table>`;
  const values = x.values.length ? `<table class="xtab"><tr><th>value</th><th>now</th><th>how it came about, layer by layer</th></tr>
    ${x.values.map(v => `<tr class="${v.changed ? 'xchanged' : ''}"><td class="mono">${esc(v.key)}</td><td><code class="xfin" style="--c:var(${xcol(v.layer)})">${esc(xval(v.key, v.final))}</code></td>
      <td>${v.events.map((e, i) => xevent(x, v.key, e, i === v.events.length - 1 || ['append', 'reset'].includes(e.action))).join('<span class="xarr">→</span>')}</td></tr>`).join('')}</table>`
    : '<p class="meta">No values of a build system: the commands are as written in the layers.</p>';
  const env = x.environment, enotes = i => ((env || {}).notes || []).filter(n => n.line === i).map(n =>
    `<div class="xenvnote ${n.level}">${n.level === 'warn' ? '⚠ ' : ''}<code>${esc(n.var)}</code>: ${esc(n.note)}</div>`).join('');
  const envWarn = ((env || {}).notes || []).filter(n => n.level === 'warn');
  const envHtml = !env || (!env.lines.length && !env.notes.length) ? '' : `<div class="subhead" id="x-env">Environment <span class="help">env.sh: the env lines of the layers, sourced before every step (each in the colour of its layer); what compilers and build tools read of them, and whether it reaches them in this build</span></div>
    <div class="xenv">${env.lines.map((l, i) => `<div class="xenvl"><div class="row" style="flex-wrap:nowrap;align-items:baseline">${l.of ? `<span class="meta" title="the environment of a code it is built against">${esc(l.of)}</span>` : xlayer(x, l.layer, true)}
      <pre class="xtok" style="flex:1;margin:0"><span class="tk" style="--c:var(${l.of ? '--muted' : xcol(l.layer)})">${xph(x, l.template, l.text)}</span></pre></div>${enotes(i)}</div>`).join('')}${enotes(null)}
    ${env.lines.length ? '<p class="meta">A change of these lines makes the builds stale (their next build runs), but make and ninja do not notice a changed variable: what was compiled before stays as it was. <b>Clean</b> to rebuild everything with it.</p>' : ''}</div>`;
  const ph = Object.entries(x.placeholders);
  const phs = ph.length ? `<table class="xtab"><tr><th>placeholder</th><th>value</th><th>from</th></tr>${ph.map(([n, p]) => `<tr data-xphrow="${esc(n)}"><td class="mono">{${esc(n)}}</td>
    <td class="mono xwrap">${p.value === '' ? '<span class="meta">(empty)</span>' : esc(p.value)}</td><td>${p.layer !== null && p.layer !== undefined ? xlayer(x, p.layer, true) + ' ' : ''}<span class="meta">${esc(p.source)}</span></td></tr>`).join('')}</table>` : '';
  return `<div class="xpl">
    <div class="row xhead"><span>build system: <b>${esc(x.build_system)}</b> <span class="meta">${x.build_system !== 'custom' ? `— the commands are generated from the ${esc((BS[x.build_system] || {label: x.build_system}).label)} settings of the layers below; one written by hand in a layer replaces the generated one` : '— the commands are as written in the layers (the most specific one wins)'}</span></span>
      <label class="meta" style="margin-left:auto;display:inline-flex;gap:5px;align-items:center"><input type="checkbox" data-xfill ${xplFilled ? 'checked' : ''}>placeholders filled in</label></div>
    ${envWarn.length ? `<div class="banner warn">The environment: ${envWarn.map(n => `<code>${esc(n.var)}</code>`).join(', ')} ${envWarn.length > 1 ? 'do' : 'does'} not reach the build as written: see <a data-xenv>Environment</a> below.</div>` : ''}
    ${cmds.filter(([k]) => MAIN_CMDS.includes(k)).map(cmdHtml).join('')}
    ${(more => more.length ? `<details class="xmore" ${keepOpen('more')}><summary class="meta">${more.length} more: ${more.map(([k]) => esc(k)).join(', ')}</summary>${more.map(cmdHtml).join('')}</details>` : '')(cmds.filter(([k]) => !MAIN_CMDS.includes(k)))}
    ${envHtml}
    <div class="subhead">Order of precedence <span class="help">the layers of this build, least specific first: a later one wins; the colour of each part above is that of its layer</span></div>${layers}
    <div class="subhead">How each value came about <span class="help">set, changed, appended, reset or removed, layer by layer; earlier values struck through</span></div>${values}
    ${phs ? `<div class="subhead">Placeholders <span class="help">their values for this build and where they come from</span></div>${phs}` : ''}
    ${xprojectHtml(x)}${xcacheHtml(x, o)}</div>`;
}
// what the project's clone says (scan_cmake): the defaults of install and tests come from it, presets from it
function xprojectHtml(x) {
  const p = x.project;
  if (!p) return '';
  const at = a => a.length ? a.map(f => `<code>${esc(f)}</code>`).join(' ') : '<span class="meta">none</span>';
  if (p.facts) return `<div class="subhead">The project <span class="help">what its local clone has (<span class="mono">${esc(p.path)}</span>, the working tree): the defaults of the steps come from it</span></div>
    ${!p.found ? `<p class="cellerr">Not found there (${esc(x.build_system)}).</p>` : ''}
    ${p.facts.length ? `<table class="xtab">${p.facts.map(([k, v]) => `<tr><td>${esc(k)}</td><td class="xwrap">${esc(v)}</td></tr>`).join('')}</table>` : ''}
    ${p.error ? `<div class="cellerr">${esc(p.error)}</div>` : ''}`;
  return `<div class="subhead">The project <span class="help">what its local clone declares (<span class="mono">${esc(p.path)}</span>, the working tree): the defaults of install and tests come from it</span></div>
    ${!p.found ? '<p class="cellerr">No CMakeLists.txt there.</p>' : `<table class="xtab">
      <tr><td>CMake files</td><td>${p.files} (tracked), ${p.options} options declared (offered in the form's CMake fields)</td></tr>
      <tr><td>install() rules</td><td>${at(p.install)}</td></tr><tr><td>tests</td><td>${at(p.tests)}</td></tr>
      <tr><td>configure presets</td><td>${p.presets.length ? p.presets.map(n => `<code>${esc(n)}</code>`).join(' ') : '<span class="meta">none (CMakePresets.json)</span>'}${p.user_presets.length ? ` <span class="meta">· in CMakeUserPresets.json, not in a checkout: ${p.user_presets.map(esc).join(', ')}</span>` : ''}</td></tr></table>`}
    ${p.error ? `<div class="cellerr">${esc(p.error)}</div>` : ''}`;
}
// what CMake made of the -D of the configure command (its cache in the build directory, after the last configure)
let xCacheAll = false, xCacheFilter = '';
const XSTATE = {same: ['as asked', '--ok'], differs: ['differs', '--warn'], undeclared: ['not declared', '--err'], missing: ['not in the cache', '--muted'], shell: ['from the shell', '--muted']};
// (what a state that is not as asked means, and what to do: the popover of its name)
const XSTATE_HELP = {
  differs: ['CMake ended up with another value than the configure command asked for.',
    'Either the project sets it itself (<code>set(… FORCE)</code>, or a toolchain file), and then your value is overridden every time; or the cache is older than the command: it was written by an earlier configure, and the next one updates it. Build again (a changed configure command configures again) and Read again; if it still differs, it is the project.'],
  undeclared: ['The project never declares this option: no <code>option()</code> or <code>set(… CACHE …)</code> for it.',
    'CMake keeps the value (type UNINITIALIZED), but nothing reads it: probably misspelt, or not (or no longer) an option of this version of the project. Compare the name with the options under <i>The project</i>.'],
  missing: ['The cache has no entry for it at all.',
    'The cache was written by an earlier configure, before this option was in the command. The next configure adds it: build again, then Read again.']};
function xcPopHtml(r) {
  const [what, more] = XSTATE_HELP[r.state] || ['', ''];
  return `<div class="row" style="gap:8px"><b class="mono">${esc(r.name)}</b><span class="xst" style="--c:var(${XSTATE[r.state][1]})">${XSTATE[r.state][0]}</span></div>
    <table><tr><th>asked</th><td>${esc(r.asked)}</td></tr><tr><th>in the cache</th><td>${r.cached === null ? '<span class="meta">(none)</span>' : esc(r.cached)}${r.type ? ` <span class="meta">${esc(r.type)}</span>` : ''}</td></tr></table>
    <p>${what}</p><p class="meta">${more}</p>`;
}
function xcacheHtml(x, o) {
  const c = x.cache, read = o.cell ? `<button class="small" data-xcache title="Read CMakeCache.txt in the build directory on the machine now">${c ? 'Read again' : 'Read it'}</button>` : '';
  if (!c) return x.build_system === 'cmake' || (o.cell && x.build_system === 'custom') ? `<div class="subhead">CMake's cache <span class="help">what CMake made of the options: read after every configure</span>${read}</div><p class="meta">Not read yet (no configure of this build since${o.cell ? ', or read it now' : ''}).</p>` : '';
  const bad = c.compare.filter(r => r.state !== 'same' && r.state !== 'shell');
  const rows = c.compare.map(r => `<tr><td class="mono">${esc(r.name)}</td><td class="mono xwrap">${esc(r.asked)}</td><td class="mono xwrap">${r.cached === null ? '' : esc(r.cached)}${r.type ? ` <span class="meta">${esc(r.type)}</span>` : ''}</td>
    <td>${XSTATE_HELP[r.state] ? `<button class="xcbad xst" style="--c:var(${XSTATE[r.state][1]})" data-xcpop="${esc(xcPopHtml(r))}" title="What it means">${XSTATE[r.state][0]}</button>` : `<span class="xst" style="--c:var(${XSTATE[r.state][1]})">${XSTATE[r.state][0]}</span>`}${r.why ? `<div class="meta">${esc(r.why)}</div>` : ''}</td></tr>`).join('');
  const f = xCacheFilter.toLowerCase();
  const ents = c.entries.filter(e => (xCacheAll || !e.advanced) && (!f || (e.name + ' ' + e.help + ' ' + e.value).toLowerCase().includes(f)));
  return `<div class="subhead">CMake's cache <span class="help">what CMake made of the options of the configure command (its -D and its preset), as its CMakeCache.txt says (after ${c.build ? `build ${c.build}'s configure` : 'the last configure'}, read ${ago(c.at)}; the commands above may be newer)</span>${read}</div>
    ${bad.length ? `<p class="cellerr">${bad.length} not as asked: ${bad.map(r => `<button class="xcbad mono" data-xcpop="${esc(xcPopHtml(r))}" title="What it means">${esc(r.name)}</button>`).join(', ')}</p>` : ''}
    <table class="xtab"><tr><th>option</th><th>asked</th><th>in the cache</th><th></th></tr>${rows}</table>
    <details class="xcacheall" ${keepOpen('cache')}><summary class="meta">all ${c.entries.length} entries of the cache</summary>
      <div class="row" style="margin:6px 0"><input type="text" id="xc-filter" data-xcfilter placeholder="filter: name, value or help" value="${esc(xCacheFilter)}" style="flex:1">
        <label class="meta"><input type="checkbox" data-xcadv ${xCacheAll ? 'checked' : ''}>also advanced ones</label></div>
      <table class="xtab"><tr><th>name</th><th>value</th><th>type</th><th>help</th></tr>${ents.slice(0, 400).map(e => `<tr><td class="mono">${esc(e.name)}${e.advanced ? ' <span class="meta">adv.</span>' : ''}</td><td class="mono xwrap">${esc(e.value)}</td><td class="meta">${esc(e.type)}</td><td class="meta">${esc(e.help)}</td></tr>`).join('')}</table>
      ${ents.length > 400 ? `<p class="meta">${ents.length - 400} more: filter</p>` : ''}</details>`;
}
document.addEventListener('input', ev => {
  if (!ev.target.matches('[data-xcfilter]')) return;
  xCacheFilter = ev.target.value;
  const det = ev.target.closest('details'), pos = ev.target.selectionStart;
  if (ev.target.closest('#detail')) renderDetail(); else cmdPanelRender();
  const n = document.querySelector('[data-xcfilter]'); if (n) { n.focus(); n.setSelectionRange(pos, pos); }
});
let xcPopWas = null;  // (what the popover showed when the click began: a click on its own button closes it, light dismiss did)
document.addEventListener('pointerdown', ev => { const p = document.getElementById('xc-pop'); xcPopWas = p && p.matches(':popover-open') ? p.dataset.for : null; }, true);
document.addEventListener('click', ev => {  // (a cache entry not as asked: what it means, in a popover beside it)
  const b = ev.target.closest('[data-xcpop]');
  if (!b) return;
  if (xcPopWas === b.dataset.xcpop) { xcPopWas = null; const p = document.getElementById('xc-pop'); if (p.matches(':popover-open')) p.hidePopover(); return; }
  let pop = document.getElementById('xc-pop');
  if (!pop) { pop = document.createElement('div'); pop.id = 'xc-pop'; pop.className = 'xcpop'; pop.setAttribute('popover', 'auto'); document.body.append(pop); }
  pop.innerHTML = b.dataset.xcpop; pop.dataset.for = b.dataset.xcpop;
  pop.style.left = '0px'; pop.style.top = '0px';
  pop.showPopover();
  const r = b.getBoundingClientRect(), w = pop.offsetWidth, h = pop.offsetHeight;
  pop.style.left = Math.max(12, Math.min(r.left, innerWidth - w - 12)) + 'px';
  pop.style.top = (r.bottom + 6 + h > innerHeight - 12 ? Math.max(12, r.top - 6 - h) : r.bottom + 6) + 'px';
});
document.addEventListener('scroll', () => { const p = document.getElementById('xc-pop'); if (p && p.matches(':popover-open')) p.hidePopover(); }, true);
document.addEventListener('click', async ev => {
  const b = ev.target.closest('[data-xcache]');
  if (!b) return;
  pulse(b, true);
  try { await api('/api/cmake-cache', {code: app.sel.code, machine: app.sel.machine, variant: app.sel.variant}); await loadCell(); }
  catch (e) { toast(e.message, 6000); } finally { pulse(b, false); }
});
document.addEventListener('change', ev => {
  if (ev.target.matches('[data-xcadv]')) { xCacheAll = ev.target.checked; if (ev.target.closest('#detail')) renderDetail(); else cmdPanelRender(); }
});
document.addEventListener('change', ev => {
  if (!ev.target.matches('[data-xfill]')) return;
  xplFilled = ev.target.checked;
  if (ev.target.closest('#detail')) renderDetail(); else cmdPanelRender();
});

// The code form's command panel: how the commands of one of its builds come about with the form as it is (not
// saved), updated as you type.
let cmdOpen = false, cmdWant = {machine: null, variant: null}, cmdTimer = null, cmdSeq = 0;
function cmdPanelHtml() {
  return `<div id="cmdpanel"><div class="row"><b>Commands</b><select id="cmd-target" title="the build shown">${(app.cmdData && app.cmdData.targets || []).map(([m, v]) =>
      `<option value="${esc(JSON.stringify([m, v]))}" ${app.cmdData.machine === m && app.cmdData.variant === v ? 'selected' : ''}>${esc(m)}${v !== 'default' ? ':' + esc(v) : ''}</option>`).join('')}</select>
    <span class="meta" id="cmd-state"></span><span style="margin-left:auto"><button class="small" data-cmd-close>✕</button></span></div>
    <p class="help">With the settings as they are in the form, not saved yet: how the commands of this build come about.</p>
    <div id="cmd-body"><p class="meta">Loading…</p></div></div>`;
}
function cmdPanelRender() {
  const b = $('#cmd-body');
  if (!b) return;
  const d = app.cmdData;
  if (!d) return;
  const sel = $('#cmd-target');
  if (sel) sel.innerHTML = (d.targets || []).map(([m, v]) => `<option value="${esc(JSON.stringify([m, v]))}" ${d.machine === m && d.variant === v ? 'selected' : ''}>${esc(m)}${v !== 'default' ? ':' + esc(v) : ''}</option>`).join('');
  const keep = b.scrollTop;
  b.innerHTML = (d.error ? `<div class="err-inline">${esc(d.error)}</div>` : '')
    + (d.explain ? explainHtml(d.explain, {code: app.cfgSel && app.cfgSel.name || '', form: app.cfgTab === 'form', target: d.machine}) : '');
  b.scrollTop = keep;
}
async function cmdRefresh() {
  if (!app.cfgSel || app.cfgSel.kind !== 'codes' || !($('#cmdpanel') || $('#cfg-ph'))) return;  // (Commands, or the placeholders' values)
  const seq = ++cmdSeq, st = $('#cmd-state');
  let body;
  try {
    body = app.cfgTab === 'toml' ? {raw: $('#cfg-raw').value} : (f => ({form: f, new_name: f.name}))(gatherForm());
  } catch (e) { app.cmdData = {...(app.cmdData || {}), explain: null, error: e.message}; cfgPhRender(); return cmdPanelRender(); }
  if (st) st.textContent = 'updating…';
  try {
    const r = await api('/api/config/explain', {...body, name: app.cfgSel.name || '', machine: cmdWant.machine, variant: cmdWant.variant});
    if (seq !== cmdSeq) return;
    app.cmdData = r;
    cmdPanelRender(); cfgPhRender();
  } catch (e) { if (seq === cmdSeq) { app.cmdData = {...(app.cmdData || {}), explain: null, error: e.message}; cmdPanelRender(); cfgPhRender(); } }
  const st2 = $('#cmd-state'); if (st2 && seq === cmdSeq) st2.textContent = '';
}
const cmdLater = () => { clearTimeout(cmdTimer); cmdTimer = setTimeout(cmdRefresh, 500); };
for (const evn of ['input', 'change']) document.addEventListener(evn, ev => {
  if (ev.target.id === 'cmd-target' || ev.target.id === 'cph-target') { [cmdWant.machine, cmdWant.variant] = JSON.parse(ev.target.value); return cmdRefresh(); }
  if ((cmdOpen || $('#cfg-ph')) && ev.target.closest('#cfg-editor') && !ev.target.closest('#cmdpanel, #cfg-ph')) cmdLater();
  if (ev.target.closest('#cfg-editor [data-cpanel]')) cfgFlowsRender();
});
document.addEventListener('click', ev => {
  const t = ev.target;
  if (t.closest('[data-cmd-open]')) { cmdOpen = !cmdOpen; renderCfgEditorKeep(); return; }
  if (t.closest('[data-cmd-close]')) { cmdOpen = false; renderCfgEditorKeep(); return; }
  const xp = !t.closest('[data-jenv], [data-jblk], .jfile') && t.closest('.xpl [data-xph]');  // (a caret in it, or the file it opened: theirs only)
  if (xp) {  // (a placeholder in a command: its row under Placeholders, highlighted)
    const row = [...xp.closest('.xpl').querySelectorAll('tr[data-xphrow]')].find(r => r.dataset.xphrow === xp.dataset.xph);
    if (row) { row.scrollIntoView({behavior: 'smooth', block: 'center'}); row.classList.remove('xhl'); void row.offsetWidth; row.classList.add('xhl'); }
    return;
  }
  if (t.closest('[data-xenv]')) { const e = t.closest('.xpl').querySelector('#x-env'); if (e) e.scrollIntoView({behavior: 'smooth', block: 'start'}); return; }
  const r = t.closest('[data-xref]');
  if (r) { ev.preventDefault(); return xgoto(JSON.parse(r.dataset.xref)); }
  const cu = t.closest('[data-xcustom]');
  if (cu) return xcustomise(cu.dataset.xcustom);
});
// The command panel opens or closes without losing what is being typed: the editor keeps its fields.
function renderCfgEditorKeep() {
  const ed = $('#cfg-editor .editor');
  if (!ed) return;
  ed.classList.toggle('withcmd', cmdOpen);
  const p = $('#cmdpanel');
  if (cmdOpen && !p) { ed.insertAdjacentHTML('beforeend', cmdPanelHtml()); app.cmdData = null; cmdRefresh(); }
  if (!cmdOpen && p) p.remove();
  const b = ed.querySelector('[data-cmd-open]'); if (b) b.classList.toggle('on', cmdOpen);
}
function subToggle(sub, open) {
  if (open === !sub.classList.contains('closed')) return;
  if (!open) {  // (its line: what it says now)
    const s = sub.querySelector(':scope > .row .subsum');
    if (s) s.textContent = subSumOf(gatherLayer(sub), sub.dataset.layer);
  }
  sub.classList.toggle('closed', !open);
  const k = sub.querySelector(':scope > .row [data-key]'), k2 = sub.querySelector(':scope > .row [data-key2]');
  const key = subKey(sub.dataset.layer, sub.dataset.layer === 'runenvs' ? sub.dataset.subname : (k ? k.dataset.orig || k.value : '') + (k2 ? '=' + k2.value : ''));
  open ? subOpen.add(key) : subOpen.delete(key);
}
document.addEventListener('click', ev => {
  const row = ev.target.closest('.sub.coll > .row');
  if (!row || (ev.target.closest('input, button, select, label, textarea') && !ev.target.closest('[data-subtog]'))) return;
  const sub = row.parentElement;
  subToggle(sub, sub.classList.contains('closed'));
});
function xblock(ref) {  // the form's block of a layer ([kind, key, key2])
  const ed = $('#cfg-editor .editor');
  if (!ed || !ref) return null;
  if (ref[0] === 'code') return ed;
  return [...ed.querySelectorAll(`.sub[data-layer="${ref[0]}"]`)].find(b => {
    const k = b.querySelector('[data-key]'), k2 = b.querySelector('[data-key2]');
    return k && k.value.trim() === ref[1] && (ref[0] !== 'by' || (k2 && k2.value.trim() === ref[2]));
  }) || null;
}
function xgoto(ref) {
  const b = xblock(ref);
  if (!b) return toast(`Not in the form (yet): ${ref.join(' ')}`);
  if (b.classList.contains('coll')) subToggle(b, true);
  const el = ref[0] === 'code' ? b.querySelector('[data-cpanel="build"] .fields') || b.querySelector('.fields') : b;
  const p = el.closest('[data-cpanel]'); if (p) cfgGoStep(p.dataset.cpanel, true);
  el.scrollIntoView({behavior: 'smooth', block: 'start'});
  el.classList.remove('flash'); void el.offsetWidth; el.classList.add('flash');
}
function xcustomise(cmd) {
  const d = app.cmdData, c = d && d.explain && d.explain.commands[cmd];
  if (!c || !c.template) return;
  let b = xblock(['on', d.machine]);
  if (!b) { $('#cfg-on').insertAdjacentHTML('beforeend', onBlock(d.machine, EMPTY_LAYER, true)); b = xblock(['on', d.machine]); bsMode(); }
  subToggle(b, true);
  const f = b.querySelector(`.lf[data-lf="${cmd}"]`);
  if (f) f.classList.remove('off');
  const add = b.querySelector(`[data-lfadd="${cmd}"]`); if (add) add.hidden = true;
  const ta = b.querySelector(`[data-f="${cmd}"]`);
  if (ta.value.trim() && !confirm(`on ${d.machine} has a ${cmd} command already: replace it?`)) return;
  ta.value = c.template;
  ta.dispatchEvent(new Event('input', {bubbles: true}));
  app.cfgDirty = true;
  xgoto(['on', d.machine]);
  toast(`The generated ${cmd} command is now in “on ${d.machine}”: change it there (Save to keep it)`, 6000);
}

// The settings of a build system in a layer ([… .cmake], [… .make], [… .autotools], [… .meson]): fields of their own
// (BS: per system, [key, kind, label, options]; kind map: NAME = value lines, names: words, list: words (appended;
// reset), words: a list that is replaced, text, tri: as before / yes / no), kept as JSON in a hidden data-f=SYSTEM.
const FLAG_LISTS = (pairs, via) => pairs.map(([k, n, v]) => [k, 'list', n, {hint: via(v || n)}]);
const BS = {
  cmake: {label: 'CMake', what: 'options, compilers and flags the configure command is generated from', fields: [
    ['preset', 'text', 'preset', {list: 'preset', ph: 'none', hint: "a configure preset of the project's CMakePresets.json: <code>--preset NAME</code>; the options here win over its cacheVariables"}],
    ['options', 'map', 'options', {add: true, ph: 'Kokkos_ENABLE_CUDA = true\nKokkos_ARCH_{kokkos_arch} = true\nGPU_TARGETS = {gpu_arch}',
      hint: 'NAME = value, one per line: -DNAME=value (true/false: ON/OFF); {var} in a name: one option per element of a list var. Not CMAKE_BUILD_TYPE (build type), CMAKE_*_FLAGS (the flags below) or CMAKE_*_COMPILER (compilers)'}],
    ['unset', 'names', 'unset', {ph: 'Kokkos_ENABLE_OPENMP', hint: 'options of the layers before that this one removes'}],
    ['compilers', 'map', 'compilers', {str: true, ph: 'C = gcc\nCXX = g++', hint: 'LANG = compiler (C, CXX, CUDA, HIP, Fortran): -DCMAKE_LANG_COMPILER'}],
    ...FLAG_LISTS([['c_flags', 'C flags', 'C'], ['cxx_flags', 'C++ flags', 'CXX'], ['cuda_flags', 'CUDA flags', 'CUDA'], ['hip_flags', 'HIP flags', 'HIP'], ['fortran_flags', 'Fortran flags', 'Fortran'], ['linker_flags', 'linker flags', 'EXE_LINKER']], v => `-DCMAKE_${v}_FLAGS`),
    ['args', 'list', 'more arguments', {ph: '--log-level=VERBOSE'}],
    ['generator', 'text', 'generator', {ph: "CMake's default (e.g. Ninja)"}],
    ['install', 'tri', 'install step', {what: 'cmake --install {build}'}], ['tests', 'tri', 'tests', {what: 'ctest --test-dir {build}'}]]},
  make: {label: 'make', what: 'what make is called with (build, install, test); no configure step', fields: [
    ['dir', 'text', 'directory', {ph: '(the source)', hint: 'make -C DIR, relative to the source'}],
    ['file', 'text', 'makefile', {ph: 'Makefile', hint: 'make -f FILE'}],
    ['targets', 'words', 'targets', {ph: 'lib', hint: "what make builds here (empty: the Makefile's first target); a later layer's replace these. Build only these targets (above) picks among them: each in the directory that lists it"}],
    ['variables', 'map', 'variables', {add: true, ph: 'OPT = -O3\nCC = mpicc', hint: "NAME = value on the command line (make NAME=value): over the Makefile's own assignments of NAME"}],
    ['environment', 'map', 'environment', {add: true, ph: 'GPU_ARCH = {gpu_arch}', hint: 'NAME = value in the environment of make: only where the Makefile leaves it to it (NAME ?= …, or not set)'}],
    ['unset', 'names', 'unset', {hint: 'variables (or environment) of the layers before that this one removes'}],
    ...FLAG_LISTS([['cflags', 'CFLAGS'], ['cxxflags', 'CXXFLAGS'], ['fflags', 'FFLAGS'], ['cppflags', 'CPPFLAGS'], ['ldflags', 'LDFLAGS']],
      v => `in the environment: the Makefile's ${v} += … adds to them (one that sets ${v} = … itself ignores them: use variables)`),
    ['programs', 'list', 'programs', {ph: 'meson_new check2', hint: 'files the build makes (relative to the directory), copied into {prefix}/bin at install'}],
    ['libraries', 'list', 'libraries', {ph: 'libfoo.a', hint: 'copied into {prefix}/lib at install'}],
    ['headers', 'list', 'headers', {ph: 'include/foo.h', hint: 'copied into {prefix}/include at install'}],
    ['prefix_var', 'text', 'prefix variable', {ph: 'from the Makefile: PREFIX or prefix', hint: 'make install VAR={prefix}'}],
    ['install_target', 'text', 'install target', {ph: 'install'}], ['test_target', 'text', 'test target', {ph: 'from the Makefile: test or check'}],
    ['install', 'tri', 'install step', {what: 'make install (default: if the Makefile has an install target; the files above are copied either way)'}], ['tests', 'tri', 'tests', {what: 'make test'}]]},
  autotools: {label: 'autotools', what: 'the arguments of configure (out of the source, in {build}); make builds, installs and checks', fields: [
    ['enable', 'map', 'enable', {add: true, ph: 'shared = true\nfast = false', hint: 'NAME = true / false / value: --enable-NAME, --disable-NAME, --enable-NAME=value'}],
    ['with', 'map', 'with', {add: true, ph: 'mpi = /opt/mpi\nblas = false', hint: 'NAME = value / true / false: --with-NAME=value, --with-NAME, --without-NAME'}],
    ['variables', 'map', 'variables', {ph: 'CC = mpicc', hint: 'NAME = value as arguments of configure (CC, CXX, FC, …: configure keeps them)'}],
    ['unset', 'names', 'unset'],
    ...FLAG_LISTS([['cflags', 'CFLAGS'], ['cxxflags', 'CXXFLAGS'], ['fflags', 'FCFLAGS'], ['cppflags', 'CPPFLAGS'], ['ldflags', 'LDFLAGS']], v => `${v}="…" as an argument of configure`),
    ['args', 'list', 'more arguments', {ph: '--disable-silent-rules'}],
    ['bootstrap', 'tri', 'autoreconf', {what: 'autoreconf -fi first, if the source has no configure script (default: if the repository has none)'}],
    ['install', 'tri', 'install step', {what: 'make install'}], ['tests', 'tri', 'tests', {what: 'make check'}]]},
  meson: {label: 'meson', what: 'the options of meson setup; meson compile, install and test', fields: [
    ['options', 'map', 'options', {add: true, ph: 'fast = true\nblock = 8', hint: 'NAME = value, one per line: -DNAME=value (the build type: --buildtype from build type)'}],
    ['unset', 'names', 'unset'],
    ...FLAG_LISTS([['c_args', 'c_args'], ['cpp_args', 'cpp_args'], ['fortran_args', 'fortran_args'], ['c_link_args', 'c_link_args'], ['cpp_link_args', 'cpp_link_args']], v => `-D${v}="…"`),
    ['args', 'list', 'more arguments', {ph: '--wrap-mode=nodownload'}],
    ['backend', 'text', 'backend', {ph: 'ninja'}],
    ['install', 'tri', 'install step', {what: 'meson install'}], ['tests', 'tri', 'tests', {what: 'meson test'}]]},
};
const cmShowVal = v => typeof v === 'boolean' || typeof v === 'number' ? String(v)
  : /^(true|false|-?\d+(\.\d+)?)$/.test(v) || /^\s|\s$|^"/.test(v) || v === '' ? JSON.stringify(v) : v;
const cmShowList = a => (a || []).map(x => /\s|^$/.test(x) ? JSON.stringify(x) : x).join(' ');
function cmParseVal(t) {
  t = t.trim();
  if (t === 'true' || t === 'false') return t === 'true';
  if (/^-?\d+(\.\d+)?$/.test(t)) return Number(t);
  if (/^".*"$/.test(t)) { try { return JSON.parse(t); } catch { return t.slice(1, -1); } }
  if (/^'.*'$/.test(t)) return t.slice(1, -1);
  return t;
}
function cmParseList(t) {
  const out = [];
  for (const m of (t || '').matchAll(/"((?:[^"\\]|\\.)*)"|'([^']*)'|(\S+)/g)) out.push(m[1] !== undefined ? m[1].replace(/\\(.)/g, '$1') : m[2] !== undefined ? m[2] : m[3]);
  return out;
}
// make with several Makefiles: [… .make.dirs.DIR], a block per directory (its own fields; skip in a layer)
const MAKE_TOP_ONLY = ['dir', 'file', 'targets', 'programs', 'libraries', 'headers'];  // (with directories: each says its own)
const MAKE_DIR_FIELDS = () => BS.make.fields.filter(([k]) => k !== 'dir');
const MAKE_DIR_MAIN = ['targets', 'variables', 'programs'];  // (a Makefile's block: these shown, the others behind + links)
function bsFieldsHtml(sys, fields, c, inherit, hide = [], show = null) {  // (show: the keys shown while empty; the others behind + links)
  const rs = new Set(c.reset || []);
  const field = ([k, kind, label, o = {}]) => {
    const ph = esc(inherit && ['text'].includes(kind) ? 'as before' : (o.ph || ''));
    const hint = o.hint ? `<div class="hint">${o.hint}</div>` : '';
    let body;
    if (kind === 'map') {
      const text = Object.entries(c[k] || {}).map(([n, v]) => `${n} = ${o.str ? v : cmShowVal(v)}`).join('\n');
      body = `<label>${label}</label><div><textarea data-c="${k}" data-lang="toml" rows="${Math.min(20, Math.max(2, text.split('\n').length + 1))}" spellcheck="false" placeholder="${esc(o.ph || '')}">${esc(text)}</textarea>
        ${o.add ? `<input type="text" class="mono bs-add" data-add="${k}" list="bs-${sys}-${k}" placeholder="+ one the project declares (type to search)" spellcheck="false">` : ''}${hint}</div>`;
    } else if (kind === 'tri') {
      body = `<label>${label}</label><div><select data-c="${k}">${[['', inherit ? 'as before' : 'as the project has it'], ['true', 'yes'], ['false', 'no']].map(([v, n]) =>
        `<option value="${v}" ${String(c[k] ?? '') === v ? 'selected' : ''}>${n}</option>`).join('')}</select> <span class="hint">${o.what || ''}</span></div>`;
    } else {
      const val = kind === 'text' ? (c[k] || '') : kind === 'names' ? (c[k] || []).join(' ') : cmShowList(c[k]);
      body = `<label>${label}</label><div><div class="row" style="flex-wrap:nowrap"><input type="text" class="mono" data-c="${k}" value="${esc(val)}" spellcheck="false" placeholder="${ph}" style="flex:1"${o.list ? ` list="bs-${sys}-${o.list}"` : ''}>
        ${kind === 'list' && inherit ? `<label class="help" style="white-space:nowrap" title="drop what the layers before added to ${k}, then add these"><input type="checkbox" data-creset="${k}" ${rs.has(k) ? 'checked' : ''}>reset</label>` : ''}</div>${hint}</div>`;
    }
    return `<div class="bsf${hide.includes(k) && !(k in c) ? ' hide' : ''}${(inherit || show) && !(k in c) && !rs.has(k) && !(show || []).includes(k) ? ' off' : ''}" data-k="${k}">${body}</div>`;
  };
  return fields.map(field).join('');
}
// In a layer only the settings it has are shown; links add the others (the build system's ones: in its row of links)
const bsAddLinks = (sys, fields, c, dirs) => (dirs ? `<a data-bsadd="dirs" data-sys="make" ${c.dirs ? 'hidden' : ''}>+ a Makefile's own</a>` : '')
  + fields.filter(([k]) => !dirs || !MAKE_TOP_ONLY.includes(k)).map(([k, , label]) => `<a data-bsadd="${k}" data-sys="${sys}" ${k in c || (c.reset || []).includes(k) ? 'hidden' : ''}>+ ${label}</a>`).join('');
const BT_SYS = ['cmake', 'meson'];  // (the build systems with a build type of their own: -DCMAKE_BUILD_TYPE, --buildtype)
function bsLayerLinks(l) {
  return Object.entries(BS).map(([sys, spec]) => {
    let c = {}; try { c = l[sys] ? JSON.parse(l[sys]) : {}; } catch { c = {}; }
    const bt = BT_SYS.includes(sys) ? `<a data-lfadd="build_type" ${l.build_type && String(l.build_type).trim() ? 'hidden' : ''}>+ build type</a>` : '';
    return `<span class="lfadd-sys" data-sys="${sys}"><span class="help">${spec.label}:</span> ${bt}${bsAddLinks(sys, spec.fields, c, sys === 'make')}</span>`;
  }).join('');
}
const bsDirHtml = (name, c, inherit) => `<div class="bs-dir">
  <div class="row"><b>Makefile in</b><input type="text" class="mono" data-dirname value="${esc(name)}" placeholder="main, or . (the source itself)" list="bs-make-dirs" spellcheck="false" style="max-width:300px" title="its directory, relative to the source (make -C DIR); . is the source itself. The list: the directories of the clone with a Makefile">
    ${inherit ? `<label class="meta" title="no make call in this directory for the builds of this layer"><input type="checkbox" data-dirskip ${c.skip ? 'checked' : ''}> skip here</label>` : ''}
    <span style="margin-left:auto"><button class="small" data-dirrm>Remove</button></span></div>
  <div class="bs-dirinfo meta"></div>
  <div class="fields">${bsFieldsHtml('make', MAKE_DIR_FIELDS(), c, inherit, [], inherit ? null : MAKE_DIR_MAIN)}</div>
  <div class="lfadd bsadd">${bsAddLinks('make', MAKE_DIR_FIELDS().filter(([k]) => inherit || !MAKE_DIR_MAIN.includes(k)), c)}</div></div>`;
function bsHtml(sys, l, inherit) {
  const spec = BS[sys];
  let c = {};
  try { c = l[sys] ? JSON.parse(l[sys]) : {}; } catch { c = {}; }
  const has = Object.keys(c).length > 0, dirs = c.dirs || {};
  const nd = Object.keys(dirs).length;
  // make: each Makefile a block of its own ([… .make.dirs.DIR], "." the source itself), added with a button; what all
  // of them share in a part of its own, shown with several (or when set). A layer: its own settings of a Makefile.
  const dirsHtml = sys !== 'make' ? '' : `<div class="bs-dirsgrp${inherit && !nd ? ' off' : ''}">${inherit ? `<div class="subhead">Makefiles <span class="help">the settings of a Makefile in this layer (over those of the layers before); skip here: no make call there</span></div>` : ''}
      <div class="bs-dirs">${Object.entries(dirs).map(([n, dc]) => bsDirHtml(n, dc, inherit)).join('')}</div>
      ${inherit ? '' : `<p class="meta bs-nodirs">No Makefile yet: make runs in the source itself, with its first target. Add each directory with a Makefile (<code>.</code>: the source itself); with several, make runs in each, one after the other in this order.</p>`}
      <button class="small" data-diradd>+ Add directory with Makefile</button></div>`;
  const sharedSet = sys === 'make' && BS.make.fields.some(([k]) => !MAKE_TOP_ONLY.includes(k) && k in c);
  const fieldsHtml = sys === 'make' && !inherit
    ? `<div class="fields">${bsFieldsHtml(sys, spec.fields, c, false, MAKE_TOP_ONLY, [])}</div><div class="lfadd bsadd">${bsAddLinks('make', spec.fields.filter(([k]) => !MAKE_TOP_ONLY.includes(k)), c)}</div>`
    : `<div class="fields">${bsFieldsHtml(sys, spec.fields, c, inherit, sys === 'make' ? MAKE_TOP_ONLY : [])}</div>`;
  return `<details class="bsys${has ? ' has' : ''}${nd ? ' has-dirs' : ''}${nd > 1 ? ' many' : ''}" data-sys="${sys}" ${has ? 'open' : ''} style="grid-column:1/-1"><summary class="subhead" style="cursor:pointer">${spec.label} <span class="help">${inherit
        ? 'added to those of the layers before: by name (these win), lists appended, removed with unset'
        : spec.what + '; the layers below add to them and change them'}</span></summary>
      <input type="hidden" data-f="${sys}" value="${esc(has ? JSON.stringify(c) : '')}">
      ${sys === 'make' && !inherit ? `${dirsHtml}<details class="bs-shared${sharedSet ? ' has' : ''}" open><summary class="subhead" style="cursor:pointer">Settings for every Makefile <span class="help">what each of them gets (variables, flags …); a Makefile's own settings win</span></summary>${fieldsHtml}</details>`
        : fieldsHtml + dirsHtml}<div class="verr bs-err" hidden></div></details>`;
}
const bsAll = (l, inherit) => Object.keys(BS).map(sys => bsHtml(sys, l, inherit)).join('');
function bsRead(fields, own, root, errs, where) {  // (the fields of a block → its table)
  const out = {};
  const get = k => [...root.querySelectorAll(`[data-c="${k}"]`)].find(own);
  for (const [k, kind, label, o = {}] of fields) {
    const el = get(k);
    if (!el) continue;
    if (kind === 'map') {
      const m = {};
      el.value.split('\n').forEach((line, i) => {
        if (!line.trim() || line.trim().startsWith('#')) return;
        const x = line.match(/^\s*("[^"]+"|[^=\s]+)\s*=\s*(.*)$/);
        if (!x) return errs.push(`${where}${label}, line ${i + 1}: NAME = value`);
        m[x[1].replace(/^"|"$/g, '')] = o.str ? x[2].trim().replace(/^"(.*)"$/, '$1') : cmParseVal(x[2]);
      });
      if (Object.keys(m).length) out[k] = m;
    } else if (kind === 'tri') { if (el.value) out[k] = el.value === 'true'; }
    else if (kind === 'text') { if (el.value.trim()) out[k] = el.value.trim(); }
    else { const a = cmParseList(el.value); if (a.length) out[k] = a; }
  }
  const rs = [...root.querySelectorAll('[data-creset]')].filter(e => own(e) && e.checked).map(e => e.dataset.creset);
  if (rs.length) out.reset = rs;
  return out;
}
function bsSync(det) {  // the fields → the hidden JSON; errors under them
  const sys = det.dataset.sys, errs = [];
  const out = bsRead(BS[sys].fields, e => e.closest('details.bsys') === det && !e.closest('.bs-dir'), det, errs, '');
  const blocks = [...det.querySelectorAll('.bs-dir')];
  if (blocks.length) {
    const dirs = {};
    for (const b of blocks) {
      const name = b.querySelector('[data-dirname]').value.trim().replace(/\/+$/, '');
      const dc = bsRead(MAKE_DIR_FIELDS(), e => e.closest('.bs-dir') === b, b, errs, `${name || '(a directory)'}: `);
      const sk = b.querySelector('[data-dirskip]');
      if (sk && sk.checked) dc.skip = true;
      if (!name) { if (Object.keys(dc).length) errs.push('a directory without its name'); continue; }
      if (name in dirs) errs.push(`directory ${name} twice`);
      dirs[name] = dc;
    }
    if (Object.keys(dirs).length) out.dirs = dirs;
    const both = MAKE_TOP_ONLY.filter(k => k in out);
    if (both.length) errs.push(`with directories, ${both.join(', ')} belong${both.length === 1 ? 's' : ''} into each directory: see the field${both.length === 1 ? '' : 's'} marked above`);
  }
  det.classList.toggle('has-dirs', blocks.length > 0); det.classList.toggle('many', blocks.length > 1);
  const sh = det.querySelector(':scope > .bs-shared');
  if (sh) sh.classList.toggle('has', Object.keys(out).some(k => k !== 'dirs'));
  if (det.closest('.sub')) for (const a of det.parentElement.querySelectorAll(`:scope > .lfadd [data-bsadd][data-sys="${sys}"]`))  // (in a layer: with directories, no links to the top's own fields of one)
    if (MAKE_TOP_ONLY.includes(a.dataset.bsadd)) a.classList.toggle('hide', blocks.length > 0);
  for (const f of det.querySelectorAll(':scope > .fields > .bsf, :scope > .bs-shared > .fields > .bsf')) {  // (make: a Makefile's own fields at the top only while set, from a TOML before directories)
    const el = f.querySelector('[data-c]');
    f.classList.toggle('hide', sys === 'make' && MAKE_TOP_ONLY.includes(f.dataset.k) && el && !el.value.trim());
    const bad = blocks.length > 0 && MAKE_TOP_ONLY.includes(f.dataset.k) && el && !!el.value.trim();  // (set here and directories below: the field says so)
    el && el.classList.toggle('invalid', bad);
    let m = f.querySelector(':scope .verr.bs-top');
    if (bad && !m) { m = document.createElement('div'); m.className = 'verr bs-top'; el.closest('.row, div').after(m); }
    if (m) {
      if (!bad) m.remove();
      else m.innerHTML = f.dataset.k === 'dir' ? 'With directories, their names say where make runs: clear this.'
        : f.dataset.k === 'file' ? 'With directories, each says its own makefile (its <i>makefile</i> field): move it into the directories below, or clear it.'
        : `With directories, each has its own ${f.dataset.k}: move ${f.dataset.k === 'targets' ? 'these' : 'them'} into the directory ${f.dataset.k === 'targets' ? 'they belong to' : 'that makes them'} below, then clear this.`;
    }
  }
  det.querySelector(`input[data-f="${sys}"]`).value = Object.keys(out).length ? JSON.stringify(out) : '';
  const er = det.querySelector('.bs-err');
  er.hidden = !errs.length; er.textContent = errs.join('; ');
  det.classList.toggle('bad', errs.length > 0);
}
function bsDirInfo(b) {  // (what the clone's Makefile in a directory has: its targets to add, its variables offered)
  const d = cmProject[app.cfgSel && app.cfgSel.name + ':make'] || {}, name = b.querySelector('[data-dirname]').value.trim().replace(/\/+$/, '');
  const m = (d.dirs || []).find(x => x.name === name), info = b.querySelector('.bs-dirinfo');
  const i = (d.dirs || []).indexOf(m);
  for (const inp of b.querySelectorAll('input.bs-add')) {
    inp.setAttribute('list', m ? `bs-mkd-${i}` : 'bs-make-none');
    inp.placeholder = m && m.variables.length ? `+ one of the ${m.variables.length} ${esc(name)}/${m.file} sets (type to search)` : '+ a name';
  }
  if (!name) { info.innerHTML = ''; return; }
  info.innerHTML = !d.dirs ? '' : !m ? `<span class="cellerr">no Makefile in ${esc(name)} of the clone</span>`
    : `${esc(name)}/${esc(m.file)}: ${m.targets.length ? 'targets ' + m.targets.slice(0, 24).map(t => `<code class="phchip" data-dirtarget="${esc(t)}" title="add ${esc(t)} to the targets">${esc(t)}</code>`).join(' ') : 'no targets found'}`;
}
document.addEventListener('click', ev => {
  const rm = ev.target.closest('[data-dirrm]'), tg = ev.target.closest('[data-dirtarget]');
  if (rm) { const det = rm.closest('details.bsys'); rm.closest('.bs-dir').remove(); bsSync(det); app.cfgDirty = true; return; }
  if (tg) {
    const inp = [...tg.closest('.bs-dir').querySelectorAll('[data-c="targets"]')].find(e => e.closest('.bs-dir') === tg.closest('.bs-dir'));
    const have = cmParseList(inp.value);
    if (!have.includes(tg.dataset.dirtarget)) { inp.value = [...have, tg.dataset.dirtarget].join(' '); inp.dispatchEvent(new Event('input', {bubbles: true})); }
  }
});
function bsAddDir(det) {  // (a Makefile: a block with its directory to name, then its settings)
  det.querySelector('.bs-dirsgrp').classList.remove('off'); det.classList.add('shown'); det.open = true;
  det.querySelector('.bs-dirs').insertAdjacentHTML('beforeend', bsDirHtml('', {}, !!det.closest('.sub')));
  const b = [...det.querySelectorAll('.bs-dir')].pop();
  bsDirInfo(b); bsSync(det); app.cfgDirty = true;
  b.querySelector('[data-dirname]').focus();
}
document.addEventListener('click', ev => {
  const a = ev.target.closest('[data-diradd]');
  if (a) bsAddDir(a.closest('details.bsys'));
});
for (const evn of ['input', 'change']) document.addEventListener(evn, ev => {
  if (ev.target.matches('input.bs-add')) { if (evn === 'change') bsAddName(ev.target); return; }
  if (ev.target.matches('[data-dirname]')) bsDirInfo(ev.target.closest('.bs-dir'));
  const det = ev.target.closest('details.bsys');
  if (det && !ev.target.matches('input[type=hidden]')) bsSync(det);
  if (ev.target.matches('select[data-f=build_system]')) { bsMode(); if (app.cfgSel && app.cfgSel.kind === 'codes') bsOffer(app.cfgSel.name); }
});
// What the fields offer: the names the project declares (CMake options, a Makefile's variables, configure's --enable
// and --with, meson's options) and, for CMake, those in the caches of its builds and its presets (/api/project-names).
let cmProject = {};
async function bsOffer(code) {
  if (!code) return;
  const sel = $('#cfg-editor .editor select[data-f=build_system]'), system = sel ? sel.value : '', key = code + ':' + system;
  if (system === 'custom') return;
  const fill = d => {
    const ed = $('#cfg-editor .editor');
    if (!ed || !app.cfgSel || app.cfgSel.name !== code) return;
    let dl = $('#bs-lists');
    if (!dl) { ed.insertAdjacentHTML('beforeend', '<div id="bs-lists" hidden></div>'); dl = $('#bs-lists'); }
    dl.innerHTML = Object.entries(d.maps || {}).map(([k, xs]) => `<datalist id="bs-${esc(d.system)}-${esc(k)}">${xs.map(o => `<option value="${esc(o.name)}">${esc((o.help || '').slice(0, 90))}${o.type ? ` — ${esc(o.type)} ${esc(o.default ?? '')}` : ''}${o.src ? ` (${esc(o.src)})` : ''}</option>`).join('')}</datalist>`).join('')
      + `<datalist id="bs-cmake-preset">${(d.presets || []).map(n => `<option value="${esc(n)}">`).join('')}</datalist>`
      + (d.dirs ? `<datalist id="bs-make-dirs">${d.dirs.map(x => `<option value="${esc(x.name)}">${esc(x.targets.slice(0, 8).join(' '))}</option>`).join('')}</datalist>`
        + d.dirs.map((x, i) => `<datalist id="bs-mkd-${i}">${x.variables.map(n => `<option value="${esc(n)}">set in ${esc(x.name || '.')}/${esc(x.file)}</option>`).join('')}</datalist>`).join('') : '');
    for (const b of ed.querySelectorAll('.bs-dir')) bsDirInfo(b);
    for (const i of ed.querySelectorAll('input.bs-add')) {
      if (i.closest('.bs-dir')) continue;  // (a directory's: what its own Makefile sets, bsDirInfo)
      const xs = (d.maps || {})[i.dataset.add] || [];
      i.placeholder = i.closest('details.bsys').dataset.sys !== d.system ? '+ a name' : xs.length ? `+ one of the ${xs.length} the project declares (type to search)` : '+ a name (the project declares none we found)';
    }
  };
  if (cmProject[key]) return fill(cmProject[key]);
  try { cmProject[key] = await api(`/api/project-names?code=${encodeURIComponent(code)}&system=${encodeURIComponent(system)}`); fill(cmProject[key]); } catch (e) { /* (no suggestions) */ }
}
function bsAddName(inp) {
  const name = inp.value.trim(), det = inp.closest('details.bsys'), k = inp.dataset.add;
  const d = cmProject[app.cfgSel && app.cfgSel.name + ':' + det.dataset.sys] || {};
  if (!name) return;
  const o = ((d.maps || {})[k] || []).find(x => x.name === name);
  const scope = inp.closest('.bs-dir');
  const ta = [...(scope || det).querySelectorAll(`textarea[data-c="${k}"]`)].find(e => e.closest('details.bsys') === det && e.closest('.bs-dir') === scope);
  if (new RegExp(`^\\s*"?${name.replace(/[.+]/g, '\\$&')}"?\\s*=`, 'm').test(ta.value)) { inp.value = ''; return toast(`${name} is there already`); }
  const bool = o && ['BOOL', 'boolean'].includes(o.type), empty = det.dataset.sys === 'make' || ['variables', 'environment'].includes(k);
  const def = !o || o.default === undefined || o.default === null || o.default === '' ? (bool ? 'false' : empty || (o && o.type) ? '""' : 'true')
    : bool ? (cache_on(o.default) ? 'true' : 'false') : ['integer'].includes(o.type) ? String(o.default) : cmShowVal(o.default);
  ta.value = (ta.value.trim() ? ta.value.replace(/\n*$/, '\n') : '') + `${name} = ${def}`;
  ta.dispatchEvent(new Event('input', {bubbles: true}));
  inp.value = '';
  ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length);
}
const cache_on = v => ['ON', 'TRUE', 'YES', 'Y', '1'].includes(String(v).trim().toUpperCase());
function bsMode() {  // the fields of the build system chosen (and of others a layer has some of)
  const ed = $('#cfg-editor .editor'), s = ed && ed.querySelector('select[data-f=build_system]');
  if (!ed) return;
  const sys = s ? s.value : 'custom', gen = sys !== 'custom';
  for (const d of ed.querySelectorAll('details.bsys')) {
    const on = d.dataset.sys === sys;
    if (on && !d.classList.contains('on') && !d.closest('.sub')) d.open = true;  // (the code's own: open when chosen)
    d.classList.toggle('on', on);
  }
  for (const x of ed.querySelectorAll('.lfadd-sys')) x.classList.toggle('on', x.dataset.sys === sys);
  ed.classList.toggle('is-generated', gen);
  if (!s) return;
  // build type: in the settings of cmake and meson (-DCMAKE_BUILD_TYPE, --buildtype); else where it was
  const bt = [...ed.querySelectorAll('[data-bh="build_type"]')], home = ed.querySelector('[data-bt-home]');
  const box = ['cmake', 'meson'].includes(sys) && [...ed.querySelectorAll(`details.bsys[data-sys="${sys}"]`)].find(d => !d.closest('.sub'));
  if (bt.length === 2 && home) {
    if (box) { box.querySelector('.fields').prepend(...bt); bt.forEach(e => e.classList.remove('bh')); }
    else if (bt[0].previousElementSibling !== home) { home.after(...bt); bt.forEach(e => e.classList.add('bh')); }
  }
  // the commands written by hand: with a generated build system, the empty ones hidden (each one there replaces the generated one)
  const set = [];
  for (const k of BH_KEYS) {
    const f = [...ed.querySelectorAll(`.fields > [data-bh="${k}"]`)];
    const inp = f.length && f[1].querySelector(`[data-f="${k}"]`), has = !!(inp && inp.value.trim());
    f.forEach(e => e.classList.toggle('empty', !has));
    if (has) set.push(k);
  }
  if (!box) {
    const b = bt.length ? bt[1].querySelector('[data-f="build_type"]') : null, has = !!(b && b.value.trim());
    bt.forEach(e => e.classList.toggle('empty', !has));
  }
  // in a layer likewise: its build type in its box of cmake or meson (shown once it is there), else among its fields
  ed.classList.toggle('bt-sys', BT_SYS.includes(sys));
  for (const fs of ed.querySelectorAll('.sub > .fields')) {
    const own = e => e.closest('.sub') === fs.parentElement;
    const lf = [...fs.querySelectorAll('.lf[data-lf="build_type"]')].find(own);
    if (!lf) continue;
    let home = [...fs.querySelectorAll('[data-lbt-home]')].find(own);
    if (!home) { home = document.createElement('span'); home.hidden = true; home.dataset.lbtHome = ''; lf.before(home); }
    const det = BT_SYS.includes(sys) && [...fs.querySelectorAll(`details.bsys[data-sys="${sys}"]`)].find(own);
    const inner = det && det.querySelector(':scope > .fields');
    if (inner) {
      if (lf.parentElement !== inner) inner.prepend(lf);
      if (!lf.classList.contains('off') && !det.classList.contains('shown')) { det.classList.add('shown'); det.open = true; }
    } else if (lf.previousElementSibling !== home) home.after(lf);
  }
  for (const f of ed.querySelectorAll('.sub .lf')) f.classList.toggle('bh-set', BH_KEYS.includes(f.dataset.lf) && !f.classList.contains('off'));
  const bar = ed.querySelector('.bh-bar'), all = ed.classList.contains('bh-all');
  if (bar) bar.innerHTML = `<b>Commands written by hand</b> <span class="help">${set.length ? `${set.map(k => `<code>${k}</code>`).join(' ')}: replace${set.length === 1 ? 's' : ''} the generated one${set.length === 1 ? '' : 's'}; the others are generated` : `none: every command is generated from the ${esc((BS[sys] || {label: sys}).label)} settings above`}</span>
    <a data-bh-all>${all ? 'hide the empty ones' : `write one by hand${['make', 'autotools'].includes(sys) ? ' (or the build type)' : ''}…`}</a>`;
}
document.addEventListener('click', ev => {
  if (!ev.target.closest('[data-bh-all]')) return;
  $('#cfg-editor .editor').classList.toggle('bh-all'); bsMode();
});

const BS_NAMES = [['custom', 'custom: the commands as written below'], ['cmake', 'cmake: generated from the CMake settings'], ['make', 'make: make with variables, flags and targets'],
                  ['autotools', 'autotools: configure (and autoreconf), then make'], ['meson', 'meson: meson setup with options, then meson compile']];
const buildSystemFld = l => fld('build system', 'build_system', '', {html: `<select data-f="build_system">${BS_NAMES
      .map(([v, n]) => `<option value="${v}" ${(l.build_system || 'custom') === v ? 'selected' : ''}>${n}</option>`).join('')}</select>`,
      hint: 'generated: its settings follow right here; a command written by hand (further down, or in a layer) replaces the generated one; <b>Commands</b> (above) shows each command and where every part of it comes from'});

function fld(label, key, value, o = {}) {
  const ph = o.ph ? ` placeholder="${esc(o.ph)}"` : '';
  const rows = Math.min(24, String(value || '').split('\n').length + 1);  // (as high as its content, a list over lines too)
  const lang = o.lang || ({vars: 'toml', run_vars: 'toml', run_sbatch: 'text'}[key] || 'sh');
  const input = o.md ? `<textarea data-f="${key}" class="mdta" data-md rows="${Math.max(3, rows)}" spellcheck="true"${ph}>${esc(value)}</textarea><div class="mdprev md">${mdHtml(value)}</div>`
    : o.area ? `<textarea data-f="${key}" data-lang="${lang}" class="${o.area === 'big' ? 'big' : ''}" rows="${rows}" spellcheck="false"${ph}>${esc(value)}</textarea>`
    : o.html ? o.html
    : o.combo ? comboHtml(`cfg-${key}-${++comboSeq}`, value ?? '', o.combo, o.ph || '', !!o.multi, {attrs: `data-f="${key}"`, full: true, cls: o.mono ? 'mono' : ''})
    : `<input type="text" data-f="${key}" class="${o.mono ? 'mono' : ''}" value="${esc(value)}" spellcheck="false"${ph}>`;
  return `<label>${label}</label><div>${input}${o.hint ? `<div class="hint">${o.hint}</div>` : ''}</div>`;
}

// In the tables of a machine, a property or a variant only the settings they have are shown, with links to
// add the others (a table usually changes one or two things).
const LAYER_FIELDS = [['env', 'env'], ['pre_configure', 'pre configure'], ['pre_build', 'pre build'], ['pre_install', 'pre install'], ['pre_test', 'pre test'], ['targets', 'build only targets'], ['configure', 'configure'], ['build', 'build'], ['install', 'install'], ['build_target', 'build target'], ['install_target', 'install target'], ['test', 'test'],
                      ['test_target', 'test target'], ['list_targets', 'list targets'], ['list_tests', 'list tests'], ['test_wrapper', 'test wrapper'], ['test_on_build', 'test on build'], ['wrapper', 'wrapper'], ['vars', 'build vars'],
                      ['needs', 'needs'], ['tunnel', 'tunnel'], ['build_type', 'build type'], ['requires_env', 'requires env']];
const CODE_ENV_KEYS = ['env', 'wrapper', 'vars', 'needs', 'requires_env'];  // (the code's own: in its step Environment)
const BH_KEYS = ['configure', 'build', 'install', 'build_target', 'install_target', 'test', 'test_target', 'list_targets', 'list_tests'];
function layerFields(l, inherit) {
  const all = layerFieldsAll(l, inherit);
  const wrap = document.createElement('div');
  wrap.innerHTML = all;
  if (!inherit) {  // (the build system's settings right under its choice; the commands written by hand, which replace the generated ones, together)
    const kids = [...wrap.children];
    for (let i = 0; i < kids.length; i += 2) {
      const key = kids[i + 1].querySelector('[data-f]').dataset.f;
      if (BH_KEYS.includes(key) || key === 'build_type') for (const e of [kids[i], kids[i + 1]]) { e.classList.add('bh'); e.dataset.bh = key; }
      if (key === BH_KEYS[0]) kids[i].insertAdjacentHTML('beforebegin', '<div class="bh-bar"></div>');
      if (key === 'build_type') kids[i].insertAdjacentHTML('beforebegin', '<span data-bt-home hidden></span>');
      if (key === 'list_tests') kids[i + 1].insertAdjacentHTML('afterend',  // (the code's own: what a test run of some tests offers)
        fld('tests', 'test_targets', l.test_targets || '', {area: true, mono: true, ph: 'invert_test\ndslash_.*', hint: 'tests (names or regexes, one per line) offered first to run alone, with the test target command'}));
    }
    const take = keys => {  // (label and field of these keys: out of the rest)
      const els = kids.filter((e, i) => keys.includes(kids[i - i % 2 + 1].querySelector('[data-f]').dataset.f));
      const h = els.map(e => e.outerHTML).join(''); els.forEach(e => e.remove()); return h;
    };
    const env = take(CODE_ENV_KEYS), tunnel = take(['tunnel']);
    return {env, tunnel, build: buildSystemFld(l) + bsAll(l, false) + wrap.innerHTML};  // (the code's own: the steps Environment, Tunnel and Build)
  }
  const out = [], kids = [...wrap.children];
  for (let i = 0; i < kids.length; i += 2) {  // (label, field)
    const key = kids[i + 1].querySelector('[data-f]').dataset.f, has = !!l[key] && String(l[key]).trim() !== '';
    out.push(`<div class="lf${has ? '' : ' off'}" data-lf="${key}">${kids[i].outerHTML}${kids[i + 1].outerHTML}</div>`);
  }
  const add = ([k, n]) => `<a data-lfadd="${k}" ${k === 'build_type' ? 'class="bt-gen" ' : ''}${l[k] && String(l[k]).trim() ? 'hidden' : ''}>+ ${n}</a>`;
  return bsAll(l, true) + out.join('') + `<div class="lfadd">${bsLayerLinks(l)}${LAYER_FIELDS.filter(([k]) => !BH_KEYS.includes(k)).map(add).join('')}
    <span class="lfadd-bh"><span class="help">by hand (replaces the generated one):</span> ${LAYER_FIELDS.filter(([k]) => BH_KEYS.includes(k)).map(add).join('')}</span></div>`;
}
document.addEventListener('click', ev => {
  const a = ev.target.closest('[data-lfadd]');
  if (!a) return;
  const sub = a.closest('.fields'), f = sub.querySelector(`.lf[data-lf="${a.dataset.lfadd}"]`);
  f.classList.remove('off');
  for (const x of sub.querySelectorAll(`[data-lfadd="${a.dataset.lfadd}"]`)) x.hidden = true;  // (build type: in two rows)
  const input = f.querySelector('[data-f]'); if (input) input.focus();
  bsMode();
});
document.addEventListener('click', ev => {
  const a = ev.target.closest('[data-bsadd]');
  if (!a) return;
  const b = a.closest('.bs-dir'), sub = a.closest('.fields');
  const det = a.closest('details.bsys') || sub.querySelector(`:scope > details.bsys[data-sys="${a.dataset.sys}"]`);
  if (a.dataset.bsadd === 'dirs') { a.hidden = true; return bsAddDir(det); }
  const f = (b || det).querySelector(`:scope > .fields > .bsf[data-k="${a.dataset.bsadd}"], :scope > .bs-shared > .fields > .bsf[data-k="${a.dataset.bsadd}"]`);
  det.classList.add('shown'); det.open = true;
  f.classList.remove('off', 'hide'); a.hidden = true;
  const input = f.querySelector('input.bs-add') || f.querySelector('[data-diradd]') || f.querySelector('[data-c]'); if (input) input.focus();
});
// the targets offered for "build only these targets": those the code's configuration names, and what its builds listed
function knownTargetOpts(inherit) {
  const c = app.cfgSel && app.cfgSel.kind === 'codes' && ((cfgData || {}).codes || {})[app.cfgSel.name], k = (c && c.targets_known) || {};
  const out = [...(inherit ? [['*', 'all of them again']] : []), ...(k.configured || []).map(x => [x, 'named in its configuration']), ...(k.listed || []).map(x => [x, 'listed by its builds'])];
  return out.filter((x, i) => out.findIndex(y => y[0] === x[0]) === i);
}
const tunnelHosts = () => [...new Set(Object.values((cfgData || {}).codes || {}).flatMap(c => [c.form || {}, ...Object.values((c.form || {}).variants || {}), ...Object.values((c.form || {}).on || {})])
  .flatMap(l => (l.tunnel || '').split(/[\s,]+/)).filter(h => h && h !== 'all' && h !== 'none'))];
const TUNNEL_HELP = `<div class="tunhelp">
  <p>Some servers answer this computer but not the machines, e.g. a GitLab that turns away a cluster's addresses (git then fails with
  <code>remote-curl: bad line length character: &lt;!do</code>: it got a web page). With a tunnel the build's downloads go out from this computer
  instead, as if shipyard fetched them itself.</p>
  <p><b>How.</b> shipyard runs a small proxy here and opens a port to it on the machine, on <code>127.0.0.1</code> there, over the ssh connection it
  has anyway (<code>ssh -O forward -R</code>). The build's environment points to that port:</p>
  <ul>
    <li><b>hosts</b>, e.g. <code>gitlab.jsc.fz-juelich.de</code>: <b>git only</b>, to these hosts (git's <code>http.&lt;url&gt;.proxy</code>). That covers what
      git fetches during the build: CMake's FetchContent and ExternalProject, submodules, … Everything else goes out from the machine, as before.
      <code>*.example.org</code>: its subdomains; <code>host:8443</code>: another port than 443 and 80. Needs git 2.31 or newer on the machine.</li>
    <li><b>all</b>: <b>every download</b> of programs that heed <code>http_proxy</code> and <code>https_proxy</code> (git, curl, wget, CMake's
      <code>file(DOWNLOAD)</code>, pip, spack …), to any host; <code>localhost</code> not (<code>no_proxy</code>).</li>
    <li><b>empty</b>: no tunnel. In a variant, by machine property or on a machine: empty is as for the code, <b>none</b> switches it off.</li>
  </ul>
  <p><b>Good to know.</b></p>
  <ul>
    <li>Builds only (update, configure, build, install): not test runs, not the runs of studies.</li>
    <li>shipyard must run while the build downloads: the proxy is in it (the web page, or <code>shipyard update</code> following the build).
      A build whose shipyard stopped meanwhile downloads nothing (<code>Connection refused</code>): build it again.</li>
    <li>The port is on the node the build starts on (the login node): a wrapper that runs the build on another node (<code>srun …</code>) leaves it
      behind; <code>uenv run …</code> stays on the node. The build's log says whether it answers there (<code>[shipyard] tunnel: …</code>).</li>
    <li>The machine's ssh server must allow forwarding (<code>AllowTcpForwarding</code>, on by default); if not, the build fails and says so.</li>
    <li>Only what the tunnel names gets through, and only with the build's password (random, in the build's environment only, in no file):
      other users of the machine reach <code>127.0.0.1</code> too. shipyard's log lists each connection (<code>tunnel: build N: CONNECT host:443</code>).</li>
    <li>Not part of the build's recipe: changing it makes no build stale.</li>
  </ul></div>`;
function layerFieldsAll(l, inherit) {
  const over = inherit ? ' (empty: as for the code)' : '';
  return fld('env', 'env', l.env, {area: true, ph: 'module load …', hint: 'shell lines that set up the environment' + (inherit ? ', added to those of the code' : '')})
    + [['configure', 'patch -N -p1 < {src}/fix.patch || true'], ['build', 'python3 {src}/scripts/gen_kernels.py'], ['install', 'mkdir -p {prefix}/share'], ['test', 'export OMP_NUM_THREADS=4']].map(([k, ph]) =>
      fld(`pre ${k}`, `pre_${k}`, l[`pre_${k}`] || '', {area: true, ph: inherit ? '' : ph,
        hint: `shell lines run before the ${k} step, in its script (${k}.sh: in {src}, in the environment${k === 'test' ? ', inside the test wrapper' : ''}), whatever writes the ${k} commands (a build system, or by hand); only when that step runs${k === 'configure' ? '; changing them configures again' : k === 'test' ? '' : '; changing them builds again'}` + over})).join('')
    + fld('build only these targets', 'targets', l.targets || '', {mono: true, multi: true, ph: inherit ? '* (all of them again), or dslash_test …' : 'dslash_test invert_test', combo: knownTargetOpts(inherit),
        hint: 'optional: these targets only, on every update, instead of everything (empty: everything' + (inherit ? ', or as for the code; * alone: all of them again' : '') + '). The build step is the build target command with them ({build_target}; generated: <code>cmake --build … --target …</code>, <code>meson compile … NAME</code>, <code>make … NAME</code>, with several Makefiles each in the directory that lists it); no install step unless install target says one (studies then run {build}). Changing them makes the build stale; a study\'s targets (its step Build) and a Build of some targets replace them'})
    + fld('configure', 'configure', l.configure, {area: true, ph: inherit ? '' : 'cmake -S {src} -B {build} -DCMAKE_INSTALL_PREFIX={prefix}',
          hint: 'shell lines, run in {src} before build: the first time, when they, the environment or the wrapper changed, or with Configure; empty: no configure step (e.g. make)' + over})
    + fld('build', 'build', l.build, {area: 'big', ph: inherit ? '' : 'cmake --build {build} -j {jobs}',
          hint: 'shell lines, run in {src} every time' + over})
    + fld('install', 'install', l.install, {area: true, ph: inherit ? '' : 'cmake --install {build}',
          hint: 'shell lines, run after a successful build: copy into {prefix}, shipyard\'s install directory of this build (cp app {prefix}/bin/, cmake --install {build} --prefix {prefix}, make install PREFIX={prefix}); studies run what is in it. Empty: no install step (studies run the build directory, {build})' + over})
    + fld('build target', 'build_target', l.build_target, {area: true, ph: inherit ? '' : 'make -j {jobs} {build_target}',
          hint: 'optional: what a build of only some targets runs instead of build (build only these targets, a study\'s step Build, a Build of some targets), {build_target} the targets (e.g. cmake --build {build} -j {jobs} --target {build_target}); a generated build system has its own' + over})
    + fld('install target', 'install_target', l.install_target, {area: true, ph: inherit ? '' : 'mkdir -p {prefix}/bin && cp {build_target} {prefix}/bin/',
          hint: 'optional: the install step of such a build, instead of install (which may need, or build, every target); empty: such a build has no install step' + over})
    + fld('test', 'test', l.test, {area: true, ph: inherit ? '' : 'ctest --test-dir {build} -j 4 --output-on-failure',
          hint: 'shell lines, run with Test, or after every update (test on build); failing tests do not fail the build. ctest\'s summary gives the counts' + over})
    + fld('test target', 'test_target', l.test_target, {area: true, ph: inherit ? '' : 'ctest --test-dir {build} --output-on-failure -R {test_target}',
          hint: 'optional: what a test run of some tests only runs (Builds → a build → test only), {test_target} the test name or regex, shell-quoted' + over})
    + fld('list targets', 'list_targets', l.list_targets, {area: true, ph: inherit ? '' : 'cmake --build {build} --target help',
          hint: 'optional: prints the targets of the build, one per line (make\'s "... name" and ninja\'s "name: phony" too); run in the build directory after every build of all, and with List. The page offers them for build only' + over})
    + fld('list tests', 'list_tests', l.list_tests, {area: true, ph: inherit ? '' : 'ctest --test-dir {build} -N',
          hint: 'optional: prints the tests (ctest -N\'s "Test #1: name", or a name per line); the page offers them for test only' + over})
    + fld('test wrapper', 'test_wrapper', l.test_wrapper, {mono: true, ph: 'e.g. srun -N1 -p gpu -t 30 --',
          hint: 'command prefix the tests run inside (e.g. on a node with GPUs)' + over})
    + fld('test on build', 'test_on_build', '', {html: `<div class="checks"><label><input type="checkbox" data-f="test_on_build" ${l.test_on_build ? 'checked' : ''}>run the tests after every build</label></div>`})
    + fld('wrapper', 'wrapper', l.wrapper, {mono: true, ph: 'e.g. uenv run --view=default prgenv-gnu/24.11:v1 --', hint: 'command prefix the build runs inside' + over})
    + fld('build vars', 'vars', l.vars, {area: true, ph: 'gpu_arch = sm_90\nflags = ["-DA=1", "-DB=2"]', hint: BUILD_VARS_HINT + (inherit ? ' Added to those of the machine and the code; of the same name: these win (the most specific table)' : ' Over those of the machine of the same name; a table below (by, on, variant) can override them')})
    + fld('needs', 'needs', l.needs, {mono: true, ph: 'quda, other:debug', multi: true, combo: Object.entries((cfgData || {}).codes || {}).filter(([c]) => !(app.cfgSel && app.cfgSel.kind === 'codes' && app.cfgSel.name === c))
        .flatMap(([c, x]) => [[c, 'codes'], ...Object.keys((x.form || {}).variants || {}).map(v => [`${c}:${v}`, 'variants of codes'])]), hint: 'codes it is built against: {quda.prefix}, …' + over})
    + fld('tunnel', 'tunnel', l.tunnel || '', {mono: true, ph: inherit ? 'empty: as for the code' : 'empty: none; all; or hosts: gitlab.example.org …',
        combo: [['all', 'every download (http_proxy, https_proxy)'], ...(inherit ? [['none', 'no tunnel (over the code\'s)']] : []), ...tunnelHosts().map(h => [h, 'hosts of the tunnels of codes'])],
        hint: inherit ? 'downloads of the build through shipyard (this computer), as in the step Tunnel: hosts (git to them only), or all; empty: as for the code; none: no tunnel'
          : 'hosts, separated by spaces (git to them only), or all (every download); empty: none'})
    + fld('build type', 'build_type', l.build_type, {mono: true, ph: inherit ? '' : 'Release',
        combo: [...((app.cfgSel && app.cfgSel.kind === 'codes' && ((cfgData || {}).codes || {})[app.cfgSel.name] || {}).build_types || []).map(x => [x, 'the project\'s own']),
                ...((cfgData || {}).standard_build_types || []).map(x => [x, 'CMake'])].filter((x, i, a) => a.findIndex(y => y[0] === x[0]) === i),
          hint: 'CMAKE_BUILD_TYPE: {build_type}, and {cmake_build_type} = -DCMAKE_BUILD_TYPE=…' + (inherit ? ' (empty: as for the code)' : ' (empty: none)')
            + '; e.g. Debug, Release, RelWithDebInfo, MinSizeRel, or the project\'s own'})
    + fld('requires env', 'requires_env', l.requires_env, {mono: true, ph: 'MPI_HOME, MPI_INCLUDE, GCC',
          hint: 'environment variables the environment must set: a build stops before configuring if one is not set' + (inherit ? '; added to those of the code' : '')});
}

const onChoices = () => Object.keys(cfgData.machines).flatMap(m => envsOf(m).length ? [m, ...targetsOf(m)] : [m]);
const onBlock = (m, l, isNew) => `<div class="${subCls('on', isNew ? '' : m)}" data-layer="on"><div class="row">${subHead(l)}<b>on</b><select data-key>${[...new Set([...onChoices(), m])].map(x =>
  `<option ${x === m ? 'selected' : ''}>${esc(x)}</option>`).join('')}</select><span class="meta subsum"></span><span style="margin-left:auto"><button class="small" data-cfg-rm>Remove</button></span></div>
  <div class="fields">${layerFields(l, true)}</div></div>`;
// What is built: a branch, tag or commit of the local clone, or (checkbox, instead) its current state.
let comboSeq = 0;  // (combo boxes added more than once, e.g. a variant's: an id each)
const REF_LABEL = {branch: 'branches', origin: 'branches on origin', tag: 'tags'};
const codeRefOpts = () => ((app.cfgSel && app.cfgSel.kind === 'codes' && cfgData && (cfgData.codes[app.cfgSel.name] || {}).refs) || []).map(([r, k]) => [r, REF_LABEL[k] || k]);
const sourceFields = (l, inherit) => fld('branch', 'branch', l.current ? '' : (l.branch || ''), {mono: true,
    html: (opts => comboHtml('cfg-branch-' + (++comboSeq), l.current ? '' : (l.branch || ''), opts,
      inherit ? 'empty: as for the code' : 'empty: what is checked out (with uncommitted changes to tracked files)', false,
      {attrs: 'data-f="branch"', full: true, title: opts.length ? `${opts.length} branches and tags of the local clone (▾, or type to search); also a commit hash` : ''}))(codeRefOpts()),
    ph: inherit ? 'empty: as for the code' : 'empty: what is checked out (with uncommitted changes to tracked files)',
    hint: 'a branch, tag or commit hash of the local clone: exactly that commit (a branch not there locally: origin/branch, as of the last git fetch)'})
  + fld('current state', 'current', '', {html: `<div class="checks"><label><input type="checkbox" data-f="current" ${l.current ? 'checked' : ''}>the current state of the code (whatever is checked out, with uncommitted changes and untracked files; not those .gitignore leaves out)</label></div>`,
    hint: 'instead of a branch' + (inherit ? ', also if the code has one' : '')});
document.addEventListener('change', ev => {  // (the current state replaces the branch)
  if (ev.target.matches('input[data-f=current]')) syncSource(ev.target.closest('.fields'));
});
function syncSource(fields) {
  const cb = [...fields.querySelectorAll('input[data-f=current]')].find(e => e.closest('.fields') === fields);
  const br = [...fields.querySelectorAll('input[data-f=branch]')].find(e => e.closest('.fields') === fields);
  if (cb && br) { br.disabled = cb.checked; if (cb.checked) br.value = ''; }
}
// (an environment, a variant: closed but for those opened before, in this machine or code; a new one open)
const subOpen = new Set();
const subKey = (layer, n) => `${app.cfgSel ? app.cfgSel.kind + '/' + app.cfgSel.name : ''}/${layer}/${n}`;
const subCls = (layer, n) => `sub coll${n && !subOpen.has(subKey(layer, n)) ? ' closed' : ''}`;
// A closed block's line: its description, then what it sets (the names of its fields that have something; an
// environment's build block not its run settings, its run block only those)
const SUB_NAMES = () => ({...Object.fromEntries(LAYER_FIELDS), ...RUN_NAMES, machines: 'machines', envs: 'environments', jobs: 'jobs',
  flags: 'flags', build_system: 'build system', current: 'the current state', max_builds: 'builds at once'});
function subSumOf(l, layer) {
  const names = SUB_NAMES(), desc = (l.description || '').trim().split('\n')[0];
  const sets = Object.entries(l).filter(([k, v]) => k !== 'description' && isSet(v) && (layer === 'runenvs' ? RUN_NAMES[k] : !RUN_NAMES[k]))
    .map(([k, v]) => k === 'branch' ? 'branch ' + v : BS[k] ? bsSetsOf(k, v) : names[k] || k.replace(/_/g, ' '));
  const s = sets.length ? 'sets ' + sets.join(', ') : layer === 'runenvs' ? 'as in Runs' : 'sets nothing yet';
  return desc ? `${desc} · ${s}` : s;
}
function bsSetsOf(sys, json) {  // (CMake (options, compilers): the build system's settings a block has)
  let c; try { c = JSON.parse(json); } catch { return BS[sys].label; }
  const F = Object.fromEntries(BS[sys].fields.map(x => [x[0], x[2]])), ks = Object.keys(c || {});
  return ks.length ? `${BS[sys].label} (${ks.map(k => k === 'dirs' ? 'directories' : (F[k] || k).toLowerCase()).join(', ')})` : BS[sys].label;
}
const subSumAll = root => root.querySelectorAll('.sub.coll').forEach(s => {  // (from the fields as they are)
  const e = s.querySelector(':scope > .row .subsum'); if (e) e.textContent = subSumOf(gatherLayer(s), s.dataset.layer);
});
const subName = (n, ph) => `<input type="text" data-key data-orig="${esc(n)}" value="${esc(n)}" size="${Math.max(14, n.length + 1)}" class="subname" placeholder="${ph}"`;
const subHead = l => `<a class="subtog" data-subtog title="open / close">▸</a>`;
const variantBlock = (v, l) => `<div class="${subCls('variants', v)}" data-layer="variants"><div class="row">${subHead(l)}<b>variant</b>${subName(v, 'debug')} title="letters, digits, _, -, ., : and / (e.g. feature/x)"><span class="meta subsum"></span>
  <span style="margin-left:auto"><button class="small" data-cfg-rm>Remove</button></span></div>
  <div class="fields">${fld('description', 'description', l.description || '', {hint: 'shown as a tooltip on the variant'})}${fld('machines', 'machines', '', {html: machineChecks('machines', l.machines || []), hint: 'none checked: those of the code'})}${envChecks(l.envs, true)}${sourceFields(l, true)}${layerFields(l, true)}</div></div>`;
// An environment of a machine ([machines.M.envs.E]); adopt: the first one added to a machine that had none can take
// over its builds so far (stale: they were built without it, in other directories).
const envBlock = (n, l, adopt, id = ++app.envSeq) => `<div class="${subCls('envs', n)}" data-layer="envs" data-envid="${id}"><div class="row">${subHead(l)}<b>environment</b>${subName(n, 'gnu')} title="letters, digits, _, -, ., : and / (e.g. gnu/12, gnu:12)"><span class="meta subsum"></span>
  ${adopt ? `<label class="help" style="display:inline-flex;gap:5px;align-items:center"><input type="checkbox" data-adopt checked>takes over the builds so far (stale until built again in it)</label>` : ''}
  <span style="margin-left:auto"><button class="small" data-cfg-rm>Remove</button></span></div>
  <div class="fields">${fld('description', 'description', l.description || '')}
    ${fld('build vars', 'vars', l.vars || '', {area: true, ph: 'compiler = gcc', hint: BUILD_VARS_HINT + " With the machine's (these win); a code can override them, and choose its settings by them (By property)"})}
    ${fld('wrapper', 'wrapper', l.wrapper || '', {mono: true, ph: "empty: the machine's", hint: "instead of the machine's wrapper"})}
    ${fld('env', 'env', l.env || '', {area: true, ph: 'module load PrgEnv-gnu', hint: 'shell lines that enter this environment (before those of the codes)'})}
    ${fld('jobs', 'jobs', l.jobs || '', {mono: true, ph: "empty: the machine's"})}
    ${fld('flags', 'flags', l.flags || '', {area: true, lang: 'text', ph: 'cxx = -Wno-error=unused-parameter', hint: "after those of the machine; " + FLAGS_HINT})}</div></div>`;
// The same environment in Run environments: how runs start in it ([machines.M.envs.E.run]); its name is the build
// environment's (renamed, added and removed there)
const runEnvBlock = (n, l, id) => `<div class="${subCls('runenvs', n)}" data-layer="runenvs" data-envid="${id}" data-subname="${esc(n)}"><div class="row">${subHead(l)}<b>environment</b>
  <span class="mono renvname">${n ? esc(n) : '<i class="meta">(no name yet)</i>'}</span><span class="meta subsum"></span></div>
  <div class="fields">${runFields(l, 'of the machine (Runs)')}</div></div>`;
// "By machine property": a table for the machines whose var has a value ([codes.C.by.VAR.VALUE]; VALUE
// default: for the others). The machines' vars from their forms (name = value lines), for suggestions.
function machineVars(t) {  // (a target M%E: the machine's vars, and the environment's)
  const [m, e] = t.split('%'), f = (cfgData.machines[m] || {}).form || {};
  return {...varsOf(f.vars), ...(e ? varsOf(((f.envs || {})[e] || {}).vars) : {})};
}
function varsOf(text) {
  const out = {};
  for (const line of (text || '').split('\n')) {
    const mm = line.match(/^\s*([A-Za-z_]\w*)\s*=\s*(.*?)\s*$/);
    if (mm) out[mm[1]] = mm[2].replace(/^"(.*)"$/, '$1').replace(/^'(.*)'$/, '$1');
  }
  return out;
}
function byMatches(v, val) {  // the machines (environments) a by table is for (unset: those without the var)
  const ms = Object.keys(cfgData.machines).flatMap(targetsOf);
  if (val === 'unset') return ms.filter(m => machineVars(m)[v] === undefined);
  if (val === 'default') {
    const own = new Set([...document.querySelectorAll('#cfg-by .sub')].filter(b => b.querySelector('[data-key]').value.trim() === v)
      .map(b => b.querySelector('[data-key2]').value.trim()));
    return ms.filter(m => machineVars(m)[v] === undefined ? !own.has('unset') : !own.has(machineVars(m)[v]));
  }
  return ms.filter(m => machineVars(m)[v] === val);
}
function byMatchText(v, val) {
  if (!v || !val) return '';
  const ms = byMatches(v, val);
  return ms.length ? `for ${ms.map(esc).join(', ')}` : `<span class="cellerr">${val === 'unset' ? `every machine sets ${esc(v)}` : val === 'default' ? 'no other machine' : `no machine has ${esc(v)} = ${esc(val)}`}</span>`;
}
function machineVarMap() {  // {var: Set of its values} of all machines (and their environments)
  const vars = {}, ms = Object.keys((cfgData || {}).machines || {}).flatMap(targetsOf);
  for (const m of ms) for (const [k, v] of Object.entries(machineVars(m))) (vars[k] = vars[k] || new Set()).add(String(v));
  return vars;
}
const byBlock = (v, val, l) => (vars => `<div class="${subCls('by', val ? `${v}=${val}` : '')}" data-layer="by"><div class="row">${subHead(l)}<b>by</b>
  ${comboHtml('cfg-byvar-' + (++comboSeq), v, Object.keys(vars).map(k => [k, 'vars of the machines']), 'gpu', false, {attrs: 'data-key', width: '140px', title: 'a var of the machines'})}
  <b>=</b>${comboHtml('cfg-byval-' + (++comboSeq), val, [...Object.entries(vars).flatMap(([k, s]) => [...s].map(x => [x, k])), ['unset', 'the machines that do not set it'], ['default', 'the others']], 'nvidia', false,
    {attrs: 'data-key2', width: '160px', title: 'its value; unset: for the machines (environments) that do not set the var at all; default: for the machines without a table of their own'})}
  <span class="meta subsum"></span><span class="meta bymatch">${byMatchText(v, val)}</span>
  <span style="margin-left:auto"><button class="small" data-cfg-rm>Remove</button></span></div>
  <div class="fields">${layerFields(l, true)}</div></div>`)(machineVarMap());
document.addEventListener('input', ev => {  // (a build environment renamed: its run environment too)
  const b = ev.target.matches('[data-key]') && ev.target.closest('#cfg-envs .sub[data-layer=envs]');
  const r = b && document.querySelector(`#cfg-runenvs .sub[data-envid="${b.dataset.envid}"]`);
  if (!r) return;
  const n = ev.target.value.trim();
  if (subOpen.has(subKey('runenvs', r.dataset.subname))) { subOpen.delete(subKey('runenvs', r.dataset.subname)); subOpen.add(subKey('runenvs', n)); }
  r.dataset.subname = n;
  r.querySelector('.renvname').innerHTML = n ? esc(n) : '<i class="meta">(no name yet)</i>';
});
document.addEventListener('input', ev => {
  if (ev.target.closest('#cfg-by') && (ev.target.matches('[data-key]') || ev.target.matches('[data-key2]')))
    for (const b of document.querySelectorAll('#cfg-by .sub'))
      b.querySelector('.bymatch').innerHTML = byMatchText(b.querySelector('[data-key]').value.trim(), b.querySelector('[data-key2]').value.trim());
});
// vars: the user's own placeholders. Build vars ([… ] vars): {name} in the build's settings and, through the build,
// in its runs; run vars ([… .run] vars): only in running (job script, input files, run settings)
const VARS_LIST = 'a list <code>["-DA=ON", "-DB=ON"]</code> (also over several lines) becomes its elements separated by spaces';
const BUILD_VARS_HINT = 'Build vars: your own placeholders. <code>name = value</code>, one per line; then <code>{name}</code> is replaced by the value '
  + 'in the build settings (env lines, configure, build, install and test commands, wrappers, other vars) and in the runs of its builds '
  + '(a study\'s job script, input files and run settings). The value may use other placeholders (<code>{root}</code>, another var); ' + VARS_LIST
  + '. In the placeholders lists: under Build vars, with where each comes from.';
const RUN_VARS_HINT = 'Run vars: your own placeholders for running only. <code>name = value</code>, one per line; then <code>{name}</code> is replaced by the value '
  + 'in a study\'s job script, its input files and the run settings (launcher, run env, rank wrapper, sbatch options), not in the build: changing one rebuilds nothing. '
  + 'The value may use the build\'s placeholders (<code>{prefix}</code>, a build var) and the run\'s (<code>{run_dir}</code>, <code>{study_dir}</code>, a value of the study). '
  + 'Machine → environment → code: the more specific wins; over a build var of the same name. In the study\'s placeholders list: under Run vars, with where each comes from.';
// How the binaries run (studies): [... .run], layered machine → environment → codes it needs → code → study.
const runFields = (l, what) => fld('run vars', 'run_vars', l.run_vars || '', {area: true, ph: 'ranks_per_gpu = 1\ninput_dir = {root}/inputs', hint: RUN_VARS_HINT + (what ? ` (these over those ${what})` : '')})
  + fld('scheduler', 'run_launcher', '', {html: `<select data-f="run_launcher">${[['', what ? 'as set before (default: Slurm)' : 'Slurm (default)'], ['slurm', 'Slurm job arrays'], ['shell', 'none: one run after another (a workstation)']].map(([v, n]) => `<option value="${v}" ${v === (l.run_launcher || '') ? 'selected' : ''}>${n}</option>`).join('')}</select>`, hint: 'how the runs are queued; how each is started is the launcher below'})
  + fld('launcher', 'run_srun', l.run_srun || '', {mono: true, ph: what ? 'as set before (default: srun with Slurm, none without)' : 'srun with Slurm, none without', hint: 'the launch command, {launcher} in the job script (the most specific one wins): e.g. <code>srun --cpu-bind=cores</code>, or <code>mpirun -n {ntasks}</code> ({nodes}, {ntasks}: of the job script\'s #SBATCH lines)'})
  + fld('run env', 'run_env', l.run_env || '', {area: true, ph: 'export MPICH_GPU_SUPPORT_ENABLED=1', hint: `shell lines before each run (after env.sh of the build${what ? ', and those ' + what : ''})`})
  + fld('rank wrapper', 'run_rank_wrapper', l.run_rank_wrapper || '', {mono: true, ph: 'e.g. ./select_gpu.sh', hint: 'a command between the launcher and the program'})
  + fld('sbatch options', 'run_sbatch', l.run_sbatch || '', {area: true, ph: '--account=s1234\n--partition=normal', hint: 'one per line (they add up). In the job script <code>{sbatch:cpus_per_task}</code> is the value of <code>--cpus-per-task</code> here, and so on (a - is a _)'})
  + fld('requires', 'run_requires_run_env', l.run_requires_run_env || '', {mono: true, ph: 'MPICH_GPU_SUPPORT_ENABLED', hint: 'environment variables the run settings must set (checked when a study is planned)'})
  + fld('runs at once', 'run_parallel', l.run_parallel || '', {mono: true, ph: what ? 'as set before (default 1)' : '1', hint: 'without a scheduler: how many runs at once on the machine, of all studies (1: one after another, nothing else running beside a timed run). With Slurm, Slurm decides: whole nodes for each job with <code>--exclusive</code> in the sbatch options'});
const EMPTY_LAYER = {env: '', tunnel: '', targets: '', pre_configure: '', pre_build: '', pre_install: '', pre_test: '', configure: '', build: '', install: '', test: '', test_wrapper: '', test_on_build: false, requires_env: '', build_type: '', wrapper: '', vars: '', needs: ''};

// The form of a machine or a code in steps, as a study's: a tab each, one shown at a time (the others stay in the
// page: Save takes them all), and at the end a Summary: what it will be, what is missing, the TOML it is saved as.
const CFG_STEPS = isNew => ({
  machines: [['machine', 'Machine', 'The machine', 'Where it is: its ssh host (empty: this computer) and the directory there that shipyard keeps everything in.'],
    ['builds', 'Builds', 'What every build there shares', 'A command prefix every build runs inside (a uenv, or srun … to build on a compute node), parallel compile jobs, builds at once, vars the codes use as <code>{name}</code>, and compiler flags for every code.'],
    ['envs', 'Build environments', 'Build environments', 'Compilers, modules …: every code is built in each (code@machine%gnu), against what it needs built in the same one; the settings of Builds are common to all. A machine needs at least one: without, nothing is built there. How runs start in each: Run environments.',
      '<button class="small" data-cfg-add="envs">+ Add</button>'],
    ['run', 'Runs', 'Runs', 'How studies start the programs built here, in every environment: scheduler, launcher (srun, mpirun …), sbatch options, run env lines, run vars. Optional: a run environment, a code and a study add to it.'],
    ['runenvs', 'Run environments', 'Run environments', 'How runs start in each build environment, over Runs: its own launcher, sbatch options, run env lines, run vars. Optional. The environments are those of Build environments (added, renamed and removed there).'],
    ['summary', 'Summary', 'Summary', isNew ? 'The machine as it will be added, what is still missing, and its TOML.' : 'The machine as it will be saved, what is wrong, and its TOML.']],
  codes: [['code', 'Code', 'The code', 'Its name and where it comes from: the local clone, and which commit of it is built.'],
    ['where', 'Where', 'Where it is built', 'The machines (and their environments) it is built on.'],
    ['env', 'Environment', 'Its environment', 'Shell lines that set up the environment, a command prefix, vars, the codes it is built against, and the variables the environment must set: for every build of it (the steps By property, On a machine and Variants add to them).'],
    ['build', 'Build', 'Build and test', 'How it is built, installed and tested: a build system the commands are generated from (CMake, make, autotools, meson), or the commands as you write them (custom). <b>Commands</b> (above) shows each command as it comes out.'],
    ['tunnel', 'Tunnel', 'Downloads through shipyard', 'What of the build\'s downloads goes out through shipyard (this computer) instead of from the machine. Optional.'],
    ['by', 'By property', 'By machine property', 'Settings for the machines whose var has a value, e.g. <code>gpu = nvidia</code> (set the vars on the machines; <code>unset</code>: the machines that do not set the var at all; <code>default</code>: the other machines). They add to those of the code, or change them. Optional.',
      '<button class="small" data-cfg-add="by">+ Add</button>'],
    ['on', 'On a machine', 'On a machine', 'Settings for one machine only (a machine, or M%E: one of its environments), after those by property. They add to those of the code, or change them. Optional.',
      () => `<select id="cfg-add-on">${onChoices().map(m => `<option>${esc(m)}</option>`).join('')}</select><button class="small" data-cfg-add="on">+ Add</button>`],
    ['variants', 'Variants', 'Variants', 'Other builds of the same code (e.g. debug), as rows of their own: each changes some settings. Optional.',
      '<button class="small" data-cfg-add="variants">+ Add</button>'],
    ['run', 'Runs', 'Runs', 'How studies start its programs: scheduler, launcher, sbatch options, environment, over those of the machine and environment. Optional.'],
    ['summary', 'Summary', 'Summary', isNew ? 'The code as it will be added, what is still missing, and its TOML.' : 'The code as it will be saved, what is wrong, and its TOML.']]});
function cfgStepsHtml(kind, isNew, parts) {
  const S = CFG_STEPS(isNew)[kind];
  if (!S.some(x => x[0] === app.cfgStep)) app.cfgStep = S[0][0];
  const nav = (i, label) => `<button data-cstep="${S[i][0]}">${label}</button>`;
  const save = `<button class="primary" data-cfg="save">${isNew ? 'Add' : 'Save'}</button>`;
  return `<div class="tabs stabs csteps">${S.map(([k, short, title], i) => `<a class="${k === app.cfgStep ? 'on' : ''}" data-cstep="${k}" title="${esc(title)}"><span class="num">${i + 1}</span>${short}<span class="dot" hidden title="changed (not saved yet)">•</span></a>`).join('')}</div>`
    + S.map(([k, , title, help, extra], i) => `<div data-cpanel="${k}" ${k === app.cfgStep ? '' : 'hidden'}>${step(i + 1, title, help, (kind === 'codes' ? `<div data-cflow="${k}"></div>` : '') + (k === 'summary' ? '<div id="cfg-summary"></div>' : parts[k] || ''), (typeof extra === 'function' ? extra() : extra) || '')}
      <div class="row" style="margin-top:14px">${i ? nav(i - 1, '← ' + S[i - 1][1]) : ''}<span style="margin-left:auto"></span>${i + 1 < S.length ? nav(i + 1, S[i + 1][1] + ' →') : save}</div></div>`).join('');
}
function cfgGoStep(k, quiet) {
  const ed = $('#cfg-editor .editor');
  if (!ed || !ed.querySelector(`[data-cpanel="${k}"]`)) return;
  app.cfgStep = k;
  ed.querySelectorAll('[data-cpanel]').forEach(x => { x.hidden = x.dataset.cpanel !== k; });
  ed.querySelectorAll('.csteps [data-cstep]').forEach(x => x.classList.toggle('on', x.dataset.cstep === k));
  if (k === 'summary') cfgSummary();
  if (!quiet) ed.querySelector('.csteps').scrollIntoView({block: 'nearest'});
}
function cfgStepMarks() {  // (a step with something wrong in it: ! on its tab; an environment or variant: open)
  const ed = $('#cfg-editor .editor');
  if (!ed) return;
  for (const s of ed.querySelectorAll('.sub.coll.closed')) if (s.querySelector('.invalid, details.bsys.bad')) subToggle(s, true);
  for (const a of ed.querySelectorAll('.csteps [data-cstep]')) {
    const p = ed.querySelector(`[data-cpanel="${a.dataset.cstep}"]`);
    a.classList.toggle('haserr', !!(p && p.querySelector('.invalid, details.bsys.bad')));
  }
}
document.addEventListener('click', ev => {
  const a = ev.target.closest('[data-cstep]');
  if (a && a.closest('#cfg-editor')) { ev.preventDefault(); cfgGoStep(a.dataset.cstep); }
});
for (const evn of ['input', 'change']) document.addEventListener(evn, ev => {
  const p = ev.target.closest && ev.target.closest('#cfg-editor [data-cpanel]');
  if (!p) return;
  const ed = p.closest('.editor');
  if (app.cfgSel && app.cfgSel.name) { const d = ed.querySelector(`.csteps [data-cstep="${p.dataset.cpanel}"] .dot`); if (d) d.hidden = false; }
  cfgStepMarks();
});
// The Summary: what the form says (step by step), what is missing, and the TOML it is saved as (the server's: and
// whether the configuration would still be valid with it).
let cfgSumSeq = 0;
const sumVal = (v, lines = 6) => { const t = String(v ?? '').trim(); if (!t) return ''; const ls = t.split('\n');
  return `<code>${esc(ls.slice(0, lines).join('\n'))}</code>${ls.length > lines ? ` <span class="meta">… ${ls.length - lines} more lines</span>` : ''}`; };
const isSet = v => Array.isArray(v) ? v.length > 0 : typeof v === 'boolean' ? v : !!(v && String(v).trim());
function bsSummary(sys, json) {  // (a build system's settings in a line: options A=1 B; preset x; directory main: …)
  let c; try { c = JSON.parse(json); } catch { return ''; }
  const F = Object.fromEntries(BS[sys].fields.map(x => [x[0], x[2]]));
  const one = (k, v) => k === 'reset' ? `reset ${esc(v.join(', '))}` : k === 'skip' ? 'skipped here'
    : Array.isArray(v) ? `${F[k] || k} <code>${esc(v.join(' '))}</code>`
    : typeof v === 'object' ? `${F[k] || k} <code>${esc(Object.entries(v).map(([n, x]) => `${n}=${typeof x === 'string' ? x : JSON.stringify(x)}`).join(' '))}</code>`
    : typeof v === 'boolean' ? `${F[k] || k}: ${v ? 'yes' : 'no'}` : `${F[k] || k} <code>${esc(v)}</code>`;
  return [Object.entries(c).filter(([k]) => k !== 'dirs').map(([k, v]) => one(k, v)).join('; '),
    ...Object.entries(c.dirs || {}).map(([d, dc]) => `<div>directory <code>${esc(d)}</code>: ${Object.entries(dc).map(([k, v]) => one(k, v)).join('; ') || 'as above'}</div>`)].filter(Boolean).join('');
}
const RUN_NAMES = {run_launcher: 'scheduler', run_srun: 'launcher', run_env: 'run env', run_rank_wrapper: 'rank wrapper', run_sbatch: 'sbatch options', run_requires_run_env: 'requires', run_parallel: 'runs at once', run_vars: 'run vars'};
function layerSummary(l) {  // (what a layer (by, on, variant, environment) sets)
  const names = {...Object.fromEntries(LAYER_FIELDS), ...RUN_NAMES, branch: 'branch', current: 'current state', machines: 'machines', envs: 'environments', jobs: 'jobs'};
  const out = [];
  for (const [k, v] of Object.entries(l)) {
    if (!isSet(v) || k === 'description') continue;
    if (BS[k]) out.push(`<div><b>${BS[k].label}</b>: ${bsSummary(k, v)}</div>`);
    else out.push(`<div>${esc(names[k] || k)} ${typeof v === 'boolean' ? '' : sumVal(Array.isArray(v) ? v.join(', ') : v, 3)}</div>`);
  }
  return out.join('') || '<span class="meta">nothing yet</span>';
}
async function cfgSummary() {
  const box = $('#cfg-summary');
  if (!box || !app.cfgSel) return;
  const {kind, name} = app.cfgSel, isNew = !name, seq = ++cfgSumSeq;
  let f;
  try { f = gatherForm(); } catch (e) { box.innerHTML = `<div class="banner err">${esc(e.message)}</div>`; return; }
  const row = (label, st, v) => `<tr><th><a data-cstep="${st}" title="Go to it">${label}</a></th><td>${v || '<span class="meta">—</span>'}</td></tr>`;
  const missing = [], warn = [];
  if (!(f.name || '').trim()) missing.push(['a name', kind === 'machines' ? 'machine' : 'code']);
  let rows = '';
  const run = Object.keys(RUN_NAMES).filter(k => isSet(f[k])).map(k => `<div>${RUN_NAMES[k]} ${sumVal(f[k], 3)}</div>`).join('');
  if (kind === 'machines') {
    const envs = Object.entries(f.envs || {});
    if (!envs.length) warn.push(['no environment: nothing is built there', 'envs']);
    rows = row('name', 'machine', sumVal(f.name)) + (isSet(f.description) ? row('description', 'machine', mdBlock(f.description)) : '')
      + row('host', 'machine', isSet(f.host) ? sumVal(f.host) : 'this computer') + row('root', 'machine', isSet(f.root) ? sumVal(f.root) : '<span class="meta">~/shipyard</span>')
      + row('builds', 'builds', ['wrapper', 'jobs', 'max_builds', 'vars', 'flags'].filter(k => isSet(f[k])).map(k => `<div>${k.replace('_', ' ')} ${sumVal(f[k], 4)}</div>`).join(''))
      + row('build environments', 'envs', envs.map(([n, l]) => `<div><b>${esc(n)}</b>${l.description ? ` <span class="meta">${esc(l.description)}</span>` : ''}${layerSummary(Object.fromEntries(Object.entries(l).filter(([k]) => k !== 'description' && !RUN_NAMES[k]))).replace(/^<span class="meta">nothing yet<\/span>$/, '')}</div>`).join(''))
      + row('runs', 'run', run || '<span class="meta">as by default (Slurm, srun)</span>')
      + row('run environments', 'runenvs', envs.filter(([, l]) => Object.keys(RUN_NAMES).some(k => isSet(l[k]))).map(([n, l]) => `<div><b>${esc(n)}</b>${layerSummary(Object.fromEntries(Object.entries(l).filter(([k]) => RUN_NAMES[k])))}</div>`).join('') || '<span class="meta">as in Runs</span>');
  } else {
    if (!isSet(f.path)) missing.push(['the path of its local clone', 'code']);
    const sys = f.build_system || 'custom', gen = sys !== 'custom';
    const hand = BH_KEYS.filter(k => isSet(f[k]));
    if (!gen && !isSet(f.build)) warn.push(['no build command (custom): a build does nothing', 'build']);
    rows = row('name', 'code', sumVal(f.name)) + (isSet(f.description) ? row('description', 'code', mdBlock(f.description)) : '')
      + row('path', 'code', sumVal(f.path))
      + row('commit', 'code', f.current ? 'the current state of the clone (uncommitted changes too)' : isSet(f.branch) ? `the commit of ${sumVal(f.branch)}` : 'what is checked out')
      + row('where', 'where', (isSet(f.machines) ? f.machines.map(esc).join(', ') : 'every machine') + (isSet(f.envs) ? ` <span class="meta">in</span> ${f.envs.map(esc).join(', ')}` : ''))
      + row('environment', 'env', CODE_ENV_KEYS.filter(k => isSet(f[k])).map(k => `<div>${esc(Object.fromEntries(LAYER_FIELDS)[k])} ${sumVal(f[k], 4)}</div>`).join(''))
      + row('build system', 'build', `<b>${esc(gen ? BS[sys].label : 'custom')}</b>${gen && isSet(f[sys]) ? ': ' + bsSummary(sys, f[sys]) : gen ? ' <span class="meta">(as the project has it)</span>' : ''}${isSet(f.build_type) ? `<div>build type ${sumVal(f.build_type)}</div>` : ''}`)
      + row(gen ? 'by hand' : 'commands', 'build', hand.map(k => `<div>${esc(Object.fromEntries(LAYER_FIELDS)[k])}${gen ? ' <span class="meta">(replaces the generated one)</span>' : ''} ${sumVal(f[k], 4)}</div>`).join('') || (gen ? '<span class="meta">none: all generated</span>' : ''))
      + (['pre_configure', 'pre_build', 'pre_install', 'pre_test'].some(k => isSet(f[k])) ? row('before the steps', 'build', ['pre_configure', 'pre_build', 'pre_install', 'pre_test'].filter(k => isSet(f[k])).map(k => `<div>${esc(Object.fromEntries(LAYER_FIELDS)[k])} ${sumVal(f[k], 4)}</div>`).join('')) : '')
      + (isSet(f.targets) ? row('builds only', 'build', sumVal(f.targets, 6)) : '')
      + row('tunnel', 'tunnel', !isSet(f.tunnel) || f.tunnel.trim() === 'none' ? '<span class="meta">none: downloads go out from the machine</span>'
        : f.tunnel.trim() === 'all' ? 'every download through shipyard <span class="meta">(http_proxy, https_proxy)</span>' : `git to ${sumVal(f.tunnel)} through shipyard`)
      + (isSet(f.test_targets) ? row('tests offered', 'build', sumVal(f.test_targets, 3)) : '')
      + (isSet(f.test_wrapper) || f.test_on_build ? row('tests', 'build', `${isSet(f.test_wrapper) ? 'in ' + sumVal(f.test_wrapper) : ''}${f.test_on_build ? ' after every build' : ''}`) : '')
      + row('by machine property', 'by', Object.entries(f.by || {}).flatMap(([v, t]) => Object.entries(t).map(([val, l]) => `<div><b>${esc(v)} = ${esc(val)}</b>${layerSummary(l)}</div>`)).join(''))
      + row('on a machine', 'on', Object.entries(f.on || {}).map(([m, l]) => `<div><b>${esc(m)}</b>${layerSummary(l)}</div>`).join(''))
      + row('variants', 'variants', Object.entries(f.variants || {}).map(([v, l]) => `<div><b>${esc(v)}</b>${l.description ? ` <span class="meta">${esc(l.description)}</span>` : ''}${layerSummary({...l, description: ''})}</div>`).join(''))
      + row('running studies', 'run', run || '<span class="meta">as for the machine</span>');
  }
  const head = () => missing.length ? `<div class="banner err">Still missing: ${missing.map(([w, st]) => `<a data-cstep="${st}">${esc(w)}</a>`).join(', ')}</div>` : '';
  const warns = warn.map(([w, st]) => `<div class="banner warn"><a data-cstep="${st}">${esc(w)}</a></div>`).join('');
  const render = d => {
    if (seq !== cfgSumSeq || !$('#cfg-summary')) return;
    const ok = !missing.length && d && !d.error && !d.fail;
    $('#cfg-summary').innerHTML = head() + (d && (d.error || d.fail) ? `<div class="banner err">${d.fail ? esc(d.fail) : `With it, the configuration would not be valid: ${esc(d.error)}`}</div>` : '')
      + warns + (ok ? `<div class="banner info">✓ Ready: <b>${isNew ? 'Add' : 'Save'}</b> writes it, as below.</div>` : '')
      + `<table class="kv">${rows}</table>`
      + (d && d.toml ? `<div class="subhead">As TOML <span class="help">what ${isNew ? 'Add' : 'Save'} writes${d.file ? ` into <code>${esc(d.file)}</code>` : ''}${isNew ? '' : ' (without the comments the file has)'}</span></div><pre data-lang="toml">${esc(d.toml)}</pre>`
        : !d ? '<p class="meta pulse">checking…</p>' : '');
  };
  render(null);
  try { render(await api(`/api/config-draft/${kind}`, {form: f, name: (f.name || '').trim() || 'NAME', orig: name || ''})); }
  catch (e) { render({fail: e.message}); }
}
const FLAGS_HINT = 'KIND = flags, one line per kind (c, cxx, fortran, cuda, hip, ld), for every code built here before its own (a layer of a code drops them with reset): generated build systems put them into <code>-DCMAKE_CXX_FLAGS</code>, make\'s and configure\'s <code>CXXFLAGS=…</code>, meson\'s <code>-Dcpp_args</code>; commands written by hand use <code>{cflags}</code> <code>{cxxflags}</code> <code>{fflags}</code> <code>{cudaflags}</code> <code>{hipflags}</code> <code>{ldflags}</code>. Better than exporting CXXFLAGS in env (which a build system ignores once it is given flags)';
// The codes form's placeholders, beside it (as a study's): every one a build of it has, with its value in the build
// Commands shows (/api/config/explain of the form as it is, not saved) and the step that defines it (⚙ the machine,
// · shipyard); click: written where the cursor was. On top of each step: what it defines, and what it can use.
let cfgLastField = null;
const CPH_SPECIAL = ['study_cmake_args', 'study_make_args', 'build_target', 'test_target'];
const CPH_STATIC = ['machine', 'env', 'code', 'variant', 'src', 'build', 'prefix', 'root', 'jobs', 'build_type', 'cmake_build_type',
  'cflags', 'cxxflags', 'fflags', 'cudaflags', 'hipflags', 'ldflags', ...CPH_SPECIAL];
const CPH_GROUPS = [['build', 'The build'], ['type', 'Build type'], ['var', 'Build vars'], ['flags', 'Compiler flags (of the machine)'], ['needs', 'Codes it needs'],
  ['special', 'Filled in for a study, or a Build of some targets']];
const CPH_HELP = {machine: 'the machine', env: 'its environment (if the machine has them)', code: 'the code', variant: 'the variant (Variants: the other builds)',
  src: "shipyard's checkout of the code for this build", build: 'the build directory', prefix: 'the install directory', root: "the machine's root directory",
  jobs: 'parallel compile jobs (the machine or environment; default $(nproc))', build_type: 'the build type (Build)', cmake_build_type: '-DCMAKE_BUILD_TYPE=… of the build type, or nothing',
  study_cmake_args: "a study's CMake flags (its build)", study_make_args: "a study's make variables (its build)", build_target: 'the targets of a Build of some targets', test_target: 'the test of a test run of some tests'};
function cphFromOf(n, x) {
  if (x.group === 'var') return x.layer === 0 ? 'machine' : /\.by\./.test(x.table) ? 'by' : /\.on\./.test(x.table) ? 'on' : /\.variants\./.test(x.table) ? 'variants' : 'env';
  if (x.group === 'needs') return 'env';
  if (x.group === 'flags') return 'machine';
  return {code: 'code', variant: 'variants', machine: 'where', env: 'where', root: 'machine', jobs: 'machine', build_type: 'build', cmake_build_type: 'build'}[n] || 'shipyard';
}
function cphItems() {
  const av = app.cmdData && app.cmdData.explain && app.cmdData.explain.available;
  if (av) return Object.entries(av).map(([n, x]) => ({name: n, ...x, from: cphFromOf(n, x)}));
  return CPH_STATIC.map(n => { const g = /flags$/.test(n) ? 'flags' : 'build'; return {name: n, group: g, from: cphFromOf(n, {group: g}), source: CPH_HELP[n] || ''}; });
}
const cphGroupOf = x => CPH_SPECIAL.includes(x.name) ? 'special' : ['build_type', 'cmake_build_type'].includes(x.name) ? 'type' : x.group;
function cphFrom(k) {
  if (k === 'machine') return '<span class="phfrom" title="from the machine (and its environment): Configuration → Machines">⚙</span>';
  if (k === 'shipyard') return '<span class="phfrom" title="made by shipyard">·</span>';
  const S = CFG_STEPS(!(app.cfgSel && app.cfgSel.name)).codes, i = S.findIndex(x => x[0] === k);
  return `<a class="phfrom" data-cstep="${k}" title="defined in the step ${esc(i >= 0 ? S[i][1] : k)}">${i + 1}</a>`;
}
function cfgPhHtml() {
  const d = app.cmdData, items = cphItems(), tg = (d && d.targets) || [], has = !!(d && d.explain);
  const pick = tg.length ? `Values: of <select id="cph-target" style="max-width:100%">${tg.map(([m, v]) => `<option value="${esc(JSON.stringify([m, v]))}" ${d.machine === m && d.variant === v ? 'selected' : ''}>${esc(m)}${v !== 'default' ? ':' + esc(v) : ''}</option>`).join('')}</select>` : '';
  const state = d && d.error && !(app.cfgSel && app.cfgSel.name) && !tg.length ? 'Values: once it has a name, a path and somewhere to be built.'
    : d && d.error ? `<div class="cellerr">No values: ${esc(d.error)}</div>` : !d ? '<span class="pulse">working out the values…</span>' : !has && !tg.length ? 'Values: once it is built somewhere (Where).' : '';
  const head = `<h4>Placeholders</h4><div class="help"><code>{NAME}</code> is replaced by its value in env, the commands, the wrapper and vars. Click one to write it where the cursor is; the number is the step that defines it (⚙ the machine, · shipyard).
    <ul><li><code>{name|-DX_*=ON}</code>: the pattern once per element of the var (<code>*</code> the element; nothing if it is empty or not set)</li><li><code>\${VAR}</code>: the shell's, left alone</li></ul>${pick}${state}</div>`;
  return head + CPH_GROUPS.map(([g, title]) => {
    const xs = items.filter(x => cphGroupOf(x) === g);
    const where = x => x.group === 'var' ? cphVarWhere(x) : x.group === 'needs' ? (x.source || '').replace(/ this one is built against \(needs\)$/, '') : '';
    return xs.length ? `<div class="phg"><b>${title}</b>${xs.map(x => `<div class="phc${where(x) ? ' withsrc' : ''}" data-ph="${esc(x.name)}" title="${esc((x.source || CPH_HELP[x.name] || '') + (x.value !== undefined ? '\n' + (x.value || '(empty)') : ''))}">${cphFrom(x.from)}<code>{${esc(x.name)}}</code><span class="mono">${x.value === undefined ? '–' : x.value === '' ? '<i class="meta">empty</i>' : esc(x.value)}</span>${where(x) ? `<span class="phwhere">${esc(where(x))}</span>` : ''}</div>`).join('')}</div>` : '';
  }).join('');
}
// where a build var is set: "machine daint, environment gnu", "by gpu=nvidia", "variant debug" (of the explain's source)
function cphVarWhere(x) {
  const m = /^var \S+ of (.*?)(?: \(([^()]*)\))?$/.exec(x.source || '');
  return m ? 'from ' + m[1] : '';
}
function cfgPhRender() { const e = $('#cfg-ph'); if (e) e.innerHTML = cfgPhHtml(); cfgFlowsRender(); }
// what a step defines and what it can use (its vars and needs as typed)
const varNamesOf = text => (text || '').split('\n').map(l => (l.match(/^\s*([A-Za-z_][\w-]*)\s*=/) || [])[1]).filter(Boolean);
function cfgFlowHtml(k) {
  const P = s => `#cfg-editor [data-cpanel="${k}"] ${s}`;
  const vars = [...new Set([...document.querySelectorAll(P('[data-f="vars"]'))].flatMap(e => varNamesOf(e.value)))];
  const needs = [...new Set([...document.querySelectorAll(P('[data-f="needs"]'))].flatMap(e => e.value.split(/[,\s]+/).map(x => x.split(':')[0]).filter(Boolean)))];
  const chips = ns => ns.map(n => phChip(n)).join(' '), m = t => `<span class="meta">${t}</span>`;
  const row = (label, html) => `<b>${label}</b><span>${html}</span>`, all = m('every placeholder on the right');
  const own = (more = '') => [chips(vars), chips(needs.flatMap(n => [n + '.prefix', n + '.src', n + '.build'])), more].filter(Boolean).join(' ');
  const flows = {
    code: [row('defines', chips(['code', 'src']) + ' ' + m('(shipyard checks the code out there for each build)')), row('can use', m('no placeholders'))],
    where: [row('defines', chips(['machine', 'env']) + ' ' + m('and, from the machines checked: {root} {jobs}, their vars and compiler flags')), row('can use', m('no placeholders: it decides which builds there are'))],
    env: [row('defines', own() || m('a var per line <code>name = value</code> of vars; <code>{other.prefix}</code> <code>{other.src}</code> <code>{other.build}</code> of each code it needs')), row('can use', all + ' ' + m('(a var also the other vars)'))],
    build: [row('defines', chips(['build_type', 'cmake_build_type'])), row('can use', all + ' ' + m('(a command for some targets or tests also <code>{build_target}</code>, <code>{test_target}</code>)'))],
    by: [row('defines', own() ? own() + ' ' + m('(for those machines: over those of the code)') : m('the vars of its blocks, for those machines')), row('can use', all)],
    on: [row('defines', own() ? own() + ' ' + m('(on that machine: over those of the code)') : m('the vars of its blocks, on that machine')), row('can use', all)],
    variants: [row('defines', chips(['variant']) + ' ' + (own() ? own() + ' ' + m('(in that variant)') : m('and the vars of each variant'))), row('can use', all)],
    run: [row('defines', m('no placeholders')), row('can use', m("a study run's: its values and those of its build (<code>{prefix}</code> …); the launcher also <code>{nodes}</code> <code>{ntasks}</code> of the job script's #SBATCH lines"))]};
  const r = flows[k] || [];
  return r.length ? `<div class="phflow">${r.join('')}</div>` : '';
}
function cfgFlowsRender() { document.querySelectorAll('#cfg-editor [data-cflow]').forEach(e => { e.innerHTML = cfgFlowHtml(e.dataset.cflow); }); }
document.addEventListener('focusin', ev => {
  const t = ev.target;
  if (t.closest('#cfg-editor') && !t.closest('#cfg-ph, #cmdpanel') && (t.tagName === 'TEXTAREA' || (t.tagName === 'INPUT' && t.type === 'text'))) cfgLastField = t;
});
document.addEventListener('mousedown', ev => { if (ev.target.closest('#cfg-editor [data-ph]') && !ev.target.closest('[data-cstep]')) ev.preventDefault(); });  // (the field keeps its cursor)
document.addEventListener('click', ev => {
  const p = ev.target.closest('#cfg-editor [data-ph]');
  if (p && !ev.target.closest('[data-cstep]')) insertPlaceholder(p.dataset.ph, cfgLastField);
});
function renderCfgEditor() {
  const ed = $('#cfg-editor');
  if (!cfgData || !app.cfgSel) { ed.innerHTML = cfgData ? '<div class="editor meta">Choose a machine or code, or add one.</div>' : ''; app.cfgShown = null; return; }
  const {kind, name} = app.cfgSel, isNew = !name, e = name ? cfgData[kind][name] : null;
  if (name && !e) { ed.innerHTML = `<div class="editor">No ${kind.slice(0, -1)} ${esc(name)}.</div>`; return; }
  const key = `${kind}/${name}/${app.cfgTab}`;
  if (app.cfgShown === key) return;  // (keeps what is being typed)
  if (app.cfgRestore && (app.cfgRestore.key !== `${kind}/${name || ''}` || app.cfgTab !== 'toml')) app.cfgRestore = null;
  app.cfgShown = key; app.cfgDirty = false; app.cfgOut = '';
  if (kind === 'machines' && name) setTimeout(() => cleanLoad(name), 0);  // (its clean-up: going on, or shown, as left)
  if (app.cfgStepOf !== kind + '/' + name) { app.cfgStep = ''; app.cfgStepOf = kind + '/' + name; }
  const f = e ? e.form : (kind === 'machines' ? {host: '', root: '', description: '', env: '', wrapper: '', jobs: '', max_builds: '', vars: '', envs: {}}
    : {path: '', description: '', branch: '', current: false, machines: [], on: {}, variants: {}, ...EMPTY_LAYER});
  const file = e ? (e.alone ? `<div class="meta">file <code>${esc(e.file)}</code></div>`
    : `<div class="meta">defined in <code>${esc(e.file)}</code> with others: saving moves it into <code>${esc(cfgData.dir)}/${kind}/${esc(name)}.toml</code> (the rest of that file stays as it is)</div>`)
    : `<div class="meta">goes into <code>${esc(cfgData.dir)}/${kind}/NAME.toml</code></div>`;
  let body;
  if (app.cfgTab === 'history') {
    body = `<p class="help">Each save of the ${kind.slice(0, -1)} is a version (from the form, the TOML, a restore); a change made outside shipyard is kept as one when shipyard next looks. <b>Restore</b> loads a version into the TOML tab, not saved: <b>Save</b> there makes it the current one (checked as a whole first).</p>
      <div class="vhist">${vhistHtml(kind, name)}</div>`;
  } else if (app.cfgTab === 'toml') {
    const raw = app.cfgRestore ? app.cfgRestore.raw : e ? e.raw : (kind === 'machines' ? '[machines.NAME]\nhost = ""          # ssh host; empty: this machine\nroot = "~/shipyard"\n\n[machines.NAME.envs.default]  # (every machine needs an environment)\nenv = \'\'\'\n\'\'\'\n'
      : '[codes.NAME]\npath = "~/projects/NAME"\nbuild = \'\'\'\n\n\'\'\'\n');
    body = `${app.cfgRestore ? `<div class="banner info" style="margin:8px 0">${app.cfgRestore.of ? `Version ${app.cfgRestore.n} of the removed ${kind.slice(0, -1)} ${esc(app.cfgRestore.shown)}, not saved: <b>Add</b> makes it again (its history goes on; checked as a whole first). <a data-hback>Start empty instead</a>`
      : `Version ${app.cfgRestore.n} of the ${kind.slice(0, -1)}, not saved: <b>Save</b> makes it the current one (checked as a whole first). <a data-hback>Back to how it is now</a>`}</div>` : ''}
      <p class="help">The ${kind.slice(0, -1)} as TOML: comments stay. The tables must all be <code>[${kind}.NAME…]</code> of one ${kind.slice(0, -1)} (renaming it here renames it).</p>
      <textarea class="raw" id="cfg-raw" data-lang="toml" spellcheck="false">${esc(raw)}</textarea>`;
  } else if (kind === 'machines') {
    body = cfgStepsHtml(kind, isNew, {machine: `<div class="fields">
      ${fld('name', 'name', name || '', {mono: true, ph: 'daint', hint: 'letters, digits, _ and -; used in code@machine'})}
      ${fld('description', 'description', f.description, {md: true, hint: 'Markdown: **bold**, *italic*, `code`, - lists, | tables |, [links](https://…)'})}
      ${fld('host', 'host', f.host, {mono: true, ph: 'empty: this machine', hint: 'ssh host, as in ~/.ssh/config', combo: ((cfgData || {}).ssh_hosts || []).map(h => [h, '~/.ssh/config'])})}
      ${fld('root', 'root', f.root, {mono: true, ph: '~/shipyard', hint: 'where repositories, sources, builds and installs go there; $VARIABLES are expanded there'})}
    </div>`, builds: `<div class="fields">
      ${fld('build vars', 'vars', f.vars, {area: true, ph: 'gpu_arch = sm_90', hint: BUILD_VARS_HINT + ' An environment adds its own (they win); a code can override them, and choose its settings by them (By property)'})}
      ${fld('wrapper', 'wrapper', f.wrapper, {mono: true, ph: 'uenv run --view=default prgenv-gnu/24.11:v1 --', hint: 'command prefix every build runs inside (e.g. a uenv, or srun … to build on a compute node)'})}
      ${fld('jobs', 'jobs', f.jobs, {mono: true, ph: '$(nproc)', hint: '{jobs}: parallel compile jobs'})}
      ${fld('max_builds', 'max_builds', f.max_builds, {mono: true, ph: '1', hint: 'builds at the same time on this machine'})}
      ${fld('flags', 'flags', f.flags || '', {area: true, lang: 'text', ph: 'cxx = -O3 -march=native\nld = -L/opt/lib', hint: FLAGS_HINT + '; an environment adds its own'})}
    </div>`,
      ...(envs => ({
        envs: `<div id="cfg-envs" data-had="${Object.keys(f.envs || {}).length || isNew ? 1 : 0}">${envs.map(([n, l, id]) => envBlock(n, l, false, id)).join('') || '<p class="cellerr">No environment yet: nothing is built on this machine until it has one.</p>'}</div>`,
        run: `<div class="fields">${runFields(f, '')}</div>`,
        runenvs: `<div id="cfg-runenvs">${envs.map(([n, l, id]) => runEnvBlock(n, l, id)).join('')}<p class="meta renvnone"${envs.length ? ' hidden' : ''}>No environment yet: add one in Build environments.</p></div>`}))(
        (Object.keys(f.envs || {}).length ? Object.entries(f.envs) : isNew ? [['default', {}]] : []).map(([n, l]) => [n, l, ++app.envSeq]))});
  } else {
    const lf = layerFields(f, false);
    body = cfgStepsHtml(kind, isNew, {code: `<div class="fields">
      ${fld('name', 'name', name || '', {mono: true, ph: 'quda'})}
      ${fld('description', 'description', f.description, {md: true, hint: 'Markdown: **bold**, *italic*, `code`, - lists, | tables |, [links](https://…)'})}
      ${fld('path', 'path', f.path, {mono: true, ph: '~/projects/quda', hint: 'the local clone the code comes from'})}
      ${sourceFields(f, false)}</div>`,
      where: `<div class="fields">
      ${fld('machines', 'machines', '', {html: machineChecks('machines', f.machines), hint: 'where it is built (a machine: in each of its environments; M%E: in that one only); none checked: everywhere'})}
      ${envChecks(f.envs, false)}</div>`,
      env: `<div class="fields">${lf.env}</div>`,
      build: `<div class="fields">${lf.build}</div>`,
      tunnel: TUNNEL_HELP + `<div class="fields">${lf.tunnel}</div>`,
      by: `<div id="cfg-by">${Object.entries(f.by || {}).flatMap(([v, t]) => Object.entries(t).map(([val, l]) => byBlock(v, val, l))).join('')}</div>`,
      on: `<div id="cfg-on">${Object.entries(f.on || {}).map(([m, l]) => onBlock(m, l)).join('')}</div>`,
      variants: `<div id="cfg-variants">${Object.entries(f.variants || {}).map(([v, l]) => variantBlock(v, l)).join('')}</div>`,
      run: `<div class="fields">${runFields(f, 'of the machine and environment')}</div>`});
  }
  const comments = e && /(^|\n)\s*#|\s#/.test(e.raw);
  const withCmd = cmdOpen && kind === 'codes';
  ed.innerHTML = `<div class="editor${withCmd ? ' withcmd' : ''}">
    <div class="row"><h3>${ico(kind === 'machines' ? 'machine' : 'code')}${isNew ? 'New ' + KINDS[kind].toLowerCase() : KINDS[kind] + ' ' + esc(name)}</h3>
      <span style="margin-left:auto" class="row">
        ${kind === 'machines' && !isNew ? '<button data-cfg="test" title="ssh, the root, git and the environment there">Test</button>' : ''}
        ${kind === 'machines' && !isNew ? '<button data-cfg="orphans" title="directories there of codes and variants it no longer builds (renamed, removed)">Clean up…</button>' : ''}
        ${kind === 'codes' ? `<button data-cmd-open class="${cmdOpen ? 'on' : ''}" title="How the commands of a build of this code come about with the settings as they are here (also before saving): every part of them, the layer it comes from, and why">Commands</button>` : ''}
        ${!isNew ? '<button data-cfg="delete">Delete</button>' : ''}
        ${app.cfgTab === 'history' ? '' : `<button class="primary" data-cfg="save">${isNew ? 'Add' : 'Save'}</button>`}</span></div>
    ${file}
    <div class="tabs"><a class="${app.cfgTab === 'form' ? 'on' : ''}" data-ctab="form">Form</a><a class="${app.cfgTab === 'toml' ? 'on' : ''}" data-ctab="toml">TOML</a>${isNew ? '' : `<a class="${app.cfgTab === 'history' ? 'on' : ''}" data-ctab="history" title="Its versions: each save one, what it changed, restoring one">History</a>`}</div>
    ${app.cfgTab === 'form' && comments ? `<p class="help">Saving the form rewrites the ${kind.slice(0, -1)}'s TOML, without its comments (the TOML tab keeps them).</p>` : ''}
    ${kind === 'codes' && app.cfgTab === 'form' ? `<div class="sgrid"><div class="smain">${body}</div><aside class="sph" id="cfg-ph">${cfgPhHtml()}</aside></div>` : body}
    <div id="cfg-clean"></div><div id="cfg-out"></div>${withCmd ? cmdPanelHtml() : ''}</div>`;
  ed.querySelectorAll('.fields').forEach(syncSource);
  if (app.cfgTab === 'history') vhistLoad(kind, name);
  if (app.cfgRestore) app.cfgDirty = true;
  bsMode();
  app.cfgOrig = cfgSnap();
  if (kind === 'codes' && name) bsOffer(name);
  validateCfg(); cfgStepMarks(); subSumAll(ed);
  if (app.cfgStep === 'summary') cfgSummary();
  if (kind === 'codes' && app.cfgTab === 'form') cfgFlowsRender();
  if (withCmd || (kind === 'codes' && app.cfgTab === 'form')) { app.cmdData = null; cfgPhRender(); cmdRefresh(); }
}

// A build type that no command uses: the configure fields get a red border and say so (as you type).
// Used: {build_type} or {cmake_build_type} in configure, build or a var (of any layer of the code).
function validateCfg() {
  const ed = $('#cfg-editor .editor');
  if (!ed || !app.cfgSel || app.cfgSel.kind !== 'codes' || app.cfgTab !== 'form') return;
  const fields = [...ed.querySelectorAll('[data-f]')];
  const bsys = ed.querySelector('select[data-f=build_system]');
  if (bsys && bsys.value !== 'custom' && !fields.some(e => e.dataset.f === 'configure' && e.value.trim())) {  // (the generated configure has {cmake_build_type})
    for (const c of fields.filter(e => e.dataset.f === 'configure')) { c.classList.remove('invalid'); const m = c.parentElement.querySelector('.verr'); if (m) m.remove(); }
    return;
  }
  const val = f => fields.filter(e => e.dataset.f === f).map(e => e.value || '').join('\n');
  const set = fields.filter(e => e.dataset.f === 'build_type').map(e => e.value.trim()).filter(Boolean);
  const used = /\{(cmake_)?build_type\}/.test(val('configure') + val('build') + val('install') + val('test') + val('vars'));
  const literal = set.length && set.every(t => (val('configure') + val('build')).includes(`CMAKE_BUILD_TYPE=${t}`));
  const bad = set.length && !used && !literal;
  for (const c of fields.filter(e => e.dataset.f === 'configure')) {
    const top = !c.closest('.sub');
    const on = bad && (top || c.value.trim());  // (the code's configure, and those a machine or variant sets)
    c.classList.toggle('invalid', !!on);
    let msg = c.parentElement.querySelector('.verr');
    if (on && !msg) { msg = document.createElement('div'); msg.className = 'verr'; c.after(msg); }
    if (msg) {
      if (on) msg.innerHTML = `build_type ${esc(set.join(', '))} is set, but no command uses it: add <code>{cmake_build_type}</code> (or <code>-DCMAKE_BUILD_TYPE={build_type}</code>)`;
      else msg.remove();
    }
  }
}
document.addEventListener('input', ev => { if (ev.target.closest('#cfg-editor')) validateCfg(); });
document.addEventListener('toggle', ev => { if (ev.target.matches && ev.target.matches('details.jpick')) app.jobPickOpen = ev.target.open ? +ev.target.dataset.job : app.jobPickOpen === +ev.target.dataset.job ? null : app.jobPickOpen; }, true);
document.addEventListener('input', ev => {  // (the profiler's command: what {profile} is)
  const o = $('#sf-profis');
  if (o && ev.target.matches('[data-s="profile.command"], [data-s="profile.runs"]')) o.innerHTML = profIsHtml(readStudyForm().profile);
  const c = ev.target.closest('[data-jcard]'), k = c && +c.dataset.jcard, oj = c && $(`#sf-profis${k}`);
  if (oj && ev.target.matches('[data-j="profile.command"], [data-j="profile.runs"]')) oj.innerHTML = profIsHtml((readStudyForm().jobs[k - 1] || {}).profile || {});
});

function gatherLayer(root) {
  const out = {};
  for (const el of root.querySelectorAll('[data-f]')) {
    const sub = el.closest('.sub');
    if ((root.classList.contains('sub') ? sub !== root : !!sub)) continue;  // (fields of this level only)
    const k = el.dataset.f;
    if (el.hasAttribute('data-multi')) out[k] = [...el.querySelectorAll('input:checked')].map(x => x.value);
    else if (el.type === 'checkbox') out[k] = el.checked;
    else out[k] = el.value;
  }
  return out;
}

function gatherForm() {
  const ed = $('#cfg-editor .editor');
  const bad = ed.querySelector('details.bsys.bad .bs-err');
  if (bad) throw new Error(BS[bad.closest('details.bsys').dataset.sys].label + ': ' + bad.textContent);
  const f = gatherLayer(ed);
  if (app.cfgSel.kind === 'machines') {
    f.envs = {};
    for (const b of ed.querySelectorAll('.sub[data-layer=envs]')) {
      const k = b.querySelector('[data-key]').value.trim(), orig = b.querySelector('[data-key]').dataset.orig;
      if (!k) throw new Error('Every environment needs a name');
      if (f.envs[k]) throw new Error(`environment ${k} twice`);
      const rb = ed.querySelector(`.sub[data-layer=runenvs][data-envid="${b.dataset.envid}"]`);
      f.envs[k] = {...gatherLayer(b), ...(rb ? gatherLayer(rb) : {})};
      if (orig && orig !== k) (f.renames = f.renames || {})[orig] = k;  // (renamed: its builds go along)
      const ad = b.querySelector('[data-adopt]');
      if (ad && ad.checked) (f.renames = f.renames || {})[''] = k;  // (the builds so far: into this one)
    }
  }
  if (app.cfgSel.kind === 'codes') {
    f.on = {}; f.variants = {}; f.by = {};
    for (const b of ed.querySelectorAll('.sub[data-layer=by]')) {
      const v = b.querySelector('[data-key]').value.trim(), val = b.querySelector('[data-key2]').value.trim();
      if (!v || !val) throw new Error('Each "by" table needs a var and a value (or default)');
      f.by[v] = f.by[v] || {};
      if (f.by[v][val]) throw new Error(`by ${v} = ${val} twice`);
      f.by[v][val] = gatherLayer(b);
    }
    for (const b of ed.querySelectorAll('.sub[data-layer=on], .sub[data-layer=variants]')) {
      const k = b.querySelector('[data-key]').value.trim(), l = gatherLayer(b);
      if (!k) throw new Error(b.dataset.layer === 'on' ? 'Choose the machine of each "on" block' : 'Every variant needs a name');
      if (f[b.dataset.layer][k]) throw new Error(`${k} twice in ${b.dataset.layer === 'on' ? '"on a machine"' : 'variants'}`);
      f[b.dataset.layer][k] = l;
      const orig = b.querySelector('[data-key]').dataset.orig;  // (a renamed variant: its builds go along)
      if (b.dataset.layer === 'variants' && orig && orig !== k) (f.renames = f.renames || {})[orig] = k;
    }
  }
  return f;
}

// --- a machine's clean-up (Clean up…): on the server, in the background; shown as it is whenever the machine is, its
// state followed while it looks or removes (the page may show something else meanwhile and come back)
const cleanSt = {};  // {machine: its state (the server's cleanup_state)}
const cleanErr = {};  // {machine: why Remove selected was refused (beside it, until it is pressed again or the list changes)}
let cleanTimer = null;
const cleanBusy = st => st && (st.state === 'looking' || st.state === 'removing');
const cleanShown = name => view === 'config' && app.cfgSel && app.cfgSel.kind === 'machines' && app.cfgSel.name === name;
async function cleanLoad(name) {
  clearTimeout(cleanTimer);
  try { cleanSt[name] = await api(`/api/machine/${encodeURIComponent(name)}/cleanup`); } catch (e) { return; }
  if (!cleanShown(name)) return;
  cleanRender(name);
  if (cleanBusy(cleanSt[name])) cleanTimer = setTimeout(() => cleanShown(name) && cleanLoad(name), 1000);
}
function cleanRender(name) {
  const el = $('#cfg-clean'), st = cleanSt[name] || {state: 'none'}, b = $('[data-cfg=orphans]');
  if (b) { b.classList.toggle('busy', cleanBusy(st)); b.disabled = cleanBusy(st); }
  if (!el) return;
  const h = cleanHtml(name, st);
  if (el.dataset.h === h) return;  // (unchanged: left alone, its boxes as ticked)
  const key = i => JSON.stringify([i.code, i.dir, i.env]), was = {};  // (the same items again: as they were ticked)
  el.querySelectorAll('[data-orphan]').forEach(c => { const i = (el._items || [])[+c.dataset.orphan]; if (i) was[key(i)] = c.checked; });
  el.dataset.h = h; el.innerHTML = h; el._items = st.items || [];
  el.querySelectorAll('[data-orphan]').forEach(c => { const k = key(el._items[+c.dataset.orphan]); if (k in was) c.checked = was[k]; });
}
async function cleanStart(name) {
  try { cleanSt[name] = await api(`/api/machine/${encodeURIComponent(name)}/orphans`, {}); } catch (e) { return toast(e.message, 8000); }
  cleanLoad(name);
}
async function cleanAct(what, name) {
  if (!name) return;
  const st = cleanSt[name] || {}, url = `/api/machine/${encodeURIComponent(name)}`;
  try {
    if (what === 'remove') {
      const items = [...document.querySelectorAll('#cfg-clean [data-orphan]')].filter(c => c.checked).map(c => st.items[+c.dataset.orphan]);
      if (!items.length) return toast('Nothing ticked');
      const kb = items.reduce((a, i) => a + (i.kb || 0), 0);
      if (!confirm(`Remove on ${name} (${fmtMem(kb)}): ${items.map(cleanName).join(', ')}?`)) return;
      delete cleanErr[name];
      try { cleanSt[name] = await api(`${url}/prune`, {items: items.map(i => ({code: i.code, dir: i.dir, env: i.env}))}); }
      catch (e) { cleanErr[name] = e.message; return cleanRender(name); }
      return cleanLoad(name);
    } else if (what === 'cancel') {
      if (!confirm(`Stop removing on ${name}? What is removed by then stays removed; the rest stays.`)) return;
      cleanSt[name] = await api(`${url}/cleanup/cancel`, {});
    }
    delete cleanErr[name];
    if (what === 'close') cleanSt[name] = await api(`${url}/cleanup/close`, {});
    else if (what === 'again') return cleanStart(name);
  } catch (e) { toast(e.message, 8000); }
  cleanLoad(name);
}
const cleanName = i => i.kind === 'snapshot' ? `${i.partial ? 'incomplete ' : ''}snapshot of build ${i.build}` : i.whole ? `${i.code} (the whole code)` : `${i.code}:${i.variant || i.dir}${i.env ? ' in ' + i.env : ''}`;
const nfmt = n => Number(n || 0).toLocaleString('en-US');
function cleanHtml(name, st) {
  if (!st || st.state === 'none') return '';
  const close = cleanBusy(st) ? '' : '<button class="small" data-clean="close" title="Close: forget what was found (Clean up… looks again)">✕ Close</button>';
  const head = (text, extra = '') => `<div class="row" style="margin-top:10px"><b>Clean up ${esc(name)}</b><span class="meta">${text}</span><span style="margin-left:auto" class="row">${extra}${close}</span></div>`;
  const since = t => t ? `${Math.max(0, Math.round(Date.now() / 1000 - t))} s` : '';
  if (st.state === 'looking') return head(`looking… (${since(st.started)}: the sizes of its directories; you may go elsewhere meanwhile, it goes on)`) + '<div class="pbar busy"><div></div></div>';
  if (st.state === 'error' && !(st.items || []).length) return head('') + `<div class="err-inline">${esc(st.error || 'failed')}</div>`;
  if (st.state === 'removing') {
    const p = st.progress || {}, pct = p.files ? Math.min(100, Math.round(100 * p.done / p.files)) : undefined;
    const what = (st.items || []).filter(i => (st.chosen || []).some(([c, d, e]) => c === i.code && d === i.dir && e === i.env));
    return head(st.cancel ? 'cancelling…' : `removing… (${since(st.removing_since)}; you may go elsewhere meanwhile, it goes on)`,
        `<button class="small" data-clean="cancel" ${st.cancel ? 'disabled' : ''} title="Stop removing: what is removed by then stays removed">Cancel</button>`)
      + progBar({pct}) + `<div class="meta">${p.files ? `${nfmt(p.done)} of ${nfmt(p.files)} files and directories (${pct}%) · about ${fmtMem(p.kb * Math.min(1, p.done / p.files))} of ${fmtMem(p.kb)}` : `${nfmt(p.done)} files and directories`}: ${what.map(i => esc(cleanName(i))).join(', ')}</div>`
      + (p.current ? `<div class="meta mono" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(p.current)}">${esc(p.current)}</div>` : '');
  }
  const items = st.items || [], total = items.reduce((a, i) => a + (i.kb || 0), 0);
  const note = st.state === 'removed' ? `<div class="banner info" style="margin:6px 0">Removed ${(st.removed || []).map(i => esc(cleanName(i))).join(', ')} (${fmtMem((st.removed || []).reduce((a, i) => a + (i.kb || 0), 0))}).</div>`
    : st.state === 'error' ? `<div class="err-inline" style="margin:6px 0">Removing failed: ${esc(st.error || 'failed')}. Some of it may be gone: <a data-clean="again">look again</a>.</div>`
    : st.state === 'cancelled' ? `<div class="banner warn" style="margin:6px 0">Cancelled after ${nfmt((st.progress || {}).done)} of ${nfmt((st.progress || {}).files)} files and directories: what was removed by then is gone, the rest is still there. The sizes below are from before: <a data-clean="again">look again</a>.</div>` : '';
  if (!items.length) return head('') + note + `<p class="help">Nothing ${st.state === 'found' ? '' : 'more '}to clean up on ${esc(name)}: every directory there belongs to a code and variant built there.</p>`;
  return head(st.looked ? `looked ${ago(st.looked)}` : '', `<button class="small" data-clean="again" title="Look again (the sizes now)">Look again</button>`) + note
    + `<p class="help">On ${esc(name)}, of codes and variants it no longer builds (renamed, removed, or not on it any more). Their builds stay in the history.</p>
    <table class="orphans"><tr><th></th><th>code, variant</th><th class="num">size</th><th class="num">files</th><th>last build</th></tr>${items.map((i, n) => `<tr><td><input type="checkbox" checked data-orphan="${n}"></td>
      <td><b>${esc(i.code || 'snapshot')}</b>${i.kind === 'snapshot' ? ` <span class="meta">of build ${esc(String(i.build))}${i.partial ? ' (incomplete: one cut short or replaced)' : ''}</span>` : i.whole ? ' <span class="meta">(the whole code)</span>' : ':' + esc(i.variant || i.dir) + (i.env ? ` <span class="meta">in ${esc(i.env)}</span>` : '')}
        <div class="meta mono">${i.paths.map(esc).join('<br>') || '(only its ref in the repository)'}</div></td>
      <td class="num">${fmtMem(i.kb)}</td><td class="num">${i.files ? nfmt(i.files) : ''}</td><td class="meta">${i.last ? `last build ${i.last.id}, ${ago(i.last.finished)}` : ''}</td></tr>`).join('')}
      <tfoot><tr><td></td><td class="meta">total</td><td class="num">${fmtMem(total)}</td><td class="num">${nfmt(items.reduce((a, i) => a + (i.files || 0), 0))}</td><td></td></tr></tfoot></table>
    <div class="row"><button class="primary" data-clean="remove">Remove selected</button>${cleanErr[name] ? `<span class="clean-err">${esc(cleanErr[name])}</span>` : ''}</div>`;
}
function cfgShowOut(html) { app.cfgOut = html; const o = $('#cfg-out'); if (o) o.innerHTML = html; }

async function cfgAction(what) {
  const {kind, name} = app.cfgSel;
  try {
    if (what === 'save') {
      let body;
      if (app.cfgTab === 'toml') body = {raw: $('#cfg-raw').value, restore: app.cfgRestore ? app.cfgRestore.n : null, restore_of: app.cfgRestore ? app.cfgRestore.of : null};
      else { const f = gatherForm(); body = {form: f, name: f.name}; }
      const r = await api(name ? `/api/config/${kind}/${encodeURIComponent(name)}` : `/api/config/${kind}`, body);
      app.cfgDirty = false; app.cfgShown = null; app.cfgRestore = null;
      const moved = r.moved && r.moved.length ? ` Builds moved along: ${r.moved.join('; ')} (stale until built again; Clean up on the machines removes the old directories).` : '';
      toast(`Saved ${r.file}.` + moved, moved ? 8000 : 3000);
      await loadConfig();
      if (r.name !== name) cfgHash(kind, r.name);
    } else if (what === 'delete') {
      if (!confirm(`Delete ${kind.slice(0, -1)} ${name}? (Its builds stay on the machines and in the history.)`)) return;
      const r = await api(`/api/config/${kind}/${encodeURIComponent(name)}/delete`, {});
      toast(`Removed from ${r.file}`); app.cfgDirty = false; app.cfgShown = null; cfgHash(); await loadConfig();
    } else if (what === 'test') {
      cfgShowOut('<p class="meta">Testing…</p>');
      const r = await api(`/api/machine/${encodeURIComponent(name)}/test`, {});
      cfgShowOut(`<p class="help">ssh, the root, git and the environment (with the machine's env and wrapper; each of its environments):</p><pre>${esc(r.output)}</pre>`);
    }
  } catch (e) { cfgShowOut(`<div class="err-inline">${esc(e.message)}</div>`); }
}

// The form or TOML differs from the machine or code as shown (cfgDirty: something was typed or clicked there; a field
// left as it was, a block opened and closed: no change); a version restored, not saved: changed
function cfgSnap() {
  if (app.cfgTab === 'toml') { const r = $('#cfg-raw'); return r ? r.value : ''; }
  if (app.cfgTab !== 'form' || !$('#cfg-editor .editor')) return '';
  const bs = x => Object.fromEntries(Object.entries(x).map(([k, v]) => [k, k in BS && typeof v === 'string' && v ? JSON.parse(v)  // (a build system's
    : v && typeof v === 'object' && !Array.isArray(v) ? bs(v) : v]));                                                    // settings: JSON, their order as touched)
  try { return sortedJson(bs(gatherForm())); } catch (e) { return 'error: ' + e.message; }
}
const cfgChanged = () => app.cfgDirty && (!!app.cfgRestore || cfgSnap() !== app.cfgOrig);
function leaveCfg() {  // (discarded: not asked again, as the hash changes)
  if (!cfgChanged()) return true;
  if (!confirm('Discard the changes you have not saved?')) return false;
  app.cfgDirty = false; return true;
}

document.addEventListener('input', ev => { if (ev.target.closest('#cfg-editor') && !ev.target.closest('#cfg-clean')) app.cfgDirty = true; });
document.addEventListener('change', ev => {
  if (ev.target.closest('#cfg-editor') && !ev.target.closest('#cfg-clean')) app.cfgDirty = true;  // (what to clean up: no setting)
});
document.addEventListener('click', ev => {
  const t = ev.target;
  const li = t.closest('#cfg-list a.item[href]');  // (a removed one: its history opened, nothing left; asked as one is restored)
  if (li && li.getAttribute('href') === location.hash) {  // (the one shown: discarded, as it is again)
    if (cfgChanged() && leaveCfg()) { app.cfgShown = null; renderCfgEditor(); }
    return;
  }
  if (li && !leaveCfg()) { ev.preventDefault(); return; }
  const n = t.closest('[data-cfg-new]');
  if (n) { if (leaveCfg()) { app.cfgTab = 'form'; app.cfgShown = null; cfgHash(n.dataset.cfgNew); } return; }
  const ct = t.closest('[data-ctab]');
  if (ct) { if (ct.dataset.ctab !== app.cfgTab && leaveCfg()) { app.cfgTab = ct.dataset.ctab; renderCfgEditor(); } return; }
  if (t.closest('#cfg-editor [data-hback]')) { if (leaveCfg()) { app.cfgRestore = null; app.cfgShown = null; renderCfgEditor(); } return; }
  const c = t.closest('[data-cfg]');
  if (c && c.dataset.cfg === 'orphans') { if (!c.classList.contains('busy')) cleanStart(app.cfgSel.name); return; }  // (in the background: cleanLoad follows it)
  if (c) { if (c.classList.contains('busy')) return; pulse(c, true); cfgAction(c.dataset.cfg).finally(() => pulse(c, false)); return; }
  const cl = t.closest('[data-clean]');
  if (cl && !cl.disabled) { cleanAct(cl.dataset.clean, app.cfgSel && app.cfgSel.name); return; }
  const add = t.closest('[data-cfg-add]');
  if (add) {
    app.cfgDirty = true;
    if (add.dataset.cfgAdd === 'by') {
      const last = [...document.querySelectorAll('#cfg-by .sub [data-key]')].pop();
      $('#cfg-by').insertAdjacentHTML('beforeend', byBlock(last ? last.value : '', '', EMPTY_LAYER));
    } else if (add.dataset.cfgAdd === 'on') $('#cfg-on').insertAdjacentHTML('beforeend', onBlock($('#cfg-add-on').value, EMPTY_LAYER, true));
    else if (add.dataset.cfgAdd === 'envs') {
      const box = $('#cfg-envs'), adopt = box.dataset.had === '0' && !box.querySelector('[data-adopt]');
      const none = box.querySelector('p.cellerr'); if (none) none.remove();
      const id = ++app.envSeq;
      box.insertAdjacentHTML('beforeend', envBlock('', {}, adopt, id));
      const rb = $('#cfg-runenvs'); if (rb) { rb.querySelector('.renvnone').before(document.createRange().createContextualFragment(runEnvBlock('', {}, id))); rb.querySelector('.renvnone').hidden = true; }
    } else $('#cfg-variants').insertAdjacentHTML('beforeend', variantBlock('', {...EMPTY_LAYER, machines: []}));
    const nw = document.querySelector('#cfg-editor .sub.coll:last-child:has([data-key][data-orig=""])'); if (nw) nw.querySelector('[data-key]').focus();
    bsMode(); if (app.cfgSel && app.cfgSel.kind === 'codes') bsOffer(app.cfgSel.name);
    validateCfg();
    return;
  }
  const rm = t.closest('[data-cfg-rm]');
  if (rm) {
    app.cfgDirty = true;
    const s = rm.closest('.sub');
    if (s.dataset.layer === 'envs') {  // (and its run environment)
      const r = document.querySelector(`#cfg-runenvs .sub[data-envid="${s.dataset.envid}"]`); if (r) r.remove();
      const none = document.querySelector('#cfg-runenvs .renvnone'); if (none) none.hidden = !!document.querySelector('#cfg-runenvs .sub');
    }
    s.remove(); validateCfg();
  }
});
window.addEventListener('beforeunload', ev => { if ((view === 'config' && cfgChanged()) || (view === 'run' && app.runFormDirty)) { ev.preventDefault(); ev.returnValue = ''; } });

// --- run: studies ---------------------------------------------------------------------------------------
// A study (its study.toml): its points × targets × repeats, the builds they need, their jobs and results.
let runList = null, runAt = 0;
let runShown = null, runMeta = {locations: [], codes: {}, machines: {}};
const runPoints = new Set();  // (the points the actions are limited to; none: all)
const runBuildSel = new Set();  // (the builds Build is limited to, ticked in the tab Builds: target and instance; none: what the runs need)
const bselKey = b => (b.code || '') + ' ' + b.target + ' ' + b.variant;  // (not \0: an attribute cannot hold it)
const needsBuild = b => !['up to date', 'running', 'starting', 'queued', 'error'].includes(b.state);
// Trials (trial runs: Try) or the real runs: what the study's tabs show and act on, per study (as chosen last; not
// chosen yet: trials while a study has trial runs and no real ones)
let runTrialMap = {}; try { runTrialMap = JSON.parse(localStorage.getItem('shipyard.trialmode') || '{}') || {}; } catch (e) { runTrialMap = {}; }
const inTrial = () => runTrialMap[app.runSel] === true;
function setTrial(on) { runTrialMap[app.runSel] = !!on; try { localStorage.setItem('shipyard.trialmode', JSON.stringify(runTrialMap)); } catch (e) { /* (not kept) */ } }
// a kept trial shown instead of the trial now (the trial runs as they were before a Try replaced some): K, per study
const runKept = {};
const keptSel = () => inTrial() && runKept[app.runSel] || null;
const trialArg = () => inTrial() ? (keptSel() ? `kept:${keptSel()}` : true) : false;  // (what the server's trial is)
const trialQ = () => inTrial() ? (keptSel() ? `?trial=kept:${keptSel()}` : '?trial=1') : '';
const fmtWhen = t => t ? new Date(t * 1000).toLocaleString(undefined, {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'}) : '';
const keptLabel = x => `kept ${x.k} · ${fmtWhen(x.at)} · ${x.runs} run${x.runs !== 1 ? 's' : ''}`;
function keptHtml(d) {  // (Trials: the trial now, or one of its kept trials)
  const ks = d.kept_trials || [];
  if (!d.trial || !ks.length) return '';
  return `<select id="run-kept" style="width:auto" title="The trial runs now, or a kept trial: the trial runs as they were before a Try replaced some of them (kept each time, with the study.toml and job script of then; Delete trial data… removes them)"><option value="">the trial now</option>${ks.map(x => `<option value="${x.k}" ${x.k === d.kept ? 'selected' : ''}>${esc(keptLabel(x))}</option>`).join('')}</select>`;
}
const runGroupsText = d => {  // (the study's run groups, and whether other builds run alone)
  const all = Object.entries(d.targets_of || {}).flatMap(([c, o]) => Object.keys(o).map(v => `${c}:${v}`)), n = d.run_groups.flat().length;
  return (d.run_groups.length > 1 ? 'run groups: ' : 'run group: ') + d.run_groups.map(g => g.map(esc).join(' + ')).join('; ') + (n < all.length ? ', the others a run of each' : '');
};
const TRIAL_OK = {ok: 'done', outdated: 'stale', failed: 'failed', 'no values': 'failed', 'under way': 'running', none: 'new'};  // (badge colours)
const runIn = r => (!runPoints.size || runPoints.has(r.slug)) && (!app.runOn || r.target === app.runOn);  // (a run the actions are for)
const bOn = b => !app.runOn || b.target === app.runOn;  // (a build shown in the tab Builds, and that Build may act on)
const runBusy = new Set();  // (the actions under way: build, missing (Run), failed, cancel, poll)
const UNDER_WAY = ['waiting', 'submitting', 'pending', 'running'];
const RUN_FAILED = ['failed', 'timeout', 'oom', 'node_fail', 'cancelled', 'preempted', 'lost'];
const RUN_ENDED = ['completed', ...RUN_FAILED];  // (ended: the values it has are data, a run that failed too)
const JOB_WIDE = ['elapsed_s', 'node_hours'];  // (a run's own: of completed runs only)
function instancesHtml(list) {
  if (!list || !list.length) return '';
  return `<details class="meta"><summary>${list.length} build${list.length > 1 ? 's' : ''} of studies</summary><div class="instlist">${list.map(i =>
    `<div>${badge(i.state)}<span class="mono">${i.recipe ? '+' + esc(i.recipe) : ''}${i.commit ? ' @ ' + esc(i.commit) : ''}</span>
      <span>build ${i.build}${i.finished ? ' · ' + ago(i.finished) : ''}</span>${i.studies.length ? `<span>studies: ${i.studies.map(n => `<a href="#/runs/${esc(n)}">${esc(n)}</a>`).join(', ')}</span>` : ''}
      <span>last used ${ago(i.last_used)}</span></div>`).join('')}</div></details>`;
}
function trialStatesHtml(d) {  // (each machine: how its trial runs went, as the study is now)
  const ts = Object.entries(d.trials || {});
  if (!ts.length) return '';
  if (!d.trial_runs) return `<span class="meta">${d.trial ? 'No trial runs yet: <b>Try…</b> chooses the points, machines and repeats.' : 'no trial runs (Trials → Try…)'}</span>`;
  return `<span class="tstates"><span class="meta">trials:</span>${ts.map(([t, x]) => `<span title="${esc(t)}: ${esc(x.text)}">${esc(t)} <span class="badge s-${TRIAL_OK[x.state] || 'cancelled'}">${esc(x.state === 'ok' ? '✓ ok' : x.state)}</span></span>`).join('')}</span>`;
}
// a study with all the data it asks for (the server's study_done): marked so in the list and its header
const DONE_CHIP = '<span class="badge donechip" title="All the data the study asks for: each point of each machine has its repeats (but the warm-up ones) of completed runs that are not outdated">✓ done</span>';
function countChips(counts, title) {
  const order = ['running', 'pending', 'submitting', 'waiting', 'completed', ...RUN_FAILED, 'problem', 'new'];
  return `<span class="chips counts"${title ? ` title="${esc(title)}"` : ''}>${Object.entries(counts || {}).sort((a, b) => order.indexOf(a[0]) - order.indexOf(b[0]))
    .map(([k, n]) => `<span class="badge ${cls(k)}">${n} ${esc(k)}</span>`).join('')}</span>`;
}
const fmtH = h => h == null ? '' : h < 10 ? h.toFixed(2) : h.toFixed(1);
const fmtSecs = s => s == null ? '' : s < 90 ? `${Math.round(s)}s` : s < 5400 ? `${Math.floor(s / 60)}m ${Math.round(s % 60)}s` : `${Math.floor(s / 3600)}h ${Math.round(s / 60 % 60)}m`;
const valText = v => Array.isArray(v) ? v.join('x') : String(v);
let runLater = null;
async function loadRun(now) {
  if (view !== 'run') return;
  if (!now && Date.now() - runAt < 5000) {  // (the plan is worked out each time: not every 2.5 s; a change meanwhile: then)
    clearTimeout(runLater); runLater = setTimeout(refreshSoon, 5000 - (Date.now() - runAt));
    return;
  }
  clearTimeout(runLater);
  runAt = Date.now();
  try {
    const st = await api('/api/studies');
    runList = st.studies; runMeta = st;
    if (app.runSel) {
      try { app.runData = await api('/api/study/' + encodeURIComponent(app.runSel) + trialQ()); }
      catch (e) { if (!keptSel()) throw e; delete runKept[app.runSel]; app.runData = await api('/api/study/' + encodeURIComponent(app.runSel) + trialQ()); }  // (a kept trial deleted meanwhile: the trial now)
      if (runTrialMap[app.runSel] === undefined && !app.runData.error && app.runData.trial_runs && !app.runData.runs.some(r => r.run) && !(app.runData.gone || []).length) {
        setTrial(true); app.runData = await api('/api/study/' + encodeURIComponent(app.runSel) + trialQ());
      }
    }
    if (app.runSel && (app.runTab === 'settings' || (app.runData && app.runData.error)) && app.runFormFor !== app.runSel) await loadStudyForm();
    if (app.runSel && app.runTab === 'verify') await loadVerify(false);  // (built since, the job script changed: outdated)
    $('#run-banner').innerHTML = '';
  } catch (e) {
    $('#run-banner').innerHTML = `<div class="banner err">${esc(e.message)}</div>`;
  }
  if (app.runPick && app.runTab === 'runs') await loadRunLog();
  if (app.runPick && app.runTab === 'runs' && app.runBr && app.runBr.run === app.runPick) await brRefresh();
  // a refresh redraws the study only when something changed (or runs are running: their times), and never the
  // form of a new study or while one is in a text field, a list or the editor
  const ae = document.activeElement, key = JSON.stringify([runList, app.runData, app.runLog, app.runVerify]);
  const typing = ae && $('#run-view').contains(ae) && (ae.tagName === 'TEXTAREA' || ae.tagName === 'SELECT' || (ae.tagName === 'INPUT' && ae.type !== 'checkbox'));
  const running = app.runData && app.runData.runs && [...app.runData.runs, ...(app.runData.gone || [])].some(r => r.run && r.run.state === 'running');
  renderRunList();
  const form = app.runNew || (app.runSel && (app.runTab === 'settings' || app.runTab === 'process' || app.runTab === 'plot' || (app.runData && app.runData.error)));  // (the form, Post-process, Plot: only when asked)
  if (!now && (form || typing || (key === runShown && !running))) return;
  runShown = key;
  renderRunInnerKeep();
}
async function loadStudyForm() {
  app.runFormFor = app.runSel; app.runForm = null; app.runFormInfo = {}; app.runFormDirty = false; app.runFormErr = null; app.runRestore = null; app.runRestoreOf = null;
  app.runPrev = null; app.runPrevPick = null; app.runTest = null;
  app.runProf = {}; app.jobOpen = {}; app.runSrc = {busy: false, out: null, sent: null}; app.runProgs = {busy: false, out: null}; app.runPatch = {busy: false, files: null, key: null, err: null, find: '', open: null, browse: false, dirs: new Set(), tree: null}; clearTimeout(app.runBuilds.timer); app.runBuilds = {busy: false, out: null, sent: null, timer: null};
  const tomlOn = !!(runToml && runToml.on && runToml.name === app.runSel);
  runToml = null;
  try {
    const r = await api(`/api/study/${encodeURIComponent(app.runSel)}/form`); app.runForm = r.form; app.runFormInfo = r; app.runFormOrig = JSON.parse(JSON.stringify(r.form));
    runToml = {name: app.runSel, on: tomlOn || !!r.toml_error, text: r.raw || '', orig: r.raw || ''};
    if (app.runHistOpen === app.runSel) { app.runHistOpen = null; runToml.hist = true; runToml.on = false; vhistLoad('studies', app.runSel); }
  }
  catch (e) { app.runFormInfo = {loadError: e.message}; }
}
// The study's study.toml as text (Settings → TOML, as a code's or a machine's): comments stay; saved as typed, checked
// as a whole first. runToml: {name, on (shown instead of the form), text (as typed), orig (as in the file)}
export let runToml = null;
const studyTomlSeg = mode => `<span class="segs" style="margin:0 0 0 10px"><a class="${mode === 'form' ? 'on' : ''}" data-stoml="form" title="${app.runFormInfo.toml_error ? 'The file does not read as TOML: put it right in the TOML first' : 'The study as a form, step by step'}">Form</a><a class="${mode === 'toml' ? 'on' : ''}" data-stoml="toml" title="study.toml as text: its comments stay">TOML</a><a class="${mode === 'history' ? 'on' : ''}" data-stoml="history" title="Its versions: each save one, what it changed, restoring one">History</a></span>`;
const restoreBanner = () => !app.runRestore ? '' : app.runRestoreOf ? `<div class="banner info" style="margin-top:8px">Version ${app.runRestore} of the removed study ${esc(app.runRestoreOf.split('~')[0])}, not saved: creating it makes it again, a new study (its history goes on; its id the next one).</div>`
  : `<div class="banner info" style="margin-top:8px">Version ${app.runRestore} of the study, not saved: <b>Save</b> makes it the current one (checked as a whole first); <b>Revert</b> goes back to how it is now.</div>`;
function studyHistHtml() {
  return `<div class="editor" id="study-hist" style="margin-top:8px">
    <div class="row"><h3>${ico('study')}Settings</h3>${studyTomlSeg('history')}
      <span style="margin-left:auto" class="row"><button data-sdelete title="Remove the study, its results and collected outputs">Delete</button></span></div>
    <p class="help">Each save of the study is a version: its study.toml, job script and the files it names (from the form, the TOML, Post-process, Plot, a restore); a change made outside shipyard is kept as one when shipyard next looks. <b>Restore</b> loads a version into the form (or the TOML, if only study.toml differs: its comments stay), not saved: <b>Save</b> makes it the current one.</p>
    <div class="vhist">${vhistHtml('studies', app.runSel)}</div></div>`;
}
function studyTomlHtml() {
  const T = runToml, dirty = T.text !== T.orig, err = app.runFormInfo.toml_error;
  return `<div class="editor" id="study-toml" style="margin-top:8px">
    <div class="row"><h3>${ico('study')}Settings</h3>${studyTomlSeg('toml')}<span class="meta" data-stomlstate>${dirty ? 'changed' : ''}</span>
      <span style="margin-left:auto" class="row"><button data-sdelete title="Remove the study, its results and collected outputs">Delete</button>
        <button data-stomlrevert ${dirty ? '' : 'disabled'}>Revert</button><button class="primary" data-stomlsave ${dirty ? '' : 'disabled'}>Save</button></span></div>
    ${restoreBanner()}
    ${app.runFormErr ? `<div class="banner err" style="margin-top:8px">${errHtml(app.runFormErr)}</div>` : ''}
    ${err ? `<div class="banner err" style="margin-top:8px">${esc(err)}<br>It does not read as TOML, so the form cannot show it: put it right here.</div>` : ''}
    <p class="help">The study's <code>${esc(app.runFormInfo.path || 'study.toml')}</code> as it is in the file: its comments stay (the form's Save writes it anew, without them). <b>Save</b> checks it as a whole first, as the form's (nothing is written if it is wrong), then takes the values anew from the runs' files. Its id <code>${esc(app.runSel)}</code> stays (the name shown: <code>title = "…"</code>); the job script and the files it names are files of their own, next to it.</p>
    <textarea class="raw" id="study-raw" data-lang="toml" spellcheck="false">${esc(T.text)}</textarea></div>`;
}
function studyTomlMark() {  // (typed: changed or not, without drawing it anew)
  const dirty = runToml.text !== runToml.orig;
  app.runFormDirty = dirty;
  const st = $('[data-stomlstate]'); if (st) st.textContent = dirty ? 'changed' : '';
  for (const b of document.querySelectorAll('[data-stomlsave], [data-stomlrevert]')) b.disabled = !dirty;
}
$('#run-view').addEventListener('input', ev => { if (ev.target.id === 'study-raw' && runToml) { runToml.text = ev.target.value; studyTomlMark(); } });
$('#run-view').addEventListener('click', async ev => {
  const t = ev.target, sw = t.closest('[data-stoml]');
  if (sw && runToml) {
    const mode = sw.dataset.stoml, cur = runToml.hist ? 'history' : runToml.on ? 'toml' : 'form';
    if (mode === cur) return;
    if (mode === 'form' && app.runFormInfo.toml_error) return toast('The file does not read as TOML: put it right first (Save), then the form shows it', 6000);
    if (formDirty() && !confirm(cur === 'form' ? (mode === 'toml' ? 'The form has changes not saved: the TOML is the file as saved. Discard them?' : 'The form has changes not saved. Discard them?') : 'The TOML has changes not saved. Discard them?')) return;
    runToml.on = mode === 'toml'; app.runFormDirty = false; app.runFormErr = null;
    await loadStudyForm();  // (as in the file now: the form, its TOML)
    runToml.hist = mode === 'history';
    if (runToml.hist) vhistLoad('studies', app.runSel);
    return renderRunInnerKeep();
  }
  if (t.closest('[data-stomlrevert]') && runToml) { runToml.text = runToml.orig; app.runFormErr = null; app.runFormDirty = false; app.runRestore = null; return renderRunInnerKeep(); }
  const sv = t.closest('[data-stomlsave]');
  if (sv && runToml) {
    sv.disabled = true; sv.classList.add('busy');
    try {
      await api(`/api/study/${encodeURIComponent(app.runSel)}/toml`, {raw: runToml.text, restore: app.runRestore});
      app.runFormDirty = false; app.runFormErr = null; toast('Saved');
      await loadStudyForm();
      return loadRun(true);
    } catch (e) { app.runFormErr = e.message; renderRunInnerKeep(); const ed = $('#study-toml'); if (ed) ed.scrollIntoView({block: 'start'}); }
  }
});
// --- History: the versions of a machine, code or study (a save each), what each changed, restoring one ----------------
// vhist: {kind, name, data ({versions}), sel (a version's n), against (prev: what it changed; now: it against now), diff, err}
let vhist = null;
// from the dialog to its History tab (the version shown there too)
function vhistGoto() {
  const h = vhist, dl = $('#vhist-dlg');
  if (dl) dl.close();
  if (h.kind === 'studies') {
    app.runTab = 'settings';
    if (app.runSel === h.name && runToml && runToml.name === h.name) { runToml.hist = true; runToml.on = false; vhistLoad('studies', h.name); renderRun(); }
    else {
      app.runHistOpen = h.name;
      if (app.runSel === h.name) { app.runFormFor = undefined; renderRun(); loadRun(true); }  // (its form not loaded yet: then, at its History)
      else location.hash = '#/runs/' + h.name;
    }
  } else {
    if (!leaveCfg()) return;
    app.cfgTab = 'history'; app.cfgShown = null;
    if (location.hash === `#/config/${h.kind}/${h.name}`) renderCfgEditor(); else cfgHash(h.kind, h.name);
  }
}
async function vhistLoad(kind, name, box) {
  const was = vhist && vhist.kind === kind && vhist.name === name ? vhist : null;
  const h = vhist = {kind, name, box: box || (kind === 'studies' ? '#run-view .vhist' : '#cfg-editor .vhist'), data: was ? was.data : null,
    sel: was ? was.sel : null, against: was ? was.against : 'prev', diff: was ? was.diff : null, err: null};
  vhistRender();
  try { h.data = await api(`/api/history/${kind}/${encodeURIComponent(name)}`); }
  catch (e) { h.err = e.message; }
  if (vhist !== h) return;
  const vs = h.data ? h.data.versions : [];
  if (!vs.some(v => v.n === h.sel)) h.sel = vs.length ? vs[h.data.deleted && vs.length > 1 ? 1 : 0].n : null;  // (a removed one: the version before)
  vhistRender();
  if (h.sel) vhistDiff();
}
async function vhistDiff() {
  const h = vhist, want = `${h.sel}/${h.against}`;
  h.want = want;
  if (!h.diff || h.diff.key !== want) { h.diff = null; vhistRender(); }
  let d;
  try { d = await api(`/api/history/${h.kind}/${encodeURIComponent(h.name)}/${h.sel}/diff?against=${h.against}`); } catch (e) { d = {error: e.message}; }
  if (vhist !== h || h.want !== want) return;
  h.diff = {...d, key: want};
  vhistRender();
}
function vhistRender() {  // (in the view it is of: the configuration's editor stays in the page, hidden, as the study's)
  const h = vhist, box = h && $(h.box);
  if (box) box.innerHTML = vhistHtml(h.kind, h.name);
  const help = h && h.data && $('#vhist-dlg [data-hhelp]'), what = h && (h.kind === 'studies' ? 'study' : h.kind.slice(0, -1));
  if (help) help.innerHTML = h.data.deleted ? `Its versions until it was removed. <b>Restore…</b> loads one into a new ${what}, not saved: creating it makes it again (its history goes on).`
    : `Its versions, each save one. <b>Open in History</b> goes to the ${what}'s History, where one can be restored.`;
}
function vhistHtml(kind, name) {
  const h = vhist;
  if (!h || h.kind !== kind || h.name !== name) return '<p class="meta pulse">loading…</p>';
  if (h.err) return `<div class="err-inline">${esc(h.err)}</div>`;
  if (!h.data) return '<p class="meta pulse">loading…</p>';
  const vs = h.data.versions, newest = vs.length ? vs[0].n : 0, gone = h.data.deleted;
  const sum = v => v.origin === 'deleted' ? 'removed' : !v.changes.length ? '' : esc(v.changes.slice(0, 3).join(' · ')) + (v.changes.length > 3 ? ` <span class="meta">+${v.changes.length - 3} more</span>` : '');
  const list = `<div class="vhbox"><table class="vhlist">${vs.map(v => `<tr data-hv="${v.n}" class="${v.n === h.sel ? 'on' : ''}" title="${esc(v.changes.join('\n'))}">
    <td class="mono">v${v.n}</td><td class="meta" style="white-space:nowrap">${esc(fmtWhen(v.at))}</td>
    <td style="white-space:nowrap">${esc(v.how)}${v.n === newest && !gone ? ' <span class="meta">(now)</span>' : ''}${v.note ? ` <span class="meta">· ${esc(v.note)}</span>` : ''}</td><td class="vhsum">${sum(v)}</td></tr>`).join('')}</table></div>`;
  const v = vs.find(x => x.n === h.sel);
  if (!v) return list;
  const label = f => f === 'TOML' ? `${v.as_name || h.data.shown}.toml` : f;
  const d = h.diff;
  let body = '<p class="meta pulse">loading…</p>';
  if (d && d.error) body = `<div class="err-inline">${esc(d.error)}</div>`;
  else if (d) {
    const ch = d.files.filter(f => f.status !== 'same'), same = d.files.filter(f => f.status === 'same');
    body = (ch.length ? ch.map(f => `<div class="vhfile"><code>${esc(label(f.name))}</code> <span class="meta">${f.status}${f.status === 'added' && d.a === 'nothing' ? '' : ''}</span>
        ${udiffBox(f.diff)}</div>`).join('')
      : `<p class="meta">${h.against === 'now' ? 'The same as now.' : 'Nothing changed in its files.'}</p>`)
      + (same.length ? `<p class="meta">unchanged: ${same.map(f => esc(label(f.name))).join(', ')}</p>` : '');
  }
  const first = d && d.a === 'nothing';
  return list + `<div><div class="row" style="flex-wrap:wrap;gap:8px"><b>Version ${v.n}</b><span class="meta">${esc(v.how)}, ${esc(fmtWhen(v.at))} (${ago(v.at)})${v.note ? ' · ' + esc(v.note) : ''}</span>
      ${gone ? '' : `<span class="segs" style="margin:0"><a class="${h.against === 'prev' ? 'on' : ''}" data-hagainst="prev" title="Against the version before it">${first && h.against === 'prev' ? 'Its files' : 'What it changed'}</a><a class="${h.against === 'now' ? 'on' : ''}" data-hagainst="now" title="What changed since: it against how it is now">Against now</a></span>`}
      <span style="margin-left:auto">${h.box.startsWith('#vhist-dlg') && !gone ? `<button data-hgoto title="The ${h.kind === 'studies' ? 'study' : h.kind.slice(0, -1)}'s History, this version shown">Open in History →</button>` : `<button data-hrestore="${v.n}" ${(v.n === newest && !gone) || v.origin === 'deleted' ? `disabled title="${v.origin === 'deleted' ? 'The removal: restore the one before it' : 'This is how it is now'}"` : `title="${gone ? `Load it into a new ${h.kind.slice(0, -1)}'s editor, not saved: creating it makes it again` : 'Load it into the editor, not saved: Save makes it the current one'}"`}>Restore…</button>`}</span></div>
    ${body}</div>`;
}
async function vhistRestore(n) {
  const h = vhist;
  const r = await api(`/api/history/${h.kind}/${encodeURIComponent(h.name)}/${n}/restore`);
  if (h.data.deleted) {  // (a removed one: made again, a new one)
    const dl = $('#vhist-dlg');
    if (h.kind === 'studies') {
      if (formDirty() && !confirm('Discard the changes you have not saved?')) return;
      if (dl) dl.close();
      startNewStudy(); app.runForm = Object.assign(STUDY_DEFAULTS(), r.form); app.runFormDirty = true; app.runRestore = n; app.runRestoreOf = h.name;
      app.runSel = null; app.runData = null; history.replaceState(null, '', '#/runs'); app.lastHash = location.hash;
      renderRun();
    } else {
      if (!leaveCfg()) return;
      if (dl) dl.close();
      app.cfgRestore = {key: `${h.kind}/`, n, raw: r.raw, of: h.name, shown: h.data.shown}; app.cfgTab = 'toml'; app.cfgShown = null; app.cfgDirty = false;
      if (location.hash === `#/config/${h.kind}/_new`) renderCfgEditor(); else cfgHash(h.kind);
    }
    return;
  }
  if (h.kind === 'studies') {
    if (app.runSel !== h.name || !runToml) return;
    app.runRestore = n; runToml.hist = false; app.runFormErr = null;
    if (r.toml_only) { runToml.on = true; runToml.text = r.raw; app.runFormDirty = runToml.text !== runToml.orig; }
    else { runToml.on = false; app.runForm = r.form; app.runFormDirty = true; }
    renderRunInnerKeep();
    if (!r.toml_only) schedulePreview(50);
    toast(`Version ${n} loaded${r.toml_only ? ' into the TOML (only study.toml differs: its comments stay)' : ' into the form'}: not saved yet`, 5000);
  } else {
    app.cfgRestore = {key: `${h.kind}/${h.name}`, n, raw: r.raw};
    app.cfgTab = 'toml'; app.cfgShown = null; renderCfgEditor();
  }
}
// the removed machines, codes (the configuration's list) and studies (the studies' list): their histories, to restore one
const deletedHtml = xs => !(xs || []).length ? '' : `<div class="sep"></div><details class="cfgdel"><summary class="meta" style="padding:0 8px;cursor:pointer">Deleted (${xs.length})</summary>${xs.map(x => {
  const what = {machines: 'machine', codes: 'code', studies: 'study'}[x.kind];
  return `<a class="item" data-hdel="${x.kind}" data-hkey="${esc(x.key)}" data-hlabel="${esc(`Removed ${what} ${x.title || x.name}`)}" title="Its versions until it was removed; restore one">${ico(what)}${esc(x.title || x.name)}${x.title && x.title !== x.name ? ` <span class="meta mono">${esc(x.name)}</span>` : ''}
    <span class="meta">${what}, removed ${ago(x.at)}${x.note ? ' ' + esc(x.note) : ''}</span></a>`;
}).join('')}</details>`;
// A unified diff (its lines, without the file lines), each line with the file's line number: of the new file, a
// removed line of the old one's (shown with Line numbers)
function udiffBox(ls, opts = true) {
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
// Why a run is outdated, and of each reason what changed (/api/run/ID/outdated): its job script and files, run
// environment, sbatch options (as it ran, against as it would run now), its builds (built anew: their environments;
// another commit, other changes to the build), the study's pin, a point the study no longer has
async function openOutdated(id) {
  const old = $('#old-dlg'); if (old) old.remove();
  const dl = document.createElement('dialog');
  dl.id = 'old-dlg'; dl.className = 'ask wide';
  dl.innerHTML = `<div class="row"><h4 style="margin:0">Run ${id}: why it is outdated</h4><span style="margin-left:auto"><button data-oldclose title="Close">✕</button></span></div><div class="oldbody"><p class="meta pulse">loading…</p></div>`;
  document.body.appendChild(dl);
  dl.addEventListener('close', () => dl.remove());
  dl.showModal();
  let d;
  try { d = await api(`/api/run/${id}/outdated`); } catch (e) { dl.querySelector('.oldbody').innerHTML = `<div class="err-inline">${esc(e.message)}</div>`; return; }
  const body = dl.querySelector('.oldbody');
  if (body) body.innerHTML = outdatedHtml(d);
}
const commitHtml = c => !c ? '<span class="meta">none (follows the variant)</span>' : `<code>${esc(c.sha.slice(0, 12))}</code>${c.subject ? ` ${esc(c.subject)}` : ''}${c.date ? ` <span class="meta">${esc(c.date)}</span>` : ''}`;
const betweenHtml = b => !b || !b.commits.length ? '' : `<details class="oldbetween"><summary class="meta">${b.commits.length + b.more} commit${b.commits.length + b.more > 1 ? 's' : ''} ${b.back ? 'back (now an older one)' : 'between them'}</summary>
  <div class="mono" style="font-size:12px">${b.commits.map(c => `<div><code>${esc(c.sha)}</code> ${esc(c.subject)} <span class="meta">${esc(c.date)}</span></div>`).join('')}${b.more ? `<div class="meta">… and ${b.more} more</div>` : ''}</div></details>`;
const buildHtml = b => `build <b>${b.id}</b> <span class="meta">${b.finished ? `finished ${ago(b.finished)}` : ''}${b.sha ? ` · <code>${esc(b.sha.slice(0, 12))}</code>` : ''}${b.subject ? ' ' + esc(b.subject) : ''}</span>`;
function outdatedHtml(d) {
  const r = d.run;
  const head = `<p class="meta">${esc(r.target)} · <code>${esc(r.slug || '')}</code> · repeat ${r.rep}${r.submitted ? ` · submitted ${ago(r.submitted)}` : ''}${r.settings ? ` · ${versionRef(r.settings, 'study')}` : ''}</p>`;
  if (!d.items.length) return head + '<p>Not outdated (any more): it is as it would run now.</p>';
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
      h = e.builds.map(b => `<div class="vhfile">${esc(b.then.code)}: ${buildHtml(b.then)} → ${b.now ? buildHtml(b.now) : '<span class="meta">none of it now</span>'}
        ${b.diff ? `<p class="meta">The environment of each (modules, compilers, MPI, …), as the build found it: − then, + now</p>${box(b.diff)}` : b.now ? '<p class="meta">Not known how their environments differ: one of them has no fingerprint.</p>' : ''}</div>`).join('');
    } else if (e.kind === 'pin') {
      h = `<div class="vhfile">${esc(e.code)}: ${commitHtml(e.then)} → ${commitHtml(e.now)}${betweenHtml(e.between)}</div>`;
    } else if (e.kind === 'instance') {
      h = e.builds.map(b => `<div class="vhfile"><b>${esc(b.code)}</b> <code>${esc(b.then || '')}</code> → <code>${esc(b.now)}</code>
        ${b.variant ? `<div>variant <code>${esc(b.variant[0] || '')}</code> → <code>${esc(b.variant[1])}</code></div>` : ''}
        ${b.commit ? `<div>commit ${commitHtml(b.commit[0])} → ${commitHtml(b.commit[1])}${betweenHtml(b.between)}</div>` : ''}
        ${b.recipe ? `<div class="meta" style="margin-top:4px">The study's changes to the build (patches, CMake and make settings, …): − then, + now</div>${box(b.recipe, 'The same.')}` : ''}</div>`).join('');
    } else if (e.kind === 'unknown') {
      h = '<p class="meta">Its fingerprint (of its job script, run environment and sbatch options) was not recorded when it was submitted: whether it would run the same now is not known. Run it again to have one that is.</p>';
    } else if (e.kind === 'gone') {
      h = '<p class="meta">Its point, machine or run group is not one of the study\'s now: it stays as it ran (Delete runs… removes it).</p>';
    }
    return `<div class="olditem"><div class="oldwhy">${esc(e.why)}</div>${h}</div>`;
  };
  return head + d.items.map(item).join('');
}
async function openStale(code, machine, variant) {  // (why a build is stale: each reason, what changed)
  const old = $('#old-dlg'); if (old) old.remove();
  const dl = document.createElement('dialog'), name = `${code}@${machine}${variant !== 'default' ? ':' + variant : ''}`;
  dl.id = 'old-dlg'; dl.className = 'ask wide';
  dl.innerHTML = `<div class="row"><h4 style="margin:0">${esc(name)}: why it is stale</h4><span style="margin-left:auto"><button data-oldclose title="Close">✕</button></span></div><div class="oldbody"><p class="meta pulse">loading…</p></div>`;
  document.body.appendChild(dl);
  dl.addEventListener('close', () => dl.remove());
  dl.showModal();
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
  const bref = x => x ? `build <b>${x.id}</b>${x.finished ? ` <span class="meta">finished ${ago(x.finished)}</span>` : ''}` : '<span class="meta">none</span>';
  const item = e => {
    let h = '';
    if (e.kind === 'code') {
      h = `<div class="vhfile">${commitHtml(e.then)} → ${commitHtml(e.now)}${e.dirty ? ' <span class="meta">(with the clone\'s uncommitted changes)</span>' : ''}${betweenHtml(e.between)}</div><p class="meta">The code's local clone is at another commit than the one built.</p>`;
    } else if (e.kind === 'scripts') {
      h = `<p class="meta">What the build runs, as build ${e.build || '…'} had it (−) against as it would be now (+): the configuration of machine, environment and code (Configuration).</p>`
        + (e.files.map(f => `<div class="vhfile"><code>${esc(f.name)}</code> <span class="meta">${f.status === 'not kept' ? 'not kept with that build' : f.status === 'new now' ? 'new now' : f.status === 'removed' ? 'not there now' : ''}</span>${f.diff.length ? box(f.diff) : ''}</div>`).join('')
          || '<p class="meta">Its scripts are the same (as kept): what changed is in its prepare step.</p>');
    } else if (e.kind === 'env') {
      h = `<p class="meta">The environment on the machine (modules, compilers, MPI, …), as the build found it (−) against the last check${e.at ? ` (${ago(e.at)})` : ''} (+):</p>${box(e.diff)}`;
    } else if (e.kind === 'dep') {
      h = `<div class="vhfile">${esc(e.code)}${e.variant !== 'default' ? ':' + esc(e.variant) : ''}: built against ${bref(e.then)} → now ${bref(e.now)}</div>`
        + ((e.reasons || []).length ? `<div class="meta">${esc(e.code)} is stale itself: ${buildBadge('stale', e.code, e.machine, e.variant, e.reasons)} ${esc(e.reasons.join(', '))}</div>` : '');
    } else if (/^renamed/.test(e.why)) {
      h = '<p class="meta">Built under its old name: its directories on the machine have that name. Update builds it under the new one.</p>';
    } else if (e.why === 'not installed') {
      h = '<p class="meta">Built since it was last installed: the install step has not run for this build.</p>';
    }
    return `<div class="olditem"><div class="oldwhy">${esc(e.why)}</div>${h}</div>`;
  };
  return head + d.items.map(item).join('');
}
function openDeletedHist(kind, key, label, sel, against) {  // (a removed one's history; or a version a build or run was made from: sel, against now)
  const old = $('#vhist-dlg'); if (old) old.remove();
  const dl = document.createElement('dialog');
  dl.id = 'vhist-dlg'; dl.className = 'ask wide';
  dl.innerHTML = `<div class="row"><h4 style="margin:0">${esc(label)}</h4><span style="margin-left:auto"><button data-hclose title="Close">✕</button></span></div>
    <p class="help" data-hhelp></p><div class="vhist"></div>`;
  document.body.appendChild(dl);
  dl.addEventListener('close', () => dl.remove());
  dl.showModal();
  if (sel) vhist = {kind, name: key, sel: +sel, against: against || 'prev', data: null, diff: null};  // (vhistLoad keeps them)
  vhistLoad(kind, key, '#vhist-dlg .vhist');
}
// a version a build or run was made from: vN (now vM), a link to it in its history
const versionRef = (v, what) => !v ? '' : `<a data-hopen="${v.kind}" data-hkey="${esc(v.key)}" data-hn="${v.n}" data-hlabel="${esc(`${{machines: 'Machine', codes: 'Code', studies: 'Study'}[v.kind]} ${v.shown}: version ${v.n}`)}" title="${v.deleted ? 'Removed since' : v.n === v.now ? 'As it is now' : `Changed since: now version ${v.now}`}: its history, this version against now">${esc(what || v.shown)} v${v.n}</a>${v.deleted ? ' <span class="meta">(removed)</span>' : v.n !== v.now ? ` <span class="meta">(now v${v.now})</span>` : ''}`;
document.addEventListener('click', ev => {
  const t = ev.target, hd = t.closest('[data-hdel]');
  if (hd) { ev.preventDefault(); return openDeletedHist(hd.dataset.hdel, hd.dataset.hkey, hd.dataset.hlabel); }
  const ho = t.closest('[data-hopen]');
  if (ho) { ev.preventDefault(); return openDeletedHist(ho.dataset.hopen, ho.dataset.hkey, ho.dataset.hlabel, ho.dataset.hn, 'now'); }
  const hg = t.closest('#vhist-dlg [data-hgoto]');
  if (hg && vhist) return vhistGoto();
  if (t.closest('#vhist-dlg [data-hclose]')) return $('#vhist-dlg').close();
  if (!vhist || !t.closest('.vhist')) return;
  const row = t.closest('[data-hv]');
  if (row) { vhist.sel = +row.dataset.hv; return vhistDiff(); }
  const ag = t.closest('[data-hagainst]');
  if (ag) { vhist.against = ag.dataset.hagainst; return vhistDiff(); }
  const rs = t.closest('[data-hrestore]');
  if (rs && !rs.disabled) { pulse(rs, true); vhistRestore(+rs.dataset.hrestore).catch(e => toast(e.message, 6000)).finally(() => pulse(rs, false)); }
});
// --- trial runs (Try) and the real runs: the dialogs ---------------------------------------------------------------
// Try: the points, the machines and the repeats, asked each time (nothing chosen beforehand): null, or {points, on,
// repeats, warmup}
function askTry(d) {
  return new Promise(res => {
    const dl = document.createElement('dialog');
    dl.className = 'ask wide';
    const pts = d.points || [], ts = d.all_targets || [], axes = Object.keys(d.axes || {}), J = v => JSON.stringify(v);
    const oneRun = d.one_run || [], was = d.trial_values || {}, CVG = (d.run_groups || []).length ? ['code', 'variant'] : [];
    const vary = Object.entries(d.axes || {}).filter(([, vs]) => (vs || []).length > 1);  // (the values to choose of)
    const tried = (d.runs || []).filter(r => r.run), failed = tried.filter(r => RUN_FAILED.includes(r.run.state));  // (the trial now's runs: as tried, failed)
    const resText = r => !r ? '' : [r.nodes ? `${r.nodes} node${r.nodes > 1 ? 's' : ''}` : '', r.ntasks ? `${r.ntasks} task${r.ntasks > 1 ? 's' : ''}` : ''].filter(Boolean).join(', ');
    const valsText = p => (axes.length ? axes : Object.keys(p.values)).filter(n => !oneRun.includes(n)).map(n => `${n}=${p.values[n] === undefined ? '' : valText(p.values[n])}`).join('  ');
    dl.innerHTML = `<form method="dialog"><h4>Try ${esc(d.title || d.name)}</h4>
      <p class="meta">Trial runs, to check that the study runs and its values come back: in directories of their own (<code>trial/</code>, here and on the machines), never in the study's results. They stay until <b>Delete trial data…</b>.</p>
      ${vary.length ? `<div class="row"><b>Values</b><span class="meta">tried: the points of those only; of values in one run, a run has only those ticked (<a href="#" data-tvall="1">all</a>)</span></div>
      <div class="tvals">${vary.map(([n, vs]) => `<div><b class="mono" title="${CVG.includes(n) ? 'run groups: a run has the builds ticked (the blocks of the others not written: # shipyard: for CODE)' : oneRun.includes(n) ? 'in one run: each run has its values (those ticked)' : 'a run each'}">${esc(n)}${CVG.includes(n) ? ' <span class="meta">(run groups)</span>' : oneRun.includes(n) ? ' <span class="meta">(in one run)</span>' : ''}</b><span class="meta">(<a href="#" data-tvn="${esc(n)}" data-on="1" title="tick every value of ${esc(n)}">all</a> · <a href="#" data-tvn="${esc(n)}" data-on="" title="untick every value of ${esc(n)} (then tick the ones to try)">none</a>)</span>${vs.map((v, i) =>
        `<label><input type="checkbox" data-tval="${esc(n)}" data-ti="${i}" ${!was[n] || was[n].some(x => J(x) === J(v)) ? 'checked' : ''}><span class="mono">${esc(valText(v))}</span></label>`).join('')}</div>`).join('')}</div>` : ''}
      <div class="row"><b>Points</b><span class="meta">(<a href="#" data-tall="1">all</a> · <a href="#" data-tall="">none</a>${tried.length ? ` · <a href="#" data-tlast="" title="the points and machines of the trial now, its repeats and warm-up">as tried</a>` : ''}${failed.length ? ` · <a href="#" data-tlast="1" title="the points and machines of its trial runs that failed (timed out, were cancelled or lost), the trial's repeats and warm-up">failed</a>` : ''})</span></div>
      <div class="picklist">${pts.map(p => `<label class="${p.problem ? 'off' : ''}" title="${esc(p.problem || p.slug)}"><input type="checkbox" data-tpt="${esc(p.slug)}" ${p.problem ? 'disabled' : ''}><span class="mono">${esc(valsText(p))}<span data-tnp></span></span><span class="meta">${esc(p.problem || resText(p.res))}</span></label>`).join('') || '<p class="meta">The study has no points.</p>'}<p class="meta" data-tnone hidden>No point has the values ticked.</p></div>
      <b>Machines</b>
      <div class="picklist">${ts.map(t => `<label><input type="checkbox" data-ton="${esc(t)}"><span>${esc(t)}</span><span class="meta">${esc(((d.trials || {})[t] || {}).text || '')}</span></label>`).join('')}</div>
      <div class="nums"><label>repeats <input type="number" min="1" step="1" data-trep placeholder="1, 2 …"></label><label>of them warm-up <input type="number" min="0" step="1" data-twarm placeholder="none"></label><span class="meta" data-tsum></span></div>
      <p class="meta" data-tanew hidden></p>
      <div class="row" style="justify-content:flex-end"><button value="no">Cancel</button><button value="ok" class="primary" data-tgo disabled>Try</button></div></form>`;
    const chosen = () => {  // ({name: [values ticked]} of the names not all ticked; null: all)
      const out = {};
      for (const [n, vs] of vary) {
        const on = [...dl.querySelectorAll(`[data-tval="${CSS.escape(n)}"]`)].filter(x => x.checked).map(x => vs[+x.dataset.ti]);
        if (on.length < vs.length) out[n] = on;
      }
      return Object.keys(out).length ? out : null;
    };
    const has = (sel, a) => Object.entries(sel || {}).every(([n, vs]) => !(n in a) || vs.some(v => J(v) === J(a[n])));
    const inPoint = (p, sel) => !has(sel, p.axes || {}) ? 0 : p.subs ? p.subs.filter(a => has(sel, a)).length : 1;  // (its points of the values ticked)
    const pick = () => {
      const P = [...dl.querySelectorAll('[data-tpt]:checked')].filter(x => !x.closest('label').hidden).map(x => x.dataset.tpt), T = [...dl.querySelectorAll('[data-ton]:checked')].map(x => x.dataset.ton);
      const rv = dl.querySelector('[data-trep]').value.trim(), wv = dl.querySelector('[data-twarm]').value.trim();
      const r = /^\d+$/.test(rv) ? +rv : 0, w = wv === '' ? 0 : /^\d+$/.test(wv) ? +wv : -1;
      return {points: P, on: T, repeats: r, warmup: w, values: chosen(), runs: exact};
    };
    const upd = () => {
      const sel = chosen(), empty = vary.find(([n]) => sel && sel[n] && !sel[n].length);
      let shown = 0;
      for (const p of pts) {
        const lab = dl.querySelector(`[data-tpt="${CSS.escape(p.slug)}"]`).closest('label'), k = empty ? 0 : inPoint(p, sel);
        lab.hidden = !k;
        shown += !!k;
        lab.querySelector('[data-tnp]').textContent = p.npoints ? `  (${k < p.npoints ? `${k} of ` : ''}${p.npoints} points: ${oneRun.join(', ')})` : '';
      }
      const none = dl.querySelector('[data-tnone]');
      if (none) none.hidden = !!shown || !pts.length;
      const x = pick(), n = x.points.length * x.on.length * x.repeats;
      const nh = x.points.reduce((a, p) => a + x.on.reduce((b, t) => b + ((d.per_run || {})[t + ' ' + p] || 0), 0), 0) * x.repeats;
      const why = empty ? `${empty[0]}: tick at least one value` : !x.points.length ? 'choose the points' : !x.on.length ? 'choose the machines' : x.repeats < 1 ? 'how many repeats?' : x.warmup < 0 || x.warmup >= x.repeats ? 'the warm-up: fewer than the repeats' : '';
      dl.querySelector('[data-tsum]').textContent = why || `${n} trial run${n > 1 ? 's' : ''}${nh && !sel ? `, about ${fmtH(nh)} node-hours (time limits)` : ''}`;
      dl.querySelector('[data-tgo]').disabled = !!why;
      const anew = d.trial_runs && J(sel) !== J(d.trial_values || null), a = dl.querySelector('[data-tanew]');
      a.hidden = !anew;
      a.innerHTML = anew ? `Other values than the trial now's (${d.trial_values ? esc(valuesText(d.trial_values)) : 'all'}): it is kept first (a kept trial, beside <i>Trials</i>) and this Try begins it anew, ${sel ? 'with only these values' : 'of all values'}.` : '';
    };
    let exact = null;  // (the failed runs, as the link ticked them: only those go in)
    dl.addEventListener('input', () => { exact = null; upd(); });
    dl.addEventListener('change', () => { exact = null; upd(); });
    dl.addEventListener('click', ev => {
      const v = ev.target.closest('[data-tvall]');
      if (v) { ev.preventDefault(); dl.querySelectorAll('[data-tval]').forEach(x => { x.checked = true; }); upd(); return; }
      const vn = ev.target.closest('[data-tvn]');  // (one value's: all or none of it)
      if (vn) { ev.preventDefault(); dl.querySelectorAll(`[data-tval="${CSS.escape(vn.dataset.tvn)}"]`).forEach(x => { x.checked = !!vn.dataset.on; }); upd(); return; }
      const tl = ev.target.closest('[data-tlast]');  // (as tried, or its failed runs': their points and machines, the trial's repeats)
      if (tl) {
        ev.preventDefault();
        const rs = tl.dataset.tlast ? failed : tried, P = new Set(rs.map(r => r.slug)), T = new Set(rs.map(r => r.target));
        dl.querySelectorAll('[data-tpt]:not(:disabled)').forEach(x => { x.checked = P.has(x.dataset.tpt); });
        dl.querySelectorAll('[data-ton]').forEach(x => { x.checked = T.has(x.dataset.ton); });
        const R = Math.max(d.trial_repeats || 1, ...rs.map(r => r.rep || 1));
        dl.querySelector('[data-trep]').value = R;
        dl.querySelector('[data-twarm]').value = d.trial_warmup && d.trial_warmup < R ? d.trial_warmup : '';
        upd();
        exact = tl.dataset.tlast ? failed.map(r => ({target: r.target, slug: r.slug, rep: r.rep || 1})) : null;  // (failed: those runs only, until a tick changes)
        if (exact) dl.querySelector('[data-tsum]').textContent = `${exact.length} trial run${exact.length > 1 ? 's' : ''}: the failed one${exact.length > 1 ? 's' : ''}, again`;
        return;
      }
      const a = ev.target.closest('[data-tall]'); if (!a) return; ev.preventDefault();
      dl.querySelectorAll('[data-tpt]:not(:disabled)').forEach(x => { if (!x.closest('label').hidden) x.checked = !!a.dataset.tall; }); upd();
    });
    dl.addEventListener('keydown', ev => { if (ev.key === 'Enter' && ev.target.tagName === 'INPUT') ev.preventDefault(); });  // (not a submit: the Cancel button)
    dl.addEventListener('close', () => { res(dl.returnValue === 'ok' ? pick() : null); dl.remove(); });
    document.body.append(dl);
    dl.showModal();
    upd();
  });
}
// Delete runs… (real runs): the runs kept that are not under way, with what each takes (here: its files copied back;
// there: its directory on the machine), looked up first; ticked by kind (outdated, failed, warm-up) or one by one;
// then asked. The ids to delete, or null
// the runs of the study as shown that ended (and are not being copied back): those Make real runs / Make trial runs moves
const movable = d => [...(d.runs || []), ...(d.gone || [])].filter(r => r.run && !UNDER_WAY.includes(r.run.state) && !copyingBack(r.run));
// Make real runs… (a trial's) / Make trial runs… (the real runs'): the runs that ended, to tick; then asked: their ids, or null
function askMoveRuns(d) {
  return new Promise(res => {
    const toReal = !!d.trial, runs = movable(d).sort((a, b) => a.target.localeCompare(b.target) || a.slug.localeCompare(b.slug) || a.rep - b.rep);
    const KINDS = [['completed', 'completed', r => r.run.state === 'completed'], ['current', 'completed and not outdated', r => r.run.state === 'completed' && !(r.outdated || []).length],
      ['failed', 'failed', r => RUN_FAILED.includes(r.run.state)], ['all', 'all', () => true]];
    const dl = document.createElement('dialog');
    dl.className = 'ask wide';
    dl.innerHTML = `<form method="dialog"><h4>${toReal ? `Make trial runs of ${esc(d.title || d.name)}${d.kept ? ` (kept trial ${esc(d.kept)})` : ''} real runs` : `Make real runs of ${esc(d.title || d.name)} trial runs`}</h4>
      <p class="meta">${toReal ? `Each ticked one becomes a real run: the next repeat of its point there, in the results (outdated ones: only with <i>outdated</i> ticked there), and <b>Run…</b> counts it. ${d.kept ? `Its files copied back move along; its directory on the machine is the trial's now and stays.` : `Its directory on the machine and its files copied back move along.`} It keeps its state, values, log and warm-up flag; it is a trial run no more.`
        : `Each ticked one becomes a trial run of the trial now: the first repeat of its point free there, out of the study's results. Its directory on the machine and its files copied back move along; it keeps its state, values, log and warm-up flag. A point then short of its runs: <b>Run…</b> runs it anew.`}</p>
      <div class="row" style="gap:10px;margin:4px 0">tick: ${KINDS.map(([k, l, f]) => `<a href="#" data-mkind="${k}">${l} (${runs.filter(f).length})</a>`).join(' · ')} · <a href="#" data-mkind="none">none</a></div>
      <div class="wrap" style="max-height:50vh;overflow:auto"><table class="runs"><tr><th></th><th>machine</th><th>point</th><th>rep</th><th>state</th></tr>
      ${runs.map(r => `<tr><td><input type="checkbox" data-mid="${r.run.id}" ${toReal && runIn(r) && r.run.state === 'completed' && !(r.outdated || []).length ? 'checked' : ''}></td><td>${esc(r.target)}</td><td class="mono">${esc(r.slug)}${r.npoints ? ` <span class="meta">(${r.npoints} points)</span>` : ''}${r.gone ? ` <span class="meta" title="${esc(r.gone)}">(no longer in the study)</span>` : ''}</td><td data-sort="${r.rep}">${r.rep}${r.warm ? warmBadge(r) : ''}</td>
        <td>${badge(r.run.state)}${(r.outdated || []).length ? ' ' + oldBadge(r.run.id, r.outdated) : ''}</td></tr>`).join('') || '<tr><td colspan="5" class="meta">none</td></tr>'}</table></div>
      <div class="row" style="justify-content:flex-end;margin-top:12px"><span class="meta" data-msum style="margin-right:auto"></span><button value="no">Cancel</button><button value="ok" class="primary" data-mgo disabled></button></div></form>`;
    const chosen = () => [...dl.querySelectorAll('[data-mid]:checked')].map(x => +x.dataset.mid);
    const upd = () => {
      const n = chosen().length, b = dl.querySelector('[data-mgo]');
      b.disabled = !n; b.textContent = `Make ${n || ''} ${toReal ? 'real' : 'trial'} run${n === 1 ? '' : 's'}`.replace(/\s+/g, ' ');
      dl.querySelector('[data-msum]').textContent = n ? '' : 'tick the runs';
    };
    dl.addEventListener('change', upd);
    dl.addEventListener('click', ev => {
      const k = ev.target.closest('[data-mkind]');
      if (!k) return;
      ev.preventDefault();
      const f = (KINDS.find(x => x[0] === k.dataset.mkind) || [, , () => false])[2];
      dl.querySelectorAll('[data-mid]').forEach(x => { x.checked = !!f(runs.find(r => r.run.id === +x.dataset.mid)); });
      upd();
    });
    dl.addEventListener('close', () => { res(dl.returnValue === 'ok' ? chosen() : null); dl.remove(); });
    document.body.append(dl);
    dl.showModal();
    upd();
  });
}
function askDeleteRuns(d) {
  return new Promise(res => {
    const dl = document.createElement('dialog');
    dl.className = 'ask wide';
    dl.innerHTML = `<form method="dialog"><h4>Delete runs of ${esc(d.title || d.name)}</h4><div data-dlist><p class="meta pulse">looking here and on the machines…</p></div>
      <div class="row" style="justify-content:flex-end;margin-top:12px"><span class="meta" data-dsum style="margin-right:auto"></span><button value="no">Cancel</button><button value="ok" class="primary" data-ddel disabled>Delete</button></div></form>`;
    let runs = [];
    const chosen = () => [...dl.querySelectorAll('[data-did]:checked')].map(x => +x.dataset.did);
    const upd = () => {
      const ids = new Set(chosen()), sel = runs.filter(r => ids.has(r.id)), b = dl.querySelector('[data-ddel]');
      b.disabled = !sel.length; b.textContent = `Delete ${sel.length || ''}`.trim();
      const kb = sel.reduce((a, r) => a + (r.kb || 0), 0), rk = sel.reduce((a, r) => a + (r.remote_kb || 0), 0);
      dl.querySelector('[data-dsum]').textContent = sel.length ? `${sel.length} run${sel.length > 1 ? 's' : ''}: ${kbText(kb) || '0'} here, ${kbText(rk) || '0'} on the machines` : 'tick the runs to delete';
    };
    const KINDS = [['outdated', 'outdated', r => r.outdated.length], ['failed', 'failed', r => RUN_FAILED.includes(r.state)], ['warm', 'warm-up', r => r.warm], ['all', 'all', () => true]];
    dl.addEventListener('change', upd);
    dl.addEventListener('click', ev => {
      const k = ev.target.closest('[data-dkind]');
      if (!k) return;
      ev.preventDefault();
      const f = (KINDS.find(x => x[0] === k.dataset.dkind) || [, , () => false])[2];
      dl.querySelectorAll('[data-did]').forEach(x => { x.checked = !!f(runs.find(r => r.id === +x.dataset.did)); });
      upd();
    });
    dl.addEventListener('close', () => { res(dl.returnValue === 'ok' ? chosen() : null); dl.remove(); });
    document.body.append(dl);
    dl.showModal();
    api(`/api/study/${encodeURIComponent(d.name)}/runs`, {}).then(o => {
      const box = dl.querySelector('[data-dlist]');
      if (!box) return;
      runs = o.runs;
      const tot = (f, k) => kbText(runs.filter(f).reduce((a, r) => a + (r[k] || 0), 0)) || '0';
      box.innerHTML = `<p class="meta">The runs kept (not under way): ${runs.length}, ${tot(() => true, 'kb')} here (their files copied back), ${tot(() => true, 'remote_kb')} on the machines (their directories). Each ticked one goes, and it cannot be undone: its directory on the machine, its files copied back, its row in the results and its state; the shared directory stays. A point then short of its runs: <b>Run…</b> runs it anew.</p>
        ${(o.machines || []).map(m => `<div class="banner warn" style="margin:4px 0">${esc(m.machine)}: ${esc(m.error)}</div>`).join('')}
        <div class="row" style="gap:10px;margin:4px 0">tick: ${KINDS.map(([k, l, f]) => (n => `<a href="#" data-dkind="${k}">${l} (${n})</a>`)(runs.filter(f).length)).join(' · ')} · <a href="#" data-dkind="none">none</a></div>
        <div class="wrap" style="max-height:50vh;overflow:auto"><table class="runs"><tr><th></th><th>machine</th><th>point</th><th>rep</th><th>state</th><th class="num">here</th><th class="num">there</th></tr>
        ${runs.map(r => `<tr><td><input type="checkbox" data-did="${r.id}" ${r.outdated.length ? 'checked' : ''}></td><td>${esc(r.target)}</td><td class="mono">${esc(r.slug)}${r.npoints ? ` <span class="meta">(${r.npoints} point${r.npoints > 1 ? 's' : ''})</span>` : ''}</td><td data-sort="${r.rep}">${r.rep}${r.warm ? warmBadge(r) : ''}</td>
          <td>${badge(r.state)}${r.outdated.length ? ' ' + oldBadge(r.id, r.outdated) : ''}</td><td class="num" data-sort="${r.kb || 0}">${kbText(r.kb) || '–'}</td><td class="num" data-sort="${r.remote_kb ?? -1}">${r.remote_kb == null ? '–' : kbText(r.remote_kb)}</td></tr>`).join('') || '<tr><td colspan="7" class="meta">none</td></tr>'}</table></div>`;
      upd();
    }).catch(e => { const box = dl.querySelector('[data-dlist]'); if (box) box.innerHTML = `<div class="banner err">${esc(e.message)}</div>`; });
  });
}
// a Try's values ({name: [values]}): "name=a,b  name2=c"
const valuesText = vs => Object.entries(vs || {}).map(([n, xs]) => `${n}=${xs.map(valText).join(',')}`).join('  ');
const kbText = k => k == null ? '' : fmtBytes(k * 1024);
// Delete trial data…: the trial now and each kept trial, with what goes (looked up first), each ticked; then asked:
// the ones to delete (trial, kept:K), or null. run (a run's Delete trial data): that run first, ticked alone (run;
// in a trial ticked too: with it)
function askDeleteTrials(d, run = null) {
  return new Promise(res => {
    const dl = document.createElement('dialog');
    dl.className = 'ask wide';
    dl.innerHTML = `<form method="dialog"><h4>Delete trial data of ${esc(d.title || d.name)}</h4><div data-tlist><p class="meta pulse">looking on the machines…</p></div>
      <div class="row" style="justify-content:flex-end;margin-top:12px"><span class="meta" data-tsum style="margin-right:auto"></span><button value="no">Cancel</button><button value="ok" class="primary" data-tdel disabled>Delete</button></div></form>`;
    let under = 0;
    const home = d.kept ? `kept:${d.kept}` : 'trial';  // (the trial the run is in)
    const chosen = () => [...dl.querySelectorAll('[data-twhich]:checked')].map(x => x.dataset.twhich).filter((w, i, a) => w !== 'run' || !a.includes(home));
    const upd = () => {
      const rb = dl.querySelector('[data-twhich=run]'), hb = dl.querySelector(`[data-twhich="${home}"]`);
      if (rb) {  // (its trial ticked: the run goes with it)
        const with_ = !!(hb && hb.checked);
        if (with_ && !rb.disabled) rb.dataset.was = rb.checked ? '1' : '';
        if (!with_ && rb.disabled) rb.checked = !!rb.dataset.was;
        rb.disabled = with_; if (with_) rb.checked = true;
        rb.closest('label').querySelector('[data-twith]').hidden = !with_;
      }
      const w = chosen(), b = dl.querySelector('[data-tdel]'), busy = under && w.includes('trial');
      b.disabled = !w.length || !!busy;
      b.textContent = !rb && w.length && w.length === dl.querySelectorAll('[data-twhich]').length ? 'Delete all' : `Delete ${w.length || ''}`.trim();
      dl.querySelector('[data-tsum]').textContent = busy ? 'the trial now has runs under way: cancel them first' : w.length ? '' : 'tick what goes';
    };
    dl.addEventListener('change', upd);
    dl.addEventListener('close', () => { res(dl.returnValue === 'ok' ? chosen() : null); dl.remove(); });
    document.body.append(dl);
    dl.showModal();
    api(`/api/study/${encodeURIComponent(d.name)}/trials`, {}).then(o => {
      const box = dl.querySelector('[data-tlist]');
      if (!box) return;
      under = o.under_way;
      const now = o.runs || o.local.kb || o.machines.some(m => m.kb != null);
      const rn = run && run.run, rname = run ? `${run.target} · ${run.slug}${manyReps(d) ? ' · rep ' + run.rep : ''}` : '';
      box.innerHTML = `<p>Each ticked one goes, and it cannot be undone:</p>
        <div class="picklist" style="max-height:50vh">${rn ? `<label style="align-items:flex-start"><input type="checkbox" data-twhich="run" checked><span><b>this run</b>: ${esc(rname)}${d.kept
            ? `, from kept trial ${esc(d.kept)}: its files copied back here and its values (the trial now and the other kept trials keep theirs)`
            : `: its state, values and log, its files copied back, its row in the trial results<br><span class="meta">on ${esc(run.target.split('%')[0])}: ${rn.run_dir ? `<code>${esc(rn.run_dir)}</code>` : 'no directory'}</span><br><span class="meta">the point is new again in the trials</span>`}
          <span class="meta" data-twith hidden><br>(goes with ${d.kept ? `kept trial ${esc(d.kept)}` : 'the trial now'}, ticked below)</span></span></label>` : ''}
          ${now ? `<label style="align-items:flex-start"><input type="checkbox" data-twhich="trial" ${run ? '' : 'checked'}><span><b>the trial now</b>: its ${o.runs} trial run${o.runs !== 1 ? 's' : ''} (their state, values and logs), their files copied back and results <code>${esc(o.local.dir)}/runs, results</code> ${o.local.kb ? `(${kbText(o.local.kb)})` : '(nothing)'}
          ${o.machines.map(m => `<br><span class="meta">on ${esc(m.machine)}: ${m.error ? `<span class="bad">${esc(m.error)}</span>` : m.kb == null ? 'nothing there' : `<code>${esc(m.dir)}</code> (${kbText(m.kb)})`}</span>`).join('')}
          ${o.under_way ? `<br><span class="bad">${o.under_way} run${o.under_way > 1 ? 's' : ''} under way: cancel ${o.under_way > 1 ? 'them' : 'it'} first</span>` : ''}</span></label>` : ''}
        ${(o.kept || []).map(x => `<label style="align-items:flex-start"><input type="checkbox" data-twhich="kept:${x.k}" ${run ? '' : 'checked'}><span><b>kept trial ${x.k}</b>, kept ${esc(fmtWhen(x.at))} ${esc(x.why || '')}: ${x.runs} run${x.runs !== 1 ? 's' : ''}, <code>${esc(x.dir)}</code> (${kbText(x.kb) || 'nothing'}; files it shares with the trial now or another kept trial stay with them)</span></label>`).join('')}</div>
        <p class="meta">The real runs, their results and the shared directories (<code>{shared_dir}</code>: Settings → Repeats → On the machines…) stay.</p>`;
      upd();
    }).catch(e => { const box = dl.querySelector('[data-tlist]'); if (box) box.innerHTML = `<div class="banner err">${esc(e.message)}</div>`; });
  });
}
// Run… (real runs): the points (of a run of several: each run) and machines, each with how many runs it has that count
// (current: under way, or completed and not outdated; warm-up runs not), and how many go in: up to the study's
// repeats (fill: those short of them), or N more of each, with W warm-up runs first; how the trials went on those
// machines, and the shared data ({shared_dir}) still on them, which can be deleted here first. {mode: fill or
// again, points ([] all), on (null all), batch: {runs, warmup}}, or null
// The study's pinned commits whose clone has moved on since (commit = "pin"): each with a box to build the newer one
// instead (re-pin); none: ''. commitsPicked: the keys ticked
const movedPins = d => d.commit === 'pin' ? Object.entries(d.pins || {}).filter(([, p]) => p.pinned && p.now && p.key) : [];
function commitsHtml(d) {
  const ms = movedPins(d);
  return ms.length ? `<b>Commits</b> <span class="meta">(pinned: the study's builds use these; the clones have moved on since)</span>
    <div class="picklist">${ms.map(([k, p]) => `<label><input type="checkbox" data-repin="${esc(p.key)}"><span>use the clone's newer commit for <code>${esc(k)}</code>: <span class="mono">${esc(p.sha.slice(0, 12))}</span> (pinned) → <span class="mono">${esc(p.now.slice(0, 12))}</span>${p.subject ? ` <span class="meta">“${esc(p.subject)}”</span>` : ''}</span></label>`).join('')}</div>
    <p class="meta" style="margin-top:-6px">Ticked: pinned anew, its builds of the newer commit; the runs there are of the older one are then outdated (kept: Results, Plot by <code>commit</code>, when ticked).</p>` : '';
}
const commitsPicked = dl => [...dl.querySelectorAll('[data-repin]:checked')].map(x => x.dataset.repin);
// Build (a study whose clones moved on since its commits were pinned): which to build of the newer commit. [keys],
// or null (cancelled)
function askBuildCommits(d) {
  return new Promise(res => {
    const dl = document.createElement('dialog');
    dl.className = 'ask wide';
    dl.innerHTML = `<form method="dialog"><h4>Build ${esc(d.title || d.name)}</h4>${commitsHtml(d)}
      <div class="row" style="justify-content:flex-end;margin-top:12px"><button value="no">Cancel</button><button value="ok" class="primary">Build</button></div></form>`;
    dl.addEventListener('close', () => { res(dl.returnValue === 'ok' ? commitsPicked(dl) : null); dl.remove(); });
    document.body.append(dl);
    dl.showModal();
  });
}
function askRun(d, how, toBuild) {
  return new Promise(res => {
    const dl = document.createElement('dialog');
    dl.className = 'ask wide';
    const R = Math.max(1, (d.repeats || 1) - (d.warmup || 0)), targets = [...new Set(d.runs.map(r => r.target))], machines = [...new Set(targets.map(t => t.split('%')[0]))];
    const slots = new Map(), pts = new Map(), one = d.one_run || [], axes = Object.keys(d.axes || {});
    for (const r of d.runs) {
      const k = r.target + '\u0000' + r.key;
      if (!slots.has(k)) slots.set(k, {target: r.target, slug: r.slug, have: r.have || {'': 0}, problem: r.problem, pins: r.pins || []});
      if (!pts.has(r.slug)) pts.set(r.slug, r);
    }
    const valsOf = r => (axes.length ? axes : Object.keys(r.values || {})).filter(n => !one.includes(n)).map(n => `${n}=${r.values[n] === undefined ? '' : valText(r.values[n])}`).join('  ') || r.slug;
    let repin = new Set();  // (the commits ticked to build anew: the runs there are of their builds no longer count)
    const low = x => x.pins.some(k => repin.has(k)) ? 0 : Math.min(...Object.values(x.have));
    const ptOn = runPoints.size ? new Set(runPoints) : new Set(pts.keys()), tOn = new Set(app.runOn ? [app.runOn] : targets);
    const trials = targets.map(t => [t, (d.trials || {})[t] || {state: 'none', text: 'not tried'}]);
    const notOk = trials.filter(([, x]) => x.state !== 'ok');
    dl.innerHTML = `<form method="dialog"><h4>Run ${esc(d.title || d.name)}</h4>
      <p class="meta">The runs there are stay as they ran: a new one is the next repeat of its point. A cell: the runs of the point that count (under way, or completed and not outdated; warm-up runs not) of the study's ${R}${one.length ? `; a run of several points (${esc(one.join(', '))}): the fewest of its points (hover: each), the runs only of those short of them` : ''}.</p>
      <div class="nums"><label><input type="radio" name="rhow" value="fill" ${how === 'fill' ? 'checked' : ''}> up to the study's ${R} run${R > 1 ? 's' : ''}</label>
        <label><input type="radio" name="rhow" value="more" ${how === 'more' ? 'checked' : ''}> <input type="number" min="1" step="1" data-rn value="${R}"> more of each</label>
        <label>warm-up runs first <input type="number" min="0" step="1" data-rw value="${d.warmup || 0}"></label></div>
      <div class="wrap" style="max-height:40vh;overflow:auto;margin:4px 0 10px"><table class="runs"><tr><th><input type="checkbox" data-rpall title="all the points, or none"></th><th>point</th>${one.length ? '<th>points</th>' : ''}${targets.map(t => `<th><label><input type="checkbox" data-ron="${esc(t)}" ${tOn.has(t) ? 'checked' : ''}> ${esc(t)}</label></th>`).join('')}</tr>
        ${[...pts.values()].map(r => `<tr><td><input type="checkbox" data-rpt="${esc(r.slug)}" ${ptOn.has(r.slug) ? 'checked' : ''}></td><td class="mono">${esc(valsOf(r))}</td>${one.length ? `<td class="meta">${Math.max(...[...slots.values()].filter(x => x.slug === r.slug).map(x => Object.keys(x.have).length))}</td>` : ''}${targets.map(t => `<td data-rc="${esc(t + '\u0000' + r.key)}"></td>`).join('')}</tr>`).join('')}</table></div>
      <p><b data-rsum></b> <span class="meta" data-rhours></span><span class="meta" data-rbuild></span></p>
      ${commitsHtml(d)}
      <b>Trials</b> <span class="meta">(as the study is now)</span>
      <div class="tgrid">${trials.map(([t, x]) => `<span>${esc(t)} <span class="badge s-${TRIAL_OK[x.state] || 'cancelled'}">${esc(x.state === 'ok' ? '✓ ok' : x.state)}</span></span><span class="meta">${esc(x.text)}</span>`).join('')}</div>
      ${notOk.length ? `<div class="banner warn" style="margin:0 0 10px">${notOk.length === trials.length ? 'No machine has' : `${notOk.map(([t]) => esc(t)).join(', ')} ${notOk.length > 1 ? 'have' : 'has'} no`} trial run that completed with the study as it is now${d.trial_runs ? '' : ' (Trials → Try…)'}.</div>` : ''}
      <b>Shared data</b> <span class="meta">(<code>{shared_dir}</code>: what runs leave there for later runs, e.g. a tune cache; trial runs use it too)</span>
      <div data-shbox><p class="meta pulse">looking on ${machines.map(esc).join(', ')}…</p></div>
      <div class="row" style="justify-content:flex-end;margin-top:12px"><button value="no">Cancel</button><button value="ok" class="primary" data-rgo>Run</button></div></form>`;
    const pick = () => {
      const P = [...dl.querySelectorAll('[data-rpt]:checked')].map(x => x.dataset.rpt), T = [...dl.querySelectorAll('[data-ron]:checked')].map(x => x.dataset.ron);
      const nv = dl.querySelector('[data-rn]').value.trim(), wv = dl.querySelector('[data-rw]').value.trim();
      return {how: dl.querySelector('[name=rhow]:checked').value, points: P, on: T, n: /^\d+$/.test(nv) ? +nv : -1, w: wv === '' ? 0 : /^\d+$/.test(wv) ? +wv : -1};
    };
    const runsOf = (x, c) => {  // (how many runs go in of a point on a machine)
      if (x.problem) return 0;
      const top = c.how === 'more' ? c.n : Math.max(0, R - low(x));
      return top > 0 ? top + c.w : 0;
    };
    const upd = () => {
      const c = pick(), P = new Set(c.points), T = new Set(c.on);
      repin = new Set(commitsPicked(dl));
      let n = 0, nh = 0;
      for (const [k, x] of slots) {
        const cell = dl.querySelector(`[data-rc="${CSS.escape(k)}"]`);
        if (!cell) continue;
        const go = P.has(x.slug) && T.has(x.target) && c.n >= 0 && c.w >= 0 ? runsOf(x, c) : 0, h = low(x);
        n += go; nh += go * ((d.per_run || {})[x.target + ' ' + x.slug] || 0);
        const each = Object.entries(x.have).filter(([s]) => s).map(([s, v]) => `${s}: ${v}`).join('\n');
        cell.innerHTML = x.problem ? `<span class="bad" title="${esc(x.problem)}">problem</span>` : `<span class="${h >= R ? 'ok' : ''}" title="${esc(`${h} of ${R} runs that count${each ? '\n' + each : ''}`)}">${h}/${R}</span>${go ? ` <b>+${go}</b>` : ''}`;
      }
      const why = c.how === 'more' && c.n < 1 ? 'how many more?' : c.w < 0 ? 'the warm-up runs: a whole number' : !c.points.length ? 'choose the points' : !c.on.length ? 'choose the machines' : !n ? (c.how === 'fill' ? 'each has its runs: nothing to run (more of each?)' : 'nothing to run') : '';
      dl.querySelector('[data-rsum]').textContent = why || `${n} run${n > 1 ? 's' : ''}`;
      dl.querySelector('[data-rhours]').textContent = !why && nh ? `about ${fmtH(nh)} node-hours (time limits)` : '';
      dl.querySelector('[data-rbuild]').textContent = repin.size ? '; the builds of the newer commit first' : toBuild ? `; ${toBuild} build${toBuild > 1 ? 's' : ''} first (not up to date)` : '';
      const go = dl.querySelector('[data-rgo]');
      go.disabled = !!why; go.textContent = why ? 'Run' : `Run ${n}`;
      const all = dl.querySelector('[data-rpall]');
      all.checked = c.points.length === pts.size; all.indeterminate = !!c.points.length && c.points.length < pts.size;
    };
    dl.addEventListener('input', ev => { if (ev.target.matches('[data-rn]')) dl.querySelector('[name=rhow][value=more]').checked = true; upd(); });
    dl.addEventListener('change', ev => {
      if (ev.target.matches('[data-rpall]')) dl.querySelectorAll('[data-rpt]').forEach(x => { x.checked = ev.target.checked; });
      upd();
    });
    dl.addEventListener('keydown', ev => { if (ev.key === 'Enter' && ev.target.tagName === 'INPUT') ev.preventDefault(); });
    const show = o => {
      const box = dl.querySelector('[data-shbox]');
      if (!box) return;
      if (o.error) { box.innerHTML = `<div class="banner err">${esc(o.error)}</div>`; return; }
      const ms = (o.machines || []).filter(m => machines.includes(m.machine)), any = ms.some(m => m.dirs && m.dirs.length);
      box.innerHTML = (any ? '<div class="banner warn" style="margin:4px 0">Shared data is still there: the runs find it (tick and delete what should go first, or run with it).</div>' : '<p class="meta">none on these machines</p>')
        + ms.filter(m => m.error || (m.dirs || []).length).map(m => `<div style="margin-top:6px"><b>${esc(m.machine)}</b> <span class="meta mono">${esc(m.dir || '')}</span>
          ${m.error ? `<div class="bad">${esc(m.error)}</div>` : `<div class="mono" style="font-size:12.5px">${m.dirs.map(x => `<label style="display:block;padding-left:${(x.depth - 1) * 18}px"><input type="checkbox" data-stsel="${esc(m.machine)}" value="${esc(x.path)}"> ${esc(x.path.split('/').pop())} <span class="meta">${kbText(x.kb)}</span></label>`).join('')}</div>
          <button type="button" class="small" data-stdel="${esc(m.machine)}">Delete ticked</button>`}</div>`).join('');
    };
    const look = del => api(`/api/study/${encodeURIComponent(d.name)}/shared`, del ? {delete: del} : {}).then(show).catch(e => show({error: e.message}));
    dl.addEventListener('click', ev => {
      const b = ev.target.closest('[data-stdel]');
      if (!b) return;
      const m = b.dataset.stdel, paths = [...dl.querySelectorAll(`[data-stsel="${CSS.escape(m)}"]:checked`)].map(x => x.value);
      if (!paths.length) return toast('Tick the directories to delete first');
      if (!confirm(`Delete on ${m}: ${paths.join(', ')} (with all in ${paths.length > 1 ? 'them' : 'it'})?`)) return;
      dl.querySelector('[data-shbox]').innerHTML = '<p class="meta pulse">deleting…</p>';
      look({machine: m, paths});
    });
    dl.addEventListener('close', () => {
      const c = pick();
      res(dl.returnValue === 'ok' ? {mode: c.how === 'more' ? 'again' : 'fill', points: c.points.length === pts.size ? [] : c.points, on: c.on.length === targets.length ? null : c.on,
        batch: {warmup: c.w, ...(c.how === 'more' ? {runs: c.n} : {})}, repin: [...repin]} : null);
      dl.remove();
    });
    document.body.append(dl);
    dl.showModal();
    upd();
    look();
  });
}
// a run's output: stdout, stderr and the other text files it wrote, one at a time (a failed run: where its reason is)
const FILES_TAB = '@files';  // (the tab Files: the browser of the run's files)
const logFileQ = f => f && f !== 'stdout' && f !== 'stderr' && f !== FILES_TAB && !brOf(f) ? `?file=${encodeURIComponent(f)}` : '';
function runLogTabOf(x, L) {  // (the tabs: stdout, stderr, the files opened from Files, Files)
  if (app.runLogTab === 'stdout' || app.runLogTab === 'stderr' || app.runLogTab === FILES_TAB) return app.runLogTab;
  if (brOf(app.runLogTab) && app.runBr && app.runBr.run === app.runPick && app.runBr.tabs.includes(app.runLogTab)) return app.runLogTab;
  const failed = RUN_FAILED.includes(x.state);
  return failed && L.stderr ? 'stderr' : !L.stdout && L.stderr ? 'stderr' : 'stdout';
}
async function loadRunLog() {
  try {
    let L;
    try { L = await api(`/api/run/${app.runPick}/log${logFileQ(app.runLogTab)}`); }
    catch (e) { if (!logFileQ(app.runLogTab)) throw e; app.runLogTab = null; L = await api(`/api/run/${app.runPick}/log`); }
    const r = runById(app.runData, app.runPick), tab = r ? runLogTabOf(r.run, L) : 'stdout';
    if (logFileQ(tab) && L.file !== tab) L = await api(`/api/run/${app.runPick}/log${logFileQ(tab)}`);
    app.runLog = L;
    // (a failed run whose reason is in a file of it: that file opened, once, as from Files)
    const m = r && RUN_FAILED.includes(r.run.state) && /\(in (.+)\)$/.exec(r.run.error || ''), B = r && brState();
    if (m && !B.auto && (L.files || []).some(f => f.name === m[1])) {
      B.auto = true;
      const k = brKey('local', m[1]);
      if (!B.tabs.includes(k)) B.tabs.push(k);
      app.runLogTab = k;
      await brLoadFile(k);
    }
  } catch (e) { app.runLog = {error: e.message}; }
}
function renderRun() { renderRunList(); renderRunInnerKeep(); }
function renderRunList() {
  $('#run-list').innerHTML = `<h4>${ico('study')}Studies <button class="small" data-rnew title="Create a study: a directory with a study.toml">+ New</button></h4>${(runList || []).map(st => `<a class="item${st.name === app.runSel ? ' on' : ''}${st.done ? ' done' : ''}${sumOf(runsNew(st.name)) ? ' new' : ''}" href="#/runs/${esc(st.name)}" title="${esc(st.dir || st.path || '')}">${ico('study')}${esc(st.title || st.name)}${st.title && st.title !== st.name ? ` <span class="meta mono">${esc(st.name)}</span>` : ''}
    <span class="meta">${st.error ? `<span class="cellerr">${esc(st.error)}</span>` : `${esc((st.codes || [st.code]).join(', '))} · ${esc(st.targets.join(', '))}`}</span>
    ${st.counts && Object.keys(st.counts).length || st.done ? `<span class="meta">${st.done ? `${DONE_CHIP} ` : ''}${Object.entries(st.counts || {}).map(([k, n]) => `${n} ${esc(k)}`).join(', ')}</span>` : ''}
    ${sumOf(runsNew(st.name)) ? `<span class="meta" style="color:var(--fg)">new: ${Object.entries(runsNew(st.name)).map(([k, n]) => `${n} ${esc(k)}`).join(', ')} since you last looked</span>` : ''}</a>`).join('')
    || '<p class="meta" style="padding:0 8px">No studies yet: <b>+ New</b>.</p>'}${deletedHtml(runMeta.deleted)}`;
}
function renderRunInnerKeep() {
  const v = $('#run-view');
  const wrap = v.querySelector('.wrap'), wrapTop = wrap ? wrap.scrollTop : 0, wrapLeft = wrap ? wrap.scrollLeft : 0;  // (the table: where it was scrolled to, both ways)
  // (the logs shown stay where they were scrolled to; one scrolled to its end follows it as it grows)
  const logs = new Map([...v.querySelectorAll('[data-keep]')].map(e => [e.dataset.keep, {top: e.scrollTop, left: e.scrollLeft, end: e.scrollTop > 0 && e.scrollTop + e.clientHeight >= e.scrollHeight - 4}]));
  renderRunInner(v);
  v.querySelectorAll('[data-keep]').forEach(e => { const s = logs.get(e.dataset.keep); if (s) { e.scrollTop = s.end ? e.scrollHeight : s.top; e.scrollLeft = s.left; } });
  logFollow(v);
  const wrap2 = v.querySelector('.wrap');
  if (wrap2) { wrap2.scrollTop = wrapTop; wrap2.scrollLeft = wrapLeft; }
  if ($('#study-form') && !app.runPrev && !runPrevBusy) schedulePreview(50);
  markFields();
}
function renderRunInner(v) {
  if (app.runNew) return v.innerHTML = studyEditorHtml(true);
  if (!app.runSel) { v.innerHTML = `<div class="detail"><p class="meta">Choose a study, or make one with <b>+ New</b>: a program, where it runs, what varies from run to run (e.g. a strong or weak scaling), the job script and files of a run, and what to take from its output.</p></div>`; return; }
  const d = app.runData;
  if (!d) { v.innerHTML = '<div class="detail"><p class="meta pulse">loading…</p></div>'; return; }
  if (d.error) { v.innerHTML = `<div class="detail"><h3>${esc(d.title || d.name)}</h3><div class="banner err" style="margin-top:8px">${errHtml(d.error)}</div>${studyEditorHtml(false)}</div>`; return; }
  const trial = !!d.trial, targetsOf = trial ? d.all_targets || [] : [...new Set(d.runs.map(r => r.target))];
  if (app.runOn && !targetsOf.includes(app.runOn)) app.runOn = '';
  const sel = runPoints.size || app.runOn ? ` (${[runPoints.size ? `${runPoints.size} point${runPoints.size > 1 ? 's' : ''}` : '', app.runOn ? 'on ' + app.runOn : ''].filter(Boolean).join(', ')})` : '';
  const underWay = d.runs.some(r => r.run && UNDER_WAY.includes(r.run.state) && runIn(r));
  const nNew = d.runs.filter(r => !r.run && !r.problem && runIn(r)).length;
  const nDone = d.runs.filter(r => r.run && (r.run.state === 'completed' || RUN_FAILED.includes(r.run.state)) && runIn(r)).length;
  const needed = new Set(d.runs.filter(r => r.instance && !r.problem && runIn(r)).map(r => (r.code || '') + '\u0000' + r.target + '\u0000' + r.instance));
  for (const k of [...runBuildSel]) if (!d.builds.some(b => bselKey(b) === k)) runBuildSel.delete(k);  // (no longer the study's)
  const chosenB = d.builds.filter(b => runBuildSel.has(bselKey(b)) && bOn(b));
  const toBuild = (chosenB.length ? chosenB : d.builds.filter(b => needed.has(buildKey(b)))).filter(needsBuild).length;
  const building = d.builds.filter(b => (b.active || []).length).length;
  const btn = (act, label, title, dis, primary) => `<button data-run="${act}" class="${primary ? 'primary' : ''}${runBusy.has(act) ? ' busy' : ''}" ${dis || runBusy.has(act) ? 'disabled' : ''} title="${esc(title)}">${label}</button>`;
  const pins = Object.entries(d.pins).map(([k, p]) => `${(d.codes || []).length > 1 ? '' : esc(d.code) + ':'}${esc(k)} ${p.error ? `<span class="cellerr">${esc(p.error)}</span>` : `<span class="mono">${esc((p.sha || '').slice(0, 12))}</span>${p.pinned && p.now ? ` (pinned; <span title="${esc(`the clone is at ${p.now.slice(0, 12)} now${p.subject ? ': ' + p.subject : ''}; Run… (or Build) can build that one instead`)}">the clone has moved on: <span class="mono">${esc(p.now.slice(0, 12))}</span></span>)` : p.pinned ? ' (pinned)' : d.commit === 'pin' ? ' (pinned on Build or Run)' : k.includes('@') ? ' (follows the branch)' : ' (follows the clone)'}`}`).join(', ');
  let body = '';
  if (app.runTab === 'runs') body = runsTable(d);
  else if (app.runTab === 'builds') body = (multiB => `<table class="runs"><tr><th>${(n => n ? `<input type="checkbox" data-bsel-all ${d.builds.filter(b => bOn(b) && needsBuild(b)).every(b => runBuildSel.has(bselKey(b))) ? 'checked' : ''} title="tick all ${n} that are not built (or untick all)">` : '')(d.builds.filter(b => bOn(b) && needsBuild(b)).length)}</th>${multiB ? '<th>code</th>' : ''}<th>${onFilter(d.builds, 'builds')}</th><th>changes to the build</th><th>state</th><th class="num">runs</th><th></th></tr>${d.builds.filter(bOn).map(b => {
    const id = ((b.active || [])[0] || b.last || {}).id;  // (its log, scripts, diagnostics: in the Builds view)
    return `<tr><td>${b.state === 'error' ? '' : `<input type="checkbox" data-bsel="${esc(bselKey(b))}" ${runBuildSel.has(bselKey(b)) ? 'checked' : ''} title="Build: only the builds ticked here${needsBuild(b) ? '' : ` (this one is ${esc(b.state)}: Build leaves it)`}">`}</td>${multiB ? `<td class="mono">${esc(b.code || d.code)}</td>` : ''}<td>${esc(b.target)}</td><td class="mono">${esc(b.params)}</td><td>${buildBadge(b.state, b.code || d.code, b.target, b.variant, b.reasons)} ${buildInfo(b)}</td><td class="num">${b.runs}</td>
      <td>${id ? `<a href="#/build/${id}" title="Build ${id} in the Builds view: its log, scripts and diagnostics">build ${id} →</a>` : ''}</td></tr>`;
  }).join('') || `<tr><td colspan="${multiB ? 7 : 6}" class="meta">none</td></tr>`}</table>`)((d.codes || []).length > 1);
  else if (app.runTab === 'verify') body = verifyHtml(d);
  else if (app.runTab === 'results') body = resultsTable(d);
  else if (app.runTab === 'process') body = postHtml();
  else if (app.runTab === 'plot') body = plotTabHtml();
  else body = null;
  v.innerHTML = `<div class="detail">
    <div class="row"><h3>${ico('study')}${esc(d.title)}</h3>${d.title !== d.name ? `<span class="meta mono" title="its id: the directory, its runs, its paths on the machines, the CLI">${esc(d.name)}</span>` : ''}${(runList || []).some(x => x.name === d.name && x.done) ? DONE_CHIP : ''}${countChips(d.counts, d.trial && d.kept == null ? "all its trial runs: the trial now's, those of the kept trials" : '')}
      <span style="margin-left:auto" class="row">
        ${targetsOf.length > 1 ? `<label class="meta" title="What Build and Cancel act on: every machine, or one (Run… and Try… ask which)">on <select id="run-on" style="width:auto">${[['', `all ${targetsOf.length} machines`], ...targetsOf.map(t => [t, t])].map(([v, l]) => `<option value="${esc(v)}" ${v === app.runOn ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></label>` : ''}
        ${btn('build', toBuild ? `Build ${toBuild}` : building ? `Building ${building}` : 'Built', toBuild ? (chosenB.length ? `Build the ${chosenB.length} chosen in the tab Builds (those not up to date), without running them` : `Build what the runs need${sel} (not up to date), without running them: check the builds (tab Builds), then Run, which uses them; to build only some, tick them in the tab Builds`) : building ? 'Builds are under way (tab Builds)' : chosenB.length ? 'The chosen builds are built (or under way)' : 'Everything the runs need is built', !toBuild)}
        ${d.kept ? btn('again', 'Try again' + (nDone ? ` ${nDone}` : ''), `Try again the runs of kept trial ${d.kept}${sel || ' (all: tick points to choose)'} as trial runs of the trial now: with the study as it is now, the repeats and warm-up of then (the trial now is kept first, if they replace runs of it)`, !nDone) : trial ? `${btn('try', 'Try…', 'Trial runs: choose the values, the points, the machines and the repeats (asked each time; those of the trial now, or its failed ones: a click). A run tried again replaces the one there was. They run in their own directories and are never in the results of the study', false, true)}
`
        : btn('run', `Run${nNew ? ` ${nNew}` : ''}…`, `Choose what runs${nNew ? ` (${nNew} the points are short of)` : ''}: the points and machines, each with how many runs it has, and how many go in: up to the study's ${d.repeats - (d.warmup || 0)} run${d.repeats - (d.warmup || 0) > 1 ? 's' : ''} of each (runs that count: under way, or completed and not outdated; failed ones and warm-up ones not), or more of each, warm-up runs first. The runs there are stay: a new one is the next repeat of its point` + (toBuild ? ' (what they need is built first: Build alone only builds)' : ''), !d.runs.length, true)}
        ${d.kept ? '' : btn('cancel', 'Cancel', `Cancel the ${trial ? 'trial ' : ''}runs under way` + sel + ' (scancel; the shell launcher: skips them)', !underWay)}
        ${trial ? '' : btn('delruns', 'Delete runs…', 'Delete runs: choose them (the outdated ones, those that failed, …), with what each takes here and on the machine (asks first)', ![...d.runs, ...(d.gone || [])].some(r => r.run && !UNDER_WAY.includes(r.run.state)))}
        ${btn('move', trial ? 'Make real runs…' : 'Make trial runs…', trial ? `Make trial runs real runs: choose them (those that ended${d.kept ? `, of kept trial ${d.kept}` : ''}); each the next repeat of its point in the real runs, in the results (asks first)` : 'Make real runs trial runs of the trial now: choose them (those that ended); out of the results, each the first repeat of its point free in the trial (asks first)', !movable(d).length)}
        ${trial ? btn('deltrials', 'Delete trial data…', 'Delete trial data: the trial now (its runs, their files copied back, their results and their directories on the machines) and the kept trials, those you choose (asks first, with what goes)', !d.trial_runs && !(d.kept_trials || []).length) : ''}
        ${btn('poll', '⟳', 'Ask the machines now how the jobs are', false)}</span></div>
    ${d.description ? `<div class="sdesc">${mdBlock(d.description)}</div>` : ''}
    <div class="meta">${(d.codes || [d.code]).length > 1 ? `codes ${esc(d.codes.join(', '))} (${(d.run_groups || []).length ? runGroupsText(d) : 'a run of each'}) · targets ${esc([...new Set(Object.values(d.targets_of).flatMap(o => Object.values(o).flat()))].join(', '))}` : `${esc(d.code)} · targets ${esc(Object.entries(d.targets).map(([v, ts]) => (Object.keys(d.targets).length > 1 || v !== 'default' ? v + ': ' : '') + ts.join(', ')).join(' · '))}${(d.run_groups || []).length ? ' (' + runGroupsText(d) + ')' : ''}`} · ${trial ? `${d.runs.length} trial run${d.runs.length !== 1 ? 's' : ''} (the last Try: ${d.trial_repeats} repeat${d.trial_repeats > 1 ? 's' : ''}${d.trial_warmup ? `, ${d.trial_warmup} warm-up` : ''})` : `${d.runs.length} runs (${d.repeats} repeat${d.repeats > 1 ? 's' : ''}${d.warmup ? `, the first ${d.warmup > 1 ? d.warmup + ' ' : ''}warm-up` : ''}) in ${d.arrays} job array${d.arrays !== 1 ? 's' : ''}`}${d.launcher ? ' · launcher ' + esc(d.launcher) : ''}</div>
    <div class="meta">commit: ${pins || esc(d.commit)} · node-hours: ${Object.entries(d.node_hours).map(([m, h]) => `${esc(m)} ${fmtH(h)}`).join(', ') || '–'}</div>
    <div class="meta">${pathCopy(d.dir, 'the study\'s directory')} → results <span class="mono">${esc(d.results)}</span></div>
    ${d.problems.length ? `<div class="banner err" style="margin-top:8px">${itemsHtml(d.problems, errHtml)}</div>` : ''}
    ${(d.warnings || []).length ? `<div class="banner warn" style="margin-top:8px">${itemsHtml(d.warnings, errHtml)}</div>` : ''}
    <div class="row rmode"><span class="seg"><a class="${trial ? '' : 'on'}" data-rmode="real" title="The study's runs: its results (results/)">Real runs</a><a class="${trial ? 'on' : ''}" data-rmode="trial" title="Trial runs (Try): to check that the study runs and its values come back; in trial/, never in the study's results">Trials${d.trial_runs ? ` (${d.trial_runs})` : ''}</a></span>
      ${keptHtml(d)}${d.kept ? '' : trialStatesHtml(d)}</div>
    ${d.kept ? `<div class="banner trial">Kept trial ${d.kept}${d.kept_info ? `, kept ${esc(fmtWhen(d.kept_info.at))} ${esc(d.kept_info.why || '')}` : ''}: the trial runs as they were then, as they are (nothing runs in it). Post-process, Plot and Results show them, with the study's post-processing as it is now. Its runs of points the study no longer has are not shown.
      ${d.values_tried ? `<div style="margin-top:4px">Of these values only: <span class="mono">${esc(valuesText(d.values_tried))}</span></div>` : ''}
      ${d.kept_info && d.kept_info.version && d.versions && d.versions.ids[d.kept_info.version] ? `<div style="margin-top:4px">Its settings then: ${versionRef({kind: 'studies', key: d.name, shown: d.name, n: d.versions.ids[d.kept_info.version], now: d.versions.now}, 'study')}</div>` : ''}
      ${d.kept_info && d.kept_info.study ? `<details style="margin-top:4px"><summary>the study.toml then</summary><pre class="log" data-lang="toml" style="max-height:40vh;overflow:auto;white-space:pre-wrap">${esc(d.kept_info.study)}</pre></details>` : ''}</div>`
      : trial ? `<div class="banner trial">Trials: the tabs show and act on the trial runs, their Post-process, Plot and Results as for real runs (results in <code>trial/results/</code>, never in the study's). Trying runs again keeps the trial as it was first (a kept trial, chosen beside <i>Trials</i>); Delete trial data… removes them.${d.values_tried ? `<div style="margin-top:4px">The trial now is of these values only (Try…): <span class="mono">${esc(valuesText(d.values_tried))}</span></div>` : ''}</div>` : ''}
    <div class="tabs">${[['runs', 'Runs'], ['builds', `Builds (${d.builds.length})`], ['verify', verifyTabLabel()], ['process', 'Post-process'], ['plot', 'Plot'], ['results', 'Results'], ['settings', 'Settings']].map(([k, l]) => `<a class="${app.runTab === k ? 'on' : ''}" data-rtab="${k}">${l}</a>`).join('')}
      ${runPoints.size ? `<span class="meta" style="margin-left:auto">${runPoints.size} point(s) chosen: the buttons act on them · <a data-run="clearpts">all</a></span>` : ''}
      ${chosenB.length ? `<span class="meta" style="${runPoints.size ? '' : 'margin-left:auto'}">${chosenB.length} build${chosenB.length > 1 ? 's' : ''} chosen: Build builds ${chosenB.length > 1 ? 'them' : 'it'} · <a data-run="clearbuilds">all</a></span>` : ''}</div>
    ${body === null ? studyEditorHtml(false) : app.runTab === 'process' ? `<div id="pp">${body}</div>` : app.runTab === 'plot' ? `<div id="pl">${body}</div>` : `<div class="wrap" style="max-height:60vh;overflow:auto">${body}</div>`}
    ${app.runPick && app.runTab === 'runs' ? runLogHtml(d) : ''}</div>`;  // (the run opened: of the Runs tab, there again on going back)
}
// --- the study's Verify tab: its job scripts on the machines, with what is built: on a login node, in the run's
// uenv, the run environment loaded, each program launched found and ldd run on it (every library found?);
// remembered per machine and build until the job script, environment or build changes. Run…, Try… and Run again
// ask first while a machine is not verified (verifyGate) ---------------------------------------------------------
const VERIFY_TIP = {verified: 'verified: the environment loads, the programs are there, ldd finds every library (click: what ran)',
  failed: 'the last check failed (click: why)', outdated: 'verified, but the job script, the environment or the build changed since: verify again (click: the last check)',
  'not verified': 'never verified on this machine (with this build)', checking: 'being checked on the machine now',
  disconnected: 'the machine is not connected: nothing is checked there (click: why, how to connect it)'};
async function loadVerify(render = true) {
  const name = app.runSel;
  try {
    const data = await api(`/api/study/${encodeURIComponent(name)}/verify`);
    if (app.runSel !== name) return;
    app.runVerify = {name, data, busy: app.runVerify && app.runVerify.name === name ? app.runVerify.busy : new Set(), error: null};
  } catch (e) { app.runVerify = {name, data: null, busy: new Set(), error: e.message}; }
  if (render) renderRun();
}
function verifyTabLabel() {
  const v = app.runVerify && app.runVerify.name === app.runSel && app.runVerify.data;
  const bad = v ? v.units.filter(u => u.state !== 'verified').length : 0;
  return v && v.units.length ? (bad ? `Verify <span class="badge s-not-verified" title="${bad} not verified (or changed since)">${bad}</span>` : 'Verify ✓') : 'Verify';
}
const verifyKey = u => u.target + '\u0000' + u.instance;
const verifyBusy = (v, u) => v.busy.has('all') || v.busy.has(verifyKey(u));
const verifyShown = (u, busy) => busy ? 'checking' : u.offline ? 'disconnected' : u.state;  // (the state column)
async function doVerify(units) {  // (units: [[target, instance]]; none: all)
  const name = app.runSel, key = units && units.length === 1 ? units[0].join('\u0000') : 'all';
  if (!app.runVerify || app.runVerify.name !== name) app.runVerify = {name, data: null, busy: new Set(), error: null};
  app.runVerify.busy.add(key); renderRun();
  try {
    const data = await api(`/api/study/${encodeURIComponent(name)}/verify`, units ? {units} : {});
    if (app.runVerify.name === name) app.runVerify.data = data;
    const asked = data.units.filter(u => !units || units.some(([t, i]) => t === u.target && i === u.instance));
    const off = asked.filter(u => u.offline), bad = asked.filter(u => !u.offline && u.state !== 'verified');
    toast([off.length ? `${off.map(u => u.target).join(', ')}: disconnected` : '', bad.length ? `${bad.length} failed` : '',
           !off.length && !bad.length ? (asked.length > 1 ? `Verified on all ${asked.length}` : 'Verified') : ''].filter(x => x).join('; ')
          + (off.length || bad.length ? ' (click the state for why)' : ''), off.length || bad.length ? 6000 : 3000);
  } catch (e) { toast(e.message, 8000); }
  finally { if (app.runVerify.name === name) app.runVerify.busy.delete(key); if (app.runSel === name) renderRun(); }
}
const verifyPre = t => t ? `<pre class="log" style="max-height:40vh;overflow:auto;white-space:pre-wrap;margin:4px 0">${esc(t)}</pre>` : '';
function verifyResultHtml(r) {  // (the modal: all of a check, what ran first)
  const env = r.env || {};
  return `${r.error ? `<div class="banner err">${esc(r.error)}</div>` : ''}
    ${r.commands ? `<h5 style="margin:10px 0 2px">What ran</h5>${verifyPre(r.commands)}` : ''}
    ${r.env ? `<h5 style="margin:10px 0 2px">The run environment</h5><div>${env.ok ? '✓ it loads' : `<span class="cellerr">✗ ${env.unset && env.unset.length ? `not set: ${esc(env.unset.join(', '))} (requires_run_env)` : 'it failed'}</span>`}${r.uenv ? ` <span class="meta">(in <code>${esc(r.uenv)}</code>)</span>` : ''}</div>
      ${env.text ? `<div class="meta">what loading it printed:</div>${verifyPre(env.text)}` : ''}` : ''}
    ${r.launcher ? `<h5 style="margin:10px 0 2px">The launcher</h5><div>${r.launcher.ok ? `✓ <code>${esc(r.launcher.command)}</code> <span class="meta">${esc(r.launcher.path || '')}</span>`
      : r.launcher.ok === false ? `<span class="cellerr">✗ <code>${esc(r.launcher.command)}</code> is not found in the run environment</span>` : `– <code>${esc(r.launcher.command)}</code> <span class="meta">not checked (the run environment failed)</span>`}</div>` : ''}
    ${r.slurm ? `<h5 style="margin:10px 0 2px">Slurm (sbatch --test-only)</h5><div>${r.slurm.ok ? '✓' : '<span class="cellerr">✗</span>'} ${esc(r.slurm.summary)}</div>${verifyPre(r.slurm.text)}` : ''}
    ${(r.changed || []).length ? `<h5 style="margin:10px 0 2px">⚠ The environment since the build</h5>${r.changed.map(e => `<div style="margin-top:4px"><b class="mono">${esc(e.build)}</b>
      ${e.error ? `<span class="cellerr">${esc(e.error)}</span>` : `<span class="meta">changed since build ${esc(String(e.id || ''))} (a module, the uenv, the compiler …: it may not run as built; build it again)</span>`}
      ${(e.missing || []).length ? `<div class="cellerr">not set: ${esc(e.missing.join(', '))} (requires_env)</div>` : ''}${(e.diff || []).length ? verifyPre(e.diff.join('\n')) : ''}</div>`).join('')}` : ''}
    ${(r.programs || []).length ? '<h5 style="margin:10px 0 2px">The programs</h5>' : ''}
    ${(r.programs || []).map(p => `<div style="margin-top:6px">${p.ok ? '✓' : p.ok === null ? '–' : '<span class="cellerr">✗</span>'} <span class="mono">${esc(p.path || p.word)}</span>
      ${p.why ? `<span class="${p.ok === null ? 'meta' : 'cellerr'}">${esc(p.why)}</span>` : ''}${p.static ? ' <span class="meta">(static, or not a dynamic executable: no libraries to find)</span>' : ''}
      ${(p.missing || []).length ? `<div class="cellerr">not found: ${(p.missing).map(x => `<code>${esc(x)}</code>`).join(', ')}</div>` : ''}
      ${(p.node_only || []).length ? `<div class="meta">not found on the login node (often only on compute nodes: the GPU driver, the network): ${p.node_only.map(x => `<code>${esc(x)}</code>`).join(', ')}</div>` : ''}
      ${p.error ? `<div class="cellerr">${esc(p.error)}</div>` : ''}
      ${p.ldd ? verifyPre(p.ldd) : ''}</div>`).join('')}`;
}
function verifyShow(u) {  // (a state clicked: all of it, in a modal)
  const st = verifyShown(u, false), m = u.target.split('%')[0], o = u.offline;
  const last = u.at ? `<span class="meta">checked ${esc(fmtWhen(u.at))}</span>` : '';
  const body = o ? `<p>${esc(m)} is not connected (${esc(o.state)}): nothing is checked there until it is.${u.at ? ` The last check there (${esc(fmtWhen(u.at))}): <span class="badge ${cls(u.state)}">${esc(u.state)}</span>.` : ''}</p>
      ${o.error ? `<h5 style="margin:10px 0 2px">The error</h5>${verifyPre(o.error)}` : ''}
      <p>Connect it: the page's connections (the machine, Connect), or in a terminal <code>shipyard connect ${esc(m)}</code>${o.hint ? `; a host that asks for a password or MFA: <code>${esc(o.hint)}</code>` : ''}. Then Verify.</p>`
    : u.result ? `${u.state === 'outdated' ? '<p class="meta">The job script, the environment or the build changed since this check: Verify again.</p>' : ''}${verifyResultHtml(u.result)}`
    : `<p>${esc(VERIFY_TIP[u.state] || '')}${u.not_built.length ? ` It is not built yet (${esc(u.not_built.join(', '))}): build it first (tab Builds).` : ''}</p>
      ${u.programs.length ? `<p>What it would check: ${u.programs.map(p => `<code>${esc(p.word)}</code> (line ${p.line}${p.why ? ': ' + esc(p.why) : ''})`).join(', ')}</p>` : `<p class="cellerr">${esc(u.problem || 'no program found')}</p>`}`;
  const dl = document.createElement('dialog');
  dl.className = 'ask wide';
  dl.innerHTML = `<form method="dialog"><h4>${esc(u.target)} <span class="mono meta">${esc(u.instance)}</span> <span class="badge ${cls(st)}">${esc(st)}</span> ${last}</h4>
    <div style="max-height:70vh;overflow:auto">${body}</div>
    <div class="row" style="justify-content:flex-end;margin-top:12px"><button value="close" class="primary">Close</button></div></form>`;
  dl.addEventListener('close', () => dl.remove());
  document.body.append(dl);
  dl.showModal();
}
function verifyHtml(d) {
  const v = app.runVerify && app.runVerify.name === app.runSel ? app.runVerify : null;
  if (!v) { loadVerify(); return '<div class="meta">…</div>'; }
  if (v.error) return `<div class="banner err">${esc(v.error)}</div>`;
  if (!v.data) return '<div class="meta">…</div>';
  const us = v.data.units, multi = (d.codes || []).length > 1;
  const busyAll = v.busy.has('all');
  return `<div class="row" style="margin-bottom:8px"><span class="meta">Each machine's job script, with what is built: on a login node (in the run's uenv, if it has one), the build's env.sh and the run environment are loaded,
      the variables it must set checked, the launcher (<code>srun</code>, <code>mpirun</code> …) and each program it launches (the word after <code>{launcher}</code>, or a line beginning with <code>{prefix}/…</code>) found and <code>ldd</code> run on it;
      Slurm asked whether it accepts the job array (<code>sbatch --test-only</code>), and each build's environment compared with the one it was built with (a change: a warning).
      Remembered until the job script, the environment or the build changes; Run… and Try… ask first while a machine is not verified. Click a state for all of it.</span>
    <button data-verify="all" class="primary${busyAll ? ' busy' : ''}" style="margin-left:auto" ${busyAll || !us.length ? 'disabled' : ''} title="Verify on every machine (with what is built there)">Verify${us.length > 1 ? ` all ${us.length}` : ''}</button></div>
    <table class="runs"><tr><th>target</th>${multi ? '<th>code</th>' : ''}<th>build</th><th>programs</th><th>state</th><th>checked</th><th></th></tr>
    ${us.map((u, i) => {
      const busy = verifyBusy(v, u), st = verifyShown(u, busy);
      return `<tr><td>${esc(u.target)}</td>${multi ? `<td class="mono">${esc(u.code || '')}</td>` : ''}<td class="mono">${esc(u.instance)}${u.not_built.length ? ` <span class="meta" title="Build it first (tab Builds): nothing to verify before">(not built)</span>` : ''}</td>
        <td class="mono">${u.programs.map(p => `<span title="the job script, line ${p.line}${p.why ? ': ' + esc(p.why) : ''}">${esc(p.word)}</span>`).join('<br>') || `<span class="cellerr">${esc(u.problem || 'none found')}</span>`}</td>
        <td>${busy ? `<span class="badge ${cls(st)}" title="${esc(VERIFY_TIP.checking)}">checking …</span>` : `<a data-vshow="${i}" style="cursor:pointer" title="${esc(VERIFY_TIP[st] || '')}"><span class="badge ${cls(st)}">${esc(st)}</span>${u.result && u.result.warnings && !u.offline ? ` <span class="badge s-not-verified" title="${u.result.warnings} warning(s): click">⚠ ${u.result.warnings}</span>` : ''}</a>`}</td>
        <td class="meta">${u.at ? esc(fmtWhen(u.at)) : ''}</td>
        <td><button class="small${busy ? ' busy' : ''}" data-verify="${i}" ${busy ? 'disabled' : ''} title="Verify on ${esc(u.target)} only">Verify</button></td></tr>`;
    }).join('') || `<tr><td colspan="${multi ? 7 : 6}" class="meta">no runs to verify (none without problems)</td></tr>`}</table>`;
}
async function verifyGate(on) {  // (before runs go in: true to go on; the machines not verified: ask)
  let st;
  try { st = await api(`/api/study/${encodeURIComponent(app.runSel)}/verify` + (on && on.length ? '?on=' + encodeURIComponent(on.join(',')) : '')); }
  catch (e) { return true; }  // (no answer: no reason to stop)
  const bad = st.units.filter(u => u.state !== 'verified');
  if (!bad.length) return true;
  const go = await new Promise(res => {
    const dl = document.createElement('dialog');
    dl.className = 'ask';
    dl.innerHTML = `<form method="dialog"><h4>Not verified</h4>
      <p>The job script is not verified on ${bad.length === 1 ? 'this machine' : `these ${bad.length}`} (tab Verify: the run environment loads, the programs are there, <code>ldd</code> finds their libraries):</p>
      <ul>${bad.map(u => `<li><b>${esc(u.target)}</b> <span class="mono">${esc(u.instance)}</span>: <span class="badge ${cls(u.state)}">${esc(u.state)}</span>${u.not_built.length ? ' <span class="meta">(not built yet: it is built first; verify once it is)</span>' : ''}</li>`).join('')}</ul>
      <div class="row" style="justify-content:flex-end;margin-top:14px"><button value="no">Cancel</button><button value="anyway">Run anyway</button><button value="verify" class="primary">Verify first</button></div></form>`;
    dl.addEventListener('close', () => { res(dl.returnValue); dl.remove(); });
    document.body.append(dl);
    dl.showModal();
  });
  if (go === 'verify') {
    app.runTab = 'verify';
    const units = bad.filter(u => !u.not_built.length).map(u => [u.target, u.instance]);
    if (units.length) doVerify(units); else loadVerify();
  }
  return go === 'anyway';
}
$('#run-view').addEventListener('click', ev => {
  const sh = ev.target.closest('[data-vshow]');
  if (sh) return verifyShow(((app.runVerify && app.runVerify.data && app.runVerify.data.units) || [])[+sh.dataset.vshow]);
  const b = ev.target.closest('[data-verify]');
  if (!b) return;
  const u = b.dataset.verify === 'all' ? null : ((app.runVerify && app.runVerify.data && app.runVerify.data.units) || [])[+b.dataset.verify];  // (by its row: a key with \u0000 does not survive an attribute)
  if (b.dataset.verify === 'all' || u) doVerify(u ? [[u.target, u.instance]] : null);
});
// --- the study's Post-process tab: values taken from the runs' copied-back files, derived columns, repeats combined;
// tried live on the finished runs while it is edited, saved into study.toml (results.csv anew) --------
// a CSV value's condition (where): which rows count
const PP_WHERE = 'only the rows where this holds (empty: every row): columns by name (`a name` in backticks: any name, or a column by its number from 0), numbers, "texts", the run\'s values as placeholders ({lattice[0]}, {prod(lattice)}, {solver}; also inside "…"), + - * / // % **, == != < <= > >=, and, or, not, ( ) and the functions of derived columns (prod, sum, abs …). E.g. solver == "cg" and Nx*Ny*Nz*Nt == {prod(lattice)}. A number compares as a number, with a text as text.';
const PP_HOW = {regex: ['text pattern', 'Elapsed: ([0-9.]+) s', 'a regular expression (Python): the part in ( ) is the value (which ( ): the choice next to it)'],
  csv: ['CSV column', 'time', 'the column: its name in the first line, or its number from 0'],
  json: ['JSON key', 'timings.solve', 'the key, with dots for keys inside (a list item by its number: steps.0)']};
// The ( ) of a (Python) pattern, in order: [{n, name, text}] (not (?:…), lookarounds; inside [ ] or escaped: none).
function rxGroups(src) {
  const out = [], stack = []; let cls = false;
  for (let i = 0; i < src.length; i++) {
    const c = src[i];
    if (c === '\\') { i++; continue; }
    if (cls) { if (c === ']') cls = false; continue; }
    if (c === '[') { cls = true; if (src[i + 1] === '^') i++; if (src[i + 1] === ']') i++; continue; }
    if (c === '(') {
      const m = /^\(\?P?<([A-Za-z_]\w*)>/.exec(src.slice(i));
      if (src[i + 1] !== '?' || m) { out.push({n: out.length + 1, name: m ? m[1] : '', s: i + (m ? m[0].length : 1), e: -1}); stack.push(out.length - 1); }
      else stack.push(-1);
    } else if (c === ')' && stack.length) { const k = stack.pop(); if (k >= 0) out[k].e = i; }
  }
  return out.map(g => ({n: g.n, name: g.name, text: src.slice(g.s, g.e < 0 ? src.length : g.e)}));
}
// The group choice of a pattern: the whole match, or one of its ( ) (shown with what it is); cur: a number or a name.
function ppGroupOpts(rx, cur) {
  const gs = rxGroups(rx || ''), named = gs.find(g => g.name && g.name === String(cur || ''));
  const c = named ? String(named.n) : String(cur || '') || (gs.length ? '1' : '0');
  const opts = [['0', 'the whole match'], ...gs.map(g => [String(g.n), `( ) ${g.n}${g.name ? ' ' + g.name : ''}: ${g.text.length > 28 ? g.text.slice(0, 28) + '…' : g.text}`])];
  if (!opts.some(o => o[0] === c)) opts.push([c, `( ) ${c}: not in the pattern`]);
  return opts.map(([k, l]) => `<option value="${esc(k)}" ${k === c ? 'selected' : ''}>${esc(l)}</option>`).join('');
}
// (its keys sorted: the form as read from the page and as the server sent it differ in their order only)
const sortedJson = v => JSON.stringify(v, (k, x) => x && typeof x === 'object' && !Array.isArray(x) ? Object.fromEntries(Object.keys(x).sort().map(n => [n, x[n]])) : x);
const ppKey = f => sortedJson({extract: f.extract, derive: f.derive, combine: f.combine || '', only: (f.only || '').trim(), leave_out: f.leave_out || []});
// Whether a run (its name: MACHINE/POINT/rN) is in the results: as run_selected (shipyard.studies). {only: it matches the
// patterns (or there are none), left: it is unticked}.
function ppSelected(f, name) {
  const only = String(f.only || '').split(/\s+/).filter(Boolean);
  const glob = p => new RegExp('^' + p.replace(/[.+^${}()|\\]/g, '\\$&').replace(/\*/g, '.*').replace(/\?/g, '.').replace(/\[!/g, '[^') + '$');
  const hit = p => { if (!/[*?[]/.test(p)) return name.includes(p); try { return glob(p).test(name); } catch (e) { return false; } };
  return {only: !only.length || only.some(hit), left: (f.leave_out || []).includes(name)};
}
const postDirty = () => !!(app.runPost && app.runPost.form && ppKey(app.runPost.form) !== app.runPost.orig);
async function loadPost() {
  const name = app.runSel;
  app.runPost = {name, busy: true, file: 'stdout', run: null, seq: 0};
  try {
    const r = await api(`/api/study/${encodeURIComponent(name)}/form`), f = r.form;
    const form = {extract: (f.extract || []).map(e => ({name: e.name, file: e.file || 'stdout', how: e.how || 'regex', regex: e.regex || '', column: e.column || '', key: e.key || '', type: e.type || 'float', match: e.match ?? 'last', group: e.group || '', unit: e.unit || '', show: e.show || '', files: e.files || 'all', code: e.code || '', where: e.where || ''})),
                  derive: (f.derive || []).map(x => ({name: x.name, expr: x.expr, unit: x.unit || '', show: x.show || '', code: x.code || ''})), combine: f.combine || '', only: f.only || '', leave_out: f.leave_out || [],
                  codes: formCodes(f)};
    Object.assign(app.runPost, {form, orig: ppKey(form), outputs: (f.outputs || []).filter(o => (o.path || '').trim())});
    try { app.runPost.captured = (await api(`/api/study/${encodeURIComponent(name)}/captured`)).files || {}; } catch (e) { app.runPost.captured = {}; }
    app.runPlot = {name, plots: JSON.parse(JSON.stringify(f.plots || [])), orig: JSON.stringify(f.plots || []), out: null, seq: 0, pick: null, cache: []};
  } catch (e) { app.runPost.error = e.message; }
  app.runPost.busy = false;
  if (app.runSel === name && app.runTab === 'process') { renderRunInnerKeep(); loadPostPreview(); }
  if (app.runSel === name && app.runTab === 'plot') { renderRunInnerKeep(); loadPlotData(); }
}
// the Output tab: what each output file's path matches in the study's last finished run (copied back, or on the machine)
let runOutM = {key: null, out: null, busy: false, remote: false, timer: null, err: null, study: null, run: null};  // (run: the one picked; null: the last finished)
const outKey = f => JSON.stringify([app.runSel, runOutM.remote, runOutM.run, (f.outputs || []).map(o => [o.name, o.path])]);
function scheduleOutMatches(ms = 400) {
  clearTimeout(runOutM.timer);
  runOutM.timer = setTimeout(loadOutMatches, ms);
}
async function loadOutMatches() {
  const f = readStudyForm();
  if (!f || app.runNew || !app.runSel || app.runFormTab !== 'outputs' || !(f.outputs || []).length) return;
  if (runOutM.study === app.runSel && outKey(f) === runOutM.key && (runOutM.out || runOutM.busy)) return;
  if (runOutM.study !== app.runSel) Object.assign(runOutM, {study: app.runSel, out: null, remote: false, run: null, key: outKey(f)});
  runOutM.key = outKey(f); runOutM.busy = true; runOutM.err = null; updateOutMatches();
  const key = runOutM.key;
  try { const o = await api(`/api/study/${encodeURIComponent(app.runSel)}/outputs`, {outputs: f.outputs, remote: runOutM.remote, run: runOutM.run}); if (runOutM.key === key) runOutM.out = o; }
  catch (e) { if (runOutM.key === key) { runOutM.out = null; runOutM.err = e.message; } }
  if (runOutM.key === key) { runOutM.busy = false; updateOutMatches(); }
}
function updateOutMatches() {
  const f = readStudyForm(), h = $('#sf-omhead');
  if (h) h.innerHTML = outMatchHead();
  document.querySelectorAll('[data-omatch]').forEach(e => { const o = (f.outputs || [])[+e.dataset.omatch]; if (o) e.innerHTML = outMatchHtml(o); });
}
function outMatchHead() {
  const o = runOutM.study === app.runSel ? runOutM.out : null;
  if (runOutM.err) return `<span class="bad">${esc(runOutM.err)}</span>`;
  if (!o) return runOutM.busy ? '<span class="pulse">looking for the files…</span>' : '';
  if (!o.run) return `no finished run ${runOutM.remote ? 'with a directory on its machine' : 'with its files copied back'} yet: once one has finished, what each path matches is shown here`;
  const pick = (o.runs || []).length > 1 ? `<select data-omrun class="mono notform" style="width:auto;max-width:60%" title="the run whose files are looked at">${o.runs.map((r, i) => `<option value="${r.id}" ${r.id === o.run.id ? 'selected' : ''}>run ${r.id}: ${esc(r.name)} (${esc(r.state)}${i ? '' : ', the last'})</option>`).join('')}</select>` : `<code>${esc(o.run.name)}</code>${o.run.last ? ' (the last finished)' : ''}`;
  return `what each path matches in run ${pick}, ${runOutM.remote ? '<b>in its directory on the machine</b>' : '<b>in its files copied back</b>'}${runOutM.busy ? ' <span class="pulse">…</span>' : ''}
    <button class="small" data-omremote title="${runOutM.remote ? 'what was copied back of it (a path changed after the run: only once it runs again)' : "list the run's directory on the machine (ssh): what a new path would copy back"}">${runOutM.remote ? 'show the files copied back' : 'look on the machine'}</button>`;
}
// the files a job script (and the run's files) write, as suggestions of an output's path: [path, where, line]: each
// shipyard_capture -f FILE and each redirect (> >> 2> 2>> &> FILE), relative to the run's directory: the directory
// the script is in then put before it, as its cd lines have it (cd {point_dir}, cd out, cd ..; a subshell's ( … ) its
// own: after it as before); not /dev/…, a shell variable's or an absolute path, nor after a cd to one (not known)
function scriptOutPaths(f) {
  const out = [], srcs = [...(f.scripts && typeof f.scripts === 'object' ? Object.entries(f.scripts).map(([k, t]) => [t, `the job script${Object.keys(f.scripts).length > 1 ? ` (${k})` : ''}`]) : [[f.script, 'the job script']]),
    ...(f.files || []).filter(x => x.name && x.text).map(x => [x.text, `file ${x.name}`])];
  const unq = x => x.replace(/^(["'])(.*)\1$/, '$2');
  // a path as the run's directory has it ('' the directory itself), of p written in dir (null: not known)
  const at = (dir, p) => {
    p = unq(p);
    if (/^(?:\{run_dir\}|\$\{?RUN_DIR\}?)(?:\/|$)/.test(p)) [dir, p] = ['', p.replace(/^[^/]*\/*/, '')];
    else if (/^\{point_dir\}(?:\/|$)/.test(p)) [dir, p] = ['{point_dir}', p.replace(/^[^/]*\/*/, '')];
    else if (dir === null || /^[/~]|\$/.test(p)) return null;
    const parts = dir ? dir.split('/') : [];
    for (const x of p.split('/')) {
      if (x === '' || x === '.') continue;
      if (x !== '..') parts.push(x);
      else if (!parts.length || parts[parts.length - 1] === '{point_dir}') return null;  // (above the run's directory, or the point's: not known)
      else parts.pop();
    }
    return parts.join('/');
  };
  const take = (dir, p, where, how, n, cd) => {
    const q = at(dir, p);
    if (!q || /^\d+$/.test(unq(p)) || /^\/dev\//.test(unq(p)) || out.some(([x]) => x === q)) return;  // (a number: [ a > 1 ])
    out.push([q, `${how}: ${where}`, `line ${n + 1}${cd && dir ? ` (after ${cd.text}, line ${cd.n + 1})` : ''}`]);
  };
  for (const [text, where] of srcs) {
    const ls = String(text || '').split('\n');
    let dir = '', cd = null;
    const stack = [];
    for (let n = 0; n < ls.length; n++) {
      const n0 = n;
      let l = ls[n];
      while (/\\$/.test(l) && n + 1 < ls.length) l = l.slice(0, -1) + ' ' + ls[++n];  // (a line going on: one command)
      const qs = [];  // (quoted texts: not split, no comment in them)
      l = l.replace(/"(?:[^"\\]|\\.)*"|'[^']*'/g, m => `\x00${qs.push(m) - 1}\x00`).replace(/(^|\s)#.*$/, '$1');
      const back = x => x.replace(/\x00(\d+)\x00/g, (m, i) => qs[+i]);
      for (const seg of l.split(/(\(|\)|;|&&|\|\||\|)/)) {
        if (seg === '(') { stack.push([dir, cd]); continue; }
        if (seg === ')') { if (stack.length) [dir, cd] = stack.pop(); continue; }
        const m = /^\s*(?:(?:then|do|else|time|!)\s+)*(\S+)\s*(.*)$/.exec(seg);  // (a command: its name, the rest; quoted texts still masked)
        if (!m) continue;
        const ts = (m[2].match(/\S+/g) || []).map(back);
        if (m[1] === 'cd') {
          const t = ts.filter(x => !/^-[LPe@]+$/.test(x))[0];
          dir = t === undefined || t === '-' ? null : at(dir, t);
          cd = {text: back(`cd ${m[2].trim()}`), n: n0};
          continue;
        }
        let rest = seg;
        if (m[1] === 'shipyard_capture') {
          let i = 0;
          for (; i < ts.length && ts[i] !== '--'; i++) {
            if (/^--file=/.test(ts[i])) take(dir, ts[i].slice(7), where, 'shipyard_capture -f', n0, cd);
            else if (/^(?:--file|-[oebatu]*f)$/.test(ts[i]) && ts[i + 1]) take(dir, ts[++i], where, 'shipyard_capture -f', n0, cd);
          }
          rest = (m[2].match(/\S+/g) || []).slice(i + 1).join(' ');  // (the command's own redirects)
        }
        for (const r of rest.matchAll(/(?:^|[^<>&=\-\w$])(?:&|[12])?>>?(?![&>(=|])\s*([^\s;&|<>()'"]+)/g))
          take(dir, back(r[1]), where, 'redirects', n0, cd);
      }
    }
  }
  const rank = g => (g.startsWith('shipyard') ? 0 : 2) + (g.includes(': the job script') ? 0 : 1);
  return out.sort((a, b) => rank(a[1]) - rank(b[1]) || (a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0));  // (a group's together: shipyard_capture first, the job script's first)
}
function outMatchHtml(o) {
  const out = runOutM.study === app.runSel ? runOutM.out : null, n = (o.name || '').trim() || (o.path || '').trim();
  if (!out || !out.run || !(o.path || '').trim()) return '';
  if (out.errors && out.errors[n]) return `<span class="bad">${esc(out.errors[n])}</span>`;
  const ms = (out.matches || {})[n];
  if (!ms) return '';
  if (!ms.length) return `<span class="warn">⚠ matches no file ${runOutM.remote ? 'in its directory on the machine' : 'copied back'}${runOutM.remote ? '' : ' (a path changed after the run: try “look on the machine”)'}</span>`;
  const big = ms.filter(m => m.size >= out.big), total = ms.reduce((a, m) => a + m.size, 0);
  const one = m => `<code${m.size >= out.big ? ' class="warn"' : ''} title="${fmtBytes(m.size)}">${esc(m.name)}</code>`;
  return `${ms.length} file${ms.length > 1 ? 's' : ''}${ms.length > 1 ? ` (${fmtBytes(total)})` : ''}: ${ms.slice(0, 8).map(one).join(' ')}${ms.length > 8 ? ` … and ${ms.length - 8} more` : ''}
    ${big.length ? `<div class="warn">⚠ ${big.length > 1 ? `${big.length} files of` : ''} ${big.map(m => `<code>${esc(m.name)}</code> ${fmtBytes(m.size)}`).slice(0, 3).join(', ')}${big.length > 3 ? ' …' : ''}: copied back after every run${o.keep !== false ? ', and into results/ (in results/ unticked: not)' : ''}</div>` : ''}`;
}
$('#run-view').addEventListener('click', ev => {
  if (!ev.target.closest('[data-omremote]')) return;
  runOutM.remote = !runOutM.remote; runOutM.out = null; loadOutMatches();  // (the run picked stays, if it is there too)
});
$('#run-view').addEventListener('change', ev => {
  if (!ev.target.matches('[data-omrun]')) return;
  runOutM.run = ev.target.value || null; loadOutMatches();
});
// the files a value can be read from: stdout, stderr, each output file whose path names one file per run (out.json,
// out_{N}.json) and each file a path with wildcards (bench_out/*.csv) or a directory captured in the finished runs
// (NAME: its path in the run's directory); or, as a value's file, any path typed with wildcards (bench_out/*.csv):
// the value is read from the first, the last, the n-th or all of the files it matches (FILES_PICK, below it; also
// for an output with wildcards named as the file, as saved before)
const ppMany = o => { const p = (o.path || '').trim(), files = ((app.runPost.captured || {})[(o.name || '').trim() || p] || []).map(x => x.name);
  return /[*?[]/.test(p.replace(/\{[^{}]*\}/g, '')) || files.some(f => f !== p && !/\{/.test(p)); };  // (wildcards, or a directory)
// a value's file is a pattern: an output with wildcards or a directory, or a path with wildcards (as saved before)
const ppIsPattern = v => !!v && ((app.runPost.outputs || []).some(o => ((o.name || '').trim() || o.path.trim()) === v && ppMany(o))
  || !(app.runPost.outputs || []).some(o => ((o.name || '').trim() || o.path.trim()) === v) && /[*?[]/.test(v));
function ppFileOpts() {  // (the suggestions for a value's file: [value, group, hint])
  const opts = [['stdout', 'the run', 'what it prints'], ['stderr', 'the run', 'its errors']], cap = app.runPost.captured || {};
  for (const o of app.runPost.outputs || []) {
    const n = (o.name || '').trim() || o.path.trim(), p = o.path.trim();
    if (/\{[^{}]*\}/.test(p)) { if (!opts.some(([v]) => v === p)) opts.push([p, 'output files (Settings → Output)', `${n}: ${(p.match(/\{[^{}]*\}/g) || []).join(' ')} filled in for each run${(app.runData && (app.runData.one_run || []).length) ? ' (each point)' : ''}`]); continue; }  // (its pattern: each run's, each point's own file)
    if (!ppMany(o)) { if (!opts.some(([v]) => v === n)) opts.push([n, 'output files (Settings → Output)', n === p ? '' : p]); continue; }
    for (const x of cap[n] || []) if (!opts.some(([v]) => v === x.name)) opts.push([x.name, `the files ${n} captured`, '']);
  }
  return opts;
}
const FILES_PICK = [['first', 'first file'], ['last', 'last file'], ['nth', 'n-th file'], ['all', 'all files']];
function ppFilesPick(files, hidden) {
  const s = String(files ?? 'all'), num = /^\d+$/.test(s), v = num ? 'nth' : FILES_PICK.some(([x]) => x === s) ? s : 'all';
  return `<span class="matchsel"${hidden ? ' hidden' : ''}><select data-r="files" title="which of the files the pattern matches (in order of their names) the value is read from">${FILES_PICK.map(([x, l]) => `<option value="${x}" ${x === v ? 'selected' : ''}>${l}</option>`).join('')}</select>`
    + `<input type="number" data-r="filesnth" min="0" step="1" value="${esc(num ? s : '0')}" title="n: 0 is the first file, 1 the second, …" ${v === 'nth' ? '' : 'hidden'}></span>`;
}
function ppFileSelect(cur, attr, title) {
  const opts = [['stdout', 'stdout'], ['stderr', 'stderr']], cap = app.runPost.captured || {};
  for (const o of app.runPost.outputs || []) {
    const n = (o.name || '').trim() || o.path.trim(), p = o.path.trim(), files = (cap[n] || []).map(x => x.name);
    if (!ppMany(o)) { if (!opts.some(([v]) => v === n)) opts.push([n, n === p ? n : `${n}: ${p}`]); continue; }  // (a file another output's path captured already: listed once)
    for (const f of files) if (!opts.some(([v]) => v === f)) opts.push([f, `${n}: ${f}`]);
  }
  for (const e of (app.runPost.form || {}).extract || []) if (e.file && !opts.some(([v]) => v === e.file)) opts.push([e.file, e.file]);  // (a pattern typed)
  cur = cur || 'stdout';
  if (!opts.some(([v]) => v === cur)) opts.push([cur, cur]);  // (as saved before, or a path with wildcards: shown as it is)
  return `<select ${attr} class="mono" title="${esc(title)}">${opts.map(([v, l, off]) => `<option value="${esc(v)}" ${off ? 'disabled' : v === cur ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
}
function postHtml() {
  if (app.runSel && !app.runNew && (!app.runPost || app.runPost.name !== app.runSel)) setTimeout(loadPost, 0);  // (another study: its own)
  if (!app.runPost || app.runPost.name !== app.runSel || (app.runPost.busy && !app.runPost.form)) return '<p class="meta pulse" style="padding:8px">loading…</p>';
  if (app.runPost.error && !app.runPost.form) return `<div class="banner err" style="margin-top:8px">${esc(app.runPost.error)}</div>`;
  const f = app.runPost.form, dirty = postDirty();
  const opt = (v, cur, l) => `<option value="${v}" ${v === cur ? 'selected' : ''}>${l}</option>`;
  const exRow = (e, i) => {
    const how = PP_HOW[e.how] ? e.how : 'regex', detail = how === 'regex' ? e.regex : how === 'csv' ? e.column : e.key;
    const pick = ppIsPattern(e.file);
    // (on lines of their own, each field with its label: what it is, where it is, how it is read, which one)
    const fld = (label, html, cls = '') => `<div class="ppf${cls}"><span class="meta">${label}</span>${html}</div>`;
    const open = !!(app.runPost.exOpen || [])[i];
    return `<div class="srow ppex${open ? '' : ' closed'}" data-pprow="extract" data-files="${esc(e.files ?? 'all')}">
      <div class="pphead" data-pptog="${i}" title="${open ? 'Close' : 'Open'}"><span class="subtog">▸</span><span class="ppsum">${ppExSum(e)}</span><button class="small" data-pprm="extract" data-i="${i}">Remove</button></div>
      <div class="ppline">${fld('name', `<input type="text" data-r="name" value="${esc(e.name)}" placeholder="time" spellcheck="false" class="mono" title="its name: a column of results.csv">`, ' grow')}
      ${(c => c ? fld('of the code', c) : '')(codeSelHtml(f, e.code, 'taken from the runs of which code (all: every code\'s); the same name of each code is one column'))}
      ${fld('type', `<select data-r="type" title="the value's type">${[['float', 'number'], ['int', 'whole number'], ['str', 'text']].map(([k, l]) => opt(k, e.type || 'float', l)).join('')}</select>`)}
      ${fld('unit', comboHtml('pp-unit-' + i, e.unit || '', () => unitOpts(readPost() || f), 'unit', false, {attrs: 'data-r="unit"', full: true, title: "the unit of the number as it is read (e.g. s, µs, MFlop/s); pick one or type any"}))}
      ${fld('in the results', comboHtml('pp-show-' + i, e.show || '', () => unitOpts(readPost() || f), e.unit || 'as read', false, {attrs: 'data-r="show"', full: true, title: "the unit it is in in the results (results.csv, the tables, the plots, derived columns): the number read converted into it (MFlop/s read, GFlop/s here: × 0.001); empty: its unit as read. The same name of each code is one column when they are all in the same unit here, else one column of each unit (NAME [UNIT])"}))}
      <button class="small" data-pprm="extract" data-i="${i}">Remove</button></div>
      <div class="ppline">${fld('in the file', `<span class="ppfile">${comboHtml('pp-file-' + i, e.file || 'stdout', ppFileOpts, 'stdout, out.json, bench_out/*.csv', false, {attrs: 'data-r="file"', full: true, paths: true, title: "the file of the run it is in: stdout, stderr, an output file, one of the files an output captured, or a path in the run's directory, with wildcards (bench_out/*.csv: which of the files it matches, below) and the run's values ({N}); a file no output captures is copied back too, from the runs after saving"})}${ppFilesPick(e.files, !pick)}</span>`, ' grow')}</div>
      <div class="ppline">${fld('read as', `<select data-r="how" title="how to read it">${Object.entries(PP_HOW).map(([k, [l]]) => opt(k, how, l)).join('')}</select>`)}
      ${fld(how === 'csv' ? 'column' : how === 'json' ? 'key' : 'pattern', how === 'csv' ? comboHtml('pp-col-' + i, detail || '', () => ppColumns(i), PP_HOW[how][1], false, {attrs: 'data-r="detail"', full: true, title: PP_HOW[how][2] + ' (▾: the columns of the file, in the run shown below)', paths: true, none: 'no columns to list: the file is not in the run shown below (or not a CSV); type the column name or number'})
        : `<input type="text" data-r="detail" value="${esc(detail || '')}" placeholder="${esc(PP_HOW[how][1])}" spellcheck="false" class="mono" title="${esc(PP_HOW[how][2])}">`, ' grow')}
      ${how === 'regex' ? fld('the value is', `<select data-r="group" title="which part of the match is the value: one of the pattern's ( ) (the first, if you choose none), or the whole match">${ppGroupOpts(detail, e.group)}</select>`) : ''}</div>
      ${how === 'csv' ? `<div class="ppline">${fld('only the rows where <span class="help">(optional)</span>', `<input type="text" data-r="where" value="${esc(e.where || '')}" placeholder='solver == "cg" and Nx*Ny*Nz*Nt == {prod(lattice)}' spellcheck="false" class="mono" title="${esc(PP_WHERE)}">`, ' grow')}</div>` : ''}
      <div class="ppline">${fld('if found several times', matchHtml(e.match, e.nth, 'which one, if it is found several times (lines, rows, files)'))}</div>
      <div class="ppwarn" data-ppwarn="${i}">${ppWarnHtml(i)}</div>
      </div>`;

  };
  const dvRow = (x, i) => `<div class="srow derive" data-pprow="derive"><input type="text" data-r="name" value="${esc(x.name)}" placeholder="gflops" spellcheck="false" class="mono" title="its name: a column of results.csv">
    <span class="meta">=</span><input type="text" data-r="expr" value="${esc(x.expr)}" placeholder="flops / elapsed / 1e9" spellcheck="false" class="mono" title="as in a placeholder {…}: numbers, names, grids (16x16x8: part by part), + - * / // % **, ( ), x[0], prod, sum, len, mean, min, max (of a grid, or part by part), abs, round, int, float, sqrt, log, log2, log10, exp (prod(lattice): 16x16x8 → 2048)">
    ${comboHtml('pp-dunit-' + i, x.unit || '', () => unitOpts(readPost() || f), 'unit', false, {attrs: 'data-r="unit"', full: true, title: "the unit of what the expression gives (e.g. GFlop/s; of the values it uses as they are in the results); pick one or type any"})}
    <span class="meta">in the results</span>${comboHtml('pp-dshow-' + i, x.show || '', () => unitOpts(readPost() || f), x.unit || 'as it is', false, {attrs: 'data-r="show"', full: true, title: "the unit it is in in the results (results.csv, the tables, the plots, later derived columns): converted into it; empty: its unit. The same name of another code is one column when it is in the same unit here, else one of each unit (NAME [UNIT])"})}
    <span>${codeSelHtml(f, x.code, 'worked out for the runs of which code (every code: all runs); the same name of another code, a value taken or a derived column, is one column')}</span>
    <button class="small" data-pprm="derive" data-i="${i}">Remove</button>
    <div class="ppwarn" data-ppdwarn="${i}">${ppColHtml('derive', i)}</div></div>`;
  return `<div id="pp-editor">
    <div class="row" style="margin:8px 0"><button class="primary${app.runPost.saving ? ' busy' : ''}" data-ppsave ${dirty && !app.runPost.saving ? '' : 'disabled'}>Save</button>
      <button data-pprevert ${dirty ? '' : 'disabled'}>Revert</button>
      <span class="meta" id="pp-state">${dirty ? 'not saved yet: saving writes study.toml and takes the values anew from every finished run (results.csv)' : 'as saved'}</span></div>
    <div class="subhead">Runs <span class="help">the finished runs in the results (results.csv, summary.csv): those matching one of these (none: all), each a part of the run's name <code>MACHINE/POINT/rN</code> (e.g. <code>SOLVER=cg</code>) or a pattern of the whole name with <code>*</code> <code>?</code> (e.g. <code>*/N=32_*/r1</code>); and of those the ones ticked in the table below. The others stay in <code>runs/</code>, only not in the results</span></div>
    <div class="row"><input type="text" data-ppsel value="${esc(f.only || '')}" placeholder="all finished runs (e.g. SOLVER=cg  N=32_)" spellcheck="false" class="mono" style="flex:1"></div>
    <div class="subhead">Values from each run's files <span class="help">each a column of results.csv: a text pattern, a CSV column or a JSON key, in stdout, stderr or an output file (Settings → Output)</span><button class="small" data-ppadd="extract">+ Value</button></div>
    ${(f.extract || []).map(exRow).join('') || '<p class="meta">None yet: <b>+ Value</b>.</p>'}
    <div class="subhead">Derived columns <span class="help">worked out of a run's values, one after another: the values taken, the run's values (<code>N</code>, <code>nodes</code> …), <code>elapsed_s</code>, <code>node_hours</code>, <code>repeat</code>; e.g. <code>elapsed / N</code>, <code>mean(times)</code> of a value taken with “all”, <code>prod(lattice)</code> of a grid (<code>16x16x8</code>: 2048; its parts <code>lattice[0]</code> …); the arithmetic of placeholders <code>{…}</code></span><button class="small" data-ppadd="derive">+ Column</button></div>
    ${(f.derive || []).map(dvRow).join('') || '<p class="meta">None.</p>'}
    <div class="subhead">Repeats <span class="help">the repeats of each point combined into <code>results/summary.csv</code>: a row per machine and point, each number combined (mean: with its standard deviation, <code>NAME_std</code>), and how many repeats there were${+f.warmup > 0 ? `; the warm-up repeat${+f.warmup > 1 ? 's' : ''} (${+f.warmup > 1 ? '1–' + f.warmup : '1'}) left out (set in the form, <i>What varies</i>)` : ''}</span></div>
    <div class="row"><select data-ppcombine style="width:auto">${[['', 'not combined'], ['mean', 'mean'], ['median', 'median'], ['min', 'minimum'], ['max', 'maximum']].map(([k, l]) => opt(k, f.combine || '', l)).join('')}</select></div>
  </div>
  <div class="subhead">Live <span class="help">what the values above give, on the finished runs' copied-back files (the first 200), as you type</span><button class="small" data-pprefresh title="Again (e.g. after more runs finished)">Refresh</button></div>
  <div id="pp-live">${ppLiveHtml()}</div>`;
}
// A value taken in a line (its row closed): name, of which code, the file, what is read, unit
function ppExSum(e) {
  const how = PP_HOW[e.how] ? e.how : 'regex', d = String(how === 'regex' ? e.regex : how === 'csv' ? e.column : e.key || '');
  const what = !d ? '<span class="bad">nothing to read yet</span>' : how === 'regex' ? `<code>${esc(d)}</code>` : `${how === 'csv' ? 'column' : 'key'} <code>${esc(d)}</code>`;
  return `<b class="mono">${String(e.name || '').trim() ? esc(e.name) : '<span class="meta">&lt;unnamed&gt;</span>'}</b><span class="ppmore meta">${e.code ? ` · of ${esc(e.code)}` : ''} · ${esc(e.file || 'stdout')} · ${what}${unitsSum(e)}${e.match === 'all' ? ' · all' : ''}</span>`;
}
// its unit, and the one in the results if another: · MFlop/s → GFlop/s
function unitsSum(e) {
  const u = String(e.unit || '').trim(), sh = String(e.show || '').trim();
  return sh && sh !== u ? (u ? ` · ${esc(u)} → ${esc(sh)}` : ` · ${esc(sh)}`) : u ? ` · ${esc(u)}` : '';
}
// The names the values go by in the preview: their own, else valueN (one not named yet is tried too), each once.
function ppNames(f) {
  const seen = new Set();
  return ((f && f.extract) || []).map((e, i) => { let n = String(e.name || '').trim() || `value${i + 1}`; while (seen.has(n + '\0' + (e.code || ''))) n += `_${i + 1}`; seen.add(n + '\0' + (e.code || '')); return n; });  // (the same name of each code: one column)
}
// A row of the runs (a point of a run of several: ID.SUB), and the code whose point the file view shows: that of the
// value being written (when it reads the file shown; else the server takes the first value's of that file).
const ppRowKey = r => r.sub !== undefined && r.sub !== null ? `${r.id}.${r.sub}` : String(r.id);
function ppCode() {
  const e = app.runPost && app.runPost.form && Number.isInteger(app.runPost.focus) && (app.runPost.form.extract || [])[app.runPost.focus];
  return e && e.code && (e.file || 'stdout') === (app.runPost.file || 'stdout') ? e.code : null;
}
const ppFocusName = () => app.runPost && app.runPost.form && Number.isInteger(app.runPost.focus) ? ppNames(app.runPost.form)[app.runPost.focus] : null;
function ppHighlight(text, spans, focus) {  // (the matches marked: the part in ( ) and the match used in their own colours)
  const pts = new Set([0, text.length]);
  for (const s of spans) { pts.add(s.s); pts.add(s.e); if (s.g) { pts.add(s.g[0]); pts.add(s.g[1]); } }
  const xs = [...pts].sort((a, b) => a - b);
  let html = '';
  for (let i = 0; i + 1 < xs.length; i++) {
    const a = xs[i], b = xs[i + 1], seg = esc(text.slice(a, b));
    const inM = spans.filter(s => s.s <= a && b <= s.e && s.s < s.e);
    if (!inM.length) { html += seg; continue; }
    const g = inM.some(s => s.g && s.g[0] <= a && b <= s.g[1]), used = inM.some(s => s.used);
    const other = focus && !inM.some(s => s.name === focus);  // (another value's match: faint)
    html += `<mark class="pm${used ? ' used' : ''}${g ? ' grp' : ''}${other ? ' other' : ''}" data-pn="${esc(inM.map(s => s.name).join(' '))}" title="${esc([...new Set(inM.map(s => s.name + (s.used ? ' (used)' : '')))].join(', '))}">${seg}</mark>`;
  }
  return html;
}
// the columns a CSV value can pick: of the file it reads, in the run the live view shows
function ppColumns(i) {
  const e = ((readPost() || app.runPost.form).extract || [])[i], c = e && app.runPost.out && (app.runPost.out.columns || {})[e.file || 'stdout'];
  if (!c) return [];
  const from = `${c.rel}, run ${c.run}`;
  return c.cols.map(([n, v]) => [n, from, v ? `e.g. ${v}` : '']);
}
function ppLiveHtml() {
  const o = app.runPost && app.runPost.out;
  if (!o) return `<p class="meta${app.runPost && app.runPost.busy ? ' pulse' : ''}">${app.runPost && app.runPost.busy ? 'trying…' : ''}</p>`;
  if (o.error) return `<div class="banner err">${esc(o.error)}</div>`;
  const errNow = app.runPost.err ? `<div class="banner err" style="margin:6px 0">${esc(app.runPost.err)}</div>` : '';
  // (the values: by the key the server has them under; one without a name yet shown as <unnamed>)
  const f = app.runPost.form, keys = ppNames(f), noName = (f.extract || []).filter(e => !String(e.name || '').trim()).length;
  const vals = (f.extract || []).map((e, i) => ({e, n: keys[i], label: String(e.name || '').trim() || (noName > 1 ? `<unnamed ${(f.extract.slice(0, i + 1).filter(x => !String(x.name || '').trim()).length)}>` : '<unnamed>'), unnamed: !String(e.name || '').trim()})).filter(v => v.e.regex || v.e.column || v.e.key);
  const vLabel = v => v.unnamed ? `<span title="no name yet: give it one (in the results under that name)">${esc(v.label)}</span>` : esc(v.label);
  const pp = ppPost(f), ck = colKeys([...pp.extract, ...pp.derive]);  // (each one's column, as the server has them: NAME, or NAME [UNIT] of a name in several units)
  vals.forEach((v, j) => { v.k = ck[j]; });
  const cols = vals.filter((v, i) => vals.findIndex(w => w.k === v.k) === i);  // (the same name of each code in one unit: one column)
  const ckeys = cols.map(v => v.k), dcols = pp.derive.map((x, j) => ({x, k: ck[pp.extract.length + j]})).filter((d, j, a) => !ckeys.includes(d.k) && a.findIndex(z => z.k === d.k) === j);  // (a derived column of a value's name and unit: in its column)
  const runs = o.runs || [];
  const fs = o.file;
  const pick = `<div class="row" style="margin:6px 0">
    <select id="pp-run" style="width:auto;max-width:70%">${(app.runPost.realRuns || []).map(r => `<option value="${ppRowKey(r)}" ${fs && ppRowKey({id: fs.run, sub: fs.sub}) === ppRowKey(r) ? 'selected' : ''}>run ${r.id}: ${esc(r.target)} · ${esc(r.slug)}${r.rep > 1 ? ' · r' + r.rep : ''} (${esc(r.state)})</option>`).join('')}</select>
    ${ppFileSelect(app.runPost.file, 'id="pp-file" style="width:auto"', 'the file shown')}
    ${fs && fs.files && fs.files.length > 1 ? `<select id="pp-rel" class="mono" style="width:auto;max-width:40%" title="${fs.files.length} files match ${esc(fs.pattern)}: the one shown (✓: read by the values of this file)">${fs.files.map(x => `<option value="${esc(x)}" ${x === fs.rel ? 'selected' : ''}>${esc(x)}${(fs.used || []).includes(x) ? ' ✓' : ''}</option>`).join('')}</select><span class="meta">${fs.files.length} files match <code>${esc(fs.pattern)}</code></span>` : ''}</div>`;
  const sel = r => ppSelected(f, r.name), isIn = r => { const s = sel(r); return s.only && !s.left; };
  const inRuns = runs.filter(isIn), unticked = (f.leave_out || []).length;
  const counts = cols.map(v => [v, inRuns.filter(r => r.metrics[v.k] !== undefined || (r.derived || {})[v.k] !== undefined).length]);
  const legend = fs && fs.text !== undefined ? vals.filter(v => (v.e.file || 'stdout') === (app.runPost.file || 'stdout')).map(v => {
    const n = v.n, e = v.e, sp = fs.spans.filter(s => s.name === n), c = `<code>${vLabel(v)}</code>`, rd = (fs.reads || {})[n];
    if (rd && !rd.includes(fs.rel)) return `<span class="meta">${c}: not read from this file: ${rd.length ? `it reads ${rd.slice(0, 3).map(x => `<code>${esc(x)}</code>`).join(', ')}${rd.length > 3 ? ` and ${rd.length - 3} more` : ''}` : `<span class="bad">there is no file number ${esc(e.files)}</span> (${fs.files.length} match, from 0)`}</span>`;
    if (e.how === 'csv') { const cs = sp.filter(x => !x.head), rows = cs.length, used = cs.filter(x => x.used).length, at = cs.findIndex(x => x.used) + 1;
      const which = used === rows ? 'all used' : used === 1 ? `row ${at} used` : used ? `${used} used` : `<span class="bad">none used</span>${/^\d+$/.test(String(e.match)) ? ` (there is no row ${+e.match + 1})` : ''}`;
      return `<span class="${rows ? 'meta' : 'bad'}">${c}: ${rows ? `column ${esc(e.column)}, ${rows} row${rows > 1 ? 's' : ''}${rows > 1 || !used ? `: ${which}` : ''}` : sp.length ? 'the column is empty' : `no column ${esc(e.column)}`}</span>`; }
    return e.how && e.how !== 'regex' ? `<span class="meta">${c}: ${esc(PP_HOW[e.how][0])}</span>` : `<span class="${sp.length ? 'meta' : 'bad'}">${c}: ${sp.length ? `${sp.length}${sp.length >= 500 ? '+' : ''} match${sp.length > 1 ? 'es' : ''}` : 'no match'}</span>`;
  }).join(' · ') : '';
  const fileView = !fs ? '' : fs.text === undefined ? `<p class="meta">This run has no file <code>${esc(fs.pattern)}</code>${fs.files && fs.files.length ? '' : ' (not written, or not copied back)'}.</p>`
    : `<div class="meta" style="margin:4px 0">${legend}${fs.size > fs.text.length ? ` · the first ${fs.text.length} of ${fs.size} characters shown` : ''} <span class="pmkey"><mark class="pm">match</mark> <mark class="pm grp">( )</mark> <mark class="pm used grp">used</mark></span></div>
      ${textView(ppHighlight(fs.text, fs.spans || [], ppFocusName()), `id="pp-text" style="max-height:40vh" title="${app.runPost.pending ? 'trying what you wrote…' : ''}"`, 'pptext' + (app.runPost.pending || app.runPost.err ? ' stale' : ''))}`;
  // (a run of several points whose points all got the same value: marked, said why if its file is the same for each)
  const grp = r => `${r.id}\u0000${(r.values || {}).code || ''}`, inGrp = {};
  for (const r of runs) if (r.run_slug) (inGrp[grp(r)] = inGrp[grp(r)] || []).push(r);
  const sameAll = (r, k) => { const g = r.run_slug && inGrp[grp(r)]; return !!g && g.length > 1 && g.every(x => x.metrics[k] !== undefined && JSON.stringify(x.metrics[k]) === JSON.stringify(r.metrics[k])); };
  const sameWhy = (r, n) => { const x = (o.same_file || []).find(y => y.name === n && (!y.code || y.code === (r.values || {}).code)); return x ? `it ${x.why}` : 'do they read the same file?'; };
  const cell = (r, n, k, v, kind) => v !== undefined && !kind && sameAll(r, k) ? `<td class="num mono same" title="${esc(`the same in all ${inGrp[grp(r)].length} points of run ${r.id}: ${sameWhy(r, n)}`)}">${esc(typeof v === 'number' ? String(+v.toPrecision(8)) : Array.isArray(v) ? JSON.stringify(v) : String(v))} ⚠</td>` : v === undefined ? `<td class="num nf" title="${esc((r.problems || []).filter(p => p.startsWith(n + ':')).join('\n') || 'not found')}">—</td>` : `<td class="num mono">${esc(typeof v === 'number' ? String(+v.toPrecision(8)) : Array.isArray(v) ? JSON.stringify(v) : String(v))}</td>`;
  const allIn = runs.every(r => !sel(r).only || isIn(r));
  const table = runs.length ? `<div class="meta" style="margin-top:8px">${o.total > runs.length ? `the first ${runs.length} of ${o.total} finished runs` : `${runs.length} run${runs.length !== 1 ? 's' : ''}`}${o.target ? ` on <b>${esc(o.target)}</b>` : ''}${o.warmup ? ` (${repsText()}) ${repsHtml(o.warmup)}` : ''}${o.outdated ? ' ' + oldHtml(o.outdated) : ''} · <b>${inRuns.length} in the results</b>${unticked ? ` · ${unticked} unticked <button class="small" data-ppall>tick all again</button>` : ''}${counts.length ? ' · found: ' + counts.map(([v, k]) => `<span class="${k < inRuns.length ? 'bad' : ''}"><code>${vLabel(v)}</code> in ${k} of ${inRuns.length}</span>`).join(', ') : ''}</div>
    <div class="wrap" style="max-height:40vh;overflow:auto"><table class="runs"><tr><th><input type="checkbox" data-ppinall ${allIn ? 'checked' : ''} title="all the runs shown in the results, or none"></th><th>run</th><th>${targetFilter('data-ppfilter', o.targets || {}, o.target || '', 'machine')}</th><th>point</th><th>rep</th>${cols.map(v => `<th class="num" title="${esc(v.k)}">${vLabel(v)}${showUnit(v.e) ? `<br><span class="meta">${esc(showUnit(v.e))}</span>` : ''}</th>`).join('')}${dcols.map(d => `<th class="num" title="derived: ${esc(d.k)}">${esc(d.x.name)}${showUnit(d.x) ? `<br><span class="meta">${esc(showUnit(d.x))}</span>` : ''}</th>`).join('')}</tr>
    ${runs.map(r => { const s = sel(r); return `<tr data-pprun="${ppRowKey(r)}" class="${fs && ppRowKey({id: fs.run, sub: fs.sub}) === ppRowKey(r) ? 'sel' : ''}" style="cursor:pointer${isIn(r) ? '' : ';opacity:.45'}" title="${esc((r.problems || []).join('\n'))}"><td><input type="checkbox" data-ppin="${esc(r.name)}" ${isIn(r) ? 'checked' : ''} ${s.only ? '' : 'disabled'} title="${s.only ? 'in the results (untick: left out)' : 'does not match the runs above: not in the results'}"></td><td>${r.id}</td><td>${esc(r.target)}</td><td class="mono">${esc(r.slug)}</td><td data-sort="${r.rep}" style="white-space:nowrap">${r.rep}${warmBadge(r)}${(r.outdated || []).length ? ' ' + oldBadge(r.id, r.outdated) : ''}</td>${cols.map(v => r.metrics[v.k] === undefined && r.derived && r.derived[v.k] !== undefined ? cell(r, v.n, v.k, r.derived[v.k], 'derived') : cell(r, v.n, v.k, r.metrics[v.k])).join('')}${dcols.map(d => cell(r, d.x.name, d.k, r.derived[d.k], 'derived')).join('')}</tr>`; }).join('')}</table></div>` : '';
  // (no runs shown: none finished yet, or outdated ones (or warm-up ones) left out: the boxes, to show them)
  const none = runs.length || o.error ? '' : `<div class="meta" style="margin:0 0 6px">No ${o.outdated && !app.runOld ? 'current ' : ''}finished runs${o.target ? ` on <b>${esc(o.target)}</b>` : ''}${o.warmup ? ` (${repsText()}) ${repsHtml(o.warmup)}` : ''}${o.outdated ? ' ' + oldHtml(o.outdated) : ''}${o.outdated || o.warmup ? '' : ' yet: the values are tried on their copied-back files once runs have finished'}</div>`;
  const probs = [...new Set(runs.flatMap(r => r.problems || []))];
  const sum = o.summary && o.summary.length > 1 ? `<div class="subhead">summary.csv <span class="help">the repeats combined (${esc(f.combine)})</span></div><div class="wrap" style="max-height:30vh;overflow:auto"><table class="runs">${o.summary.map((row, i) => `<tr>${row.map(c => i ? `<td class="mono">${esc(c)}</td>` : `<th>${esc(c)}</th>`).join('')}</tr>`).join('')}</table></div>` : '';
  return errNow + (runs.length ? pick : '') + none + fileView + table + (probs.length ? `<div class="banner warn" style="margin-top:6px">${itemsHtml(probs, esc, 8)}</div>` : '') + sum;
}
function readPost() {
  const ed = $('#pp-editor');
  if (!ed || !app.runPost || !app.runPost.form) return app.runPost && app.runPost.form;
  const rows = k => [...ed.querySelectorAll(`[data-pprow="${k}"]`)], val = (r, k) => { const e = r.querySelector(`[data-r="${k}"]`); return e ? e.value : ''; };
  const extract = rows('extract').map(r => { const how = val(r, 'how') || 'regex', d = val(r, 'detail');
    return {name: val(r, 'name').trim(), file: val(r, 'file').trim() || 'stdout', how, regex: how === 'regex' ? d : '', column: how === 'csv' ? d.trim() : '', key: how === 'json' ? d.trim() : '', type: val(r, 'type') || 'float', match: matchOf(val(r, 'match'), val(r, 'nth')), unit: val(r, 'unit').trim(), show: val(r, 'show').trim(),
      files: ppIsPattern(val(r, 'file').trim()) ? (val(r, 'files') === 'nth' ? String(Math.max(0, parseInt(val(r, 'filesnth'), 10) || 0)) : val(r, 'files')) : 'all',
      group: how === 'regex' && val(r, 'group') !== (rxGroups(d).length ? '1' : '0') ? val(r, 'group') : '', code: val(r, 'code'), where: how === 'csv' ? val(r, 'where').trim() : ''}; });
  const derive = rows('derive').map(r => ({name: val(r, 'name').trim(), expr: val(r, 'expr').trim(), unit: val(r, 'unit').trim(), show: val(r, 'show').trim(), code: val(r, 'code')}));
  const c = ed.querySelector('[data-ppcombine]');
  const sel = ed.querySelector('[data-ppsel]');
  return {extract, derive, combine: c ? c.value : app.runPost.form.combine, only: sel ? sel.value : app.runPost.form.only || '', leave_out: app.runPost.form.leave_out || [], codes: app.runPost.form.codes || []};
}
function schedulePostPreview(ms = 350) { clearTimeout(app.runPost.timer); app.runPost.pending = true; app.runPost.timer = setTimeout(loadPostPreview, ms); }
async function loadPostPreview() {
  if (!app.runPost || !app.runPost.form || app.runPost.name !== app.runSel) return;
  const seq = ++app.runPost.seq;
  if (ppCode() !== app.runPost.sentCode && app.runPost.run) app.runPost.run = String(app.runPost.run).split('.')[0];  // (a value of another code: its point of the run)
  app.runPost.sentCode = ppCode();
  app.runPost.busy = true;
  const heads = [...new Set(app.runPost.form.extract.filter(e => e.how === 'csv').map(e => e.file || 'stdout'))];  // (their columns: for ▾)
  const post = {...ppPost(app.runPost.form), combine: app.runPost.form.combine, only: app.runPost.form.only || '', leave_out: app.runPost.form.leave_out || []};
  let out;
  try { out = await api(`/api/study/${encodeURIComponent(app.runSel)}/process`, {post, run: app.runPost.run || null, file: app.runPost.file, code: ppCode(), rel: app.runPost.rel || null, heads, trial: trialArg(), target: app.runPost.target || null, reps: repsArg(), outdated: app.runOld}); }
  catch (e) { out = {error: e.message}; }
  if (seq !== app.runPost.seq) return;  // (a newer one is under way)
  app.runPost.busy = false; app.runPost.pending = false;
  if (out.error && app.runPost.out && !app.runPost.out.error) app.runPost.err = out.error;  // (the last good result stays, faint)
  else { app.runPost.err = null; app.runPost.out = out; }
  if (out.runs) app.runPost.realRuns = out.runs.map(r => ({id: r.id, sub: r.sub, target: r.target, slug: r.slug, rep: r.rep, state: r.state}));
  updatePostLive();
}
// The file view follows the value being written: to its match (the one used, else the first) when that is out of
// sight, and otherwise stays where it is (also while the pattern matches nothing, half written).
function ppReveal(pre, m) {
  const pr = pre.getBoundingClientRect(), mr = m.getBoundingClientRect();
  if (mr.top < pr.top || mr.bottom > pr.bottom) pre.scrollTop += mr.top - pr.top - pre.clientHeight / 3;
  if (mr.left < pr.left || mr.right > pr.right) pre.scrollLeft += mr.left - pr.left - 40;
}
function updatePostLive() {
  const l = $('#pp-live'); if (!l) return;
  const pre0 = $('#pp-text'), fs = app.runPost.out && app.runPost.out.file, shown = fs ? `${fs.run}|${fs.name}` : '';
  const keep = pre0 && app.runPost.shown === shown ? [pre0.scrollTop, pre0.scrollLeft] : null;
  l.innerHTML = ppLiveHtml();
  const pre = $('#pp-text');
  if (pre) {
    app.runPost.shown = shown;
    if (keep) [pre.scrollTop, pre.scrollLeft] = keep;
    const n = ppFocusName(), sel = n ? `mark[data-pn~="${CSS.escape(n)}"]` : 'mark';
    const m = n || !keep ? pre.querySelector(sel + '.used') || pre.querySelector(sel) : null;
    if (m) ppReveal(pre, m);
  }
  document.querySelectorAll('#pp-editor [data-ppwarn]').forEach(w => { const h = ppWarnHtml(+w.dataset.ppwarn); if (w.innerHTML !== h) w.innerHTML = h; });
  document.querySelectorAll('#pp-editor [data-ppdwarn]').forEach(w => { const h = ppColHtml('derive', +w.dataset.ppdwarn); if (w.innerHTML !== h) w.innerHTML = h; });
  const st = $('#pp-state'), dirty = postDirty();
  if (st) st.textContent = dirty ? 'not saved yet: saving writes study.toml and takes the values anew from every finished run (results.csv)' : 'as saved';
  const sv = $('[data-ppsave]'), rv = $('[data-pprevert]');
  if (sv) sv.disabled = !dirty || app.runPost.saving; if (rv) rv.disabled = !dirty;
}
// a value each point of a run reads from the same file (values in one run: a path without {NAME}): said at the value,
// with the output files whose paths have it (a click: that path)
function ppSameFile(i) {
  const f = app.runPost && app.runPost.form, o = app.runPost && app.runPost.out, e = f && f.extract[i];
  if (!e || !o || !o.same_file) return null;
  const n = ppNames(f)[i];
  return o.same_file.find(x => x.name === n && (x.code || '') === (e.code || '')) || null;
}
// A value's unit (as the server's unit_scale): [its kind, its size in the kind's unit]; null: not one known
const UNIT_PREFIX = {'': 1, k: 1e3, K: 1e3, M: 1e6, G: 1e9, T: 1e12, P: 1e15, E: 1e18, m: 1e-3, u: 1e-6, 'µ': 1e-6, 'μ': 1e-6, n: 1e-9, p: 1e-12, f: 1e-15, Ki: 2 ** 10, Mi: 2 ** 20, Gi: 2 ** 30, Ti: 2 ** 40, Pi: 2 ** 50};
const UNIT_BASE = {s: ['s', 1], sec: ['s', 1], min: ['s', 60], h: ['s', 3600], B: ['B', 1], byte: ['B', 1], bytes: ['B', 1], bit: ['bit', 1], b: ['bit', 1],
  Flop: ['flop', 1], flop: ['flop', 1], FLOP: ['flop', 1], Flops: ['flop/s', 1], flops: ['flop/s', 1], FLOPS: ['flop/s', 1], Hz: ['Hz', 1]};
function unitScale(u) {
  u = String(u || '').trim().replace(/ /g, '');
  if ((u.match(/\//g) || []).length === 1) {
    const [a, b] = u.split('/'), x = unitScale(a) || (/^[A-Za-z_]+$/.test(a) ? [a, 1] : null), y = unitScale(b);
    return x && y ? [`${x[0]}/${y[0]}`, x[1] / y[1]] : null;
  }
  for (const base of Object.keys(UNIT_BASE).sort((a, b) => b.length - a.length))
    if (u.endsWith(base) && u.slice(0, u.length - base.length) in UNIT_PREFIX) return [UNIT_BASE[base][0], UNIT_PREFIX[u.slice(0, u.length - base.length)] * UNIT_BASE[base][1]];
  return null;
}
function unitFactor(src, dst) {  // (a value in src × this: in dst; 1: the same or one none; null: it cannot be)
  src = String(src || '').trim(); dst = String(dst || '').trim();
  if (!src || !dst || src === dst) return 1;
  const a = unitScale(src), b = unitScale(dst);
  return a && b && a[0] === b[0] ? a[1] / b[1] : null;
}
// (as the server: show_unit, column_keys, split_names) the unit in the results: show, else unit; the column of each:
// its name, or of a name in several units in the results NAME [UNIT]; {name: {unit: [codes ('' every code)]}} of those
const showUnit = x => String((x && (x.show || x.unit)) || '').trim();
function colKeys(xs) {
  const sh = {};
  for (const x of xs) (sh[x.name] = sh[x.name] || new Set()).add(showUnit(x));
  return xs.map(x => sh[x.name].size > 1 && showUnit(x) ? `${x.name} [${showUnit(x)}]` : x.name);
}
function splitNames(xs) {
  const out = {};
  for (const x of xs) { const u = showUnit(x); ((out[x.name] = out[x.name] || {})[u] = out[x.name][u] || []).push(x.code || ''); }
  return Object.fromEntries(Object.entries(out).filter(([, us]) => Object.keys(us).length > 1));
}
const unitsText = (n, us) => Object.entries(us).map(([u, cs]) => `<code>${esc(u ? `${n} [${u}]` : n)}</code> (${cs.map(c => esc(c || 'every code')).join(', ')})`).join(', ');
const exprNames = ex => [...new Set((String(ex || '').match(/\b[A-Za-z_]\w*\b(?!\s*\()/g) || []))];
// a value taken or a derived column of a name an earlier one has too (as the server's check_columns): of another code,
// one column if in the same unit in the results, else one of each unit (a click: all in one unit); of the same code or
// of every code: an error. Its unit not convertible into the one in the results, a derived column using a name in
// several units: an error
function ppColHtml(kind, i) {
  const f = app.runPost.form || {}, all = [...(f.extract || []).map(x => ['value taken', x]), ...(f.derive || []).map(x => ['derived column', x])];
  const at = (kind === 'derive' ? (f.extract || []).length : 0) + i, [, e] = all[at] || [], n = e && String(e.name || '').trim();
  if (!n) return '';
  const same = all.filter(([, x]) => String(x.name || '').trim() === n), of = x => x.code ? ` of ${esc(x.code)}` : ' of every code';
  const clash = all.slice(0, at).find(([, x]) => String(x.name || '').trim() === n && (!e.code || !x.code || x.code === e.code));
  if (clash) return `<div class="banner err" style="margin:0"><code>${esc(n)}</code> twice: the ${clash[0]} <code>${esc(n)}</code>${of(clash[1])} has the name too. A name is one column of values taken and derived columns each of another code (choose the code), or of one of every code alone</div>`;
  const u = String(e.unit || '').trim(), sh = String(e.show || '').trim(), k = e.type === 'str' ? 1 : unitFactor(u, sh);
  if (k === null) return `<div class="banner err" style="margin:0"><code>${esc(n)}</code>${of(e)} in ${esc(u)} cannot be in ${esc(sh)} in the results: not the same kind of unit (s, ms, µs, min, h; GB/s, MiB/s; GFlop/s …), or one not known</div>`;
  const conv = u && sh && sh !== u && e.type !== 'str' ? `the number ${kind === 'derive' ? 'it gives' : 'read'} (in ${esc(u)}) × ${esc(String(+k.toPrecision(12)))} in the results` : '';
  const cols = [...(f.extract || []), ...(f.derive || [])].filter(x => String(x.name || '').trim()).map(x => ({...x, name: String(x.name).trim(), src: x}));
  let bad = '';
  if (kind === 'derive') {  // (a name it uses in several units, of the runs it is of)
    const mine = m => cols.filter(x => x.name === m && x.src !== e && (!e.code || !x.code || x.code === e.code));
    const n2 = exprNames(e.expr).find(m => splitNames(mine(m))[m]);
    if (n2) { const us = splitNames(mine(n2))[n2];
      bad = `<div class="banner err" style="margin:0">It uses <code>${esc(n2)}</code>, which is in ${Object.keys(us).length} units in the results: ${unitsText(n2, us)}; it would work with numbers of different units. Give <code>${esc(n2)}</code> one unit in the results${ppOneUnitBtns(n2)}, or make this column of one code</div>`; }
  }
  const others = same.filter(([, x]) => x !== e), us = splitNames(cols.filter(x => x.name === n))[n];
  if (us) return bad + `<div class="meta"><code>${esc(n)}</code> is in ${Object.keys(us).length} units in the results, so ${Object.keys(us).length} columns: ${unitsText(n, us)}${conv ? `; ${conv}` : ''}. A run has its code's, the others “-”. One column:${ppOneUnitBtns(n) || ' give them one unit in the results (none converts all: not the same kind)'}</div>`;
  const note = others.length && (kind === 'derive' || same[0][1] !== e) ? `One column with ${others.map(([w, x]) => `the ${w} <code>${esc(n)}</code>${of(x)}`).join(', ')}${showUnit(e) ? ` (in ${esc(showUnit(e))})` : ''}` : '';
  return bad + (note || conv ? `<div class="meta">${[note, conv].filter(Boolean).join('; ')}</div>` : '');
}
// buttons putting each value taken and derived column of a name in one unit in the results: those all can be in
function ppOneUnitBtns(n) {
  const f = app.runPost.form || {}, xs = [...(f.extract || []), ...(f.derive || [])].filter(x => String(x.name || '').trim() === n && x.type !== 'str');
  const cand = [...new Set(xs.flatMap(x => [showUnit(x), String(x.unit || '').trim()]).filter(Boolean))];
  const ok = cand.filter(c => xs.every(x => (String(x.unit || '').trim() || showUnit(x)) && unitFactor(String(x.unit || '').trim() || showUnit(x), c) !== null));
  return ok.map(c => ` <button class="small" data-ppshow="${esc(n)}" data-u="${esc(c)}" title="each ${esc(n)} in ${esc(c)} in the results (converted); then Save">all in ${esc(c)}</button>`).join('');
}
function ppWarnHtml(i) {
  return ppColHtml('extract', i) + ppSameHtml(i);
}
function ppSameHtml(i) {
  const x = ppSameFile(i);
  if (!x) return '';
  const miss = (x.why.match(/no \{(\w+)\}/) || [])[1];
  // (the output files whose path has {NAME}: the one whose path is the value's with * for it first, alone if there is one)
  const all = (app.runPost.outputs || []).map(o => o.path.trim()).filter(p => miss && p.includes(`{${miss}}`));
  const like = all.filter(p => p.replace(/\{[^{}]*\}/g, '*') === x.pattern.replace(/\{[^{}]*\}/g, '*')), outs = like.length ? like : all;
  return `<div class="banner warn" style="margin:0">Each point of a run gets the same value: it ${esc(x.why)}.${outs.length ? `<div style="margin-top:4px">${like.length ? 'Read instead' : `Output files with {${esc(miss)}} in their path`}: ${outs.map(p => `<a class="phchip" data-ppusefile="${esc(p)}" data-i="${i}" title="read each point's own file: ${esc(p)}, {${esc(miss)}} filled in"><code>${esc(p)}</code></a>`).join(' ')}</div>` : ''}</div>`;
}
function rerenderPost() { const p = $('#pp'); if (p) p.innerHTML = postHtml(); }
$('#run-view').addEventListener('input', ev => {
  const t = ev.target;
  if (!app.runPost || !t.closest('#pp')) return;
  if (t.closest('#pp-editor')) {
    if (t.matches('[data-r=file]')) { const m = t.closest('.ppfile').querySelector('.matchsel'); if (m) m.hidden = !ppIsPattern(t.value.trim()); }
    const gsel = t.matches('[data-r=detail]') && t.closest('[data-pprow]').querySelector('[data-r=group]');
    if (gsel) { const i = [...$('#pp-editor').querySelectorAll('[data-pprow="extract"]')].indexOf(t.closest('[data-pprow]')), was = (app.runPost.form.extract[i] || {}).group; gsel.innerHTML = ppGroupOpts(t.value, was); }
    ppFocus(t); app.runPost.form = readPost(); app.runPost.pending = true; updatePostLive(); schedulePostPreview();
  }
});
function ppFocus(t) {  // (the value whose row is being written: the file view shows its file and follows its match)
  const row = t.closest('[data-pprow="extract"]');
  if (!row) return;
  app.runPost.focus = [...$('#pp-editor').querySelectorAll('[data-pprow="extract"]')].indexOf(row);
  const fsel = row.querySelector('[data-r="file"]'), file = fsel ? fsel.value.trim() || 'stdout' : null;
  const fileNew = file && file !== (app.runPost.file || 'stdout');
  if (fileNew) { app.runPost.file = file; const ps = $('#pp-file'); if (ps) ps.value = file; }
  if (fileNew || ppCode() !== app.runPost.sentCode) { app.runPost.rel = null; schedulePostPreview(50); }  // (a value of another code: a point of its code)
}
$('#run-view').addEventListener('focusin', ev => {
  if (!app.runPost || !ev.target.closest('#pp-editor')) return;
  ppFocus(ev.target);
  updatePostLive();  // (its matches stand out)
  const pre = $('#pp-text'), n = ppFocusName(), m = pre && n && (pre.querySelector(`mark.used[data-pn~="${CSS.escape(n)}"]`) || pre.querySelector(`mark[data-pn~="${CSS.escape(n)}"]`));
  if (m) ppReveal(pre, m);
});
$('#run-view').addEventListener('change', ev => {
  const t = ev.target;
  if (!app.runPost || !t.closest('#pp')) return;
  if (t.id === 'pp-run') { app.runPost.run = t.value; app.runPost.rel = null; return loadPostPreview(); }
  if (t.id === 'pp-file') { app.runPost.file = t.value; app.runPost.rel = null; return loadPostPreview(); }
  if (t.matches('[data-ppfilter]')) { app.runPost.target = t.value; app.runPost.rel = null; return loadPostPreview(); }
  if (t.id === 'pp-rel') { app.runPost.rel = t.value; return loadPostPreview(); }
  if (t.matches('[data-ppin], [data-ppinall]')) {  // (a run ticked or unticked: in the results or not)
    const f = app.runPost.form, names = t.matches('[data-ppin]') ? [t.dataset.ppin] : ((app.runPost.out || {}).runs || []).filter(r => r.id && ppSelected(f, r.name).only).map(r => r.name);
    const left = new Set(f.leave_out || []);
    names.forEach(n => t.checked ? left.delete(n) : left.add(n));
    f.leave_out = [...left]; updatePostLive(); return schedulePostPreview(100);
  }
  if (t.closest('#pp-editor')) { ppFocus(t); app.runPost.form = readPost(); app.runPost.pending = true; if (t.matches('[data-r=how]')) rerenderPost(); else updatePostLive(); schedulePostPreview(100); }
});
$('#run-view').addEventListener('click', async ev => {
  const t = ev.target;
  if (!app.runPost || !t.closest('#pp') || t.matches('input[type=checkbox]')) return;
  if (t.closest('[data-ppall]')) { app.runPost.form.leave_out = []; updatePostLive(); return schedulePostPreview(100); }
  const uf = t.closest('[data-ppusefile]');
  if (uf) {  // (each point's own file: the path of an output with {NAME})
    const inp = $('#pp-editor').querySelectorAll('[data-pprow="extract"]')[+uf.dataset.i]?.querySelector('[data-r="file"]');
    if (inp) { inp.value = uf.dataset.ppusefile; inp.dispatchEvent(new Event('input', {bubbles: true})); }
    return;
  }
  const one = t.closest('[data-ppshow]');
  if (one) {  // (each of the name in this unit in the results: as read when that is its unit)
    app.runPost.form = readPost();
    for (const x of [...app.runPost.form.extract, ...app.runPost.form.derive]) if (String(x.name || '').trim() === one.dataset.ppshow && x.type !== 'str') x.show = String(x.unit || '').trim() === one.dataset.u ? '' : one.dataset.u;
    rerenderPost(); return schedulePostPreview(100);
  }
  const add = t.closest('[data-ppadd]'), rm = t.closest('[data-pprm]'), row = t.closest('[data-pprun]'), tog = !rm && t.closest('[data-pptog]');
  if (tog) {  // (a value taken: opened, its file shown; or closed, its line as it is now)
    const i = +tog.dataset.pptog, r = tog.closest('.srow.ppex'), op = app.runPost.exOpen = app.runPost.exOpen || [];
    op[i] = r.classList.toggle('closed') ? false : true;
    tog.title = op[i] ? 'Close' : 'Open';
    app.runPost.form = readPost(); tog.querySelector('.ppsum').innerHTML = ppExSum(app.runPost.form.extract[i] || {});
    if (op[i]) { const inp = r.querySelector('[data-r="name"]'); if (inp) ppFocus(inp); }
    return;
  }
  if (add || rm) {
    app.runPost.form = readPost();
    const k = (add || rm).dataset[add ? 'ppadd' : 'pprm'], op = app.runPost.exOpen = app.runPost.exOpen || [];
    if (k === 'extract') { if (add) op[app.runPost.form.extract.length] = true; else op.splice(+rm.dataset.i, 1); }
    if (add) app.runPost.form[k] = [...app.runPost.form[k], k === 'extract' ? {name: '', file: app.runPost.file || 'stdout', how: 'regex', regex: '', column: '', key: '', type: 'float', match: 'last', group: '', where: '', unit: '', show: ''} : {name: '', expr: '', unit: '', show: ''}];
    else app.runPost.form[k] = app.runPost.form[k].filter((_, i) => i !== +rm.dataset.i);
    rerenderPost(); return schedulePostPreview(100);
  }
  if (row && parseInt(row.dataset.pprun, 10)) { app.runPost.run = row.dataset.pprun; return loadPostPreview(); }
  if (t.closest('[data-pprefresh]')) return loadPostPreview();
  if (t.closest('[data-pprevert]')) { app.runPost.form = {...JSON.parse(app.runPost.orig), codes: app.runPost.form.codes}; app.runPost.exOpen = []; rerenderPost(); return schedulePostPreview(100); }
  if (t.closest('[data-ppsave]')) {
    app.runPost.form = readPost();
    const unnamed = app.runPost.form.extract.findIndex(e => !e.name && (e.regex || e.column || e.key));
    if (unnamed >= 0) {  // (shown as <unnamed> while being tried; results.csv needs its column's name)
      if (!(app.runPost.exOpen || [])[unnamed]) { (app.runPost.exOpen = app.runPost.exOpen || [])[unnamed] = true; rerenderPost(); }
      const inp = document.querySelectorAll('#pp-editor [data-pprow="extract"]')[unnamed]?.querySelector('[data-r="name"]');
      if (inp) { inp.classList.add('invalid'); inp.addEventListener('input', () => inp.classList.toggle('invalid', false), {once: true}); inp.focus(); }
      return toast('Give the value a name first: its column in results.csv (it shows as <unnamed> until then)', 6000);
    }
    app.runPost.saving = true; rerenderPost();
    try {
      await api(`/api/study/${encodeURIComponent(app.runSel)}/post`, {post: app.runPost.form});
      app.runPost.orig = ppKey(app.runPost.form); toast('Saved: results.csv written anew'); app.runFormFor = undefined;
    } catch (e) { toast(e.message, 8000); }
    app.runPost.saving = false; rerenderPost(); loadPostPreview(); loadRun(true);
  }
});

// --- the study's Plot tab: plots of the values Post-process gives (as edited there, saved or not), drawn here; each
// downloaded on request (SVG, PNG, its data, a matplotlib script), saved into study.toml ([[plot]]) ----------------
const PLOT_PAL = {light: ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647'],
  dark: ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef', '#eb6263']};
const PLOT_INK = {light: {bg: '#ffffff', ink: '#191919', muted: '#666666', grid: '#e7e7e7', axis: '#c2c2c2'},
  dark: {bg: '#1f1f22', ink: '#efefef', muted: '#9c9c9c', grid: '#303030', axis: '#474747'}};
const PLOT_MARKS = ['circle', 'square', 'triangle', 'diamond', 'down', 'cross'];
// a line's look: its line (solid, dashed, dotted, dashdot, none) and marker (a shape, none); per line over the plot's
// lines and markers (line_styles, marker_styles); a function's its own
const PLOT_LS = [['solid', '━ solid'], ['dashed', '╍ dashed'], ['dotted', '┈ dotted'], ['dashdot', '─·─ dash-dot'], ['none', 'no line']];
const PLOT_MS = [['circle', '● circle'], ['square', '■ square'], ['triangle', '▲ triangle'], ['diamond', '◆ diamond'], ['down', '▼ down'], ['cross', '✕ cross'], ['none', 'no marker']];
const PLOT_DASH = {solid: '', dashed: '7 4', dotted: '1.5 3.5', dashdot: '8 4 1.5 4'};
const PLOT_PYLS = {solid: '-', dashed: '--', dotted: ':', dashdot: '-.', none: 'none'};
const PLOT_PYMK = {circle: 'o', square: 's', triangle: '^', diamond: 'D', down: 'v', cross: 'x'};
function plotLook(p, l, j) {  // ({dash, mark (a shape, or null)}; set: what the line has of its own)
  const ls = (p.line_styles || {})[l.label], ms = (p.marker_styles || {})[l.label];
  const dash = ls || (p.lines !== false ? 'solid' : 'none');
  const mark = ms ? (ms === 'none' ? null : ms) : p.markers !== false || dash === 'none' ? PLOT_MARKS[j % PLOT_MARKS.length] : null;
  return {dash, mark, own: !!ms};
}
const plotDashAttr = dash => PLOT_DASH[dash] ? ` stroke-dasharray="${PLOT_DASH[dash]}"${dash === 'dotted' ? ' stroke-linecap="round"' : ''}` : '';
// a function of a plot, y = f(x): {f (x → y), py (as Python), text} or {error}; as the server reads it (plot_expr): y = and
// f(x) = before it left out, 2x for 2*x, ^ for **, -x^2 is -(x^2); x, pi, e and PLOT_FN
const PLOT_FN = {sqrt: [Math.sqrt, 1], exp: [Math.exp, 1], log: [Math.log, 1], log2: [Math.log2, 1], log10: [Math.log10, 1], abs: [Math.abs, 1],
  sin: [Math.sin, 1], cos: [Math.cos, 1], tan: [Math.tan, 1], min: [Math.min, 0], max: [Math.max, 0], pow: [Math.pow, 2]};
const plotExprMemo = new Map();
function plotExpr(text) {
  const key = String(text ?? '');
  if (plotExprMemo.has(key)) return plotExprMemo.get(key);
  const s = key.replace(/^\s*(y\s*=\s*)?(f\s*\(\s*x\s*\)\s*=\s*)?/, '').trim(), names = ['x', 'pi', 'e', ...Object.keys(PLOT_FN)];
  const bad = `${s}: not a formula (e.g. 2*x + 1, x^2, 3*log(x))`;
  let r;
  try {
    const raw = s.match(/\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?|[A-Za-z_]\w*|\*\*|[-+*\/^(),]|\S/g) || [];
    if (!raw.length) throw new Error('a function of x, e.g. 2*x + 1');
    const toks = []; let prev = null;
    for (const k of raw) {
      const kind = /^[\d.]/.test(k) ? 'num' : /^[A-Za-z_]/.test(k) ? 'name' : k;
      if (kind === 'name' && !names.includes(k)) throw new Error(`${k}: unknown (x, pi, e, ${Object.keys(PLOT_FN).join(', ')})`);
      if (kind !== 'num' && kind !== 'name' && !['+', '-', '*', '/', '^', '**', '(', ')', ','].includes(k)) throw new Error(`${k}: not allowed in a function (numbers, x, + - * / ^, ( ), ${Object.keys(PLOT_FN).join(', ')})`);
      if (['num', ')', 'var'].includes(prev) && (kind === 'num' || kind === 'name' || k === '(')) toks.push('*');  // (2x, 2(x+1), (x+1)(x-1))
      toks.push(k === '^' ? '**' : k);
      prev = kind === 'name' ? (k in PLOT_FN ? 'func' : 'var') : kind;
    }
    let i = 0;
    const peek = () => toks[i], eat = k => { if (toks[i] !== k) throw new Error(bad); i++; };
    const expr = () => { let a = term(); while (peek() === '+' || peek() === '-') { const o = toks[i++], b = term(), l = a; a = o === '+' ? x => l(x) + b(x) : x => l(x) - b(x); } return a; };
    const term = () => { let a = unary(); while (peek() === '*' || peek() === '/') { const o = toks[i++], b = unary(), l = a; a = o === '*' ? x => l(x) * b(x) : x => l(x) / b(x); } return a; };
    const unary = () => { if (peek() === '-') { i++; const a = unary(); return x => -a(x); } if (peek() === '+') { i++; return unary(); } return power(); };
    const power = () => { const a = atom(); if (peek() === '**') { i++; const b = unary(); return x => a(x) ** b(x); } return a; };
    const atom = () => {
      const k = toks[i++];
      if (k === undefined) throw new Error(bad);
      if (/^[\d.]/.test(k)) { const v = +k; if (!isFinite(v)) throw new Error(bad); return () => v; }
      if (k === 'x') return x => x;
      if (k === 'pi') return () => Math.PI;
      if (k === 'e') return () => Math.E;
      if (k === '(') { const a = expr(); eat(')'); return a; }
      if (k in PLOT_FN) {
        eat('(');
        const args = [expr()];
        while (peek() === ',') { i++; args.push(expr()); }
        eat(')');
        const [fn, n] = PLOT_FN[k];
        if (n && args.length !== n) throw new Error(`${k}( ): ${n} value${n > 1 ? 's' : ''}`);
        return x => fn(...args.map(a => a(x)));
      }
      throw new Error(bad);
    };
    const f = expr();
    if (i < toks.length) throw new Error(bad);
    r = {f, py: toks.join(' '), text: s};
  } catch (e) { r = {error: e.message}; }
  if (plotExprMemo.size > 500) plotExprMemo.clear();
  plotExprMemo.set(key, r);
  return r;
}
// a plot's functions as drawn: [{j, e (plotExpr), c, label, look, from, to}] (n: the lines of the data, the colours after theirs)
const plotFnNum = v => v === undefined || v === null || String(v).trim() === '' || !isFinite(+v) ? null : +v;
function plotFns(p, n, mode, vars) {
  return (p.functions || []).map((f, j) => ({f, j, e: plotExpr(f.expr)})).filter(x => String(x.f.expr || '').trim() && !x.e.error).map(({f, j, e}) => ({
    j, e, c: f.color || PLOT_PAL[mode][(n + j) % 8], label: plotFill(f.label || `y = ${e.text}`, vars || {}),
    look: {dash: f.line_style || 'solid', mark: f.marker && f.marker !== 'none' ? f.marker : null}, from: plotFnNum(f.from), to: plotFnNum(f.to)}));
}
const PLOT_AS = [['value', 'the value'], ['speedup', 'speedup t₀/t'], ['efficiency', 'parallel efficiency'], ['per_x', 'per x (value / x)']];
const PLOT_ERR = [['std', 'standard deviation'], ['sem', 'standard error'], ['ci95', '95% confidence'], ['minmax', 'min – max'], ['none', 'none']];
const PLOT_TPL = [['strong', 'strong scaling'], ['weak', 'weak scaling'], ['throughput', 'throughput'], ['free', 'free']];
const plotNum = v => typeof v === 'number' && isFinite(v);
const plotCmp = (a, b) => plotNum(a) && plotNum(b) ? a - b : String(a).localeCompare(String(b), undefined, {numeric: true});
const plotDark = () => { const c = getComputedStyle(document.documentElement).getPropertyValue('--bg').trim(); return /^#/.test(c) && parseInt(c.slice(1, 3), 16) < 0x80; };
const plotDirty = () => !!(app.runPlot && app.runPlot.orig !== undefined && JSON.stringify(app.runPlot.plots) !== app.runPlot.orig) || repsDirty();
// A run's value of a name: a value of its point, a derived column, a value taken, its machine, time, nodes, repeat.
function plotField(r, k) {
  if (k === 'machine') return r.target;
  for (const src of [r.values, r.derived, r.metrics]) if (src && Object.prototype.hasOwnProperty.call(src, k)) {
    const v = src[k];  // (a number as text, as a computed value is: a number; 4x4, main: as they are)
    return typeof v === 'string' && /^\s*-?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?\s*$/i.test(v) ? +v : v;
  }
  return {elapsed_s: r.elapsed, node_hours: r.node_hours, nodes: r.nnodes, repeat: r.rep, commit: r.commit ?? undefined, version: r.version ? `v${r.version}` : undefined}[k];
}
// what the runs are of beside their values, as a value to plot by (x, series, plot series, fixed): the machine, the
// commit of the build, the study's version (its settings then: History); those that differ between the runs
const RUN_FIELDS = ['machine', 'commit', 'version'];
const plotRunFields = runs => RUN_FIELDS.filter(k => new Set(runs.map(r => String(plotField(r, k)))).size > 1);
// The runs plotted: ended (completed, or failed with the values it has: a point without a number is not drawn), in the
// results (Post-process → Runs, as edited), of the repeats chosen (runReps).
function plotRuns() {
  const o = app.runPlot && app.runPlot.out;
  if (!o || !o.runs || !app.runPost || !app.runPost.form) return [];
  return o.runs.filter(r => RUN_ENDED.includes(r.state) && repsOk(r, o.warmup) && (app.runOld || !(r.outdated || []).length) && (s => s.only && !s.left)(ppSelected(app.runPost.form, r.name)));
}
function plotFields(runs) {  // ({values: of the points, numbers: what can be plotted})
  const vals = new Set(), nums = new Set();
  for (const r of runs) {
    Object.keys(r.values || {}).forEach(k => vals.add(k));
    for (const src of [r.metrics, r.derived]) for (const [k, v] of Object.entries(src || {})) if (plotNum(v)) nums.add(k);
  }
  if (runs.some(r => plotNum(r.elapsed))) nums.add('elapsed_s');
  if (runs.some(r => plotNum(r.node_hours))) nums.add('node_hours');
  if (!vals.has('nodes') && runs.some(r => plotNum(r.nnodes))) vals.add('nodes');
  return {values: [...vals], numbers: [...nums]};
}
const plotDistinct = (runs, k) => [...new Set(runs.map(r => plotField(r, k)).filter(v => v !== undefined && v !== null).map(v => JSON.stringify(v)))].map(v => JSON.parse(v)).sort(plotCmp);
// t for a two-sided 95% interval, df degrees of freedom
const T95 = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042];
const t95 = df => df <= 30 ? T95[df - 1] : 1.96 + 2.4 / df;
function plotStat(ys, stat, err) {  // a point of its repeats: {y, lo, hi, n, sd}
  const n = ys.length, s = [...ys].sort((a, b) => a - b), mean = ys.reduce((a, b) => a + b, 0) / n;
  const y = stat === 'median' ? (n % 2 ? s[(n - 1) / 2] : (s[n / 2 - 1] + s[n / 2]) / 2) : stat === 'min' ? s[0] : mean;
  const sd = n > 1 ? Math.sqrt(ys.reduce((a, b) => a + (b - mean) ** 2, 0) / (n - 1)) : 0;
  let lo = y, hi = y;
  if (err === 'minmax') { lo = s[0]; hi = s[n - 1]; }
  else if (err !== 'none' && n > 1) { const e = err === 'sem' ? sd / Math.sqrt(n) : err === 'ci95' ? t95(n - 1) * sd / Math.sqrt(n) : sd; lo = y - e; hi = y + e; }
  return {y, lo, hi, n, sd};
}
// What a plot shows: {lines: [{label, y, key, pts: [{x, y, lo, hi, n, runs}], ideal: [[x, y]]}], cat (x not numbers),
// cats, warn: [why it may mislead], mixed: [values mixed into a point], none (why there is nothing)}
function plotData(p) {
  const all = plotRuns(), fixed = p.fixed || {}, ser = p.series || '', as = p.as || 'value', scaling = p.scaling || 'strong';
  const runs = all.filter(r => Object.entries(fixed).every(([k, v]) => String(plotField(r, k)) === String(v)));
  const axes = ((app.runPlot.out || {}).axes || []).concat(plotRunFields(all));
  const out = {lines: [], warn: [], mixed: [], cat: false, cats: []};
  if (!all.length) { out.none = `No ended runs in the results yet${(app.runPlot.out || {}).warmup ? ` (${repsText()})` : ''}.`; return out; }
  if (!runs.length) { out.none = 'No run has the values chosen under “fixed”.'; return out; }
  const xs = runs.map(r => plotField(r, p.x)).filter(v => v !== undefined && v !== null);
  out.cat = xs.some(v => !plotNum(v));
  out.cats = out.cat ? plotDistinct(runs, p.x).map(String) : [];
  out.vars = plotVars(runs, all);
  const mixed = new Set(), keys = ser ? plotDistinct(runs, ser).map(String) : [''];
  for (const y of p.y || []) for (const sk of keys) {
    const groups = new Map();
    for (const r of runs) {
      if (ser && String(plotField(r, ser)) !== sk) continue;
      const xv = plotField(r, p.x), yv = plotField(r, y);
      if (xv === undefined || xv === null || !plotNum(yv) || (JOB_WIDE.includes(y) && r.state !== 'completed')) continue;  // (missing: not drawn)
      const k = String(xv);
      if (!groups.has(k)) groups.set(k, {x: out.cat ? String(xv) : xv, rs: []});
      groups.get(k).rs.push({r, y: yv});
    }
    let pts = [...groups.values()].sort((a, b) => plotCmp(a.x, b.x)).map(g => {
      for (const a of axes) if (a !== p.x && a !== ser && !(a in fixed) && new Set(g.rs.map(q => String(plotField(q.r, a)))).size > 1) mixed.add(a);
      return {x: g.x, ...plotStat(g.rs.map(q => q.y), p.stat || 'mean', p.error || 'std'), runs: g.rs.map(q => ({name: q.r.name, id: q.r.id, y: q.y, state: q.r.state}))};
    });
    const label = [p.y.length > 1 ? y : '', ser ? (ser === 'machine' ? sk : `${ser}=${sk}`) : ''].filter(Boolean).join(' · ') || y;
    const vars = {y, ...out.vars, ...(ser ? {[ser]: (plotDistinct(runs, ser).find(v => String(v) === sk) ?? sk)} : {})};
    if (!('nruns' in out.vars)) vars.nruns = plotNruns(pts);  // (in a line's label: the runs of the line)
    const own = (p.labels || {})[label], text = plotFill(own !== undefined && own !== '' ? own : p.label || label, vars);
    const line = {label, text, y, key: sk, pts, ideal: []};
    const numeric = !out.cat && pts.length && pts.every(q => q.x > 0);
    if (as !== 'value' || p.ideal) {
      if (!numeric) { if (as !== 'value') out.warn.push(`${PLOT_AS.find(a => a[0] === as)[1]} needs x as positive numbers`); }
      else {
        const b = pts[0], half = q => (q.hi - q.lo) / 2, rel = q => q.y ? half(q) / Math.abs(q.y) : 0;
        if (as === 'per_x') pts = pts.map(q => ({...q, y: q.y / q.x, lo: q.lo / q.x, hi: q.hi / q.x}));
        else if (as !== 'value') pts = pts.map(q => {
          const v = as === 'speedup' ? b.y / q.y : scaling === 'weak' ? b.y / q.y : b.y * b.x / (q.x * q.y);
          const e = q === b ? 0 : Math.abs(v) * Math.hypot(rel(b), rel(q));
          return {...q, y: v, lo: v - e, hi: v + e};
        });
        line.pts = pts;
        if (p.ideal) {
          const b2 = pts[0], f = as === 'value' ? (scaling === 'weak' ? () => b.y : x => b.y * b.x / x)
            : as === 'speedup' ? (scaling === 'weak' ? () => 1 : x => x / b.x) : as === 'efficiency' ? () => 1 : () => b2.y;
          line.ideal = pts.map(q => [q.x, f(q.x)]);
        }
      }
    }
    if (pts.length) out.lines.push(line);
  }
  if (!('nruns' in out.vars)) out.vars.nruns = plotNruns(out.lines.flatMap(l => l.pts));  // (the runs in the plot's points)
  const one = (app.runData && app.runData.one_run) || [], jobWide = (p.y || []).filter(y => ['elapsed_s', 'node_hours'].includes(y));
  if (jobWide.length && [p.x, ser].some(k => one.includes(k))) out.warn.push(`${jobWide.map(y => `<code>${y}</code>`).join(', ')} ${jobWide.length > 1 ? 'are' : 'is'} the whole run's, and ${one.filter(k => [p.x, ser].includes(k)).map(k => `<code>${esc(k)}</code>`).join(', ')} varies within a run (in one run): each of its points shows the same`);
  const ofFailed = new Set(out.lines.flatMap(l => l.pts.flatMap(q => q.runs.filter(r => r.state !== 'completed').map(r => r.id ?? r.name))));
  if (ofFailed.size) out.note = `${ofFailed.size} run${ofFailed.size > 1 ? 's' : ''} that did not complete (failed, timeout …): ${ofFailed.size > 1 ? 'their' : 'its'} points with numbers are shown, the others not`;
  out.mixed = [...mixed];
  if (out.mixed.length) out.warn.push(`a point mixes runs with different ${out.mixed.map(a => `<code>${esc(a)}</code>`).join(', ')}: fix ${out.mixed.length > 1 ? 'them' : 'it'} (below) or use ${out.mixed.length > 1 ? 'one' : 'it'} as series`);
  const sp = app.runPost && app.runPost.form ? (pp => splitNames([...pp.extract, ...pp.derive]))(ppPost(app.runPost.form)) : {};
  for (const y of [p.x, ...(p.y || [])]) if (sp[y]) out.warn.push(`<code>${esc(y)}</code> is in ${Object.keys(sp[y]).length} units in the results, so ${Object.keys(sp[y]).length} columns: ${unitsText(y, sp[y])}. Plot one of them, or give <code>${esc(y)}</code> one unit in the results (Post-process)`);
  if ((p.functions || []).some(f => String(f.expr || '').trim())) {  // (a plot's functions: x as numbers; each a formula)
    if (out.cat) out.warn.push('the functions (y = f(x)) need x as numbers: not drawn');
    (p.functions || []).forEach((f, j) => { const e = String(f.expr || '').trim() && plotExpr(f.expr); if (e && e.error) out.warn.push(`function ${j + 1}: ${esc(e.error)}`); });
  }
  if (!out.lines.length) out.none = `No numbers of ${(p.y || []).map(y => `<code>${esc(y)}</code>`).join(', ') || 'y'} over <code>${esc(p.x)}</code> in these runs.`;
  return out;
}
// The values one plot's texts can name ({NAME}, {NAME[i]}: a part of 4x8): those with one value in its runs (fixed, or
// the same in all); a line's label also its series value and {y}; {nruns} the number of runs (in a line's label: of the line). Other braces stay as they are.
function plotVars(runs, all) {
  const names = [...new Set([...plotFields(all).values, ...((app.runPlot.out || {}).axes || []), ...RUN_FIELDS])], out = {};
  for (const a of names) { const v = plotDistinct(runs, a); if (v.length === 1) out[a] = v[0]; }
  return out;
}
const plotNruns = pts => new Set(pts.flatMap(q => q.runs.map(r => r.id ?? r.name))).size;  // (how many runs these points are of)
// The arithmetic of placeholders (as the server's, calc): numbers, values (a grid, 16x16x8: its parts, part by part),
// grids written in, + - * / // % **, ( ), x[0], prod, sum, len, mean, min, max (of a grid or part by part), abs,
// round, int, float, sqrt, log, log2, log10, exp (part by part). Unknown names, anything else: throws
function calcJs(expr, vars) {
  const toks = String(expr).match(/\d+(?:\.\d+)?(?:x\d+(?:\.\d+)?)+(?![\w.])|\d+(?:\.\d*)?(?:e[+-]?\d+)?|[A-Za-z_]\w*|\*\*|\/\/|[-+*/%()[\],]|\S/g) || [];
  let at = 0;
  const peek = () => toks[at], take = t => { if (t !== undefined && toks[at] !== t) throw new Error(`${t} expected`); return toks[at++]; };
  const grid = v => { const ps = (Array.isArray(v) ? v : String(v).trim().split(/[x\s,]+/).filter(Boolean)).map(x => { const n = Number(x); if (x === '' || Number.isNaN(n)) throw new Error(`${v}: not a number`); return n; }); if (!ps.length) throw new Error('empty'); return ps.length === 1 ? ps[0] : ps; };
  const each = (f, ...a) => { const gs = a.filter(Array.isArray); if (!gs.length) return f(...a); if (gs.some(g => g.length !== gs[0].length)) throw new Error('grids of other sizes'); return gs[0].map((_, i) => f(...a.map(x => Array.isArray(x) ? x[i] : x))); };
  const RED = {prod: xs => xs.reduce((a, b) => a * b, 1), sum: xs => xs.reduce((a, b) => a + b, 0), len: xs => xs.length, mean: xs => xs.reduce((a, b) => a + b, 0) / xs.length};
  const PART = {abs: Math.abs, round: (x, d = 0) => Math.round(x * 10 ** d) / 10 ** d, int: Math.trunc, float: x => x, sqrt: Math.sqrt, log: Math.log, log2: Math.log2, log10: Math.log10, exp: Math.exp};
  const OPS = {'+': (a, b) => a + b, '-': (a, b) => a - b, '*': (a, b) => a * b, '/': (a, b) => a / b, '//': (a, b) => Math.floor(a / b), '%': (a, b) => a % b, '**': (a, b) => a ** b};
  const atom = () => {
    const t = take();
    if (t === undefined) throw new Error('incomplete');
    if (t === '(') { const v = sum(); take(')'); return v; }
    if (/^\d+(\.\d+)?(x\d+(\.\d+)?)+$/.test(t)) return t.split('x').map(Number);
    if (/^\d/.test(t)) return Number(t);
    if (!/^[A-Za-z_]/.test(t)) throw new Error(`${t}?`);
    if (peek() === '(') {
      take('('); const args = [];
      if (peek() !== ')') { args.push(sum()); while (peek() === ',') { take(','); args.push(sum()); } }
      take(')');
      if (RED[t]) return RED[t](Array.isArray(args[0]) ? args[0] : [args[0]]);
      if (t === 'min' || t === 'max') return args.length === 1 ? (Array.isArray(args[0]) ? Math[t](...args[0]) : args[0]) : each((...xs) => Math[t](...xs), ...args);
      if (PART[t]) return each(PART[t], ...args);
      throw new Error(`${t}()?`);
    }
    if (!vars || !Object.prototype.hasOwnProperty.call(vars, t)) throw new Error(`unknown ${t}`);
    return grid(vars[t]);
  };
  const post = () => { let v = atom(); while (peek() === '[') { take('['); const i = sum(); take(']'); const ps = Array.isArray(v) ? v : [v]; if (!Number.isInteger(i) || i >= ps.length || i < -ps.length) throw new Error('[i]?'); v = ps.at(i); } return v; };
  const unary = () => { if (peek() === '-' || peek() === '+') { const o = take(), v = unary(); return o === '-' ? each(x => -x, v) : v; } return power(); };
  const power = () => { const v = post(); if (peek() === '**') { take(); return each(OPS['**'], v, unary()); } return v; };
  const prod = () => { let v = unary(); while (['*', '/', '//', '%'].includes(peek())) { const o = take(); v = each(OPS[o], v, unary()); } return v; };
  const sum = () => { let v = prod(); while (['+', '-'].includes(peek())) { const o = take(); v = each(OPS[o], v, prod()); } return v; };
  const v = sum();
  if (at < toks.length) throw new Error(`${toks[at]}?`);
  const one = x => Number.isInteger(x) ? String(x) : String(+x.toPrecision(12));
  return Array.isArray(v) ? v.map(one).join('x') : one(v);
}
function plotFill(text, vars) {  // ({name}, {name[0]}, {prod(lattice)}: the plot's values; one it cannot: as it is)
  return String(text ?? '').replace(/\{([^{}]+)\}/g, (m, e) => {
    const s = /^\s*([A-Za-z_]\w*)\s*$/.exec(e);
    if (s) return vars && Object.prototype.hasOwnProperty.call(vars, s[1]) ? String(vars[s[1]]) : m;  // (a text value: as it is)
    const pi = /^\s*([A-Za-z_]\w*)\[(\d+)\]\s*$/.exec(e);  // (a part of any value: of a text too, a,b)
    if (pi) { if (!vars || !Object.prototype.hasOwnProperty.call(vars, pi[1])) return m; const ps = String(vars[pi[1]]).trim().split(/[x\s,]+/).filter(Boolean); return +pi[2] < ps.length ? ps[+pi[2]] : m; }
    try { return calcJs(e, vars); } catch { return m; }
  });
}
const plotTitle = (p, d) => plotFill(p.title !== undefined && p.title !== '' ? p.title : p.name, d.vars);
const plotXText = (p, d) => plotFill(p.xlabel || withUnit(p.x, unitOf(p.x)), d.vars);
const plotYText = (p, d) => plotFill(plotLabelY(p), d.vars);
const plotLineLabel = p => [(p.y || []).length > 1 ? '{y}' : '', p.series ? (p.series === 'machine' ? '{machine}' : `${p.series}={${p.series}}`) : ''].filter(Boolean).join(' · ') || '{y}';
// --- drawing: an SVG (its own colours: on the page as the theme, in a download light) ---
function plotTicks(a, b, n = 6) {  // (nice ticks over [a, b])
  const span = b - a || Math.abs(a) || 1, s0 = span / n, mag = 10 ** Math.floor(Math.log10(s0)), f = s0 / mag;
  const step = (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * mag, lo = Math.floor(a / step) * step, hi = Math.ceil(b / step) * step, t = [];
  for (let v = lo; v <= hi + step / 2; v += step) t.push(+v.toPrecision(12));
  return {lo, hi, t};
}
function plotLogTicks(a, b, two) {  // (a log axis over [a, b]: powers of 2, or 1 2 5 × 10ⁿ, thinned)
  let t = [];
  if (two) for (let k = Math.ceil(Math.log2(a) - 1e-9); 2 ** k <= b * (1 + 1e-9); k++) t.push(2 ** k);
  else {
    const dec = Math.log10(b / a), mult = dec > 3 ? [1] : dec > 1.5 ? [1, 3] : [1, 2, 5];
    for (let k = Math.floor(Math.log10(a)); 10 ** k <= b; k++) for (const m of mult) { const v = +(m * 10 ** k).toPrecision(12); if (v >= a * (1 - 1e-9) && v <= b * (1 + 1e-9)) t.push(v); }
  }
  while (t.length > 9) t = t.filter((_, i) => i % 2 === 0);
  return t;
}
const plotFmt = v => { if (!plotNum(v)) return String(v); const a = Math.abs(v); return a && (a >= 1e5 || a < 1e-3) ? v.toExponential(a >= 1e5 && Number.isInteger(v / 10 ** Math.floor(Math.log10(a))) ? 0 : 1).replace('e+', 'e') : String(+v.toPrecision(4)); };
// Units of the values (Post-process: unit of a value taken or a derived column; as edited there), for labels: bw [GB/s]
function unitOf(k) {
  const f = app.runPost && app.runPost.name === app.runSel && app.runPost.form, p = f ? ppPost(f) : {extract: [], derive: []}, xs = [...p.extract, ...p.derive], i = colKeys(xs).indexOf(k);
  if (i >= 0) return showUnit(xs[i]);  // (its column's: the unit in the results)
  const u = (app.runData && app.runData.units) || {};
  return u[k] || {elapsed_s: 's', elapsed: 's'}[k] || '';
}
const withUnit = (n, u) => u && !String(n).endsWith(` [${u}]`) ? `${n} [${u}]` : n;  // (time_M [µs], a name in several units: as it is)
// the units a unit field offers: those of the study's other values first, then common ones
const UNITS = [['time', ['s', 'ms', 'µs', 'ns', 'min', 'h']], ['rate', ['GB/s', 'MB/s', 'GiB/s', 'TB/s', 'MFlop/s', 'GFlop/s', 'TFlop/s', 'Flop/s', 'it/s', 'sites/s']],
               ['size', ['B', 'kB', 'MB', 'GB', 'GiB', 'TB']], ['other', ['%', 'W', 'J', 'Hz', 'GHz', 'iterations']]];
function unitOpts(f) {
  const used = [...new Set([...(f.extract || []), ...(f.derive || [])].flatMap(x => [x.unit, x.show]).filter(Boolean))];
  return [...used.map(u => [u, 'in this study']), ...UNITS.flatMap(([g, us]) => us.filter(u => !used.includes(u)).map(u => [u, g]))];
}
function plotYUnits(p) {  // (a plot's y label with units: one shared unit at the end, else each its own)
  const ys = p.y || [], us = ys.map(unitOf), one = us.every(u => u === us[0]);
  if ((p.as || 'value') === 'per_x') { const xu = unitOf(p.x); return withUnit(`${ys.join(', ')} / ${p.x}`, one && us[0] ? (xu ? `${us[0]}/${xu}` : us[0]) : ''); }
  return one ? withUnit(ys.join(', '), us[0]) : ys.map((y, i) => withUnit(y, us[i])).join(', ');
}
const plotLabelY = p => p.ylabel || ({speedup: 'speedup', efficiency: 'parallel efficiency', per_x: plotYUnits(p), value: plotYUnits(p)}[p.as || 'value'] || (p.y || []).join(', '));
const plotColor = (p, l, i, mode) => (p.colors || {})[l.label] || PLOT_PAL[mode][i % 8];
function plotMark(shape, x, y, r, fill, ring) {
  const st = `fill="${fill}" stroke="${ring}" stroke-width="1.5"`;
  if (shape === 'square') return `<rect x="${x - r * .9}" y="${y - r * .9}" width="${r * 1.8}" height="${r * 1.8}" rx="1" ${st}/>`;
  if (shape === 'triangle') return `<path d="M${x},${y - r * 1.15}L${x + r * 1.1},${y + r * .8}L${x - r * 1.1},${y + r * .8}Z" ${st}/>`;
  if (shape === 'down') return `<path d="M${x},${y + r * 1.15}L${x + r * 1.1},${y - r * .8}L${x - r * 1.1},${y - r * .8}Z" ${st}/>`;
  if (shape === 'diamond') return `<path d="M${x},${y - r * 1.25}L${x + r * 1.05},${y}L${x},${y + r * 1.25}L${x - r * 1.05},${y}Z" ${st}/>`;
  if (shape === 'cross') return `<path d="M${x - r},${y - r}L${x + r},${y + r}M${x - r},${y + r}L${x + r},${y - r}" stroke="${fill}" stroke-width="2.2" fill="none"/>`;
  return `<circle cx="${x}" cy="${y}" r="${r}" ${st}/>`;
}
// An axis's scale, as matplotlib's (x_scale, y_scale): linear, log (base: x_base; none: 10, x: 2
// where the x are powers of 2), symlog (log both ways, linear within ±linthresh: none 2), logit (0 to 1), asinh
// (smooth, linear within about ±linear_width: none 1)
const PLOT_SCALES = [['linear', 'linear'], ['log', 'log'], ['symlog', 'symlog'], ['logit', 'logit'], ['asinh', 'asinh']];
const PLOT_SCALE_TIP = 'the axis scale (as matplotlib\'s): linear; log (positive values only); symlog: log both ways, linear around 0 (within ± the linear range), for values of both signs; logit: for fractions between 0 and 1 (log of p/(1−p)); asinh: like symlog, but smooth';
const PLOT_BASES = [['', 'auto'], ['10', '10'], ['2', '2'], [String(Math.E), 'e']];
function plotScale(p, ax) {
  const kind = p[ax + '_scale'] || 'linear';
  return {kind: PLOT_SCALES.some(x => x[0] === kind) ? kind : 'linear', base: +p[ax + '_base'] || 0, lin: +p[ax + '_linthresh'] || 0};
}
// a non-linear axis over the values vs: {kind, f (value → axis units), ticks, lo, hi (axis units), label}; null: linear
// (asked, or a value it cannot show: log ≤ 0, logit outside 0 to 1)
function plotAxis(sc, vs, autoBase) {
  const k = sc.kind;
  if (k === 'linear' || !vs.length || (k === 'log' && vs.some(v => v <= 0)) || (k === 'logit' && vs.some(v => v <= 0 || v >= 1))) return null;
  const b = sc.base || autoBase || 10, lb = Math.log(b), c = sc.lin || (k === 'symlog' ? 2 : 1), L = 1 / (1 - 1 / b);
  const f = {log: v => Math.log(v) / lb, logit: v => Math.log10(v / (1 - v)), asinh: v => Math.asinh(v / c),
    symlog: v => Math.abs(v) <= c ? v / c * L : Math.sign(v) * (L + Math.log(Math.abs(v) / c) / lb)}[k];
  const inv = {log: t => b ** t, logit: t => 1 / (1 + 10 ** -t), asinh: t => c * Math.sinh(t),
    symlog: t => Math.abs(t) <= L ? t * c / L : Math.sign(t) * c * b ** (Math.abs(t) - L)}[k];
  const ts = vs.map(f);
  let lo = Math.min(...ts), hi = Math.max(...ts);
  const pad = hi > lo ? (hi - lo) * .06 : .5; lo -= pad; hi += pad;
  let cand = [];  // (the ticks it may have: powers of the base; 1 2 5 × 10ⁿ; 0.5, 0.9, 0.99 …)
  if (k === 'log' && b === 10) cand = plotLogTicks(inv(lo), inv(hi), false);
  else if (k === 'log' || k === 'symlog') {
    for (let e = Math.floor(lo) - 1; e <= Math.ceil(hi) + 1; e++) cand.push(+(b ** e).toPrecision(12));
    if (k === 'symlog') { cand = cand.filter(v => v >= c); cand = [0, c, ...cand, ...cand.map(v => -v), -c]; }
  } else if (k === 'logit') { for (let e = 1; e <= 8; e++) cand.push(10 ** -e, 1 - 10 ** -e); cand.push(.5, .2, .8); }
  else for (let e = -6; e <= 12; e++) for (const m of [1, 2, 5]) { const v = +(m * 10 ** e * (sc.lin || 1)).toPrecision(12); cand.push(v, -v); }
  cand = [...new Set(cand)].filter(v => Number.isFinite(f(v)) && f(v) >= lo - 1e-9 && f(v) <= hi + 1e-9).sort((x, y) => f(x) - f(y));
  const ticks = [], gap = (hi - lo) / 9;
  for (const v of cand) if (!ticks.length || f(v) - f(ticks[ticks.length - 1]) >= gap) ticks.push(v);
  if (ticks.length < 2) { ticks.length = 0; ticks.push(+inv(lo + pad).toPrecision(2), +inv(hi - pad).toPrecision(2)); }
  const bn = b === 10 ? '' : b === 2 ? '₂' : Math.abs(b - Math.E) < 1e-9 ? ' e' : ' ' + b;
  return {kind: k, f, inv, ticks, lo, hi, base: b, lin: c, label: k === 'log' ? (Math.abs(b - Math.E) < 1e-9 ? 'ln' : 'log' + bn) : k === 'symlog' ? 'symlog' + bn : k};
}
// o (a plot of a plot series): k its index (data-pt="k:line:point"), at [x, y] in the figure, title, idx (line label →
// its index in all: the same colour and marker in each), cat, cats, xv, yv (shared axes: all the plots' values in its
// range), noXLab, noYLab (shared: the ticks' numbers and the label once, bottom row, left column), ent (the legend; null: none)
function plotSvg(p, d, mode, W = 760, H = 440, hit = true, o = {}) {
  const th = PLOT_INK[mode], L = d.lines, xe = v => esc(String(v));
  const title = o.title !== undefined ? o.title : plotTitle(p, d), cat = o.cat ?? d.cat, cats = o.cats || d.cats;
  const gi = (l, li) => o.idx ? o.idx.get(l.label) ?? li : li;
  const mt = title ? 36 : 14, mb = 48, ml = 70, mr = 20, pw = W - ml - mr, ph = H - mt - mb;
  const font = 'font-family="system-ui, -apple-system, Segoe UI, Helvetica, Arial, sans-serif"';
  let svg = `<svg xmlns="http://www.w3.org/2000/svg"${o.at ? ` x="${o.at[0]}" y="${o.at[1]}"` : ''} viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" ${font}><rect width="${W}" height="${H}" fill="${th.bg}"/>`;
  if (title) svg += `<text x="${ml}" y="22" font-size="14" font-weight="600" fill="${th.ink}">${xe(title)}</text>`;
  const pts = L.flatMap(l => l.pts), ideal = L.flatMap(l => l.ideal);
  const fns = cat ? [] : plotFns(p, o.idx ? o.idx.size : L.length, mode, d.vars);  // (y = f(x): over the x of the points, or its own range)
  // x
  const xsAll = cat ? [] : [...pts.map(q => q.x), ...(o.xv || []), ...fns.flatMap(f => [f.from, f.to]).filter(plotNum)];
  const xax = cat ? null : plotAxis(plotScale(p, 'x'), [...xsAll, ...ideal.map(i => i[0])].filter(plotNum), xsAll.length && xsAll.every(x => Number.isInteger(Math.log2(x))) ? 2 : 10);
  let sx, xt;
  if (cat) { const n = cats.length; sx = v => ml + pw * (cats.indexOf(String(v)) + .5) / n; xt = cats; }
  else {
    const xs = xsAll;
    let a = Math.min(...xs), b = Math.max(...xs);
    if (xax) {
      xt = xax.ticks;
      sx = v => ml + pw * (xax.f(v) - xax.lo) / (xax.hi - xax.lo);
    } else {
      if (a === b) { a -= 1; b += 1; }
      const tk = plotTicks(a, b, 7), pad = (b - a) * .04;
      a = Math.min(tk.lo, a - pad); b = Math.max(tk.hi, b + pad); xt = tk.t.filter(t => t >= a && t <= b);
      sx = v => ml + pw * (v - a) / (b - a);
    }
  }
  // the functions' points: evenly along the x-axis as drawn (a log one too); their markers at the x of the points
  const ysc = plotScale(p, 'y').kind, yOk = v => plotNum(v) && (ysc !== 'log' || v > 0) && (ysc !== 'logit' || v > 0 && v < 1);
  const dxs = [...new Set(pts.map(q => q.x).filter(plotNum))].sort((u, v) => u - v);
  for (const fn of fns) {
    const lo = fn.from ?? dxs[0], hi = fn.to ?? dxs[dxs.length - 1];
    fn.pts = []; fn.marks = [];
    if (!plotNum(lo) || !plotNum(hi) || hi < lo) continue;
    const ok = x => !xax || (xax.kind !== 'log' || x > 0) && (xax.kind !== 'logit' || x > 0 && x < 1);
    const at = xax && ok(lo) && ok(hi) ? k => xax.inv(xax.f(lo) + (xax.f(hi) - xax.f(lo)) * k / 240) : k => lo + (hi - lo) * k / 240;
    const val = x => { try { const v = fn.e.f(x); return yOk(v) ? v : null; } catch { return null; } };
    for (let k = 0; k <= 240; k++) { const x = at(k); fn.pts.push([x, ok(x) ? val(x) : null]); }
    if (fn.look.mark) fn.marks = dxs.filter(x => x >= lo && x <= hi).map(x => [x, val(x)]).filter(q => q[1] !== null);
  }
  // y
  const ys = [...pts.flatMap(q => [q.lo, q.hi, q.y]), ...ideal.map(i => i[1]), ...(o.yv || []), ...fns.flatMap(f => f.pts.map(q => q[1]))].filter(plotNum);
  const yax = plotAxis(plotScale(p, 'y'), ys, 10);
  let ya = Math.min(...ys), yb = Math.max(...ys), sy, yt;
  if (yax) {
    yt = yax.ticks;
    sy = v => mt + ph - ph * (yax.f(v) - yax.lo) / (yax.hi - yax.lo);
  } else {
    if (ya >= 0) ya = 0;
    if (ya === yb) { yb = ya + 1; }
    yb += (yb - ya) * .03;  // (a point on top: not on the edge)
    const tk = plotTicks(ya, yb, 6); ya = tk.lo; yb = tk.hi; yt = tk.t;
    sy = v => mt + ph - ph * (v - ya) / (yb - ya);
  }
  const R = v => Math.round(v * 10) / 10;
  // grid, axes, ticks
  for (const t of yt) svg += `<line x1="${ml}" x2="${ml + pw}" y1="${R(sy(t))}" y2="${R(sy(t))}" stroke="${th.grid}" stroke-width="1"/>${o.noYLab ? '' : `<text x="${ml - 8}" y="${R(sy(t)) + 4}" text-anchor="end" font-size="11" fill="${th.muted}">${xe(plotFmt(t))}</text>`}`;
  for (const t of xt) svg += `<line x1="${R(sx(t))}" x2="${R(sx(t))}" y1="${mt}" y2="${mt + ph}" stroke="${th.grid}" stroke-width="1"/>${o.noXLab ? '' : `<text x="${R(sx(t))}" y="${mt + ph + 17}" text-anchor="middle" font-size="11" fill="${th.muted}">${xe(cat ? (String(t).length > 14 ? String(t).slice(0, 13) + '…' : t) : plotFmt(t))}</text>`}`;
  svg += `<line x1="${ml}" x2="${ml + pw}" y1="${mt + ph}" y2="${mt + ph}" stroke="${th.axis}"/><line x1="${ml}" x2="${ml}" y1="${mt}" y2="${mt + ph}" stroke="${th.axis}"/>`;
  if (!o.noXLab) svg += `<text x="${ml + pw / 2}" y="${H - 10}" text-anchor="middle" font-size="12" fill="${th.muted}">${xe(plotXText(p, d))}${xax ? ` (${xe(xax.label)})` : ''}</text>`;
  if (!o.noYLab) svg += `<text transform="translate(16 ${mt + ph / 2}) rotate(-90)" text-anchor="middle" font-size="12" fill="${th.muted}">${xe(plotYText(p, d))}${yax ? ` (${xe(yax.label)})` : ''}</text>`;
  const cid = 'pc' + Math.random().toString(36).slice(2, 9);
  svg += `<clipPath id="${cid}"><rect x="${ml}" y="${mt - 6}" width="${pw}" height="${ph + 12}"/></clipPath><g clip-path="url(#${cid})">`;
  L.forEach((l, li) => {  // (ideal lines first: under the data)
    if (l.ideal.length > 1) svg += `<path d="${l.ideal.map((q, i) => `${i ? 'L' : 'M'}${R(sx(q[0]))},${R(sy(q[1]))}`).join('')}" fill="none" stroke="${plotColor(p, l, gi(l, li), mode)}" stroke-width="1.5" stroke-dasharray="5 4" opacity=".55"/>`;
  });
  const dx = l => +((p.offsets || {})[l.label]) || 0;  // (a line moved sideways by hand, in pixels of the 760 wide plot)
  const ox = W / 760;
  for (const fn of fns) {  // (the functions: under the data; a gap where it has no value)
    let dpath = '', on = false;
    for (const [x, y] of fn.pts) { if (y === null) { on = false; continue; } dpath += `${on ? 'L' : 'M'}${R(sx(x))},${R(sy(y))}`; on = true; }
    if (dpath && fn.look.dash !== 'none') svg += `<path d="${dpath}" fill="none" stroke="${fn.c}" stroke-width="1.8" stroke-linejoin="round"${plotDashAttr(fn.look.dash)}/>`;
    for (const [x, y] of fn.marks) svg += plotMark(fn.look.mark, R(sx(x)), R(sy(y)), 4.5, fn.c, th.bg);
  }
  L.forEach((l, li) => {
    const c = plotColor(p, l, gi(l, li), mode), sxl = x => sx(x) + dx(l) * ox, lk = plotLook(p, l, gi(l, li));
    const mk = lk.mark || (!lk.own && lk.dash !== 'none' && l.pts.length === 1 ? PLOT_MARKS[gi(l, li) % PLOT_MARKS.length] : null);  // (one point, no marker of its own: shown)
    if (lk.dash !== 'none' && l.pts.length > 1) svg += `<path d="${l.pts.map((q, i) => `${i ? 'L' : 'M'}${R(sxl(q.x))},${R(sy(q.y))}`).join('')}" fill="none" stroke="${c}" stroke-width="2" stroke-linejoin="round"${plotDashAttr(lk.dash)}/>`;
    for (const q of l.pts) if (q.hi > q.lo && (!yax || (yax.kind !== 'log' || q.lo > 0) && (yax.kind !== 'logit' || q.lo > 0 && q.hi < 1))) { const x = R(sxl(q.x)); svg += `<path d="M${x},${R(sy(q.lo))}V${R(sy(q.hi))}M${x - 4},${R(sy(q.lo))}h8M${x - 4},${R(sy(q.hi))}h8" stroke="${c}" stroke-width="1.5" fill="none"/>`; }
    for (const q of l.pts) svg += mk ? plotMark(mk, R(sxl(q.x)), R(sy(q.y)), 4.5, c, th.bg) : '';
  });
  svg += '</g>';
  if (hit) L.forEach((l, li) => l.pts.forEach((q, pi) => { svg += `<circle cx="${R(sx(q.x) + dx(l) * ox)}" cy="${R(sy(q.y))}" r="11" fill="transparent" data-pt="${o.k || 0}:${li}:${pi}" style="cursor:pointer"/>`; }));
  // legend
  const ent = o.ent !== undefined ? o.ent || [] : [...L.map((l, li) => ({label: l.text, c: plotColor(p, l, li, mode), look: plotLook(p, l, li)})),
    ...fns.map(f => ({label: f.label, c: f.c, look: f.look}))];
  if (o.ent === undefined && L.some(l => l.ideal.length > 1)) ent.push({label: 'ideal', c: th.muted, ideal: true});
  const where = p.legend || 'top right';
  if (where !== 'none' && ent.length && (ent.length > 1 || (p.y || []).length > 1)) {
    const lw = Math.min(280, 44 + 7.2 * Math.max(...ent.map(e => e.label.length))), lh = 8 + 18 * ent.length;
    const lx = where.endsWith('left') ? ml + 10 : ml + pw - lw - 10, ly = where.startsWith('top') ? mt + 8 : mt + ph - lh - 8;
    svg += `<rect x="${lx}" y="${ly}" width="${lw}" height="${lh}" rx="5" fill="${th.bg}" fill-opacity=".88" stroke="${th.grid}"/>`;
    ent.forEach((e, i) => {
      const y = ly + 15 + 18 * i;
      svg += e.ideal ? `<path d="M${lx + 8},${y}h22" stroke="${e.c}" stroke-width="1.5" stroke-dasharray="5 4"/>`
        : (e.look.dash !== 'none' ? `<path d="M${lx + 8},${y}h22" stroke="${e.c}" stroke-width="2"${plotDashAttr(e.look.dash)}/>` : '') + (e.look.mark ? plotMark(e.look.mark, lx + 19, y, 4, e.c, th.bg) : '');
      svg += `<text x="${lx + 36}" y="${y + 4}" font-size="11.5" fill="${th.ink}">${xe(e.label.length > 36 ? e.label.slice(0, 35) + '…' : e.label)}</text>`;
    });
  }
  return svg + '</svg>';
}
// A plot, or a plot series (panels: a plot per value of p.panels, side by side, columns of them in a row): {d (the plot of
// all its runs: its title, the values of its texts), list: [{v, d, title}] (one: the plot), lines (each label once: its
// colour, its marker in every plot), idx (label → its index in lines), cols, rows, warn, none, panels}
function plotAll(p) {
  const pan = p.panels || '';
  if (!pan) { const d = plotData(p); return {d, list: [{d}], lines: d.lines, idx: null, cols: 1, rows: 1, warn: d.warn, note: d.note, none: d.none, panels: false}; }
  const fixed = {...(p.fixed || {})}; delete fixed[pan];
  const d = plotData({...p, fixed}), runs = plotRuns().filter(r => Object.entries(fixed).every(([k, v]) => String(plotField(r, k)) === String(v)));
  const list = d.none ? [] : plotDistinct(runs, pan).map(v => {
    const pd = plotData({...p, fixed: {...fixed, [pan]: v}});
    return {v, d: pd, title: plotFill(p.panel_title || `${pan} = {${pan}}`, {...(pd.vars || d.vars || {}), [pan]: v})};
  });
  const seen = new Map();
  for (const l of [...d.lines, ...list.flatMap(q => q.d.lines)]) if (!seen.has(l.label)) seen.set(l.label, l);
  const lines = [...seen.values()], n = list.length, cols = Math.max(1, Math.min(Math.round(+p.columns) || Math.min(n, 3), n || 1));
  const none = d.none || (!n ? `No run has a value of <code>${esc(pan)}</code>.` : list.every(q => q.d.none) ? list[0].d.none : null);
  return {d, list, lines, idx: new Map(lines.map((l, j) => [l.label, j])), cols, rows: Math.ceil(n / cols), panels: true, none, note: d.note,
    warn: [...new Set(list.flatMap(q => q.d.warn))]};
}
// the size of the figure: a plot 760 × 440; a plot series: each plot smaller the more in a row, a title on top
function plotDims(p, P) {
  if (!P.panels) return {W: 760, H: 440};
  const pw = P.cols === 1 ? 760 : P.cols === 2 ? 540 : 430, ph = P.cols === 1 ? 400 : 340, top = plotTitle(p, P.d) ? 34 : 6;
  return {pw, ph, top, W: pw * P.cols, H: top + ph * P.rows};
}
// The figure (SVG): the plot, or the plots of a plot series in a grid; shared x, y: one range in all (the numbers once)
function plotFigSvg(p, P, mode, hit = true) {
  if (!P.panels) return plotSvg(p, P.d, mode, 760, 440, hit);
  const th = PLOT_INK[mode], {pw, ph, top, W, H} = plotDims(p, P), title = plotTitle(p, P.d), n = P.list.length;
  const font = 'font-family="system-ui, -apple-system, Segoe UI, Helvetica, Arial, sans-serif"';
  const ls = P.list.flatMap(q => q.d.lines), pts = ls.flatMap(l => l.pts), ideal = ls.flatMap(l => l.ideal);
  const cat = P.d.cat, xv = p.share_x && !cat ? [...pts.map(q => q.x), ...ideal.map(i => i[0])].filter(plotNum) : null;
  const yv = p.share_y ? [...pts.flatMap(q => [q.lo, q.hi, q.y]), ...ideal.map(i => i[1])].filter(plotNum) : null;
  const ent = [...P.lines.map((l, j) => ({label: l.text, c: plotColor(p, l, j, mode), look: plotLook(p, l, j)})),
    ...(P.d.cat ? [] : plotFns(p, P.lines.length, mode, P.d.vars).map(f => ({label: f.label, c: f.c, look: f.look})))];
  if (ls.some(l => l.ideal.length > 1)) ent.push({label: 'ideal', c: th.muted, ideal: true});
  let svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" style="max-width:${W}px" ${font}><rect width="${W}" height="${H}" fill="${th.bg}"/>`;
  if (title) svg += `<text x="16" y="24" font-size="16" font-weight="600" fill="${th.ink}">${esc(title)}</text>`;
  P.list.forEach((q, k) => {
    const at = [pw * (k % P.cols), top + ph * Math.floor(k / P.cols)];
    if (q.d.none) { svg += `<svg x="${at[0]}" y="${at[1]}" width="${pw}" height="${ph}"><text x="70" y="22" font-size="14" font-weight="600" fill="${th.ink}">${esc(q.title)}</text><text x="${pw / 2}" y="${ph / 2}" text-anchor="middle" font-size="12" fill="${th.muted}">no points</text></svg>`; return; }
    const cats = !cat ? null : p.share_x ? P.d.cats : q.d.cat ? q.d.cats : [...new Set(q.d.lines.flatMap(l => l.pts.map(x => String(x.x))))];
    svg += plotSvg(p, q.d, mode, pw, ph, hit, {k, at, title: q.title, idx: P.idx, cat, cats, xv, yv, ent: k ? null : ent,
      noYLab: !!p.share_y && k % P.cols > 0, noXLab: !!p.share_x && k + P.cols < n});
  });
  return svg + '</svg>';
}
// --- the tab ---
function plotDefaults(tpl) {  // (new plots from a template: what the study's runs suggest)
  const runs = plotRuns(), o = app.runPlot.out || {}, axes = o.axes || [], nums = plotFields(o.runs || []).numbers;
  const vary = axes.filter(a => plotDistinct(runs, a).length > 1), numeric = a => runs.length && runs.every(r => plotNum(plotField(r, a)));
  let x = ['nodes', 'ntasks', 'ranks', 'gpus', 'threads'].find(a => vary.includes(a)) || vary.find(numeric) || vary[0] || (plotNum((runs[0] || {}).nnodes) ? 'nodes' : axes[0] || '');
  const time = nums.find(n => /time|elapsed|sec|dur|wall/i.test(n) && n !== 'elapsed_s') || nums.find(n => n !== 'node_hours' && n !== 'elapsed_s') || 'elapsed_s';
  const rate = nums.find(n => /flop|rate|throughput|per_s|bandwidth|gb|perf/i.test(n)) || time;
  const rest = vary.filter(a => a !== x), multi = new Set(runs.map(r => r.target)).size > 1;
  const series = multi ? 'machine' : rest[0] || '', fixed = {};
  rest.filter(a => a !== series).forEach(a => { fixed[a] = plotDistinct(runs, a)[0]; });
  const names = new Set(app.runPlot.plots.map(p => p.name)), uniq = n => { let m = n, i = 2; while (names.has(m)) m = `${n}${i++}`; names.add(m); return m; };
  const base = {template: tpl, x, series, fixed, stat: 'mean', error: 'std', lines: true, markers: true, legend: 'top right'};
  if (tpl === 'strong') return [{...base, name: uniq('strong scaling'), y: [time], as: 'value', scaling: 'strong', x_scale: 'log', y_scale: 'log', ideal: true},
    {...base, name: uniq('efficiency'), y: [time], as: 'efficiency', scaling: 'strong', x_scale: 'log', ideal: true}];
  if (tpl === 'weak') return [{...base, name: uniq('weak scaling'), y: [time], as: 'value', scaling: 'weak', x_scale: 'log', ideal: true},
    {...base, name: uniq('efficiency'), y: [time], as: 'efficiency', scaling: 'weak', x_scale: 'log', ideal: true}];
  if (tpl === 'throughput') return [{...base, name: uniq('throughput'), y: [rate], as: 'per_x', scaling: 'strong', x_scale: 'log', ideal: true}];
  return [{...base, name: uniq('plot'), y: [time], as: 'value', scaling: 'strong', ideal: false}];
}
function plotTabHtml() {
  if (app.runSel && !app.runNew && (!app.runPost || app.runPost.name !== app.runSel)) setTimeout(loadPost, 0);  // (another study: its own)
  if (!app.runPost || app.runPost.name !== app.runSel || !app.runPost.form || !app.runPlot || app.runPlot.name !== app.runSel) {
    if (app.runPost && app.runPost.error && !app.runPost.form) return `<div class="banner err" style="margin-top:8px">${esc(app.runPost.error)}</div>`;
    return '<p class="meta pulse" style="padding:8px">loading…</p>';
  }
  const o = app.runPlot.out, dirty = plotDirty();
  const head = `<div class="row" style="margin:8px 0"><button class="primary${app.runPlot.saving ? ' busy' : ''}" data-plsave ${dirty && !app.runPlot.saving ? '' : 'disabled'}>Save</button>
    <button data-plrevert ${dirty ? '' : 'disabled'}>Revert</button>
    <span class="meta">${dirty ? 'not saved yet: saving writes the plots into study.toml' : app.runPlot.plots.length ? 'as saved' : ''}</span>
    <span style="margin-left:auto" class="row"><select data-pladd style="width:auto" title="A new plot (from a template: change anything after)"><option value="">+ Plot…</option>${PLOT_TPL.map(([k, l]) => `<option value="${k}">${l}</option>`).join('')}</select>
    ${oldHtml(o && (o.runs || []).filter(r => (r.outdated || []).length).length)}${repsHtml(o && o.warmup)}<button class="small" data-plrefresh title="The runs anew (e.g. after more finished)">Refresh</button></span></div>
    <div class="meta">The values of Post-process${postDirty() ? ' <b>as edited there (not saved yet)</b>' : ''}: the completed runs in the results${o && o.warmup ? `, ${repsText()}` : ''}; each point the repeats of its runs combined, its error bar their spread.${o && o.total > (o.runs || []).length ? ` Only the first ${o.runs.length} of ${o.total} runs.` : ''}</div>`;
  if (!o) return head + `<p class="meta${app.runPlot.busy ? ' pulse' : ''}" style="padding:8px">${app.runPlot.busy ? 'taking the values from the runs…' : ''}</p>`;
  if (o.error) return head + `<div class="banner err" style="margin-top:8px">${esc(o.error)}</div>`;
  app.runPlot.cache = [];
  const cards = app.runPlot.plots.map((p, i) => plotCardHtml(p, i)).join('');
  return head + (cards || `<p class="meta" style="padding:8px">No plots yet: <b>+ Plot…</b> — <i>strong scaling</i> (time over ${esc((o.axes || []).includes('nodes') ? 'nodes' : 'the resources')}, log–log, with the ideal line; and the parallel efficiency), <i>weak scaling</i>, <i>throughput</i> (a value per node), or <i>free</i> (any x, any y, any series).</p>`);
}
// an axis's scale (a dropdown), with its base (log, symlog) and linear range (symlog, asinh)
function plotScaleCtl(p, ax, cat = false) {
  if (cat) return `<label title="the x are names, not numbers (categories): no scale">x scale <select disabled style="width:auto"><option>categories</option></select></label>`;
  const sc = plotScale(p, ax), o = (v, cur, l) => `<option value="${esc(v)}" ${String(v) === String(cur) ? 'selected' : ''}>${esc(l)}</option>`;
  const base = ['log', 'symlog'].includes(sc.kind) ? `<label title="the base of the log (auto: 10${ax === 'x' ? '; 2 where the x are powers of 2' : ''})">base <select data-pk="${ax}_base" style="width:auto">${PLOT_BASES.map(([v, l]) => o(v, p[ax + '_base'] === undefined ? '' : String(+p[ax + '_base']), l)).join('')}${p[ax + '_base'] && !PLOT_BASES.some(([v]) => +v === +p[ax + '_base']) ? o(String(p[ax + '_base']), String(p[ax + '_base']), String(p[ax + '_base'])) : ''}</select></label>` : '';
  const lin = ['symlog', 'asinh'].includes(sc.kind) ? `<label title="${sc.kind === 'symlog' ? 'linthresh: linear within ± this (empty: 2)' : 'linear_width: about linear within ± this (empty: 1)'}">linear ± <input type="number" data-pk="${ax}_linthresh" value="${esc(p[ax + '_linthresh'] ?? '')}" placeholder="${sc.kind === 'symlog' ? 2 : 1}" min="0" step="any" style="width:70px"></label>` : '';
  return `<label title="${esc(PLOT_SCALE_TIP)}">${ax} scale <select data-pk="${ax}_scale" style="width:auto">${PLOT_SCALES.map(([v, l]) => o(v, sc.kind, l)).join('')}</select></label>${base}${lin}`;
}
// open or closed, by its place in the list (not saved): the first open at first, a new one or a copy open
const plotOpen = i => (app.runPlot.open || [])[i] ?? i === 0;
function plotOpenSplice(i, del, ...add) { const o = app.runPlot.plots.map((_, j) => plotOpen(j)); o.splice(i, del, ...add); app.runPlot.open = o; }
function plotCardHtml(p, i) {
  const open = plotOpen(i), what = `${(p.y || []).join(', ') || '–'}${p.as && p.as !== 'value' ? ` (${(PLOT_AS.find(a => a[0] === p.as) || [, p.as])[1]})` : ''} over ${p.x || '–'}${p.series ? `, a line per ${p.series}` : ''}${p.panels ? `, a plot per ${p.panels}` : ''}`;
  const head = `<div class="row"><a class="subtog" data-pltog title="${open ? 'Close' : 'Open'}">▸</a><input type="text" data-pk="name" value="${esc(p.name)}" class="mono" style="width:220px;font-weight:600" spellcheck="false" title="its name (also of its downloads)">
      <span class="meta">${esc((PLOT_TPL.find(t => t[0] === p.template) || [, ''])[1])}</span><span class="meta plsum" data-pltog title="Open">${esc(what)}</span>
      <span style="margin-left:auto;gap:4px" class="row"><span class="meta">download</span>
      <button class="small" data-pldl="svg" title="The plot as SVG (light)">SVG</button><button class="small" data-pldl="png" title="The plot as PNG (light, 2×)">PNG</button>
      <button class="small" data-pldl="csv" title="Its points: x, value, error bar, repeats, ideal (CSV)">data</button><button class="small" data-pldl="py" title="A matplotlib script with the data in it: python3 NAME.py writes NAME.pdf and NAME.png">script</button>
      <button class="small" data-plcopy title="A copy of this plot">Copy</button><button class="small" data-plrm title="Remove this plot">Remove</button></span></div>`;
  if (!open) { app.runPlot.cache[i] = null; return `<div class="plotcard closed" data-plot="${i}">${head}</div>`; }
  const runs = plotRuns(), o = app.runPlot.out || {}, {values, numbers} = plotFields(o.runs || []);
  const more = plotRunFields(runs), axes = (o.axes || []).concat(more);  // (machine, commit, version: to fix too)
  const opt = (v, cur, l) => `<option value="${esc(v)}" ${String(v) === String(cur) ? 'selected' : ''}>${esc(l ?? v)}</option>`;
  const sel = (k, cur, opts, title, w) => `<select data-pk="${k}" style="width:auto${w ? ';max-width:' + w : ''}" title="${esc(title || '')}">${opts.map(o2 => Array.isArray(o2) ? opt(o2[0], cur, o2[1]) : opt(o2, cur)).join('')}${opts.some(o2 => String(Array.isArray(o2) ? o2[0] : o2) === String(cur ?? '')) ? '' : opt(cur, cur, `${cur} (not in the runs)`)}</select>`;
  const chk = (k, l, title, def = false) => `<label title="${esc(title)}"><input type="checkbox" data-pk="${k}" ${(p[k] ?? def) ? 'checked' : ''}> ${l}</label>`;
  const txt = (k, ph, w, title) => `<input type="text" data-pk="${k}" value="${esc(p[k] || '')}" placeholder="${esc(ph)}" style="width:${w}" spellcheck="false" title="${esc(title)}">`;
  const xs = [...new Set([...values, ...numbers, 'machine', ...more])];
  const as = p.as || 'value';
  const P = plotAll(p), d = P.d;
  app.runPlot.cache[i] = P;
  const others = [...new Set([...axes.filter(a => a !== p.x && a !== p.series && a !== p.panels && plotDistinct(runs, a).length > 1), ...Object.keys(p.fixed || {}).filter(a => a !== p.panels)])];
  const fixedHtml = others.map(a => `<label title="only the runs with this ${esc(a)} (all: they are mixed into the points)">${esc(a)} <select data-pfix="${esc(a)}" style="width:auto">${opt('', (p.fixed || {})[a] ?? '', 'all')}${plotDistinct(runs, a).map(v => opt(String(v), String((p.fixed || {})[a] ?? ''), String(v))).join('')}</select></label>`).join('');
  const yRows = (p.y || []).map((y, j) => `<span class="row" style="gap:2px">${`<select data-py="${j}" style="width:auto;max-width:200px" title="a number of the runs: a value taken, a derived column, elapsed_s, node_hours">${numbers.map(n => opt(n, y)).join('')}${numbers.includes(y) ? '' : opt(y, y, `${y} (${(sp => sp ? `in ${Object.keys(sp).length} units: choose one` : 'not in the runs')((app.runPost && app.runPost.form ? (pp => splitNames([...pp.extract, ...pp.derive]))(ppPost(app.runPost.form)) : {})[y])})`)}</select>`}${p.y.length > 1 ? `<button class="small" data-pyrm="${j}" title="Remove this y">✕</button>` : ''}</span>`).join('');
  const has = k => p[k] && Object.keys(p[k]).length;
  const mode = plotDark() ? 'dark' : 'light', selS = (attr, cur, opts, title, auto) => `<select ${attr} class="psel${cur ? ' on' : ''}" title="${esc(title)}">${auto ? `<option value="">${esc(auto)}</option>` : ''}${opts.map(([v, l]) => opt(v, cur || '', l)).join('')}</select>`;
  const resets = (has('offsets') ? '<button class="small" data-poffreset title="Every line where its values are again">no shifts</button>' : '')
    + (has('colors') ? '<button class="small" data-pcolreset title="The default colours again">default colours</button>' : '') + (has('line_styles') || has('marker_styles') ? '<button class="small" data-pstyreset title="The lines and markers of the plot again (lines, markers)">default styles</button>' : '') + (has('labels') ? '<button class="small" data-plabreset title="The labels of the line label again">default labels</button>' : '');
  const colors = P.lines.map((l, li) => { const lk = plotLook({...p, line_styles: {}, marker_styles: {}}, l, li); return `<span class="row pline" style="gap:5px"><span class="meta">line</span><input type="color" data-pcol="${esc(l.label)}" value="${plotColor(p, l, li, mode)}" title="the colour of ${esc(l.label)}" style="width:26px;height:20px;padding:0;border:0;background:none"><span class="meta" title="move the line sideways">x-shift</span><input type="number" data-poff="${esc(l.label)}" value="${esc(String((p.offsets || {})[l.label] || 0))}" step="1" min="-200" max="200" class="poff${(p.offsets || {})[l.label] ? ' on' : ''}" title="move ${esc(l.label)} sideways by this many pixels (negative: left), e.g. when its markers lie on top of another line's; its values stay as they are">${selS(`data-plsty="${esc(l.label)}"`, (p.line_styles || {})[l.label], PLOT_LS, `the line of ${l.label} (default: the plot's, lines)`, `${(PLOT_LS.find(x => x[0] === lk.dash) || [, ''])[1]} (plot's)`)}${selS(`data-pmk="${esc(l.label)}"`, (p.marker_styles || {})[l.label], PLOT_MS, `the marker of ${l.label} (default: the plot's, markers: a shape per line)`, `${lk.mark ? (PLOT_MS.find(x => x[0] === lk.mark) || [, ''])[1] : 'no marker'} (plot's)`)}<input type="text" data-plabel="${esc(l.label)}" value="${esc((p.labels || {})[l.label] || '')}" placeholder="${esc(l.text)}" class="plab" spellcheck="false" title="its label in the legend (empty: the line label below, ${esc(p.label || plotLineLabel(p))}); {NAME} of a value is filled in"></span>`; }).join('');
  const fnRows = (p.functions || []).map((f, j) => {
    const e = String(f.expr || '').trim() ? plotExpr(f.expr) : null, c = f.color || PLOT_PAL[mode][(P.lines.length + j) % 8];
    return `<span class="row pline" data-pfn="${j}" style="gap:3px"><span class="meta">y =</span><input type="text" data-fk="expr" value="${esc(f.expr || '')}" placeholder="2*x + 1" class="mono${e && e.error ? ' bad' : ''}" style="width:150px" spellcheck="false" title="${esc(e && e.error ? e.error : 'a function of x: numbers, x, + - * / ^ (2x: 2*x), ( ), pi, e, sqrt, exp, log (natural), log2, log10, abs, sin, cos, tan, min, max, pow')}">
      <input type="color" data-fk="color" value="${c}" title="its colour" style="width:26px;height:20px;padding:0;border:0;background:none">${selS('data-fk="line_style"', f.line_style || 'solid', PLOT_LS, 'its line')}${selS('data-fk="marker"', f.marker || 'none', PLOT_MS, 'its markers: at the x of the plot\'s points')}
      <input type="text" data-fk="label" value="${esc(f.label || '')}" placeholder="${esc(e && !e.error ? `y = ${e.text}` : 'its label')}" class="plab" spellcheck="false" title="its label in the legend; {NAME} of a value is filled in">
      <span class="meta" title="its x range (empty: the plot's points')">x</span><input type="text" data-fk="from" value="${esc(f.from ?? '')}" placeholder="from" style="width:52px" title="from this x (empty: the smallest x of the points)"><span class="meta">–</span><input type="text" data-fk="to" value="${esc(f.to ?? '')}" placeholder="to" style="width:52px" title="to this x (empty: the largest x of the points)">
      <button class="small" data-pfnrm="${j}" title="Remove this function">✕</button></span>`;
  }).join('');
  const vars = d.vars || {}, perLine = [...(p.series ? [p.series] : []), ...('y' in vars ? [] : ['y'])];
  const chips = [...Object.keys(vars).filter(n => n !== p.series && n !== p.panels).map(n => [n, n === 'nruns' && !plotFields(plotRuns()).values.includes(n) ? `the number of runs in the plot (${vars[n]}; in a line's label: of the line)` : `${n} = ${vars[n]}`]), ...perLine.map(n => [n, `${n}: each line's`]),
    ...(p.panels ? [[p.panels, `${p.panels}: each plot's (of the plot series: in its title, its lines' labels)`]] : [])];
  const chipsHtml = chips.length ? `<div class="row meta" style="gap:6px;margin:2px 0 4px">in these texts: ${chips.map(([n, t]) => `<a class="phchip" data-plph="{${esc(n)}}" title="${esc(t)}: insert {${esc(n)}} at the cursor${n === 'nruns' ? '' : ` (a part of 4x8: {${esc(n)}[0]}, {${esc(n)}[1]})`}"><code>{${esc(n)}}</code></a>`).join(' ')}</div>` : '';
  const pk = app.runPlot.pick && app.runPlot.pick.i === i ? app.runPlot.pick : null, pq = pk && P.list[pk.k || 0], pd = pq && pq.d;
  const pick = pd && pd.lines[pk.li] && pd.lines[pk.li].pts[pk.pi];
  const pickHtml = pick ? `<div class="plotpick"><div class="row">${P.panels ? `<span class="meta">${esc(pq.title)}:</span> ` : ''}<b>${esc(pd.lines[pk.li].text)}</b> <span class="meta">at ${esc(p.x)} = ${esc(plotFmt(pick.x))}: ${pick.runs.length} run${pick.runs.length > 1 ? 's' : ''} (${esc(plotLabelY(p) === (p.y || []).join(', ') ? '' : 'the y of each run: ')}${esc(pd.lines[pk.li].y)})</span><button class="small" data-plpickx style="margin-left:auto">Close</button></div>
    <table class="runs"><tr><th>run</th><th class="num">y</th><th></th></tr>${pick.runs.map(r => `<tr><td class="mono">${esc(r.name)}${r.state && r.state !== 'completed' ? ' ' + badge(r.state) : ''}</td><td class="num mono">${esc(plotFmt(r.y))}</td><td><button class="small" data-plout="${esc(r.name)}" title="Leave this run out of the results (Post-process → Runs: unticked there; saved with Post-process)">Leave out</button></td></tr>`).join('')}</table></div>` : '';
  return `<div class="plotcard" data-plot="${i}">
    ${head}
    <div class="plotctl"><label>x ${sel('x', p.x, xs, 'along the x-axis: a value of the runs, or a number', '180px')}</label>${plotScaleCtl(p, 'x', d.cat)}
      <label>y ${yRows}</label><button class="small" data-pyadd title="Another number on the same axis (same unit)">+ y</button>${plotScaleCtl(p, 'y')}
      <label>as ${sel('as', as, PLOT_AS, 'speedup t₀/t and the efficiency take the time at the smallest x of each line as t₀ (strong: t₀·x₀/(x·t); weak: t₀/t); per x: the value divided by x (e.g. GFLOP/s per node)')}</label>
      ${as !== 'value' && as !== 'per_x' || p.ideal ? `<label>scaling ${sel('scaling', p.scaling || 'strong', [['strong', 'strong'], ['weak', 'weak']], 'strong: the same problem on more (ideal: t₀·x₀/x); weak: the problem grows with x (ideal: t₀)')}</label>` : ''}
      ${chk('ideal', 'ideal line', 'the ideal of each line, from its first point (dashed)')}</div>
    <div class="plotctl"><label title="a plot per value of this, side by side (columns of them in a row); in each the lines of the series">plot series ${sel('panels', p.panels || '', [['', 'none'], ...more.filter(v => v !== p.x && v !== p.series).map(v => [v, v]), ...values.filter(v => v !== p.x && v !== p.series).map(v => [v, v])], 'a plot per value of this, side by side (a plot series)')}</label>
      ${p.panels ? `<label title="the plots in a row; then the next row (empty: ${Math.min(P.list.length || 1, 3)})">columns <input type="number" data-pk="columns" value="${esc(p.columns ?? '')}" placeholder="${Math.min(P.list.length || 1, 3)}" min="1" step="1" style="width:56px"></label>
        ${chk('share_x', 'shared x', 'one x-axis range in all the plots (its numbers under the bottom row only)')}${chk('share_y', 'shared y', 'one y-axis range in all the plots (its numbers in the left column only)')}
        <label>plot title ${txt('panel_title', `${p.panels} = {${p.panels}}`, '150px', 'the title of each plot: {NAME} of its value filled in; the figure\'s title (title, below) above them all')}</label>` : ''}</div>
    <div class="plotctl"><label>series ${sel('series', p.series || '', [['', 'none'], ...more.filter(v => v !== p.x && v !== p.panels).map(v => [v, v]), ...values.filter(v => v !== p.x && v !== p.panels).map(v => [v, v])], 'a line (and colour) per value of this')}</label>
      ${fixedHtml ? `<span class="meta">fixed:</span>${fixedHtml}` : ''}</div>
    <div class="plotctl"><label>point ${sel('stat', p.stat || 'mean', [['mean', 'mean'], ['median', 'median'], ['min', 'minimum']], 'how the repeats of a point make the point')}</label>
      <label>error bars ${sel('error', p.error || 'std', PLOT_ERR, 'the spread of the repeats: standard deviation; standard error of the mean (σ/√n); 95% confidence interval of the mean (t-distribution); their minimum and maximum; derived (speedup, efficiency): the relative errors of t₀ and t combined')}</label>
      ${chk('lines', 'lines', 'lines between the points', true)}${chk('markers', 'markers', 'a marker on each point (a shape per line)', true)}
      <label>legend ${sel('legend', p.legend || 'top right', ['top right', 'top left', 'bottom right', 'bottom left', 'none'])}</label></div>
    <div class="plotctl"><label>title ${txt('title', p.name, '200px', 'empty: its name; {NAME} of a value with one value in the plot is filled in (e.g. N = {N}), and arithmetic of it as in a placeholder (V = {prod(lattice)})')}</label><label>x label ${txt('xlabel', p.x, '150px', 'e.g. nodes; {NAME} of a value is filled in')}</label><label>y label ${txt('ylabel', plotLabelY({...p, ylabel: ''}), '180px', 'e.g. time per step [s]; {NAME} of a value is filled in')}</label>
      ${P.lines.length > 1 || p.label ? `<label>line label ${txt('label', plotLineLabel(p), '170px', 'the label of each line in the legend: {NAME} of its series value, {y} its number, {nruns} its runs, or a value with one value in the plot (a line\'s own label: beside its colour)')}</label>` : ''}</div>
    ${chipsHtml}${colors ? `<div class="plotctl plines">${colors}${resets ? `<span class="row" style="gap:6px">${resets}</span>` : ''}</div>` : ''}
    <div class="plotctl plines">${fnRows}<button class="small" data-pfnadd title="A line y = f(x) drawn into the plot, e.g. 2*x + 1 (its colour, line, markers, label as a line's)">+ function</button></div>
    <div class="plotfig" data-fig="${i}">${plotFigHtml(p, i, P)}</div>${pickHtml}<div class="plottip"></div></div>`;
}
function plotFigHtml(p, i, P) {
  P = P || plotAll(p); app.runPlot.cache[i] = P;
  const warn = (P.warn.length ? `<div class="banner warn" style="margin:6px 0">${itemsHtml(P.warn, x => x)}</div>` : '') + (P.note ? `<p class="meta" style="margin:4px 0">${esc(P.note)}</p>` : '');
  if (P.none) return warn + `<p class="meta" style="padding:8px">${P.none}</p>`;
  return warn + plotFigSvg(p, P, plotDark() ? 'dark' : 'light');
}
function rerenderPlot() { const el = $('#pl'); if (el) el.innerHTML = plotTabHtml(); }
function rerenderPlotCard(i) {
  if (rerenderPlotCard.busy) return;  // (a field left while the card is drawn anew: its change is in already)
  rerenderPlotCard.busy = true;
  try { plotCardAnew(i); } finally { rerenderPlotCard.busy = false; }
}
function plotCardAnew(i) {
  const c = document.querySelector(`.plotcard[data-plot="${i}"]`);
  if (!c) return rerenderPlot();
  const ae = document.activeElement, k = ae && c.contains(ae) ? ae.dataset.pk || null : null;
  c.outerHTML = plotCardHtml(app.runPlot.plots[i], i);
  updatePlotHead();
  if (k) { const e = document.querySelector(`.plotcard[data-plot="${i}"] [data-pk="${k}"]`); if (e) e.focus(); }
}
function updatePlotHead() {
  const sv = $('[data-plsave]'), rv = $('[data-plrevert]'), dirty = plotDirty();
  if (sv) sv.disabled = !dirty || app.runPlot.saving; if (rv) rv.disabled = !dirty;
  const m = sv && sv.parentElement.querySelector('.meta'); if (m) m.textContent = dirty ? 'not saved yet: saving writes the plots into study.toml' : app.runPlot.plots.length ? 'as saved' : '';
}
function ppPost() {  // (the post-processing as edited, to try: every value named)
  const nm = ppNames(app.runPost.form);
  return {extract: app.runPost.form.extract.map((e, i) => ({...e, name: nm[i]})).filter(e => e.regex || e.column || e.key), derive: app.runPost.form.derive.filter(x => x.name && x.expr), combine: app.runPost.form.combine, only: app.runPost.form.only || '', leave_out: app.runPost.form.leave_out || []};
}
async function loadPlotData() {
  if (!app.runPost || !app.runPost.form || !app.runPlot || app.runPlot.name !== app.runSel) return;
  const seq = app.runPlot.seq = (app.runPlot.seq || 0) + 1;
  app.runPlot.busy = true; if (!app.runPlot.out) rerenderPlot();
  let out;
  try { out = await api(`/api/study/${encodeURIComponent(app.runSel)}/process`, {post: {...ppPost(), combine: ''}, all: true, trial: trialArg(), outdated: true}); }
  catch (e) { out = {error: e.message}; }
  if (seq !== app.runPlot.seq || app.runTab !== 'plot') return;
  app.runPlot.busy = false; app.runPlot.out = out; rerenderPlot();
}
// --- downloads: made here (light) ---
function plotSave(name, blob) { const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000); }
const studyTitle = () => (app.runData && app.runData.name === app.runSel && app.runData.title) || app.runSel;  // (the name shown; runSel: its id)
const plotFile = p => `${studyTitle()}-${String(p.name || 'plot').trim()}`.replace(/[^\w.-]+/g, '_');
const PLOT_CSV = ['series', 'y', 'value', 'low', 'high', 'repeats', 'ideal'];
const plotPanelCol = p => PLOT_CSV.includes(p.panels) ? 'plot' : p.panels;  // (a plot series: the column of each plot's value)
function plotCsv(p, P) {
  const q = v => /[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v), f = v => plotNum(v) ? String(+v.toPrecision(10)) : '';
  const rows = [[...(P.panels ? [plotPanelCol(p)] : []), 'series', 'y', p.x, 'value', 'low', 'high', 'repeats', 'ideal']];
  for (const pq of P.list) for (const l of pq.d.lines) l.pts.forEach((pt, j) => rows.push([...(P.panels ? [pq.v] : []), l.text, l.y, P.d.cat ? pt.x : f(pt.x), f(pt.y), f(pt.lo), f(pt.hi), pt.n, l.ideal[j] ? f(l.ideal[j][1]) : '']));
  return rows.map(r => r.map(q).join(',')).join('\n') + '\n';
}
function plotPy(p, P) {
  const d = P.d, xsc = plotScale(p, 'x'), ysc = plotScale(p, 'y');
  const pyScale = (ax, sc, b) => sc.kind === 'log' ? `ax.set_${ax}scale("log"${b !== 10 ? `, base=${b}` : ''})\n`
    : sc.kind === 'symlog' ? `ax.set_${ax}scale("symlog"${b !== 10 ? `, base=${b}` : ''}${sc.lin ? `, linthresh=${sc.lin}` : ''})\n`
    : sc.kind === 'logit' ? `ax.set_${ax}scale("logit")\n` : sc.kind === 'asinh' ? `ax.set_${ax}scale("asinh"${sc.lin ? `, linear_width=${sc.lin}` : ''})\n` : '';
  const has = o => !!o && Object.keys(o).length > 0, ind = t => t.replace(/^(?=.)/gm, '    ');
  const py = v => JSON.stringify(v), name = plotFile(p);
  const loc = {'top right': 'upper right', 'top left': 'upper left', 'bottom right': 'lower right', 'bottom left': 'lower left'}[p.legend || 'top right'];
  const ls = P.list.flatMap(q => q.d.lines), two = !d.cat && ls.flatMap(l => l.pts).every(q => Number.isInteger(Math.log2(q.x)));
  const colors = {}, marks = {}, styles = {};
  for (const q of P.list) q.d.lines.forEach((l, li) => {  // (a line: the same colour, line and marker in each plot)
    const j = P.idx ? P.idx.get(l.label) ?? li : li, lk = plotLook(p, l, j);
    if (!(l.text in colors)) {
      colors[l.text] = plotColor(p, l, j, 'light'); styles[l.text] = PLOT_PYLS[lk.dash];
      marks[l.text] = PLOT_PYMK[lk.mark || (!lk.own && lk.dash !== 'none' && l.pts.length === 1 ? PLOT_MARKS[j % PLOT_MARKS.length] : '')] || '';
    }
  });
  const fns = d.cat ? [] : plotFns(p, P.lines.length, 'light', d.vars), pyNum = v => v === null ? 'None' : String(v);
  const title = plotTitle(p, d), legend = loc && (P.lines.length > 1 || (p.y || []).length > 1 || fns.length > 0);
  const axes = `${d.cat ? 'ax.set_xmargin(0.15)\n' : ''}${d.cat ? '' : pyScale('x', xsc, xsc.base || (two ? 2 : 10))}${pyScale('y', ysc, ysc.base || 10)}${ysc.kind === 'log' ? `ax.yaxis.set_major_formatter(LogFormatter(${(ysc.base || 10) !== 10 ? `base=${ysc.base}, ` : ''}labelOnlyBase=False))\nax.yaxis.set_minor_formatter(LogFormatter(${(ysc.base || 10) !== 10 ? `base=${ysc.base}, ` : ''}labelOnlyBase=False, minor_thresholds=(2, 0.6)))\n` : ''}${ysc.kind === 'linear' ? 'ax.set_ylim(bottom=min(0, ax.get_ylim()[0]))\n' : ''}${two && xsc.kind === 'log' && (xsc.base || 2) === 2 && !d.cat ? `ax.set_xticks(sorted({num(r[${py(p.x)}]) for r in ${P.panels && p.share_x ? 'ROWS' : 'rows'}}))\nax.get_xaxis().set_major_formatter(plt.ScalarFormatter())\n` : ''}ax.grid(True, alpha=0.3)\n`;
  const main = !P.panels ? `fig, ax = plt.subplots(figsize=(7.6, 4.4))
draw(ax, ROWS)
ax.set_xlabel(XLABEL)
ax.set_ylabel(YLABEL)
ax.set_title(${py(title)}, loc="left")
${legend ? `ax.legend(*ordered(*ax.get_legend_handles_labels()), loc=${py(loc)})\n` : ''}` : `PLOTS = ${py(P.list.filter(q => !q.d.none).map(q => [String(q.v), q.title]))}  # (each plot: its ${p.panels}, its title)
${(({pw, ph}) => `COLUMNS = ${P.cols}
fig, axes = plt.subplots(${P.rows}, COLUMNS, figsize=(${pw / 100 * P.cols}, ${ph / 100 * P.rows + (title ? .4 : 0)}), sharex=${p.share_x ? 'True' : 'False'}, sharey=${p.share_y ? 'True' : 'False'}, squeeze=False)`)(plotDims(p, P))}
for k, (key, title) in enumerate(PLOTS):
    ax = axes[k // COLUMNS][k % COLUMNS]
    draw(ax, [r for r in ROWS if r[${py(plotPanelCol(p))}] == key])
    ax.set_title(title, loc="left", fontsize=11)
    if ${p.share_x ? 'k + COLUMNS >= len(PLOTS)' : 'True'}:  # (shared x: under the bottom row only)
        ax.set_xlabel(XLABEL)
        ax.xaxis.set_tick_params(labelbottom=True)
    if ${p.share_y ? 'k % COLUMNS == 0' : 'True'}:  # (shared y: in the left column only)
        ax.set_ylabel(YLABEL)
for ax in axes.flat[len(PLOTS):]:
    ax.set_visible(False)
${legend ? `handles = {}  # (the legend: each line once, in the first plot)
for ax in axes.flat[:len(PLOTS)]:
    for h, label in zip(*ax.get_legend_handles_labels()):
        handles.setdefault(label, h)
axes[0][0].legend(*ordered(list(handles.values()), list(handles.keys())), loc=${py(loc)})
` : ''}${title ? `fig.suptitle(${py(title)}, x=0.01, ha="left", fontweight="bold")\n` : ''}`;
  return `#!/usr/bin/env python3
"""${title.replace(/\\/g, '\\\\').replace(/"""/g, '\\"\\"\\"')}: study ${studyTitle()}, as shipyard's tab Plot drew it. python3 ${name}.py writes ${name}.pdf and ${name}.png.
The points: ${PLOT_ERR.find(e => e[0] === (p.error || 'std'))[1]} error bars, ${p.stat || 'mean'} of the repeats (the data below: also the plot's "data" download)${P.panels ? `; a plot per ${p.panels}` : ''}."""
import csv
import io

import matplotlib.pyplot as plt
${fns.length ? 'from math import cos, e, exp, log, log2, log10, pi, sin, sqrt, tan  # noqa: F401 (the functions\' names)\n' : ''}${has(p.offsets) ? 'from matplotlib.transforms import ScaledTranslation\n' : ''}${ysc.kind === 'log' ? 'from matplotlib.ticker import LogFormatter\n' : ''}
DATA = """${plotCsv(p, P).replace(/\\/g, '\\\\').replace(/"""/g, '\\"\\"\\"')}"""
COLORS = ${py(colors)}
MARKERS = ${py(marks)}  # ("": none)
LINESTYLES = ${py(styles)}
${fns.length ? `FUNCTIONS = [  # (y = f(x), drawn into ${P.panels ? 'each plot' : 'the plot'} over the x of its points, or from, to)
${fns.map(f => `    dict(f=lambda x: ${f.e.py}, label=${py(f.label)}, color=${py(f.c)}, linestyle=${py(PLOT_PYLS[f.look.dash])}, marker=${py(PLOT_PYMK[f.look.mark] || '')}, start=${pyNum(f.from)}, end=${pyNum(f.to)}),`).join('\n')}
]
LOG_X = ${!d.cat && xsc.kind === 'log' ? 'True' : 'False'}  # (the functions' points: evenly along a log x-axis)
` : ''}
CATEGORIES = ${d.cat ? 'True' : 'False'}  # (x: names, not numbers)
XLABEL = ${py(plotXText(p, d))}
YLABEL = ${py(plotYText(p, d))}
${has(p.offsets) ? `OFFSETS = ${py(Object.fromEntries(ls.filter(l => (p.offsets || {})[l.label]).map(l => [l.text, p.offsets[l.label] / 100])))}  # (lines moved sideways by hand, in inches: their values as they are)\n` : ''}
ROWS = list(csv.DictReader(io.StringIO(DATA)))
ORDER = ${py([...new Set([...ls.map(l => l.text), ...fns.map(f => f.label)])])}  # (the legend: the lines, then the functions)
num = lambda v: float(v) if v != "" else float("nan")  # noqa: E731


def ordered(handles, labels):
    """The legend's entries in the order of ORDER."""
    pairs = sorted(zip(handles, labels), key=lambda hl: ORDER.index(hl[1]) if hl[1] in ORDER else len(ORDER))
    return [h for h, _ in pairs], [label for _, label in pairs]


def draw(ax, rows):
    """The lines of a plot: rows, those of DATA in it."""
    for label in dict.fromkeys(r["series"] for r in rows):
        rs = [r for r in rows if r["series"] == label]
        x = [r[${py(p.x)}] if CATEGORIES else num(r[${py(p.x)}]) for r in rs]
        y = [num(r["value"]) for r in rs]
        err = [[v - num(r["low"]) for v, r in zip(y, rs)], [num(r["high"]) - v for v, r in zip(y, rs)]]
        ax.errorbar(x, y, yerr=err, color=COLORS.get(label), marker=MARKERS.get(label) or None, markersize=5,
                    linestyle=LINESTYLES.get(label, "-"), linewidth=1.8, capsize=3, label=label${has(p.offsets) ? `,
                    transform=ax.transData + ScaledTranslation(OFFSETS.get(label, 0), 0, fig.dpi_scale_trans)` : ''})
        if any(r["ideal"] for r in rs):
            ax.plot(x, [num(r["ideal"]) for r in rs], linestyle="--", linewidth=1.2, color=COLORS.get(label), alpha=0.6)
${fns.length ? `    xs = sorted({num(r[${py(p.x)}]) for r in rows if r[${py(p.x)}] != ""})
    for fn in FUNCTIONS:
        lo = fn["start"] if fn["start"] is not None else (xs[0] if xs else None)
        hi = fn["end"] if fn["end"] is not None else (xs[-1] if xs else None)
        if lo is None or hi is None or hi < lo:
            continue
        if LOG_X and lo > 0:
            grid = [lo * (hi / lo) ** (k / 240) for k in range(241)]
        else:
            grid = [lo + (hi - lo) * k / 240 for k in range(241)]
        at = [x for x in xs if lo <= x <= hi]  # (its markers: at the x of the points)
        grid = sorted(set(grid) | set(at))

        def val(x, f=fn["f"]):
            try:
                return float(f(x))
            except (ArithmeticError, ValueError, TypeError):
                return float("nan")
        ax.plot(grid, [val(x) for x in grid], color=fn["color"], linestyle=fn["linestyle"], linewidth=1.6,
                marker=fn["marker"] or None, markevery=[grid.index(x) for x in at], markersize=5, label=fn["label"])
` : ''}${ind(axes)}

${main}fig.tight_layout()
fig.savefig(${py(name + '.pdf')})
fig.savefig(${py(name + '.png')}, dpi=200)
`;
}
function plotDownload(i, kind) {
  const p = app.runPlot.plots[i], P = plotAll(p), name = plotFile(p), {W, H} = plotDims(p, P);
  if (P.none) return toast('Nothing to download: the plot has no points');
  if (kind === 'csv') return plotSave(name + '.csv', new Blob([plotCsv(p, P)], {type: 'text/csv'}));
  if (kind === 'py') return plotSave(name + '.py', new Blob([plotPy(p, P)], {type: 'text/x-python'}));
  const svg = plotFigSvg(p, P, 'light', false);
  if (kind === 'svg') return plotSave(name + '.svg', new Blob([svg], {type: 'image/svg+xml'}));
  const img = new Image();
  img.onload = () => {
    const c = document.createElement('canvas'); c.width = W * 2; c.height = H * 2;
    const g = c.getContext('2d'); g.scale(2, 2); g.drawImage(img, 0, 0);
    c.toBlob(b => plotSave(name + '.png', b), 'image/png');
  };
  img.onerror = () => toast('The PNG could not be made: download the SVG', 6000);
  img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
}
// --- editing ---
function plotSet(i, k, v) {
  const p = app.runPlot.plots[i], old = p[k];
  if (k === 'panels' && old && v !== old && String(p.panel_title || '').includes(`{${old}`)) delete p.panel_title;  // (its title: of the plot series before)
  if (/^[xy]_(base|linthresh)$/.test(k) && v !== '' && v !== undefined) v = +v > 0 ? +v : '';
  if (v === '' || v === undefined) delete p[k]; else p[k] = v;
  if (/^[xy]_scale$/.test(k) && v === 'linear') delete p[k];
  if (k === 'columns' && p.columns !== undefined) { const c = Math.round(+p.columns); if (c >= 1) p.columns = c; else delete p.columns; }
  if ((k === 'x' || k === 'series') && p.panels === v) delete p.panels;  // (x, series: not also a plot each)
  if (k === 'x' || k === 'series' || k === 'panels') {  // (what is x, series or a plot each is no longer fixed)
    const f = {...(p.fixed || {})}; delete f[p.x]; delete f[p.series]; delete f[p.panels]; p.fixed = f;
  }
}
$('#run-view').addEventListener('input', ev => {
  const t = ev.target, c = t.closest('.plotcard');
  if (app.runPlot && c && t.matches('input[data-poff]')) {  // (a line moved sideways: the figure only, the field keeps its focus)
    const i = +c.dataset.plot, p = app.runPlot.plots[i], o = {...(p.offsets || {})}, v = Math.max(-200, Math.min(200, Math.round(+t.value || 0)));
    if (v) o[t.dataset.poff] = v; else delete o[t.dataset.poff];
    if (Object.keys(o).length) p.offsets = o; else delete p.offsets;
    t.classList.toggle('on', !!v);
    const fig = c.querySelector('.plotfig'); if (fig) fig.innerHTML = plotFigHtml(p, i);
    return updatePlotHead();
  }
  if (app.runPlot && c && t.matches('[data-pfn] input[type=text][data-fk]')) {  // (a function's formula, label, range: the figure only)
    const i = +c.dataset.plot, p = app.runPlot.plots[i], j = +t.closest('[data-pfn]').dataset.pfn, f = (p.functions || [])[j];
    if (!f) return;
    if (t.value.trim() || t.dataset.fk === 'expr') f[t.dataset.fk] = t.value.trim(); else delete f[t.dataset.fk];
    if (t.dataset.fk === 'expr') {
      const e = f.expr ? plotExpr(f.expr) : null;
      t.classList.toggle('bad', !!(e && e.error));
      t.title = e && e.error ? e.error : 'a function of x';
      const lab = t.closest('[data-pfn]').querySelector('[data-fk="label"]'); if (lab) lab.placeholder = e && !e.error ? `y = ${e.text}` : 'its label';
    }
    const fig = c.querySelector('.plotfig'); if (fig) fig.innerHTML = plotFigHtml(p, i);
    return updatePlotHead();
  }
  if (!app.runPlot || !c || !t.matches('input[type=text][data-pk], input[type=text][data-plabel]')) return;
  const i = +c.dataset.plot;
  if (t.dataset.plabel !== undefined) {  // (a line's own label: an empty one is the line label's)
    const p = app.runPlot.plots[i], l = {...(p.labels || {})};
    if (t.value.trim()) l[t.dataset.plabel] = t.value.trim(); else delete l[t.dataset.plabel];
    if (Object.keys(l).length) p.labels = l; else delete p.labels;
    const fig = c.querySelector('.plotfig'); if (fig) fig.innerHTML = plotFigHtml(p, i);
    return updatePlotHead();
  }
  plotSet(i, t.dataset.pk, t.dataset.pk === 'name' ? t.value : t.value.trim());
  if (t.dataset.pk === 'name') app.runPlot.plots[i].name = t.value;
  const fig = c.querySelector('.plotfig'); if (fig) fig.innerHTML = plotFigHtml(app.runPlot.plots[i], i);
  updatePlotHead();
});
$('#run-view').addEventListener('focusin', ev => {  // (the text a value chip goes into)
  const t = ev.target;
  if (app.runPlot && t.closest && t.closest('.plotcard') && t.matches('input[type=text]:not([data-pk="name"])')) app.runPlot.lastText = t;
});
$('#run-view').addEventListener('change', ev => {
  const t = ev.target;
  if (!app.runPlot || !t.closest('#pl')) return;
  if (t.matches('[data-pladd]')) {
    if (!t.value) return;
    const add = plotDefaults(t.value); plotOpenSplice(app.runPlot.plots.length, 0, ...add.map(() => true));
    app.runPlot.plots.push(...add); t.value = ''; rerenderPlot();
    const cs = document.querySelectorAll('.plotcard'); if (cs.length) cs[cs.length - 1].scrollIntoView({block: 'nearest'});
    return;
  }
  const c = t.closest('.plotcard'); if (!c) return;
  const i = +c.dataset.plot, p = app.runPlot.plots[i];
  if (t.matches('input[type=text], input[data-poff]')) return;
  if (t.matches('[data-pk]')) plotSet(i, t.dataset.pk, t.type === 'checkbox' ? t.checked : t.value);
  else if (t.matches('[data-py]')) p.y[+t.dataset.py] = t.value;
  else if (t.matches('[data-pfix]')) { const f = {...(p.fixed || {})}; if (t.value === '') delete f[t.dataset.pfix]; else { const v = plotDistinct(plotRuns(), t.dataset.pfix).find(x => String(x) === t.value); f[t.dataset.pfix] = v ?? t.value; } p.fixed = f; }
  else if (t.matches('[data-pcol]')) p.colors = {...(p.colors || {}), [t.dataset.pcol]: t.value};
  else if (t.matches('[data-plsty], [data-pmk]')) {  // (a line's own line or marker; empty: the plot's)
    const k = t.dataset.plsty !== undefined ? 'line_styles' : 'marker_styles', l = t.dataset.plsty ?? t.dataset.pmk, o = {...(p[k] || {})};
    if (t.value) o[l] = t.value; else delete o[l];
    if (Object.keys(o).length) p[k] = o; else delete p[k];
  }
  else if (t.matches('[data-pfn] [data-fk]')) { const f = (p.functions || [])[+t.closest('[data-pfn]').dataset.pfn]; if (f) f[t.dataset.fk] = t.value; }
  app.runPlot.pick = null;
  rerenderPlotCard(i);
});
$('#run-view').addEventListener('click', async ev => {
  const t = ev.target;
  if (!app.runPlot || !t.closest('#pl')) return;
  if (t.closest('[data-plrefresh]')) return loadPlotData();
  if (t.closest('[data-plrevert]')) { app.runPlot.plots = JSON.parse(app.runPlot.orig); app.runPlot.pick = null; app.runReps = null; return rerenderPlot(); }
  if (t.closest('[data-plsave]')) {
    const bad = app.runPlot.plots.find(p => !String(p.name || '').trim());
    if (bad) return toast('Each plot needs a name', 6000);
    app.runPlot.saving = true; updatePlotHead();
    try {
      const shown = repsArg();
      await api(`/api/study/${encodeURIComponent(app.runSel)}/plots`, {plots: app.runPlot.plots, show_repeats: shown});
      app.runPlot.orig = JSON.stringify(app.runPlot.plots); if (app.runData) app.runData.show_repeats = shown; app.runReps = null; toast('Plots saved'); app.runFormFor = undefined;
    }
    catch (e) { toast(e.message, 8000); }
    app.runPlot.saving = false; return updatePlotHead();
  }
  const c = t.closest('.plotcard'); if (!c) return;
  const i = +c.dataset.plot, p = app.runPlot.plots[i];
  const dl = t.closest('[data-pldl]'); if (dl) return plotDownload(i, dl.dataset.pldl);
  if (t.closest('[data-pltog]')) { plotOpenSplice(i, 1, !plotOpen(i)); if (app.runPlot.pick && app.runPlot.pick.i === i) app.runPlot.pick = null; return rerenderPlotCard(i); }
  if (t.closest('[data-plrm]')) { plotOpenSplice(i, 1); app.runPlot.plots.splice(i, 1); app.runPlot.pick = null; return rerenderPlot(); }
  if (t.closest('[data-plcopy]')) {
    const q = JSON.parse(JSON.stringify(p)), names = new Set(app.runPlot.plots.map(x => x.name)); let n = 2; while (names.has(`${p.name} ${n}`)) n++;
    q.name = `${p.name} ${n}`; plotOpenSplice(i + 1, 0, true); app.runPlot.plots.splice(i + 1, 0, q); return rerenderPlot();
  }
  if (t.closest('[data-pyadd]')) { const nums = plotFields((app.runPlot.out || {}).runs || []).numbers; p.y = [...(p.y || []), nums.find(n => !(p.y || []).includes(n)) || nums[0] || 'elapsed_s']; return rerenderPlotCard(i); }
  if (t.closest('[data-pyrm]')) { p.y.splice(+t.closest('[data-pyrm]').dataset.pyrm, 1); return rerenderPlotCard(i); }
  if (t.closest('[data-pcolreset]')) { delete p.colors; return rerenderPlotCard(i); }
  if (t.closest('[data-poffreset]')) { delete p.offsets; return rerenderPlotCard(i); }
  if (t.closest('[data-plabreset]')) { delete p.labels; return rerenderPlotCard(i); }
  if (t.closest('[data-pstyreset]')) { delete p.line_styles; delete p.marker_styles; return rerenderPlotCard(i); }
  if (t.closest('[data-pfnadd]')) { p.functions = [...(p.functions || []), {expr: ''}]; rerenderPlotCard(i); const e = document.querySelectorAll(`.plotcard[data-plot="${i}"] [data-pfn] [data-fk="expr"]`); if (e.length) e[e.length - 1].focus(); return; }
  if (t.closest('[data-pfnrm]')) { p.functions.splice(+t.closest('[data-pfnrm]').dataset.pfnrm, 1); if (!p.functions.length) delete p.functions; return rerenderPlotCard(i); }
  const ph = t.closest('[data-plph]');
  if (ph) {  // (a value at the cursor of the text last typed in: the title if none)
    const ae = app.runPlot.lastText && c.contains(app.runPlot.lastText) ? app.runPlot.lastText : c.querySelector('[data-pk="title"]');
    const a = ae.selectionStart ?? ae.value.length, b = ae.selectionEnd ?? a;
    ae.value = ae.value.slice(0, a) + ph.dataset.plph + ae.value.slice(b);
    ae.focus(); ae.setSelectionRange(a + ph.dataset.plph.length, a + ph.dataset.plph.length);
    return ae.dispatchEvent(new Event('input', {bubbles: true}));
  }
  if (t.closest('[data-plpickx]')) { app.runPlot.pick = null; return rerenderPlotCard(i); }
  const out = t.closest('[data-plout]');
  if (out) {  // (a run left out: as unticking it in Post-process)
    app.runPost.form.leave_out = [...new Set([...(app.runPost.form.leave_out || []), out.dataset.plout])];
    toast('Left out: saved with Post-process (Save there)', 5000);
    return rerenderPlot();
  }
  const pt = t.closest('[data-pt]');
  if (pt) { const [k, li, pi] = pt.dataset.pt.split(':').map(Number); app.runPlot.pick = {i, k, li, pi}; return rerenderPlotCard(i); }
});
$('#run-view').addEventListener('mousemove', ev => {
  if (!app.runPlot) return;
  const c = ev.target.closest && ev.target.closest('.plotcard'); if (!c) return;
  const tip = c.querySelector('.plottip'), pt = ev.target.closest('[data-pt]');
  if (!tip) return;  // (a closed plot)
  if (!pt) { tip.style.display = 'none'; return; }
  const i = +c.dataset.plot, p = app.runPlot.plots[i], P = app.runPlot.cache[i], [k, li, pi] = pt.dataset.pt.split(':').map(Number);
  const pq = P && P.list[k], l = pq && pq.d.lines[li], q = l && l.pts[pi]; if (!q) return;
  const err = q.hi > q.lo ? (Math.abs(q.hi - q.y - (q.y - q.lo)) < 1e-9 * Math.abs(q.y || 1) ? ` ± ${plotFmt(q.hi - q.y)}` : ` (${plotFmt(q.lo)} – ${plotFmt(q.hi)})`) : '';
  tip.innerHTML = `${P.panels ? `<span class="meta">${esc(pq.title)}</span><br>` : ''}<b>${esc(l.label)}</b><br>${esc(p.x)} = ${esc(plotFmt(q.x))}${esc(unitOf(p.x) ? ' ' + unitOf(p.x) : '')}<br>${esc((p.y || []).length > 1 ? l.y : plotLabelY(p).replace(/ \[[^\]]*\]$/, ''))} = <b>${esc(plotFmt(q.y))}</b>${esc(err)}${esc((p.as || 'value') === 'value' && unitOf(l.y) ? ' ' + unitOf(l.y) : '')}<br><span class="meta">${q.n} repeat${q.n > 1 ? 's' : ''}${q.n > 1 && (p.as || 'value') === 'value' ? `, σ ${esc(plotFmt(q.sd))}` : ''} · click: its runs</span>`;
  const r = c.getBoundingClientRect();
  tip.style.display = 'block';
  const x = ev.clientX - r.left + 14, y = ev.clientY - r.top + 14;
  tip.style.left = Math.min(x, r.width - tip.offsetWidth - 6) + 'px'; tip.style.top = y + 'px';
});
$('#run-view').addEventListener('mouseleave', () => document.querySelectorAll('.plottip').forEach(t => { t.style.display = 'none'; }), true);

// --- the form of a study: everything it is (the page writes its study.toml, job script, files and hooks) ---------
let runPrevBusy = false, runPrevTimer = null, runTestBusy = false;
let runTry = {src: '', file: 'stdout', text: '', out: null, busy: false};
// (the builds the form's runs need: tab Build)  // (the study's changes to the source, tried on a copy of it)  // (Try it, of the data taken from each run)  // (the form's tab shown; the form as last saved)
const STUDY_DEFAULTS = () => {
  const f = {name: '', title: '', description: '', code: Object.keys(runMeta.codes || {})[0] || '', variants: ['default'], targets: [],
    commit: 'pin', repeats: '1', warmup: '', shared: {scope: 'point', per_build: true}, launcher: '', outputs: [], results: '', array_limit: '', on: [], build_target: '', tasks: '',
    scaling: {kind: '', over: 'nodes', counts: '', size: ''}, axes: [], uses: [], profile: {tool: '', command: '', setup: '', runs: 'first'}, script: '', files: [], extract: [], hooks: '', hooks_file: ''};
  f.script = f._tmpl = scriptTemplate(f);
  return f;
};
function startNewStudy() {
  app.runNew = true; app.runForm = STUDY_DEFAULTS(); app.runFormFor = null; app.runFormInfo = {}; app.runFormDirty = false; app.runFormErr = null; app.runRestore = null; app.runRestoreOf = null;
  app.runPrev = null; app.runPrevPick = null; app.runTest = null; app.runFormTab = 'where'; app.runFormOrig = null; app.runProf = {}; app.jobOpen = {}; app.runSrc = {busy: false, out: null, sent: null}; app.runProgs = {busy: false, out: null}; app.runPatch = {busy: false, files: null, key: null, err: null, find: '', open: null, browse: false, dirs: new Set(), tree: null}; clearTimeout(app.runBuilds.timer); app.runBuilds = {busy: false, out: null, sent: null, timer: null};
}
// an example job script that fits the scaling chosen (kept up to date while it is not edited)
// the names of the form's values, by where they are defined (to follow a renamed one)
const valueSlots = f => {
  const sc = f.scaling || {}, over = (sc.over || 'nodes').trim();
  return [...(sc.kind ? [['over', over], ['grid', over + '_grid']] : []), ...(f.axes || []).map((a, i) => ['axis' + i, (a.name || '').trim()])];
};
// a value renamed (a → b): what refers to it follows: the uses (their value, text, arguments), the job script, the
// files, the output paths, profiling ({a}, {a[0]}, and $a, ${a} in a script on the source), the computed values,
// Post-process and the plots
function renameValue(f, a, b) {
  const q = a.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const ph = x => typeof x === 'string' ? x.replace(/(?<!\{)\{([^{}]*)\}(?!\})/g, (m, e) => `{${e.replace(new RegExp(`(?<![\\w.:])${q}(?![\\w(.])`, 'g'), b)}}`) : x;  // ({a}, {a[0]}, {prod(a)}, {a * b}: not {{a}}, {x.a}, {a.env}, {sbatch:a})
  const nm = x => typeof x === 'string' ? ph(x).replace(new RegExp(`(?<![\\w.:])${q}(?![\\w(])`, 'g'), b) : x;
  const sh = x => typeof x === 'string' ? ph(x).replace(new RegExp(`\\$(\\{${q}\\}|${q}(?!\\w))`, 'g'), m => m[1] === '{' ? '${' + b + '}' : '$' + b) : x;
  for (const u of f.uses || []) {
    if (u.value === a) u.value = b;
    if (Array.isArray(u.values)) u.values = u.values.map(n => n === a ? b : n);
    u.text = u.as === 'script' ? sh(u.text) : ph(u.text);
  }
  f.script = ph(f.script).replace(/^([ \t]*#[ \t]*shipyard:[ \t]*for[ \t]+)(.*)$/gm, (m, s, ns) => s + ns.split(/([,\s]+)/).map(x => x === a ? b : x).join(''));  // (a block over it)
  f.tasks = nm(f.tasks);  // (its values in braces or not: {gpus} * 2, gpus * 2)
  if (f._tmpl !== undefined) f._tmpl = ph(f._tmpl);
  for (const x of f.files || []) { x.text = ph(x.text); x.name = ph(x.name); }
  for (const o of f.outputs || []) o.path = ph(o.path);
  if (f.profile) f.profile.command = ph(f.profile.command);
  // Post-process and the plots: the files values are taken from, a CSV value's condition ({a}: not its columns), the
  // derived columns (a, {a}), the plots' x, series, panels, fixed values and texts ({a})
  for (const e of f.extract || []) { e.file = ph(e.file); e.where = ph(e.where); }
  for (const x of [...(f.derive || []), ...(f.computed || [])]) x.expr = nm(x.expr);  // (and the computed values)
  for (const p of f.plots || []) {
    for (const k of ['x', 'series', 'panels']) if (p[k] === a) p[k] = b;
    for (const k of ['title', 'xlabel', 'ylabel', 'label', 'panel_title']) p[k] = ph(p[k]);
    if (p.fixed && typeof p.fixed === 'object' && a in p.fixed && !(b in p.fixed)) p.fixed = Object.fromEntries(Object.entries(p.fixed).map(([k, v]) => [k === a ? b : k, v]));
  }
}
function scriptTemplate(f, unit = f && f.one_script && formUnits(f).length > 1 ? null : formUnits(f)[0]) {  // (unit: the runs it is of; null: all, one job script for all)
  const sc = f.scaling || {}, over = sc.kind ? (sc.over || 'nodes').trim() : '';
  const L = ['#!/bin/bash'];
  if (over === 'nodes') L.push('#SBATCH --nodes={nodes}', '#SBATCH --ntasks-per-node=4');
  else if (over === 'ntasks') L.push('#SBATCH --ntasks={ntasks}');
  else if (over === 'gpus') L.push('#SBATCH --nodes=1', '#SBATCH --gpus={gpus}', '#SBATCH --ntasks={gpus}');
  else if (over === 'threads') L.push('#SBATCH --nodes=1', '#SBATCH --ntasks=1', '#SBATCH --cpus-per-task={threads}');
  else L.push('#SBATCH --nodes=1', '#SBATCH --ntasks-per-node=1');
  L.push('#SBATCH --time=00:30:00', '');
  if (over === 'threads') L.push('export OMP_NUM_THREADS={threads}');
  else if (over && !['nodes', 'ntasks', 'gpus'].includes(over)) L.push(`# {${over}}: how many ${over} this run has`);
  // the program's command line: {args} (the values used as flags), each other value of the study as --NAME {NAME}, the first input file
  const uses = (f.uses || []).filter(u => u.value), flags = uses.some(u => u.as === 'flag');
  const used = new Set(uses.flatMap(u => [u.value, ...(u.values || [])]));
  const named = (f.axes || []).filter(a => (a.name || '').trim()), dims = [];  // (each value, paired values together: a block each)
  for (const a of named) {
    const z = zipOf(a), d = z && dims.find(x => x.zip === z);
    if (d) { d.names.push(a.name.trim()); d.one = d.one || !!a.one_run; } else dims.push({zip: z, names: [a.name.trim()], one: !!a.one_run});
  }
  const args = [...(flags ? ['{args}'] : []), ...named.map(a => a.name.trim()).filter(n => !used.has(n)).map(n => `--${n} {${n}}`), ...((f.files || []).length ? [f.files[0].name] : [])];
  const prog = prefix => `{launcher} ${(f.profile || {}).tool ? '{profile} ' : ''}${prefix}/bin/PROGRAM${args.length ? ' ' + args.join(' ') : ''} > out.txt`;
  const codes = unit ? unitCodes(unit) : formCodes(f);
  if (!(unit && unit.group !== undefined) && codes.length === 1 && !dims.some(d => d.one)) {  // (one code, a run per point: no blocks)
    L.push("# the environment: the build's env.sh and the run settings (machine, environment, code, study)", '{env}', '');
    L.push("# runs in the run's own directory: its files are there", prog('{prefix}'));
    return L.join('\n') + '\n';
  }
  // several codes, builds that share runs, values in one run: a block of each code (written into the runs that have a build of it,
  // once per build), a block of each value (once per value in one run, else once), each point in its own directory
  L.push("# each code: its lines written into the runs that have a build of it (once per build), its environment",
    "# (its build's env.sh, the run settings) in a subshell of its own; each value: once per value of the run;",
    "# each point: its own directory ({point_dir}, output files as {point_dir}/out.txt)");
  for (const c of codes) {
    L.push(`# shipyard: for ${c}`, '(', `  {${c}.env}`);
    for (const d of dims) L.push(`  # shipyard: for ${d.names.join(', ')}`);
    L.push('  cd {point_dir}', '  ' + prog(`{${c}.prefix}`));
    for (const d of dims) L.push('  # shipyard: end');
    L.push(')', '# shipyard: end');
  }
  return L.join('\n') + '\n';
}
function exampleFile(f) {
  const sc = f.scaling || {}, lines = ['# read by the program; {NAME} is filled in for each run'];
  if (sc.kind) lines.push(`${sc.over || 'nodes'} = {${sc.over || 'nodes'}}`, 'size = {size}', 'local_size = {local_size}');
  for (const a of f.axes || []) if (a.name.trim()) lines.push(`${a.name.trim()} = {${a.name.trim()}}`);
  if (lines.length === 1) lines.push('steps = 100', 'seed = {repeat}');
  return {name: 'input.txt', text: lines.join('\n') + '\n', fill: true, source: ''};
}
const PH_HELP = {launcher: 'the launch command of the machine and code (Configuration → Runs): srun by default, empty without Slurm; {srun} is its old name',
  args: 'the values used as command-line flags (What varies → used as), e.g. --solver cg',
  profile: 'the profiler\'s command (Job script → Profiling) in the runs profiled (repeat 1, or every run), empty in the others and without a profiler: {launcher} {profile} {prefix}/bin/app',
  nodes: 'nodes of the run (its #SBATCH lines, unless a value of yours is called nodes)', ntasks: 'tasks of the run (its #SBATCH lines: --ntasks, or nodes × --ntasks-per-node)',
  size: 'the whole problem (a grid, 64x64x32: its parts are {size[0]}, {size[1]}, …)', local_size: 'the problem per one of the scaled resource (a grid: {local_size[0]}, …)',
  nodes_grid: 'how the nodes are split per direction, 2x3x4 (a count alone: the count); its parts: {nodes_grid[0]}, {nodes_grid[1]}, …',
  study: 'the name of the study', study_dir: "the study's directory on the machine", target: 'the machine (and environment)',
  repeat: 'which repeat (1, 2, …)', point: 'the values of the run in a word (also its directory name)', run_dir: "the run's own directory (it runs there)", shared_dir: 'a directory runs share, e.g. a tune cache (Repeats: shared by the repeats of a point, by default; a new one per build)',
  instance: 'the build it runs', prefix: 'where the build is installed ({prefix}/bin/…)', src: "the build's source", build: "the build's build directory",
  root: "shipyard's directory on the machine", code: 'the code', machine: 'the machine', variant: 'the variant',
  env: "the environment of the run, on a line of its own before the first launch: the build's env.sh (modules, paths), then the run settings of machine, environment, code and study, and a stop if a variable they must set is not",
  env_name: 'the environment of the machine (MACHINE%ENV: ENV)'};
const PH_GROUPS = [['scaling', 'Scaling'], ['point', 'Your values'], ['computed', 'Computed'], ['launch', 'Launch'], ['run', 'This run'], ['build', 'Build'], ['machine', 'Machine'], ['vars', 'Build vars'], ['runvars', 'Run vars']];
// how a value gets into the runs ([[use]]): [kind, when, label, default text ({name}: the value's name), help]
const USE_KINDS = [
  ['flag', 'run', 'command-line flag', '--{name} {}', 'the argument(s), <code>{}</code> the value: all flags go to <code>{args}</code> of the job script, e.g. <code>{launcher} {prefix}/bin/app {args}</code>'],
  ['file', 'run', 'line in an input file', '{name} = {}', 'the line, <code>{}</code> the value: it replaces the lines of the run\'s file that begin the same way (<code>steps =</code> …), else it is added at the end (a file of step Files, or a new one)'],
  ['env', 'run', 'environment variable', '{name}', 'its name: set to the value (exported) before the job script runs'],
  ['cmake', 'build', 'CMake flag', '-D{name}={}', 'added to the cmake call of the code\'s configure command (or where it has <code>{study_cmake_args}</code>); <code>{}</code> the value, <code>{NAME[0]}</code> the first part of 8x8x4'],
  ['make', 'build', 'make variable', '{name}={}', 'given to make as on its command line (by MAKEFLAGS, or where the build command has <code>{study_make_args}</code>)'],
  ['template', 'build', 'marker in a file of the code', '@{name}@', 'the marker, replaced by the value in that file of the source (path in the repository); <code>config.h.in</code> is written to <code>config.h</code>, other files are changed in place'],
  ['branch', 'build', 'branch, tag or commit of the code', '{}', 'each value is a branch, tag or commit of the code (in its local clone, else <code>origin/</code>…): a build of each, to compare them (e.g. a performance regression). With <i>commit: pin</i> each is pinned to its commit when the study is first submitted; <i>follow</i> builds what it is at each submit. The text is the name, <code>{}</code> the value (e.g. <code>release/{}</code>). One value only'],
  ['patch', 'build', 'patch the code', '', 'filled into the edits chosen (tab <a data-sftab="patch">Patch</a>): <code>{NAME}</code>, or a part of 8x8x4 <code>{NAME[0]}</code>, in the lines an edit adds or changes is the value of each point, before the code is built. A value of the study without this use is filled into every edit it is in'],
  ['script', 'build', 'script on the source', '', 'run in the source directory after the checkout, before configuring, in the build\'s environment (its modules); the value is <code>$VALUE</code> (and <code>$NAME</code>). Written here, or a script of the code itself: its path in the repository (checked at the commit the study builds) and its <i>arguments</i>, written as on a command line, where <code>{}</code> (or <code>{NAME}</code>) is the value: <code>--size {} --verbose</code> calls it with <code>--size 16 --verbose</code> for the value 16; the parts of a value like <code>2x3x4</code> are <code>{NAME[0]}</code>, <code>{NAME[1]}</code>, … (<code>--px {NAME[0]} --py {NAME[1]}</code>). <i>How it is called</i> shows the call for each value'],
];
const USE_KIND = Object.fromEntries(USE_KINDS.map(k => [k[0], k]));
const useDefault = (u) => (USE_KIND[u.as] || USE_KIND.flag)[3].replaceAll('{name}', u.value || 'NAME');
const useText = u => {
  const k = USE_KIND[u.as] || USE_KIND.flag;
  if (u.as === 'branch') return `${u.value} → branch of the code${(u.text || '').trim() && u.text.trim() !== '{}' ? `: ${u.text.trim()}` : ''}`;
  if (u.as === 'patch') return `${u.value} → patch of the code: ${(u.patches || []).join(', ') || '(no edit chosen)'}`;
  if (u.as === 'script') return `${useNames(u).join(', ')} → ${u.src === 'repo' ? `script of the code: ${u.file} ${(u.text || '').trim() || '{}'}` : `script on the source (${u.lang || 'shell'})`}`;
  return `${u.value} → ${k[2]}: ${(u.text || '').trim() || useDefault(u)}${u.file ? ` in ${u.file}` : ''}`;
};
const useNames = u => u.as === 'script' && (u.values || []).filter(Boolean).length ? [...new Set(u.values.filter(Boolean))] : [u.value || ''];
function callPreviewHtml(u, f) {  // (how a script on the source is called, for the first values of its value(s))
  const names = useNames(u).map(n => n || 'NAME'), n = names[0];
  const axisOf = m => ((f && f.axes) || []).find(a => a.name.trim() === m);
  // (the combinations of its values the runs have: from the preview, e.g. what the scaling works out; else as typed)
  const fromRuns = [...new Map(((app.runPrev && app.runPrev.runs) || []).filter(r => r.values && names.every(m => r.values[m] !== undefined && r.values[m] !== null))
    .map(r => { const c = names.map(m => valText(r.values[m])); return [c.join('\u0000'), c]; })).values()];
  const typed = names.length === 1 && axisOf(n) ? axisValues(axisOf(n)).map(x => [x.trim()]) : [];
  const all = typed.length ? typed : fromRuns, combos = all.slice(0, 4);
  const fill = (t, c) => names.reduce((t2, m, j) => t2.replaceAll(`{${m}}`, c[j]).replace(new RegExp(`\\{${m}\\[(\\d+)\\]\\}`, 'g'), (_, i) => String(c[j]).split('x')[+i] ?? ''), t.replaceAll('{}', c[0]));
  const exe = u.lang === 'python' ? 'python3' : 'bash';
  const env = c => [`VALUE=${c[0]}`, ...names.map((m, j) => `${m}=${c[j]}`)].join(' ');
  const call = c => u.src === 'repo' ? `${env(c)} ${exe} ${(u.file || '').trim() || 'PATH'} ${fill((u.text || '').trim() || '{}', c)}`
    : `${env(c)} ${u.lang === 'python' ? 'python3 - <<EOF   # the script above' : 'bash -c "the script above"'}`;
  const lines = (combos.length ? combos : [names.map(m => `<${m}>`)]).map(c => call(c));
  const what = names.length > 1 ? `the values of <code>${names.map(esc).join('</code>, <code>')}</code> together` : `<code>${esc(n)}</code>`;
  return `<span class="meta">How it is called, in the source directory after the checkout (before configuring)${combos.length ? `, for ${combos.length < all.length ? `the first ${combos.length} of ${all.length}` : 'each of'} ${what}` : ` — <code>&lt;NAME&gt;</code> is its value: ${runPrevBusy ? 'working out its values…' : 'its values show once the form gives runs'}`}:</span><pre class="log" data-lang="sh">${esc(lines.join('\n'))}</pre>`;
}
function srcCheckHtml(file) {  // (whether a script of the code is in its repository: from the preview)
  const hits = ((app.runPrev && app.runPrev.source_files) || []).filter(x => x.file === String(file || '').trim().replace(/^\.\//, ''));
  if (!file || !hits.length) return `<span class="meta">${file ? 'looked for with the preview…' : ''}</span>`;
  const bad = hits.filter(x => !x.ok);
  return bad.length ? `<span class="bad">✗ not in the repository at ${bad.map(x => esc(x.sha.slice(0, 10)) + (hits.length > 1 ? ` (${esc(x.variant)})` : '')).join(', ')}</span>`
    : `<span class="good">✓ in the repository at ${esc(hits[0].sha.slice(0, 10))}</span>`;
}
function sfld(label, key, value, o = {}) {
  const ph = o.ph ? ` placeholder="${esc(o.ph)}"` : '';
  const input = o.html !== undefined ? o.html : o.md ? `<textarea data-s="${key}" class="mdta" data-md rows="${Math.max(3, Math.min(16, String(value || '').split('\n').length + 1))}" spellcheck="true"${ph}>${esc(value)}</textarea><div class="mdprev md">${mdHtml(value)}</div>`
    : o.area ? `<textarea data-s="${key}"${o.lang ? ` data-lang="${o.lang}"` : ''} class="${o.mono ? 'mono' : ''}" rows="${o.rows || Math.min(16, String(value || '').split('\n').length + 1)}" spellcheck="false"${ph}>${esc(value)}</textarea>`
    : `<input type="text" data-s="${key}" class="${o.mono ? 'mono' : ''}" value="${esc(value)}" spellcheck="false"${ph}${o.list ? ` list="${o.list}"` : ''}>`;
  return `<label>${label}</label><div>${input}${o.hint ? `<div class="hint">${o.hint}</div>` : ''}</div>`;
}
// The fields a problem names (*tasks per run*): a link to it, and the field marked while the preview has the problem
const FIELD_LINKS = {'tasks per run': ['script', 'tasks']};
const probHtml = text => esc(text).replace(/\*([^*]+)\*/g, (m, n) => FIELD_LINKS[n] ? `<a data-sffield="${FIELD_LINKS[n][1]}" data-sftab="${FIELD_LINKS[n][0]}" title="Go to the field">${n}</a>` : m);
// Where a problem is in the study's form, from its text: the job script (a line of it), a machine's sbatch options or env
// lines, an output file, a computed value, an input file, a value's use, a patch, and the field with an unknown
// {placeholder} (where the text names no field, or within the one it names). {css | row, name, key, field; line; ph
// (the placeholder's name), bare (it is a name in an expression), tab (only the tab), label}; null: none
function errSpot(msg) {
  const s = String(msg || ''), ph = (s.match(/unknown placeholder \{([^}\[\s]+)/) || [])[1] || null;
  let m, at = null;
  if (/\*tasks per run\*/.test(s)) at = {css: '[data-s="tasks"]', label: 'tasks per run'};
  else if (/\{shared_dir\}: the repeats of a point share it/.test(s)) at = {css: '[data-s="warmup"]', label: 'warm-up repeats'};
  else if (/\{shared_dir\}: \[shared\] scope/.test(s)) at = {css: '[data-s="shared.scope"]', label: 'shared directory'};
  else if ((m = s.match(/(?:^|: )([^\s:]+) is taken from (\S+), which/))) at = {pp: m[1], ppfile: m[2], label: `value ${m[1]} (Post-process)`};
  else if ((m = s.match(/job script(?:, line (\d+))?/))) at = {css: '[data-s="script"]', line: m[1] ? +m[1] : null, label: 'job script' + (m[1] ? `, line ${m[1]}` : '')};
  else if ((m = s.match(/\bon\.(\S+?) (env|sbatch)\b/))) at = {css: `[data-srow="on"][data-key="${CSS.escape(m[1])}"] [data-r="${m[2]}"]`, label: `${m[2] === 'env' ? 'env lines' : 'sbatch options'} on ${m[1]}`};
  else if ((m = s.match(/output file ([^\s:]+)/))) at = {row: 'outputs', name: m[1], field: 'path', label: `output file ${m[1]}`};
  else if ((m = s.match(/computed value ([^\s:=]+)/))) at = {row: 'computed', name: m[1], field: 'expr', bare: true, label: `computed value ${m[1]}`};
  else if ((m = s.match(/(?:^|: )file ([^\s:]+)/))) at = {row: 'files', name: m[1], field: 'text', label: `input file ${m[1]}`};
  else if ((m = s.match(/(?:^|: )(\w+) used as /))) at = {row: 'uses', key: 'value', name: m[1], field: 'text', label: `${m[1]} used as …`};
  else if ((m = s.match(/patch of ([^\s:]+)/))) at = {tab: 'patch', label: `patch of ${m[1]}`};
  if (!at && !ph) return null;
  return {...(at || {label: `the field with {${ph}}`}), ph};
}
// The field of a spot in the form shown, and what to select in it: {el, a, b (the line, the placeholder in it), tab}
function errField(sp) {
  const form = $('#study-form');
  if (!form) return null;
  const re = sp.ph ? new RegExp(sp.bare ? `\\b${sp.ph.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b` : `\\{${sp.ph.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(\\[[^\\]]*\\])?\\}`) : null;
  let el = null;
  if (sp.css) el = form.querySelector(sp.css);
  else if (sp.row) {
    const r = [...form.querySelectorAll(`[data-srow="${sp.row}"]`)].find(x => ((x.querySelector(`[data-r="${sp.key || 'name'}"]`) || {}).value || '').trim() === sp.name);
    el = r && (r.querySelector(`[data-r="${sp.field}"]`) || r.querySelector(`[data-r="${sp.key || 'name'}"]`));
  }
  if ((!el || (re && !sp.line && !re.test(el.value || ''))) && re && !sp.bare) {  // (named nowhere, or not in the field named: the field that has it)
    el = [...form.querySelectorAll('textarea, input[type=text]')].find(e => re.test(e.value)) || el;
  }
  if (!el) return sp.tab ? {tab: sp.tab} : null;
  const v = el.value || '';
  let a = 0, b = 0;
  if (sp.line) { const ls = v.split('\n'); a = ls.slice(0, sp.line - 1).reduce((n, l) => n + l.length + 1, 0); b = a + (ls[sp.line - 1] || '').length; }
  const hit = re && re.exec(sp.line ? v.slice(a, b) : v);
  if (hit) { a += hit.index; b = a + hit[0].length; }
  return {el, a, b, tab: (el.closest('[data-sfpanel]') || {dataset: {}}).dataset.sfpanel};
}
// A problem's text, with a link to where it is in the form (errSpot)
const errHtml = msg => { const sp = /\*[^*]+\*/.test(msg) ? null : errSpot(msg); return probHtml(msg) + (sp ? ` <a class="errgo" data-errgo="${esc(JSON.stringify(sp))}" title="Go there: ${sp.pp ? 'Post-process' : 'Settings'}, the field">→ ${esc(sp.label)}</a>` : ''); };
async function errGo(sp) {  // (Settings, the form, the field: the line or the placeholder selected)
  if (sp.pp) return ppGo(sp.pp, sp.ppfile);
  if (app.runTab !== 'settings' && !(app.runData && app.runData.error)) {
    if (app.runTab === 'process' && postDirty() && !confirm('Discard the post-processing you have not saved?')) return;
    if (app.runTab === 'plot' && plotDirty()) { if (!confirm('Discard the plots you have not saved?')) return; app.runPlot.plots = JSON.parse(app.runPlot.orig); app.runPlot.pick = null; }
    app.runTab = 'settings';
    if (app.runFormFor !== app.runSel) { renderRun(); await loadStudyForm(); }
    renderRun();
  }
  if (runToml && (runToml.on || runToml.hist)) {  // (the TOML or the history: the form instead)
    if (app.runFormInfo.toml_error) return toast('The file does not read as TOML: put it right in the TOML first', 6000);
    if (formDirty() && !confirm('The TOML has changes not saved. Discard them?')) return;
    runToml.on = false; runToml.hist = false; app.runFormDirty = false; app.runFormErr = null;
    renderRun();
  }
  await new Promise(r => setTimeout(r, 30));  // (the code editors set up first: they move their textarea)
  const at = errField(sp);
  if (!at) return toast(sp.ph ? `{${sp.ph}} is not in the study's settings: it is in the configuration (the machine's or the code's run settings)` : 'Not found in the study\'s settings', 7000);
  if (at.tab) showFormTab(at.tab);
  if (!at.el) return;
  const row = at.el.closest('.srow.fcoll.closed');
  if (row) { const tg = row.querySelector('.subtog'); if (tg) tg.click(); }
  const jb = at.el.closest('.jbody[hidden]'); if (jb) jobToggle(+jb.dataset.jbody, true);
  const box = at.el.closest('.ced') || at.el;
  at.el.focus({preventScroll: true});
  if (at.b > at.a) at.el.setSelectionRange(at.a, at.b);
  const n = at.b > at.a ? at.el.value.slice(0, at.a).split('\n').length : 0, line = n && box !== at.el ? box.querySelector(`.ced-hl .l[data-n="${n}"]`) : null;
  (line || box).scrollIntoView({block: 'center'});
  box.classList.remove('flash'); void box.offsetWidth; box.classList.add('flash');
}
async function ppGo(name, file) {  // (Post-process, the value taken of this name (of several: the one of this file): opened, its file field)
  if (app.runTab !== 'process') {
    if (app.runTab === 'settings' && formDirty() && !confirm('Discard the changes you have not saved?')) return;
    if (app.runTab === 'settings') { app.runFormFor = undefined; app.runFormDirty = false; }
    app.runTab = 'process';
    renderRun();
    if (!app.runPost || app.runPost.name !== app.runSel) await loadPost();
  }
  await new Promise(r => setTimeout(r, 30));
  const rows = [...document.querySelectorAll('#pp-editor [data-pprow="extract"]')].filter(r => ((r.querySelector('[data-r="name"]') || {}).value || '').trim() === name);
  const row = rows.find(r => file && ((r.querySelector('[data-r="file"]') || {}).value || '').trim() === file) || rows[0];
  if (!row) return toast(`No value ${name} in Post-process (as it is now)`, 6000);
  if (row.classList.contains('closed')) { const tg = row.querySelector('[data-pptog]'); if (tg) tg.click(); }
  const el = row.querySelector('[data-r="file"]') || row.querySelector('[data-r="name"]');
  el.focus({preventScroll: true}); if (el.select) el.select();
  row.scrollIntoView({block: 'center'});
  row.classList.remove('flash'); void row.offsetWidth; row.classList.add('flash');
}
function fieldProblems() {  // ({field: the first problem naming it} of the preview)
  const p = app.runPrev, out = {};
  if (!p) return out;
  for (const x of [p.error, ...(p.problems || []), ...(p.runs || []).map(r => r.problem)]) {
    if (!x) continue;
    for (const [n, [, key]] of Object.entries(FIELD_LINKS)) if (x.includes(`*${n}*`) && !out[key]) out[key] = x;
  }
  return out;
}
function markFields() {
  const root = $('#study-form');
  if (!root) return;
  const probs = fieldProblems();
  for (const [, [tab, key]] of Object.entries(FIELD_LINKS)) {
    const el = root.querySelector(`[data-s="${key}"]`), msg = probs[key];
    if (el) { el.classList.toggle('ferr', !!msg); el.setAttribute('aria-invalid', msg ? 'true' : 'false'); }
    const box = root.querySelector(`[data-ferr="${key}"]`);
    if (box) box.innerHTML = msg ? '⚠ ' + esc(msg.replace(/\*([^*]+)\*/g, '$1')) : '';
    const tb = root.querySelector(`.stabs [data-sftab="${tab}"]`);
    if (tb) tb.classList.toggle('haserr', Object.entries(FIELD_LINKS).some(([, [t, k]]) => t === tab && probs[k]));
  }
}
// what tasks per run could be: one per GPU of the scaling, else from the #SBATCH lines
const tasksHint = f => { const o = ((f.scaling || {}).over || '').trim(); return o && o !== 'nodes' && o !== 'ntasks' ? `{${o}}  (empty: from the #SBATCH lines)` : 'empty: from the #SBATCH lines'; };
// a path with a button that copies it (also where the clipboard API is not allowed: plain http)
const pathCopy = (p, what = 'the path') => p ? `<span class="mono">${esc(p)}</span> <button class="small" data-copy="${esc(p)}" title="Copy ${esc(what)} to the clipboard">Copy</button>` : '';
function copyText(text) {
  const ok = () => toast(`Copied: ${text}`);
  const old = () => { const t = document.createElement('textarea'); t.value = text; t.style.position = 'fixed'; t.style.opacity = '0'; document.body.appendChild(t); t.select();
    try { document.execCommand('copy') ? ok() : toast(text); } catch { toast(text); } t.remove(); };
  if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(ok, old); else old();
}
document.addEventListener('click', ev => { const b = ev.target.closest('[data-copy]'); if (b) { ev.preventDefault(); copyText(b.dataset.copy); } });
const sselect = (key, value, opts) => `<select data-s="${key}">${opts.map(([v, l]) => `<option value="${esc(v)}" ${v === value ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
// values as typed (as the server's parse_list): separated by commas or new lines (else spaces); start:stop:step (or
// start:stop) its whole numbers, stop included (4:16:4: 4, 8, 12, 16); one in quotes as it is
const RANGE_RE = /^\s*(-?\d+)\s*:\s*(-?\d+)\s*(?::\s*(-?\d+)\s*)?$/;
function rangeVals(x) {  // (null: not a range; {error}: one that gives no values)
  const m = RANGE_RE.exec(x);
  if (!m) return null;
  const a = +m[1], b = +m[2], k = m[3] !== undefined ? +m[3] : 1;
  if (!k) return {error: `${x.trim()}: a step of 0`};
  if ((b - a) * k < 0) return {error: `${x.trim()}: no values: from ${a} the step ${k} goes away from ${b}${b < a ? ` (down: a step below 0, e.g. ${a}:${b}:-1)` : ''}`};
  const n = Math.floor((b - a) / k) + 1;
  if (n > 10000) return {error: `${x.trim()}: ${n} values (at most 10000)`};
  return Array.from({length: n}, (_, i) => String(a + i * k));
}
const splitRaw = t => (/[,\n]/.test(t || '') ? String(t).split(/[,\n]+/) : String(t || '').trim().split(/\s+/)).filter(x => x.trim());
const splitVals = t => splitRaw(t).flatMap(x => { const r = rangeVals(x); return r && !r.error ? r : [x]; });
const axisValues = a => splitVals(a.values);
// under a value's field: what its ranges give (4:16:4 = 4, 8, 12, 16), or what is wrong with one
function rangeNoteHtml(t) {
  const rs = splitRaw(t).map(rangeVals).filter(Boolean);
  if (!rs.length) return '';
  const bad = rs.find(r => r.error);
  if (bad) return `<span class="bad">${esc(bad.error)}</span>`;
  const v = splitVals(t);
  return `<span class="meta">= ${esc(v.length > 12 ? [...v.slice(0, 10), '…', v[v.length - 1]].join(', ') : v.join(', '))} (${v.length} value${v.length > 1 ? 's' : ''})</span>`;
}
// the counts or sizes of the scaling that do not read (as the server checks them): x1x2x2x2 (an x too many), 2xx2, 1x0, 4a
const NUM_RE = '\\d+(?:\\.\\d*)?(?:e[+-]?\\d+)?';
const scalingBad = (text, k) => splitVals(text).map(x => x.trim()).filter(x =>
  !(k === 'counts' ? /^0*[1-9]\d*(?:\s*x\s*0*[1-9]\d*)*$/i : new RegExp(`^${NUM_RE}(?:\\s*x\\s*${NUM_RE})*$`, 'i')).test(x));
const scalingBadText = (bad, k) => bad.length ? `${bad.map(x => `<code>${esc(x)}</code>`).join(', ')}: ${k === 'counts' ? 'not a whole number (4) or a grid (2x2x1)' : 'not a number or a grid (256x256x256)'}${bad.some(x => /^x|x$|xx/i.test(x)) ? ' (an x too many)' : ''}` : '';
function markScaling(inp) {  // (the field red, and what does not read below it)
  const k = inp.dataset.s.split('.')[1], bad = scalingBad(inp.value, k), m = inp.closest('.vrow') && inp.closest('.vrow').querySelector(`[data-scbad="${k}"]`);
  inp.classList.toggle('invalid', bad.length > 0);
  if (m) m.innerHTML = scalingBadText(bad, k);
}
// a value's group of paired values: '' (not paired: every combination), else its name (A, B …: the values of a group go
// through their values together, the groups are crossed); true: the one group of before
const zipOf = a => a.zip === true ? 'A' : String(a.zip || '').trim();
function zipGroups(f) {  // ({A: [values …]} of the named ones)
  const g = {};
  for (const a of (f.axes || []).filter(a => a.name.trim() && zipOf(a))) (g[zipOf(a)] = g[zipOf(a)] || []).push(a);
  return g;
}
function pointCount(f) {
  const named = (f.axes || []).filter(a => a.name.trim());
  let prod = named.filter(a => !zipOf(a)).reduce((n, a) => n * axisValues(a).length, 1);
  const sc = f.scaling || {};
  if (sc.kind) prod *= splitVals(sc.counts).length * splitVals(sc.size).length;
  const groups = Object.entries(zipGroups(f));
  for (const [g, as] of groups) {
    const ls = [...new Set(as.map(a => axisValues(a).length))];
    if (ls.length > 1) return `<span class="cellerr">the paired values${groups.length > 1 ? ' ' + esc(g) : ''} need as many values each (${as.map(a => `${esc(a.name.trim())}: ${axisValues(a).length}`).join(', ')})</span>`;
    prod *= ls[0];
  }
  // (values in one run: each run has all their values; a group of paired values once)
  const inOne = named.filter(a => a.one_run), seen = new Set();
  let per = 1;
  for (const a of inOne) { const g = zipOf(a); if (g && seen.has(g)) continue; if (g) seen.add(g); per *= axisValues(a).length; }
  // (each build, a code with a variant: points of its own; a run group: one run of a point of each)
  const nb = Math.max(1, buildIds(f).length), units = formUnits(f), grouped = units.some(u => u.group !== undefined);
  const per1 = units.reduce((m, u) => m + (u.group !== undefined ? 1 : u.builds.length), 0) || 1;  // (runs of one point of the values)
  const n = prod * nb, t = (f.targets || []).length, r = Math.max(1, parseInt(f.repeats) || 1), k = per > 0 ? prod / per * per1 : 0;
  const w = parseInt(f.warmup) || 0;
  const why = [...new Set(inOne.map(a => zipOf(a) ? 'paired ' + zipOf(a) : a.name.trim()))].map(esc).concat(grouped ? ['the builds of a run group'] : []);
  const runs = k !== n ? `${k} run${k !== 1 ? 's' : ''} of ${n} point${n !== 1 ? 's' : ''} (${why.join(', ')} in one run)` : `${n} point${n !== 1 ? 's' : ''}`;
  return `${runs} × ${t} target${t !== 1 ? 's' : ''}${r > 1 ? ` × ${r} repeats` : ''} = <b>${k * t * r} runs</b>${k !== n ? ` (${n * t * r} points in the results)` : ''}${w > 0 ? (w < r ? ` (${k * t * w} warm-up)` : ' <span class="bad">· the warm-up repeats must be fewer than the repeats</span>') : ''}`;
}
const ONE_TIP = 'In one run: all its values go into each run, instead of a run per value (the runs are not multiplied by it). The job script goes through them: a block # shipyard: for NAME … # shipyard: end (written once per value, {NAME} that value), or {NAME} (all of them, separated by spaces) in a loop of your own. Each value is still a point of its own in the results and plots: give each its own output file ({NAME} in its path). Not for a value compiled in, nor one the #SBATCH lines use. Paired values: the group.';
const formCodes = f => ((f && f.codes && f.codes.length ? f.codes : [f && f.code]) || []).filter(Boolean);  // (the study's codes)
// The builds of a study: each code with each of its variants, CODE:VARIANT. Builds can share runs (run groups,
// numbered 1, 2 … in the form): a run has a build of each; the others run alone
const variantsOfForm = (f, c) => ((((f.variants_of || {})[c]) || (c === f.code ? f.variants : null) || ['default'])).filter(Boolean);
const buildIds = f => formCodes(f).flatMap(c => variantsOfForm(f, c).map(v => `${c}:${v}`));
const tgGroups = f => { const ids = buildIds(f); return (f.run_groups || []).map(g => (Array.isArray(g) ? g : (g && g.builds) || []).filter(x => ids.includes(x))); };
// what makes runs of its own, a job script each (tab Job script): a code's builds that run alone, each group of two or more
function formUnits(f) {
  const gs = tgGroups(f), ids = buildIds(f), grouped = new Set(gs.filter(g => g.length > 1).flat()), out = [];
  for (const c of formCodes(f)) { const solo = ids.filter(x => x.split(':')[0] === c && !grouped.has(x)); if (solo.length) out.push({key: c, builds: solo, label: c}); }
  gs.forEach((g, k) => { if (g.length > 1) out.push({key: `group:${k + 1}`, builds: g, label: `run group ${k + 1}`, group: k}); });
  return out;
}
const unitCodes = u => [...new Set(u.builds.map(x => x.split(':')[0]))];
const curUnit = f => (us => us.find(u => u.key === app.sfScriptCode) || us[0] || {key: f.code, builds: [], label: f.code})(formUnits(f));
// the builds and how they run (tab Where): a select each, its run group: –, 1, 2 …
function runGroupsHtml(f) {
  const ids = buildIds(f), gs = tgGroups(f), units = formUnits(f);
  const max = Math.max(1, Math.min(Math.floor(ids.length / 2), gs.filter(g => g.length > 1).length + 1), gs.length);
  const num = x => gs.findIndex(g => g.includes(x)) + 1;
  const rows = ids.map(x => `<tr><td class="mono">${esc(x)}</td><td><select data-tg="${esc(x)}" title="builds with the same number share a run (one job, a job script that runs each); –: a run of its own">${['', ...Array.from({length: max}, (_, i) => String(i + 1))].map(v => `<option value="${v}" ${String(num(x) || '') === v ? 'selected' : ''}>${v || '–'}</option>`).join('')}</select></td></tr>`).join('');
  const runsOf = units.flatMap(u => u.group !== undefined ? [`[${u.builds.map(esc).join(' + ')}]`] : u.builds.map(x => `[${esc(x)}]`));
  const lonely = gs.map((g, k) => g.length === 1 ? `${k + 1}` : '').filter(Boolean);
  return `<table class="kv tgtable"><tr><th>build</th><th>run group</th></tr>${rows}</table>
    <div class="meta" style="margin-top:4px">${ids.length} builds in ${runsOf.length} run${runsOf.length !== 1 ? 's' : ''} per point: ${runsOf.join(', ')}</div>
    ${units.length > 1 ? `<div class="row" style="margin-top:4px;gap:6px"><span class="meta">job scripts (tab Job script):</span>${scriptModeHtml(f)}</div>` : ''}
    ${lonely.length ? `<div class="warnt">run group ${lonely.join(', ')}: one build alone (it runs alone): give it another build, or –</div>` : ''}`;
}
function codeSelHtml(f, v, title, all = true) {  // (several codes: which one a use, file, edit or value taken is of)
  const fc = formCodes(f);
  if (fc.length < 2 && !v) return '';
  const opts = [...(all ? [['', 'every code']] : v ? [] : [['', 'choose the code…']]), ...fc.map(x => [x, x]), ...(v && !fc.includes(v) ? [[v, v + ' (not a code of the study)']] : [])];
  return `<select data-r="code" title="${esc(title)}" class="${!v && !all ? 'bad' : ''}">${opts.map(([x, l]) => `<option value="${esc(x)}" ${x === (v || '') ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
}
function scriptModeHtml(f) {  // (several kinds of runs: one job script for all, or one per code's builds that run alone and per run group)
  if (formUnits(f).length < 2) return '';
  return `<span class="segs" style="margin-bottom:0" title="the job scripts of the study's runs">${[
    ['one', 'one job script for all', "One job script for every run: each code's lines in a # shipyard: for CODE block, written only into the runs that have a build of the code (study.toml: script = \"job.sbatch\")"],
    ['each', 'a job script per code and run group', "A job script of each code's builds that run alone and of each run group, each its own #SBATCH options and lines (study.toml: script = { CODE = … }, run_groups = [{ builds = […], script = … }])"]]
    .map(([k, l, tt]) => `<a class="${(k === 'one') === !!f.one_script ? 'on' : ''}" data-sfmode="${k}" title="${esc(tt)}">${l}</a>`).join('')}</span>`;
}
function scriptCodesHtml(f) {  // (several job scripts: a code's builds that run alone, each run group; one shown)
  const units = formUnits(f), cur = curUnit(f);
  const help = cur.group !== undefined ? `<div class="help" style="margin:4px 0">One job script runs ${cur.builds.map(x => `<code>${esc(x)}</code>`).join(' + ')} (run group ${cur.group + 1}): each code's environment <code>{CODE.env}</code> on a line of its own before its launch, best each in a subshell ( … ), its build <code>{CODE.prefix}</code>${unitCodes(cur).map(c => [c, cur.builds.filter(x => x.split(':')[0] === c)]).filter(([, bs]) => bs.length > 1).map(([c, bs]) => `; ${esc(c)} has several builds here: each by name, ${bs.map(b => `<code>{${esc(b)}.env}</code>`).join(', ')} and <code>{${esc(bs[0])}.prefix}</code> …, or a <code># shipyard: for ${esc(c)}</code> … <code># shipyard: end</code> block, written once per build (<code>{${esc(c)}.env}</code>, <code>{${esc(c)}.prefix}</code>, <code>{${esc(c)}.variant}</code> that build's: no loop variable of its own), e.g.
<pre class="mono" style="margin:4px 0">${esc(`# shipyard: for ${c}
(
  {${c}.env}
  {launcher} {${c}.prefix}/bin/PROGRAM > out_{${c}.variant}.txt
)
# shipyard: end`)}</pre>is written as ${bs.map(b => `<code># ${esc(b)}</code> ( … )`).join(', then ')}, each copy with that build's environment, prefix and variant`).join('')}</div>` : '';
  if (units.length < 2) return help;
  const oneBox = scriptModeHtml(f);
  if (f.one_script) {
    const codes = formCodes(f);
    return `<div class="row" style="margin:4px 0;gap:6px">${oneBox}<span class="meta">for every run: ${units.map(u => u.group !== undefined ? `[${u.builds.map(esc).join(' + ')}]` : u.builds.map(x => `[${esc(x)}]`).join(', ')).join(', ')}</span></div>
    <div class="help" style="margin:4px 0">Each code's lines in a block <code># shipyard: for CODE</code> … <code># shipyard: end</code>: written into the runs that have a build of the code (in a run group once per build, <code>{code}</code>, <code>{variant}</code>, <code>{CODE.env}</code>, <code>{CODE.prefix}</code> that build's), left out of the others; in the runs of a build alone <code>{CODE.env}</code>, <code>{CODE.prefix}</code> are its environment and build. Lines outside the blocks: in every run. E.g.
<pre class="mono" style="margin:4px 0">${esc(codes.map(c => `# shipyard: for ${c}
(
  {${c}.env}
  {launcher} {${c}.prefix}/bin/PROGRAM > {point_dir}/out.txt
)
# shipyard: end`).join('\n'))}</pre></div>`;
  }
  const same = units.filter(u => u.key !== cur.key && (u.group !== undefined) === (cur.group !== undefined));
  return `<div class="row" style="margin:4px 0;gap:6px">${oneBox}<span class="segs" style="margin-bottom:0">${units.map(u => `<a class="${u.key === cur.key ? 'on' : ''}" data-sfscode="${esc(u.key)}" title="the job script of ${esc(u.group !== undefined ? u.builds.join(' + ') : u.label + "'s builds that run alone")}">${esc(u.label)}</a>`).join('')}</span>
    <span class="meta">${cur.group !== undefined ? `the job script of the runs of ${cur.builds.map(esc).join(' + ')}` : `the job script of ${esc(cur.label)}'s runs (${cur.builds.map(esc).join(', ')}, each alone)`} (each its own #SBATCH options)</span>
    <span style="margin-left:auto">${same.map(u => `<button class="small" data-sfscopy="${esc(u.key)}" title="Replace this job script with that of ${esc(u.label)}">Copy from ${esc(u.label)}</button>`).join('')}</span></div>${help}`;
}
export function readStudyForm() {
  const root = $('#study-form');
  if (!root || !app.runForm) return app.runForm;
  const f = {...app.runForm, scaling: {...(app.runForm.scaling || {})}, profile: {...(app.runForm.profile || {})}};
  for (const el of root.querySelectorAll('[data-s]')) {
    if (el.type === 'radio' && !el.checked) continue;
    const [a, b] = el.dataset.s.split('.'), v = el.type === 'checkbox' ? el.checked : el.value;
    if (b) f[a][b] = v; else f[a] = v;
  }
  for (const k of ['variants', 'targets', 'codes']) if (k !== 'codes' || root.querySelector('[data-sl="codes"]')) f[k] = [...root.querySelectorAll(`[data-sl="${k}"]:checked`)].map(x => x.value);
  f.jobs = jobsOf(app.runForm).map(j => ({...j, machines: (j.machines || []).filter(m => (f.targets || []).includes(m)), profile: {...(j.profile || {})}}));  // (a machine no longer run on: out of its job script)
  root.querySelectorAll('[data-jcard]').forEach(c => {
    const j = f.jobs[+c.dataset.jcard - 1];
    if (j) c.querySelectorAll('[data-j]').forEach(el => { const [a, b] = el.dataset.j.split('.'); if (b) j[a][b] = el.value; else j[a] = el.value; });
  });
  f.codes = (f.codes || []).length ? f.codes : formCodes(app.runForm);
  f.code = f.codes[0] || '';
  if (f.codes.length > 1) {  // (each code's variants; a code just ticked: its default)
    f.variants_of = Object.fromEntries(f.codes.map(x => { const els = root.querySelectorAll(`[data-sl="variants:${x}"]`);
      return [x, els.length ? [...els].filter(e => e.checked).map(e => e.value) : ((app.runForm.variants_of || {})[x] || (x === app.runForm.code ? app.runForm.variants : null) || ['default'])]; }));
    f.variants = f.variants_of[f.code];
  } else {
    if (!root.querySelector('[data-sl="variants"]')) f.variants = ((app.runForm.variants_of || {})[f.code]) || app.runForm.variants || ['default'];
    f.variants_of = {[f.code]: f.variants};
  }
  delete f.codes_one_run;
  let renum = {};
  if (root.querySelector('[data-tg]')) {  // (the run groups: by the number chosen, numbered anew from 1)
    const by = {};
    root.querySelectorAll('[data-tg]').forEach(e => { if (e.value) (by[e.value] = by[e.value] || []).push(e.dataset.tg); });
    const nums = Object.keys(by).map(Number).sort((a, b) => a - b);
    renum = Object.fromEntries(nums.map((k, i) => [`group:${k}`, `group:${i + 1}`]));
    f.run_groups = nums.map(k => ({builds: by[k]}));
  }
  {  // (each code its own targets: a field per code, data-btcode; one code: the field build_target)
    const all = {...(app.runForm.build_targets || {})}, one = root.querySelector('[data-s="build_target"]');
    if (one) all[formCodes(app.runForm)[0]] = one.value;
    root.querySelectorAll('[data-btcode]').forEach(e => { all[e.dataset.btcode] = e.value; });
    if (f.codes.length > 1) { f.build_targets = Object.fromEntries(f.codes.map(x => [x, all[x] || ''])); f.build_target = f.build_targets[f.codes[0]]; }
    else { delete f.build_targets; f.build_target = all[f.codes[0]] ?? f.build_target ?? ''; }
  }
  const units1 = formUnits(f), hadOne = !Object.keys(app.runForm.scripts || {}).length;  // (one job script so far)
  if (units1.length > 1 && f.one_script === undefined) f.one_script = hadOne;  // (one script so far: it stays one)
  if (units1.length <= 1 && hadOne) delete f.scripts;  // (one before, one now (builds grouped otherwise, a code added): it stays, the checks say what no longer fits)
  else if (units1.length > 1 && f.one_script) delete f.scripts;  // (one job script for all: the field's)
  else if (units1.length > 1 && app.runForm.one_script && hadOne) f.scripts = Object.fromEntries(units1.map(u => [u.key, f.script]));  // (a script each now: each starts as the one)
  else {  // (a job script per unit, a code's builds that run alone or a group: the field holds data-unit's)
    const all = {}, units = formUnits(f), keys = units.map(u => u.key);
    for (const [k, x] of Object.entries(app.runForm.scripts || {})) all[renum[k] || (k.startsWith('group:') && Object.keys(renum).length ? '' : k)] = x;
    const ed = root.querySelector('[data-s="script"]'), shown = (ed && ed.dataset.unit) || (formUnits(app.runForm)[0] || {}).key;
    const sk = shown && shown.startsWith('group:') && Object.keys(renum).length ? renum[shown] : shown;
    if (sk && (ed || !Object.keys(app.runForm.scripts || {}).length)) all[sk] = f.script;  // (no field: f.script is the one script's only when there is one)
    delete all[''];
    const soloText = () => (units.find(u => u.group === undefined && all[u.key] !== undefined) || {}).key;
    for (const u of units) if (all[u.key] === undefined) all[u.key] = u.group !== undefined ? scriptTemplate(f, u) : (soloText() ? all[soloText()] : scriptTemplate(f, u));
    const cur = keys.includes(app.sfScriptCode) ? app.sfScriptCode : keys[0];
    if (keys.length > 1) f.scripts = Object.fromEntries(keys.map(k => [k, all[k]])); else delete f.scripts;
    f.script = all[cur] ?? f.script;
  }
  const rows = k => [...root.querySelectorAll(`[data-srow="${k}"]`)];
  const val = (r, k) => { const e = r.querySelector(`[data-r="${k}"]`); return e ? (e.type === 'checkbox' ? e.checked : e.value) : ''; };
  f.axes = rows('axes').map(r => ({name: val(r, 'name'), values: val(r, 'values'), zip: val(r, 'zip') || '', about: val(r, 'about'), one_run: !!val(r, 'one_run')}));
  f.computed = rows('computed').map(r => ({name: val(r, 'name'), expr: val(r, 'expr'), about: val(r, 'about')}));
  f.outputs = rows('outputs').map(r => ({name: val(r, 'name'), path: val(r, 'path'), about: val(r, 'about'), keep: val(r, 'keep')}));
  if (root.querySelector('[data-skeep]')) f.keep_std = Object.fromEntries([...root.querySelectorAll('[data-skeep]')].map(x => [x.dataset.skeep, x.checked]));
  f.files = rows('files').map(r => ({name: val(r, 'name'), text: val(r, 'text'), fill: val(r, 'fill'), source: r.dataset.source || '', code: val(r, 'code')}));
  f.uses = rows('uses').map(r => ({...(r.querySelector('[data-mv]') ? (vs => ({value: vs[0] || '', values: vs}))([...r.querySelectorAll('[data-mv]:checked')].map(x => x.value)) : {value: val(r, 'value'), values: [val(r, 'value')]}), as: val(r, 'as'), text: val(r, 'text'), file: val(r, 'file'), lang: val(r, 'lang') || 'shell', src: val(r, 'src') || 'here', patches: [...r.querySelectorAll('[data-upatch]:checked')].map(x => x.value), code: val(r, 'code')}));
  // (the values taken: the study's Post-process tab; the form keeps them as they are)
  const loc = $('#sf-location'); if (loc) app.runLoc = loc.value;
  return f;
}
const step = (n, title, help, body, extra = '') => `<section class="step"><h4><span class="num">${n}</span>${title}${extra}</h4>${help ? `<div class="help">${help}</div>` : ''}${body}</section>`;
function studyEditorHtml(isNew) {
  const f = app.runForm, L = runMeta.locations || [], codes = runMeta.codes || {};
  if (!f) return app.runFormInfo.loadError ? `<div class="banner err">${esc(app.runFormInfo.loadError)}</div>` : '<p class="meta pulse">loading…</p>';
  if (!isNew && runToml && runToml.hist && runToml.name === app.runSel) return studyHistHtml();
  if (!isNew && runToml && runToml.on && runToml.name === app.runSel) return studyTomlHtml();
  const close = isNew ? '<button data-rnew-cancel title="Close without creating">✕</button>' : '';
  if (isNew && !L.length) return `<div class="editor"><div class="row"><h3>${ico('study')}New study</h3><span style="margin-left:auto">${close}</span></div>
    <p>First, where studies go: a directory with one directory per study.</p>
    <div class="fields"><label>directory</label><div><input type="text" id="rglob" value="~/studies/*/study.toml" spellcheck="false">
      <div class="hint">* is the study's id (a number: 1, 2, …). Kept in the configuration (${esc(runMeta.config_path || 'shipyard.toml')}).</div></div></div>
    <p><button class="primary" data-rglob>Use it</button></p></div>`;
  if (isNew && !L.some(l => l.pattern === app.runLoc)) app.runLoc = L[0].pattern;
  const c = codes[f.code] || {variants: {}}, vs = Object.keys(c.variants);
  const fc = formCodes(f), multi = fc.length > 1;
  const chosenOf = x => (((f.variants_of || {})[x]) || (x === f.code ? f.variants : null) || ['default']).filter(v => v in ((codes[x] || {}).variants || {}));
  const chosen = chosenOf(f.code);
  const built = new Set(fc.flatMap(x => chosenOf(x).flatMap(v => ((codes[x] || {}).variants || {})[v] || [])));
  const checks = (k, items) => items.length ? `<div class="checkrow">${items.map(([v, l, on, title]) => `<label class="meta" title="${esc(title || '')}"><input type="checkbox" data-sl="${k}" value="${esc(v)}" ${on ? 'checked' : ''}> <span>${l}</span></label>`).join('')}</div>` : '';
  const tItems = [];
  for (const [m, ts] of Object.entries(runMeta.machines || {})) {
    const here = ts.filter(t => built.has(t));
    if (!here.length) continue;
    if (ts.length > 1 || ts[0] !== m) tItems.push([m, `<b>${esc(m)}</b> (all)`, f.targets.includes(m), `every environment of ${m} it is built in`]);
    for (const t of here) tItems.push([t, esc(t), f.targets.includes(t)]);
  }
  for (const t of f.targets) if (!tItems.some(x => x[0] === t)) tItems.push([t, `<span class="cellerr">${esc(t)} (not built there)</span>`, true]);
  const sc = f.scaling || {}, over = (sc.over || 'nodes').trim() || 'nodes';
  const names = new Set([...(f.axes || []).map(a => a.name.trim()), ...(sc.kind ? [over, over + '_grid', 'size', 'local_size'] : [])].filter(Boolean));
  const axisRow = (a, i) => `<div class="vrow" data-srow="axes"><span class="vdesc"><input type="text" data-r="about" value="${esc(a.about || '')}" placeholder="what it is (optional)" spellcheck="false" title="what the value is: shown with it"></span>
    <span class="vname"><input type="text" data-r="name" value="${esc(a.name)}" placeholder="SOLVER" spellcheck="false" class="mono" title="a name: {NAME} is its value in the job script and the files"></span>
    <span class="vfield"><input type="text" data-r="values" value="${esc(a.values)}" placeholder="cg, gmres, bicgstab  or  4:16:4" spellcheck="false" class="mono" title="its values, separated by commas; whole numbers also as a range, start:stop:step (stop included: 4:16:4 is 4, 8, 12, 16) or start:stop (step 1: 1:4 is 1, 2, 3, 4), alone or among others (1, 2, 8:32:8); &quot;4:16&quot; in quotes: a text"><div data-rng>${rangeNoteHtml(a.values)}</div></span>
    <span class="vextra"><select data-r="zip" class="zipsel${zipOf(a) ? ' on' : ''}" title="Paired: goes through its values together with the others of its group (1st with 1st, 2nd with 2nd …) instead of every combination; the groups (A, B …) are crossed with each other and with the values not paired. E.g. v1, v2 in A and v3, v4 in B: each pair of v1, v2 with each pair of v3, v4">${
      [...new Set(['', 'A', 'B', 'C', 'D', ...(f.axes || []).map(zipOf).filter(Boolean)])].map(g => `<option value="${esc(g)}" ${g === zipOf(a) ? 'selected' : ''}>${g ? 'paired ' + esc(g) : 'not paired'}</option>`).join('')}</select>
    <label class="onerun${a.one_run ? ' on' : ''}" title="${esc(ONE_TIP)}"><input type="checkbox" data-r="one_run" ${a.one_run ? 'checked' : ''}>in one run</label>
    <button class="small" data-srm="axes" data-i="${i}">Remove</button></span></div>`;
  const computedRow = (c, i) => `<div class="vrow" data-srow="computed"><span class="vdesc"><input type="text" data-r="about" value="${esc(c.about || '')}" placeholder="what it is (optional)" spellcheck="false" title="what the value is: shown with it"></span>
    <span class="vname"><input type="text" data-r="name" value="${esc(c.name)}" placeholder="ranks_grid" spellcheck="false" class="mono" title="a name: {NAME} is its value in the job script and the files"></span>
    <span class="vfield"><input type="text" data-r="expr" value="${esc(c.expr)}" placeholder="nodes_grid * node_ranks" spellcheck="false" class="mono" title="how it is worked out: values, numbers, grids (2x2x1), + - * / // % **, ( ), x[0], prod, sum, len, mean, min, max, abs, round, sqrt …"></span>
    <span class="vextra"><span data-cval="${esc(c.name.trim())}">${computedValHtml(c.name.trim())}</span>
    <button class="small" data-srm="computed" data-i="${i}">Remove</button></span></div>`;
  const fileRow = (x, i) => `<div class="srow fcoll${!x.name || sfFileShown.has(sfFileKey(x.name)) ? '' : ' closed'}" data-srow="files" data-source="${esc(x.source || '')}"><div class="row"><a class="subtog" title="open / close: its text">▸</a><input type="text" data-r="name" value="${esc(x.name)}" placeholder="input.txt" spellcheck="false" class="mono" style="max-width:260px" title="its name in the run's directory">
    <label class="meta" title="replace {NAME} by the run's values; off: written exactly as it is"><input type="checkbox" data-r="fill" ${x.fill !== false ? 'checked' : ''}> fill in placeholders</label>
    ${codeSelHtml(f, x.code, 'the runs of which code get it (all: every code\'s)', true)}
    <span class="meta fsum">${sfFileSum(x.text)}</span>
    <span style="margin-left:auto"><button class="small" data-srm="files" data-i="${i}">Remove</button></span></div>
    <textarea data-r="text" data-lang="${langOf(x.name)}" class="mono" rows="${Math.min(20, (x.text || '').split('\n').length + 2)}" spellcheck="false" placeholder="size = {size}\nsolver = {SOLVER}">${esc(x.text || '')}</textarea></div>`;
  const valueNames = [...(sc.kind ? [over, over + '_grid', 'size', 'local_size'] : []), ...(f.axes || []).map(a => a.name.trim()).filter(Boolean)];
  const useRow = (u, i) => {
    const k = USE_KIND[u.as] || USE_KIND.flag, opts = valueNames.includes(u.value) || !u.value ? valueNames : [u.value, ...valueNames];
    const grp = (when, label) => `<optgroup label="${label}">${USE_KINDS.filter(x => x[1] === when).map(x => `<option value="${x[0]}" ${x[0] === k[0] ? 'selected' : ''}>${x[2]}</option>`).join('')}</optgroup>`;
    const sel = useNames(u).filter(Boolean);
    const valueField = k[0] === 'script' ? `<details class="mval" data-mvals><summary class="mono" title="the values the script sets (one or several): the first is {} and $VALUE">${esc(sel.join(', ') || 'choose…')}</summary><div class="mval-list"><div class="meta">the values it sets in one go (the first: <code>{}</code>, <code>$VALUE</code>)</div>${valueNames.map(m => `<label><input type="checkbox" data-mv value="${esc(m)}" ${sel.includes(m) ? 'checked' : ''}> <code>${esc(m)}</code></label>`).join('')}</div></details>` : '';
    return `<div class="srow use" data-srow="uses"><div class="row">
      ${valueField || `<select data-r="value" title="the value">${opts.map(n => `<option value="${esc(n)}" ${n === u.value ? 'selected' : ''}>${esc(n)}${valueNames.includes(n) ? '' : ' (no such value)'}</option>`).join('') || '<option value="">(add a value first)</option>'}</select>`}
      <span class="meta">used as</span>
      <select data-r="as" title="how it gets into the runs">${grp('run', 'at run time: the same build for every value')}${grp('build', 'at compile time: a build per value')}</select>
      ${codeSelHtml(f, u.code, k[1] === 'build' ? 'the code it is compiled into' : 'the runs of which code it is used in (all: every code\'s)', k[1] !== 'build')}
      ${k[0] === 'file' ? comboHtml('sf-usefile-' + i, u.file || '', (f.files || []).filter(x => x.name).map(x => [x.name, 'files of the run (step Input)']), 'input.txt', false, {attrs: 'data-r="file"', width: '150px', title: 'the run\'s file'}) : ''}
      ${k[0] === 'patch' ? (ps => `<details class="mval" data-upatches><summary class="mono" title="the edits of the code it is filled into (tab Patch)">${esc((u.patches || []).join(', ') || 'choose…')}</summary><div class="mval-list"><div class="meta">the edits it is filled into</div>${ps.length ? ps.map(p => `<label><input type="checkbox" data-upatch value="${esc(p.file)}" ${(u.patches || []).includes(p.file) ? 'checked' : ''}> <code>${esc(p.file)}</code></label>`).join('') : '<div class="meta">no edits yet: tab <a data-sftab="patch">Patch</a></div>'}${(u.patches || []).filter(x => !ps.some(p => p.file === x)).map(x => `<label><input type="checkbox" data-upatch value="${esc(x)}" checked> <code>${esc(x)}</code> (no such edit)</label>`).join('')}</div></details>`)(f.patches || []) : ''}
      ${k[0] === 'template' ? `<input type="text" data-r="file" value="${esc(u.file || '')}" placeholder="include/config.h.in" spellcheck="false" class="mono" style="width:200px" title="the file, a path in the code's repository">` : ''}
      ${k[0] === 'script' ? `<select data-r="src" title="where the script is">${[['here', 'written here'], ['repo', 'a script of the code (its repository)']].map(([x, l]) => `<option value="${x}" ${x === (u.src || 'here') ? 'selected' : ''}>${l}</option>`).join('')}</select>
          ${u.src === 'repo' ? `<span class="meta">path</span><input type="text" data-r="file" value="${esc(u.file || '')}" placeholder="tools/set_size.py" spellcheck="false" class="mono" style="width:190px" title="its path in the code's repository">
            ` : ''}
          <select data-r="lang" title="what runs it">${[['shell', u.src === 'repo' ? 'bash' : 'shell (bash)'], ['python', u.src === 'repo' ? 'python3' : 'Python']].map(([x, l]) => `<option value="${x}" ${x === (u.lang || (/\.py$/.test(u.file || '') ? 'python' : 'shell')) ? 'selected' : ''}>${l}</option>`).join('')}</select>`
        : k[0] === 'patch' ? '<span style="flex:1"></span>' : `<input type="text" data-r="text" value="${esc(u.text || '')}" placeholder="${esc(useDefault(u))}" spellcheck="false" class="mono" style="flex:1;min-width:140px" title="empty: ${esc(useDefault(u))}">`}
      <span class="pill ${k[1] === 'build' ? 'build' : ''}">${k[1] === 'build' ? 'a build per value' : 'run time'}</span>
      ${k[0] === 'template' || k[0] === 'script' ? '<button class="small" data-ssrcprev title="Try it on a copy of the source (here, not on the machine) and show what it changes">Preview the change</button>' : ''}
      <button class="small" data-srm="uses" data-i="${i}">Remove</button></div>
      ${k[0] === 'branch' ? refChipsHtml(u.value) : ''}
      ${k[0] === 'script' && u.src === 'repo' ? `<div class="row argsrow"><span class="meta">arguments</span><input type="text" data-r="text" value="${esc(u.text || '')}" placeholder="--size {}" spellcheck="false" class="mono" style="flex:1;min-width:240px" title="what the script is called with, as on a command line: {} (or {${esc(u.value || 'NAME')}}) is the value; the parts of a value like 2x3x4: {${esc(u.value || 'NAME')}[0]}, {${esc(u.value || 'NAME')}[1]}, … Empty: just the value"></div>` : ''}
      <div data-usewarn>${useWarnHtml(u)}</div>
      ${k[0] === 'patch' ? `<div data-upatchlines>${usePatchLinesHtml(u)}</div>` : ''}
      ${k[0] === 'script' ? `<div class="callprev" data-callprev>${callPreviewHtml(u, f)}</div>` : ''}
      ${k[0] === 'script' && u.src === 'repo' ? `<div class="srcchk" data-srcfile="${esc(u.file || '')}">${srcCheckHtml(u.file)}</div>` : ''}
      ${k[0] === 'script' && u.src !== 'repo' ? `<textarea data-r="text" data-lang="${u.lang === 'python' ? 'py' : 'sh'}" class="mono" rows="${Math.min(14, (u.text || '').split('\n').length + 2)}" spellcheck="false" placeholder="${u.lang === 'python' ? "import os, re\np = 'src/params.h'\ntext = open(p).read()\nopen(p, 'w').write(re.sub(r'#define N .*', '#define N ' + os.environ['VALUE'], text))" : 'sed -i "s/^#define N .*/#define N $VALUE/" src/params.h'}">${esc(u.text || '')}</textarea>` : ''}
      <div class="hint">${k[4]}</div></div>`;
  };
  const refChipsHtml = n => {  // (the code's branches and tags: a pick adds one to the value's values)
    const rk = c.ref_kinds || (c.refs || []).map(r => [r, 'branch']), ax = (f.axes || []).find(a => a.name.trim() === n), have = new Set(ax ? axisValues(ax).map(x => x.trim()) : []);
    if (!rk.length) return '<div class="srcchk meta">no branches found in the code\'s local clone</div>';
    const label = {branch: 'branches', origin: 'branches on origin', tag: 'tags'};
    const opts = rk.filter(([r]) => !have.has(r)).map(([r, k]) => [r, label[k] || k]);
    return `<div class="srcchk refs row" style="gap:6px"><span class="meta">add a branch or tag of ${esc(f.code)} to ${esc(n)}:</span>${comboHtml('sf-ref-' + n.replace(/\W/g, '_'), '', opts,
      `${opts.length} branches and tags: pick, or type one (Enter)`, false, {width: '340px', pick: r => addRefValue(n, r)})}</div>`;
  };
  const usedBy = n => [...(f.uses || []).filter(u => useNames(u).includes(n)).map(u => (USE_KIND[u.as] || USE_KIND.flag)[2]),
    ...(f.patches || []).filter(p => ptNamesFor(f, p.file).includes(n) && !(f.uses || []).some(u => u.as === 'patch' && u.value === n)
      && ptAdded(p.diff).some(l => new RegExp(`\\{${n.replace(/\W/g, '')}(\\[\\d+\\])?\\}`).test(l))).map(p => `patch of ${p.file} (compile time)`)];
  const usesSummary = valueNames.filter(n => !n.endsWith('_grid') || usedBy(n).length).map(n => `<code>${esc(n)}</code>: ${usedBy(n).join(' + ') || '<span class="meta">a placeholder only</span>'}`).join(' · ');
  const EX_HOW = {regex: ['text pattern', 'Elapsed: ([0-9.]+) s', 'a regular expression: the part in ( ) is the value'],
    csv: ['CSV column', 'time', 'the column: its name in the first line, or its number from 0 (comma, semicolon, tab or space separated)'],
    json: ['JSON key', 'timings.solve', 'the key, with dots for keys inside (a list item by its number: steps.0)'],
    file: ['the whole file', '', 'kept as it is, in the results folder; the column has its path there']};
  const exRow = (e, i) => {
    const how = EX_HOW[e.how] ? e.how : 'regex', detail = how === 'regex' ? e.regex : how === 'csv' ? e.column : e.key, whole = how === 'file';
    return `<div class="srow extract" data-srow="extract"><input type="text" data-r="name" value="${esc(e.name)}" placeholder="time" spellcheck="false" class="mono" title="its name: a column of the results table">
    ${outFileSelect(e.file, 'data-r="file"', 'the file of the run it is in: stdout (what it prints), stderr, or an output file (step Output)')}
    <select data-r="how" title="how to read it">${Object.entries(EX_HOW).map(([x, [l]]) => `<option value="${x}" ${x === how ? 'selected' : ''}>${l}</option>`).join('')}</select>
    ${whole ? `<span class="meta" title="${esc(EX_HOW.file[2])}">kept whole → <code>${esc(f.results || 'results')}/files/…</code></span><span></span>`
      : `<input type="text" data-r="detail" value="${esc(detail || '')}" placeholder="${esc(EX_HOW[how][1])}" spellcheck="false" class="mono" title="${esc(EX_HOW[how][2])}">
    <select data-r="type" title="the value's type">${[['float', 'number'], ['int', 'whole number'], ['str', 'text']].map(([x, l]) => `<option value="${x}" ${x === (e.type || 'float') ? 'selected' : ''}>${l}</option>`).join('')}</select>`}
    ${whole ? '<span class="meta" title="every file the name or pattern matches is kept (several: the column has a list)">each file</span>'
      : matchHtml(e.match, e.nth, 'which one, if it is found several times (several lines, rows or files)')}
    <button class="small" data-srm="extract" data-i="${i}">Remove</button></div>`;
  };
  const outRow = (o, i) => `<div class="srow outfile" data-srow="outputs"><input type="text" data-r="name" value="${esc(o.name)}" placeholder="${esc(outName(o.path) || 'timings')}" spellcheck="false" class="mono" title="its name: for Post-process and the results (empty: the path)">
    ${comboHtml('sf-outpath-' + i, o.path, () => scriptOutPaths(readStudyForm()), 'out/timings_{N}.json', false, {attrs: 'data-r="path"', full: true, paths: true, none: 'the job script writes no file: no shipyard_capture -f FILE, no > FILE', title: "its path relative to the run's directory: wildcards (*, ?, **/) and the run's values ({N}) can be used; ▾: the files the job script writes (shipyard_capture -f, > 2> >> 2>> &>)"})}
    <input type="text" data-r="about" value="${esc(o.about || '')}" placeholder="what is in it (optional)" spellcheck="false">
    <label class="meta" title="also in the results folder"><input type="checkbox" data-r="keep" ${o.keep !== false ? 'checked' : ''}> in results/</label>
    <button class="small" data-srm="outputs" data-i="${i}">Remove</button><div class="omatch meta" data-omatch="${i}">${outMatchHtml(o)}</div></div>`;
  const doneRuns = !isNew && app.runData && app.runData.runs ? app.runData.runs.filter(r => r.run && r.run.state === 'completed') : [];
  const save = `<button class="primary" data-ssave>${isNew ? 'Create' : 'Save'}</button>`;
  const radio = (v, label, help) => `<label class="choice${(sc.kind || '') === v ? ' on' : ''}"><input type="radio" name="sf-kind" data-s="scaling.kind" value="${v}" ${(sc.kind || '') === v ? 'checked' : ''}><b>${label}</b><span>${help}</span></label>`;
  const vhead = `<div class="vrow vhead meta"><span>description</span><span>name</span><span>values</span><span></span></div>`;
  const chead = `<div class="vrow vhead meta"><span>description</span><span>name</span><span>worked out as</span><span>this run</span></div>`;
  const vrow = (desc, name, field, hint, extra = '') => `<div class="vrow"><span class="vdesc">${desc}</span><span class="vname">${name}</span><span class="vfield">${field}</span><span class="vextra">${extra}</span>${hint ? `<div class="hint vhint">${hint}</div>` : ''}</div>`;
  const scaling = `<div class="choices">${radio('', 'No scaling', 'only the values below')}${radio('strong', 'Strong scaling', 'the same problem on more and more resources: the time should drop')}${radio('weak', 'Weak scaling', 'the problem grows with the resources: the time should stay the same')}</div>
    ${sc.kind ? `<div class="vtab">
      ${vhead}
      ${vrow('scaled resource', '<span class="meta">its name: the placeholder below</span>', comboHtml('sf-over', sc.over || 'nodes', [...['nodes', 'ntasks', 'gpus', 'threads'].map(x => [x, 'usual']), ...(f.axes || []).map(a => a.name.trim()).filter(n => n && !['nodes', 'ntasks', 'gpus', 'threads'].includes(n)).map(n => [n, 'values of the study'])], 'nodes', false, {attrs: 'data-s="scaling.over"', width: '160px'}),
        `what grows from run to run: <code>nodes</code>, <code>ntasks</code>, <code>gpus</code>, <code>threads</code> …; use its placeholder in the job script, e.g. <code>#SBATCH --nodes={nodes}</code>`)}
      ${vrow(`how many ${esc(over)}`, `${phChip(over)} ${phChip(over + '_grid')}`, `<input type="text" data-s="scaling.counts" value="${esc(sc.counts || '')}" placeholder="1, 2, 4, 8, 16" spellcheck="false" class="mono${scalingBad(sc.counts, 'counts').length ? ' invalid' : ''}"><div class="err-inline" style="margin-top:4px" data-scbad="counts">${scalingBadText(scalingBad(sc.counts, 'counts'), 'counts')}</div>`,
        `one run each (times the other values). A problem split per direction: grids like <code>1x1x1, 2x1x1, 2x2x1</code>; then <code>{${esc(over)}}</code> is the product and <code>{${esc(over)}_grid}</code> the grid (a count alone: the count)`)}
      ${sc.kind === 'strong'
        ? vrow('problem size (the whole)', `${phChip('size')} ${phChip('local_size')}`, `<input type="text" data-s="scaling.size" value="${esc(sc.size || '')}" placeholder="1000000  or  256x256x256" spellcheck="false" class="mono${scalingBad(sc.size, 'size').length ? ' invalid' : ''}"><div class="err-inline" style="margin-top:4px" data-scbad="size">${scalingBadText(scalingBad(sc.size, 'size'), 'size')}</div>`,
          `the same in every run (several: a curve each): <code>{size}</code>. Shipyard works out the part of each one of ${esc(over)}: <code>{local_size}</code> = size / ${esc(over)} (per direction for grids; it must divide)`)
        : vrow(`size per one of ${esc(over)}`, `${phChip('local_size')} ${phChip('size')}`, `<input type="text" data-s="scaling.size" value="${esc(sc.size || '')}" placeholder="100000  or  64x64x64" spellcheck="false" class="mono${scalingBad(sc.size, 'size').length ? ' invalid' : ''}"><div class="err-inline" style="margin-top:4px" data-scbad="size">${scalingBadText(scalingBad(sc.size, 'size'), 'size')}</div>`,
          `the same in every run (several: a curve each): <code>{local_size}</code>. Shipyard works out the whole problem: <code>{size}</code> = local size × ${esc(over)} (per direction for grids)`)}
    </div>` : ''}`;
  const sections = [
    ['where', 'Where', 'What runs where', 'A study runs a program that shipyard builds, on the machines you choose, once for every combination of the values in <i>What varies</i>.', `<div class="fields">
      ${isNew ? sfld('in', '', '', {html: `<select id="sf-location">${L.map(l => `<option value="${esc(l.pattern)}" ${l.pattern === app.runLoc ? 'selected' : ''}>${esc(l.dir)}/</option>`).join('')}</select>`, hint: 'where shipyard keeps it (its own directory, numbered): results and copied-back outputs go there too'}) : ''}
      ${sfld('name', 'title', f.title, {ph: 'Solver scaling on daint', hint: 'the name shown: any text, changed any time (nothing moves)'})}
      ${sfld('directory', '', '', {html: isNew ? `<span class="meta">${esc(((L.find(l => l.pattern === app.runLoc) || {}).dir) || '')}/<i>the next number</i>, given when it is created</span>`
        : pathCopy(app.runFormInfo.dir || ''), hint: isNew ? 'its id: the directory, its runs, its paths on the machines, the CLI (it never changes)'
        : `its id <code>${esc(f.name)}</code>: the directory, its runs, its paths on the machines, the CLI (<code>shipyard study submit ${esc(f.name)}</code>); it never changes`})}
      ${sfld('description', 'description', f.description, {md: true, ph: 'How the solver scales on 1 to 16 nodes', hint: 'Markdown: **bold**, *italic*, `code`, - lists, | tables |, [links](https://…)'})}
      ${sfld(multi ? 'codes' : 'code', '', '', {html: checks('codes', Object.keys(codes).map(x => [x, esc(x), fc.includes(x)])),
        hint: multi ? 'each code its builds (its variants, below): each build its own runs (<code>{code}</code> and <code>{variant}</code> are values of the points, columns of the results), unless builds share runs (run group, below)'
          : 'the program, as configured under Configuration → codes (several: each is compared)'})}
      ${multi ? sfld('variants', '', '', {html: fc.map(x => `<div class="row" style="gap:8px"><span class="mono" style="min-width:90px">${esc(x)}</span>${checks('variants:' + x, Object.keys((codes[x] || {}).variants || {}).map(v => [v, esc(v), chosenOf(x).includes(v)])) || '<span class="meta">none</span>'}</div>`).join(''),
          hint: 'which builds of each code (several: each is compared)'})
        : sfld('variants', '', '', {html: checks('variants', vs.map(v => [v, esc(v), chosen.includes(v)])) || '<span class="meta">none</span>', hint: 'which builds of it (several: each is compared)'})}
      ${buildIds(f).length > 1 ? sfld('run group', '', '', {html: runGroupsHtml(f),
          hint: 'builds with the same number share a run: one job, one job script that runs each (<code>{CODE.env}</code>, <code>{CODE.prefix}</code> of each code; several builds of a code: a <code># shipyard: for CODE</code> block, once per build), a point of each in the results. –: a run of its own (tab Job script: one job script for all, each code’s lines in a <code># shipyard: for CODE</code> block, or a job script each)'}) : ''}
      ${sfld('machines', '', '', {html: checks('targets', tItems) || '<span class="cellerr">built nowhere: choose a variant</span>', hint: 'where it runs (where the chosen variants are built)'})}
      ${sfld('commit', '', '', {html: sselect('commit', f.commit, [['pin', 'the commit when first submitted (later changes of the code do not change the study)'], ['follow', 'whatever the code is when a run is submitted']])})}
    </div>
    <details style="margin-top:14px"${f.hooks || f.array_limit || f.launcher ? ' open' : ''}><summary class="meta">Advanced: how the runs are launched, hooks</summary><div class="fields">
      ${sfld('scheduler', '', '', {html: sselect('launcher', f.launcher, [['', 'as configured for each machine (default: Slurm)'], ['slurm', 'Slurm job arrays'], ['shell', 'none: one run after another']]),
        hint: 'how the runs are queued. How each is started, the launcher (<code>{launcher}</code>: <code>mpirun -n {ntasks}</code>, <code>srun</code> …): Configuration → Runs (the machine\'s or its environment\'s)'})}
      ${sfld('array limit', 'array_limit', f.array_limit, {mono: true, ph: 'none', hint: 'at most this many runs of a job array at the same time'})}
      ${sfld('hooks (Python)', 'hooks', f.hooks, {area: true, mono: true, rows: 8, lang: 'py', ph: 'def check(p):\n    if p["nodes"] > 8 and p["size"] < 1000: return "too small for 8 nodes"', hint: 'optional: point(p) → p (changed values), None, or False (skip the point); check(p) → a problem (text) or None; extract(run_dir, p) → {name: value}'})}
    </div></details>`],
    ['patch', 'Patch', 'Patch: edits of the code', `Edits of the files of ${f.code ? `<code>${esc(f.code)}</code>` : 'the code'}, made here on the source the study builds (the commit of its builds) and applied to the checkout (<code>git apply</code>) before it is built, before the values used as markers or scripts change it: every build of the study has them. Choose a file, edit it, <i>Save edit</i>: each edit is listed with its diff, to edit again or remove. The study's <i>Save</i> keeps them (in its <code>patches/</code>).`,
      `<div id="sf-patch">${patchHtml()}</div>`],
    ['varies', 'What varies', 'What varies between runs', 'Each run is one <i>point</i>: one value of everything that varies. Choose a scaling study and/or add values of your own; every combination is run, except that values <i>paired</i> in a group (A, B …) go through their values together (1st with 1st …), and the groups are crossed with the rest. Each name becomes a placeholder, <code>{NAME}</code>, for the job script and the files.', `
      ${scaling}
      <div class="subhead">Other values <span class="help">anything else to compare: e.g. <code>SOLVER</code> = <code>cg, gmres</code>, <code>BLOCK</code> = <code>8, 16, 32</code>, an input deck. Paired values go through their values together instead of every combination. <i>In one run</i>: all of a value's values go into each run (one job goes through them: <code># shipyard: for NAME</code> … <code># shipyard: end</code> in the job script), each still a point of the results</span><button class="small" data-sadd="axes">+ Value</button><button class="small" data-sbranches title="A value BRANCH whose values are branches of the code: a build of each">+ Compare branches</button></div>
      ${(f.axes || []).length ? `<div class="vtab">${vhead}${(f.axes || []).map(axisRow).join('')}</div>` : ''}
      <div class="subhead">Computed values <span class="help">worked out for each run from the others, e.g. <code>ranks_grid</code> = <code>nodes_grid * node_ranks</code> (with a run var <code>node_ranks</code> of each run environment: how one node's ranks split), <code>local_lattice</code> = <code>size / ranks_grid</code>. Grids go part by part: <code>2x3x4 * 3</code> = <code>6x9x12</code>, <code>2x3x4 * 5x6x7</code> = <code>10x18x28</code>; <code>/</code> must divide (<code>//</code> rounds down); <code>prod(g)</code>, <code>sum</code>, <code>min</code>, <code>max</code>, <code>g[0]</code>. Each is a placeholder, <code>{NAME}</code>, and a column of the results</span><button class="small" data-sadd="computed">+ Computed value</button></div>
      ${(f.computed || []).length ? `<div class="vtab">${chead}${(f.computed || []).map(computedRow).join('')}</div>` : ''}
      <div class="subhead">How each value gets into the runs <span class="help">a value can be used several ways (e.g. a CMake flag and a flag of the program). Values used at compile time make a build for each of their values; the rest share one build. A value used no way is a placeholder: <code>{NAME}</code> wherever you write it (job script, files, build parameters)</span><button class="small" data-sadd="uses" ${valueNames.length ? '' : 'disabled title="add a value first"'}>+ Use</button></div>
      ${(f.uses || []).map(useRow).join('')}
      ${valueNames.length ? `<div class="meta" style="margin:4px 0">${usesSummary}</div>` : ''}

      <div class="meta" id="sf-count" style="margin:8px 0 4px">${pointCount(f)}</div>
      <div id="sf-points">${pointsHtml()}</div>`],
    ['repeats', 'Repeats', 'Repeats of each point', `How many times each point runs (for the noise of the measurements), and whether the first of them only warm up. <code>{repeat}</code> is the repeat of a run: 1, 2, …`,
      `<div class="fields">${sfld('repeats', 'repeats', f.repeats, {mono: true, ph: '1', hint: 'runs of each point; <code>summary.csv</code> combines them (Post-process)'})}${sfld('warm-up repeats', 'warmup', f.warmup, {mono: true, ph: '0', hint: 'the first repeats of each point only warm up (e.g. tune, writing what the others use): they run first, the other repeats of the point start once they completed (Slurm: an array per repeat), and they are left out of <code>summary.csv</code>'})}</div>
      ${(sh => sfld('shared directory', '', '', {html: `<div class="row"><code>{shared_dir}</code> <span class="meta">shared by</span>
        <select data-s="shared.scope" style="width:auto">${[['point', 'the repeats of a point'], ['target', 'the points of a machine'], ['study', "all the study's runs on a machine"]].map(([v, l]) => `<option value="${v}" ${sh.scope === v ? 'selected' : ''}>${l}</option>`).join('')}</select>
        <label class="meta"><input type="checkbox" data-s="shared.per_build" ${sh.per_build !== false ? 'checked' : ''}> a new one for each build</label>
        ${isNew ? '' : `<button class="small${runShared.busy ? ' busy' : ''}" data-shlist title="List the study's shared directories on its machines (ssh), with their sizes: to delete old ones">On the machines…</button>`}</div>
        <div id="sf-shared" class="notform">${sharedHtml()}</div>`,
        hint: 'a directory on the machine for what runs pass on to each other, e.g. a tune cache: <code>export KTUNE_CACHE_FILE={shared_dir}/ktune_cache.dat</code> in the job script. The job makes it; shipyard never empties it and does not copy it back. With repeats: warm-up repeats write it first, the others read it. A new one for each build: a rebuild never reads what an old build wrote'}))(f.shared || {})}
      <div class="meta" id="sf-rcount" style="margin:8px 0 4px">${pointCount(f)}</div>${(f.profile || {}).tool && (f.profile.runs || 'first') === 'first' ? `<p class="meta">Profiling (Job script) profiles repeat 1 only${+f.warmup > 0 ? ': a warm-up repeat' : ''}.</p>` : ''}`],
    ['build', 'Build', 'Build', `The builds the runs need, on each machine: ${runBuildsIntro(f)}. Build them now to see that they compile (and what they install) before you submit: building goes on while you edit the other tabs. A study submitted later uses these builds (a build is named by its compile-time values and its commit); one whose values you change is simply no longer used.`,
      `${buildTargetHtml(f)}<div id="sf-builds">${buildsHtml()}</div>`],
    ['files', 'Input', 'Input files for each run', `Files the program reads (an input deck, a parameter file, …), written into each run's directory before the job script runs. With <i>fill in placeholders</i>, <code>{NAME}</code> is replaced by the run's value; off: written exactly as it is. A file that is on the machine already: give its path in the job script.`,
      (f.files || []).map(fileRow).join('') || '<p class="meta">None.</p>',
      `<button class="small" data-sadd="files">+ File</button><button class="small" data-sexample="file" title="A file with a line for each value">+ Example</button>`],
    ['script', 'Job script', 'Job script', `The script of one run: shipyard fills in the placeholders, writes it into the run's own directory and runs it there, as one task of a Slurm job array.
      <ul><li><code>#SBATCH</code> lines: what the run needs, e.g. <code>--nodes</code>, <code>--ntasks-per-node</code>, <code>--time</code>, <code>--partition</code>. The machine's options (Configuration → Runs) come first and yours win. Shipyard sets <code>--array</code>, <code>--job-name</code> and <code>--output</code> itself.</li>
      <li>Before it runs, the build's environment is loaded (its modules, paths) and the run settings of the machine and code.</li>
      <li><code>{launcher}</code> is the launch command configured for the machine (e.g. <code>srun --cpu-bind=cores</code>; empty without Slurm; its value on each machine: beside, under Placeholders), <code>{prefix}</code> where the build is installed.</li>
      <li>What it prints goes to <code>stdout</code> and <code>stderr</code> of the run; its exit code says whether the run worked (0).</li>
      <li><code># shipyard: for NAME</code> … <code># shipyard: end</code>: lines shipyard writes several times into the script, one copy each; no loop variable of its own: in each copy the placeholders are that copy's. a copy per value the run has, so the script stays the same however the runs are made. NAME is
        a value (What varies): <i>in one run</i> a copy per value, <code>{NAME}</code> that value; otherwise written once, with the run's; or
        a code: written into the runs that have a build of it and left out of the others; in a run group a copy per build of the code (e.g. <code>kronos:a</code> and <code>kronos:b</code>), <code>{code}</code>, <code>{variant}</code>, <code>{kronos.env}</code>, <code>{kronos.prefix}</code>, <code>{kronos.build}</code>, <code>{kronos.src}</code>, <code>{kronos.variant}</code> that build's (each copy starts with a comment <code># kronos:a</code>); in the runs of a build alone written once, <code>{kronos.env}</code>, <code>{kronos.prefix}</code> its <code>{env}</code>, <code>{prefix}</code>. So one job script serves every run of a study of several codes, each code's lines in its block. Instead of a block: each build by name, <code>{kronos:a.env}</code>, <code>{kronos:a.prefix}</code> …. A study of one code needs no block (<code>{env}</code>, <code>{prefix}</code>).</li></ul>`,
      `${jobsOf(f).length ? `<div class="row jhead">${jobCaret(f, 0)}<b class="jtitle" data-jtoggle="0">Job script 1</b>${jobPickHtml(f, 0)}</div>` : ''}<div class="jbody" data-jbody="0" ${jobIsOpen(f, 0) ? '' : 'hidden'}>${scriptCodesHtml(f)}<textarea data-s="script" data-unit="${esc(curUnit(f).key)}" data-lang="sh" class="mono" rows="${Math.max(10, Math.min(30, (f.script || '').split('\n').length + 2))}" spellcheck="false">${esc(f.script || '')}</textarea>
      <div class="fields" style="margin-top:8px">${sfld('tasks per run', 'tasks', f.tasks || '', {mono: true, ph: tasksHint(f), hint: `<div class="fielderr" data-ferr="tasks"></div>the number of tasks (MPI ranks) of a run: <code>{ntasks}</code> in the launch command (<code>mpirun -n {ntasks}</code>) and the script, and <code>--ntasks</code> for Slurm unless the script sets it. A number, or with the values: <code>{gpus}</code> (one per GPU), <code>{nodes} * 4</code>, <code>min({n}, prod({grid}))</code>. Empty: from the <code>#SBATCH</code> lines (<code>--ntasks</code>, <code>--ntasks-per-node</code>, <code>--gpus</code> with <code>--gpus-per-task</code>)`})}</div>
      <div id="sf-progs">${progsHtml()}</div>
      ${profileHtml(f)}</div>
      ${jobCardsHtml(f)}
      <div id="sf-profwarn">${profWarnHtml()}</div>`,
      `${jobAddHtml(f)}<button class="small" data-sexample="script" title="Replace it with an example that fits the study: its codes and how their builds share runs, the values (in one run or not), the scaling; only the PROGRAM line is yours to fill in">Example</button>`],
    ['preview', 'Preview and test', 'Preview and test', 'One run as it will be: its job script as shipyard submits it on each machine, with where each part comes from (the #SBATCH options of the machine, its environment, the code, the job script and the study; the run environment; every placeholder), and its files with the values filled in. <b>Test with Slurm</b> asks the machine whether Slurm accepts it (<code>sbatch --test-only</code>: nothing runs).',
      `<div id="sf-preview">${previewHtml()}</div>`],
    ['outputs', 'Output', 'Output files of each run', `The files each run writes that you want: copied back after each run, to keep and to take values from (in the study's <b>Post-process</b> tab, once runs have finished: text patterns, CSV columns, JSON keys, tried live on their output). They do not exist yet: give each a path, <b>relative to the run's own directory</b>, the directory its job script runs in, one per run (<span data-rundir>${runDirHtml()}</span>).
      <ul><li><b>path:</b> <code>timings.json</code>, <code>out/timings.json</code>; wildcards: <code>bench_out/*.csv</code> (<code>*</code> and <code>?</code> within a directory), <code>**/*.csv</code> (in any directory), <code>*</code> (every file the run writes); a directory (<code>bench_out</code>): all of it; the run's values: <code>out_{N}.json</code>; <code>{point_dir}/out.json</code>: each point's own directory (a run of several points, values in one run or a run group: a directory of each in the run's; else the run's own), the same path however the runs are made, written by the job script as <code>&gt; {point_dir}/out.json</code> inside its <code># shipyard: for</code> block (or <code>cd {point_dir}</code> there). Shipyard's own files (<code>job.sh</code>, <code>shipyard.*</code>) and hidden ones are not taken. Below each: what it matches in the last finished run; a file of 100 MB or more is marked (it is copied back after every run)</li>
      <li>not an absolute path: if the program writes elsewhere (<code>$SCRATCH</code>), copy the file into the run's directory at the end of the job script (<code>cp "$SCRATCH/out.json" .</code>)</li>
      <li>each is copied back after the run, into the study's <code>runs/MACHINE/POINT/rN/</code>; with <b>in results/</b> also into the results folder (<code>files/MACHINE/POINT/rN/</code>, its path a column of <code>results.csv</code>)</li>
      <li><code>stdout</code> and <code>stderr</code> are always copied back: a value you think of later can be read from them</li></ul>`,
      `${(() => { const ks = f.keep_std || {}, kb = k => `<label class="meta" title="also in the results folder"><input type="checkbox" data-skeep="${k}" ${ks[k] !== false ? 'checked' : ''}> in results/</label>`;
        return `<div class="srow outfile head meta"><span>name</span><span>path in the run's directory</span><span>what is in it</span><span title="also in the results folder: results/files/MACHINE/POINT/rN/">in results/</span><span></span></div>
      <div class="srow outfile builtin"><code>stdout</code><span class="meta">what the run prints</span>${kb('stdout')}</div>
      <div class="srow outfile builtin"><code>stderr</code><span class="meta">its errors</span>${kb('stderr')}</div>`; })()}
      ${[...new Set(jobProfiles(f).map(pr => (PROFILERS[pr.tool] || [])[3]).filter(Boolean))].map(x => `<div class="srow outfile builtin"><code>${x}</code><span class="meta">the profiler's reports (Job script → Profiling)</span></div>`).join('')}
      ${(f.outputs || []).length && !isNew ? `<div class="meta" id="sf-omhead" style="margin:6px 0">${outMatchHead()}</div>${app.runFormTab === 'outputs' ? (setTimeout(loadOutMatches, 0), '') : ''}` : ''}
      ${(f.outputs || []).map(outRow).join('')}
      ${(f.read_files || []).length ? `<p class="meta" style="margin:6px 0">Also copied back, as values of Post-process read them (as saved): ${f.read_files.map(x => `<code>${esc(x.path)}</code> (${x.by.map(esc).join(', ')})`).join(', ')}. No output file captures them: they are not in <code>results/</code>, and Post-process lists them only as the file each of those values reads; an output whose path captures them (e.g. <code>bench_out/*.csv</code>) does both.</p>` : ''}
      <div class="fields">
        ${sfld('results folder', 'results', f.results, {mono: true, ph: 'results', hint: "in the study's directory: <code>results.csv</code> (a row per run: its values, build, time and the values Post-process takes) and <code>files/</code> (the files in results/)"})}
      </div>`,
      `<button class="small" data-sadd="outputs">+ Output file</button>`],
    ['summary', 'Summary', 'Summary', isNew ? 'The study as it will be created, and what is still missing.' : 'The study as it will be saved, and what you changed since it was last saved.',
      `<div id="sf-summary">${summaryHtml(f)}</div>`]];
  if (!sections.some(x => x[0] === app.runFormTab)) app.runFormTab = 'where';
  for (const k in TAB_NUM) delete TAB_NUM[k];
  sections.forEach(([k], i) => { TAB_NUM[k] = i + 1; });
  const at = sections.findIndex(x => x[0] === app.runFormTab), changed = formChangedTabs();
  const nav = (i, label) => i >= 0 && i < sections.length ? `<button data-sftab="${sections[i][0]}">${label}</button>` : '';
  return `<div class="editor" id="study-form" style="${isNew ? '' : 'margin-top:8px'}">
    <div class="row"><h3>${ico('study')}${isNew ? 'New study' : 'Settings'}</h3>${!isNew && runToml ? studyTomlSeg('form') : ''}${app.runFormDirty ? '<span class="meta">changed</span>' : ''}
      <span style="margin-left:auto" class="row">${!isNew ? `<button data-sdelete title="Remove the study, its results and collected outputs">Delete</button>` : ''}
        ${app.runFormDirty ? '<button data-srevert>Revert</button>' : ''}${save}${close}</span></div>
    ${restoreBanner()}
    ${app.runFormErr ? `<div class="banner err" style="margin-top:8px">${errHtml(app.runFormErr)}</div>` : ''}
    <div class="tabs stabs">${sections.map(([k, short, title], i) => `<a class="${k === app.runFormTab ? 'on' : ''}" data-sftab="${k}" title="${esc(title)}"><span class="num">${i + 1}</span>${short}<span class="dot" ${changed.has(k) ? '' : 'hidden'} title="changed since it was saved">•</span></a>`).join('')}</div>
    <div class="sgrid"><div class="smain">
    ${sections.map(([k, , title, help, body, extra], i) => `<div data-sfpanel="${k}" ${k === app.runFormTab ? '' : 'hidden'}>${step(i + 1, title, help, `<div id="sf-flow-${k}">${phFlowHtml(k, f)}</div>` + body, extra)}
      <div class="row" style="margin-top:14px">${nav(i - 1, '← ' + (sections[i - 1] || [])[1])}<span style="margin-left:auto"></span>${nav(i + 1, (sections[i + 1] || [])[1] + ' →')}${k === 'summary' ? save : ''}</div></div>`).join('')}
    </div><aside class="sph" id="sf-ph">${placeholdersHtml()}</aside></div></div>`;
}
// The placeholders a study's form has, and the tab that defines each (from): the panel beside the form and the
// "defines / can use" of each tab come from this (with the values of the previewed run, once there is one).
const TAB_NUM = {};  // (tab: its number, as shown)
const TAB_NAME = {where: 'What runs where', varies: 'What varies', repeats: 'Repeats', patch: 'Patch', build: 'Build', script: 'Job script', files: 'Input', preview: 'Preview and test', outputs: 'Output', summary: 'Summary', config: 'the configuration'};
function phCatalog(f) {
  const sc = (f && f.scaling) || {}, over = (sc.over || 'nodes').trim() || 'nodes', out = [];
  const add = (group, from, names) => names.forEach(n => { if (n && !out.some(x => x.name === n)) out.push({name: n, group, from}); });
  if (sc.kind) add('scaling', 'varies', [over, over + '_grid', 'size', 'local_size']);
  add('point', 'varies', ((f && f.axes) || []).map(a => a.name.trim()));
  add('computed', 'varies', ((f && f.computed) || []).map(c => c.name.trim()));
  add('launch', 'varies', ['args']);
  add('launch', 'config', ['launcher']);
  add('launch', 'script', ['nodes', 'ntasks', 'profile']);
  add('run', 'repeats', ['repeat']);
  add('run', 'varies', ['point']);
  add('run', 'where', ['study', 'study_dir', 'target', 'run_dir', 'point_dir', 'shared_dir', 'instance']);
  const u = curUnit(f);
  if (f && f.one_script && formUnits(f).length > 1) {  // (one job script for all: each code's lines in its block, by name)
    add('launch', 'where', formCodes(f).map(c => c + '.env'));
    add('build', 'where', [...formCodes(f).flatMap(c => [c + '.prefix', c + '.build', c + '.src', c + '.variant']), 'code', 'variant']);
  } else if (u.group !== undefined) {  // (a run group, the job script shown: each code's environment and paths by name)
    const byName = unitCodes(u).flatMap(c => (bs => bs.length > 1 ? bs : [])(u.builds.filter(x => x.split(':')[0] === c)));  // (a code with several builds here: each by name)
    add('launch', 'where', [...unitCodes(u).map(c => c + '.env'), ...byName.map(b => b + '.env')]);
    add('build', 'where', [...unitCodes(u).flatMap(c => [c + '.prefix', c + '.build', c + '.src', c + '.variant']), ...byName.flatMap(b => [b + '.prefix', b + '.build', b + '.src', b + '.variant']), 'code', 'variant']);
  } else add('build', 'where', ['prefix', 'src', 'build', 'code', 'variant']);
  add('machine', 'where', ['machine', 'env', 'root']);
  const p = app.runPrev;
  for (const x of (p && p.placeholders) || []) add(x.group, x.group === 'point' ? 'varies' : x.group === 'vars' || x.group === 'runvars' || x.name.startsWith('sbatch:') ? 'config' : 'where', [x.name]);  // (vars, …)
  const vals = Object.fromEntries(((p && p.placeholders) || []).map(x => [x.name, x]));
  const exprOf = Object.fromEntries(((f && f.computed) || []).map(c => [c.name.trim(), '= ' + String(c.expr || '').trim()]));  // (as typed: before the preview)
  const prof = f && f.profile && f.profile.tool ? profCommand(f.profile) : '';  // (of a run profiled: as the form has it)
  return out.map(x => ({...x, value: x.name === 'profile' ? prof : (vals[x.name] || {}).value, where: x.group === 'computed' ? exprOf[x.name] : (vals[x.name] || {}).where}));
}
const phHelp = n => PH_HELP[n] || (m => m ? {env: `the environment of ${m[1]}: its build's env.sh and run settings (a line of its own, before its launch; best in a subshell of its own)`,
  prefix: `where ${m[1]}'s build is installed`, build: `${m[1]}'s build directory`, src: `${m[1]}'s source`,
  variant: `${m[1]}'s variant`}[m[2]] : null)(/^([\w-]+(?::[\w-]+)?)\.(env|prefix|build|src|variant)$/.exec(n)) || 'click: write it where the cursor is';
const phChip = n => `<code class="phchip" data-ph="${esc(n)}" title="${esc(phHelp(n))}">{${esc(n)}}</code>`;
const phFrom = k => k === 'config' ? '<span class="phfrom" title="from the configuration of the machine and code (Configuration → Runs)">⚙</span>'
  : `<a class="phfrom" data-sftab="${k}" title="defined in ${esc(TAB_NAME[k] || k)}">${TAB_NUM[k] || '?'}</a>`;
function phFlowHtml(key, f) {
  const cat = phCatalog(f), chips = xs => xs.map(x => phChip(x.name)).join(' ');
  const of = from => cat.filter(x => x.from === from);
  const values = cat.filter(x => x.group === 'scaling' || x.group === 'point');
  const row = (label, html) => `<b>${label}</b><span>${html}</span>`;
  const flows = {
    where: [row('defines', chips(of('where')) + ' <span class="meta">(of the run and its build)</span>'), row('can use', '<span class="meta">no placeholders: it decides what the others have</span>')],
    varies: [row('defines', chips(of('varies')) + (values.length ? '' : ' <span class="meta">and a placeholder for each value you add</span>')),
             row('can use', '<span class="meta">in the text of a use: <code>{}</code>, its value; a flag or a line of a file also any value of the run; a compile-time use only its own value (a script: the values it sets, chosen in its first field)</span>')],
    script: [row('defines', chips(of('script')) + ' <span class="meta">({nodes} and {ntasks} from its #SBATCH lines and tasks per run, in those lines too, unless a value has the name; {profile} from Profiling)</span>'), row('can use', '<span class="meta">every placeholder on the right</span>')],
    files: [row('defines', '<span class="meta">no placeholders: files in the run\'s directory</span>'), row('can use', '<span class="meta">every placeholder on the right (with <i>fill in placeholders</i>)</span>')],
    preview: [row('shows', '<span class="meta">every placeholder with the value of the run chosen</span>')],
    outputs: [row('defines', '<span class="meta">no placeholders: the files Post-process reads, and the results folder keeps</span>'), row('can use', `<span class="meta">in a path: the run's values</span> ${chips(values) || '<span class="meta">(the values of What varies)</span>'} <span class="meta">and wildcards <code>*</code> <code>?</code> <code>**/</code>; relative to the run's directory</span>`)],
    results: [row('defines', '<span class="meta">no placeholders: the columns of the results table</span>'), row('can use', '<span class="meta">no placeholders: the files are stdout, stderr and the output files</span>')],
    summary: []};
  const r = flows[key] || [];
  return r.length ? `<div class="phflow">${r.join('')}</div>` : '';
}
const normProf = pr => { const t = v => v === undefined || v === null ? '' : String(v); pr = pr || {};
  return pr.tool ? {tool: t(pr.tool), command: t(pr.command).trim(), setup: t(pr.setup).trim(), runs: t(pr.runs) || 'first'} : {tool: ''}; };
// what the form is: the same text for the same study (as loaded, as read back from the page)
function normForm(f) {
  const t = v => v === undefined || v === null ? '' : String(v);
  const sc = f.scaling || {};
  const fc = formCodes(f), vo = f.variants_of || {};
  return {name: t(f.name), title: t(f.title), description: t(f.description), code: t(f.code), variants: [...(f.variants || [])].sort(),
    codes: fc, run_groups: JSON.stringify(tgGroups(f).filter(g => g.length > 1).map(g => [...g].sort())), variants_of: fc.length > 1 ? Object.fromEntries(fc.map(c => [c, [...(vo[c] || ['default'])].sort()])) : {}, targets: [...(f.targets || [])].sort(), commit: t(f.commit),
    launcher: t(f.launcher), array_limit: t(f.array_limit), hooks: t(f.hooks),
    build_target: fc.length > 1 ? JSON.stringify(Object.fromEntries(fc.map(c => [c, t((f.build_targets || {})[c]).split(/[,\s]+/).filter(Boolean).join(' ')]))) : t(f.build_target).split(/[,\s]+/).filter(Boolean).join(' '), tasks: t(f.tasks).trim(),
    scaling: sc.kind ? {kind: t(sc.kind), over: t(sc.over || 'nodes'), counts: t(sc.counts), size: t(sc.size)} : {kind: ''},
    axes: (f.axes || []).filter(a => t(a.name).trim() || t(a.values).trim()).map(a => ({name: t(a.name).trim(), values: t(a.values), zip: zipOf(a), about: t(a.about).trim()})),
    computed: (f.computed || []).filter(c => t(c.name).trim() || t(c.expr).trim()).map(c => ({name: t(c.name).trim(), expr: t(c.expr).trim(), about: t(c.about).trim()})), repeats: t(f.repeats || '1'), warmup: t(f.warmup || ''),
    uses: (f.uses || []).filter(u => t(u.value)).map(u => { const repo = u.as === 'script' && u.src === 'repo'; return {value: t(u.value), ...(u.as === 'script' && useNames(u).length > 1 ? {values: useNames(u)} : {}), as: t(u.as) || 'flag',
      text: u.as === 'script' && !repo ? t(u.text).replace(/\s+$/, '') : t(u.text).trim(), file: ['file', 'template'].includes(u.as) || repo ? t(u.file).trim() : '',
      lang: u.as === 'script' ? t(u.lang) || (repo && /\.py$/.test(t(u.file)) ? 'python' : 'shell') : '', src: repo ? 'repo' : '', ...(u.as === 'patch' ? {text: '', patches: (u.patches || []).map(t)} : {}), code: t(u.code)}; }),
    script: f.scripts && formUnits(f).length > 1 ? JSON.stringify(Object.fromEntries(formUnits(f).map(u => [u.key, t(f.scripts[u.key]).replace(/\s+$/, '')]))) : t(f.script).replace(/\s+$/, ''),
    files: (f.files || []).filter(x => t(x.name).trim() || t(x.text)).map(x => ({name: t(x.name).trim(), text: t(x.text).replace(/\s+$/, ''), fill: x.fill !== false, code: t(x.code)})),
    extract: (f.extract || []).filter(e => t(e.name).trim() || t(e.regex) || t(e.column) || t(e.key) || e.how === 'file').map(e => ({name: t(e.name).trim(), file: t(e.file).trim() || 'stdout', how: t(e.how) || 'regex',
      regex: (t(e.how) || 'regex') === 'regex' ? t(e.regex) : '', column: e.how === 'csv' ? t(e.column).trim() : '', key: e.how === 'json' ? t(e.key).trim() : '',
      type: e.how === 'file' ? 'float' : t(e.type) || 'float', match: e.how === 'file' ? 'last' : matchOf(t(e.match), t(e.nth)), unit: t(e.unit).trim(), code: t(e.code)})),
    outputs: (f.outputs || []).filter(o => t(o.path).trim() || t(o.name).trim()).map(o => ({name: t(o.name).trim() || t(o.path).trim(), path: t(o.path).trim(), about: t(o.about).trim(), keep: o.keep !== false})), results: t(f.results),
    keep_std: {stdout: (f.keep_std || {}).stdout !== false, stderr: (f.keep_std || {}).stderr !== false},
    patches: (f.patches || []).map(p => ({file: t(p.file), diff: t(p.diff), code: t(p.code)})),
    profile: normProf(f.profile),
    jobs: jobsOf(f).map(j => ({machines: [...(j.machines || [])].sort(), script: t(j.script).replace(/\s+$/, ''), tasks: t(j.tasks).trim(), profile: normProf(j.profile)})),
    shared: {scope: t((f.shared || {}).scope) || 'point', per_build: (f.shared || {}).per_build !== false}, one_script: !!f.one_script && formUnits(f).length > 1};
}
const FORM_TAB = {name: 'where', title: 'where', description: 'where', tasks: 'script', one_script: 'script', shared: 'repeats', code: 'where', codes: 'where', run_groups: 'where', variants_of: 'where', variants: 'where', targets: 'where', commit: 'where', launcher: 'where', array_limit: 'where', hooks: 'where', jobs: 'script', build_target: 'build',
  scaling: 'varies', axes: 'varies', computed: 'varies', uses: 'varies', repeats: 'repeats', warmup: 'repeats', patches: 'patch', script: 'script', profile: 'script', files: 'files', outputs: 'outputs', keep_std: 'outputs', extract: 'outputs', results: 'outputs'};
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
export function formChanges(cur) {  // [[key, before, after]] of what differs from the study as saved
  if (!app.runFormOrig || app.runNew) return [];
  const a = normForm(app.runFormOrig), b = normForm(cur || readStudyForm());
  return Object.keys(FORM_TAB).filter(k => !same(a[k], b[k])).map(k => [k, a[k], b[k]]);
}
// Whether the study's settings have changes not saved (asked before leaving them): what is typed now against the study
// as saved (a click, a tab, a control of the view, a field opened and left as it was: none); the TOML as typed against
// the file; a version restored or a new study: until saved
function formDirty() {
  if (!app.runFormDirty) return false;
  if (app.runNew || app.runRestore || !app.runFormOrig) return true;
  if (runToml && runToml.on) return runToml.text !== runToml.orig;
  return formChanges($('#study-form') ? undefined : app.runForm).length > 0;
}
function formChangedTabs() { return new Set(formChanges(app.runForm).map(([k]) => FORM_TAB[k])); }
function updateFormTabs() {  // (the marks of the changed tabs, and the summary, as the form is edited)
  if (!$('#study-form')) return;
  const ch = new Set(formChanges().map(([k]) => FORM_TAB[k]));
  document.querySelectorAll('#study-form [data-sftab] .dot').forEach(d => { d.hidden = !ch.has(d.parentNode.dataset.sftab); });
  const f = readStudyForm();
  if (app.runFormTab === 'summary') { const e = $('#sf-summary'); if (e) e.innerHTML = summaryHtml(f); }
  const ph = $('#sf-ph'); if (ph) ph.innerHTML = placeholdersHtml(f);
  for (const k of ['varies']) { const e = $('#sf-flow-' + k); if (e) e.innerHTML = phFlowHtml(k, f); }
}
// a line diff (the longest common subsequence: the texts are short)
function lineDiff(a, b) {
  const x = a ? a.split('\n') : [], y = b ? b.split('\n') : [], n = x.length, m = y.length;
  if (n * m > 250000) return [['-', `(${n} lines)`], ['+', `(${m} lines)`]];
  const L = Array.from({length: n + 1}, () => new Int32Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = x[i] === y[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const out = [];
  let i = 0, j = 0;
  while (i < n || j < m) {
    if (i < n && j < m && x[i] === y[j]) { out.push([' ', x[i]]); i++; j++; }
    else if (j < m && (i >= n || L[i][j + 1] >= L[i + 1][j])) out.push(['+', y[j++]]);
    else out.push(['-', x[i++]]);
  }
  return out;
}
function diffHtml(a, b) {  // the changed lines with two lines around them
  const d = lineDiff(a, b), keep = d.map((r, i) => d.slice(Math.max(0, i - 2), i + 3).some(q => q[0] !== ' '));
  let out = '', gap = false;
  d.forEach((r, i) => {
    if (!keep[i]) { if (!gap) out += '<span class="dl">…</span>\n'; gap = true; return; }
    gap = false; out += `<span class="${r[0] === '+' ? 'da' : r[0] === '-' ? 'dr' : 'dl'}">${r[0]} ${esc(r[1])}</span>\n`;
  });
  const plus = d.filter(r => r[0] === '+').length, minus = d.filter(r => r[0] === '-').length;
  return `<details><summary class="meta">+${plus} −${minus} line${plus + minus !== 1 ? 's' : ''}</summary><pre class="log sdiff">${out}</pre></details>`;
}
const LABELS = {name: 'name', description: 'description', code: 'code', codes: 'codes', run_groups: 'run groups', variants_of: 'variants of each code', variants: 'variants', targets: 'machines', commit: 'commit', launcher: 'launcher', array_limit: 'array limit', hooks: 'hooks', jobs: 'job scripts of some machines', build_target: 'targets built',
  scaling: 'scaling', axes: 'other values', uses: 'used as', repeats: 'repeats', warmup: 'warm-up repeats', patches: 'patches', script: 'job script', profile: 'profiling', files: 'input files', outputs: 'output files', extract: 'values taken', results: 'results file'};
const scalingText = sc => !sc.kind ? 'none' : `${sc.kind} scaling over ${sc.over || 'nodes'}: ${splitVals(sc.counts).join(', ') || '(no counts)'}; ${sc.kind === 'strong' ? 'problem size' : 'size per one'} ${splitVals(sc.size).join(', ') || '(none)'}`;
const profText = x => !x || !x.tool ? 'none' : `${x.command || x.tool} (${x.runs === 'all' ? 'every run' : 'repeat 1'})${x.setup ? '; setup: ' + x.setup.replace(/\n/g, '; ') : ''}`;
const exText = e => `${e.name}: ${{regex: 'pattern ' + e.regex, csv: 'column ' + e.column + (e.where ? ' where ' + e.where : ''), json: 'key ' + e.key, file: 'the whole file'}[e.how || 'regex']} in ${e.file || 'stdout'}${(e.files ?? 'all') !== 'all' ? ` (${/^\d+$/.test(String(e.files)) ? 'file number ' + e.files + ' from 0' : e.files + ' file'})` : ''}${(e.match ?? 'last') !== 'last' && e.how !== 'file' ? ` (${/^\d+$/.test(String(e.match)) ? 'number ' + e.match + ' from 0' : e.match})` : ''}`;
// Which one of a value found several times: last, first, the n-th (from 0; match = n in study.toml), or all.
// The form has a select (data-r=match: last, first, nth, all) and the n beside it (data-r=nth), shown for n-th.
const MATCHES = [['last', 'last'], ['first', 'first'], ['nth', 'n-th'], ['all', 'all (a list)']];
function matchHtml(m, nth, title) {
  const s = String(m ?? 'last'), num = /^\d+$/.test(s), v = num ? 'nth' : s || 'last', n = num ? s : String(nth ?? '') || '0';
  return `<span class="matchsel"><select data-r="match" title="${esc(title)}">${MATCHES.map(([x, l]) => `<option value="${x}" ${x === v ? 'selected' : ''}>${l}</option>`).join('')}</select>`
    + `<input type="number" data-r="nth" min="0" step="1" value="${esc(n)}" title="n: 0 is the first one, 1 the second, …" ${v === 'nth' ? '' : 'hidden'}></span>`;
}
document.addEventListener('change', ev => {  // (the n-th file: its number field)
  if (ev.target.matches && ev.target.matches('.matchsel select[data-r="files"]')) {
    const n = ev.target.parentNode.querySelector('[data-r="filesnth"]');
    if (n) { n.hidden = ev.target.value !== 'nth'; if (!n.hidden) n.focus(); }
  }
}, true);
const matchOf = (sel, nth) => sel === 'nth' ? String(Math.max(0, parseInt(nth, 10) || 0)) : /^\d+$/.test(String(sel ?? '')) ? String(sel) : (sel || 'last');
document.addEventListener('change', ev => { if (ev.target.matches && ev.target.matches('select.zipsel')) ev.target.classList.toggle('on', !!ev.target.value); });
document.addEventListener('change', ev => {  // (n-th: its number field)
  if (ev.target.matches && ev.target.matches('.matchsel select[data-r="match"]')) {
    const n = ev.target.parentNode.querySelector('[data-r="nth"]');
    if (n) { n.hidden = ev.target.value !== 'nth'; if (!n.hidden) n.focus(); }
  }
}, true);
const axisText = a => `${a.name} = ${splitVals(a.values).join(', ')}${zipOf(a) ? ` (paired ${zipOf(a)})` : ''}`;
function changeHtml([k, a, b]) {
  const qq = v => v === '' ? '<span class="meta">(empty)</span>' : `<code>${esc(v)}</code>`;
  const byName = (xs, ys, show, txt) => {
    const A = new Map(xs.map(x => [x.name, x])), B = new Map(ys.map(x => [x.name, x])), L = [];
    for (const [n, x] of B) if (!A.has(n)) L.push(`<div><span class="da">added</span> ${show(x)}</div>`);
    for (const [n, x] of A) if (!B.has(n)) L.push(`<div><span class="dr">removed</span> ${show(x)}</div>`);
    for (const [n, x] of B) if (A.has(n) && !same(A.get(n), x)) L.push(`<div><span class="dc">changed</span> ${txt ? `<code>${esc(n)}</code>${A.get(n).fill !== x.fill ? ` (fill in: ${x.fill ? 'on' : 'off'})` : ''}${A.get(n).text !== x.text ? diffHtml(A.get(n).text, x.text) : ''}` : `${show(A.get(n))} → ${show(x)}`}</div>`);
    return L.join('');
  };
  let body;
  const per = x => { try { return x.startsWith('{"') ? JSON.parse(x) : null; } catch (e) { return null; } };  // (a job script per code)
  if (k === 'script' && (per(a) || per(b))) {
    const A = per(a) || {}, B = per(b) || {}, all = [...new Set([...Object.keys(A), ...Object.keys(B)])];
    body = all.filter(c => A[c] !== B[c]).map(c => `<div class="meta">${esc(c)}</div>${diffHtml(A[c] ?? (per(a) ? '' : a), B[c] ?? (per(b) ? '' : b))}`).join('');
  }
  else if (k === 'script' || k === 'hooks') body = diffHtml(a, b);
  else if (k === 'build_target' && (per(a) || per(b))) {
    const A = per(a) || {}, B = per(b) || {};
    body = [...new Set([...Object.keys(A), ...Object.keys(B)])].filter(c => (A[c] || '') !== (B[c] || '')).map(c => `<code>${esc(c)}</code>: ${qq(A[c] || '')} → ${qq(B[c] || '')}`).join('; ');
  }
  else if (k === 'codes') body = [...b.filter(x => !a.includes(x)).map(x => `<span class="da">+ ${esc(x)}</span>`), ...a.filter(x => !b.includes(x)).map(x => `<span class="dr">− ${esc(x)}</span>`)].join(' ');
  else if (k === 'run_groups') body = (x => x.length ? x.map(g => `[${g.map(esc).join(' + ')}]`).join(', ') : 'each build alone')(JSON.parse(b || '[]'));
  else if (k === 'variants_of') body = Object.keys({...a, ...b}).filter(c => !same(a[c], b[c])).map(c => `<code>${esc(c)}</code>: ${esc((b[c] || []).join(', ') || '—')}`).join('; ');
  else if (k === 'variants' || k === 'targets') body = [...b.filter(x => !a.includes(x)).map(x => `<span class="da">+ ${esc(x)}</span>`), ...a.filter(x => !b.includes(x)).map(x => `<span class="dr">− ${esc(x)}</span>`)].join(' ');
  else if (k === 'scaling') body = `${esc(scalingText(a))} → <b>${esc(scalingText(b))}</b>`;
  else if (k === 'profile') body = `${esc(profText(a))} → <b>${esc(profText(b))}</b>`;
  else if (k === 'axes') body = byName(a, b, x => `<code>${esc(axisText(x))}</code>`);
  else if (k === 'uses') {
    const A = a.map(u => JSON.stringify(u)), B = b.map(u => JSON.stringify(u));
    body = [...b.filter((u, i) => !A.includes(B[i])).map(u => `<div><span class="da">added</span> <code>${esc(useText(u))}</code></div>`),
            ...a.filter((u, i) => !B.includes(A[i])).map(u => `<div><span class="dr">removed</span> <code>${esc(useText(u))}</code></div>`)].join('')
      || '<span class="meta">the same, in another order</span>';
  }
  else if (k === 'files') body = byName(a, b, x => `<code>${esc(x.name)}</code>`, true);
  else if (k === 'outputs') body = byName(a, b, x => `<code>${esc(x.name === x.path ? x.path : x.name + ': ' + x.path)}</code>`);
  else if (k === 'extract') body = byName(a, b, x => `<code>${esc(exText(x))}</code>`);
  else body = `${qq(a)} → ${qq(b)}`;
  return `<tr><th><a data-sftab="${FORM_TAB[k]}" title="Go to it">${LABELS[k]}</a></th><td>${body}</td></tr>`;
}
// the summary tab: the study as it is in the form (what runs, how many, with what), its problems, and what changed
// the values a use selects that it does not use (its text has no {}, {NAME}, {NAME[i]}; a script written here: no $NAME)
function useRefs(u) {
  const names = useNames(u).filter(Boolean), t = String(u.text || ''), k = n => n.replace(/\W/g, '');
  if (['env', 'template'].includes(u.as)) return names;  // (the whole value, always)
  if (u.as === 'patch')  // (in the lines the edits chosen add)
    return names.filter(n => ((app.runForm && app.runForm.patches) || []).filter(p => (u.patches || []).includes(p.file)).some(p => ptAdded(p.diff).some(l => new RegExp(`\\{${k(n)}(\\[\\d+\\])?\\}`).test(l))));
  if (u.as === 'script' && u.src !== 'repo')  // (its environment: $NAME, ${NAME}, os.environ["NAME"], getenv("NAME"); the first also $VALUE)
    return names.filter((n, j) => new RegExp(`(\\$\\{?${k(n)}\\b|["']${k(n)}["'])`).test(t) || (j === 0 && /(\$\{?VALUE\b|["']VALUE["'])/.test(t)));
  if (!t.trim()) return names.slice(0, 1);  // (the default text: the value)
  return names.filter((n, j) => new RegExp(`\\{${k(n)}(\\[\\d+\\])?\\}`).test(t) || (j === 0 && t.includes('{}')));
}
function useWarnHtml(u) {
  if (u.as === 'patch' && u.value) {
    if (!(u.patches || []).length) return '<div class="usewarn">⚠ Choose the edit(s) it is filled into (tab <a data-sftab="patch">Patch</a>).</div>';
    if (!useRefs(u).length) return `<div class="usewarn">⚠ <code>${esc(u.value)}</code> is chosen, but the edits chosen do not have <code>{${esc(u.value)}}</code> (or <code>{${esc(u.value)}[0]}</code> …) in a line they add: write it there (tab <a data-sftab="patch">Patch</a>).</div>`;
    return '';
  }
  const miss = useNames(u).filter(Boolean).filter(n => !useRefs(u).includes(n));
  if (!miss.length) return '';
  const where = u.as === 'script' ? (u.src === 'repo' ? 'its arguments' : 'the script') : 'its text';
  const how = u.as === 'script' && u.src !== 'repo' ? miss.map(n => '$' + n).join(', ') : miss.map(n => `{${n}}` + (useNames(u)[0] === n ? ' or {}' : '')).join(', ');
  return `<div class="usewarn">⚠ ${miss.map(n => `<code>${esc(n)}</code>`).join(', ')} ${miss.length > 1 ? 'are' : 'is'} chosen, but ${where} ${where === 'its arguments' ? 'do' : 'does'} not use ${miss.length > 1 ? 'them' : 'it'} (<code>${esc(how)}</code>)${u.as === 'script' && u.src === 'repo' ? `: fine only if the script reads ${miss.map(n => '<code>$' + esc(n) + '</code>').join(', ')} from its environment` : ''}.</div>`;
}
function usePatchLinesHtml(u) {  // (the lines of the edits chosen that have the value)
  const re = new RegExp(`\\{${String(u.value || '').replace(/\W/g, '')}(\\[\\d+\\])?\\}`);
  const ls = ((app.runForm && app.runForm.patches) || []).filter(p => (u.patches || []).includes(p.file)).flatMap(p => ptAdded(p.diff).filter(l => u.value && re.test(l)).map(l => [p.file, l.trim()]));
  return ls.length ? `<pre class="log" style="max-height:9em;margin:4px 0">${ls.slice(0, 12).map(([fl, l]) => `<span class="meta">${esc(fl)}:</span> ${ptMark(esc(l), [u.value])}`).join('\n')}${ls.length > 12 ? `\n… ${ls.length - 12} more` : ''}</pre>` : '';
}
// where each input file is named (the job script, a use's text, another input file, profiling): [{name, places}]
function inputFilePlaces(f) {
  return (f.files || []).filter(x => (x.name || '').trim()).map(x => {
    const n = x.name.trim(), q = n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const re = new RegExp(`(^|[\\s'"=:,(<>|])(\\./)?${q}($|[\\s'"),;:<>|])`), places = [];
    const lines = (tab, label, text) => String(text || '').split('\n').forEach((l, i) => { if (re.test(l)) places.push({tab, label: `${label}, line ${i + 1}`, line: l.trim()}); });
    lines('script', 'job script', f.script);
    for (const u of f.uses || []) if (u.as !== 'file' && re.test(String(u.text || ''))) places.push({tab: 'varies', label: (USE_KIND[u.as] || USE_KIND.flag)[2], line: useText(u)});
    for (const y of f.files || []) if (y !== x) lines('files', `input file ${y.name}`, y.text);
    lines('script', 'profiling command', (f.profile || {}).command);
    lines('script', 'profiling setup', (f.profile || {}).setup);
    return {name: n, places};
  });
}
// where each of the study's own values is used: [{name, what, places: [{tab, label, line}]}]
function valuePlaces(f) {
  const sc = f.scaling || {}, over = (sc.over || 'nodes').trim() || 'nodes', k = n => n.replace(/\W/g, '');
  const names = [...(sc.kind ? [[over, 'scaling'], [over + '_grid', 'scaling'], ['size', 'scaling'], ['local_size', 'scaling']] : []),
    ...(f.axes || []).map(a => [a.name.trim(), (a.about || '').trim() || 'yours']).filter(([n]) => n)];
  return names.map(([n, what]) => {  // (a place with warn: chosen, but not used there)
    const re = new RegExp(`\\{${k(n)}(\\[\\d+\\])?\\}`), places = [];
    const lines = (tab, label, text) => String(text || '').split('\n').forEach((l, i) => { if (re.test(l)) places.push({tab, label: `${label}, line ${i + 1}`, line: l.trim()}); });
    for (const u of f.uses || []) {
      if (useRefs(u).includes(n)) places.push({tab: 'varies', label: (USE_KIND[u.as] || USE_KIND.flag)[2], line: useText(u)});
      else if (useNames(u).includes(n)) places.push({tab: 'varies', label: `chosen in a ${(USE_KIND[u.as] || USE_KIND.flag)[2]}, but not in its ${u.as === 'script' && u.src === 'repo' ? 'arguments' : 'text'}`, line: useText(u), warn: true});
    }
    for (const p of f.patches || []) for (const l of ptAdded(p.diff)) if (re.test(l)) places.push({tab: 'patch', label: `patch of ${p.file} (compile time)`, line: l.trim()});
    lines('script', 'job script', f.script);
    for (const x of f.files || []) if (x.fill !== false) lines('files', `input file ${x.name || '(no name)'}`, x.text);
    for (const o of f.outputs || []) if (re.test(o.path || '')) places.push({tab: 'outputs', label: `output file ${o.name || o.path}`, line: o.path});
    lines('script', 'profiling command', (f.profile || {}).command);
    lines('script', 'profiling setup', (f.profile || {}).setup);
    if (new RegExp(`["']${k(n)}["']`).test(String(f.hooks || ''))) places.push({tab: 'where', label: 'hooks', line: ''});
    return {name: n, what, places, used: places.some(x => !x.warn)};
  });
}
function valuePlacesHtml(f) {
  const vs = valuePlaces(f), sc = f.scaling || {}, over = (sc.over || 'nodes').trim() || 'nodes';
  const partner = {[over]: over + '_grid', [over + '_grid']: over, size: 'local_size', local_size: 'size'};
  const via = v => sc.kind && partner[v.name] && (vs.find(w => w.name === partner[v.name]) || {}).used ? partner[v.name] : '';
  if (!vs.length) return '<p class="meta">No values yet (What varies).</p>';
  return `<table class="kv vplaces">${vs.map(v => `<tr><th><code>{${esc(v.name)}}</code><div class="meta">${v.what === 'scaling' ? 'the scaling' : v.what === 'yours' ? 'your value' : esc(v.what)}</div></th><td>${(v.used ? '' : via(v) ? `<div class="meta">not itself: {${esc(via(v))}} is used (the same, another way)</div>` : '<div class="warnt">not used anywhere</div>') + v.places.map(x => `<div${x.warn ? ' class="warnt"' : ''}><a data-sftab="${x.tab}" title="Go to it">${esc(x.label)}</a>${x.line ? `: <code>${esc(x.line.length > 140 ? x.line.slice(0, 140) + '…' : x.line)}</code>` : ''}</div>`).join('')}</td></tr>`).join('')}</table>`;
}
// the study's own placeholders (its values, the scaling's) that nothing uses: runs that differ only in name
function unusedValues(f) {
  const sc = f.scaling || {}, over = (sc.over || 'nodes').trim() || 'nodes';
  const texts = [f.script, ...(f.files || []).filter(x => x.fill !== false).map(x => x.text), ...(f.uses || []).flatMap(u => [u.text, u.file]),
    ...(f.outputs || []).map(o => o.path), (f.profile || {}).command, (f.profile || {}).setup,
    ...(f.patches || []).flatMap(p => ptAdded(p.diff))].map(t => String(t || '')).join('\n');
  const used = n => (f.uses || []).some(u => useRefs(u).includes(n))
    || new RegExp(`\\{${n.replace(/\W/g, '')}(\\[\\d+\\])?\\}`).test(texts)
    || new RegExp(`["']${n.replace(/\W/g, '')}["']`).test(String(f.hooks || ''));  // (hooks: p["NAME"])
  const out = [];  // [name, what, its partner (the same thing another way)]
  if (sc.kind) out.push([over, `how many ${over} (the scaling)`, over + '_grid'], [over + '_grid', `how the ${over} are split per direction (the scaling)`, over],
    ['size', 'the whole problem (the scaling)', 'local_size'], ['local_size', `the problem per one of the ${over} (the scaling)`, 'size']);
  for (const a of f.axes || []) if (a.name.trim()) out.push([a.name.trim(), 'a value of yours', null]);
  // (a scaling value whose partner is used: the same thing another way, it changes with it; not unused)
  return out.filter(([n, , partner]) => !used(n) && !(partner && used(partner))).map(([n, what]) => ({names: [n], what}));
}
// values like 1x2x3x4 of which only some parts are used ({NAME[1]}) and never the whole: [{name, parts, used}]
function partlyUsedValues(f) {
  const sc = f.scaling || {}, over = (sc.over || 'nodes').trim() || 'nodes';
  const names = [...(sc.kind ? [over, over + '_grid', 'size', 'local_size'] : []), ...(f.axes || []).map(a => a.name.trim()).filter(Boolean)];
  const texts = [f.script, ...(f.files || []).filter(x => x.fill !== false).map(x => x.text), ...(f.uses || []).flatMap(u => [u.text, u.file]),
    ...(f.outputs || []).map(o => o.path), (f.profile || {}).command, (f.profile || {}).setup,
    ...(f.patches || []).flatMap(p => ptAdded(p.diff))].map(t => String(t || '')).join('\n');
  const nparts = n => {  // (the most parts its values have: as typed, else the preview's runs)
    const ax = (f.axes || []).find(a => a.name.trim() === n);
    const vals = ax ? axisValues(ax) : ((app.runPrev && app.runPrev.runs) || []).map(r => r.values && r.values[n]).filter(v => v !== undefined && v !== null).map(valText);
    return Math.max(0, ...vals.map(v => String(v).trim().split('x').length));
  };
  const wholeUse = n => (f.uses || []).some(u => {
    if (!useNames(u).includes(n)) return false;
    const textual = ['flag', 'file', 'cmake', 'make'].includes(u.as) || (u.as === 'script' && u.src === 'repo');
    if (!textual) return true;  // (env, template, branch, a script written here: the whole value)
    const t = String(u.text || '').trim();
    return !t || (useNames(u)[0] === n && t.includes('{}'));
  });
  const out = [];
  for (const n of names) {
    const k = n.replace(/\W/g, '');
    if (new RegExp(`\\{${k}\\}`).test(texts) || wholeUse(n)) continue;
    const used = [...new Set([...texts.matchAll(new RegExp(`\\{${k}\\[(\\d+)\\]\\}`, 'g'))].map(m => +m[1]))].sort((a, b) => a - b);
    const parts = nparts(n);
    if (used.length && parts > 1 && used.length < parts) out.push({name: n, parts, used});
  }
  return out;
}
function summaryHtml(f = readStudyForm()) {
  if (!f) return '';
  const n = normForm(f), p = app.runPrev, codes = runMeta.codes || {}, c = codes[n.code] || {};
  const row = (label, tab, v) => `<tr><th><a data-sftab="${tab}" title="Go to it">${label}</a></th><td>${v}</td></tr>`;
  const none = '<span class="meta">none</span>', list = xs => xs.length ? xs.map(x => `<code>${esc(x)}</code>`).join(' ') : none;
  const missing = [];
  if (!n.name && !n.title.trim()) missing.push(['where', 'a name']);  // (a new study: its title, the name shown; its id is given when it is created)
  if (!n.code) missing.push(['where', 'a code']);
  if (!n.targets.length) missing.push(['where', 'a machine to run on']);
  if (n.scaling.kind && !splitVals(n.scaling.counts).length) missing.push(['varies', `how many ${n.scaling.over} (the scaling)`]);
  if (n.scaling.kind && !splitVals(n.scaling.size).length) missing.push(['varies', 'the problem size (the scaling)']);
  for (const k of ['counts', 'size']) if (n.scaling.kind && scalingBad(n.scaling[k], k).length) missing.push(['varies', `${k === 'counts' ? 'how many ' + n.scaling.over : 'the problem size'} (the scaling) that reads, not ${scalingBad(n.scaling[k], k).join(', ')}`]);
  if (!n.script.trim()) missing.push(['script', 'a job script']);
  if (n.uses.some(u => u.as === 'flag') && !n.script.includes('{args}')) missing.push(['script', '{args} in the job script (where the flags go)']);
  for (const x of ((p && p.source_files) || []).filter(x => !x.ok)) missing.push(['varies', `${x.file} in the code's repository (at ${x.sha.slice(0, 10)})`]);
  if (n.profile.tool && !n.script.includes('{profile}')) missing.push(['script', '{profile} in the job script (where the profiler goes)']);
  if (n.profile.tool === 'custom' && !(n.profile.command || '').trim()) missing.push(['script', 'the profiler\'s command']);
  jobsOf(n).forEach((j, i) => {
    const w = `job script ${i + 2}`;
    if (!(j.machines || []).length) missing.push(['script', `the machines of ${w}`]);
    if (!(j.script || '').trim()) missing.push(['script', w]);
    if (j.profile.tool && !(j.script || '').includes('{profile}')) missing.push(['script', `{profile} in ${w} (where the profiler goes)`]);
    if (j.profile.tool === 'custom' && !(j.profile.command || '').trim()) missing.push(['script', `the profiler's command of ${w}`]);
  });
  for (const [k, P] of Object.entries(app.runProf)) if (P.out && P.out.results && P.out.results.some(r => !r.ok)) missing.push(['script', `${P.out.tool} on ${P.out.results.filter(r => !r.ok).map(r => r.target).join(', ')}`]);
  const probs = p ? [...(p.error ? [p.error] : []), ...(p.problems || [])] : [];
  const status = missing.length ? `<div class="banner err">Still missing: ${missing.map(([t, w]) => `<a data-sftab="${t}">${esc(w)}</a>`).join(', ')}</div>`
    : probs.length ? `<div class="banner err">${itemsHtml(probs, probHtml, 6)}</div>`
    : p && p.script ? `<div class="banner info">✓ It gives runs: see <a data-sftab="preview">Preview and test</a>${app.runTest ? ` · Slurm test: ${esc(app.runTest.ok ? 'accepted' : app.runTest.ok === false ? 'refused' : app.runTest.text)}` : ' (and test one with Slurm there)'}.</div>`
    : `<p class="meta${runPrevBusy ? ' pulse' : ''}">${runPrevBusy ? 'working out…' : ''}</p>`;
  const warns = !missing.length && p && (p.warnings || []).length ? `<div class="banner warn" style="margin-top:6px">${itemsHtml(p.warnings, errHtml)}</div>` : '';
  const res = p && p.res ? `${p.res.nodes} node${p.res.nodes !== 1 ? 's' : ''}, ${p.res.ntasks} task${p.res.ntasks !== 1 ? 's' : ''}${p.res.time ? ', at most ' + esc(p.res.time) : ''}${p.node_hours != null ? ` (≤ ${fmtH(p.node_hours)} node-hours)` : ''} <span class="meta">for ${esc(p.pick.slug)} on ${esc(p.pick.target)}</span>` : '<span class="meta">see the preview</span>';
  const sb = n.script.split('\n').filter(l => /^#SBATCH\s/.test(l)).map(l => l.replace(/^#SBATCH\s+/, ''));
  const study = `<table class="kv">
    ${row('name', 'where', n.title.trim() ? esc(n.title.trim()) + (n.name ? ` <span class="meta">(id <code>${esc(n.name)}</code>)</span>` : '') : n.name ? `<code>${esc(n.name)}</code>` : none)}
    ${n.description ? row('description', 'where', mdBlock(n.description)) : ''}
    ${app.runNew ? row('in', 'where', `<code>${esc(((runMeta.locations || []).find(l => l.pattern === app.runLoc) || {}).dir || '')}/</code><i>the next number</i>, given when it is created`) : ''}
    ${row('program', 'where', n.code ? `<code>${esc(n.code)}</code>, variant${n.variants.length !== 1 ? 's' : ''} ${list(n.variants)} · ${n.commit === 'follow' ? 'follows the code' : 'commit pinned when first submitted'}` : none)}
    ${row('machines', 'where', list(n.targets))}
    ${row('scaling', 'varies', esc(scalingText(n.scaling)))}
    ${row('other values', 'varies', n.axes.length ? n.axes.map(a => `<code>${esc(axisText(a))}</code>`).join('<br>') : none)}
    ${row('used as', 'varies', n.uses.length ? n.uses.map(u => `<code>${esc(useText(u))}</code>${USE_KIND[u.as] && USE_KIND[u.as][1] === 'build' ? ' <span class="pill build">a build per value</span>' : ''}`).join('<br>') : '<span class="meta">only as placeholders</span>')}
    ${row('runs', 'varies', pointCount(f) + (p && p.runs ? (b => b ? ` · ${b} build${b > 1 ? 's' : ''} for its compile-time values` : '')(new Set(p.runs.filter(r => r.instance && r.instance.includes('+')).map(r => r.target + ' ' + r.instance)).size) : ''))}
    ${row('builds', 'build', (o => !o || o.error || !o.builds ? '<span class="meta">see <a data-sftab="build">Build</a></span>' : (bs => `${bs.filter(b => b.state === 'up to date').length} of ${bs.length} built` + [['running', 'building'], ['queued', 'queued'], ['stale', 'stale'], ['failed', 'failed']].map(([s, l]) => (k => k ? `, ${k} ${l}` : '')(bs.filter(b => b.state === s).length)).join('') + (app.runBuilds.sent !== JSON.stringify(f) ? ' <span class="meta">(before your last changes)</span>' : ''))(o.builds))(app.runBuilds.out))}
    ${row(jobsOf(n).length ? `job script 1` : 'job script', 'script', `${jobsOf(n).length ? `for ${jobMachines(n, 0).map(m => `<code>${esc(m)}</code>`).join(', ') || '<span class="meta">no machine</span>'}: ` : ''}${sb.length ? sb.map(x => `<code>${esc(x)}</code>`).join(' ') : '<span class="meta">no #SBATCH lines</span>'}<div>${res}</div>`)}
    ${n.profile.tool ? row(jobsOf(n).length ? 'profiling 1' : 'profiling', 'script', `<code>${esc(profText(n.profile))}</code>${profOf(0).out && profOf(0).out.results ? ' · ' + profOf(0).out.results.map(r => `${r.ok ? '✓' : '✗'} ${esc(r.target)}`).join(', ') : ' <span class="meta">(not checked on the machines yet)</span>'}`) : ''}
    ${jobsOf(n).map((j, i) => row(`job script ${i + 2}`, 'script', `for ${(j.machines || []).map(m => `<code>${esc(m)}</code>`).join(', ') || '<span class="meta">no machine</span>'}: ${(j.script || '').split('\n').filter(l => /^#SBATCH\s/.test(l)).map(l => `<code>${esc(l.replace(/^#SBATCH\s+/, ''))}</code>`).join(' ') || '<span class="meta">no #SBATCH lines</span>'}${j.tasks ? ` · tasks <code>${esc(j.tasks)}</code>` : ''}${j.profile.tool ? ` · profiled: <code>${esc(profText(j.profile))}</code>` : ''}`)).join('')}
    ${row('input files', 'files', n.files.length ? n.files.map(x => `<code>${esc(x.name)}</code>${x.fill ? '' : ' <span class="meta">(as it is)</span>'}`).join(' ') : none)}
    ${row('output files', 'outputs', `<code>stdout</code> <code>stderr</code> ${n.outputs.map(o => `<code>${esc(o.name === o.path ? o.path : o.name + ': ' + o.path)}</code>`).join(' ')} <span class="meta">(copied back)</span>`)}
    ${row('patch', 'patch', (n.patches || []).length ? `${n.patches.length} file${n.patches.length > 1 ? 's' : ''} of the code edited: ${n.patches.map(p => `<code>${esc(p.file)}</code>`).join(', ')}` : '<span class="meta">none: the code as it is</span>')}
    ${row('results', 'outputs', `in <code>${esc(n.results || 'results')}/</code>: <code>results.csv</code>${(kept => kept.length ? ` and <code>files/</code>: ${kept.map(x => `<code>${esc(x)}</code>`).join(', ')}` : '')([...['stdout', 'stderr'].filter(k => n.keep_std[k]), ...n.outputs.filter(o => o.keep).map(o => o.name)])}<br><span class="meta">${n.extract.length ? `values taken: ${n.extract.map(e => esc(e.name)).join(', ')}` : 'no values taken yet'} (the study's Post-process tab)</span>`)}
    ${n.launcher || n.array_limit || n.hooks ? row('advanced', 'where', [n.launcher && `launcher ${esc(n.launcher)}`, n.array_limit && `at most ${esc(n.array_limit)} at a time`, n.hooks && 'hooks'].filter(Boolean).join(' · ')) : ''}
  </table>`;
  const ch = formChanges(f);
  const changes = app.runNew ? '<p class="meta">A new study: nothing is saved yet. <b>Create</b> writes it (its study.toml, job script and files); nothing is submitted.</p>'
    : ch.length ? `<table class="kv">${ch.map(changeHtml).join('')}</table>${app.runFormInfo.has_runs ? '<p class="meta">It has runs already: those stay as they ran; the changes apply to what is submitted from now on.</p>' : ''}`
    : '<p class="meta">None: the form is as it was saved.</p>';
  const unused = unusedValues(f);
  const warn = unused.length ? `<div class="banner warn">Not used anywhere: ${unused.map(x => `<a data-sftab="varies" title="${esc(x.what)}">${x.names.map(m => `{${esc(m)}}`).join(' or ')}</a>`).join(', ')}.
Each value should change something in the runs, else they differ only in their names. Use it in <a data-sftab="varies">What varies</a> (how it gets into the runs), or write it in the <a data-sftab="script">job script</a>, an <a data-sftab="files">input file</a> or a build parameter.</div>` : '';
  const notInUse = (f.uses || []).map(u => [u, useNames(u).filter(Boolean).filter(n => !useRefs(u).includes(n))]).filter(([, m]) => m.length);
  const warn3 = notInUse.length ? `<div class="banner warn">Chosen in a use, but not used by it: ${notInUse.map(([u, m]) => `${m.map(n => `<code>${esc(n)}</code>`).join(', ')} in <a data-sftab="varies"><code>${esc(useText(u))}</code></a>`).join('; ')}.
Write it in the use's text (<code>{NAME}</code>, <code>{NAME[0]}</code> …, <code>{}</code> for the first), or leave it out of the use.</div>` : '';
  const lonely = inputFilePlaces(f).filter(x => !x.places.length);
  const warn4 = lonely.length ? `<div class="banner warn">Input file${lonely.length > 1 ? 's' : ''} never named: ${lonely.map(x => `<a data-sftab="files"><code>${esc(x.name)}</code></a>`).join(', ')}.
${lonely.length > 1 ? 'They are' : 'It is'} written into each run's directory, but the <a data-sftab="script">job script</a> does not name ${lonely.length > 1 ? 'them' : 'it'}: give ${lonely.length > 1 ? 'them' : 'it'} to the program (<code>{launcher} {prefix}/bin/app ${esc(lonely[0].name)}</code>). Fine if the program opens ${lonely.length > 1 ? 'them by their fixed names' : 'it by its fixed name'}; else remove ${lonely.length > 1 ? 'them' : 'it'}.</div>` : '';
  const ms = (p && p.machines) || [], wide = (f.targets || []).length > 1 || ms.length > 1 ? onScriptWide(f) : [];
  const warn5 = wide.length ? `<div class="banner warn">The job script sets ${wide.map(o => `<code>${esc(o)}</code>`).join(', ')} for every machine (${ms.map(m => `<code>${esc(m.target)}</code>`).join(', ') || 'all of them'}), over their own settings.
If it differs between them, take it out of the <a data-sftab="script">job script</a> and set it per machine: Configuration → Runs (the machine's or its environment's), or a machine var (<code>#SBATCH --account={account}</code>).</div>` : '';
  const forced = ms.filter(m => m.launcher !== m.own);
  const warn6 = forced.length ? `<div class="banner warn">The study runs ${forced.map(m => `<code>${esc(m.target)}</code>`).join(', ')} with ${forced[0].launcher === 'slurm' ? 'Slurm' : 'no scheduler'} (<a data-sftab="where">Where → Advanced → scheduler</a>), but ${forced.length > 1 ? 'they are' : 'it is'} configured for ${forced.map(m => m.own === 'slurm' ? 'Slurm' : 'no scheduler').filter((x, i, a) => a.indexOf(x) === i).join(' / ')}.
${forced.some(m => m.launcher === 'slurm') ? 'Without Slurm there, the runs cannot be submitted. ' : ''}Leave the scheduler “as configured for each machine” to run each machine its own way.</div>` : '';
  const partly = partlyUsedValues(f);
  const warn2 = partly.length ? `<div class="banner warn">Only partly used: ${partly.map(x => `<a data-sftab="varies"><code>{${esc(x.name)}}</code></a> has ${x.parts} parts, only ${x.used.map(i => `<code>{${esc(x.name)}[${i}]}</code>`).join(', ')} ${x.used.length > 1 ? 'are' : 'is'} used (not ${[...Array(x.parts).keys()].filter(i => !x.used.includes(i)).map(i => `[${i}]`).join(', ')})`).join('; ')}.
Runs whose values differ only in the other parts would be the same. Use the other parts too (parts count from 0), or the whole value.</div>` : '';
  return `${status}${warns}${warn3}${warn}${warn2}${warn4}${warn5}${warn6}<div class="subhead">The study</div>${study}<div class="subhead">Where each value is used</div>${valuePlacesHtml(f)}${inputFilePlaces(f).length ? `<div class="subhead">Where each input file is named</div><table class="kv vplaces">${inputFilePlaces(f).map(x => `<tr><th><code>${esc(x.name)}</code></th><td>${x.places.length ? x.places.map(y => `<div><a data-sftab="${y.tab}" title="Go to it">${esc(y.label)}</a>${y.line ? `: <code>${esc(y.line.length > 140 ? y.line.slice(0, 140) + '…' : y.line)}</code>` : ''}</div>`).join('') : '<span class="warnt">never named</span>'}</td></tr>`).join('')}</table>` : ''}<div class="subhead">Changes${ch.length ? ` (${ch.length})` : ''}</div>${changes}`;
}
// a branch or tag added to the values of a value (a use "branch of the code")
function addRefValue(name, r) {
  app.runForm = readStudyForm(); app.runFormDirty = true;
  const ax = (app.runForm.axes || []).find(a => a.name.trim() === name);
  if (!ax) app.runForm.axes = [...(app.runForm.axes || []), {name, values: r, zip: ''}];
  else if (!axisValues(ax).map(x => x.trim()).includes(r)) ax.values = ax.values.trim() ? ax.values.replace(/[,\s]*$/, '') + ', ' + r : r;
  renderRunInnerKeep();
  setTimeout(() => { const i = $('#sf-ref-' + name.replace(/\W/g, '_')); if (i) i.focus(); }, 0);
  return schedulePreview(100);
}
// --- only some targets of the code built (build_target): its build target command, {build_target} the targets
// "List of targets to build": a field (a combo of the targets found) per code of the study
function buildTargetHtml(f) {
  const fc = formCodes(f), multi = fc.length > 1;
  const field = (code, i) => {
    const val = multi ? (f.build_targets || {})[code] || '' : f.build_target || '';
    const c = (runMeta.codes || {})[code] || {}, tf = c.targets_found || {}, seen = new Set(), opts = [];
    for (const [list, label] of [[c.build_targets, 'its configuration'], [tf.listed, 'build directory'], [tf.make, 'Makefile'], [tf.cmake, 'CMake files']])
      for (const x of list || []) if (!seen.has(x)) { seen.add(x); opts.push([x, label]); }
    const warn = val.trim() && !c.build_target ? `<div class="banner warn" style="margin-top:6px">${esc(code)} has no <i>build target</i> command (Configuration → ${esc(code)} → build target, with <code>{build_target}</code>, e.g. <code>make -j {jobs} {build_target}</code>): its builds would fail. Add it there, or build everything (empty).</div>` : '';
    const label = multi ? `List of targets to build<div class="meta mono">${esc(code)}</div>` : 'List of targets to build';
    return sfld(label, 'build_target', val, {
      html: comboHtml(`sf-build-target-${i}`, val, opts, (c.targets || []).length ? `the code's: ${c.targets.join(' ')} (empty), or pick or type targets` : c.build_target ? 'everything (empty), or pick or type targets' : 'everything (the code has no build target command)', true,
                      {attrs: multi ? `data-btcode="${esc(code)}"` : 'data-s="build_target"', full: true}) + warn,
      hint: `${multi ? `the targets the runs of ${esc(code)} need` : 'the targets of the code the runs need'}, e.g. the one program they run: much faster than building everything. Empty: as the code builds (everything, or its own build only these targets). They replace the code's; such a build has no install step unless the code has an install target. ${opts.length ? `${opts.length} targets of ${esc(code)} to pick from (▾, or type to search; several separated by spaces).` : c.build_target ? `Configuration → ${esc(code)} → targets, or its <i>list targets</i> command, gives targets to pick from.` : ''}${i === fc.length - 1 ? ` A build of some targets is a build of its own (its install: the code's <i>install target</i>, else its install).` : ''}`});
  };
  return `<div class="fields">${fc.map(field).join('')}</div>`;
}
// --- the study's run settings on one machine ([on."M"], [on."M%E"]): over the configuration's and the job script's
const ON_SCRIPT_WIDE = ['--account', '-A', '--partition', '-p', '--qos', '-q', '--constraint', '-C', '--reservation', '--clusters', '-M'];
// the job script's #SBATCH options that every machine gets (an account, a partition …): fine with one machine
function onScriptWide(f) {
  const head = String(f.script || '').split('\n').filter(l => /^#SBATCH\s/.test(l)).join(' ');
  return ON_SCRIPT_WIDE.filter(o => new RegExp(`(^|\\s)${o.replace(/[-]/g, '\\-')}(=|\\s|$)`).test(head.replace(/#SBATCH/g, ' ')));
}
// --- profiling of the runs ([profile]): a tool in {profile}, checked on the machines -----------------------------
const PROFILERS = {
  nsys: ['NVIDIA Nsight Systems (nsys): a timeline of CUDA, MPI, NVTX and the OS', 'nsys profile --trace=cuda,nvtx,mpi,osrt --output=profile.%p --force-overwrite=true', 'module load nsight-systems', '*.nsys-rep'],
  ncu: ['NVIDIA Nsight Compute (ncu): each kernel in detail (much slower)', 'ncu --set full --export profile.%p --force-overwrite', 'module load nsight-compute', '*.ncu-rep'],
  rocprofv3: ['AMD ROCprofiler (rocprofv3): a trace of HIP, the kernels, copies and markers, with a summary (ROCm 6.2 and later)', 'rocprofv3 --runtime-trace --stats --output-format csv pftrace -d rocprof/%h.%p --', 'module load rocm', 'rocprof/'],
  'rocprof-sys': ['AMD ROCm Systems Profiler (rocprof-sys, was Omnitrace): a timeline of CPU and GPU, MPI, by sampling', 'rocprof-sys-sample -o rocprof-sys --', 'module load rocm', 'rocprof-sys/'],
  'rocprof-compute': ['AMD ROCm Compute Profiler (rocprof-compute, was Omniperf): each kernel in detail (runs the program several times)', 'rocprof-compute profile -n profile --', 'module load rocm', 'workloads/'],
  custom: ['another tool (perf, VTune, the older rocprof, …)', '', 'module load perf', '']};
// what opens a profiler's reports on your computer, and its tips (Profiling → How profiling works)
const PROF_OPEN = {nsys: 'Nsight Systems', ncu: 'Nsight Compute', rocprofv3: 'Perfetto (<code>ui.perfetto.dev</code>: the <code>.pftrace</code> files) or a spreadsheet (the <code>.csv</code> summaries)',
  'rocprof-sys': 'Perfetto (<code>ui.perfetto.dev</code>: the <code>.proto</code> files)', 'rocprof-compute': '<code>rocprof-compute analyze -p workloads/profile/…</code> (text, or its GUI with <code>--gui</code>)'};
const profCommand = pr => ((pr && pr.command) || '').trim() || (PROFILERS[(pr || {}).tool] || [])[1] || '';
function profIsHtml(pr) {
  const c = profCommand(pr);
  return c ? `<code>{profile}</code> in the job script is, in ${(pr.runs || 'first') === 'all' ? 'every run' : 'repeat 1 (empty in the other repeats)'}:<pre class="mono profis">${esc(c)}</pre>`
    : '<code>{profile}</code>: the command above, once there is one';
}
const profOf = k => app.runProf[k] || (app.runProf[k] = {busy: false, out: null});
const jobsOf = f => (f && f.jobs) || [];
const jobMachines = (f, k) => k ? (jobsOf(f)[k - 1] || {}).machines || [] : (f.targets || []).filter(t => !jobsOf(f).some(j => (j.machines || []).includes(t)));
const jobProfiles = f => [f.profile || {}, ...jobsOf(f).map(j => j.profile || {})];
function jobPickHtml(f, k) {  // (the machines of job script k: ticking one takes it from the job script that has it)
  const own = jobMachines(f, k), owner = t => { const i = jobsOf(f).findIndex(j => (j.machines || []).includes(t)); return i + 1; };
  return `<details class="jpick" data-job="${k}" ${app.jobPickOpen === k ? 'open' : ''}><summary>for ${own.length ? own.map(t => `<b>${esc(t)}</b>`).join(', ') : `<span class="meta">${k ? 'no machine yet: choose' : 'no machine: each has a job script of its own below'}</span>`}</summary><div class="jpick-list notform">${(f.targets || []).map(t => {
    const mine = own.includes(t), o = owner(t);
    return `<label><input type="checkbox" data-jm="${esc(t)}" data-job="${k}" ${mine ? 'checked' : ''} ${!k && mine ? 'disabled title="Tick it in another job script to give it one of its own"' : ''}> ${esc(t)}${!mine ? ` <span class="meta">(now job script ${o + 1})</span>` : ''}</label>`; }).join('')}</div></details>`;
}
const jobIsOpen = (f, k) => !jobsOf(f).length || !!app.jobOpen[k];
const jobCaret = (f, k) => `<a class="jcaret" data-jtoggle="${k}" title="Open or close job script ${k + 1}">${jobIsOpen(f, k) ? '▾' : '▸'}</a>`;
function jobToggle(k, open) {  // (without drawing the form anew: its fields stay as they are)
  const b = $(`#study-form [data-jbody="${k}"]`); if (!b) return;
  open = open ?? b.hidden; app.jobOpen[k] = open; b.hidden = !open;
  const c = $(`#study-form a.jcaret[data-jtoggle="${k}"]`); if (c) c.textContent = open ? '▾' : '▸';
}
function jobCardsHtml(f) {  // (the job scripts of some machines: [[job]], each its script, tasks and profiling)
  const cards = jobsOf(f).map((j, i) => { const k = i + 1;
    return `<div class="jcard" data-jcard="${k}"><div class="row jhead">${jobCaret(f, k)}<b class="jtitle" data-jtoggle="${k}">Job script ${k + 1}</b>${jobPickHtml(f, k)}<button class="small" data-jdel="${k}" style="margin-left:auto" title="Its machines take job script 1 again">✕ Remove</button></div>
      <div class="jbody" data-jbody="${k}" ${jobIsOpen(f, k) ? '' : 'hidden'}><textarea data-j="script" data-lang="sh" class="mono" rows="${Math.max(8, Math.min(30, (j.script || '').split('\n').length + 2))}" spellcheck="false">${esc(j.script || '')}</textarea>
      <div class="fields" style="margin-top:8px"><label>tasks per run</label><div><input type="text" data-j="tasks" class="mono" value="${esc(j.tasks || '')}" spellcheck="false" placeholder="${esc(tasksHint(f))}"><div class="hint">as in job script 1, for these machines</div></div></div>
      ${profileHtml(f, k)}</div></div>`; }).join('');
  return cards;
}
function jobAddHtml(f) {  // (another job script, for machines chosen: at the top of the tab, beside Example)
  return (f.targets || []).length > 1 ? `<button class="small" data-jadd title="Another job script, for machines you choose (e.g. one that needs other #SBATCH options, modules or a profiler): they then no longer use job script 1">+ Job script for other machines</button>` : '';
}
let runShared = {busy: false, out: null, study: null};  // (the study's shared directories on its machines: Repeats)
function sharedHtml() {
  const o = runShared.study === app.runSel ? runShared.out : null;
  if (!o) return '';
  if (o.error) return `<div class="banner err" style="margin:6px 0 0">${esc(o.error)}</div>`;
  const kb = k => fmtBytes(k * 1024);
  return o.machines.map(m => `<div style="margin-top:6px"><b>${esc(m.machine)}</b> <span class="meta mono">${esc(m.dir || '')}</span>
    ${m.error ? `<div class="bad">${esc(m.error)}</div>` : !m.dirs.length ? '<div class="meta">none yet</div>'
      : `<div class="mono" style="font-size:12.5px">${m.dirs.map(d => `<label style="display:block;padding-left:${(d.depth - 1) * 18}px"><input type="checkbox" data-shsel="${esc(m.machine)}" value="${esc(d.path)}"> ${esc(d.path.split('/').pop())} <span class="meta">${kb(d.kb)}</span></label>`).join('')}</div>
      <button class="small" data-shdel="${esc(m.machine)}" title="Delete the directories ticked on ${esc(m.machine)} (a directory with all in it)">Delete ticked</button>`}</div>`).join('');
}
async function sharedLoad(del) {
  runShared = {busy: true, out: runShared.study === app.runSel ? runShared.out : null, study: app.runSel};
  const b = $('[data-shlist]'); if (b) b.classList.add('busy');
  try { runShared.out = await api(`/api/study/${encodeURIComponent(app.runSel)}/shared`, del ? {delete: del} : {}); }
  catch (e) { runShared.out = {...(runShared.out || {machines: []}), error: e.message}; }
  runShared.busy = false;
  const b2 = $('[data-shlist]'); if (b2) b2.classList.remove('busy');
  const o = $('#sf-shared'); if (o) o.innerHTML = sharedHtml();
}
function profileHtml(f, k = 0) {  // (of job script k: 0 the first, k the k-th of [[job]]; its fields data-j in its card)
  const jb = k ? jobsOf(f)[k - 1] || {} : f, P = profOf(k);
  const pr = jb.profile || {}, tool = PROFILERS[pr.tool] ? pr.tool : '', T = PROFILERS[tool];
  const missing = tool && !(jb.script || '').includes('{profile}');
  const sel = `<select data-s="profile.tool"><option value="">none</option>${Object.entries(PROFILERS).map(([k, [l]]) => `<option value="${k}" ${k === tool ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
  const html = `<div class="subhead">Profiling${jobsOf(f).length ? ` of job script ${k + 1}` : ''} <span class="help">optional: runs with a profiler such as NVIDIA Nsight or AMD ROCprofiler, its reports copied back with the outputs</span></div>
    <div class="fields">${sfld('profiler', '', '', {html: sel})}
    ${tool ? `${sfld('command', 'profile.command', pr.command || '', {mono: true, ph: T[1] || 'perf record -o perf.data --', hint: `the tool and its options, put where <code>{profile}</code> is: between the launcher and the program (ending in <code>--</code> if the tool needs it)${T[1] ? '; choosing the profiler fills in its usual one' : ''}. A report per MPI rank, with any launcher: ${tool === 'custom' ? 'a name per process, as the tool has it' : ['rocprof-sys', 'rocprof-compute'].includes(tool) ? 'the tool names them per rank itself' : '<code>%p</code> (the process\'s id) in its name'}`})}
      ${sfld('', '', '', {html: `<div class="notform meta" id="sf-profis${k || ''}">${profIsHtml(pr)}</div>`})}
      ${sfld('setup', 'profile.setup', pr.setup || '', {area: true, mono: true, rows: 2, lang: 'sh', ph: T[2], hint: 'shell lines before a profiled run, to make the tool available (a module), after the run settings'})}
      ${sfld('which runs', '', '', {html: sselect('profile.runs', pr.runs || 'first', [['first', 'only repeat 1 (the other repeats give clean times: use 2 or more)'], ['all', 'every run']])})}
      ${sfld('on the machines', '', '', {html: `<div class="notform"><button data-sprof="${k}" class="${P.busy ? 'busy' : ''}" ${P.busy ? 'disabled' : ''}>Check on the machines</button><div id="sf-profcheck${k || ''}" class="profcheck">${profCheckHtml(k)}</div></div>`,
        hint: 'whether the tool is there: on a login node of each machine, in the environment a profiled run of the study has there before its launch (the build\'s env.sh, the run settings of machine, environment, codes and study, the setup above), in its uenv (<code>#SBATCH --uenv</code>) if it runs in one'})}` : ''}
    </div>
    ${missing ? `<div class="banner err" style="margin-top:6px">The job script has no <code>{profile}</code>: put it between the launcher and the program. <button class="small" data-sprofput="${k}">Put it in</button></div>` : ''}
    ${tool ? `<details style="margin-top:8px"><summary class="meta">How profiling works, and tips for ${esc(tool === 'custom' ? 'other tools' : tool)}</summary><div class="help"><ul>
      <li><code>{profile}</code> is the command in a profiled run and empty in the others. Put it between the launcher and the program: <code>{launcher} {profile} {prefix}/bin/app {args}</code>, so that every MPI rank runs under the profiler.</li>
      ${tool.startsWith('roc') ? '' : `<li>A report per MPI rank: <code>%p</code> in its name, the process's id, which works with any launcher (<code>srun</code>, <code>mpirun</code>, none). <code>%q{SLURM_PROCID}</code> (the rank) only with <code>srun</code>: <code>mpirun</code> does not set it (Open MPI's own: <code>%q{OMPI_COMM_WORLD_RANK}</code>).</li>`}
      <li>Profiling slows a run down: by default only repeat 1 is profiled, and the results table has a column <code>profiled</code> to leave those runs out of the timings.</li>
      ${T[3] ? `<li>The reports (<code>${T[3]}</code>) are copied back with the run's outputs, into the study's <code>runs/MACHINE/POINT/rN/</code>: open them with ${PROF_OPEN[tool] || 'the tool'} on your computer.</li>` : '<li>Its reports: add them as <a data-sftab="outputs">output files</a> to have them in the study\'s directory.</li>'}
      ${tool === 'nsys' ? '<li>Long runs: limit it, e.g. <code>--duration=60</code>, or <code>--capture-range=cudaProfilerApi</code> with cudaProfilerStart/Stop in the code; <code>--trace=cuda,nvtx</code> alone keeps reports small.</li>' : ''}
      ${tool === 'ncu' ? '<li>Nsight Compute replays each kernel many times: choose a few, e.g. <code>--kernel-name regex:solve --launch-skip 10 --launch-count 3</code>, and profile a small run (one rank).</li>' : ''}
      ${tool === 'rocprofv3' ? '<li>The command ends in <code>--</code> (the program follows). <code>-d rocprof/%h.%p</code>: a directory per host and process, so each MPI rank its own. Less: <code>--kernel-trace --stats</code> alone; more: <code>--sys-trace</code> (HSA too). Before ROCm 6.2: the older <code>rocprof</code> (another tool).</li>' : ''}
      ${tool === 'rocprof-sys' ? '<li>The command ends in <code>--</code>. With MPI the sampler (<code>rocprof-sys-sample</code>) is the one to use: instrumenting at run time (<code>rocprof-sys-instrument</code>) can conflict with how MPI starts the ranks. Its settings: <code>ROCPROFSYS_*</code> variables in <i>setup</i> (e.g. <code>export ROCPROFSYS_USE_PID=ON</code> for a file per process).</li>' : ''}
      ${tool === 'rocprof-compute' ? '<li>It runs the program once per group of counters (many times): profile a short run, and a few kernels (<code>-k NAME</code>). With MPI each rank its own directory under <code>workloads/profile/</code>.</li>' : ''}
      ${tool === 'custom' ? '<li>Examples: <code>perf record -o perf.data --</code>, <code>vtune -collect hotspots -r vtune --</code>, the older ROCm <code>rocprof --hip-trace -d rocprof</code>. A report per rank: a name per process, as the tool has it.</li>' : ''}
      <li>The tool has to be on the compute nodes: load it in <i>setup</i> (e.g. <code>${esc(T[2])}</code>; ${tool.startsWith('roc') ? 'it comes with ROCm: <code>module load rocm</code>, or the machine\'s own module' : 'on some machines it comes with <code>cudatoolkit</code> or the NVIDIA HPC SDK'}). <b>Check on the machines</b> looks for it on a login node, in the environment a profiled run has (in its uenv, if it runs in one).</li></ul></div></details>` : ''}`;
  return k ? html.replace(/ data-s="/g, ' data-j="') : html;
}
const profWarnHtml = () => app.runPrev && (app.runPrev.warnings || []).length ? `<div class="banner warn" style="margin-top:6px">${itemsHtml(app.runPrev.warnings, errHtml)}</div>` : '';
function profCheckHtml(k = 0) {
  const o = profOf(k).out;
  if (!o) return '';
  if (o.error) return `<div class="banner err" style="margin:6px 0 0">${esc(o.error)}</div>`;
  return `<div style="margin-top:6px">${o.results.map(r => `<div>${r.ok ? '<span class="good">✓</span>' : '<span class="bad">✗</span>'} <b>${esc(r.target)}</b>: ${r.ok ? `<code>${esc(r.path)}</code> <span class="meta">${esc(r.version)}</span>`
    : `<span class="bad">no ${esc(o.tool)} there</span> <span class="meta">— load it in setup (a module), or ask the machine's admins${r.text ? ': ' + esc(r.text) : ''}</span>`}${r.uenv ? ` <span class="meta" title="it looked inside the uenv the runs have (#SBATCH --uenv, --view)">(in <code>${esc(r.uenv)}</code>)</span>` : ''}</div>`).join('')}</div>`;
}
async function profCheck(k = 0) {  // (the profiler of job script k, on its machines)
  app.runForm = readStudyForm();
  const P = app.runProf[k] = {busy: true, out: null};
  const b = $(`[data-sprof="${k}"]`); if (b) { b.disabled = true; b.classList.add('busy'); }
  try { P.out = await api('/api/studies/profile-check', {name: app.runNew ? null : app.runSel, location: app.runLoc, form: app.runForm, job: k}); } catch (e) { P.out = {error: e.message}; }
  P.busy = false;
  const b2 = $(`[data-sprof="${k}"]`); if (b2) { b2.disabled = false; b2.classList.remove('busy'); }
  const o = $(`#sf-profcheck${k || ''}`); if (o) o.innerHTML = profCheckHtml(k);
}
function tryHtml() {
  const o = runTry.out;
  if (!o) return '';
  if (o.error) return `<div class="banner err" style="margin:6px 0 0">${esc(o.error)}</div>`;
  const vals = Object.entries(o.values || {});
  return `${vals.length ? `<table class="kv" style="margin-top:6px">${vals.map(([k, v]) => `<tr><th>${esc(k)}</th><td class="mono">${esc(JSON.stringify(v))}</td></tr>`).join('')}</table>` : ''}
    ${(o.problems || []).length ? `<div class="banner err" style="margin:6px 0 0">${itemsHtml(o.problems)}</div>` : vals.length ? '' : '<p class="meta">Nothing found.</p>'}
    ${runTry.src && o.files ? `<div class="meta">its files: ${o.files.map(x => `<code>${esc(x)}</code>`).join(' ')}</div>` : ''}`;
}
async function tryExtract() {
  app.runForm = readStudyForm();
  runTry.busy = true; runTry.out = null;
  const b = $('[data-stry]'); if (b) { b.disabled = true; b.classList.add('busy'); }
  const body = {name: app.runNew ? null : app.runSel, form: app.runForm, ...(runTry.src ? {run: +runTry.src} : {sample: {file: runTry.file || 'stdout', text: runTry.text}})};
  try { runTry.out = await api('/api/studies/extract', body); } catch (e) { runTry.out = {error: e.message}; }
  runTry.busy = false;
  if (b && document.body.contains(b)) { b.disabled = false; b.classList.remove('busy'); }
  const o = $('#sf-tryout'); if (o) o.innerHTML = tryHtml();
}
function pointsHtml() {
  const p = app.runPrev;
  if (!p || !p.runs || !p.runs.length) return '';
  const seen = new Set(), pts = p.runs.filter(r => !seen.has(r.slug) && seen.add(r.slug));
  const keys = [...new Set(pts.flatMap(r => Object.keys(r.values || {})))];
  const shown = pts.slice(0, 12);
  const insts = new Set(p.runs.filter(r => r.instance && r.instance.includes('+')).map(r => r.target + ' ' + r.instance));
  const builds = insts.size ? `<div class="meta">→ ${insts.size} build${insts.size > 1 ? 's' : ''} (one per combination of the values used at compile time, per machine and variant)</div>` : '';
  return `${builds}<table class="runs ptable"><tr>${keys.map(k => `<th class="mono">{${esc(k)}}</th>`).join('')}<th></th></tr>${shown.map(r =>
    `<tr>${keys.map(k => `<td class="mono">${esc(r.values[k] === undefined ? '' : valText(r.values[k]))}</td>`).join('')}<td>${r.problem ? `<span class="bad" title="${esc(r.problem)}">${esc(r.problem)}</span>` : ''}</td></tr>`).join('')}</table>
    ${pts.length > shown.length ? `<div class="meta">… and ${pts.length - shown.length} more points</div>` : ''}`;
}
// ({launcher} on each machine of the study: it is the machine's)
function phEach(name) {
  const ms = (app.runPrev && app.runPrev.machines) || [];
  if (name !== 'launcher' || ms.length < 2) return '';
  return ms.map(m => `<div class="phc part" title="{launcher} on ${esc(m.target)} (${m.launcher === 'slurm' ? 'Slurm' : 'no scheduler'})${m.launch_error ? ': ' + esc(m.launch_error) : ''}"><span class="meta mono">${m.code ? esc(m.code) + ' @ ' : ''}${esc(m.target)}</span><span class="mono">${m.launch === undefined ? '–' : esc(m.launch) || '<i class="meta">empty</i>'}</span></div>`).join('');
}
function placeholdersHtml(f = app.runForm) {
  const p = app.runPrev, cat = phCatalog(f), has = !!(p && p.placeholders && p.placeholders.length);
  const head = `<h4>Placeholders</h4><div class="help"><code>{NAME}</code> is replaced by the run's value in the job script and the files. Click one to write it where the cursor is; the number is the tab that defines it.
    <ul><li><code>{NAME[0]}</code>, <code>{NAME[1]}</code>, …: the parts of a value like <code>2x3x4</code>, counted from 0 (<code>{nodes_grid[0]}</code> is 2, <code>{nodes_grid[2]}</code> is 4); listed under each such value below. In a script on the source, the whole value is <code>$VALUE</code>: <code>IFS=x read PX PY PZ &lt;&lt;&lt; "$VALUE"</code></li><li><code>{nodes_grid[0] * node_ranks[0]}</code>, <code>{size[3] / nodes_grid[3]}</code>, <code>{max(nodes, 2)}</code>: arithmetic of values and their parts (<code>+ - * / // % **</code>, <code>( )</code>, prod, sum, min, max, round …), worked out for each run; grids part by part (<code>{nodes_grid * node_ranks}</code>: <code>1x1x2x2 * 1x2x2x2</code> = <code>1x2x4x4</code>). To name one: a computed value (What varies)</li><li><code>{sbatch:cpus_per_task}</code>: an sbatch option the configuration sets (of the machine, its environment or the code: under Machine), also in arithmetic: <code>{min(ntasks, sbatch:ntasks_per_node)}</code></li><li><code>{{NAME}}</code>: writes <code>{NAME}</code> itself</li><li><code>\${VAR}</code>: the shell's, left alone</li></ul>
    ${has ? `Values: of ${esc(p.pick.slug)} on ${esc(p.pick.target)}.` : runPrevBusy ? '<span class="pulse">working out the values…</span>' : 'Values: once the form gives a run (see Preview).'}</div>`;
  return head + PH_GROUPS.map(([g, title]) => {
    const items = cat.filter(x => x.group === g);
    if (!items.length) return '';
    // (a grid, 2x3x4: its parts too; a value in one run, all its values, 1x2 2x2: each part of each, 1 2 and 2 2)
    const GRID = /^\d+(\.\d+)?(x\d+(\.\d+)?)+$/, vs = x => String(x.value ?? '').split(' ').filter(Boolean);
    const parts = x => { const gs = vs(x).map(v => GRID.test(v) ? v.split('x') : null); return gs.length && gs.every(g => g && g.length === gs[0].length) ? gs[0].map((_, i) => gs.map(g => g[i]).join(' ')) : []; };
    return `<div class="phg"><b>${title}</b>${items.map(x => `<div class="phc${x.where ? ' withsrc' : ''}" data-ph="${esc(x.name)}" title="${esc((PH_HELP[x.name] || [...(f.axes || []), ...(f.computed || [])].find(a => a.name.trim() === x.name && a.about) ? (PH_HELP[x.name] || [...(f.axes || []), ...(f.computed || [])].find(a => a.name.trim() === x.name && a.about).about) + '\n' : '') + (x.where ? (g === 'computed' ? `computed: ${x.name} ${x.where}, for each run\n` : `${g === 'runvars' ? 'a run var' : g === 'machine' ? `the sbatch option --${x.name.slice(7).replaceAll('_', '-')}` : 'a build var'} of ${x.where}\n`) : '') + (x.value ?? ''))}">${phFrom(x.from)}<code>{${esc(x.name)}}</code><span class="mono">${x.value === undefined ? '–' : esc(x.value)}</span>${x.where ? `<span class="phwhere">${g === 'computed' ? '' : 'from '}${esc(x.where)}</span>` : ''}</div>${phEach(x.name)}`
      + parts(x).map((v, i) => `<div class="phc part" data-ph="${esc(x.name)}[${i}]" title="part ${i + 1} of ${esc(x.name)} (counted from 0)${vs(x).length > 1 ? `: of each of its values (in one run: in a # shipyard: for ${esc(x.name)} block, that value's)` : ''}">${phFrom(x.from)}<code>{${esc(x.name)}[${i}]}</code><span class="mono">${esc(v)}</span></div>`).join('')).join('')}</div>`;
  }).join('');
}
function previewHtml() {
  const p = app.runPrev;
  if (!p) return `<p class="meta${runPrevBusy ? ' pulse' : ''}">${runPrevBusy ? 'working out…' : 'Shown as soon as the form gives a run.'}</p>`;
  if (p.error && !p.script) return `<div class="banner err">${errHtml(p.error)}</div>`;
  const opts = (p.runs || []).filter(r => r.target);
  const key = r => [r.target, r.slug, r.rep].map(x => encodeURIComponent(x)).join(' '), cur = key(p.pick);  // (not \0: an attribute cannot hold it)
  const tabs = [['script', 'job script'], ...Object.keys(p.files || {}).map(k => ['file:' + k, k]), ...(p.build ? [['build', 'the build (compile-time values)']] : []), ...((p.build && p.build.edits) || app.runSrc.out || app.runSrc.busy ? [['source', 'changes to the source']] : [])];
  if (!tabs.some(t => t[0] === app.runPrevTab)) app.runPrevTab = 'script';
  const text = app.runPrevTab === 'script' ? p.script : app.runPrevTab === 'build' ? buildText(p.build) : (p.files || {})[app.runPrevTab.slice(5)];
  const t = app.runTest;
  return `<div class="row"><select id="sf-pick" style="max-width:100%">${opts.map(r => `<option value="${esc(key(r))}" ${key(r) === cur ? 'selected' : ''} ${r.problem ? 'disabled' : ''}>${esc(r.target)} · ${esc(r.slug)}${r.rep > 1 ? ' · repeat ' + r.rep : ''}${r.problem ? ' (problem)' : ''}</option>`).join('')}</select>
      <button data-stest class="${runTestBusy ? 'busy' : ''}" ${runTestBusy || p.launcher !== 'slurm' ? 'disabled' : ''} title="${p.launcher === 'slurm' ? 'sbatch --test-only on the machine: whether Slurm accepts it, and when it would start (nothing runs)' : 'runs without Slurm (the shell launcher)'}">Test with Slurm</button></div>
    ${t ? `<div class="banner ${t.ok ? 'info' : 'err'}" style="margin:8px 0 0">${t.ok === null ? '' : t.ok ? '✓ ' : '✗ '}${esc(t.text)}</div>` : ''}
    <div class="meta" style="margin-top:6px">${esc(p.launcher === 'slurm' ? 'Slurm' : 'without Slurm (one after another)')} · ${p.res.nodes} node${p.res.nodes !== 1 ? 's' : ''}, <span title="${esc(p.res.ntasks_from ? 'from ' + p.res.ntasks_from : 'nothing gives the number of tasks: set tasks per run (Job script)')}">${p.res.ntasks} task${p.res.ntasks !== 1 ? 's' : ''}${p.res.ntasks_from ? '' : ' <span class="bad">(a guess)</span>'}</span>${p.res.time ? ', at most ' + esc(p.res.time) : ''}${p.node_hours != null ? ` · ≤ ${fmtH(p.node_hours)} node-hours` : ' · no --time: node-hours unknown'} · in <span class="mono">${esc(p.run_dir)}</span></div>
    ${p.dropped && p.dropped.length ? `<div class="meta" style="color:var(--warn)">left out (shipyard sets them): ${p.dropped.map(x => `<code>${esc(x)}</code>`).join(' ')}</div>` : ''}
    ${(p.problems || []).length ? `<div class="banner err" style="margin:6px 0 0">${itemsHtml(p.problems, probHtml, 5)}</div>` : ''}
    <div class="tabs">${tabs.map(([k, l]) => `<a class="${app.runPrevTab === k ? 'on' : ''}" data-sptab="${esc(k)}">${esc(l)}</a>`).join('')}</div>
    ${app.runPrevTab === 'script' && p.job ? jobHtml(p) : app.runPrevTab === 'script' && pvMachines(p).length > 1 ? pvMachinesHtml(p) : app.runPrevTab === 'source' ? `<div id="sf-srcprev">${srcPrevHtml()}</div>` : `<pre class="log" data-lang="${app.runPrevTab.startsWith('file:') ? langOf(app.runPrevTab.slice(5)) : 'sh'}" style="max-height:50vh">${esc(text || '')}</pre>`}`;
}
// The job script as it is submitted, for the run picked on one of the study's machines, and how it comes about (like a
// build's Commands): shipyard's own #SBATCH lines, the options of the layers (each in the colour of the one it is from;
// hover: how it came about), the run's directory, the build's environment, the run environment, then the run's own
// script with its placeholders (click: where its value comes from). Below: the layers, each option's history, the
// placeholders, the files exactly as written.
let jobFilled = false;
const jobShut = new Set();  // (the # shipyard: for blocks of the preview's script shown as written: closed; else open, their copies)
const jobEnvOpen = new Set();  // (the env.sh files of the preview's script shown under the line that sources them; else closed)
function jobHtml(p) {
  const j = p.job, L = j.layers, ph = j.placeholders;
  const col = n => n === null || n === undefined ? '--muted' : xcol(n);
  const badge = (n, short = true) => n === null || n === undefined ? `<span class="xn" style="--c:var(--muted)" title="shipyard itself">shipyard</span>`
    : `<span class="xn" style="--c:var(${col(n)})" title="${esc(L[n].name + (L[n].table ? ' — ' + L[n].table : ''))}">${n}${short ? '' : ' ' + esc(L[n].name)}</span>`;
  const bl = L.findIndex(l => l.name.startsWith('the build'));
  // a line that sources a build's env.sh: a caret before it shows the file under it (env: of the run's build; SLOT: of that build)
  let envN = 0;
  const envFile = (slot, line) => {
    const text = (j.env_files || {})[slot];
    if (text == null) return {caret: '', box: '', wrap: h => h};
    const key = `${slot}#${envN++}`, open = jobEnvOpen.has(key), path = line.replace(/^source\s+/, '').replace(/^'(.*)'$/, '$1');
    return {caret: `<span class="jcaret" data-jenv="${esc(key)}" data-d="${open ? '▾' : '▸'}" title="${open ? 'Close' : 'Show'} what it loads: the env.sh of the build${slot === 'env' ? '' : ' ' + esc(slot)} (as its recipe writes it)"></span>`,
            box: open ? `<span class="jfile" data-d="${esc(path)}:">${esc(String(text).replace(/\n$/, ''))}</span>` : '',
            wrap: h => `<span class="jenvl" data-jenv="${esc(key)}" title="click: ${open ? 'close' : 'show'} what it loads (the env.sh of the build${slot === 'env' ? '' : ' ' + esc(slot)})">${h}</span>`};
  };
  const envLines = pre => { const f = envFile('env', 'source ' + j.env_sh); return [`<span class="jc"># {env}: the build's environment (its env.sh), then the run settings</span>`,
    `${f.caret}<span class="tk" style="--c:var(${col(bl)})" title="the env.sh of the build (when submitted: of its snapshot)">${f.wrap('source ' + esc(j.env_sh))}</span>${f.box}`,
    ...j.env.map(e => `<span class="tk" style="--c:var(${col(e.layer)})" title="${esc(e.why || (e.layer !== null ? 'from ' + L[e.layer].name : ''))}">${toks(e.tokens)}</span>`),
    ...(j.requires.length ? [`<span class="jc"># it stops if one of these is not set: ${esc(j.requires.join(' '))} (requires_run_env)</span>`] : []),
    `<span class="jc"># (then the environment as it is now, its nodes and modules: into shipyard-run.txt)</span>`].join('\n' + pre).replace(/(class="jfile"[^>]*>[^<]*<\/span>)\n/, '$1'); };
  const toks = (ts, all) => ts.map((t, i) => {
    if (!('ph' in t)) return esc(t.t);
    const x = ph[t.ph] || {};
    if (t.ph === 'env' && all && jobFilled) return envLines(((all[i - 1] || {}).t || '').split('\n').pop());
    const indent = jobFilled && all && /\.env$/.test(t.ph) ? ((all[i - 1] || {}).t || '').split('\n').pop() : '';  // ({CODE.env}: several lines, each as indented as it)
    let body = esc(jobFilled ? String(t.value).split('\n').join('\n' + indent) : t.raw);
    if (jobFilled && all && /\.env$/.test(t.ph)) {  // ({CODE.env} filled in: its line that sources the build's env.sh, with a caret)
      const ls = String(t.value).split('\n'), slot = ((ls[0] || '').match(/^# \{(.+?)\.env\}/) || [])[1];
      let boxed = false;
      body = ls.map((l, k) => {
        const f = slot && /^source\s/.test(l) ? envFile(slot, l) : {caret: '', box: '', wrap: h => h};
        const s = (k ? (boxed ? indent : '\n' + indent) : '') + f.caret + f.wrap(esc(l)) + f.box;
        boxed = !!f.box;
        return s;
      }).join('');
    }
    return `<span class="tk ph" data-xph="${esc(t.ph)}" style="--c:var(${col(x.layer)})" title="${esc(`${t.raw} = ${t.value === '' ? '(empty)' : t.value}\n${x.source || ''}\n(click: where it comes from, under Placeholders)`)}">${body}</span>`;
  }).join('');
  const hist = o => `${o.name}:\n` + o.events.map(e => `  ${e.action === 'set' ? 'set' : e.action === 'same' ? 'again' : 'changed to'} ${e.text} (${e.layer === null ? 'shipyard' : e.layer + ' ' + L[e.layer].name})${e.why ? ': ' + e.why : ''}`).join('\n');
  // (in the script: the badges and notes are drawn, not text: a copy of it is the script)
  const pbadge = n => n === null || n === undefined ? `<span class="xn" style="--c:var(--muted)" data-d="shipyard" title="shipyard itself"></span>`
    : `<span class="xn" style="--c:var(${col(n)})" data-d="${n}" title="${esc(L[n].name + (L[n].table ? ' — ' + L[n].table : ''))}"></span>`;
  const line = (body, n) => `<span class="jl">${body}</span>${pbadge(n)}\n`;
  const slurm = j.launcher === 'slurm', sb = slurm ? '#SBATCH ' : '# (#SBATCH) ';
  let out = `<span class="jc">#!/bin/bash</span>\n<span class="jc"># shipyard: study ${esc(j.study || '')}, ${esc(p.pick.target)}${slurm ? `, a job array of ${j.ntasks} run${j.ntasks !== 1 ? 's' : ''}` : `, ${j.ntasks} run${j.ntasks !== 1 ? 's' : ''} one after another (no scheduler)`}</span>\n`;
  out += j.own.map(o => line(`<span class="tk fixed" style="--c:var(--muted)" title="${esc(o.why)}">${sb}${esc(o.text)}</span>`, null)).join('');
  out += j.sbatch.map(o => line(`<span class="tk" style="--c:var(${col(o.layer)})" title="${esc(hist(o))}">${sb}${toks(o.tokens)}</span>${o.events.length > 1 ? `<span class="jrep" title="${esc(hist(o))}" data-d="replaces ${esc(o.events.slice(0, -1).map(e => e.text.split('=').slice(1).join('=') || e.text).reverse().join(', '))}"></span>` : ''}`, o.layer)).join('');
  out += `\n<span class="jc"># 1. this run, its own directory (task table: tasks/INDEX.sh, by the array index)</span>\n`;
  out += line(`<span class="tk" style="--c:var(${col(L.findIndex(l => l.name.startsWith('this run')))})">cd ${esc(j.run_dir)}</span>`, L.findIndex(l => l.name.startsWith('this run')));
  out += `<span class="jc"># 2. the run's script: ${esc('job.sh')} in its directory, run there with: bash job.sh; its {env} loads the environment${jobFilled ? '' : ' (tick “placeholders filled in” to see it)'}</span>\n<span class="jsep"></span>`;
  // a # shipyard: for block (values in one run, several builds of a code): open, each copy with its own values (as
  // job.sh has them, after a comment naming it); closed, as written; the caret before it switches
  const treeHtml = (items, path) => {
    let s = '', run = [];
    const flush = () => { if (run.length) { s += toks(run, run); run = []; } };
    for (const x of items) {
      if (!x.block) { run.push(x); continue; }
      flush();
      const b = x.block, key = `${path}${b.n}`, open = !jobShut.has(key), n = b.copies.length, ind = (b.head.match(/^[ \t]*/) || [''])[0];
      const caret = `<span class="jcaret" data-jblk="${esc(key)}" data-d="${open ? '▾' : '▸'}" title="${open ? 'Close it: the block as written' : `Open it: its ${n} cop${n === 1 ? 'y' : 'ies'}, each with its own values, as job.sh has them`}"></span>`;
      if (open) {
        s += `<span class="jbl">${esc(ind)}${caret}<span class="jblkh" data-d="${esc(b.head.trim())}: ${n} cop${n === 1 ? 'y' : 'ies'} in job.sh"></span></span><span class="jcopy">`
          + b.copies.map((c, k) => `<span class="jc">${esc(c.label)}</span>${treeHtml(c.items, `${key}.${k}/`)}`).join('')
          + `</span><span class="jbl">${esc(ind)}<span class="jblkh" data-d="${esc(b.end.trim())}"></span></span>`;
      } else s += `${esc(ind)}${caret}<span class="jc">${esc(b.head.slice(ind.length))}</span>${toks(b.raw, b.raw)}<span class="jc">${esc(b.end)}</span>`;
    }
    flush();
    return s;
  };
  out += `<span class="jscript">${(j.script_tree ? treeHtml(j.script_tree, '') : toks(j.script, j.script)).replace(/^(#SBATCH[^\n]*)$/gm, '<span class="jc" title="read into the #SBATCH lines of the job above; in the run\'s directory a comment">$1</span>')}</span>`;
  const evh = (o) => o.events.map((e, i) => `<span class="xev${i < o.events.length - 1 ? ' old' : ''}"><code>${esc(e.text)}</code> ${badge(e.layer)}${e.why ? ` <span class="meta">(${esc(e.why)})</span>` : ''}${i && e.action === 'change' ? ' <b class="xchg">changed</b>' : ''}</span>`).join('<span class="xarr">→</span>');
  const opts = `<table class="xtab"><tr><th>option</th><th>now</th><th>how it came about, layer by layer</th></tr>
    ${j.own.map(o => `<tr><td class="mono">${esc(o.text.split('=')[0])}</td><td class="xwrap"><code>${esc(o.text.split('=').slice(1).join('='))}</code></td><td>${badge(null)} <span class="meta">${esc(o.why)}</span></td></tr>`).join('')}
    ${j.sbatch.map(o => `<tr class="${o.events.length > 1 ? 'xchanged' : ''}"><td class="mono">${esc(o.name)}</td><td class="xwrap"><code class="xfin" style="--c:var(${col(o.layer)})">${esc(o.text.split('=').slice(1).join('=') || '(set)')}</code></td><td>${evh(o)}</td></tr>`).join('')}</table>
    ${j.dropped.length ? `<p class="meta">Left out of the job script's #SBATCH lines (shipyard sets them): ${j.dropped.map(o => `<code>${esc(o)}</code>`).join(' ')}</p>` : ''}`;
  const layers = `<table class="xtab"><tr><th></th><th>layer (a later one wins), why it applies</th><th>decides</th></tr>
    ${L.map(l => `<tr class="${l.decides.length ? '' : 'xempty'}"><td>${badge(l.n)}</td><td><b>${esc(l.name)}</b>${l.table ? ` <span class="mono meta">${esc(l.table)}</span>` : ''}<div class="meta">${esc(l.why)}</div></td><td>${l.decides.map(d => `<span class="xdec">${esc(d)}</span>`).join(' ')}</td></tr>`).join('')}</table>`;
  const phRow = ([n, x]) => `<tr data-xphrow="${esc(n)}"><td class="mono">{${esc(n)}}</td><td class="mono xwrap">${x.value === '' ? '<span class="meta">(empty)</span>' : esc(x.value)}</td><td>${badge(x.layer)} <span class="meta">${esc(x.source)}</span></td></tr>`;
  const used = Object.entries(ph).filter(([, x]) => x.used), rest = Object.entries(ph).filter(([, x]) => !x.used);
  const phs = `<table class="xtab"><tr><th>placeholder</th><th>value</th><th>from</th></tr>${used.map(phRow).join('')}</table>
    ${rest.length ? `<details ${keepOpen('job-ph-more')}><summary class="meta">${rest.length} more, not used in it: ${rest.map(([n]) => esc(n)).join(', ')}</summary><table class="xtab">${rest.map(phRow).join('')}</table></details>` : ''}`;
  const ms = pvMachines(p);
  const isPick = m => m.target === p.pick.target && (!m.code || m.code === (p.pick.unit ?? p.pick.code));
  const machines = ms.length > 1 ? `<span class="seg">${ms.map(m => `<a class="${isPick(m) ? 'on' : ''}" ${m.script && !isPick(m) ? `data-spickm="${esc([m.target, m.slug, m.rep].map(x => encodeURIComponent(x)).join(' '))}"` : ''} title="${esc(m.launch_error || `the same point on ${m.target}`)}">${ico('machine')}${m.code ? esc(m.code) + ' @ ' : ''}${esc(m.target)}${m.launch_error ? ' ⚠' : ''}</a>`).join('')}</span>` : '';
  return `<div class="xpl">
    <div class="row xhead">${machines}<span class="meta">${slurm ? 'what is submitted with sbatch, for this run' : 'what runs, for this run (no scheduler: the #SBATCH lines are comments)'}; each part in the colour of where it comes from (hover: how)</span>
      <label class="meta" style="margin-left:auto;display:inline-flex;gap:5px;align-items:center"><input type="checkbox" data-jfill ${jobFilled ? 'checked' : ''}>placeholders filled in</label></div>
    <pre class="xtok jobscript">${out}</pre>
    <div class="subhead">Order of precedence <span class="help">where the parts come from, the least specific first: a later one wins (the machine's options, then the environment's, the code's, the job script's, the study's own on the machine); then where the placeholders come from</span></div>${layers}
    <div class="subhead">#SBATCH options <span class="help">how each came about: an option given again replaces the earlier one</span></div>${opts}
    <div class="subhead">Placeholders <span class="help">their values for this run and where they come from</span></div>${phs}
    <details ${keepOpen('job-files')}><summary class="meta">the files as shipyard writes them on the machine: the array's script, the run's task file, the run's job.sh</summary>
      <p class="meta">${esc(j.jobdir)}/job.sh <span class="help">(the job array: one for the runs on ${esc(p.pick.target)} with the same build and options; submitted with sbatch)</span></p><pre class="log" data-lang="sh" style="max-height:40vh">${esc(p.array_script || '')}</pre>
      <p class="meta">${esc(j.jobdir)}/tasks/INDEX.sh <span class="help">(this run's: sourced by its task)</span></p><pre class="log" data-lang="sh">${esc(j.task || '')}</pre>
      <p class="meta">${esc(j.run_dir)}/job.sh <span class="help">(the run's script)</span></p><pre class="log" data-lang="sh" style="max-height:40vh">${esc(p.script || '')}</pre></details></div>`;
}
document.addEventListener('change', ev => { if (ev.target.matches && ev.target.matches('[data-jfill]')) { jobFilled = ev.target.checked; updatePreviewParts(); } });
document.addEventListener('click', ev => { const c = ev.target.closest && ev.target.closest('[data-jenv]'); if (c) { const k = c.dataset.jenv; jobEnvOpen.has(k) ? jobEnvOpen.delete(k) : jobEnvOpen.add(k); updatePreviewParts(); } });
document.addEventListener('click', ev => { const c = ev.target.closest && ev.target.closest('[data-jblk]'); if (c) { const k = c.dataset.jblk; jobShut.has(k) ? jobShut.delete(k) : jobShut.add(k); updatePreviewParts(); } });
// The job script on each machine of the study (several): the same point, each as it runs there.
const pvMachines = p => (p.machines || []).filter(m => m.script || m.launch_error);
function pvMachinesHtml(p) {
  return pvMachines(p).map(m => {
    const cur = m.target === p.pick.target && (!m.code || m.code === (p.pick.unit ?? p.pick.code)), other = m.slug && (m.slug !== p.pick.slug || m.rep !== p.pick.rep);
    const r = m.res || {};
    return `<div class="pvm" style="margin:10px 0"><div class="row" style="gap:8px"><b class="mono">${m.code ? esc(m.code) + ' @ ' : ''}${esc(m.target)}</b>
        <span class="meta">${m.launcher === 'slurm' ? 'Slurm' : 'no scheduler'}${m.script ? ` · {launcher} = <code>${esc(m.launch) || '(empty)'}</code> · ${r.nodes} node${r.nodes !== 1 ? 's' : ''}, ${r.ntasks} task${r.ntasks !== 1 ? 's' : ''}${other ? ` · ${esc(m.slug)}${m.rep > 1 ? ' repeat ' + m.rep : ''} (the point picked has no run here)` : ''}` : ''}</span>
        <span style="margin-left:auto"></span>${cur ? '<span class="meta">picked: the other tabs show this one</span>' : m.script ? `<button class="small" data-spickm="${esc([m.target, m.slug, m.rep].map(x => encodeURIComponent(x)).join(' '))}" title="Show its files, job array and test with Slurm in the other tabs">Pick</button>` : ''}</div>
      ${m.script ? `${m.run_sbatch && m.run_sbatch.length ? `<div class="meta">sbatch: ${m.run_sbatch.map(o => `<code>${esc(o)}</code>`).join(' ')}</div>` : ''}<pre class="log" data-lang="sh" style="max-height:40vh">${esc(m.script)}</pre>` : `<div class="banner err">${esc(m.launch_error)}</div>`}</div>`;
  }).join('');
}
// --- tab Patch: the study's edits of the code's files (git diffs of the source at the commit its builds use) -----
// A patch's added lines, and the placeholders in them: {NAME}, {NAME[i]} of the study's values are filled in for each
// point (a build per value: compile time); other braces stay as they are.
const ptAdded = d => String(d || '').split('\n').filter(l => l.startsWith('+') && !l.startsWith('+++ ')).map(l => l.slice(1));
const ptValueNames = f => valuePlaces(f).map(v => v.name);
// (the values filled into the edit of a file: a value used as "patch the code" only into the edits it names)
const ptNamesFor = (f, file) => ptValueNames(f).filter(n => (us => !us.length || us.some(u => (u.patches || []).includes(file)))((f.uses || []).filter(u => u.as === 'patch' && u.value === n)));
function ptPlaceholders(diff, names) {  // ({used: ['{size[1]}', …], other: ['{i}', …]})
  const used = new Set(), other = new Set();
  for (const l of ptAdded(diff)) for (const m of l.matchAll(/\{([A-Za-z_]\w*)(\[\d+\])?\}/g)) (names.includes(m[1]) ? used : other).add(m[0]);
  return {used: [...used], other: [...other]};
}
const ptMark = (html, names) => names.length ? html.replace(new RegExp(`\\{(${names.map(n => n.replace(/\W/g, '')).join('|')})(\\[\\d+\\])?\\}`, 'g'), m => `<mark class="ptph">${m}</mark>`) : html;
const ptCount = d => [(d.match(/^\+(?!\+\+ )/gm) || []).length, (d.match(/^-(?!-- )/gm) || []).length];
// (the edits opened, of this study: they stay open as the list is redrawn; one just saved opens)
const ptShown = new Set(), ptShowKey = file => `${app.runSel || ''}\0${file}`;
// (a study's input files opened: by name, they stay open as the form is redrawn; a new one is open)
const sfFileShown = new Set(), sfFileKey = name => `${app.runSel || ''}\0${name}`;
const sfFileSum = text => { const n = (text || '').replace(/\n$/, '').split('\n').length; return text && text.trim() ? `${n} line${n > 1 ? 's' : ''}` : 'empty'; };
$('#run-view').addEventListener('click', ev => {
  const row = ev.target.closest('.srow.fcoll > .row');
  if (!row || ev.target.closest('button, input, label')) return;
  const s = row.parentElement, name = (s.querySelector('[data-r="name"]') || {}).value || '', open = s.classList.contains('closed');
  if (!open) { const t = s.querySelector('textarea[data-r="text"]'), m = s.querySelector('.fsum'); if (m && t) m.textContent = sfFileSum(t.value); }
  s.classList.toggle('closed', !open); open ? sfFileShown.add(sfFileKey(name)) : sfFileShown.delete(sfFileKey(name));
});
$('#run-view').addEventListener('input', ev => {  // (renamed while open: stays open)
  const s = ev.target.matches('[data-r="name"]') && ev.target.closest('.srow.fcoll:not(.closed)');
  if (s) sfFileShown.add(sfFileKey(ev.target.value));
});
function patchEditsHtml() {
  const ps = (app.runForm && app.runForm.patches) || [];
  if (!ps.length) return '<p class="meta">No edits: the code is built as it is.</p>';
  const names = ptValueNames(app.runForm);
  return ps.map((p, i) => { const [a, r] = ptCount(p.diff), ph = ptPlaceholders(p.diff, ptNamesFor(app.runForm, p.file));
    const phs = (ph.used.length ? `<div class="meta">fills in ${ph.used.map(x => `<code>${esc(x)}</code>`).join(', ')} for each point: compile time, a build per value${ph.used.length > 1 ? ' (combination)' : ''}</div>` : '')
      + (ph.other.length ? (([el, no]) => (el.length ? `<div class="meta">${el.map(x => `<code>${esc(x)}</code>`).join(', ')}: a value used as patch of other edits (<a data-sftab="varies">What varies</a>), left as ${el.length > 1 ? 'they are' : 'it is'} here</div>` : '')
        + (no.length ? `<div class="meta">${no.map(x => `<code>${esc(x)}</code>`).join(', ')}: no value of the study, left as ${no.length > 1 ? 'they are' : 'it is'}</div>` : ''))(
        [ph.other.filter(x => names.includes(x.replace(/^\{(\w+).*$/, '$1'))), ph.other.filter(x => !names.includes(x.replace(/^\{(\w+).*$/, '$1')))]) : '');
    return `<div class="srcstep pcoll${ptShown.has(ptShowKey(p.file)) ? '' : ' closed'}" data-ptfile="${esc(p.file)}"><div class="row"><a class="subtog" title="open / close: its diff">▸</a><span class="num">${i + 1}</span><code>${esc(p.file)}</code>${ph.used.length ? ` <span class="meta ptsum" title="a build per value">fills in ${ph.used.map(esc).join(', ')}</span>` : ''}<span class="meta"><span class="good">+${a}</span> <span class="bad">−${r}</span></span>
      <span style="margin-left:auto"></span>${p.code || formCodes(app.runForm).length > 1 ? `<span class="pill${p.code ? '' : ' bad'}" title="the code it edits">${esc(p.code || 'which code?')}</span>` : ''}<button class="small" data-ptopen="${esc(p.file)}" data-ptcode="${esc(p.code || '')}">Edit</button><button class="small" data-ptrm="${i}" title="Remove this edit: the file as it is in the code">Remove</button></div>
      ${phs}<pre class="log sdiff" style="max-height:40vh">${ptMark(gitDiffHtml(p.diff.replace(/\n$/, '')), ptNamesFor(app.runForm, p.file))}</pre></div>`; }).join('');
}
function ptListHtml() {
  const P = app.runPatch, q = P.find.trim().toLowerCase(), edited = new Set(((app.runForm && app.runForm.patches) || []).filter(ptMine).map(p => p.file));
  if (!P.files) return '';
  if (P.browse && !q) return '';
  const hits = q ? P.files.filter(f => f.toLowerCase().includes(q)) : P.files.length <= 40 ? P.files : [];
  if (!hits.length) return `<p class="meta">${q ? 'No file of the source has that in its path.' : `${P.files.length} files: type a part of the path.`}</p>`;
  return `<div class="ptlist">${hits.slice(0, 60).map(f => `<a data-ptopen="${esc(f)}" class="${P.open && P.open.file === f ? 'on' : ''}">${esc(f)}${edited.has(f) ? ' <span class="good">✎ edited</span>' : ''}</a>`).join('')}${hits.length > 60 ? `<p class="meta">… and ${hits.length - 60} more: type more of the path</p>` : ''}</div>`;
}
// The source as a tree (Browse): {dir ('' or 'a/b/'): {dirs: [names], files: [names]}}, made once per file list.
function ptTree() {
  const P = app.runPatch;
  if (P.tree && P.tree.of === P.files) return P.tree.dirs;
  const dirs = {'': {dirs: new Set(), files: []}};
  for (const f of P.files || []) {
    const parts = f.split('/');
    let at = '';
    for (let i = 0; i < parts.length - 1; i++) {
      const sub = at + parts[i] + '/';
      dirs[at].dirs.add(parts[i]);
      dirs[sub] = dirs[sub] || {dirs: new Set(), files: []};
      at = sub;
    }
    dirs[at].files.push(parts[parts.length - 1]);
  }
  for (const d of Object.values(dirs)) { d.dirs = [...d.dirs].sort(); d.files.sort(); }
  P.tree = {of: P.files, dirs};
  return dirs;
}
function ptTreeHtml() {
  const P = app.runPatch;
  if (!P.browse || !P.files) return '';
  const dirs = ptTree(), edited = ((app.runForm && app.runForm.patches) || []).map(p => p.file);
  const row = (depth, html) => `<div style="padding-left:${8 + depth * 16}px">${html}</div>`;
  const walk = (at, depth) => {
    const d = dirs[at];
    return d.dirs.map(n => { const p = at + n + '/', open = P.dirs.has(p), mark = edited.some(f => f.startsWith(p)) ? ' <span class="good">✎</span>' : '';
      return row(depth, `<a data-ptdir="${esc(p)}">${open ? '▾' : '▸'} ${esc(n)}/${mark}</a>`) + (open ? walk(p, depth + 1) : ''); }).join('')
      + d.files.map(n => { const p = at + n;
        return row(depth, `<a data-ptopen="${esc(p)}" class="${P.open && P.open.file === p ? 'on' : ''}">${esc(n)}${edited.includes(p) ? ' <span class="good">✎ edited</span>' : ''}</a>`); }).join('');
  };
  return `<div class="ptlist pttree">${walk('', 0)}</div>`;
}
function ptEditorHtml() {
  const o = app.runPatch.open;
  if (!o) return '';
  if (o.busy) return '<p class="meta pulse">opening…</p>';
  if (o.loadErr) return `<div class="banner err">${esc(o.loadErr)}</div>`;
  return `<div class="pteditor"><div class="row" style="margin:6px 0"><b><code>${esc(o.file)}</code></b><span class="meta">at ${esc(o.sha)}</span>
      <span style="margin-left:auto"></span><button class="primary${o.saving ? ' busy' : ''}" data-ptsave ${o.saving ? 'disabled' : ''}>Save edit</button><button data-ptclose>Close</button></div>
    ${o.error ? `<div class="banner warn">${esc(o.error)}</div>` : ''}
    ${(names => names.length ? `<div class="row meta" style="margin:4px 0;gap:6px">a value in a line you add or change is filled in for each point (a build per value): ${names.map(n => `<a class="phchip" data-ptph="{${esc(n)}}" title="Insert {${esc(n)}} at the cursor (a part of 8x4x2: {${esc(n)}[0]}, {${esc(n)}[1]}, …)"><code>{${esc(n)}}</code></a>`).join(' ')}</div>` : '')(ptValueNames(app.runForm || {}))}
    <textarea id="pt-text" class="mono" rows="28" spellcheck="false" wrap="off">${esc(o.text)}</textarea>
    <div class="meta" id="pt-msg">${esc(o.msg || '')}</div></div>`;
}
function patchHtml() {
  const P = app.runPatch, f = app.runForm || {};
  if (app.runFormTab === 'patch' && !P.busy && (!P.files && !P.err || P.key !== ptKey())) setTimeout(loadPatchFiles, 0);  // (shown: its files)
  const finder = P.err ? `<div class="banner err">${esc(P.err)}</div>` : !P.files ? `<p class="meta${P.busy ? ' pulse' : ''}">${P.busy ? 'the files of the source…' : ''}</p>`
    : `<div class="row"><button data-ptbrowse class="${P.browse ? 'on' : ''}" title="The source as a tree of folders: choose a file in it">${P.browse ? 'Hide the tree' : 'Browse…'}</button>
        <input type="text" id="pt-find" value="${esc(P.find)}" placeholder="or find a file: part of its path (e.g. main.c)" spellcheck="false" class="mono" style="flex:1">
        ${(fc => fc.length > 1 ? `<span class="segs" style="margin-bottom:0" title="whose source: an edit is of one code">${fc.map(x => `<a class="${x === ptCodeOf() ? 'on' : ''}" data-ptpcode="${esc(x)}">${esc(x)}</a>`).join('')}</span>` : '')(formCodes(app.runForm))}
        <span class="meta">${esc(P.code)}:${esc(P.variant)} at ${esc(P.sha)} · ${P.files.length} files</span></div><div id="pt-tree">${ptTreeHtml()}</div><div id="pt-list">${ptListHtml()}</div>`;
  return `<div class="subhead">Edits <span class="help">applied in this order, each the change of one file (git diff); a build of the code without them, or with others, is a build of its own. A value of the study in a line added or changed (<code>{N}</code>, <code>{size[1]}</code>) is filled in for each point: a build per value, as a value used at compile time</span></div>
    <div id="pt-edits">${patchEditsHtml()}</div>
    <div class="notform"><div class="subhead">Edit a file <span class="help">of the source the study builds: its first variant${(f.variants || []).length > 1 ? ' (the others get the same edits: they must apply there too)' : ''}, at the commit its builds use (pinned, or the variant's now)</span></div>
    ${finder}<div id="pt-editor">${ptEditorHtml()}</div></div>`;
}
const ptCodeOf = () => { const fc = formCodes(app.runForm); return fc.length > 1 ? (fc.includes(app.runPatch.pcode) ? app.runPatch.pcode : fc[0]) : ''; };  // (several codes: whose source the tab edits)
const ptForm = () => ({...readStudyForm(), patch_code: ptCodeOf()});
const ptMine = x => (x.code || '') === ptCodeOf();
const ptKey = () => { const f = readStudyForm() || {}, c = ptCodeOf(); return JSON.stringify([f.code, c, (((f.variants_of || {})[c]) || f.variants || [])[0], f.commit]); };
async function loadPatchFiles(force) {
  const P = app.runPatch;
  if (P.busy || (!force && P.files && P.key === ptKey())) return;
  P.busy = true; P.err = null; P.key = ptKey(); const was = P.key;
  const e = $('#sf-patch'); if (e) e.innerHTML = patchHtml();
  try { const r = await api('/api/studies/source-files', {name: app.runNew ? null : app.runSel, form: ptForm()}); Object.assign(P, {files: r.files, sha: r.sha, code: r.code, variant: r.variant}); }
  catch (err) { P.err = err.message; P.files = null; }
  P.busy = false;
  if (app.runPatch === P && P.key === was) { const e2 = $('#sf-patch'); if (e2) e2.innerHTML = patchHtml(); }
}
const ptDirty = () => { const o = app.runPatch.open, t = $('#pt-text'); return !!(o && t && !o.busy && t.value !== o.saved); };
async function ptOpen(file) {
  if (ptDirty() && !confirm(`Discard what you changed in ${app.runPatch.open.file} (not saved as an edit)?`)) return;
  const p = ((app.runForm && app.runForm.patches) || []).find(x => x.file === file && ptMine(x));
  const o = app.runPatch.open = {file, busy: true};
  file.split('/').slice(0, -1).forEach((_, i, a) => app.runPatch.dirs.add(a.slice(0, i + 1).join('/') + '/'));
  const ed = $('#pt-editor'), list = $('#pt-list'), tree = $('#pt-tree');
  if (ed) ed.innerHTML = ptEditorHtml(); if (list) list.innerHTML = ptListHtml(); if (tree) tree.innerHTML = ptTreeHtml();
  try { const r = await api('/api/studies/source-file', {name: app.runNew ? null : app.runSel, form: ptForm(), file, diff: p ? p.diff : null}); Object.assign(o, {sha: r.sha, text: r.text, saved: r.text, error: r.error}); }
  catch (err) { o.loadErr = err.message; }
  o.busy = false;
  if (app.runPatch.open === o) { const e = $('#pt-editor'); if (e) { e.innerHTML = ptEditorHtml(); const t = $('#pt-text'); if (t) t.focus(); } }
}
function ptChanged() {  // (the edits changed: the form is changed)
  if (!app.runFormDirty) { app.runFormDirty = true; const h = $('#study-form h3'); if (h && !(h.nextElementSibling && h.nextElementSibling.matches('.meta'))) h.insertAdjacentHTML('afterend', '<span class="meta">changed</span>'); }
  const e = $('#pt-edits'); if (e) e.innerHTML = patchEditsHtml();
  const l = $('#pt-list'); if (l) l.innerHTML = ptListHtml();
  const tr = $('#pt-tree'); if (tr) tr.innerHTML = ptTreeHtml();
  updateFormTabs(); app.runSrc.out = null;
}
async function ptSave() {
  const o = app.runPatch.open, t = $('#pt-text');
  if (!o || !t) return;
  o.saving = true; const text = t.value, b = $('[data-ptsave]'); if (b) { b.disabled = true; b.classList.add('busy'); }
  try {
    const r = await api('/api/studies/patch-diff', {name: app.runNew ? null : app.runSel, form: ptForm(), file: o.file, text});
    const ps = [...(app.runForm.patches || [])], i = ps.findIndex(x => x.file === o.file && ptMine(x)), pc = ptCodeOf();
    if (!r.diff.trim()) { if (i >= 0) ps.splice(i, 1); o.msg = i >= 0 ? 'the same as in the code: its edit is removed' : 'nothing changed'; }
    else { const e = {file: o.file, diff: r.diff, ...(pc ? {code: pc} : {})}; if (i >= 0) ps[i] = e; else ps.push(e); const [a, rm] = ptCount(r.diff); o.msg = `saved as an edit (+${a} −${rm}): listed above; the study's Save keeps it`; }
    ptShown.add(ptShowKey(o.file));
    app.runForm.patches = ps; o.saved = text; o.error = null; ptChanged();
  } catch (err) { o.msg = err.message; }
  o.saving = false; if (b) { b.disabled = false; b.classList.remove('busy'); }
  const m = $('#pt-msg'); if (m) m.textContent = o.msg;
}
$('#run-view').addEventListener('click', ev => {  // (an edit: open, close)
  const row = ev.target.closest('.srcstep.pcoll > .row');
  if (!row || ev.target.closest('button, input, a:not(.subtog)')) return;
  const s = row.parentElement, k = ptShowKey(s.dataset.ptfile), open = s.classList.contains('closed');
  s.classList.toggle('closed', !open); open ? ptShown.add(k) : ptShown.delete(k);
});
$('#run-view').addEventListener('input', ev => {
  if (ev.target.id === 'pt-find') { app.runPatch.find = ev.target.value; const l = $('#pt-list'); if (l) l.innerHTML = ptListHtml(); }
});
$('#run-view').addEventListener('keydown', ev => {
  if (ev.target.id !== 'pt-text') return;
  if (ev.key === 's' && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); return ptSave(); }
  if (ev.key === 'Tab' && !ev.shiftKey && !ev.ctrlKey && !ev.altKey) {  // (indents, as the file does: a tab or spaces)
    ev.preventDefault();
    const t = ev.target, unit = /\n\t/.test(t.value) ? '\t' : '  ';
    t.setRangeText(unit, t.selectionStart, t.selectionEnd, 'end');
  }
});
$('#run-view').addEventListener('click', ev => {
  const t = ev.target;
  if (!t.closest('#sf-patch')) return;
  const op = t.closest('[data-ptopen]'), rm = t.closest('[data-ptrm]'), dir = t.closest('[data-ptdir]');
  const pcs = t.closest('[data-ptpcode]');
  if (pcs || op && op.dataset.ptcode !== undefined && formCodes(app.runForm).length > 1 && op.dataset.ptcode && op.dataset.ptcode !== ptCodeOf()) {  // (another code's source)
    if (ptDirty() && !confirm(`Discard what you changed in ${app.runPatch.open.file} (not saved as an edit)?`)) return;
    app.runPatch.pcode = pcs ? pcs.dataset.ptpcode : op.dataset.ptcode; app.runPatch.open = null;
    const file = op && op.dataset.ptopen;
    return loadPatchFiles(true).then(() => file && ptOpen(file));
  }
  if (op) return ptOpen(op.dataset.ptopen);
  if (dir) { const p = dir.dataset.ptdir; app.runPatch.dirs.has(p) ? app.runPatch.dirs.delete(p) : app.runPatch.dirs.add(p); const tr = $('#pt-tree'); if (tr) tr.innerHTML = ptTreeHtml(); return; }
  if (t.closest('[data-ptbrowse]')) {
    app.runPatch.browse = !app.runPatch.browse; const b = t.closest('[data-ptbrowse]');
    b.textContent = app.runPatch.browse ? 'Hide the tree' : 'Browse…'; b.classList.toggle('on', app.runPatch.browse);
    const tr = $('#pt-tree'); if (tr) tr.innerHTML = ptTreeHtml(); const l = $('#pt-list'); if (l) l.innerHTML = ptListHtml(); return;
  }
  if (rm) {
    const ps = [...(app.runForm.patches || [])], [x] = ps.splice(+rm.dataset.ptrm, 1);
    if (!confirm(`Remove the edit of ${x.file}? (The study's Save makes it so; Revert brings it back.)`)) return;
    app.runForm.patches = ps;
    if (app.runPatch.open && app.runPatch.open.file === x.file) app.runPatch.open = null;
    const e = $('#pt-editor'); if (e) e.innerHTML = ptEditorHtml();
    return ptChanged();
  }
  if (t.closest('[data-ptsave]')) return ptSave();
  const ph = t.closest('[data-ptph]'), ta = $('#pt-text');
  if (ph && ta) {  // (a value at the cursor)
    const a = ta.selectionStart, b = ta.selectionEnd, s = ph.dataset.ptph;
    ta.focus(); ta.setRangeText(s, a, b, 'end'); ta.dispatchEvent(new Event('input', {bubbles: true}));
    return;
  }
  if (t.closest('[data-ptclose]')) {
    if (ptDirty() && !confirm(`Discard what you changed in ${app.runPatch.open.file} (not saved as an edit)?`)) return;
    app.runPatch.open = null; const e = $('#pt-editor'); if (e) e.innerHTML = ''; const l = $('#pt-list'); if (l) l.innerHTML = ptListHtml(); const tr = $('#pt-tree'); if (tr) tr.innerHTML = ptTreeHtml();
  }
});
// the study's changes to the source (markers filled in, scripts run) for the run picked, tried on a throwaway copy of the code
const srcPrevKey = () => JSON.stringify({form: readStudyForm(), pick: app.runPrevPick || (app.runPrev && app.runPrev.pick), loc: app.runLoc});
function gitDiffHtml(d) {
  return d.split('\n').map(l => `<span class="${/^(\+\+\+|---|diff |index |new file|deleted file|similarity|rename )/.test(l) ? 'dh' : l[0] === '+' ? 'da' : l[0] === '-' ? 'dr' : l.startsWith('@@') ? 'dc' : 'dl'}">${esc(l)}</span>`).join('\n');
}
function showFormTab(k) {  // (only shows another part of the form: the fields stay as they are)
  app.runFormTab = k;
  document.querySelectorAll('#study-form [data-sfpanel]').forEach(x => { x.hidden = x.dataset.sfpanel !== app.runFormTab; });
  document.querySelectorAll('#study-form .stabs [data-sftab]').forEach(x => x.classList.toggle('on', x.dataset.sftab === app.runFormTab));
  if (app.runFormTab === 'summary') $('#sf-summary').innerHTML = summaryHtml();
  if (app.runFormTab === 'patch') loadPatchFiles();
  if (app.runFormTab === 'outputs') loadOutMatches();
  if (['build', 'script', 'summary'].includes(app.runFormTab) && !app.runBuilds.busy && (!app.runBuilds.out || app.runBuilds.sent !== JSON.stringify(readStudyForm()) || app.runFormTab === 'build')) loadBuilds();
  else if (app.runFormTab === 'script') autoPrograms();
  $('#study-form .stabs').scrollIntoView({block: 'nearest'});
}
function srcPrevHtml() {
  const o = app.runSrc.out, stale = o && app.runSrc.sent !== srcPrevKey();
  const head = `<div class="row" style="margin-top:6px"><button data-ssrctry class="${app.runSrc.busy ? 'busy' : ''}" ${app.runSrc.busy ? 'disabled' : ''}>${o ? 'Try again' : 'Try them on a copy of the source'}</button>
    <span class="meta">The markers filled in and the scripts run, one after another, for the run picked above, on a throwaway copy of the code at the commit its build uses: here, not on the machine (scripts: without the build's environment). The code's clone is not changed.</span></div>`;
  if (!o) return head + (app.runSrc.busy ? '<p class="meta pulse">trying…</p>' : '');
  if (o.error) return head + `<div class="banner err">${esc(o.error)}</div>`;
  const steps = o.steps.map((x, i) => {
    const out = x.output && x.output.trim() ? textView(esc(x.output.trim()), 'style="max-height:20vh"') : '';
    const changed = x.diff && x.diff.trim();
    let body;
    if (x.as === 'template') {
      const lang = langOf(x.dest || x.file);
      body = `<div class="srcba"><div><div class="meta">before: <code>${esc(x.file)}</code></div>${x.before == null ? '<div class="bad">not in the source</div>' : `<pre class="log" data-lang="${lang}" style="max-height:40vh">${esc(x.before)}</pre>`}</div>
        <div><div class="meta">after: <code>${esc(x.dest)}</code></div>${x.after == null ? '<div class="bad">not written</div>' : `<pre class="log" data-lang="${lang}" style="max-height:40vh">${esc(x.after)}</pre>`}</div></div>`;
    } else {
      body = changed ? `<div class="meta">what it changed (git diff)</div><pre class="log sdiff" style="max-height:50vh">${gitDiffHtml(x.diff.replace(/\n$/, ''))}</pre>` : '';
    }
    const verdict = !x.ok ? '<span class="bad">✗ failed</span>' : changed ? '<span class="good">✓ changed the source</span>' : '<span class="warn">✓ ran, but changed nothing</span>';
    return `<div class="srcstep"><div><span class="num">${i + 1}</span> <b>${x.as === 'template' ? 'marker' : x.as === 'patch' ? 'patch' : 'script'}</b> <code>${esc(x.label)}</code> ${verdict}</div>${body}${out}</div>`;
  }).join('');
  return head + `<div class="meta" style="margin-top:6px">${esc(o.variant)} at ${esc(o.sha)} · ${esc(o.slug)}${stale ? ' · <span style="color:var(--warn)">the form or the run picked changed since: try again</span>' : ''}</div>` + steps;
}
async function sourcePreview() {
  app.runSrc.busy = true; app.runSrc.sent = srcPrevKey(); updatePreviewParts();
  try { app.runSrc.out = await api('/api/studies/source-preview', {name: app.runNew ? null : app.runSel, location: app.runLoc, form: readStudyForm(), pick: app.runPrevPick || (app.runPrev && app.runPrev.pick)}); }
  catch (e) { app.runSrc.out = {error: e.message}; }
  app.runSrc.busy = false; updatePreviewParts();
}
function buildText(b) {
  if (!b) return '';
  const what = {prepare: "prepare.sh: the study's changes to the source (after the checkout)", configure: 'configure.sh', build: 'build.sh', install: 'install.sh'};
  return `# the build this run needs: ${b.instance}\n# what the study changes: ${b.changes}\n` +
    Object.entries(b.scripts || {}).map(([k, t]) => `\n# ---------- ${what[k] || k}\n${t}`).join('');
}
const outName = p => String(p || '').split('/').pop().replace(/\{[^}]*\}|[*?]/g, '').replace(/[._-]+(?=\.|$)/g, '').replace(/\.[^.]*$/, '');
function outFileSelect(cur, attr, title) {  // stdout, stderr and the output files (a file of before: as it is)
  const outs = ((app.runForm && app.runForm.outputs) || []).filter(o => (o.path || '').trim()).map(o => [(o.name || '').trim() || o.path.trim(), o.path.trim()]);
  const opts = [['stdout', ''], ['stderr', ''], ...outs.map(([n, p]) => [n, n === p ? '' : p])];
  cur = cur || 'stdout';
  if (!opts.some(o => o[0] === cur)) opts.push([cur, (o => o ? `the path of ${o[0]}` : 'not an output file')(outs.find(o => o[1] === cur))]);
  return `<select ${attr} class="mono" title="${esc(title)}">${opts.map(([n, p]) => `<option value="${esc(n)}" ${n === cur ? 'selected' : ''}>${esc(n)}${p ? ' — ' + esc(p) : ''}</option>`).join('')}</select>`;
}
function runDirHtml() {  // (where a run's files are: its directory on the machine)
  const d = app.runPrev && app.runPrev.run_dir;
  return d ? `for the run of the preview: <code>${esc(d)}</code>` : '<code>&lt;root&gt;/studies/NAME/runs/MACHINE/POINT/rN</code> on the machine';
}
// a computed value in the run of the preview: its value, or what is wrong with it (red)
function computedValHtml(n) {
  const p = app.runPrev, x = ((p && p.placeholders) || []).find(q => q.name === n);
  const errs = p ? [...(p.error ? [p.error] : []), ...(p.problems || [])].filter(e => n && e.includes(`computed value ${n} `)) : [];
  if (errs.length) return `<span class="bad" title="${esc(errs.join('\n'))}">✗ ${esc(errs[0].replace(/^.*?computed value \S+ = .*?: /, ''))}</span>`;
  return x ? `<span class="meta mono" title="its value in the run of the preview${p.pick ? ` (${esc(p.pick.slug)} on ${esc(p.pick.target)})` : ''}">= ${esc(x.value)}</span>` : '';
}
document.addEventListener('input', ev => {  // (a value's ranges: what they give, as typed)
  const t = ev.target;
  if (!t.matches || !t.matches('[data-srow="axes"] [data-r="values"]')) return;
  const n = t.parentElement.querySelector('[data-rng]'), h = rangeNoteHtml(t.value);
  if (n && n.innerHTML !== h) n.innerHTML = h;
});
function updatePreviewParts() {
  document.querySelectorAll('[data-srow="computed"]').forEach(r => { const e = r.querySelector('[data-cval]'), n = r.querySelector('[data-r="name"]'); if (e && n) e.innerHTML = computedValHtml(n.value.trim()); });
  const cps = document.querySelectorAll('[data-callprev]');  // (the values the preview's runs have)
  if (cps.length) { const ff = readStudyForm(), us = ff.uses.filter(u => u.as === 'script'); cps.forEach((e, i) => { if (us[i]) e.innerHTML = callPreviewHtml(us[i], ff); }); }
  document.querySelectorAll('[data-rundir]').forEach(e => { e.innerHTML = runDirHtml(); });
  document.querySelectorAll('[data-srcfile]').forEach(e => {  // (the path as typed now)
    const inp = e.closest('[data-srow]').querySelector('[data-r=file]');
    e.innerHTML = srcCheckHtml(inp ? inp.value : e.dataset.srcfile);
  });
  for (const [id, fn] of [['#sf-preview', previewHtml], ['#sf-ph', () => placeholdersHtml(readStudyForm())], ['#sf-points', pointsHtml], ['#sf-summary', summaryHtml], ['#sf-profwarn', profWarnHtml]]) { const e = $(id); if (e) e.innerHTML = fn(); }
  markFields();
}
function schedulePreview(ms = 700) {
  clearTimeout(runPrevTimer);
  runPrevTimer = setTimeout(loadPreview, ms);
}
async function loadPreview() {
  if (!$('#study-form') || !app.runForm) return;
  const f = readStudyForm(), body = {name: app.runNew ? null : app.runSel, location: app.runLoc, form: f, pick: app.runPrevPick};
  runPrevBusy = true;
  const sent = JSON.stringify(body);
  try { app.runPrev = await api('/api/studies/preview', body); }
  catch (e) { app.runPrev = {error: e.message, runs: []}; }
  runPrevBusy = false;
  if (JSON.stringify({name: app.runNew ? null : app.runSel, location: app.runLoc, form: readStudyForm(), pick: app.runPrevPick}) !== sent) return schedulePreview(300);
  updatePreviewParts();
}
async function testScript(btn) {
  runTestBusy = true; app.runTest = null; updatePreviewParts();
  try { app.runTest = await api('/api/studies/test', {name: app.runNew ? null : app.runSel, location: app.runLoc, form: readStudyForm(), pick: app.runPrevPick || (app.runPrev && app.runPrev.pick)}); }
  catch (e) { app.runTest = {ok: false, text: e.message}; }
  runTestBusy = false; updatePreviewParts();
}
// a build's state in words: building (its progress), failed (why), built (when, warnings, why stale), not built
function buildInfo(b) {
  const act = (b.active || [])[0], ok = b.ok, last = b.last, failed = last && ['failed', 'cancelled', 'skipped'].includes(last.state) && (!ok || last.id > ok.id);
  return act ? `${act.state === 'running' ? esc(progText(act.progress) || 'building') : esc(act.state)} <span class="meta">build ${act.id}</span>`
    : failed ? `<span class="bad">${esc(last.error || last.state)}</span> <span class="meta">build ${last.id}</span>`
    : ok ? `<span class="meta">build ${ok.id} · ${ago(ok.finished)}</span> ${warnChip(ok)}${b.state === 'stale' && (b.reasons || []).length ? ` <span class="why">${esc(b.reasons.join(', '))}</span>` : ''}`
    : b.error ? `<span class="bad">${esc(b.error)}</span>` : '<span class="meta">not built yet</span>';
}
// the builds the form's runs need (tab Build): their state, Build (all, or one), a log each
const runBuildsIntro = f => (f.uses || []).some(u => USE_KIND[u.as] && USE_KIND[u.as][1] === 'build')
  ? 'one per combination of the values used at compile time (and per commit, for branches)' : 'no value is used at compile time, so one build per machine';
const buildKey = b => (b.code || '') + '\u0000' + b.target + '\u0000' + b.variant;
const BUILD_BUSY = ['queued', 'starting', 'running'];
function buildsHtml() {
  const o = app.runBuilds.out;
  if (!o) return `<p class="meta${app.runBuilds.busy ? ' pulse' : ''}">${app.runBuilds.busy ? 'looking…' : ''}</p>`;
  if (o.error) return `<div class="banner err">${esc(o.error)}</div><button class="small" data-sbreload>Look again</button>`;
  const bs = o.builds || [], todo = bs.filter(b => !['up to date', ...BUILD_BUSY].includes(b.state) && !b.error);
  const n = s => bs.filter(b => b.state === s).length;
  const head = `<div class="row" style="margin:6px 0">
    <button class="primary${app.runBuilds.busy ? ' busy' : ''}" data-sbuild ${todo.length && !app.runBuilds.busy ? '' : 'disabled'} title="Build what is not up to date (with the codes it needs)">${todo.length ? `Build ${todo.length === bs.length ? 'all' : 'the rest'} (${todo.length})` : bs.some(b => (b.active || []).length) ? 'Building…' : 'All built'}</button>
    <button class="small" data-sbreload title="Look at the state again">Refresh</button>
    <span class="meta">${bs.length} build${bs.length !== 1 ? 's' : ''}: ${[['up to date', 'up to date'], ['running', 'building'], ['queued', 'queued'], ['stale', 'stale'], ['failed', 'failed'], ['never built', 'not built']].map(([s, l]) => n(s) ? `${n(s)} ${l}` : '').filter(Boolean).join(', ') || '–'}${o.compile.length ? ` · compile-time values: ${o.compile.map(x => `<code>${esc(x)}</code>`).join(', ')}` : ''}</span></div>`;
  if (!bs.length) return head + `<p class="meta">No builds: ${o.problems && o.problems.length ? errHtml(o.problems[0]) : 'no runs yet (choose a code and machines)'}.</p>`;
  const cols = o.compile.length ? o.compile : [], multi = (o.codes || []).length > 1;
  const vcol = bs.some(b => (b.base || 'default') !== 'default');  // (a variant other than default: which one each build is)
  const row = b => {
    const info = buildInfo(b), code = b.code || o.code;
    const base = b.base || 'default', href = `#${esc(code)}${base !== 'default' ? ':' + esc(base) : ''}@${esc(b.target.replace('%', '%25'))}`;
    return `<tr>${multi ? `<td class="mono">${esc(code)}</td>` : ''}${vcol ? `<td class="mono">${esc(base)}</td>` : ''}<td>${esc(b.target)}</td>${cols.map(c => `<td class="mono">${esc(b.values[c] ?? '')}</td>`).join('')}<td title="${esc(b.label || '')}">${buildBadge(b.state, code, b.target, b.variant, b.reasons)} ${info}</td><td class="num">${b.runs}</td>
      <td class="row" style="gap:4px;flex-wrap:nowrap">${!['up to date', ...BUILD_BUSY].includes(b.state) && !b.error ? `<button class="small" data-sbuild1="${esc([b.target, b.variant, b.code].map(x => encodeURIComponent(x)).join(' '))}">Build</button>` : ''}
        <a class="small" href="${href}" target="_blank" title="The build view of ${esc(code)}${base !== 'default' ? ':' + esc(base) : ''} on ${esc(b.target)} (a new tab: this form stays): its builds for studies are listed in its detail">build view ↗</a></td></tr>`;
  };
  return head + `<table class="runs"><tr>${multi ? '<th>code</th>' : ''}${vcol ? '<th>variant</th>' : ''}<th>machine</th>${cols.map(c => `<th>${esc(c)}</th>`).join('')}<th>state</th><th class="num">runs</th><th></th></tr>${bs.map(row).join('')}</table>`
    + (o.problems && o.problems.length ? `<div class="banner warn" style="margin-top:6px">${itemsHtml(o.problems, errHtml, 4)}</div>` : '');
}
async function loadBuilds(build = null) {  // build: [[target, instance]] to build, or [] (all that are not up to date)
  if (!$('#study-form') || !app.runForm) return;
  clearTimeout(app.runBuilds.timer);
  const f = readStudyForm(), body = {name: app.runNew ? null : app.runSel, location: app.runLoc, form: f};
  app.runBuilds.busy = true; updateBuildParts();
  try {
    app.runBuilds.out = await api(build ? '/api/studies/build' : '/api/studies/builds', build ? {...body, only: build.length ? build : null} : body);
    if (build) toast(app.runBuilds.out.requested.length ? `${app.runBuilds.out.requested.length} build${app.runBuilds.out.requested.length > 1 ? 's' : ''} started` : 'Nothing to build');
  } catch (e) { app.runBuilds.out = {error: e.message}; }
  app.runBuilds.busy = false; app.runBuilds.sent = JSON.stringify(f);
  updateBuildParts();
  const busy = (app.runBuilds.out.builds || []).some(b => (b.active || []).length);
  if (busy) app.runBuilds.timer = setTimeout(() => { if ($('#study-form') && ['build', 'script', 'summary'].includes(app.runFormTab)) loadBuilds(); }, 4000);
}
function updateBuildParts() {
  const e = $('#sf-builds'); if (e) e.innerHTML = buildsHtml();
  const p = $('#sf-progs'); if (p) p.innerHTML = progsHtml();
  const s = $('#sf-summary'); if (s && app.runFormTab === 'summary') s.innerHTML = summaryHtml();
  autoPrograms();
}
// several builds (codes, variants): whose programs are shown (the switcher; default the first of the job script shown)
const progsBuild = () => { const f = app.runForm || {}, ids = buildIds(f); return ids.length < 2 ? null : ids.includes(app.runProgs.build) ? app.runProgs.build : (curUnit(f).builds || [])[0] || ids[0]; };
// the build of the run picked in the preview (from tab Build), and whether its programs can be looked at
function pickedBuild() {
  const o = app.runBuilds.out, p = app.runPrev;
  if (!o || !o.builds || !p || !p.pick || !p.runs) return null;
  const r = p.runs.find(x => x.target === p.pick.target && x.slug === p.pick.slug && x.rep === p.pick.rep), want = progsBuild();
  if (!want) return r ? o.builds.find(b => b.target === r.target && b.variant === r.instance) || null : null;
  // (several builds: the one switched to, on the picked run's machine, of its run if it has it)
  const [c, v] = want.split(':'), bs = o.builds.filter(b => (b.code || o.code) === c && (b.base || 'default') === v);
  const here = r ? bs.filter(b => b.target === r.target) : [];
  return here.find(b => r && String(r.instance || '').includes(b.variant)) || here[0] || bs[0] || null;
}
function autoPrograms() {  // (the job script tab: once its build is done, its programs, without a click)
  const b = pickedBuild();
  if (app.runFormTab !== 'script' || !b || !b.ok || app.runProgs.busy || (b.active || []).length) return;
  const key = buildKey(b) + '\u0000' + b.ok.id;
  if (app.runProgs.key !== key) { app.runProgs.key = key; lookPrograms(); }
}
// the programs the build has (on its machine): chips that write {prefix}/bin/app into the job script
function progsHtml() {
  const pb = pickedBuild(), act = pb && (pb.active || [])[0];
  const wait = !pb ? '' : act ? `<div class="meta pulse" style="margin-top:6px">Waiting for the build of this run (${esc(act.state === 'running' ? progText(act.progress) || 'building' : act.state)}, build ${act.id}): its programs then show here.</div>`
    : !pb.ok ? `<div class="meta" style="margin-top:6px">The build of this run is not built yet: <a data-sftab="build">Build</a> it to see its programs here.</div>` : '';
  const ids = buildIds(app.runForm || {}), cur = progsBuild();
  const sw = ids.length > 1 ? `<div class="row" style="margin-top:6px;gap:6px"><span class="meta">the build of</span><span class="segs" style="margin-bottom:0">${ids.map(x => `<a class="${x === cur ? 'on' : ''}" data-sprogb="${esc(x)}" title="the programs of ${esc(x)}">${esc(x)}</a>`).join('')}</span></div>` : '';
  if (wait && !app.runProgs.out) return sw + wait;
  const o = app.runProgs.out;
  const head = sw + `<div class="row" style="margin-top:6px"><button class="small${app.runProgs.busy ? ' busy' : ''}" data-sprogs ${app.runProgs.busy ? 'disabled' : ''} title="Look on the machine what the build has installed (what a study's snapshot takes)">${o ? 'Look again' : 'Programs in the build'}</button>
    <span class="meta">${o && !o.error ? `${esc(o.instance)} on ${esc(o.target)}` : 'what is in {prefix} of the build on the machine: a click writes it into the job script'}</span></div>`;
  if (!o) return head + wait;
  if (o.error) return head + wait + `<div class="banner err" style="margin:6px 0 0">${esc(o.error)}</div>`;
  // (the placeholder in the job script shown: in a run group's, the code's, or the build's when it has several there)
  const u = curUnit(app.runForm || {}), [bc] = (cur || '').split(':');
  const phOf = ph => !cur || u.group === undefined || !u.builds.includes(cur) ? ph : u.builds.filter(x => x.split(':')[0] === bc).length > 1 ? `${cur}.${ph}` : `${bc}.${ph}`;
  const place = p0 => {
    const p = {...p0, ph: phOf(p0.ph)};
    if (!p.exists) return `<div class="meta">${esc(p.of)}: <code>{${p.ph}}</code> is not there yet (<code>${esc(p.path)}</code>): not built yet</div>`;
    if (!p.files) return `<div class="banner warn" style="margin:6px 0 0">${esc(p.of)}: <code>{${p.ph}}</code> is empty (<code>${esc(p.path)}</code>). ${p0.ph === 'prefix'
      ? 'The install step puts nothing there, so a study has nothing to run: let it copy into <code>{prefix}</code> (<code>mkdir -p {prefix}/bin; cp app {prefix}/bin/</code>), or leave it out (then studies run <code>{build}</code>): Configuration → the code → install.' : ''}</div>`;
    return `<div style="margin-top:4px"><span class="meta">${esc(p.of)}, in <code>{${p.ph}}</code>${p.programs.length ? '' : `: ${p.files} files, none executable`}:</span> ${p.programs.map(r => `<code class="phchip" data-ins="{${p.ph}}/${esc(r)}" title="write {${p.ph}}/${esc(r)} into the job script">${esc(r)}</code>`).join(' ')}</div>`;
  };
  const built = o.places.filter(p => p.exists), shown = built.length ? [built[0]] : o.places;
  return head + wait + shown.map(place).join('') + (o.install_step ? '' : '<div class="meta">The code has no install step: a study runs its build directory, <code>{build}</code>.</div>');
}
async function lookPrograms() {
  app.runForm = readStudyForm();
  app.runProgs.busy = true; const box = $('#sf-progs'); if (box) box.innerHTML = progsHtml();
  try { app.runProgs.out = await api('/api/studies/programs', {name: app.runNew ? null : app.runSel, location: app.runLoc, form: app.runForm, pick: app.runPrevPick || (app.runPrev && app.runPrev.pick), build: progsBuild()}); }
  catch (e) { app.runProgs.out = {error: e.message}; }
  app.runProgs.busy = false; const b2 = $('#sf-progs'); if (b2) b2.innerHTML = progsHtml();
}
function insertIntoScript(text) {  // (at the cursor of the job script, else at its end)
  const el = $('[data-s=script]');
  if (!el) return;
  const s = document.activeElement === el || app.runLastField === el ? (el.selectionStart ?? el.value.length) : el.value.length, e = app.runLastField === el ? (el.selectionEnd ?? s) : s;
  el.value = el.value.slice(0, s) + text + el.value.slice(e);
  el.focus(); el.selectionStart = el.selectionEnd = s + text.length;
  el.dispatchEvent(new Event('input', {bubbles: true}));
}
function insertPlaceholder(name, el = app.runLastField) {
  const text = `{${name}}`;
  if (!el || !document.body.contains(el)) {
    try { navigator.clipboard.writeText(text); toast(`${text} copied: paste it where it goes`); } catch { toast(text); }
    return;
  }
  const s = el.selectionStart ?? el.value.length, e = el.selectionEnd ?? s;
  el.value = el.value.slice(0, s) + text + el.value.slice(e);
  el.focus(); el.selectionStart = el.selectionEnd = s + text.length;
  el.dispatchEvent(new Event('input', {bubbles: true}));
}
async function saveStudy(btn) {
  app.runForm = readStudyForm();
  btn.disabled = true; btn.classList.add('busy');
  try {
    const r = app.runNew ? await api('/api/studies', {location: app.runLoc, form: app.runForm, restore: app.runRestore, restore_of: app.runRestoreOf})
      : await api(`/api/study/${encodeURIComponent(app.runSel)}/form`, {form: app.runForm, restore: app.runRestore});
    const created = app.runNew;
    app.runFormDirty = false; app.runFormErr = null; app.runNew = false;
    toast(created ? `Study ${r.name} created: ${r.path.replace(/\/[^/]*$/, '')}` : 'Saved');
    if (created) app.runTab = 'runs';
    if (r.name !== app.runSel) { location.hash = '#/runs/' + r.name; return; }
    await loadStudyForm();
    return loadRun(true);
  } catch (e) { app.runFormErr = e.message; renderRunInnerKeep(); const ed = $('#study-form'); if (ed) ed.scrollIntoView({block: 'start'}); }
}
$('#run-list').addEventListener('click', ev => {
  if (!ev.target.closest('[data-rnew]')) return;
  if (formDirty() && !confirm('Discard the changes you have not saved?')) return;
  startNewStudy(); app.runSel = null; app.runData = null;
  history.replaceState(null, '', '#/runs'); app.lastHash = location.hash;
  renderRun();
});

// the runs: a row per point and repeat, a column per target
function runsTable(d) {
  if (d.trial && !d.runs.length) return `<p class="meta" style="padding:8px">No trial runs ${(d.gone || []).length ? 'of the study as it is now' : 'yet'}: <b>Try…</b> runs the points you choose on the machines you choose (e.g. the smallest point on the cheapest machine), to check that the study runs and its values come back.</p>` + goneHtml(d);
  const every = [...new Set(d.runs.map(r => r.target))], targets = every.filter(t => !app.runOn || t === app.runOn), axes = Object.keys(d.axes);
  const rows = new Map();
  for (const r of d.runs) {
    const k = r.slug + '\u0000' + r.rep;
    if (!rows.has(k)) rows.set(k, {slug: r.slug, rep: r.rep, values: r.values, by: {}});
    rows.get(k).by[r.target] = r;
  }
  const one = d.one_run || [], names = (axes.length ? axes : Object.keys((d.runs[0] || {}).values || {})).filter(n => !one.includes(n));
  for (const row of rows.values()) { const r = Object.values(row.by)[0]; row.npoints = r.npoints; row.subs = r.subs; row.warm = Object.values(row.by).every(x => isWarm(x)); }
  const oneTip = `In one run (What varies): ${one.join(', ')}. Each run goes through all their values, each a point of the results:`;
  return `<table class="runs"><tr><th>${every.length > 1 ? onFilter(d.runs, 'runs') : ''}</th>${names.map(n => `<th>${esc(n)}</th>`).join('')}${one.length ? `<th title="${esc(oneTip)}">points</th>` : ''}${manyReps(d) ? '<th>rep</th>' : ''}${targets.map(t => `<th>${esc(t)}</th>`).join('')}</tr>
    ${[...rows.values()].map(row => `<tr${row.warm ? ` class="warmrow" title="${esc(WARM_TIP)}"` : ''}><td><input type="checkbox" data-pt="${esc(row.slug)}" ${runPoints.has(row.slug) ? 'checked' : ''} title="act on this ${one.length ? 'run' : 'point'} only"></td>
      ${names.map(n => `<td class="vals mono">${esc(row.values[n] === undefined ? '' : valText(row.values[n]))}</td>`).join('')}${one.length ? `<td class="meta" data-sort="${row.npoints || 0}" title="${esc(oneTip + '\n' + (row.subs || []).join('\n'))}" style="white-space:nowrap">${row.npoints || 0} × <span class="mono">${esc(one.join(', '))}</span></td>` : ''}${manyReps(d) ? `<td data-sort="${row.rep}" style="white-space:nowrap">${row.rep}${row.warm ? warmBadge(row) : ''}</td>` : ''}
      ${targets.map(t => runCell(row.by[t], !row.warm)).join('')}</tr>`).join('')}</table>` + goneHtml(d);
}
// the runs kept that are not the study's now (a point, machine or run group it no longer has): apart, each with why
function goneHtml(d) {
  const g = d.gone || [];
  if (!g.length) return '';
  const tw = d.trial ? 'trial ' : '';
  return `<div class="subhead" style="margin-top:14px">Runs no longer in the study (${g.length}) <span class="help">${tw}runs kept of a point, a machine or a run group the study does not have now (it changed since they ran): ${d.trial ? 'their values are in the trial results while they are kept' : 'outdated: not in results.csv (Results, Post-process and Plot: when ticked)'}; click one for its output, its files and ${d.kept ? 'Delete trial data (from this kept trial)' : d.trial ? 'Delete trial data' : 'Delete'}${d.kept ? '' : `. The study as it is now: ${d.trial ? '<b>Try…</b>' : '<b>Run</b>'}`}</span></div>
    <table class="runs gone"><tr><th>machine</th><th>run</th>${g.some(r => r.rep > 1) ? '<th>rep</th>' : ''}<th>state</th><th>why it is not in the study now</th></tr>
    ${g.map(r => `<tr><td>${esc(r.target)}</td><td class="mono" title="${esc(Object.entries(r.values || {}).map(([k, v]) => `${k} = ${valText(v)}`).join('\n'))}">${esc(r.slug)}${r.run.points ? ` <span class="meta">(${r.run.points.length} points)</span>` : ''}${String(r.variant || '').includes('|') ? `<div class="meta">${esc(r.variant.split('|').filter(Boolean).join(' + '))}</div>` : ''}</td>${g.some(x => x.rep > 1) ? `<td>${r.rep}</td>` : ''}${runCell(r)}<td class="meta">${esc(r.gone)}</td></tr>`).join('')}</table>`;
}
// what a run waiting for its builds waits for (waits: of the server): each build, its state (building: how far),
// linked to it in Builds; long: a sentence (the run's view), else short (its cell)
const WAIT_STATE = {queued: 'queued', starting: 'starting', done: 'built: it goes in next', none: 'not requested yet'};
function waitsHtml(ws, long = false) {
  if (!ws || !ws.length) return long ? 'Waiting for its build.' : 'its build';
  const one = w => {
    const st = w.state === 'running' ? progText(w.progress) || 'building' : WAIT_STATE[w.state] || w.state;
    const after = (w.after || []).length ? ` after build${w.after.length > 1 ? 's' : ''} ${w.after.map(i => `<a href="#/build/${i}">${i}</a>`).join(', ')} (a code it needs)` : '';
    return `${ws.length > 1 || long ? `<b>${esc(w.code)}:${esc(w.variant)}</b> ` : ''}${w.id && w.state !== 'none' ? `<a href="#/build/${w.id}" title="Build ${w.id} in the Builds view: its log and progress">build ${w.id}</a> ` : ''}<span class="${w.state === 'running' ? 'run' : ''}">${esc(st)}</span>${after}`;
  };
  const left = ws.filter(w => w.state !== 'done');
  return long ? `Waiting for ${ws.length > 1 ? `its builds (${left.length} of ${ws.length} not done)` : 'its build'}: ${ws.map(one).join(' · ')}.`
    : `waiting for ${left.length ? left.map(one).join(' · ') : ws.map(one).join(' · ')}`;
}
// (a run that ended, its files being copied back: not here yet, its values not taken yet)
const copyingBack = x => !!(x && x.copying && !UNDER_WAY.includes(x.state));
// (a run being submitted: what the submission does now (the snapshot of its build, …), for how long so far)
const submitStep = x => `${x.submitted ? fmtSecs(Date.now() / 1000 - x.submitted) + ' · ' : ''}${x.reason || 'submitting'}…`;
const submitTick = x => x.state === 'submitting' && x.submitted ? ` data-since="${x.submitted}" data-post="${esc((x.reason || 'submitting') + '…')}"` : '';
setInterval(() => document.querySelectorAll('[data-since]').forEach(e => { e.textContent = `${fmtSecs(Date.now() / 1000 - +e.dataset.since)} · ${e.dataset.post}`; }), 1000);
function runCell(r, warm) {  // (warm: a warm-up run marked)
  if (!r) return '<td></td>';
  const x = r.run;
  if (!x) return `<td>${r.problem ? `${badge('problem')}<span class="bad" title="${esc(r.problem)}">${errHtml(r.problem)}</span>` : `${badge('new')}${r.node_hours ? ` <span class="meta">${fmtH(r.node_hours)} nh</span>` : ''}`}</td>`;
  const info = copyingBack(x) ? `copying its files back… (${fmtSecs(Date.now() / 1000 - x.copying)})`
    : x.state === 'running' ? (x.started ? fmtSecs(Date.now() / 1000 - x.started) : '') + (x.nodelist ? ' · ' + x.nodelist : '')
    : x.state === 'submitting' ? submitStep(x)
    : x.state === 'pending' ? (x.reason || '') + (x.est_start ? ` · start ~${String(x.est_start).replace('T', ' ').slice(0, 16)}` : '')
    : x.state === 'completed' ? fmtSecs(x.elapsed) + (x.node_hours ? ` · ${fmtH(x.node_hours)} nh` : '')
    : x.state === 'waiting' ? null : x.error || (x.exit_code != null ? `exit ${esc(String(x.exit_code).split(":")[0])}` : '');
  const metrics = Object.entries(x.metrics || {}).map(([k, v]) => `${k}=${typeof v === 'number' ? +v.toPrecision(5) : v}`).join(' ');
  const old = (x.outdated || []).length ? ' ' + oldBadge(x.id, x.outdated) : '';
  return `<td class="rc${app.runPick === x.id ? ' sel' : ''}" data-rid="${x.id}" title="run ${x.id}${x.attempt > 1 ? `, attempt ${x.attempt}` : ''}${x.job ? `, job ${x.job}` : ''}: click for its output">${badge(x.state)}${warm ? warmBadge(r) : ''}${old}
    ${info === null ? `<span class="why waits">${waitsHtml(x.waits)}</span>` : `<span class="${copyingBack(x) || x.state === 'submitting' ? 'why pulse' : RUN_FAILED.includes(x.state) ? 'bad' : 'why'}" title="${esc(info)}"${submitTick(x)}>${esc(info)}</span>`}${metrics ? `<span class="why mono">${esc(metrics)}</span>` : ''}${(x.problems || []).length && !(RUN_FAILED.includes(x.state) && x.error) ? `<span class="bad">${esc(x.problems.join('; '))}</span>` : ''}</td>`;
}
// the tabs Runs and Builds: their machine select is the study's "on" (what the actions act on: they show that)
function onFilter(items, what) {
  const counts = {};
  for (const x of items) counts[x.target] = (counts[x.target] || 0) + 1;
  return targetFilter(`data-onfilter title="show the ${what} of one machine only; Build, Run and the others then act on it only (as on beside them)"`, counts, app.runOn, 'machine');
}
// a target column's header: a select of the targets (with how many runs each), showing only the runs of one
function targetFilter(attr, counts, cur, label) {
  const ts = Object.keys(counts), all = ts.reduce((a, t) => a + counts[t], 0);
  if (ts.length < 2) return label;
  return `<select ${attr} class="tfilter" aria-label="${esc(label)}"${attr.includes('title=') ? '' : ` title="show the runs of one ${esc(label)} only"`}>
    <option value="">${esc(label)}: all (${all})</option>${ts.map(t => `<option value="${esc(t)}" ${t === cur ? 'selected' : ''}>${esc(t)} (${counts[t]})</option>`).join('')}</select>`;
}
// the results: the ended runs with their metrics (what the results table holds): completed, and those that did not
// complete with what they have (their state beside the repeat); a value missing: -
function resultsTable(d) {
  const ended = [...d.runs, ...(d.gone || [])].flatMap(pointsOf).filter(r => r.run && RUN_ENDED.includes(r.run.state)), warmup = hasWarm(d);
  const nOld = d.trial ? 0 : ended.filter(r => oldWhy(r).length).length;  // (real runs not as they would run now: unless ticked, not)
  const all = d.trial || app.runOld ? ended : ended.filter(r => !oldWhy(r).length);
  const inRes = all.filter(r => r.in !== false && repsOk(r, warmup)), out = all.filter(r => r.in === false).length;
  const counts = {};
  for (const r of inRes) counts[r.target] = (counts[r.target] || 0) + 1;
  const on = counts[app.runResTarget] ? app.runResTarget : '', done = on ? inRes.filter(r => r.target === on) : inRes;
  const dl = (d.downloads || []).map(n => `<a href="/api/study/${encodeURIComponent(d.name)}/download/${n}${d.kept ? `?trial=kept:${d.kept}` : d.trial ? '?trial=1' : ''}" download><button class="small" tabindex="-1">Download ${n}</button></a>`).join(' ');
  const head = `<div class="row" style="margin:8px 0">${dl || '<span class="meta">no results.csv yet</span>'}<span style="margin-left:auto" class="row">${oldHtml(nOld)}${warmup ? repsHtml(warmup) : ''}</span>${out ? `<span class="meta">${out} completed run${out > 1 ? 's' : ''} left out (Post-process → Runs)</span>` : ''}</div>`;
  if (!done.length) return head + `<p class="meta" style="padding:8px">${all.length ? (all.some(r => r.in !== false) ? `None ${repsText().replace(/^without/, 'with')}: see the boxes above.` : 'Every completed run is left out (Post-process → Runs).') : nOld ? 'No current completed runs: those there are outdated (tick them above).' : 'No completed runs yet.'}</p>`;
  const names = Object.keys(d.axes).length ? Object.keys(d.axes) : Object.keys(done[0].values);
  const metrics = [...new Set([...d.metrics, ...inRes.flatMap(r => Object.keys(r.run.metrics || {}))])];
  return head + `<table class="runs"><tr><th>${targetFilter('data-resfilter', counts, on, 'target')}</th>${names.map(n => `<th>${esc(n)}</th>`).join('')}<th>rep</th><th class="num">elapsed</th><th class="num">node-h</th>${metrics.map(m => `<th class="num" title="${esc(m)}">${esc(colName(m))}${unitOf(m) ? `<br><span class="meta">${esc(unitOf(m))}</span>` : ''}</th>`).join('')}</tr>
    ${done.map(r => `<tr><td>${esc(r.target)}</td>${names.map(n => `<td class="mono">${esc(r.values[n] === undefined ? '' : valText(r.values[n]))}</td>`).join('')}<td data-sort="${r.rep}" style="white-space:nowrap">${r.rep}${warmBadge(r)}${oldWhy(r).length ? ' ' + oldBadge(r.run.id, oldWhy(r)) : ''}${r.run.state !== 'completed' ? ' ' + badge(r.run.state) : ''}</td>
      <td class="num">${fmtSecs(r.run.elapsed) || '-'}</td><td class="num">${r.run.node_hours == null ? '-' : fmtH(r.run.node_hours)}</td>${metrics.map(m => `${(v => v === undefined || v === null || v === '' ? `<td class="num meta" title="${esc(missingWhy(r, m))}">-</td>` : `<td class="num mono">${esc(v)}</td>`)(r.run.metrics[m])}`).join('')}</tr>`).join('')}</table>
    <p class="meta" style="padding:6px 8px">The ${d.trial ? 'trial runs\' ' : ''}results are in ${esc(d.results)}/: <code>results.csv</code> (rewritten as runs finish) and <code>files/</code> (the files kept whole).</p>`;
}
// why a value of a row of the results is missing: its problem (Post-process could not take it), the run's state
// a column's name without its unit (a name in several units: NAME [UNIT], its unit shown below it)
const colName = m => (u => u && m.endsWith(` [${u}]`) ? m.slice(0, -u.length - 3) : m)(unitOf(m));
function missingWhy(r, m) {
  m = colName(m);
  const pr = (r.run.problems || []).find(x => String(x).startsWith(m + ':'));
  return pr ? String(pr) : r.run.state !== 'completed' ? `no ${m}: the run ${r.run.state}` : `no ${m}`;
}
// A run of the plan as the rows of the results: itself, or (values in one run) one per point, with its values and metrics
const pointsOf = r => r.run && r.run.points ? r.run.points.map(p => ({...r, slug: p.slug, values: {...r.values, ...p.values, ...(p.computed || {})}, in: p.in,
  run: {...r.run, metrics: p.metrics || {}, problems: p.problems || []}})) : [r];
// a run of the plan by its id: one of the study's now, or one no longer in it (d.gone)
const runById = (d, id) => d ? [...(d.runs || []), ...(d.gone || [])].find(x => x.run && x.run.id === id) : undefined;
function runLogHtml(d) {
  const r = runById(d, app.runPick);
  if (!r) return '';
  const x = r.run, L = app.runLog || {};
  return `<div style="margin-top:12px"><div class="row"><b>${esc(r.target)} · ${esc(r.slug)}${manyReps(d) ? ' · rep ' + r.rep : ''}</b>${warmBadge(r)}${badge(x.state)}${copyingBack(x) ? ` <span class="badge ${cls('running')} pulse" title="it ended: its files are being copied back (its values are taken then)">copying back</span>` : ''}
      <span class="meta">run ${x.id}${x.attempt > 1 ? ` (attempt ${x.attempt})` : ''}${x.job ? ` · job ${esc(x.job)}` : ''}${x.nodelist ? ` · ${esc(x.nodelist)}` : ''}${x.nnodes ? ` · ${x.nnodes} node${x.nnodes > 1 ? 's' : ''}` : ''}${x.exit_code != null ? ` · exit ${esc(String(x.exit_code).split(":")[0])}` : ''}${x.elapsed ? ` · ${fmtSecs(x.elapsed)}` : ''}${x.settings && d.versions && d.versions.ids[x.settings] ? ` · ${versionRef({kind: 'studies', key: d.name, shown: d.name, n: d.versions.ids[x.settings], now: d.versions.now}, 'study')}` : ''}${x.error && !RUN_FAILED.includes(x.state) ? ' · ' + esc(x.error) : ''}</span>
      <span style="margin-left:auto" class="row">${(busy => `${r.gone && d.kept ? '' : r.gone ? `<button class="small" data-run="cancel1" ${UNDER_WAY.includes(x.state) ? '' : 'disabled'} title="${UNDER_WAY.includes(x.state) ? 'Cancel this run' : 'It is not under way'}">Cancel</button>` : d.kept ? `<button class="small" data-run="again1" title="Try this run again as a trial run of the trial now: with the study as it is now (the trial now is kept first, if it replaces a run of it)">Try again</button>` : `<button class="small" data-run="cancel1" ${UNDER_WAY.includes(x.state) ? '' : 'disabled'} title="${UNDER_WAY.includes(x.state) ? `Cancel this ${d.trial ? 'trial ' : ''}run (scancel; the shell launcher: skips it)` : 'It is not under way'}">Cancel</button>
        <button class="small" data-run="again1" ${busy ? 'disabled' : ''} title="${busy ? (copyingBack(x) ? 'Its files are being copied back: a moment' : 'It is under way: Cancel it first') : d.trial ? 'Submit this trial run again: the new run replaces its data (the files copied back, its values in the results)' : 'Run it once more: a new run of its point (of its points the study has), the next repeat; this one stays as it ran'}">${d.trial ? 'Try again' : 'Run again'}</button>`}
        <button class="small" data-run="move1" ${busy ? 'disabled' : ''} title="${busy ? (copyingBack(x) ? 'Its files are being copied back: a moment' : 'It is under way: Cancel it first') : d.trial ? `Make it a real run: the next repeat of its point in the real runs, in the results; ${d.kept ? 'its files copied back move along (its directory on the machine is the trial\'s now)' : 'its directory on the machine and its files copied back move along'} (asks first)` : 'Make it a trial run of the trial now: out of the results, the first repeat of its point free in the trial; its directory on the machine and its files copied back move along (asks first)'}">${d.trial ? 'Make real run' : 'Make trial run'}</button>
        <button class="small" data-run="reset1" ${busy ? 'disabled' : ''} title="${busy ? (copyingBack(x) ? 'Its files are being copied back: a moment' : 'It is under way: Cancel it first') : d.kept ? `Delete this run from kept trial ${d.kept}: its files copied back here and its values (the trial now and the other kept trials keep theirs)` : d.trial ? 'Delete the trial data of this run: its directory on the machine, its files copied back, its row in the trial results and its state (asks first); the point is new again in the trials' : 'Delete this run: its directory on the machine, its files copied back, its row in the results and its state go (asks first); the other runs of its point stay'}">${d.trial ? 'Delete trial data' : 'Delete'}</button>`)(UNDER_WAY.includes(x.state) || copyingBack(x))}
        <button class="small" data-run="closelog">✕</button></span></div>
    ${copyingBack(x) ? `<div class="banner info" style="margin:6px 0">It ended ${ago(x.finished || x.copying)}: its files are being copied back (since ${fmtSecs(Date.now() / 1000 - x.copying)}), its values taken then. Until they are here: as they are on the machine.</div>` : ''}
    ${r.gone ? `<div class="banner warn" style="margin:4px 0">No longer in the study: ${esc(r.gone)}. It stays as it ran (its output, its files${d.trial ? ', its values in the trial results' : ''}) until ${d.trial ? 'Delete trial data' : 'Delete'}; it cannot be ${d.trial ? 'tried' : 'run'} again as it is.</div>` : ''}
    ${x.state === 'waiting' ? `<div class="banner warn waits" style="margin:6px 0">${waitsHtml(x.waits, true)}${x.reason ? ` <span class="meta">(${esc(x.reason)})</span>` : ''}</div>` : ''}
    ${x.state === 'submitting' ? `<div class="banner info pulse" style="margin:6px 0">Submitting: <span${submitTick(x)}>${esc(submitStep(x))}</span></div>` : ''}
    <div class="meta mono">${esc(x.run_dir || '')}${r.instance ? ' · ' + esc(r.instance) : ''}</div>
    ${runSourceHtml(r, L.source)}
    ${RUN_FAILED.includes(x.state) && x.error ? `<div class="banner err" style="margin-top:6px">${esc(x.error).replace(/\(in ([^()]+)\)$/, (a, f) => `(in <a href="#" data-logtab="${f}">${f}</a>)`)}</div>` : ''}
    ${RUN_FAILED.includes(x.state) && (x.problems || []).length ? `<div class="meta">values not taken (it failed): ${esc(x.problems.join('; '))}</div>` : ''}
    ${L.error ? `<div class="banner err">${esc(L.error)}</div>` : app.runLog ? runLogFilesHtml(x, L) : '<p class="meta pulse">loading…</p>'}</div>`;
}
// what to source on the machine for a run's environment as its job had it (in a shell of one's own: a login node or
// an allocation); a uenv it ran in: started first
function runSourceHtml(r, src) {
  if (!src || !src.lines) return '';
  const text = src.lines.join('\n'), m = esc(String(r.target || '').split(/[%@]/)[0]);
  return `<div class="runsrc" style="margin-top:6px"><div class="meta">Its environment, as its job had it before the launch: source it on ${m} (a login node, or your own allocation; it runs nothing)</div>
    ${src.uenv ? `<div class="row" style="margin:3px 0"><span class="meta">1. it ran in a uenv: start it first</span> <code>${esc(src.uenv)}</code> <button class="small" data-copy="${esc(src.uenv)}" title="Copy: run it first (it opens a shell in the uenv)">Copy</button></div>` : ''}
    <div class="row" style="margin:3px 0;align-items:flex-start">${src.uenv ? '<span class="meta">2.</span> ' : ''}<pre class="log" data-lang="sh" data-bare style="margin:0;padding:4px 8px;flex:1;white-space:pre-wrap;word-break:break-all">${esc(text)}</pre><button class="small" data-copy="${esc(text)}" title="Copy, to paste into your shell on ${m}">Copy</button></div>
    ${src.shared_dir ? `<div class="meta">its shared directory (<code>{shared_dir}</code>, <code>$SHIPYARD_SHARED_DIR</code>): ${pathCopy(src.shared_dir, 'the shared directory')}</div>` : ''}
    <div class="meta">then e.g. <code>ldd</code> the program; <code>$SHIPYARD_LAUNCH</code> is what the job ran in its directory (<code>bash job.sh</code>: the launch is in its <code>job.sh</code>)</div></div>`;
}
// A run's files, browsed (below its tabs): one directory at a time, copied back, on the machine or its shared
// directory; a file opened is a tab of its own (@b:WHERE:PATH): its end (or its start) in the log view, below
const BR_WHERE = {local: 'copied back', machine: 'on the machine', shared: 'shared directory'};
const BR_WHY = {local: 'the files copied back (here)', machine: "the run's directory on the machine (all it wrote, also what was not copied back)", shared: 'its shared directory on the machine ({shared_dir}: shared with other runs of the study, never copied back)'};
const brKey = (w, p) => `@b:${w}:${p}`;
const brOf = k => { const m = /^@b:(\w+):([\s\S]*)$/.exec(k || ''); return m ? {where: m[1], path: m[2]} : null; };
// the tabs stdout and stderr: shortcuts to the file of that name in Files (copied back, or on the machine while it is
// not: as the log has it), with all it has there; none (null) while the run has no directory yet
const isStd = t => t === 'stdout' || t === 'stderr';
const stdKey = (L, t) => isStd(t) && L && L.more ? brKey(L.more.where === 'copied back' ? 'local' : 'machine', t) : null;
const shownKey = () => { const r = runById(app.runData, app.runPick), t = r && app.runLog ? runLogTabOf(r.run, app.runLog) : app.runLogTab; return brOf(t) ? t : stdKey(app.runLog, t); };
function brState() {
  if (!app.runBr || app.runBr.run !== app.runPick) app.runBr = {run: app.runPick, where: null, dir: '', q: '', deep: false, data: null, busy: false, err: null, files: {}, tabs: []};
  return app.runBr;
}
async function brList() {
  const B = brState(), q = B.q.trim();
  B.busy = true;
  try {
    const d = await api(`/api/run/${B.run}/ls?${new URLSearchParams({dir: B.dir, ...(B.where ? {where: B.where} : {}), ...(B.deep && q ? {q, deep: '1'} : {})})}`);
    if (app.runBr === B) Object.assign(B, {data: d, where: d.where, dir: d.dir, err: null});
  } catch (e) { if (app.runBr === B) B.err = e.message; }
  finally { B.busy = false; }
}
async function brLoadFile(k, opts = {}) {
  const B = brState(), o = brOf(k), f = B.files[k] = Object.assign(B.files[k] || {bytes: 20000, start: false}, opts);
  f.busy = true;
  try { const x = await api(`/api/run/${B.run}/file?${new URLSearchParams({where: o.where, path: o.path, bytes: f.bytes, ...(f.start ? {from: 'start'} : {})})}`); Object.assign(f, {text: undefined, binary: false, kind: ''}, x, {err: null}); }
  catch (e) { f.err = e.message; }
  finally { f.busy = false; }
}
async function brRefresh() {  // (a run under way: the directory shown and the file open, anew; the server keeps a listing 10 s)
  const r = runById(app.runData, app.runPick);
  if (!r || !(UNDER_WAY.includes(r.run.state) || copyingBack(r.run))) return;
  if (app.runLogTab === FILES_TAB && !(app.runBr.deep && app.runBr.q.trim())) await brList();
  const k = shownKey(), o = brOf(k);
  if (o && o.where !== 'local' && (app.runBr.tabs.includes(k) || isStd(o.path)) && app.runBr.files[k] && !app.runBr.files[k].start) await brLoadFile(k);
}
function brPanelHtml(x) {  // (the tab Files)
  const B = brState();
  const d = B.data;
  if (!d) return `<div class="brpanel">${B.err ? `<div class="banner err" style="margin:0">${esc(B.err)}</div>` : '<p class="meta pulse" style="margin:0">listing…</p>'}</div>`;
  const parts = d.dir ? d.dir.split('/') : [], top = d.root.split('/').filter(Boolean).pop() || d.root;
  const path = [`<a data-brdir="" title="${esc(d.root)}">${esc(top)}</a>`, ...parts.map((p, i) => `<a data-brdir="${esc(parts.slice(0, i + 1).join('/'))}">${esc(p)}</a>`)].join(' / ') + ' /';
  return `<div class="brpanel"><div class="brbar">${d.wheres.length > 1 ? d.wheres.map(w => `<button class="small${w === d.where ? ' on' : ''}" data-brwhere="${w}" title="${esc(BR_WHY[w])}">${BR_WHERE[w]}</button>`).join('') : `<span class="meta" title="${esc(BR_WHY[d.where])}">${BR_WHERE[d.where]}:</span>`}
      <span class="brpath">${path}</span>${B.busy ? ' <span class="meta pulse">…</span>' : ''}
      <span style="margin-left:auto" class="row"><input type="text" id="br-q" value="${esc(B.q)}" placeholder="filter names" spellcheck="false" style="width:180px" title="the names of this directory that have this in them (below too: of all below it)">
      <label class="meta" title="search the directories below too (the first ${500} names found)"><input type="checkbox" id="br-deep" ${B.deep ? 'checked' : ''}> below too</label>
      <button class="small" data-brref title="List it anew">⟳</button></span></div>
    <div class="brfull">${pathCopy(d.root.replace(/\/+$/, '') + (d.dir ? '/' + d.dir : ''), `the directory (${BR_WHERE[d.where]}${d.where === 'local' ? ', on this computer' : ''})`)}</div>
    ${B.err ? `<div class="banner err" style="margin:4px 0">${esc(B.err)}</div>` : ''}<div class="brlist" id="br-list" data-keep="br:${B.run}:${esc(d.where)}:${esc(d.dir)}">${brListHtml()}</div></div>`;  // (where it was scrolled to: kept as it is listed anew)
}
function brListHtml() {
  const B = app.runBr, d = B && B.data;
  if (!d) return '';
  const q = B.q.trim(), deep = B.deep && q;
  if (deep && d.q !== q) return '<p class="meta pulse" style="margin:4px">searching…</p>';
  if (!deep && d.q) return '<p class="meta pulse" style="margin:4px">listing…</p>';
  const es = deep ? d.entries : d.entries.filter(e => !q || e.name.toLowerCase().includes(q.toLowerCase()));
  if (!es.length) return `<p class="meta" style="margin:4px">${q ? `No name ${deep ? 'below it ' : ''}has “${esc(q)}” in it.` : '(empty)'}</p>`;
  const open = brOf(app.runLogTab), at = p => (d.dir ? d.dir + '/' : '') + p;
  // (sortable by its headers, as the other tables: by size the files by theirs, the directories together by their entries (a text: after the files, the other way before), when changed by the time)
  return `<table id="br-table"><tr><th>name</th><th class="num">size</th><th>changed</th><th></th></tr>${es.map(e => { const p = at(e.name);
    return e.dir ? `<tr data-brdir="${esc(p)}" title="${esc(p)}/"><td class="mono" data-sort="${esc(e.name)}">▸ ${esc(e.name)}/</td><td class="num meta" data-sort="${e.n == null ? '' : `${e.n} entries`}">${e.n == null ? '' : `${e.n} entr${e.n === 1 ? 'y' : 'ies'}`}</td><td class="meta" data-sort="${e.mtime ?? ''}">${esc(fmtWhen(e.mtime))}</td><td>${brTags(d.where, e)}</td></tr>`
      : `<tr data-bropen="${esc(p)}" class="${open && open.where === d.where && open.path === p ? 'on' : ''}" title="${esc(p)}: open it"><td class="mono" data-sort="${esc(e.name)}">${esc(e.name)}</td><td class="num meta" data-sort="${e.size ?? ''}">${e.size == null ? '' : fmtSize(e.size)}</td><td class="meta" data-sort="${e.mtime ?? ''}">${esc(fmtWhen(e.mtime))}</td><td>${brTags(d.where, e)}${e.local === false ? ' <span class="meta" title="not copied back: only in its directory on the machine">machine only</span>' : ''}</td></tr>`; }).join('')}</table>${d.cut ? `<p class="meta" style="margin:4px">${deep ? `the first ${es.length} found` : `the first ${es.length} entries`}: ${deep ? 'more have it in their name' : 'there are more (filter, or search below)'}</p>` : ''}`;
}
const fmtSize = n => n < 1024 ? `${n} B` : fmtBytes(n);
// its marks, as the tabs have them: shared (a file of the shared directory), output (an output file of the study)
const brTags = (where, e) => (where === 'shared' ? `<span class="shared" title="${esc(BR_WHY.shared)}">shared</span>` : '')
  + (e && e.output ? `<span class="shared outtag" title="${esc(`the output file ${e.output} of the study (Settings → Output: ${e.output_path})`)}">output</span>` : '')
  + (e && e.here ? `<span class="shared heretag" title="${e.here === 'made' ? (e.dir ? 'nothing in it was copied back by shipyard: made here, after the run (by a script of yours …)' : 'not copied back by shipyard: made here, after the run (by a script of yours …); not on the machine') : 'copied back by shipyard, changed here since'}">${e.here === 'made' ? 'made here' : 'changed here'}</span>` : '');
function brFileHtml(k) {
  const B = app.runBr, o = brOf(k), f = B && B.files[k];
  if (!f || (f.busy && f.text === undefined && !f.binary)) return '<p class="meta pulse">loading…</p>';
  if (f.err) return `<div class="banner err">${esc(f.err)}</div>`;
  const dl = o.where === 'local' ? `<a href="/api/run/${B.run}/download?${new URLSearchParams({path: o.path})}" download><button class="small" tabindex="-1">Download</button></a>` : '';
  const shown = f.text === undefined ? 0 : new Blob([f.text]).size;
  const head = `<div class="row meta" style="margin-bottom:4px"><code>${esc(o.path)}</code> · ${BR_WHERE[o.where]} · ${fmtSize(f.size)}${f.cut ? ` · ${f.start ? 'its start' : 'its end'} shown (${fmtSize(Math.min(shown, f.size))})` : ''}
    ${f.cut ? `<button class="small" data-brfrom="${f.start ? 'end' : 'start'}">${f.start ? 'the end' : 'the start'}</button>${f.bytes < 4000000 ? `<button class="small" data-brmore title="4 times as much">more</button>` : ''}` : ''}${f.busy ? ' <span class="pulse">…</span>' : ''}${dl}</div>`;
  if (f.binary) return head + `<p class="meta">Not text${f.kind ? `: ${esc(f.kind)}` : ''}.${o.where === 'local' ? '' : ' Download: only the files copied back.'}</p>`;
  const caps = o.where === 'shared' ? [] : capsOf(app.runLog, o.path), at = `style="max-height:50vh" data-keep="log:${B.run}:${esc(k)}"`;
  if (caps.length) return head + (f.text ? captureView(f.text, caps, at) : captureHead(caps) + '<p class="meta">(empty)</p>');
  return head + (f.text ? logView(f.text, at) : '<p class="meta">(empty)</p>');
}
// stdout, stderr: as opened from Files (loaded then, once; till then the log's end); '' while the run has no directory
function stdView(tab, L) {
  const k = stdKey(L, tab), B = brState();
  if (!k) return '';
  const f = B.files[k];
  if (!f) { B.files[k] = {bytes: 20000, start: false}; brLoadFile(k).then(() => { if (app.runBr === B) renderRun(); }); }
  if (f && (f.text !== undefined || f.binary || f.err)) return brFileHtml(k);
  return '';  // (loading: the log's text meanwhile)
}
// The tabs: stdout, stderr, the files opened from Files (each with ✕; the one a failed run's reason is in opened at first)
function runLogFilesHtml(x, L) {
  const tab = runLogTabOf(x, L), files = L.files || [], m = RUN_FAILED.includes(x.state) && /\(in (.+)\)$/.exec(x.error || '');
  const text = tab === 'stdout' || tab === 'stderr' ? L[tab] : L.file === tab ? L.text : null, B = brState();
  const nAll = files.length + ((L.more || {}).over || 0) + ((L.more || {}).other || 0);
  const reasonIn = k => m && brOf(k) && brOf(k).where === 'local' && brOf(k).path === m[1];  // (where the reason it failed is)
  const tabA = (name, label, title, pre = '') => `<a href="#" class="${name === tab ? 'on' : ''}${reasonIn(name) ? ' bad' : ''}" data-logtab="${esc(name)}" title="${esc(title)}">${pre}${esc(label)}</a>`;
  return `<div class="tabs" style="flex-wrap:wrap">${tabA('stdout', 'stdout' + (L.stdout ? '' : ' (empty)'), "the run's standard output")}${tabA('stderr', 'stderr' + (L.stderr ? '' : ' (empty)'), "the run's standard error")}
      ${B.tabs.map(k => { const o = brOf(k);
          return tabA(k, o.path, `${o.path}: ${BR_WHY[o.where]}${reasonIn(k) ? ': where the reason it failed is' : ''}`, (o.where === 'machine' ? `<span class="shared" title="${esc(BR_WHY.machine)}">machine</span>` : '') + brTags(o.where, B.files[k])) + `<span class="brx" data-brclose="${esc(k)}" title="Close this tab">✕</span>`; }).join('')}
      ${tabA(FILES_TAB, `Files${nAll ? ` (${nAll})` : ''}`, "Browse the run's files: copied back, in its directory on the machine, its shared directory; a file opened is a tab of its own")}</div>
    ${!files.length && RUN_FAILED.concat(['completed']).includes(x.state) && !copyingBack(x) ? `<p class="meta">No other files${x.state === 'completed' || RUN_FAILED.includes(x.state) ? ' copied back: the study\'s collect names the files to copy back; the others stay in its directory on the machine' : ''}.</p>` : ''}
    ${tab === FILES_TAB ? brPanelHtml(x) : brOf(tab) ? brFileHtml(tab) : stdView(tab, L) || (text == null ? '<p class="meta pulse">loading…</p>' : text ? (L.cut && L.file === tab ? '<p class="meta">its end only</p>' : '') + logView(text, `style="max-height:50vh" data-keep="log:${x.id}:${esc(tab)}"`) : '<p class="meta">(empty)</p>')}`;
}
$('#run-view').addEventListener('input', ev => {
  if ((ev.target.id === 'br-q' || ev.target.id === 'br-deep') && app.runBr) {  // (the names shown: at once in the directory; below too: asked, after a pause)
    if (ev.target.id === 'br-q') app.runBr.q = ev.target.value; else app.runBr.deep = ev.target.checked;
    const show = () => { const l = $('#br-list'); if (l) l.innerHTML = brListHtml(); };
    show();
    clearTimeout(app.runBr.timer);
    if (app.runBr.deep && app.runBr.q.trim() || ev.target.id === 'br-deep' || (app.runBr.data && app.runBr.data.q)) { const B = app.runBr; B.timer = setTimeout(async () => { await brList(); if (app.runBr === B) show(); }, 400); }
    return;
  }
  if (ev.target.id === 'sf-trytext') { runTry.text = ev.target.value; return; }
  if (ev.target.id === 'sf-tryfile') { runTry.file = ev.target.value; return; }
  if (ev.target.closest('.notform')) return;
  if (!ev.target.closest('#study-form')) return;
  if (/^scaling\.(counts|size)$/.test(ev.target.dataset.s || '')) markScaling(ev.target);
  if (ev.target.closest('[data-srow="outputs"]')) scheduleOutMatches();
  if (ev.target.dataset.s === 'build_target' || ev.target.dataset.btcode) {  // (other targets: other builds, their state)
    clearTimeout(app.runBuilds.timer); app.runBuilds.timer = setTimeout(() => { if ($('#study-form') && app.runFormTab === 'build') loadBuilds(); }, 700); }
  if (!app.runFormDirty) { app.runFormDirty = true; const h = $('#study-form h3'); if (h && !h.nextElementSibling.matches('.meta')) h.insertAdjacentHTML('afterend', '<span class="meta">changed</span>'); }
  for (const id of ['#sf-count', '#sf-rcount']) { const c = $(id); if (c) c.innerHTML = pointCount(readStudyForm()); }
  const up = ev.target.closest('[data-upatches]');
  if (up) up.querySelector('summary').textContent = [...up.querySelectorAll('[data-upatch]:checked')].map(x => x.value).join(', ') || 'choose…';
  const mv = ev.target.closest('[data-mvals]');
  if (mv) mv.querySelector('summary').textContent = [...mv.querySelectorAll('[data-mv]:checked')].map(x => x.value).join(', ') || 'choose…';
  const cps = document.querySelectorAll('[data-callprev]'), uws = document.querySelectorAll('[data-usewarn]');
  if (cps.length || uws.length) {
    const ff = readStudyForm(), us = ff.uses.filter(u => u.as === 'script');
    cps.forEach((e, i) => { if (us[i]) e.innerHTML = callPreviewHtml(us[i], ff); });
    uws.forEach((e, i) => { if (ff.uses[i]) e.innerHTML = useWarnHtml(ff.uses[i]); });
  }
  const ff2 = document.querySelector('[data-upatchlines]') && readStudyForm();
  if (ff2) document.querySelectorAll('#study-form [data-srow="uses"]').forEach((r, i) => { const e = r.querySelector('[data-upatchlines]'); if (e && ff2.uses[i]) e.innerHTML = usePatchLinesHtml(ff2.uses[i]); });
  updateFormTabs();
  schedulePreview();
});
$('#run-view').addEventListener('focusin', ev => {
  const t = ev.target;
  if (t.closest('#study-form') && !t.closest('#sf-ph') && (t.tagName === 'TEXTAREA' || (t.tagName === 'INPUT' && t.type === 'text'))) app.runLastField = t;
});
$('#run-view').addEventListener('mousedown', ev => { if (ev.target.closest('[data-ph]')) ev.preventDefault(); });  // (the field keeps its cursor)
$('#run-view').addEventListener('change', ev => {
  const t = ev.target;
  if (t.matches('[data-resfilter]')) { app.runResTarget = t.value; return renderRun(); }
  if (t.matches('[data-runold]')) {  // (the outdated runs too, or not)
    app.runOld = t.checked;
    if (app.runTab === 'process') return loadPostPreview();
    return app.runTab === 'plot' ? rerenderPlot() : renderRun();
  }
  if (t.matches('[data-reps]')) {  // (warm-up and/or repeat runs: at least one)
    app.runReps = {...repsNow(), [t.dataset.reps]: t.checked};
    if (!app.runReps.warm && !app.runReps.rep) app.runReps[t.dataset.reps === 'warm' ? 'rep' : 'warm'] = true;
    if (!repsDirty()) app.runReps = null;
    if (app.runTab === 'process') return loadPostPreview();
    return app.runTab === 'plot' ? rerenderPlot() : renderRun();
  }
  if (t.id === 'sf-pick') {
    const [target, slug, rep] = t.value.split(' ').map(decodeURIComponent);
    app.runPrevPick = {target, slug, rep: +rep}; app.runTest = null;
    return loadPreview();
  }
  if (t.id === 'sf-tryfile') { runTry.file = t.value; return; }
  if (t.matches('[data-omrun], [data-shsel]')) return;  // (the Output tab's run looked at, shared directories ticked: not the form)
  if (t.id === 'sf-trysrc') { runTry.src = t.value; runTry.out = null; app.runForm = readStudyForm(); return renderRunInnerKeep(); }
  if (t.closest('#study-form')) {
    app.runFormDirty = true;
    if (t.matches('[data-jm]')) {  // (a machine to a job script: out of the one that had it; unticked: to job script 1)
      app.runForm = readStudyForm();
      const k = +t.dataset.job, m = t.dataset.jm;
      app.runForm.jobs.forEach((j, i) => { if (i + 1 !== k || !t.checked) j.machines = j.machines.filter(x => x !== m); });
      if (k && t.checked) app.runForm.jobs[k - 1].machines.push(m);
      app.jobPickOpen = k;
      renderRunInnerKeep(); schedulePreview();
      return;
    }
    if (t.matches('[data-srow=axes] [data-r=one_run], [data-srow=axes] [data-r=zip]')) {  // (paired values: in one run together)
      const i = [...document.querySelectorAll('#study-form [data-srow=axes]')].indexOf(t.closest('[data-srow=axes]'));
      const untouched = app.runForm && app.runForm.script === app.runForm._tmpl;  // (the example as it was: it follows)
      app.runForm = readStudyForm();
      const a = app.runForm.axes[i], on = t.matches('[data-r=one_run]') ? a.one_run : app.runForm.axes.some(x => x !== a && x.zip && x.zip === a.zip && x.one_run) || a.one_run;
      if (a.zip) app.runForm.axes.forEach(x => { if (x.zip === a.zip) x.one_run = on; });
      if (untouched && app.runForm.script === app.runForm._tmpl) app.runForm.script = app.runForm._tmpl = scriptTemplate(app.runForm);
      renderRunInnerKeep(); schedulePreview();
      return;
    }
    if (t.matches('[data-s=code], [data-sl=codes], [data-sl^="variants:"], [data-tg], [data-s="scaling.kind"], [data-s="scaling.over"], [data-srow=axes] [data-r=name], [data-sl=variants], [data-srow=uses] select, [data-srow=extract] [data-r=how], [data-s="profile.tool"], [data-j="profile.tool"], [data-srow=outputs] input, [data-s="one_script"]')) {
      const untouched = app.runForm && app.runForm.script === app.runForm._tmpl;
      const oldOuts = ((app.runForm && app.runForm.outputs) || []).map(o => (o.name || '').trim() || (o.path || '').trim());
      const oldSlots = new Map(app.runForm ? valueSlots(app.runForm) : []);
      app.runForm = readStudyForm();
      if (t.matches('[data-s="profile.tool"]')) app.runForm.profile.command = (PROFILERS[app.runForm.profile.tool] || [])[1] || '';  // (its usual command, to adjust)
      if (t.matches('[data-j="profile.tool"]')) { const pj = app.runForm.jobs[+t.closest('[data-jcard]').dataset.jcard - 1].profile; pj.command = (PROFILERS[pj.tool] || [])[1] || ''; }
      if (t.matches('[data-s="scaling.over"], [data-srow=axes] [data-r=name]')) {  // (a renamed value: what uses it follows)
        const now = valueSlots(app.runForm), taken = new Set(now.map(([, n]) => n));
        for (const [slot, b] of now) {
          const a = oldSlots.get(slot);
          if (a && b && a !== b && /^[A-Za-z_]\w*$/.test(b) && now.filter(([, n]) => n === b).length === 1 && !taken.has(a)) renameValue(app.runForm, a, b);
        }
      }
      if (t.matches('[data-s="scaling.over"]') && !(app.runForm.tasks || '').trim() && /gpu/i.test(app.runForm.scaling.over || '')) app.runForm.tasks = `{${app.runForm.scaling.over.trim()}}`;  // (one task per GPU)
      if (t.closest('[data-srow=outputs]')) {  // (a renamed output file: the values taken from it follow)
        const i = [...document.querySelectorAll('[data-srow=outputs]')].indexOf(t.closest('[data-srow=outputs]')), o = app.runForm.outputs[i];
        const was = oldOuts[i], now = o && ((o.name || '').trim() || (o.path || '').trim());
        if (was && now && was !== now) (app.runForm.extract || []).forEach(e => { if (e.file === was) e.file = now; });
      }
      if (untouched && app.runForm.script === app.runForm._tmpl) app.runForm.script = app.runForm._tmpl = scriptTemplate(app.runForm);
      renderRunInnerKeep();
      return schedulePreview(100);
    }
    for (const id of ['#sf-count', '#sf-rcount']) { const c = $(id); if (c) c.innerHTML = pointCount(readStudyForm()); }
    updateFormTabs();
    return schedulePreview();
  }
  if (t.dataset.pt !== undefined) { t.checked ? runPoints.add(t.dataset.pt) : runPoints.delete(t.dataset.pt); renderRun(); }
  else if (t.dataset.bsel !== undefined) { t.checked ? runBuildSel.add(t.dataset.bsel) : runBuildSel.delete(t.dataset.bsel); renderRun(); }
  else if (t.hasAttribute('data-bsel-all')) {
    for (const b of (app.runData && app.runData.builds || []).filter(b => bOn(b) && (needsBuild(b) || !t.checked))) t.checked ? runBuildSel.add(bselKey(b)) : runBuildSel.delete(bselKey(b));
    renderRun();
  }
  else if (t.id === 'run-on' || t.matches('[data-onfilter]')) { app.runOn = t.value; renderRun(); }
  else if (t.id === 'run-kept') {  // (the trial now, or a kept trial: the tabs show it)
    if (t.value) runKept[app.runSel] = +t.value; else delete runKept[app.runSel];
    app.runPick = null; app.runLog = null; app.runLogTab = null; runPoints.clear();
    if (app.runPost) { app.runPost.out = null; app.runPost.run = null; app.runPost.realRuns = null; app.runPost.rel = null; }
    if (app.runPlot) { app.runPlot.out = null; app.runPlot.cache = []; app.runPlot.pick = null; }
    loadRun(true).then(() => { if (app.runTab === 'process' && app.runPost && app.runPost.form) schedulePostPreview(0); if (app.runTab === 'plot') loadPlotData(); });
  }
});
document.addEventListener('click', ev => {  // (a dropdown of several values closes on a click outside it)
  document.querySelectorAll('details[data-mvals][open], details[data-upatches][open]').forEach(d => { if (!d.contains(ev.target)) d.open = false; });
});
$('#run-view').addEventListener('click', async ev => {
  const t = ev.target;
  const tb = t.closest('[data-rtab]');
  if (tb) {
    if (app.runTab === 'settings' && tb.dataset.rtab !== 'settings' && formDirty() && !confirm('Discard the changes you have not saved?')) return;
    if (app.runTab === 'settings' && tb.dataset.rtab !== 'settings') { app.runFormFor = undefined; app.runFormDirty = false; }
    if (app.runTab === 'process' && tb.dataset.rtab !== 'process' && tb.dataset.rtab !== 'plot' && postDirty() && !confirm('Discard the post-processing you have not saved?')) return;
    if (app.runTab === 'plot' && tb.dataset.rtab !== 'plot' && tb.dataset.rtab !== 'process' && plotDirty()) { if (!confirm('Discard the plots you have not saved?')) return; app.runPlot.plots = JSON.parse(app.runPlot.orig); app.runPlot.pick = null; }
    app.runTab = tb.dataset.rtab;
    if (app.runTab === 'settings' && app.runFormFor !== app.runSel) { renderRun(); await loadStudyForm(); }
    if (app.runTab === 'process' && (!app.runPost || app.runPost.name !== app.runSel)) { renderRun(); return loadPost(); }
    if (app.runTab === 'plot') { if (!app.runPost || app.runPost.name !== app.runSel || !app.runPlot) { app.runPost = null; renderRun(); return loadPost(); } renderRun(); return loadPlotData(); }
    if (app.runTab === 'runs' && app.runPick) { renderRun(); await loadRunLog(); }  // (the run opened there: as it is now)
    if (app.runTab === 'verify') { renderRun(); return loadVerify(); }
    return renderRun();
  }
  if (t.closest('[data-rnew-cancel]')) {
    if (formDirty() && !confirm('Discard the new study?')) return;
    app.runNew = false; app.runFormDirty = false; return renderRun();
  }
  if (t.closest('[data-rglob]')) {
    try { const r = await api('/api/studies/glob', {glob: $('#rglob').value}); runMeta.locations = r.locations; toast('Added to the configuration'); }
    catch (e) { toast(e.message, 8000); }
    return loadRun(true);
  }
  const eg = t.closest('[data-errgo]');
  if (eg) return errGo(JSON.parse(eg.dataset.errgo));
  const sft = t.closest('[data-sftab]');
  if (sft && $('#study-form')) {
    showFormTab(sft.dataset.sftab);
    const fe = sft.dataset.sffield && $(`#study-form [data-s="${sft.dataset.sffield}"]`);
    const jb = fe && fe.closest('.jbody[hidden]'); if (jb) jobToggle(+jb.dataset.jbody, true);
    if (fe) { fe.scrollIntoView({block: 'center'}); fe.focus(); }
    return;
  }
  if (t.closest('[data-ssrcprev]') && $('#study-form')) {
    app.runPrevTab = 'source'; showFormTab('preview');
    return sourcePreview();
  }
  if (t.closest('[data-ssrctry]')) return sourcePreview();
  const smode = t.closest('[data-sfmode]');
  if (smode && $('#study-form')) {  // (one job script for all, or one per code's builds alone and per run group)
    app.runForm = readStudyForm();
    const one = smode.dataset.sfmode === 'one';
    if (one && !app.runForm.one_script) {  // (the one shown stays: the others are dropped, asked first when they differ)
      const others = Object.entries(app.runForm.scripts || {}).filter(([, x]) => x.replace(/\s+$/, '') !== (app.runForm.script || '').replace(/\s+$/, ''));
      if (others.length && !confirm(`One job script for all: the one shown (${curUnit(app.runForm).label}) is kept, the job script${others.length > 1 ? 's' : ''} of ${others.map(([k]) => (formUnits(app.runForm).find(u => u.key === k) || {label: k}).label).join(', ')} dropped. Go on?`)) return;
      delete app.runForm.scripts; app.runForm.one_script = true;
    } else if (!one && app.runForm.one_script) {  // (each starts as the one)
      app.runForm.one_script = false; app.runForm.scripts = Object.fromEntries(formUnits(app.runForm).map(u => [u.key, app.runForm.script]));
    }
    renderRunInnerKeep(); return schedulePreview(100);
  }
  const scd = t.closest('[data-sfscode], [data-sfscopy]');
  if (scd && $('#study-form')) {  // (several codes: another code's job script, or a copy of it in the one shown)
    app.runForm = readStudyForm();
    if (scd.dataset.sfscode !== undefined) { app.sfScriptCode = scd.dataset.sfscode; app.runProgs.build = null; app.runProgs.out = null; app.runProgs.key = null; app.runForm.script = (app.runForm.scripts || {})[app.sfScriptCode] ?? app.runForm.script; }
    else { app.runForm.script = (app.runForm.scripts || {})[scd.dataset.sfscopy] ?? app.runForm.script; if (app.runForm.scripts) app.runForm.scripts[curUnit(app.runForm).key] = app.runForm.script; }
    renderRunInnerKeep(); autoPrograms(); return schedulePreview(100);
  }
  if (t.closest('[data-sprogs]')) return lookPrograms();
  const spb = t.closest('[data-sprogb]');
  if (spb) { app.runProgs.build = spb.dataset.sprogb; app.runProgs.out = null; app.runProgs.key = null; return lookPrograms(); }
  if (t.closest('[data-sbuild]')) return loadBuilds([]);
  const b1 = t.closest('[data-sbuild1]');
  if (b1) return loadBuilds([b1.dataset.sbuild1.split(' ').map(decodeURIComponent)]);
  if (t.closest('[data-sbreload]')) return loadBuilds();
  const ins = t.closest('[data-ins]');
  if (ins) return insertIntoScript(ins.dataset.ins);
  const ph = t.closest('[data-ph]');
  if (ph) return insertPlaceholder(ph.dataset.ph);
  const ptab = t.closest('[data-sptab]');
  if (ptab) { app.runPrevTab = ptab.dataset.sptab; return updatePreviewParts(); }
  const pm = t.closest('[data-spickm]');
  if (pm) { const [target, slug, rep] = pm.dataset.spickm.split(' ').map(decodeURIComponent); app.runPrevPick = {target, slug, rep: +rep}; app.runTest = null; return loadPreview(); }
  if (t.closest('[data-stest]')) return testScript();
  if (t.closest('[data-stry]')) return tryExtract();
  const jtg = t.closest('[data-jtoggle]');
  if (jtg) return jobToggle(+jtg.dataset.jtoggle);
  const spf = t.closest('[data-sprof]');
  if (spf) return profCheck(+spf.dataset.sprof || 0);
  if (t.closest('[data-jadd]')) {  // (another job script: job script 1's to start from, its machines to choose)
    app.runForm = readStudyForm(); app.runFormDirty = true;
    app.runForm.jobs.push({machines: [], script: app.runForm.script || '', tasks: app.runForm.tasks || '', profile: {...(app.runForm.profile || {tool: ''})}});
    app.jobPickOpen = app.runForm.jobs.length; app.jobOpen[app.runForm.jobs.length] = true;
    renderRunInnerKeep();
    return schedulePreview(100);
  }
  const jdel = t.closest('[data-jdel]');
  if (jdel) {
    app.runForm = readStudyForm();
    const k = +jdel.dataset.jdel, j = app.runForm.jobs[k - 1];
    if (j && (j.script || '').trim() !== (app.runForm.script || '').trim() && !confirm(`Remove job script ${k + 1}? Its machines${j.machines.length ? ` (${j.machines.join(', ')})` : ''} then run job script 1.`)) return;
    app.runForm.jobs.splice(k - 1, 1); app.runFormDirty = true;
    app.runProf = {}; app.jobPickOpen = null;
    app.jobOpen = Object.fromEntries(Object.entries(app.jobOpen).filter(([i]) => +i !== k).map(([i, o]) => [+i > k ? +i - 1 : +i, o]));
    renderRunInnerKeep();
    return schedulePreview(100);
  }
  if (t.closest('[data-shlist]')) return sharedLoad();
  const shd = t.closest('[data-shdel]');
  if (shd) {
    const m = shd.dataset.shdel, paths = [...document.querySelectorAll('[data-shsel]:checked')].filter(x => x.dataset.shsel === m).map(x => x.value);
    if (!paths.length) return toast('Tick the directories to delete first');
    if (!confirm(`Delete on ${m}, with all in them:\n${paths.join('\n')}\n\nRuns that read them (a tune cache …) then start without.`)) return;
    return sharedLoad({machine: m, paths});
  }
  const spp = t.closest('[data-sprofput]');
  if (spp) {
    app.runForm = readStudyForm(); app.runFormDirty = true;
    const k = +spp.dataset.sprofput || 0, jb = k ? app.runForm.jobs[k - 1] : app.runForm;
    const sc = jb.script || '';
    const ln = ['{launcher} '].find(x => sc.includes(x));
    jb.script = ln ? sc.replace(ln, ln + '{profile} ') : sc.includes('{prefix}/bin/') ? sc.replace('{prefix}/bin/', '{profile} {prefix}/bin/') : sc.replace(/\n?$/, '\n{profile} # (before the program)\n');
    renderRunInnerKeep();
    return schedulePreview(100);
  }
  const exm = t.closest('[data-sexample]');
  if (exm) {
    app.runForm = readStudyForm(); app.runFormDirty = true;
    if (exm.dataset.sexample === 'script') {
      const tmpl = scriptTemplate(app.runForm, app.runForm.one_script && formUnits(app.runForm).length > 1 ? null : curUnit(app.runForm));
      if (app.runForm.script.trim() && app.runForm.script !== app.runForm._tmpl && app.runForm.script !== tmpl && !confirm('Replace the job script by the example?')) return;
      app.runForm.script = app.runForm._tmpl = tmpl;
    } else {
      const x = exampleFile(app.runForm);
      while ((app.runForm.files || []).some(f => f.name === x.name)) x.name = x.name.replace(/(\d*)\.txt$/, (m, n) => `${(+n || 1) + 1}.txt`);
      app.runForm.files = [...(app.runForm.files || []), x];
    }
    renderRunInnerKeep();
    return schedulePreview(100);
  }
  if (t.closest('[data-sbranches]')) {
    app.runForm = readStudyForm(); app.runFormDirty = true;
    const names = new Set((app.runForm.axes || []).map(a => a.name.trim())), refs = ((runMeta.codes || {})[app.runForm.code] || {}).refs || [];
    let n = 'BRANCH'; for (let i = 2; names.has(n); i++) n = 'BRANCH' + i;
    app.runForm.uses = (app.runForm.uses || []).filter(u => u.as !== 'branch');
    app.runForm.axes = [...(app.runForm.axes || []), {name: n, values: refs.slice(0, 2).join(', '), zip: ''}];
    app.runForm.uses.push({value: n, as: 'branch', text: '', file: '', lang: 'shell'});
    renderRunInnerKeep();
    const rows = document.querySelectorAll('[data-srow="axes"]'); if (rows.length) rows[rows.length - 1].querySelector('[data-r=values]').focus();
    return schedulePreview(100);
  }
  const sref = t.closest('[data-sref]');
  if (sref) return addRefValue(sref.dataset.sval, sref.dataset.sref);
  const add = t.closest('[data-sadd]');
  if (add) {
    app.runForm = readStudyForm(); app.runFormDirty = true;
    const k = add.dataset.sadd;
    const firstFree = () => { const ns = [...(app.runForm.axes || []).map(a => a.name.trim()).filter(Boolean)]; return ns.find(n => !(app.runForm.uses || []).some(u => u.value === n)) || ns[0] || ''; };
    app.runForm[k] = [...(app.runForm[k] || []), k === 'axes' ? {name: '', values: '', zip: '', about: ''} : k === 'computed' ? {name: '', expr: '', about: ''} : k === 'files' ? {name: '', text: '', fill: true, source: ''} : k === 'outputs' ? {name: '', path: '', about: '', keep: true}
      : k === 'uses' ? {value: firstFree(), as: 'flag', text: '', file: '', lang: 'shell'} : {name: '', file: '', how: 'regex', regex: '', column: '', key: '', type: 'float', match: 'last'}];
    renderRunInnerKeep();
    const rows = document.querySelectorAll(`[data-srow="${k}"]`); if (rows.length) rows[rows.length - 1].querySelector(k === 'axes' || k === 'computed' ? '[data-r=name]' : 'input').focus();
    return;
  }
  const rm = t.closest('[data-srm]');
  if (rm) { app.runForm = readStudyForm(); app.runFormDirty = true; app.runForm[rm.dataset.srm].splice(+rm.dataset.i, 1); renderRunInnerKeep(); return schedulePreview(100); }
  const sv = t.closest('[data-ssave]');
  if (sv) return saveStudy(sv);
  if (t.closest('[data-srevert]')) {
    if (app.runNew) startNewStudy(); else await loadStudyForm();
    renderRunInnerKeep();
    return schedulePreview(50);
  }
  if (t.closest('[data-sdelete]')) {
    if (!confirm(`Delete the study ${studyTitle()}? Its directory goes, with the results and the outputs copied back (${app.runFormInfo.path || ''}). The runs' directories on the machines stay.`)) return;
    try { await api(`/api/study/${encodeURIComponent(app.runSel)}/delete`, {}); app.runFormDirty = false; toast(`${studyTitle()} deleted`); location.hash = '#/runs'; }
    catch (e) { toast(e.message, 8000); }
    return;
  }
  const rmode = t.closest('[data-rmode]');
  if (rmode) {  // (trials or the real runs: the tabs show and act on them)
    const on = rmode.dataset.rmode === 'trial';
    if (on === !!(app.runData && app.runData.trial)) return;
    setTrial(on);
    app.runPick = null; app.runLog = null; app.runLogTab = null; app.runData = null;
    if (app.runPost) { app.runPost.out = null; app.runPost.run = null; app.runPost.realRuns = null; app.runPost.rel = null; }
    if (app.runPlot) { app.runPlot.out = null; app.runPlot.cache = []; app.runPlot.pick = null; }
    renderRun();
    await loadRun(true);
    if (app.runTab === 'process' && app.runPost && app.runPost.form) schedulePostPreview(0);
    if (app.runTab === 'plot') loadPlotData();
    return;
  }
  const rc = t.closest('[data-rid]');
  if (rc) { app.runPick = +rc.dataset.rid; app.runLog = null; app.runLogTab = null; renderRun(); await loadRunLog(); return renderRun(); }
  const bw = t.closest('[data-brwhere]');
  if (bw) { const B = brState(); B.where = bw.dataset.brwhere; B.dir = ''; renderRun(); await brList(); return renderRun(); }
  const bd = t.closest('[data-brdir]');
  if (bd) { const B = brState(); B.dir = bd.dataset.brdir; if (B.deep && B.q.trim()) B.q = ''; renderRun(); await brList(); return renderRun(); }
  if (t.closest('[data-brref]')) { renderRun(); await brList(); return renderRun(); }
  const bo = t.closest('[data-bropen]');
  if (bo) {
    const B = brState(), k = brKey(B.where, bo.dataset.bropen);
    if (isStd(bo.dataset.bropen) && stdKey(app.runLog, bo.dataset.bropen) === k) { app.runLogTab = bo.dataset.bropen; renderRun(); await brLoadFile(k); return renderRun(); }  // (its own tab)
    if (!B.tabs.includes(k)) B.tabs.push(k); app.runLogTab = k; renderRun(); await brLoadFile(k); return renderRun();
  }
  const bc = t.closest('[data-brclose]');
  if (bc) { const B = brState(), k = bc.dataset.brclose; B.tabs = B.tabs.filter(x => x !== k); delete B.files[k]; if (app.runLogTab === k) app.runLogTab = null; renderRun(); if (!app.runLogTab) { await loadRunLog(); renderRun(); } return; }
  const bf = t.closest('[data-brfrom]'), bm = t.closest('[data-brmore]');
  const fk = (bf || bm) && shownKey();
  if (fk && app.runBr && app.runBr.files[fk]) { const f = app.runBr.files[fk]; await brLoadFile(fk, bf ? {start: bf.dataset.brfrom === 'start', bytes: 20000} : {bytes: Math.min(f.bytes * 4, 4000000)}); return renderRun(); }
  const lt = t.closest('[data-logtab]');
  if (lt) {
    ev.preventDefault(); app.runLogTab = lt.dataset.logtab; renderRun();
    if (app.runLogTab === FILES_TAB && !brState().data) { await brList(); renderRun(); }
    else if (logFileQ(app.runLogTab) && app.runLog && app.runLog.file !== app.runLogTab) { await loadRunLog(); renderRun(); }
    return;
  }
  const b = t.closest('[data-run]');
  if (!b) return;
  const act = b.dataset.run, points = [...runPoints], on = app.runOn ? [app.runOn] : null, onText = app.runOn ? ` on ${app.runOn}` : '';
  if (act === 'closelog') { app.runPick = null; app.runLog = null; app.runLogTab = null; return renderRun(); }
  if (act === 'clearpts') { runPoints.clear(); return renderRun(); }
  if (act === 'clearbuilds') { runBuildSel.clear(); return renderRun(); }
  const trial = !!(app.runData && app.runData.trial), tw = trial ? 'trial ' : '';
  if (act === 'cancel' && !confirm(`Cancel the ${tw}runs under way${points.length ? ' of the chosen points' : ''}${onText} of ${studyTitle()}?`)) return;
  const one = ['again1', 'reset1', 'cancel1', 'move1'].includes(act) && (runById(app.runData, app.runPick) || null);
  if (app.runData && app.runData.kept && ['again', 'again1'].includes(act)) {  // (a kept trial's runs: tried again in the trial now)
    const d = app.runData, k = d.kept, ki = d.kept_info || {};
    const runs = act === 'again1' ? (one && one.run ? [one] : []) : d.runs.filter(r => r.run && (r.run.state === 'completed' || RUN_FAILED.includes(r.run.state)) && runIn(r));
    if (!runs.length) return;
    const reps = Math.max(ki.repeats || d.trial_repeats || 1, ...runs.map(r => r.rep)), warm = Math.min(ki.warmup ?? d.trial_warmup ?? 0, reps - 1);
    const what = runs.length === 1 ? `${runs[0].target} · ${runs[0].slug}${reps > 1 ? ' · rep ' + runs[0].rep : ''}` : `the ${runs.length} runs${points.length ? ' of the chosen points' : ''}${onText}`;
    const anew = d.trial_runs && JSON.stringify(ki.values || null) !== JSON.stringify(d.trial_values || null);
    if (!confirm(`Try again ${what} of kept trial ${k} as trial runs of the trial now? They run with the study as it is now (${reps} repeat${reps > 1 ? 's' : ''}${warm ? `, ${warm} warm-up` : ''}${ki.values ? `, only ${valuesText(ki.values)}` : ''}, as kept trial ${k}). Kept trial ${k} stays as it is; ${anew ? `the trial now (of other values) is kept first and begun anew` : 'the trial now is kept first if they replace runs of it'}.`)) return;
    runBusy.add(act); renderRun();
    try {
      const r = await api(`/api/study/${encodeURIComponent(app.runSel)}/submit`, {mode: 'try', trial: {repeats: reps, warmup: warm, values: ki.values || null}, runs: runs.map(x => ({target: x.target, slug: x.slug, rep: x.rep})), on: [...new Set(runs.map(x => x.target))]});
      toast(`${r.runs} trial run(s) queued in the trial now${r.builds.length ? `, ${r.builds.length} build job(s)` : ''}${r.skipped ? `, ${r.skipped} skipped (problems)` : ''}`);
      delete runKept[app.runSel]; app.runPick = null; app.runLog = null; app.runLogTab = null;
      if (app.runPost) { app.runPost.out = null; app.runPost.run = null; app.runPost.realRuns = null; } if (app.runPlot) { app.runPlot.out = null; app.runPlot.cache = []; }
    } catch (e) { toast(e.message, 6000); }
    finally { runBusy.delete(act); await loadRun(true); }
    return;
  }
  if (act === 'again' && trial && !confirm(`Try again the ${b.textContent.replace(/\D/g, '')} finished trial runs${points.length ? ' of the chosen points' : ''}${onText}? Each new one replaces the old one.`)) return;
  if (act === 'run') {  // (the real runs: Run…: what goes in, the trials, the shared data)
    const d = app.runData, news = d.runs.filter(r => !r.run && !r.problem);
    const needed = new Set(d.runs.filter(r => r.instance && !r.problem).map(r => (r.code || '') + '\u0000' + r.target + '\u0000' + r.instance));
    const c = await askRun(d, news.length ? 'fill' : 'more', d.builds.filter(x => needed.has(buildKey(x))).filter(needsBuild).length);
    if (!c || !(await verifyGate(c.on))) return;
    runBusy.add(act); renderRun();
    try {
      const r = await api(`/api/study/${encodeURIComponent(app.runSel)}/submit`, {mode: c.mode, repin: c.repin, points: c.points, on: c.on, batch: c.batch});
      toast(`${r.runs} run(s) queued${r.builds.length ? `, ${r.builds.length} build job(s)` : ''}${r.skipped ? `, ${r.skipped} skipped (problems)` : ''}`);
    } catch (e) { toast(e.message, 6000); }
    finally { runBusy.delete(act); await loadRun(true); }
    return;
  }
  if (act === 'again1' && (!one || !confirm(trial ? `Try ${one.target} · ${one.slug}${manyReps(app.runData) ? ' · rep ' + one.rep : ''} again? The new run replaces its data: the files copied back and its values in the results.`
    : `Run ${one.target} · ${one.slug}${manyReps(app.runData) ? ' · rep ' + one.rep : ''} once more? A new run of it (of its points the study has), the next repeat of its point; this one stays as it ran.`))) return;
  if (act === 'cancel1') {
    if (!one || !confirm(`Cancel the ${tw}run ${one.target} · ${one.slug}${manyReps(app.runData) ? ' · rep ' + one.rep : ''}?`)) return;
    runBusy.add(act); renderRun();
    try { toast(`${(await api(`/api/study/${encodeURIComponent(app.runSel)}/cancel`, {ids: [one.run.id], trial})).cancelled} ${tw}run cancelled`); }
    catch (e) { toast(e.message, 6000); }
    finally { runBusy.delete(act); await loadRun(true); }
    return;
  }
  if (act === 'reset1' && !trial) {  // (a real run; a trial run's: Delete trial data, below)
    if (!one || !confirm(`Delete the run ${one.target} · ${one.slug}${manyReps(app.runData) ? ' · rep ' + one.rep : ''}? It cannot be undone. Deleted: its directory on ${one.target.split('%')[0]} (${one.run.run_dir || 'none'}), its files copied back, its row in the results and its state (log, values). The shared directory stays.`)) return;
    runBusy.add(act); renderRun();
    try {
      const r = await api(`/api/run/${one.run.id}/reset`, {});
      toast(r.error ? `Deleted, but ${r.error}` : `${one.target} · ${one.slug}: deleted`, r.error ? 10000 : 3000);
      app.runPick = null; app.runLog = null; app.runLogTab = null;
      if (app.runPost) { app.runPost.out = null; app.runPost.run = null; app.runPost.realRuns = null; }
      if (app.runPlot) { app.runPlot.out = null; app.runPlot.cache = []; }
    } catch (e) { toast(e.message, 8000); }
    finally { runBusy.delete(act); await loadRun(true); }
    return;
  }
  if (act === 'try') {
    const x = await askTry(app.runData);
    if (!x || !(await verifyGate(x.on))) return;
    runBusy.add(act); renderRun();
    try {
      const r = await api(`/api/study/${encodeURIComponent(app.runSel)}/submit`, {mode: 'try', trial: {repeats: x.repeats, warmup: x.warmup, values: x.values}, points: x.points, on: x.on, ...(x.runs ? {runs: x.runs} : {})});
      toast(`${r.runs} trial run(s) queued${r.builds.length ? `, ${r.builds.length} build job(s)` : ''}${r.skipped ? `, ${r.skipped} skipped (problems)` : ''}`);
    } catch (e) { toast(e.message, 6000); }
    finally { runBusy.delete(act); await loadRun(true); }
    return;
  }
  if (act === 'move' || act === 'move1') {  // (trial runs real runs, or real runs trial runs)
    const toReal = trial, what = toReal ? 'real' : 'trial';
    let ids;
    if (act === 'move1') {
      if (!one || !one.run) return;
      if (!confirm(`Make ${one.target} · ${one.slug}${manyReps(app.runData) ? ' · rep ' + one.rep : ''} ${toReal ? `a real run? The next repeat of its point in the real runs, in the results; ${app.runData.kept ? 'its files copied back move along (its directory on the machine is the trial\'s now)' : 'its directory on the machine and its files copied back move along'}.` : 'a trial run of the trial now? Out of the results, the first repeat of its point free in the trial; its directory on the machine and its files copied back move along.'}`)) return;
      ids = [one.run.id];
    } else {
      ids = await askMoveRuns(app.runData);
      if (!ids || !ids.length) return;
    }
    runBusy.add(act); renderRun();
    try {
      const r = await api(`/api/study/${encodeURIComponent(app.runSel)}/move`, {ids, to: what});
      const n = r.moved.length;
      toast(`${n ? `${n === 1 && act === 'move1' ? `${one.target} · ${one.slug}: now ${what} run, rep ${r.moved[0].rep}` : `${n} run${n > 1 ? 's' : ''} made ${what} runs`}` : 'Nothing moved'}${r.errors.length ? `; ${r.errors.join('; ')}` : ''}`, r.errors.length ? 12000 : 4000);
      if (r.moved.some(x => x.id === app.runPick)) { app.runPick = null; app.runLog = null; app.runLogTab = null; }
      if (app.runPost) { app.runPost.out = null; app.runPost.run = null; app.runPost.realRuns = null; }
      if (app.runPlot) { app.runPlot.out = null; app.runPlot.cache = []; }
    } catch (e) { toast(e.message, 8000); }
    finally { runBusy.delete(act); await loadRun(true); }
    return;
  }
  if (act === 'delruns') {
    const ids = await askDeleteRuns(app.runData);
    if (!ids || !ids.length || !confirm(`Delete ${ids.length} run${ids.length > 1 ? 's' : ''} of ${studyTitle()}? It cannot be undone.`)) return;
    runBusy.add(act); renderRun();
    try {
      const r = await api(`/api/study/${encodeURIComponent(app.runSel)}/runs`, {delete: ids}), bad = (r.machines || []).filter(m => m.error);
      toast(`${r.deleted} run${r.deleted !== 1 ? 's' : ''} deleted${bad.length ? `; ${bad.map(m => `${m.machine}: ${m.error}`).join('; ')}` : ''}`, bad.length ? 10000 : 3000);
      if (ids.includes(app.runPick)) { app.runPick = null; app.runLog = null; app.runLogTab = null; }
      if (app.runPost) { app.runPost.out = null; app.runPost.run = null; app.runPost.realRuns = null; }
      if (app.runPlot) { app.runPlot.out = null; app.runPlot.cache = []; }
    } catch (e) { toast(e.message, 8000); }
    finally { runBusy.delete(act); await loadRun(true); }
    return;
  }
  if (act === 'deltrials' || act === 'reset1' && trial) {  // (a run's Delete trial data: the same, that run first)
    if (act === 'reset1' && !one) return;
    const which = await askDeleteTrials(app.runData, act === 'reset1' ? one : null);
    if (!which || !which.length) return;
    runBusy.add(act); renderRun();
    try {
      const whole = which.filter(w => w !== 'run'), msgs = [];
      if (which.includes('run')) {
        const r = await api(`/api/run/${one.run.id}/reset`, {});
        msgs.push(`${one.target} · ${one.slug}${app.runData.kept ? ` (from kept trial ${app.runData.kept})` : ''}${r.error ? ` (but ${r.error})` : ''}`);
      }
      const r = whole.length ? await api(`/api/study/${encodeURIComponent(app.runSel)}/trials`, {delete: whole}) : null;
      const bad = r && whole.includes('trial') ? r.machines.filter(m => m.error) : [];
      if (runKept[app.runSel] && whole.includes(`kept:${runKept[app.runSel]}`)) delete runKept[app.runSel];
      msgs.push(...whole.map(w => w === 'trial' ? 'the trial now' : w.replace(':', ' ')));
      toast(bad.length ? `Trial data deleted, but not on ${bad.map(m => `${m.machine} (${m.error})`).join(', ')}: Delete trial data again later` : `Deleted: ${msgs.join(', ')}`, bad.length ? 10000 : 3000);
      app.runPick = null; app.runLog = null; app.runLogTab = null;
      if (app.runPost) { app.runPost.out = null; app.runPost.run = null; app.runPost.realRuns = null; }
      if (app.runPlot) { app.runPlot.out = null; app.runPlot.cache = []; }
    } catch (e) { toast(e.message, 8000); }
    finally { runBusy.delete(act); await loadRun(true); }
    return;
  }
  if ((act === 'again' || act === 'again1') && !(await verifyGate(act === 'again1' ? [one.target] : on))) return;
  const repin = act === 'build' && app.runData && movedPins(app.runData).length ? await askBuildCommits(app.runData) : [];
  if (!repin) return;
  runBusy.add(act); renderRun();
  try {
    if (act === 'build') {
      const chosen = app.runData ? app.runData.builds.filter(b => runBuildSel.has(bselKey(b)) && bOn(b)).map(b => [b.target, b.variant, b.code]) : [];
      const r = await api(`/api/study/${encodeURIComponent(app.runSel)}/build`, chosen.length ? {repin, builds: chosen} : {repin, points, on});
      toast(r.builds.length ? `${r.builds.length} build${r.builds.length > 1 ? 's' : ''} started (of ${r.total}): tab Builds` : 'Nothing to build');
      app.runTab = 'builds';
    } else if (act === 'again' || act === 'again1') {
      const r = await api(`/api/study/${encodeURIComponent(app.runSel)}/submit`, {...(act === 'again1' ? {mode: 'again', runs: [{target: one.target, slug: one.slug, rep: one.rep}]} : {mode: act, points, on}), ...(trial ? {trial: true} : {})});
      toast(`${r.runs} ${tw}run(s) queued${r.builds.length ? `, ${r.builds.length} build job(s)` : ''}${r.skipped ? `, ${r.skipped} skipped (problems)` : ''}`);
    } else if (act === 'cancel') {
      toast(`${(await api(`/api/study/${encodeURIComponent(app.runSel)}/cancel`, {points, on, trial})).cancelled} ${tw}run(s) cancelled`);
    } else if (act === 'poll') await api(`/api/study/${encodeURIComponent(app.runSel)}/poll`, {});
  } catch (e) { toast(e.message, 6000); }
  finally { runBusy.delete(act); await loadRun(true); }
});

fromHash();
app.lastHash = location.hash;
window.addEventListener('hashchange', () => {
  if (view === 'config' && cfgChanged() && !confirm('Discard the changes you have not saved?')) { history.replaceState(null, '', app.lastHash); return; }
  if (view === 'run' && (formDirty() || postDirty()) && !confirm('Discard the changes you have not saved?')) { history.replaceState(null, '', app.lastHash); return; }
  app.lastHash = location.hash;
  fromHash();
  if (view === 'config') { app.cfgShown = null; loadConfig(); } else if (view === 'run') loadRun(true); else refresh();
});
if (view === 'config') loadConfig();
if (view === 'run') loadRun(true);

let lastVersion = null;
async function refresh() {
  try {
    state = await api('/api/state?' + q({seen: JSON.stringify(rseen || {})}));
  } catch (e) {
    $('#banner').innerHTML = `<div class="banner err">${esc(e.message)} — is shipyard serve running?</div>`;
    return;
  }
  renderConns();
  if (hashOpen) { fromHash(); setHash(); }
  renderNav();
  const settled = settle();
  if (view === 'run') return loadRun();
  if (view !== 'builds') return;
  renderMatrix(); renderRecent();
  if (settled && app.sel && app.cellData) renderDetail();
  if (app.sel && (state.version !== lastVersion || !app.cellData)) await loadCell();
  else if (app.sel && app.tab === 'log') pollLog();
  lastVersion = state.version;
}
// Updates: the server says when something changed (server-sent events, /api/events), and the page then fetches
// it; a refresh asked for while one is under way runs once after it. Polled as well, slowly (clocks, a clone's
// files) or, while the events do not come through, every 2.5 s. A hidden page neither listens nor polls.
let refreshing = null, refreshAgain = false, events = null, eventsOk = false, lastRefresh = 0;
function refreshSoon() {
  if (refreshing) { refreshAgain = true; return; }
  lastRefresh = Date.now();
  refreshing = refresh().finally(() => { refreshing = null; if (refreshAgain) { refreshAgain = false; refreshSoon(); } });
}
function listen() {
  if (events || document.hidden || typeof EventSource === 'undefined') return;
  events = new EventSource('/api/events');
  events.onmessage = () => { eventsOk = true; refreshSoon(); };
  events.onerror = () => { eventsOk = false; };  // (it connects again by itself; polled meanwhile)
}
function unlisten() { if (events) { events.close(); events = null; eventsOk = false; } }
document.addEventListener('visibilitychange', () => { if (document.hidden) unlisten(); else { listen(); refreshSoon(); } });
refreshSoon();
listen();
setInterval(() => { if (!document.hidden && Date.now() - lastRefresh >= (eventsOk ? 10000 : 2400)) refreshSoon(); }, 2500);
document.documentElement.dataset.ready = '';  // (the page is up: #boot hidden, tests wait for it)
