// A study's Post-process tab: the values taken from the runs' files, derived columns, repeats combined; units
import {app} from '../app.js';
import {codeSelHtml, formCodes} from '../form/fields.js';
import {elsewhere} from '../form/preview.js';
import {matchHtml, matchOf, readStudyForm} from '../form/read.js';
import {oldBadge} from '../history.js';
import {textView} from '../lib/log.js';
import {cT, tT} from '../lib/names.js';
import {paint, unpressed} from '../lib/paint.js';
import {toast, toastError} from '../lib/toast.js';
import {$, ROW_TAB, api, asBtn, esc, fmtBytes, foldBtn, itemsHtml, shPath, sortedJson} from '../lib/util.js';
import {comboHtml, dropHtml} from '../lib/widgets.js';
import {unitOpts} from '../plot/svg.js';
import {loadPlotData} from '../plot/tab.js';
import {accBadge} from './accept.js';
import {dataNow, isCurrent, paintDataBar} from './data.js';
import {isPoints, pBadge} from '../points/facts.js';
import {pointsNow} from '../points/grid.js';
import {asideOf, isOutdated, leftOutText, outdatedOf, repText} from './facts.js';
import {loadRun, repsArg, repsHtml, repsText, warmBadge} from './study.js';
import {renderRunInnerKeep, targetFilter} from './view.js';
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
const ppKey = f => sortedJson({extract: f.extract, derive: f.derive, combine: f.combine || '', only: (f.only || '').trim()});
// Whether a run (its name: MACHINE/POINT/rN) is one of those selected (the patterns, if there are any): as run_selected
// (shipyard.studies)
export function ppSelected(f, name) {
  const only = String(f.only || '').split(/\s+/).filter(Boolean);
  const glob = p => new RegExp('^' + p.replace(/[.+^${}()|\\]/g, '\\$&').replace(/\*/g, '.*').replace(/\?/g, '.').replace(/\[!/g, '[^') + '$');
  const hit = p => { if (!/[*?[]/.test(p)) return name.includes(p); try { return glob(p).test(name); } catch (e) { return false; } };
  return !only.length || only.some(hit);
}
export const postDirty = () => !!(app.runPost && app.runPost.form && app.runPost.name === app.runSel && ppKey(app.runPost.form) !== app.runPost.orig);
// The changes not saved gone, as Revert (leaving them, asked): the post-processing as saved, tried anew once shown
export function discardPost() {
  const P = app.runPost;
  if (!postDirty()) return;
  clearTimeout(P.timer); P.seq++;  // (what is on its way was of them)
  Object.assign(P, {form: {...JSON.parse(P.orig), codes: P.form.codes}, exOpen: [], cuts: {}, focus: null, out: null, err: null, busy: false, pending: false});
}
export async function loadPost() {
  const name = app.runSel, P = app.runPost = {name, busy: true, file: 'stdout', run: null, seq: 0};
  try {
    const r = await api(`/api/study/${encodeURIComponent(name)}/form`), f = r.form;
    const form = {extract: (f.extract || []).map(e => ({name: e.name, file: e.file || 'stdout', how: e.how || 'regex', regex: e.regex || '', column: e.column || '', key: e.key || '', type: e.type || 'float', match: e.match ?? 'last', group: e.group || '', unit: e.unit || '', show: e.show || '', files: e.files || 'all', code: e.code || '', step: e.step || '', where: e.where || '', by: [...(e.by || [])]})),
                  derive: (f.derive || []).map(x => ({name: x.name, expr: x.expr, unit: x.unit || '', show: x.show || '', code: x.code || '', step: x.step || ''})), combine: f.combine || '', only: f.only || '',
                  codes: formCodes(f)};
    if (app.runPost !== P) return;  // (another study's since, or loaded anew)
    Object.assign(P, {form, orig: ppKey(form), outputs: (f.outputs || []).filter(o => (o.path || '').trim())});
    try { P.captured = (await api(`/api/study/${encodeURIComponent(name)}/captured`)).files || {}; } catch (e) { P.captured = {}; }
    if (app.runPost !== P) return;
    app.runPlot = {name, plots: JSON.parse(JSON.stringify(f.plots || [])), orig: JSON.stringify(f.plots || []), out: null, seq: 0, pick: null, cache: []};
  } catch (e) { P.error = e.message; }
  P.busy = false;
  if (app.runPost !== P) return;
  if (app.runSel === name && app.runTab === 'process') { renderRunInnerKeep(); loadPostPreview(); }
  if (app.runSel === name && app.runTab === 'plot') { renderRunInnerKeep(); loadPlotData(); }
}
// the Output tab: what each output file's path matches in the study's last finished run (copied back, or on the machine)
let runOutM = {key: null, out: null, busy: false, remote: false, timer: null, err: null, study: null, run: null};  // (run: the one picked; null: the last finished)
const outKey = f => JSON.stringify([app.runSel, runOutM.remote, runOutM.run, (f.outputs || []).map(o => [o.name, o.path, o.when])]);
export function scheduleOutMatches(ms = 400) {
  clearTimeout(runOutM.timer);
  runOutM.timer = setTimeout(() => unpressed(loadOutMatches), ms);
}
export async function loadOutMatches() {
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
export function outMatchHead() {
  const o = runOutM.study === app.runSel ? runOutM.out : null;
  if (runOutM.err) return `<span class="bad">${esc(runOutM.err)}</span>`;
  if (!o) return runOutM.busy ? '<span class="pulse">looking for the files…</span>' : '';
  if (!o.run) return `no finished run ${runOutM.remote ? 'with a directory on its machine' : 'with its files copied back'} yet: once one has finished, what each path matches is shown here`;
  const pick = (o.runs || []).length > 1 ? `<select data-omrun class="mono notform" style="width:auto;max-width:60%" title="the run whose files are looked at">${o.runs.map((r, i) => `<option value="${r.id}" ${r.id === o.run.id ? 'selected' : ''}>attempt ${r.id}: ${esc(r.name)} (${esc(r.state)}${i ? '' : ', the last'})</option>`).join('')}</select>` : `<code>${esc(o.run.name)}</code>${o.run.last ? ' (the last finished)' : ''}`;
  return `what each path matches in run ${pick}, ${runOutM.remote ? '<b>in its directory on the machine</b>' : '<b>in its files copied back</b>'}${runOutM.busy ? ' <span class="pulse">…</span>' : ''}
    <button class="small" data-omremote title="${runOutM.remote ? 'what was copied back of it (a path changed after the run: only once it runs again)' : "list the run's directory on the machine (ssh): what a new path would copy back"}">${runOutM.remote ? 'show the files copied back' : 'look on the machine'}</button>`;
}
// the files a job script (and the run's files) write, as suggestions of an output's path: [path, where, line]: each
// shipyard_capture -f FILE and each redirect (> >> 2> 2>> &> FILE), relative to the run's directory: the directory
// the script is in then put before it, as its cd lines have it (cd {point_dir}, cd out, cd ..; a subshell's ( … ) its
// own: after it as before); not /dev/…, a shell variable's or an absolute path, nor after a cd to one (not known)
export function scriptOutPaths(f) {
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
export function outMatchHtml(o) {
  const out = runOutM.study === app.runSel ? runOutM.out : null, n = (o.name || '').trim() || (o.path || '').trim();
  if (!out || !out.run || !(o.path || '').trim()) return '';
  const off = `not expected here (only if <code>${esc((o.when || '').trim())}</code>)`, at = (out.in || {})[n];  // (its condition false in the run picked: the newest it holds in)
  if (out.errors && out.errors[n]) return /^no run of these fits its condition/.test(out.errors[n]) ? `${off}, nor in the other runs` : /^when = /.test(out.errors[n]) ? '' : `<span class="bad">${esc(out.errors[n])}</span>`;  // (a wrong condition: at its field)
  const ms = (out.matches || {})[n];
  if (!ms) return '';
  if (at) return `${off}; in run <code>${esc(at.name)}</code>: ${outMatchHtml1(o, ms, out)}`;
  return outMatchHtml1(o, ms, out);
}
function outMatchHtml1(o, ms, out) {
  if (!ms.length) return `<span class="warn">⚠ matches no file ${runOutM.remote ? 'in its directory on the machine' : 'copied back'}${elsewhere(o.path) ? " (copied into the run's directory when its job script ends: not of a run submitted before it was an output)" : runOutM.remote ? '' : ' (a path changed after the run: try “look on the machine”)'}</span>`;
  const big = ms.filter(m => m.size >= out.big), total = ms.reduce((a, m) => a + m.size, 0);
  const one = m => `<code${m.size >= out.big ? ' class="warn"' : ''} title="${fmtBytes(m.size)}">${esc(shPath(m.name))}</code>`;
  return `${ms.length} file${ms.length > 1 ? 's' : ''}${ms.length > 1 ? ` (${fmtBytes(total)})` : ''}: ${ms.slice(0, 8).map(one).join(' ')}${ms.length > 8 ? ` … and ${ms.length - 8} more` : ''}
    ${big.length ? `<div class="warn">⚠ ${big.length > 1 ? `${big.length} files of` : ''} ${big.map(m => `<code>${esc(shPath(m.name))}</code> ${fmtBytes(m.size)}`).slice(0, 3).join(', ')}${big.length > 3 ? ' …' : ''}: copied back after every run${o.keep !== false ? ', and into results/ (in results/ unticked: not)' : ''}</div>` : ''}`;
}
export function wirePost() {
  $('#run-view').addEventListener('click', ev => {
    if (!ev.target.closest('[data-omremote]')) return;
    runOutM.remote = !runOutM.remote; runOutM.out = null; loadOutMatches();  // (the run picked stays, if it is there too)
  });
  $('#run-view').addEventListener('change', ev => {
    if (!ev.target.matches('[data-omrun]')) return;
    runOutM.run = ev.target.value || null; loadOutMatches();
  });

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
      const rs = ((app.runPost.out || {}).runs || []).filter(r => !r.nth).filter(r => t.matches('[data-ppin]') ? ppRowKey(r) === t.dataset.ppin : ppSelected(app.runPost.form, r.name) && !asideOf(r) && !!r.off === t.checked);
      return dontCount(rs.map(r => [r.id, r.sub === undefined ? null : r.slug]), !t.checked);
    }
    if (t.matches('[data-ppbyc]')) return ppSetBy(+t.closest('[data-ppby]').dataset.ppby, t.value, t.checked);
    if (t.closest('#pp-editor')) { ppFocus(t); app.runPost.form = readPost(); app.runPost.pending = true; if (t.matches('[data-r=how]')) rerenderPost(); else updatePostLive(); schedulePostPreview(100); }
  });
  $('#run-view').addEventListener('click', async ev => {
    const t = ev.target;
    if (!app.runPost || !t.closest('#pp') || t.matches('input[type=checkbox]')) return;
    if (t.closest('[data-ppall]')) return dontCount(((app.runPost.out || {}).runs || []).filter(r => r.off && !r.nth).map(r => [r.id, r.sub === undefined ? null : r.slug]), false);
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
    const cut = t.closest('[data-ppcut]');
    if (cut) return ppSetBy(+cut.closest('[data-ppby]').dataset.ppby, cut.dataset.ppcut, true);
    const add = t.closest('[data-ppadd]'), rm = t.closest('[data-pprm]'), row = t.closest('[data-pprun]'), tog = !rm && t.closest('[data-pptog]');
    if (tog) {  // (a value taken: opened, its file shown; or closed, its line as it is now)
      const i = +tog.dataset.pptog, r = tog.closest('.srow.ppex'), op = app.runPost.exOpen = app.runPost.exOpen || [];
      op[i] = r.classList.toggle('closed') ? false : true;
      tog.title = op[i] ? 'Close' : 'Open'; tog.querySelector('.subtog').setAttribute('aria-expanded', op[i]);
      app.runPost.form = readPost(); tog.querySelector('.ppsum').innerHTML = ppExSum(app.runPost.form.extract[i] || {});
      if (op[i]) { const inp = r.querySelector('[data-r="name"]'); if (inp) ppFocus(inp); }
      return;
    }
    if (add || rm) {
      app.runPost.form = readPost();
      const k = (add || rm).dataset[add ? 'ppadd' : 'pprm'], op = app.runPost.exOpen = app.runPost.exOpen || [];
      if (k === 'extract') { if (add) op[app.runPost.form.extract.length] = true; else op.splice(+rm.dataset.i, 1); }
      if (add) app.runPost.form[k] = [...app.runPost.form[k], k === 'extract' ? {name: '', file: app.runPost.file || 'stdout', how: 'regex', regex: '', column: '', key: '', type: 'float', match: 'last', group: '', where: '', by: [], unit: '', show: ''} : {name: '', expr: '', unit: '', show: ''}];
      else app.runPost.form[k] = app.runPost.form[k].filter((_, i) => i !== +rm.dataset.i);
      rerenderPost(); return schedulePostPreview(100);
    }
    if (row && parseInt(row.dataset.pprun, 10)) { app.runPost.run = row.dataset.pprun; return loadPostPreview(); }
    if (t.closest('[data-pprefresh]')) return loadPostPreview();
    if (t.closest('[data-pprevert]')) { app.runPost.form = {...JSON.parse(app.runPost.orig), codes: app.runPost.form.codes}; app.runPost.exOpen = []; app.runPost.cuts = {}; rerenderPost(); return schedulePostPreview(100); }
    if (t.closest('[data-ppsave]')) return savePost();
  });
}
// Post-process's Save (also Copy…'s Save first): whether it was saved (else said why)
export async function savePost() {
  app.runPost.form = readPost();
  const unnamed = app.runPost.form.extract.findIndex(e => !e.name && (e.regex || e.column || e.key));
  if (unnamed >= 0) {  // (shown as <unnamed> while being tried; results.csv needs its column's name)
    if (!(app.runPost.exOpen || [])[unnamed]) { (app.runPost.exOpen = app.runPost.exOpen || [])[unnamed] = true; rerenderPost(); }
    const inp = document.querySelectorAll('#pp-editor [data-pprow="extract"]')[unnamed]?.querySelector('[data-r="name"]');
    if (inp) { inp.classList.add('invalid'); inp.addEventListener('input', () => inp.classList.toggle('invalid', false), {once: true}); inp.focus(); }
    toast('Give the value a name first: its column in results.csv (it shows as <unnamed> until then)', 6000);
    return false;
  }
  const P = app.runPost, sent = ppKey(P.form);
  let ok = false;
  P.saving = true; rerenderPost();
  try {
    const r = await api(`/api/study/${encodeURIComponent(P.name)}/post`, {post: P.form}), kept = r.plots_fixed || [];
    P.orig = sent; ok = true;  // (what is typed since: not saved)
    ppPlotsFixed(P.name, kept);
    const as = [...new Set(kept.flatMap(x => Object.entries(x.fixed)).map(([k, v]) => v === null ? `${k} no longer fixed` : `${k} fixed to ${v}`))];
    toast(`Saved: results.csv written anew${as.length ? `; ${kept.length > 1 ? `${kept.length} plots` : `the plot “${kept[0].plot}”`} as before, with ${as.join(', ')}` : ''}`, as.length ? 8000 : undefined);
    if (app.runTab !== 'settings') app.runFormFor = undefined;  // (else as a change from elsewhere: what is typed there stays)
  } catch (e) { toastError(e); }
  P.saving = false;
  if (app.runPost === P) { rerenderPost(); loadPostPreview(); }
  loadRun(true);
  return ok;
}
// the files a value can be read from: stdout, stderr, each output file whose path names one file per run (out.json,
// out_{N}.json) and each file a path with wildcards (bench_out/*.csv) or a directory captured in the finished runs
// (NAME: its path in the run's directory); or, as a value's file, any path typed with wildcards (bench_out/*.csv):
// the value is read from the first, the last, the n-th or all of the files it matches (FILES_PICK, below it; also
// for an output with wildcards named as the file, as saved before)
const ppMany = o => { const p = (o.path || '').trim().replace(/^[/~$].*\//, ''), files = ((app.runPost.captured || {})[(o.name || '').trim() || (o.path || '').trim()] || []).map(x => x.name);  // (one written elsewhere: its name, in the run's or the point's directory)
  return /[*?[]|\$/.test(p.replace(/\{[^{}]*\}/g, '')) || files.some(f => f !== p && !(elsewhere(o.path) && f.endsWith('/' + p)) && !/\{/.test(p)); };  // (wildcards, or a directory)
// a value's file is a pattern: an output with wildcards or a directory, or a path with wildcards (as saved before)
const ppIsPattern = v => !!v && ((app.runPost.outputs || []).some(o => ((o.name || '').trim() || o.path.trim()) === v && ppMany(o))
  || !(app.runPost.outputs || []).some(o => ((o.name || '').trim() || o.path.trim()) === v) && /[*?[]/.test(v));
function ppFileOpts() {  // (the suggestions for a value's file: [value, group, hint])
  const opts = [['stdout', 'the run', 'what it prints'], ['stderr', 'the run', 'its errors']], cap = app.runPost.captured || {};
  for (const o of app.runPost.outputs || []) {
    const n = (o.name || '').trim() || o.path.trim(), p = o.path.trim();
    if (/(?<!\$)\{[^{}]*\}/.test(p)) { if (!opts.some(([v]) => v === p)) opts.push([p, 'output files (Settings → Output)', `${n}: ${(p.match(/(?<!\$)\{[^{}]*\}/g) || []).join(' ')} filled in for each run${(app.runData && (app.runData.one_run || []).length) ? ' (each point)' : ''}`]); continue; }  // (its pattern: each run's, each point's own file)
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
export function postHtml() {
  if (app.runSel && !app.runNew && (!app.runPost || app.runPost.name !== app.runSel)) setTimeout(loadPost, 0);  // (another study: its own)
  if (!app.runPost || app.runPost.name !== app.runSel || (app.runPost.busy && !app.runPost.form)) return '<p class="meta pulse" style="padding:8px">loading…</p>';
  if (app.runPost.error && !app.runPost.form) return `<div class="banner err" style="margin-top:8px">${esc(app.runPost.error)}</div>`;
  if (!app.runPost.out && !app.runPost.busy) schedulePostPreview(0);  // (loaded by Plot, changes discarded, runs gone: not tried yet)
  const f = app.runPost.form, dirty = postDirty();
  const opt = (v, cur, l) => `<option value="${v}" ${v === cur ? 'selected' : ''}>${l}</option>`;
  const exRow = (e, i) => {
    const how = PP_HOW[e.how] ? e.how : 'regex', detail = how === 'regex' ? e.regex : how === 'csv' ? e.column : e.key;
    const pick = ppIsPattern(e.file);
    // (on lines of their own, each field with its label: what it is, where it is, how it is read, which one)
    const fld = (label, html, cls = '') => `<div class="ppf${cls}"><span class="meta">${label}</span>${html}</div>`;
    const open = !!(app.runPost.exOpen || [])[i];
    return `<div class="srow ppex${open ? '' : ' closed'}" data-pprow="extract" data-files="${esc(e.files ?? 'all')}">
      <div class="pphead" data-pptog="${i}" title="${open ? 'Close' : 'Open'}"><span class="subtog"${foldBtn(open, e.name)} data-k="pp:${i}">▸</span><span class="ppsum">${ppExSum(e)}</span><button class="small" data-pprm="extract" data-i="${i}">Remove</button></div>
      <div class="ppline">${fld('name', `<input type="text" data-r="name" value="${esc(e.name)}" placeholder="time" spellcheck="false" class="mono" title="its name: a column of results.csv">`, ' grow')}
      ${(c => c ? fld('of the code', c) : '')(codeSelHtml(f, e.code, 'taken from the runs of which code (all: every code\'s); the same name of each code is one column'))}
      ${(c => c ? fld('of the step', c) : '')(stepSelHtml(e.step, 'taken from the attempts of which step script (all: every step\'s); the same name of each step is one column'))}
      ${fld('type', `<select data-r="type" title="the value's type">${[['float', 'number'], ['int', 'whole number'], ['str', 'text']].map(([k, l]) => opt(k, e.type || 'float', l)).join('')}</select>`)}
      ${fld('unit', comboHtml('pp-unit-' + i, e.unit || '', () => unitOpts(readPost() || f), 'unit', false, {attrs: 'data-r="unit"', full: true, title: "the unit of the number as it is read (e.g. s, µs, MFlop/s); pick one or type any"}))}
      ${fld('in the results', comboHtml('pp-show-' + i, e.show || '', () => unitOpts(readPost() || f), e.unit || 'as read', false, {attrs: 'data-r="show"', full: true, title: "the unit it is in in the results (results.csv, the tables, the plots, derived columns): the number read converted into it (MFlop/s read, GFlop/s here: × 0.001); empty: its unit as read. The same name of each code is one column when they are all in the same unit here, else one column of each unit (NAME [UNIT])"}))}
      <button class="small" data-pprm="extract" data-i="${i}">Remove</button></div>
      <div class="ppline">${fld('in the file', `<span class="ppfile">${comboHtml('pp-file-' + i, e.file || 'stdout', ppFileOpts, 'stdout, out.json, bench_out/*.csv', false, {attrs: 'data-r="file"', full: true, paths: true, title: "the file of the run it is in: stdout, stderr, an output file, one of the files an output captured, or a path in the run's directory, with wildcards (bench_out/*.csv: which of the files it matches, below) and the run's values ({N}); a file no output captures is copied back too, from the runs after saving"})}${ppFilesPick(e.files, !pick)}</span>`, ' grow')}</div>
      <div class="ppline">${fld('read as', `<select data-r="how" title="how to read it">${Object.entries(PP_HOW).map(([k, [l]]) => opt(k, how, l)).join('')}</select>`)}
      ${fld(how === 'csv' ? 'column' : how === 'json' ? 'key' : 'pattern', how === 'csv' ? comboHtml('pp-col-' + i, detail || '', () => ppColumns(i), PP_HOW[how][1], false, {attrs: 'data-r="detail"', full: true, title: PP_HOW[how][2] + ' (▾: the columns of the file, in the run shown below)', paths: true, none: 'no columns to list: the file is not in the run shown below (or not a CSV); type the column name or number'})
        : `<input type="text" data-r="detail" value="${esc(detail || '')}" placeholder="${esc(PP_HOW[how][1])}" spellcheck="false" class="mono" title="${esc(PP_HOW[how][2])}">`, ' grow')}
      ${how === 'regex' ? fld('the value is', `<select data-r="group" title="which part of the match is the value: one of the pattern's ( ) (the first, if you choose none), or the whole match">${ppGroupOpts(detail, e.group)}</select>`) : ''}</div>
      ${how === 'csv' ? `<div class="ppline">${fld('only the rows where <span class="help">(optional)</span>', `<input type="text" data-r="where" value="${esc(e.where || '')}" placeholder='solver == "cg" and Nx*Ny*Nz*Nt == {prod(lattice)}' spellcheck="false" class="mono" title="${esc(PP_WHERE)}">`, ' grow')}</div>
      <div class="ppline">${fld('a result for each <span class="help">(optional)</span>', `<div data-ppby="${i}" data-on="${esc(JSON.stringify(e.by || []))}">${ppByHtml(i)}</div>`, ' grow')}</div>` : ''}
      <div class="ppline">${fld('if found several times', matchHtml(e.match, e.nth, 'which one, if it is found several times (lines, rows, files)'))}</div>
      <div class="ppwarn" data-ppwarn="${i}">${ppWarnHtml(i)}</div>
      </div>`;

  };
  const dvRow = (x, i) => `<div class="srow derive" data-pprow="derive"><input type="text" data-r="name" value="${esc(x.name)}" placeholder="gflops" spellcheck="false" class="mono" title="its name: a column of results.csv">
    <span class="meta">=</span><input type="text" data-r="expr" value="${esc(x.expr)}" placeholder="flops / elapsed / 1e9" spellcheck="false" class="mono" title="as in a placeholder {…}: numbers, names, grids (16x16x8: part by part), + - * / // % **, ( ), x[0], prod, sum, len, mean, min, max (of a grid, or part by part), abs, round, int, float, sqrt, log, log2, log10, exp (prod(lattice): 16x16x8 → 2048)">
    ${comboHtml('pp-dunit-' + i, x.unit || '', () => unitOpts(readPost() || f), 'unit', false, {attrs: 'data-r="unit"', full: true, title: "the unit of what the expression gives (e.g. GFlop/s; of the values it uses as they are in the results); pick one or type any"})}
    <span class="meta">in the results</span>${comboHtml('pp-dshow-' + i, x.show || '', () => unitOpts(readPost() || f), x.unit || 'as it is', false, {attrs: 'data-r="show"', full: true, title: "the unit it is in in the results (results.csv, the tables, the plots, later derived columns): converted into it; empty: its unit. The same name of another code is one column when it is in the same unit here, else one of each unit (NAME [UNIT])"})}
    <span>${codeSelHtml(f, x.code, 'worked out for the runs of which code (every code: all runs); the same name of another code, a value taken or a derived column, is one column')}</span>
    <span>${stepSelHtml(x.step, 'worked out for the attempts of which step script (every step: all); the same name of another step is one column')}</span>
    <button class="small" data-pprm="derive" data-i="${i}">Remove</button>
    <div class="ppwarn" data-ppdwarn="${i}">${ppColHtml('derive', i)}</div></div>`;
  return `<div id="pp-editor">
    <div class="row" style="margin:8px 0"><button class="primary${app.runPost.saving ? ' busy' : ''}" data-ppsave data-off="Nothing changed since it was saved" title="Save (Ctrl+S)" ${dirty && !app.runPost.saving ? '' : 'disabled'}>Save</button>
      <button data-pprevert data-off="Nothing changed since it was saved" ${dirty ? '' : 'disabled'}>Revert</button>
      <span class="meta" id="pp-state">${dirty ? 'not saved yet: saving writes study.toml and takes the values anew from every finished run (results.csv)' : 'as saved'}</span></div>
    <div class="subhead">Runs <span class="help">the finished runs in the results (results.csv, summary.csv): those matching one of these (none: all), each a part of the run's name <code>MACHINE/POINT/rN</code> (e.g. <code>SOLVER=cg</code>) or a pattern of the whole name with <code>*</code> <code>?</code> (e.g. <code>*/N=32_*/r1</code>); and of those the ones ticked in the table below. The others stay in <code>runs/</code>, only not in the results</span></div>
    <div class="row"><input type="text" data-ppsel value="${esc(f.only || '')}" placeholder="all finished runs (e.g. SOLVER=cg  N=32_)" spellcheck="false" class="mono" style="flex:1"></div>
    <div class="subhead">Values from each run's files <span class="help">each a column of results.csv: a text pattern, a CSV column or a JSON key, in stdout, stderr or an output file (Settings → Output)</span><button class="small" data-ppadd="extract">+ Value</button></div>
    ${(f.extract || []).map(exRow).join('') || '<p class="meta">None yet: <b>+ Value</b>.</p>'}
    <div class="subhead">Derived columns <span class="help">worked out of a run's values, one after another: the values taken, the run's values (<code>N</code>, <code>nodes</code> …), <code>elapsed_s</code>, <code>node_hours</code>, <code>repeat</code>; e.g. <code>elapsed / N</code>, <code>mean(times)</code> of a value taken with “all”, <code>prod(lattice)</code> of a grid (<code>16x16x8</code>: 2048; its parts <code>lattice[0]</code> …); the arithmetic of placeholders <code>{…}</code></span><button class="small" data-ppadd="derive">+ Column</button></div>
    ${(f.derive || []).map(dvRow).join('') || '<p class="meta">None.</p>'}
    <div class="subhead">Repeats <span class="help">the repeats of each point combined into <code>results/summary.csv</code>: a row per machine and point, each number combined (mean: with its standard deviation, <code>NAME_std</code>), and how many repeats there were${+f.warmup > 0 ? `; the warm-up repeat${+f.warmup > 1 ? 's' : ''} (${+f.warmup > 1 ? '1–' + f.warmup : '1'}) left out (Settings → Repeats)` : ''}</span></div>
    <div class="row"><select data-ppcombine style="width:auto">${[['', 'not combined'], ['mean', 'mean'], ['median', 'median'], ['min', 'minimum'], ['max', 'maximum']].map(([k, l]) => opt(k, f.combine || '', l)).join('')}</select></div>
  </div>
  <div class="subhead">Live <span class="help">what the values above give, on the finished runs' copied-back files (the first 200), as you type</span><button class="small" data-pprefresh title="Again (e.g. after more runs finished)">Refresh</button></div>
  <div id="pp-live">${ppLiveHtml()}</div>`;
}
// what the server found in the file of a CSV value (csv_facts): its columns and their values, for the choice of by; undefined: nothing yet
function ppFacts(i) {
  const f = app.runPost.form, e = (f.extract || [])[i], o = app.runPost.out;
  return e && ((o && o.csv) || []).find(x => x.name === ppNames(f)[i] && x.code === (e.code || '') && x.step === (e.step || ''));
}
// "a result for each": the columns of the file, with their values; those ticked make a result (a row of the results) for each of their values
function ppByHtml(i) {
  const e = (app.runPost.form.extract || [])[i] || {}, on = e.by || [], x = ppFacts(i) || {cols: [], free: {}, differ: [], n: 0};
  const have = new Map(x.cols.map(([n, vs, k]) => [n, {vs, k}])), free = x.free || {};
  const vals = ({vs, k}) => vs.join(', ') + (k > vs.length ? ` … (${k})` : ''), of = n => free[n] ? {vs: free[n].vals, k: free[n].n} : have.get(n);
  const names = [...new Set([...have.keys(), ...Object.keys(free)])].filter(n => !on.includes(n)).map(n => [n, of(n)]);
  const items = [...on.map(n => [n, have.has(n) ? `${n}: ${vals(have.get(n))}` : n, true]),
    ...[...names.filter(([, v]) => v.k > 1), ...names.filter(([, v]) => v.k < 2)].map(([n, v]) => [n, `${n}: ${vals(v)}${free[n] ? ` (takes ${free[n].cut} out of the condition)` : ''}`, false])];
  const c = n => `<code>${esc(n)}</code>`, which = {first: 'the first', last: 'the last'}[e.match ?? 'last'] || (e.match === 'all' ? 'all of them, a list,' : `number ${esc(e.match)} (from 0)`);
  const pin = on.filter(n => free[n] && free[n].n > ((have.get(n) || {}).k || 0) && x.cond === (e.where || ''));  // (the condition keeps some of its values out)
  const say = [on.length && x.n ? `${x.n} result${x.n > 1 ? 's' : ''} per ${isPoints(app.runData) ? 'attempt' : 'run'}: ${on.map(n => `${c(n)} = ${esc(have.has(n) ? vals(have.get(n)) : '–')}`).join('; ')} (#${x.run}); ${on.map(c).join(', ')} ${on.length > 1 ? 'are values' : 'is a value'} in Results and Plot` : '',
    ...pin.map(n => `<span class="warn">the condition has ${c(free[n].cut)}: without it ${c(n)} = ${esc(vals({vs: free[n].vals, k: free[n].n}))}</span> <button class="small" data-ppcut="${esc(n)}">take it out</button>`),
    on.length && x.differ.length ? `<span class="warn">several rows for one ${on.map(c).join(', ')}, which differ in ${x.differ.map(([n, vs]) => `${c(n)} (${esc(vs.join(', '))})`).join(', ')}: ${which} is taken. Tick it too, or fix it in the condition</span>` : ''].filter(Boolean);
  return dropHtml(String(i), on.join(', ') || 'none: one result', `the columns of the file whose values make a result each: a row of results.csv for each, and a value to plot by like the points' own`, items.length ? items : [], {attr: 'data-ppbyc', pre: 'pp-by-'})
    + (items.length ? '' : ' <span class="meta">the columns are listed once a run has the file</span>') + say.map(t => `<div class="meta">${t}</div>`).join('');
}
function ppByPaint(w) {  // (its choice anew, as the file's columns come in: open as it was, the focus on the same box)
  const h = ppByHtml(+w.dataset.ppby), ae = document.activeElement;
  if (w.dataset.html === h) return;
  const open = !!w.querySelector('details[open]'), at = ae && w.contains(ae) ? ae.value ?? 'summary' : null, list = w.querySelector('.mval-list'), top = list ? list.scrollTop : 0;
  w.innerHTML = h; w.dataset.html = h;
  if (open) { w.querySelector('details').open = true; w.querySelector('.mval-list').scrollTop = top; }
  if (at !== null) { const f = [...w.querySelectorAll('input')].find(x => x.value === at) || w.querySelector('summary'); if (f) f.focus({preventScroll: true}); }
}
// a column of a value's file ticked (a result for each of its values) or not: what fixes it in the condition (Nf==8) out of it, or in it again
function ppSetBy(i, n, on) {
  const P = app.runPost, row = document.querySelectorAll('#pp-editor [data-pprow="extract"]')[i], w = row && row.querySelector('[data-ppby]');
  if (!w) return;
  ppFocus(w);
  P.form = readPost();
  const e = P.form.extract[i], x = ppFacts(i), key = [ppNames(P.form)[i], e.code, e.step, n].join('\0'), cuts = P.cuts = P.cuts || {};
  let where = e.where;
  if (on) {
    const c = x && x.free[n] && x.cond === where ? {before: where, after: x.free[n].where, cut: x.free[n].cut} : cuts[key] && cuts[key].before === where ? cuts[key] : null;  // (ticked again at once: the facts not there yet)
    if (c) where = c.after;
    if (c) cuts[key] = {...c, out: true}; else delete cuts[key];
  } else if (cuts[key] && cuts[key].out) {
    const c = cuts[key], p = t => /\bor\b/.test(t) ? `(${t})` : t;
    where = where === c.after ? c.before : where ? `${p(where)} and ${p(c.cut)}` : c.cut;
    c.out = false;
  }
  row.querySelector('[data-r="where"]').value = where;
  w.dataset.on = JSON.stringify(on ? [...new Set([...e.by, n])] : e.by.filter(m => m !== n));
  P.form = readPost(); P.pending = true;
  updatePostLive(); schedulePostPreview(100);
}
// the plots of values that have a result for each Nf since Post-process was saved: fixed to the value they showed before, as in study.toml
// (kept: [{plot, fixed}], the server's; null: no longer fixed); one changed here and not saved: the same
function ppPlotsFixed(name, kept) {
  const L = app.runPlot;
  if (!kept.length || !L || L.name !== name) return;
  const fix = ps => { for (const {plot, fixed} of kept) for (const p of ps) if (p.name === plot) {
    const uses = [p.x, p.series, p.panels, p.x_also].flat(), add = Object.entries(fixed).filter(([k, v]) => v !== null && !uses.includes(k) && !(k in (p.fixed || {})));
    for (const [k, v] of Object.entries(fixed)) if (v === null && p.fixed && k in p.fixed) { p.fixed = {...p.fixed}; delete p.fixed[k]; }
    if (add.length) p.fixed = {...(p.fixed || {}), ...Object.fromEntries(add)};
  } return ps; };
  fix(L.plots); L.orig = JSON.stringify(fix(JSON.parse(L.orig)));
}
// A value taken in a line (its row closed): name, of which code, the file, what is read, unit
function ppExSum(e) {
  const how = PP_HOW[e.how] ? e.how : 'regex', d = String(how === 'regex' ? e.regex : how === 'csv' ? e.column : e.key || '');
  const what = !d ? '<span class="bad">nothing to read yet</span>' : how === 'regex' ? `<code>${esc(d)}</code>` : `${how === 'csv' ? 'column' : 'key'} <code>${esc(d)}</code>`;
  return `<b class="mono">${String(e.name || '').trim() ? esc(e.name) : '<span class="meta">&lt;unnamed&gt;</span>'}</b><span class="ppmore meta">${e.code ? ` · of ${esc(cT(e.code))}` : ''}${e.step ? ` · step ${esc(e.step)}` : ''} · ${esc(e.file || 'stdout')} · ${what}${unitsSum(e)}${(e.by || []).length ? ` · for each <code>${esc(e.by.join(', '))}</code>` : ''}${e.match === 'all' ? ' · all' : ''}</span>`;
}
// its unit, and the one in the results if another: · MFlop/s → GFlop/s
function unitsSum(e) {
  const u = String(e.unit || '').trim(), sh = String(e.show || '').trim();
  return sh && sh !== u ? (u ? ` · ${esc(u)} → ${esc(sh)}` : ` · ${esc(sh)}`) : u ? ` · ${esc(u)}` : '';
}
// of a study of data points: which step script a value taken or a derived column is of (every step: all); '' without steps
function stepSelHtml(v, title) {
  const ss = (pointsNow() || {}).steps || [];
  if (!ss.length && !v) return '';
  const opts = [['', 'every step'], ...ss.map(x => [x, x]), ...(v && !ss.includes(v) ? [[v, `${v} (not a step of the study)`]] : [])];
  return `<select data-r="step" title="${esc(title)}">${opts.map(([x, l]) => `<option value="${esc(x)}" ${x === (v || '') ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
}
// The names the values go by in the preview: their own, else valueN (one not named yet is tried too), each once.
function ppNames(f) {
  const seen = new Set();
  return ((f && f.extract) || []).map((e, i) => { let n = String(e.name || '').trim() || `value${i + 1}`; const k = m => `${m}\0${e.code || ''}\0${e.step || ''}`; while (seen.has(k(n))) n += `_${i + 1}`; seen.add(k(n)); return n; });  // (the same name of each code, each step: one column)
}
// A row of the runs (a point of a run of several: ID.SUB), and the code whose point the file view shows: that of the
// value being written (when it reads the file shown; else the server takes the first value's of that file).
const ppRowKey = r => r.sub !== undefined && r.sub !== null ? `${r.id}.${r.sub}` : String(r.id);
function ppCode() {
  const e = app.runPost && app.runPost.form && Number.isInteger(app.runPost.focus) && (app.runPost.form.extract || [])[app.runPost.focus];
  return e && e.code && (e.file || 'stdout') === (app.runPost.file || 'stdout') ? e.code : null;
}
function ppStep() {  // (as ppCode: of which step script it is)
  const e = app.runPost && app.runPost.form && Number.isInteger(app.runPost.focus) && (app.runPost.form.extract || [])[app.runPost.focus];
  return e && e.step && (e.file || 'stdout') === (app.runPost.file || 'stdout') ? e.step : null;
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
    <select id="pp-run" style="width:auto;max-width:70%">${(app.runPost.realRuns || []).map(r => `<option value="${ppRowKey(r)}" ${fs && ppRowKey({id: fs.run, sub: fs.sub}) === ppRowKey(r) ? 'selected' : ''}>${isPoints(app.runData) ? '#' : 'run '}${r.id}: ${esc(tT(r.target))} · ${esc(r.slug)}${r.rep === 1 ? '' : r.rep ? ' · r' + r.rep : ' · #' + r.id} (${esc(r.state)})</option>`).join('')}</select>
    ${ppFileSelect(app.runPost.file, 'id="pp-file" style="width:auto"', 'the file shown')}
    ${fs && fs.files && fs.files.length > 1 ? `<select id="pp-rel" class="mono" style="width:auto;max-width:40%" title="${fs.files.length} files match ${esc(fs.pattern)}: the one shown (✓: read by the values of this file)">${fs.files.map(x => `<option value="${esc(x)}" ${x === fs.rel ? 'selected' : ''}>${esc(shPath(x))}${(fs.used || []).includes(x) ? ' ✓' : ''}</option>`).join('')}</select><span class="meta">${fs.files.length} files match <code>${esc(fs.pattern)}</code></span>` : ''}</div>`;
  const cur = isCurrent(), pts = isPoints(app.runData), sel = r => ppSelected(f, r.name), counted = r => !r.off && !asideOf(r), isIn = r => sel(r) && (cur ? counted(r) : r.in !== false);  // (others chosen, Data: those; the tick stays whether it counts)
  const each = runs.filter(r => !r.nth), inRuns = each.filter(isIn), unticked = each.filter(r => r.off).length;  // (each run once: one with a result for each Nf has a row of each)
  const counts = cols.map(v => [v, new Set(runs.filter(r => isIn(r) && (r.metrics[v.k] !== undefined || (r.derived || {})[v.k] !== undefined)).map(ppRowKey)).size]);
  const by = (o.by || []).filter(n => runs.some(r => r.by && n in r.by));
  const legend = fs && fs.text !== undefined ? vals.filter(v => (v.e.file || 'stdout') === (app.runPost.file || 'stdout')).map(v => {
    const n = v.n, e = v.e, sp = fs.spans.filter(s => s.name === n), c = `<code>${vLabel(v)}</code>`, rd = (fs.reads || {})[n];
    if (rd && !rd.includes(fs.rel)) return `<span class="meta">${c}: not read from this file: ${rd.length ? `it reads ${rd.slice(0, 3).map(x => `<code>${esc(shPath(x))}</code>`).join(', ')}${rd.length > 3 ? ` and ${rd.length - 3} more` : ''}` : `<span class="bad">there is no file number ${esc(e.files)}</span> (${fs.files.length} match, from 0)`}</span>`;
    if (e.how === 'csv') { const cs = sp.filter(x => !x.head), rows = cs.length, used = cs.filter(x => x.used).length, at = cs.findIndex(x => x.used) + 1;
      const which = used === rows ? 'all used' : used === 1 ? `row ${at} used` : used ? `${used} used` : `<span class="bad">none used</span>${/^\d+$/.test(String(e.match)) ? ` (there is no row ${+e.match + 1})` : ''}`;
      return `<span class="${rows ? 'meta' : 'bad'}">${c}: ${rows ? `column ${esc(e.column)}, ${rows} row${rows > 1 ? 's' : ''}${rows > 1 || !used ? `: ${which}` : ''}` : sp.length ? 'the column is empty' : `no column ${esc(e.column)}`}</span>`; }
    return e.how && e.how !== 'regex' ? `<span class="meta">${c}: ${esc(PP_HOW[e.how][0])}</span>` : `<span class="${sp.length ? 'meta' : 'bad'}">${c}: ${sp.length ? `${sp.length}${sp.length >= 500 ? '+' : ''} match${sp.length > 1 ? 'es' : ''}` : 'no match'}</span>`;
  }).join(' · ') : '';
  const fileView = !fs ? '' : fs.text === undefined ? `<p class="meta">This run has no file <code>${esc(fs.pattern)}</code>${fs.files && fs.files.length ? '' : ' (not written, or not copied back)'}.</p>`
    : `<div class="meta" style="margin:4px 0">${legend}${fs.size > fs.text.length ? ` · the first ${fs.text.length} of ${fs.size} characters shown` : ''} <span class="pmkey"><mark class="pm">match</mark> <mark class="pm grp">( )</mark> <mark class="pm used grp">used</mark></span></div>
      ${textView(ppHighlight(fs.text, fs.spans || [], ppFocusName()), `id="pp-text" style="max-height:40vh" title="${app.runPost.pending ? 'trying what you wrote…' : ''}"`, 'pptext' + (app.runPost.pending || app.runPost.err ? ' stale' : ''))}`;
  // (a run of several points whose points all got the same value: marked, said why if its file is the same for each)
  const grp = r => `${r.id}\u0000${(r.values || {}).code || ''}\u0000${JSON.stringify(r.by || {})}`, inGrp = {};
  for (const r of runs) if (r.run_slug) (inGrp[grp(r)] = inGrp[grp(r)] || []).push(r);
  const sameAll = (r, k) => { const g = r.run_slug && inGrp[grp(r)]; return !!g && g.length > 1 && g.every(x => x.metrics[k] !== undefined && JSON.stringify(x.metrics[k]) === JSON.stringify(r.metrics[k])); };
  const sameWhy = (r, n) => { const x = (o.same_file || []).find(y => y.name === n && (!y.code || y.code === (r.values || {}).code)); return x ? `it ${x.why}` : 'do they read the same file?'; };
  const cell = (r, n, k, v, kind) => v !== undefined && !kind && sameAll(r, k) ? `<td class="num mono same" title="${esc(`the same in all ${inGrp[grp(r)].length} points of attempt ${r.id}: ${sameWhy(r, n)}`)}">${esc(typeof v === 'number' ? String(+v.toPrecision(8)) : Array.isArray(v) ? JSON.stringify(v) : String(v))} ⚠</td>` : v === undefined ? `<td class="num nf" title="${esc((r.problems || []).filter(p => p.startsWith(n + ':')).join('\n') || 'not found')}">—</td>` : `<td class="num mono">${esc(typeof v === 'number' ? String(+v.toPrecision(8)) : Array.isArray(v) ? JSON.stringify(v) : String(v))}</td>`;
  const allIn = runs.every(r => !sel(r) || asideOf(r) || counted(r));
  const table = runs.length ? `<div class="meta" style="margin-top:8px">${o.total > each.length ? `the first ${each.length} of ${o.total} finished runs` : `${each.length} run${each.length !== 1 ? 's' : ''}`}${by.length ? ` (a row for each ${by.map(n => `<code>${esc(n)}</code>`).join(', ')})` : ''}${o.target ? ` on <b>${esc(tT(o.target))}</b>` : ''}${o.warmup ? ` (${repsText()}) ${repsHtml(o.warmup)}` : ''}${cur ? '' : ' of those chosen'} · <b>${inRuns.length} ${cur ? 'in the results' : 'taken'}</b>${unticked ? ` · ${unticked} ${cur ? 'unticked' : 'that do not count'} <button class="small" data-ppall>tick all again</button>` : ''}${counts.length ? ' · found: ' + counts.map(([v, k]) => `<span class="${k < inRuns.length ? 'bad' : ''}"><code>${vLabel(v)}</code> in ${k} of ${inRuns.length}</span>`).join(', ') : ''}</div>
    <div class="wrap" style="max-height:40vh;overflow:auto"><table class="runs"><tr><th><input type="checkbox" data-ppinall ${allIn ? 'checked' : ''} title="${cur ? 'all the runs shown in the results, or none' : 'all the runs shown count, or none'}"></th><th>${pts ? 'attempt' : 'run'}</th><th>${targetFilter('data-ppfilter', o.targets || {}, o.target || '', 'machine')}</th><th>point</th><th>rep</th>${by.map(n => `<th class="num" title="from the file: a value of each result">${esc(n)}</th>`).join('')}${cols.map(v => `<th class="num" title="${esc(v.k)}">${vLabel(v)}${showUnit(v.e) ? `<br><span class="meta">${esc(showUnit(v.e))}</span>` : ''}</th>`).join('')}${dcols.map(d => `<th class="num" title="derived: ${esc(d.k)}">${esc(d.x.name)}${showUnit(d.x) ? `<br><span class="meta">${esc(showUnit(d.x))}</span>` : ''}</th>`).join('')}</tr>
    ${runs.map(r => { const s = sel(r), off = asideOf(r); return `<tr${ROW_TAB} data-pprun="${ppRowKey(r)}" class="${fs && ppRowKey({id: fs.run, sub: fs.sub}) === ppRowKey(r) ? 'sel' : ''}${r.nth ? ' nth' : ''}" style="cursor:pointer${isIn(r) ? '' : ';opacity:.45'}" title="${esc((r.problems || []).join('\n'))}"><td>${r.nth ? '' : `<input type="checkbox" data-ppin="${ppRowKey(r)}" aria-label="${esc(`attempt ${r.id}: ${r.slug}`)}" ${s && counted(r) ? 'checked' : ''} ${s ? '' : 'disabled'} title="${s && off ? esc(`It does not count: ${off} (tick: this run counts by itself, its Try or Run stays not to count)`) : s ? 'it counts: a repeat of its point, in the results (untick: not to count, at once; Run… then submits another)' : 'does not match the runs above: not in the results'}">`}</td><td>${r.id}</td><td>${esc(tT(r.target))}</td><td class="mono">${esc(r.slug)}</td><td data-sort="${r.rep ?? ''}" style="white-space:nowrap">${repText(r)}${warmBadge(r)}${off ? ` <span class="badge gone" title="${esc(off)}">does not count</span>` : ''}${isOutdated(r) ? ' ' + (pts ? pBadge('outdated', outdatedOf(r).join('; ')) : oldBadge(r.id, outdatedOf(r))) : r.accepted ? ' ' + (pts ? '<span class="badge">accepted</span>' : accBadge(r.id, r.accepted)) : ''}</td>${by.map(n => `<td class="num mono">${esc(r.by && n in r.by ? r.by[n] : '')}</td>`).join('')}${cols.map(v => r.metrics[v.k] === undefined && r.derived && r.derived[v.k] !== undefined ? cell(r, v.n, v.k, r.derived[v.k], 'derived') : cell(r, v.n, v.k, r.metrics[v.k])).join('')}${dcols.map(d => cell(r, d.x.name, d.k, r.derived[d.k], 'derived')).join('')}</tr>`; }).join('')}</table></div>` : '';
  // (no runs shown: none finished yet, or outdated ones (or warm-up ones) left out: the boxes, to show them)
  const left = cur ? leftOutText(o.left) : '';  // (the data points Current leaves out)
  const none = runs.length || o.error ? '' : `<div class="meta" style="margin:0 0 6px">No ${cur ? left ? 'current ' : '' : 'such '}finished runs${o.target ? ` on <b>${esc(tT(o.target))}</b>` : ''}${o.warmup ? ` (${repsText()}) ${repsHtml(o.warmup)}` : ''}${left ? `: ${left}` : cur ? '' : ' (Data above)'}${!cur || left || o.warmup ? '' : ' yet: the values are tried on their copied-back files once runs have finished'}</div>`;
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
      group: how === 'regex' && val(r, 'group') !== (rxGroups(d).length ? '1' : '0') ? val(r, 'group') : '', code: val(r, 'code'), step: val(r, 'step'), where: how === 'csv' ? val(r, 'where').trim() : '', by: (b => how === 'csv' && b ? JSON.parse(b.dataset.on) : [])(r.querySelector('[data-ppby]'))}; });
  const derive = rows('derive').map(r => ({name: val(r, 'name').trim(), expr: val(r, 'expr').trim(), unit: val(r, 'unit').trim(), show: val(r, 'show').trim(), code: val(r, 'code'), step: val(r, 'step')}));
  const c = ed.querySelector('[data-ppcombine]');
  const sel = ed.querySelector('[data-ppsel]');
  return {extract, derive, combine: c ? c.value : app.runPost.form.combine, only: sel ? sel.value : app.runPost.form.only || '', codes: app.runPost.form.codes || []};
}
// Runs ([[id, a point of it or null]]) not to count any more (off), or again: at once, not part of Save
export async function dontCount(runs, off) {
  const name = app.runSel, of = ((app.runPost || {}).out || {}).runs || [];
  if (!runs.length) return updatePostLive();
  for (const r of of) if (runs.some(([id, slug]) => id === r.id && (slug === null || slug === r.slug))) r.off = off;
  if (app.runTab === 'process') updatePostLive();
  try { await api(`/api/study/${encodeURIComponent(name)}/dont_count`, {runs, off}); } catch (e) { toastError(e); }
  if (app.runSel !== name || !app.runPost) return;
  if (app.runPlot) { app.runPlot.out = null; app.runPlot.cache = []; app.runPlot.pick = null; }  // (tried anew, with the places the others have now)
  if (app.runTab === 'plot') { app.runPost.out = null; loadPlotData(); } else schedulePostPreview(0);
  return loadRun(true);
}
function schedulePostPreview(ms = 350) { clearTimeout(app.runPost.timer); app.runPost.pending = true; app.runPost.timer = setTimeout(() => unpressed(loadPostPreview), ms); }
export async function loadPostPreview() {
  if (!app.runPost || !app.runPost.form || app.runPost.name !== app.runSel) return;
  clearTimeout(app.runPost.timer);
  const seq = ++app.runPost.seq;
  if (ppCode() !== app.runPost.sentCode && app.runPost.run) app.runPost.run = String(app.runPost.run).split('.')[0];  // (a value of another code: its point of the run)
  app.runPost.sentCode = ppCode(); app.runPost.sentStep = ppStep();
  app.runPost.busy = true;
  const data = app.runPost.data = dataNow();
  const heads = [...new Set(app.runPost.form.extract.filter(e => e.how === 'csv').map(e => e.file || 'stdout'))];  // (their columns: for ▾)
  const post = {...ppPost(app.runPost.form), combine: app.runPost.form.combine, only: app.runPost.form.only || ''};
  let out;
  try { out = await api(`/api/study/${encodeURIComponent(app.runSel)}/process`, {post, run: app.runPost.run || null, file: app.runPost.file, code: ppCode(), step: ppStep(), rel: app.runPost.rel || null, heads, target: app.runPost.target || null, reps: repsArg(), data}); }
  catch (e) { out = {error: e.message}; }
  if (seq !== app.runPost.seq) return;  // (a newer one is under way)
  app.runPost.busy = false; app.runPost.pending = false;
  if (out.error && app.runPost.out && !app.runPost.out.error) app.runPost.err = out.error;  // (the last good result stays, faint)
  else { app.runPost.err = null; app.runPost.out = out; }
  if (out.runs) app.runPost.realRuns = out.runs.filter(r => !r.nth).map(r => ({id: r.id, sub: r.sub, target: r.target, slug: r.slug, rep: r.rep, state: r.state}));
  updatePostLive(); paintDataBar();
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
  paint(l, ppLiveHtml(), {force: true});  // (the focus kept: a run's row or its box)
  const pre = $('#pp-text');
  if (pre) {
    app.runPost.shown = shown;
    if (keep) [pre.scrollTop, pre.scrollLeft] = keep;
    const n = ppFocusName(), sel = n ? `mark[data-pn~="${CSS.escape(n)}"]` : 'mark';
    const m = n || !keep ? pre.querySelector(sel + '.used') || pre.querySelector(sel) : null;
    if (m) ppReveal(pre, m);
  }
  document.querySelectorAll('#pp-editor [data-ppby]').forEach(w => ppByPaint(w));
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
export function ppPost() {  // (the post-processing as edited, to try: every value named)
  const nm = ppNames(app.runPost.form);
  return {extract: app.runPost.form.extract.map((e, i) => ({...e, name: nm[i]})).filter(e => e.regex || e.column || e.key), derive: app.runPost.form.derive.filter(x => x.name && x.expr), combine: app.runPost.form.combine, only: app.runPost.form.only || ''};
}
// (as the server: show_unit, column_keys, split_names) the unit in the results: show, else unit; the column of each:
// its name, or of a name in several units in the results NAME [UNIT]; {name: {unit: [codes ('' every code)]}} of those
export const showUnit = x => String((x && (x.show || x.unit)) || '').trim();
export function colKeys(xs) {
  const sh = {};
  for (const x of xs) (sh[x.name] = sh[x.name] || new Set()).add(showUnit(x));
  return xs.map(x => sh[x.name].size > 1 && showUnit(x) ? `${x.name} [${showUnit(x)}]` : x.name);
}
export function splitNames(xs) {
  const out = {};
  for (const x of xs) { const u = showUnit(x); ((out[x.name] = out[x.name] || {})[u] = out[x.name][u] || []).push(x.code || ''); }
  return Object.fromEntries(Object.entries(out).filter(([, us]) => Object.keys(us).length > 1));
}
export const unitsText = (n, us) => Object.entries(us).map(([u, cs]) => `<code>${esc(u ? `${n} [${u}]` : n)}</code> (${cs.map(c => esc(c ? cT(c) : 'every code')).join(', ')})`).join(', ');
const exprNames = ex => [...new Set((String(ex || '').match(/\b[A-Za-z_]\w*\b(?!\s*\()/g) || []))];
// a value taken or a derived column of a name an earlier one has too (as the server's check_columns): of another code,
// one column if in the same unit in the results, else one of each unit (a click: all in one unit); of the same code or
// of every code: an error. Its unit not convertible into the one in the results, a derived column using a name in
// several units: an error
function ppColHtml(kind, i) {
  const f = app.runPost.form || {}, all = [...(f.extract || []).map(x => ['value taken', x]), ...(f.derive || []).map(x => ['derived column', x])];
  const at = (kind === 'derive' ? (f.extract || []).length : 0) + i, [, e] = all[at] || [], n = e && String(e.name || '').trim();
  if (!n) return '';
  const same = all.filter(([, x]) => String(x.name || '').trim() === n), of = x => (x.code ? ` of ${esc(cT(x.code))}` : ' of every code') + (x.step ? ` (step ${esc(x.step)})` : '');
  const both = (x, k) => !e[k] || !x[k] || x[k] === e[k];  // (of the same runs: code, step)
  const clash = all.slice(0, at).find(([, x]) => String(x.name || '').trim() === n && both(x, 'code') && both(x, 'step'));
  if (clash) return `<div class="banner err" style="margin:0"><code>${esc(n)}</code> twice: the ${clash[0]} <code>${esc(n)}</code>${of(clash[1])} has the name too. A name is one column of values taken and derived columns each of another code (choose the code), or of one of every code alone</div>`;
  const u = String(e.unit || '').trim(), sh = String(e.show || '').trim(), k = e.type === 'str' ? 1 : unitFactor(u, sh);
  if (k === null) return `<div class="banner err" style="margin:0"><code>${esc(n)}</code>${of(e)} in ${esc(u)} cannot be in ${esc(sh)} in the results: not the same kind of unit (s, ms, µs, min, h; GB/s, MiB/s; GFlop/s …), or one not known</div>`;
  const conv = u && sh && sh !== u && e.type !== 'str' ? `the number ${kind === 'derive' ? 'it gives' : 'read'} (in ${esc(u)}) × ${esc(String(+k.toPrecision(12)))} in the results` : '';
  const cols = [...(f.extract || []), ...(f.derive || [])].filter(x => String(x.name || '').trim()).map(x => ({...x, name: String(x.name).trim(), src: x}));
  let bad = '';
  if (kind === 'derive') {  // (a name it uses in several units, of the runs it is of)
    const mine = m => cols.filter(x => x.name === m && x.src !== e && (!e.code || !x.code || x.code === e.code) && (!e.step || !x.step || x.step === e.step));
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
  return `<div class="banner warn" style="margin:0">Each point of a run gets the same value: it ${esc(x.why)}.${outs.length ? `<div style="margin-top:4px">${like.length ? 'Read instead' : `Output files with {${esc(miss)}} in their path`}: ${outs.map(p => `<a${asBtn()} class="phchip" data-ppusefile="${esc(p)}" data-i="${i}" title="read each point's own file: ${esc(p)}, {${esc(miss)}} filled in"><code>${esc(p)}</code></a>`).join(' ')}</div>` : ''}</div>`;
}
function rerenderPost() { const p = $('#pp'); if (p) paint(p, postHtml(), {force: true}); }
function ppFocus(t) {  // (the value whose row is being written: the file view shows its file and follows its match)
  const row = t.closest('[data-pprow="extract"]');
  if (!row) return;
  app.runPost.focus = [...$('#pp-editor').querySelectorAll('[data-pprow="extract"]')].indexOf(row);
  const fsel = row.querySelector('[data-r="file"]'), file = fsel ? fsel.value.trim() || 'stdout' : null;
  const fileNew = file && file !== (app.runPost.file || 'stdout');
  if (fileNew) { app.runPost.file = file; const ps = $('#pp-file'); if (ps) ps.value = file; }
  if (fileNew || ppCode() !== app.runPost.sentCode || ppStep() !== (app.runPost.sentStep || null)) { app.runPost.rel = null; schedulePostPreview(50); }  // (a value of another code: a point of its code)
}
