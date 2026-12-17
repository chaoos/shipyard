// The patches (tab Build): the study's edits of the code's files, its tree of files, an editor of a file
import {app} from '../app.js';
import {cT} from '../lib/names.js';
import {$, api, asBtn, esc, foldBtn, shPath} from '../lib/util.js';
import {editorTabOut} from '../lib/widgets.js';
import {blockOpen} from './build.js';
import {formCodes} from './fields.js';
import {gitDiffHtml} from './preview.js';
import {readStudyForm, updateFormTabs} from './read.js';
import {studyValues} from './summary.js';
// --- the patches: the study's edits of the code's files (git diffs of the source at the commit its builds use) -----
// A patch's added lines, and the placeholders in them: {NAME}, {NAME[i]} of the study's values are filled in for each
// point (a build per value: compile time); other braces stay as they are.
export const ptAdded = d => String(d || '').split('\n').filter(l => l.startsWith('+') && !l.startsWith('+++ ')).map(l => l.slice(1));
const ptValueNames = f => studyValues(f).map(v => v.name);
// (the values filled into the edit of a file: those it names (values), else a value used as "patch the code" only into the
// edits it names)
export const ptNamesFor = (f, file) => (p => ptValueNames(f).filter(n => p && Array.isArray(p.values) ? p.values.includes(n)
  : (us => !us.length || us.some(u => (u.patches || []).includes(file)))((f.uses || []).filter(u => u.as === 'patch' && u.value === n))))((f.patches || []).find(x => x.file === file));
function ptPlaceholders(diff, names) {  // ({used: ['{size[1]}', …], other: ['{i}', …]})
  const used = new Set(), other = new Set();
  for (const l of ptAdded(diff)) for (const m of l.matchAll(/\{([A-Za-z_]\w*)(\[\d+\])?\}/g)) (names.includes(m[1]) ? used : other).add(m[0]);
  return {used: [...used], other: [...other]};
}
export const ptMark = (html, names) => names.length ? html.replace(new RegExp(`\\{(${names.map(n => n.replace(/\W/g, '')).join('|')})(\\[\\d+\\])?\\}`, 'g'), m => `<mark class="ptph">${m}</mark>`) : html;
const ptCount = d => [(d.match(/^\+(?!\+\+ )/gm) || []).length, (d.match(/^-(?!-- )/gm) || []).length];
// (the edits opened, of this study: they stay open as the list is redrawn; one just saved opens)
const ptShown = new Set(), ptShowKey = file => `${app.runSel || ''}\0${file}`;
// (a study's input files opened: by name, they stay open as the form is redrawn; a new one is open)
export const sfFileShown = new Set(), sfFileKey = name => `${app.runSel || ''}\0${name}`;
export const sfFileSum = text => { const n = (text || '').replace(/\n$/, '').split('\n').length; return text && text.trim() ? `${n} line${n > 1 ? 's' : ''}` : 'empty'; };
export function wirePatch() {
  $('#run-view').addEventListener('click', ev => {
    const row = ev.target.closest('.srow.fcoll > .row');
    if (!row || ev.target.closest('button, input, label')) return;
    const s = row.parentElement, name = (s.querySelector('[data-r="name"]') || {}).value || '', open = s.classList.contains('closed');
    if (!open) { const t = s.querySelector('textarea[data-r="text"]'), m = s.querySelector('.fsum'); if (m && t) m.textContent = sfFileSum(t.value); }
    s.classList.toggle('closed', !open); row.querySelector('.subtog').setAttribute('aria-expanded', open); open ? sfFileShown.add(sfFileKey(name)) : sfFileShown.delete(sfFileKey(name));
  });
  $('#run-view').addEventListener('input', ev => {  // (renamed while open: stays open)
    const s = ev.target.matches('[data-r="name"]') && ev.target.closest('.srow.fcoll:not(.closed)');
    if (s) sfFileShown.add(sfFileKey(ev.target.value));
  });

  $('#run-view').addEventListener('click', ev => {  // (an edit: open, close)
    const row = ev.target.closest('.srcstep.pcoll > .row');
    if (!row || ev.target.closest('button, input, a:not(.subtog)')) return;
    const s = row.parentElement, k = ptShowKey(s.dataset.ptfile), open = s.classList.contains('closed');
    s.classList.toggle('closed', !open); row.querySelector('.subtog').setAttribute('aria-expanded', open); open ? ptShown.add(k) : ptShown.delete(k);
  });
  $('#run-view').addEventListener('input', ev => {
    if (ev.target.id === 'pt-find') { app.runPatch.find = ev.target.value; const l = $('#pt-list'); if (l) l.innerHTML = ptListHtml(); }
  });
  $('#run-view').addEventListener('keydown', ev => {
    if (ev.target.id !== 'pt-text') return;
    if (ev.key === 's' && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); return ptSave(); }
    if (ev.key === 'Tab' && !ev.shiftKey && !ev.ctrlKey && !ev.altKey) {  // (indents, as the file does: a tab or spaces)
      if (editorTabOut(ev.target)) return;  // (after Escape: the next field)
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
}
function patchEditsHtml() {
  const ps = (app.runForm && app.runForm.patches) || [];
  if (!ps.length) return '<p class="meta">No edits: the code is built as it is.</p>';
  const names = ptValueNames(app.runForm);
  return ps.map((p, i) => { const [a, r] = ptCount(p.diff), ph = ptPlaceholders(p.diff, ptNamesFor(app.runForm, p.file));
    const phs = (ph.used.length ? `<div class="meta">fills in ${ph.used.map(x => `<code>${esc(x)}</code>`).join(', ')} for each point: compile time, a build per value${ph.used.length > 1 ? ' (combination)' : ''}</div>` : '')
      + (ph.other.length ? (([el, no]) => (el.length ? `<div class="meta">${el.map(x => `<code>${esc(x)}</code>`).join(', ')}: a value used as patch of other edits (<a${asBtn()} data-sftab="varies">What varies</a>), left as ${el.length > 1 ? 'they are' : 'it is'} here</div>` : '')
        + (no.length ? `<div class="meta">${no.map(x => `<code>${esc(x)}</code>`).join(', ')}: no value of the study, left as ${no.length > 1 ? 'they are' : 'it is'}</div>` : ''))(
        [ph.other.filter(x => names.includes(x.replace(/^\{(\w+).*$/, '$1'))), ph.other.filter(x => !names.includes(x.replace(/^\{(\w+).*$/, '$1')))]) : '');
    return `<div class="srcstep pcoll${ptShown.has(ptShowKey(p.file)) ? '' : ' closed'}" data-ptfile="${esc(p.file)}"><div class="row"><a${foldBtn(ptShown.has(ptShowKey(p.file)), p.file)} class="subtog" title="open / close: its diff">▸</a><span class="num">${i + 1}</span><code>${esc(shPath(p.file))}</code>${ph.used.length ? ` <span class="meta ptsum" title="a build per value">fills in ${ph.used.map(esc).join(', ')}</span>` : ''}<span class="meta"><span class="good">+${a}</span> <span class="bad">−${r}</span></span>
      <span style="margin-left:auto"></span>${p.code || formCodes(app.runForm).length > 1 ? `<span class="pill${p.code ? '' : ' bad'}" title="the code it edits">${esc(p.code ? cT(p.code) : 'which code?')}</span>` : ''}<button class="small" data-ptopen="${esc(p.file)}" data-ptcode="${esc(p.code || '')}">Edit</button><button class="small" data-ptrm="${i}" title="Remove this edit: the file as it is in the code">Remove</button></div>
      ${phs}<pre class="log sdiff" style="max-height:40vh">${ptMark(gitDiffHtml(p.diff.replace(/\n$/, '')), ptNamesFor(app.runForm, p.file))}</pre></div>`; }).join('');
}
function ptListHtml() {
  const P = app.runPatch, q = P.find.trim().toLowerCase(), edited = new Set(((app.runForm && app.runForm.patches) || []).filter(ptMine).map(p => p.file));
  if (!P.files) return '';
  if (P.browse && !q) return '';
  const hits = q ? P.files.filter(f => f.toLowerCase().includes(q)) : P.files.length <= 40 ? P.files : [];
  if (!hits.length) return `<p class="meta">${q ? 'No file of the source has that in its path.' : `${P.files.length} files: type a part of the path.`}</p>`;
  return `<div class="ptlist">${hits.slice(0, 60).map(f => `<a${asBtn()} data-ptopen="${esc(f)}" class="${P.open && P.open.file === f ? 'on' : ''}">${esc(f)}${edited.has(f) ? ' <span class="good">✎ edited</span>' : ''}</a>`).join('')}${hits.length > 60 ? `<p class="meta">… and ${hits.length - 60} more: type more of the path</p>` : ''}</div>`;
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
      return row(depth, `<a${asBtn()} aria-expanded="${open}" data-ptdir="${esc(p)}">${open ? '▾' : '▸'} ${esc(n)}/${mark}</a>`) + (open ? walk(p, depth + 1) : ''); }).join('')
      + d.files.map(n => { const p = at + n;
        return row(depth, `<a${asBtn()} data-ptopen="${esc(p)}" class="${P.open && P.open.file === p ? 'on' : ''}">${esc(n)}${edited.includes(p) ? ' <span class="good">✎ edited</span>' : ''}</a>`); }).join('');
  };
  return `<div class="ptlist pttree">${walk('', 0)}</div>`;
}
function ptEditorHtml() {
  const o = app.runPatch.open;
  if (!o) return '';
  if (o.busy) return '<p class="meta pulse">opening…</p>';
  if (o.loadErr) return `<div class="banner err">${esc(o.loadErr)}</div>`;
  return `<div class="pteditor"><div class="row" style="margin:6px 0"><b><code>${esc(shPath(o.file))}</code></b><span class="meta">at ${esc(o.sha)}</span>
      <span style="margin-left:auto"></span><button class="primary${o.saving ? ' busy' : ''}" data-ptsave ${o.saving ? 'disabled' : ''} title="Save edit (Ctrl+S)">Save edit</button><button data-ptclose>Close</button></div>
    ${o.error ? `<div class="banner warn">${esc(o.error)}</div>` : ''}
    ${(names => names.length ? `<div class="row meta" style="margin:4px 0;gap:6px">a value in a line you add or change is filled in for each point (a build per value): ${names.map(n => `<a${asBtn()} class="phchip" data-ptph="{${esc(n)}}" title="Insert {${esc(n)}} at the cursor (a part of 8x4x2: {${esc(n)}[0]}, {${esc(n)}[1]}, …)"><code>{${esc(n)}}</code></a>`).join(' ')}</div>` : '')(ptValueNames(app.runForm || {}))}
    <textarea id="pt-text" class="mono" aria-describedby="ced-keys" title="Tab indents; Esc then Tab leaves" rows="28" spellcheck="false" wrap="off">${esc(o.text)}</textarea>
    <div class="meta" id="pt-msg">${esc(o.msg || '')}</div></div>`;
}
export function patchHtml() {
  const P = app.runPatch, f = app.runForm || {};
  if (app.runFormTab === 'build' && blockOpen('patches', (f.patches || []).length > 0) && !P.busy && (!P.files && !P.err || P.key !== ptKey())) setTimeout(loadPatchFiles, 0);  // (shown: its files)
  const finder = P.err ? `<div class="banner err">${esc(P.err)}</div>` : !P.files ? `<p class="meta${P.busy ? ' pulse' : ''}">${P.busy ? 'the files of the source…' : ''}</p>`
    : `<div class="row"><button data-ptbrowse class="${P.browse ? 'on' : ''}" title="The source as a tree of folders: choose a file in it">${P.browse ? 'Hide the tree' : 'Browse…'}</button>
        <input type="text" id="pt-find" value="${esc(P.find)}" placeholder="or find a file: part of its path (e.g. main.c)" spellcheck="false" class="mono" style="flex:1">
        ${(fc => fc.length > 1 ? `<span class="segs" style="margin-bottom:0" title="whose source: an edit is of one code">${fc.map(x => `<a${asBtn(x === ptCodeOf())} class="${x === ptCodeOf() ? 'on' : ''}" data-ptpcode="${esc(x)}">${esc(cT(x))}</a>`).join('')}</span>` : '')(formCodes(app.runForm))}
        <span class="meta">${esc(cT(P.code))}:${esc(P.variant)} at ${esc(P.sha)} · ${P.files.length} files</span></div><div id="pt-tree">${ptTreeHtml()}</div><div id="pt-list">${ptListHtml()}</div>`;
  return `<div class="subhead">Edits <span class="help">applied in this order, each the change of one file (git diff); a build of the code without them, or with others, is a build of its own. A value of the study in a line added or changed (<code>{N}</code>, <code>{size[1]}</code>) is filled in for each point: a build per value, as a value used at compile time</span></div>
    <div id="pt-edits">${patchEditsHtml()}</div>
    <div class="notform"><div class="subhead">Edit a file <span class="help">of the source the study builds: its first variant${(f.variants || []).length > 1 ? ' (the others get the same edits: they must apply there too)' : ''}, at the commit its builds use (pinned, or the variant's now)</span></div>
    ${finder}<div id="pt-editor">${ptEditorHtml()}</div></div>`;
}
const ptCodeOf = () => { const fc = formCodes(app.runForm); return fc.length > 1 ? (fc.includes(app.runPatch.pcode) ? app.runPatch.pcode : fc[0]) : ''; };  // (several codes: whose source the tab edits)
const ptForm = () => ({...readStudyForm(), patch_code: ptCodeOf()});
const ptMine = x => (x.code || '') === ptCodeOf();
const ptKey = () => { const f = readStudyForm() || {}, c = ptCodeOf(); return JSON.stringify([f.code, c, (((f.variants_of || {})[c]) || f.variants || [])[0], f.commit]); };
export async function loadPatchFiles(force) {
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
  app.runFormDirty = true;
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
    else { const e = {file: o.file, diff: r.diff, ...(pc ? {code: pc} : {}), ...(i >= 0 && Array.isArray(ps[i].values) ? {values: ps[i].values} : {})}; if (i >= 0) ps[i] = e; else ps.push(e); const [a, rm] = ptCount(r.diff); o.msg = `saved as an edit (+${a} −${rm}): listed above; the study's Save keeps it`; }
    ptShown.add(ptShowKey(o.file));
    app.runForm.patches = ps; o.saved = text; o.error = null; ptChanged();
  } catch (err) { o.msg = err.message; }
  o.saving = false; if (b) { b.disabled = false; b.classList.remove('busy'); }
  const m = $('#pt-msg'); if (m) m.textContent = o.msg;
}
