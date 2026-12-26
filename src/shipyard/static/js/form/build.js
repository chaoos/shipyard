// The tab Build: the changes to the build (of each code: its branch, the patches, markers in files, scripts on the
// source, CMake and make arguments, the targets built), the line over them, and the builds the runs need; the programs
// of a build (for the job script)
import {app} from '../app.js';
import {progText} from '../builds/detail.js';
import {buildBadge} from '../history.js';
import {buildT, cT, tT} from '../lib/names.js';
import {paint} from '../lib/paint.js';
import {oneWindow} from '../lib/phone.js';
import {toast} from '../lib/toast.js';
import {$, api, asBtn, esc, itemsHtml, shPath, valText} from '../lib/util.js';
import {comboHtml} from '../lib/widgets.js';
import {runMeta} from '../runs/study.js';
import {renderRunInnerKeep} from '../runs/view.js';
import {axisValues, buildIds, curUnit, errHtml, formCodes, formRuns, sfld} from './fields.js';
import {buildInfo, insertPlaceholder} from './jobs.js';
import {callPreviewHtml, srcCheckHtml} from './model.js';
import {loadPatchFiles, patchHtml} from './patch.js';
import {buildFactors, buildNames, calcUses, phUses} from './phnames.js';
import {overviewText} from './points.js';
import {schedulePreview} from './preview.js';
import {readStudyForm, updateFormTabs} from './read.js';
import {studyValues} from './places.js';
import {addRefValue, summaryHtml} from './summary.js';
// --- the changes to the build ([build] of each code, [[patch]]): each a block, open when it has something, else as
// opened or closed by hand (kept as the form is drawn anew)
const bOpen = new Map(), bKey = k => `${app.runSel || ''}\0${k}`;
export const blockOpen = (k, has) => bOpen.has(bKey(k)) ? bOpen.get(bKey(k)) : has;
export const buildOf = (f, c) => ({ref: '', markers: [], scripts: [], cmake_args: [], make_args: [], target: '', ...((f.build || {})[c] || {})});
// the values a change to the build takes: the study's own (not those in one run), and the computed ones worked out of
// them only (studies/build.py own_computed: not of the code, the variant, a run's {nodes} …)
function buildValues(f) {
  const one = new Set((f.axes || []).filter(a => a.one_run).map(a => String(a.name || '').trim()));
  const known = new Set(studyValues(f).map(v => v.name).filter(n => !one.has(n))), out = [...known];
  for (const c of f.computed || []) {
    const n = String(c.name || '').trim();
    if (n && !known.has(n) && [...calcUses(c.expr), ...phUses(c.expr)].every(u => known.has(u.name))) { known.add(n); out.push(n); }
  }
  return out;
}
function block(key, title, has, sum, body) {
  return `<details class="bblock" data-bblock="${esc(key)}"${blockOpen(key, has) ? ' open' : ''}><summary><b>${title}</b> <span class="meta" data-bsum="${esc(key)}">${sum}</span></summary><div class="bbody">${body}</div></details>`;
}
const addBtn = (kind, c, label, title) => `<button class="small" data-badd="${kind}" data-c="${esc(c)}" title="${esc(title)}">${label}</button>`;
const rmBtn = (kind, c, i) => `<button class="small" data-brm="${kind}" data-c="${esc(c)}" data-i="${i}">Remove</button>`;
const PREV_BTN = '<button class="small" data-ssrcprev title="Try the changes to the source on a copy of it (here, not on the machine) and show what each changes">Preview the change</button>';
const n1 = (k, w) => `${k} ${w}${k !== 1 ? 's' : ''}`;
// a block's words beside its title: what it has (none: what it is then)
function bSum(f, c, kind) {
  const b = buildOf(f, c), tg = String(b.target || '');
  const xs = kind === 'cmake_args' || kind === 'make_args' ? b[kind].filter(a => String(a).trim()) : b[kind];
  return {ref: () => b.ref.trim() ? `<code>${esc(b.ref.trim())}</code>` : "the variant's", target: () => tg.trim() ? `<code>${esc(tg.trim())}</code>` : 'everything (as the code builds)',
    patches: () => (ps => ps.length ? n1(ps.length, 'file') + ' edited' : 'none')(f.patches || [])}[kind]?.() ?? (xs.length ? `${xs.length}` : 'none');
}
// The values used in texts, and what each gives for the first values of the runs ([label, text]: label → the text filled
// in): of the preview's runs (as typed: one value of What varies), at most 4
function givesHtml(f, items) {
  const re = /\{([A-Za-z_]\w*)(?:\[(\d+)\])?\}/g, names = [...new Set(items.flatMap(([, t]) => phUses(t).map(u => u.name)))];
  if (!names.length || !items.length) return '';
  const pts = ((app.runPrev && app.runPrev.runs) || []).filter(r => (r.rep || 1) === 1).flatMap(r => r.subs || [r]).map(x => ({...(x.values || {}), ...(x.computed || {})}));
  const ax = names.length === 1 && (f.axes || []).find(a => a.name.trim() === names[0]);
  const all = ax ? axisValues(ax).map(v => ({[names[0]]: v.trim()})) : [...new Map(pts.filter(p => names.every(n => p[n] !== undefined && p[n] !== null)).map(p => [JSON.stringify(names.map(n => valText(p[n]))), p])).values()];
  if (!all.length) return `<div class="bgives meta">${names.map(n => `<code>{${esc(n)}}</code>`).join(', ')}: a build per value; what each gives shows once the form gives runs</div>`;
  const fill = (t, v) => String(t).replace(re, (m, n, i) => v[n] === undefined || v[n] === null ? m : i === undefined ? valText(v[n]) : (valText(v[n]).split('x')[+i] ?? m));
  const lines = all.slice(0, 4).map(v => `${names.map(n => `${n}=${valText(v[n])}`).join(' ')}: ${items.map(([l, t]) => (l ? l + ' → ' : '') + fill(t, v)).join(' · ')}`);
  return `<div class="bgives"><span class="meta">a build per value; ${all.length > 4 ? `the first 4 of ${all.length}` : 'each'}:</span><pre class="log">${esc(lines.join('\n'))}</pre></div>`;
}
// what the fields of a kind give (below its block), as typed
function kindGives(f, c, kind) {
  const b = buildOf(f, c);
  if (kind === 'ref') return givesHtml(f, b.ref.trim() ? [['', b.ref.trim()]] : []);
  if (kind === 'markers') return givesHtml(f, b.markers.filter(m => String(m.marker || '').trim()).map(m => [`${m.marker.trim()} in ${String(m.file || '').trim()}`, m.text || '']));
  if (kind === 'cmake_args' || kind === 'make_args') return givesHtml(f, b[kind].filter(a => String(a).trim()).map(a => ['', String(a).trim()]));
  return '';
}
// how a script on the source is called, for the first values it is given (none: once, the same for every build)
function scriptCall(s, f) {
  const vs = (s.values || []).filter(Boolean), repo = s.src === 'repo';
  if (vs.length) return callPreviewHtml({...s, values: vs}, f);
  const exe = s.lang === 'python' ? 'python3' : 'bash';
  return `<span class="meta">How it is called, in the source directory after the checkout (before configuring), the same for every build:</span><pre class="log" data-lang="sh">${esc(repo ? `${exe} ${String(s.file || '').trim() || 'PATH'} ${String(s.args || '').trim()}`.trim() : s.lang === 'python' ? 'python3 - <<EOF   # the script above' : 'bash -c "the script above"')}</pre>`;
}
function markerRow(m, c, i) {
  return `<div class="srow brow" data-srow="markers"><div class="row">
    <input type="text" data-r="file" value="${esc(m.file || '')}" placeholder="include/config.h.in" spellcheck="false" class="mono" style="width:200px" title="the file, a path in the code's repository: config.h.in is written to config.h, another file is changed in place">
    <input type="text" data-r="marker" value="${esc(m.marker || '')}" placeholder="@BLOCK@" spellcheck="false" class="mono" style="width:130px" title="the marker the file has: each is replaced">
    <span class="meta">→</span><input type="text" data-r="text" value="${esc(m.text || '')}" placeholder="{block}" spellcheck="false" class="mono" style="flex:1;min-width:140px" title="what it becomes: the study's values in it ({block}, {size[1]}) make a build per value">
    ${PREV_BTN}${rmBtn('markers', c, i)}</div></div>`;
}
function scriptRow(s, c, i, f) {
  const repo = s.src === 'repo', names = buildValues(f), sel = (s.values || []).filter(Boolean), lang = s.lang || (repo && /\.py$/.test(s.file || '') ? 'python' : 'shell');
  const vals = `<details class="mval" data-mvals><summary class="mono" title="the values it is given, as $NAME (the first also $VALUE): a build per value">${esc(sel.join(', ') || 'no values')}</summary><div class="mval-list"><div class="meta">the values it is given (<code>$NAME</code>; the first also <code>$VALUE</code>)</div>${
    names.map(n => `<label><input type="checkbox" data-mv value="${esc(n)}" ${sel.includes(n) ? 'checked' : ''}> <code>${esc(n)}</code></label>`).join('') || '<div class="meta">no values yet (What varies)</div>'}${
    sel.filter(n => !names.includes(n)).map(n => `<label><input type="checkbox" data-mv value="${esc(n)}" checked> <code>${esc(n)}</code> (no such value)</label>`).join('')}</div></details>`;
  return `<div class="srow brow" data-srow="scripts"><div class="row">
    <select data-r="src" title="where the script is">${[['here', 'written here'], ['repo', 'a script of the code (its repository)']].map(([x, l]) => `<option value="${x}" ${x === (repo ? 'repo' : 'here') ? 'selected' : ''}>${l}</option>`).join('')}</select>
    ${repo ? `<span class="meta">path</span><input type="text" data-r="file" value="${esc(s.file || '')}" placeholder="tools/set_size.py" spellcheck="false" class="mono" style="width:190px" title="its path in the code's repository">` : ''}
    <select data-r="lang" title="what runs it">${[['shell', repo ? 'bash' : 'shell (bash)'], ['python', repo ? 'python3' : 'Python']].map(([x, l]) => `<option value="${x}" ${x === lang ? 'selected' : ''}>${l}</option>`).join('')}</select>
    <span class="meta">given</span>${vals}<span style="flex:1"></span>${PREV_BTN}${rmBtn('scripts', c, i)}</div>
    ${repo ? `<div class="row argsrow"><span class="meta">arguments</span><input type="text" data-r="args" value="${esc(s.args || '')}" placeholder="--size {size}" spellcheck="false" class="mono" style="flex:1;min-width:240px" title="what it is called with, as on a command line: the study's values in it ({size}, {size[0]}) make a build per value"></div>
      <div class="srcchk" data-srcfile="${esc(s.file || '')}">${srcCheckHtml(s.file)}</div>`
      : `<textarea data-r="text" data-lang="${lang === 'python' ? 'py' : 'sh'}" class="mono" rows="${Math.min(14, (s.text || '').split('\n').length + 2)}" spellcheck="false" placeholder="${lang === 'python' ? "import os, re\np = 'src/params.h'\ntext = open(p).read()\nopen(p, 'w').write(re.sub(r'#define N .*', '#define N ' + os.environ['N'], text))" : 'sed -i "s/^#define N .*/#define N $N/" src/params.h'}">${esc(s.text || '')}</textarea>`}
    <div class="callprev" data-bcall="${i}">${scriptCall({...s, lang}, f)}</div></div>`;
}
const argRow = (a, kind, c, i) => `<div class="row brow" data-srow="${kind}"><input type="text" data-r="arg" value="${esc(a)}" placeholder="${kind === 'cmake_args' ? '-DPROBLEM_SIZE={size}' : 'BLOCK={block}'}" spellcheck="false" class="mono" style="flex:1" title="${kind === 'cmake_args' ? 'an argument of the cmake call' : 'an argument of make'}: the study's values in it make a build per value">${rmBtn(kind, c, i)}</div>`;
// (the code's branches and tags: a pick adds one to the values of a value the branch has)
function refChipsHtml(f, c, n) {
  const code = (runMeta.codes || {})[c] || {}, rk = code.ref_kinds || (code.refs || []).map(r => [r, 'branch']), ax = (f.axes || []).find(a => a.name.trim() === n), have = new Set(ax ? axisValues(ax).map(x => x.trim()) : []);
  if (!rk.length) return '<div class="srcchk meta">no branches found in the code\'s local clone</div>';
  const label = {branch: 'branches', origin: 'branches on origin', tag: 'tags'}, opts = rk.filter(([r]) => !have.has(r)).map(([r, k]) => [r, label[k] || k]);
  return `<div class="srcchk refs row" style="gap:6px"><span class="meta">add a branch or tag of ${esc(cT(c))} to ${esc(n)}:</span>${comboHtml('sf-ref-' + n.replace(/\W/g, '_'), '', opts,
    `${opts.length} branches and tags: pick, or type one (Enter)`, false, {width: '340px', pick: r => addRefValue(n, r)})}</div>`;
}
// the targets built of a code: a field (a combo of the targets found)
function buildTargetHtml(f, code) {
  const i = formCodes(f).indexOf(code), val = String(buildOf(f, code).target || '');
  const c = (runMeta.codes || {})[code] || {}, tf = c.targets_found || {}, seen = new Set(), opts = [];
  for (const [list, label] of [[c.build_targets, 'its configuration'], [tf.listed, 'build directory'], [tf.make, 'Makefile'], [tf.cmake, 'CMake files']])
    for (const x of list || []) if (!seen.has(x)) { seen.add(x); opts.push([x, label]); }
  const warn = val.trim() && !c.build_target ? `<div class="banner warn" style="margin-top:6px">${esc(cT(code))} has no <i>build target</i> command (Configuration → ${esc(cT(code))} → build target, with <code>{build_target}</code>, e.g. <code>make -j {jobs} {build_target}</code>): its builds would fail. Add it there, or build everything (empty).</div>` : '';
  return `<div class="fields">${sfld('targets', 'build_target', val, {
    html: comboHtml(`sf-build-target-${i}`, val, opts, (c.targets || []).length ? `the code's: ${c.targets.join(' ')} (empty), or pick or type targets` : c.build_target ? 'everything (empty), or pick or type targets' : 'everything (the code has no build target command)', true,
                    {attrs: 'data-b="target"', full: true}) + warn,
    hint: `the targets of the code the runs need, e.g. the one program they run: much faster than building everything. Empty: as the code builds (everything, or its own build only these targets). They replace the code's; such a build is a build of its own, without an install step unless the code has an install target. ${opts.length ? `${opts.length} targets of ${esc(cT(code))} to pick from (▾, or type to search; several separated by spaces).` : c.build_target ? `Configuration → ${esc(cT(code))} → targets, or its <i>list targets</i> command, gives targets to pick from.` : ''}`})}</div>`;
}
function patchesBlock(f) {
  const ps = f.patches || [];
  return block('patches', 'Patches', ps.length > 0, bSum(f, '', 'patches'), `<div class="hint">Edits of the files of the code, made here on the source the study builds (the commit of its builds) and applied to the checkout (<code>git apply</code>) before it is built, before the markers and scripts below: every build of the study has them. Choose a file, edit it, <i>Save edit</i>: each edit is listed with its diff, to edit again or remove. The study's <i>Save</i> keeps them (in its <code>patches/</code>).</div><div id="sf-patch">${patchHtml()}</div>`);
}
// the changes of one code, in the order a build makes them (the patches: of every code, once, where there are several)
function codeChangesHtml(f, c, multi) {
  const b = buildOf(f, c), k = x => `${c}:${x}`, tg = String(b.target || '').trim();
  const box = (kind, body) => `${body}<div data-bgives="${esc(c)}:${kind}">${kindGives(f, c, kind)}</div>`;
  const refNames = phUses(b.ref).map(u => u.name).filter(n => (f.axes || []).some(a => a.name.trim() === n));
  return `<div class="bcode" data-bcode="${esc(c)}">${multi ? `<div class="subhead">${esc(cT(c))}</div>` : ''}
    ${block(k('ref'), 'Source', !!b.ref.trim(), bSum(f, c, 'ref'), box('ref', `<div class="row"><span class="meta">branch, tag or commit</span><input type="text" data-b="ref" value="${esc(b.ref)}" placeholder="the variant's (e.g. release/{V}, or {BRANCH})" spellcheck="false" class="mono" style="flex:1" title="what its builds are of: empty, the variant's (pinned or followed as What runs where says); a value in it ({BRANCH}): a build of each"></div>${refNames.map(n => refChipsHtml(f, c, n)).join('')}`))}
    ${multi ? '' : patchesBlock(f)}
    ${block(k('markers'), 'Markers in files of the code', b.markers.length > 0, bSum(f, c, 'markers'), box('markers', `<div class="hint">A marker in a file of the source (<code>@BLOCK@</code> in <code>include/config.h.in</code>) replaced by a text, after the checkout and the patches: <code>config.h.in</code> is written to <code>config.h</code>, another file is changed in place.</div>${b.markers.map((m, i) => markerRow(m, c, i)).join('')}${addBtn('markers', c, '+ Marker', 'A marker in a file of the code, replaced')}`))}
    ${block(k('scripts'), 'Scripts on the source', b.scripts.length > 0, bSum(f, c, 'scripts'), `<div class="hint">Run in the source directory after the checkout, before configuring, in the build's environment (its modules), each value it is given as <code>$NAME</code> (the first also <code>$VALUE</code>). Written here (not filled in: braces are the shell's and Python's), or a script of the code itself: its path in the repository (checked at the commit the study builds) and its <i>arguments</i>, as on a command line, where the study's values are filled in (<code>--size {size}</code>; the parts of 2x3x4: <code>{size[0]}</code> …).</div>${b.scripts.map((s, i) => scriptRow(s, c, i, f)).join('')}${addBtn('scripts', c, '+ Script', 'A script run on the source before it is configured')}`)}
    ${block(k('cmake_args'), 'CMake arguments', b.cmake_args.length > 0, bSum(f, c, 'cmake_args'), box('cmake_args', `<div class="hint">Added to the cmake call of the code's configure command (or where it has <code>{study_cmake_args}</code>), one each: <code>-DPROBLEM_SIZE={size}</code>, <code>-DNX={size[0]}</code>.</div>${b.cmake_args.map((a, i) => argRow(a, 'cmake_args', c, i)).join('')}${addBtn('cmake_args', c, '+ Argument', 'An argument of the cmake call')}`))}
    ${block(k('make_args'), 'Make arguments', b.make_args.length > 0, bSum(f, c, 'make_args'), box('make_args', `<div class="hint">Given to make as on its command line (by <code>MAKEFLAGS</code>, or where the build command has <code>{study_make_args}</code>): <code>BLOCK={block}</code>.</div>${b.make_args.map((a, i) => argRow(a, 'make_args', c, i)).join('')}${addBtn('make_args', c, '+ Argument', 'An argument of make')}`))}
    ${block(k('target'), 'Build target', !!tg, bSum(f, c, 'target'), buildTargetHtml(f, c))}</div>`;
}
// The points of the preview's runs (their values), for the line over the changes; null: not worked out yet
const prevPoints = () => app.runPrev && app.runPrev.runs && !app.runPrev.error ? app.runPrev.runs.filter(r => (r.rep || 1) === 1).flatMap(r => r.subs || [r]).map(x => x.values || {}) : null;
const hasChanges = f => (f.patches || []).length > 0 || formCodes(f).some(c => (b => b.ref.trim() || b.markers.length || b.scripts.length || b.cmake_args.some(a => String(a).trim()) || b.make_args.some(a => String(a).trim()) || String(b.target || '').trim())(buildOf(f, c)));  // (a target alone: a build of its own too)
function overviewHtml(f) {
  const o = app.runBuilds.out, bs = o && !o.error && o.builds && app.runBuilds.sent === JSON.stringify(f) ? o.builds : null;
  const fs = buildFactors(f, Object.keys(buildNames(f))), text = esc(overviewText(prevPoints(), fs, bs, hasChanges(f)));
  if (!fs.length) return text;
  const [head, ...rest] = text.split(' → ');  // (the names in the factors: code)
  return [head.split(' × ').map(x => x.replace(/^(.*) \(/, (m, ns) => ns.split(', ').map(n => `<code>${n}</code>`).join(', ') + ' (')).join(' × '), ...rest].join(' → ');
}
export function buildTabHtml(f) {
  const fc = formCodes(f), multi = fc.length > 1, names = buildValues(f);
  const chips = names.length ? `<div class="row meta" style="gap:6px;margin:4px 0">the study's values, to write in a field (where the cursor is): ${names.map(n => `<code class="phchip"${asBtn()} data-bph="${esc(n)}" title="write {${esc(n)}} where the cursor is (a script written here: $${esc(n)})">{${esc(n)}}</code>`).join(' ')}</div>` : '';
  return `<div class="boverview" id="sf-boverview">${overviewHtml(f)}</div>
    <div class="subhead">Changes to the build <span class="help">in the order a build makes them${multi ? '; each code its own' : ''}. A value of the study in any of them (<code>{size}</code>, <code>{size[1]}</code>) makes a build per value; the others are filled into the runs (job script, input files), all values sharing one build</span></div>${chips}
    ${fc.length ? (multi ? patchesBlock(f) : '') + fc.map(c => codeChangesHtml(f, c, multi)).join('') : '<p class="meta">Choose a code first (What runs where).</p>'}
    <div class="subhead">The builds <span class="help">the runs need, on each machine: <span data-bintro>${runBuildsIntro(f)}</span>. Build them now to see that they compile (and what they install) before you submit: building goes on while you edit the other tabs. A study submitted later uses these builds (a build is named by its changes and its commit); one whose changes you change is simply no longer used</span></div>
    <div id="sf-builds">${buildsHtml()}</div>${app.runFormTab === 'build' && !app.runBuilds.out && !app.runBuilds.busy && formRuns(f) ? (setTimeout(loadBuilds, 0), '') : ''}`;
}
// The form's changes to the build as the page has them (of each code a block of fields: data-bcode)
export function readBuild(root, f0) {
  const out = {...(f0.build || {})};
  root.querySelectorAll('[data-bcode]').forEach(box => {
    const c = box.dataset.bcode, was = buildOf(f0, c), rows = k => [...box.querySelectorAll(`[data-srow="${k}"]`)];
    const val = (r, k, d = '') => { const e = r.querySelector(`[data-r="${k}"]`); return e ? e.value : d; };
    const ref = box.querySelector('[data-b="ref"]'), tg = box.querySelector('[data-b="target"]');
    out[c] = {...was, ref: ref ? ref.value : was.ref, target: tg ? tg.value : was.target,
      markers: rows('markers').map(r => ({file: val(r, 'file'), marker: val(r, 'marker'), text: val(r, 'text')})),
      scripts: rows('scripts').map((r, i) => { const w = was.scripts[i] || {};  // (the fields of the other kind: as they were)
        return {src: val(r, 'src', 'here'), lang: val(r, 'lang', 'shell'), file: val(r, 'file', w.file || ''), args: val(r, 'args', w.args || ''), text: val(r, 'text', w.text || ''),
                values: [...r.querySelectorAll('[data-mv]:checked')].map(x => x.value)}; }),
      cmake_args: rows('cmake_args').map(r => val(r, 'arg')), make_args: rows('make_args').map(r => val(r, 'arg'))};
  });
  return out;
}
// what the form is ([build] of each code, as normForm compares it: the empty rows and codes left out)
export function normBuild(f) {
  const t = v => v === undefined || v === null ? '' : String(v), out = {};
  for (const c of formCodes(f)) {
    const b = buildOf(f, c), args = k => (b[k] || []).map(a => t(a).trim()).filter(Boolean);
    const x = {ref: t(b.ref).trim(),
      markers: b.markers.filter(m => ['file', 'marker', 'text'].some(k => t(m[k]).trim())).map(m => ({file: t(m.file).trim(), marker: t(m.marker).trim(), text: t(m.text).trim()})),
      scripts: b.scripts.map(s => { const repo = s.src === 'repo';
        return {src: repo ? 'repo' : 'here', lang: t(s.lang) || (repo && /\.py$/.test(t(s.file).trim()) ? 'python' : 'shell'), file: repo ? t(s.file).trim() : '', args: repo ? t(s.args).trim() : '',
                text: repo ? '' : t(s.text).replace(/\s+$/, ''), values: [...new Set((s.values || []).map(v => t(v).trim()).filter(Boolean))]}; })
        .filter(s => s.file || s.args || s.text.trim() || s.values.length),
      cmake_args: args('cmake_args'), make_args: args('make_args'), target: t(b.target).split(/[,\s]+/).filter(Boolean).join(' ')};
    if (x.ref || x.markers.length || x.scripts.length || x.cmake_args.length || x.make_args.length || x.target) out[c] = x;
  }
  return out;
}
// a code's changes to the build in words, one each (normBuild's)
export const buildLines = x => [...(x.ref ? [`branch ${x.ref}`] : []), ...x.markers.map(m => `marker ${m.marker} in ${m.file} → ${m.text}`),
  ...x.scripts.map(s => `script ${s.src === 'repo' ? `${s.file} ${s.args}`.trim() : `written here (${s.lang}, ${n1(s.text.split('\n').length, 'line')})`}${s.values.length ? ' given ' + s.values.join(', ') : ''}`),
  ...x.cmake_args.map(a => `CMake ${a}`), ...x.make_args.map(a => `make ${a}`), ...(x.target ? [`target ${x.target}`] : [])];
export function buildChangeHtml(a, b) {  // (the Summary's changes: of each code, what came and went)
  const multi = new Set([...Object.keys(a), ...Object.keys(b)]).size > 1 || formCodes(app.runForm || {}).length > 1;
  return [...new Set([...Object.keys(a), ...Object.keys(b)])].map(c => {
    const A = a[c] ? buildLines(a[c]) : [], B = b[c] ? buildLines(b[c]) : [];
    const d = [...B.filter(x => !A.includes(x)).map(x => `<span class="da">+ ${esc(x)}</span>`), ...A.filter(x => !B.includes(x)).map(x => `<span class="dr">− ${esc(x)}</span>`)].join(' ');
    return JSON.stringify(a[c]) === JSON.stringify(b[c]) ? '' : `<div>${multi ? `<code>${esc(cT(c))}</code>: ` : ''}${d || '<span class="meta">a script written here, or the order</span>'}</div>`;
  }).join('');
}
// The parts of the tab that follow what is typed (without drawing it anew: the focus stays): the line over it, each
// block's words, what the fields give
export function updateBuildParts(f = readStudyForm()) {
  if (!f || !$('#study-form')) return;
  const o = $('#sf-boverview'); if (o) o.innerHTML = overviewHtml(f);
  const t = $('#study-form [data-bintro]'); if (t) t.textContent = runBuildsIntro(f);
  document.querySelectorAll('#study-form [data-bsum]').forEach(e => { const [c, kind] = e.dataset.bsum.includes(':') ? e.dataset.bsum.split(':') : ['', e.dataset.bsum]; e.innerHTML = bSum(f, c, kind); });
  document.querySelectorAll('#study-form [data-bgives]').forEach(e => { const [c, kind] = e.dataset.bgives.split(':'); e.innerHTML = kindGives(f, c, kind); });
  document.querySelectorAll('#study-form [data-bcode]').forEach(box => {
    const ss = buildOf(f, box.dataset.bcode).scripts;
    box.querySelectorAll('[data-bcall]').forEach(e => { const s = ss[+e.dataset.bcall]; if (s) e.innerHTML = scriptCall(s, f); });
  });
}
export function wireBuild() {
  $('#run-view').addEventListener('toggle', ev => {  // (a block opened or closed: so it stays; Patches opened: the source's files)
    const d = ev.target;
    if (!d.matches || !d.matches('details.bblock')) return;
    bOpen.set(bKey(d.dataset.bblock), d.open);
    if (d.open && d.dataset.bblock === 'patches' && app.runFormTab === 'build') loadPatchFiles();
  }, true);
  $('#run-view').addEventListener('mousedown', ev => { if (ev.target.closest('[data-bph]')) ev.preventDefault(); });  // (the field keeps its cursor)
  $('#run-view').addEventListener('click', ev => {
    const t = ev.target, ph = t.closest('[data-bph]'), add = t.closest('[data-badd]'), rm = t.closest('[data-brm]');
    if (ph) {  // (a value at the cursor of a field of the tab; a script written here: $NAME)
      const el = app.runLastField && app.runLastField.isConnected && app.runLastField.closest('[data-bcode]') ? app.runLastField : null;
      return el && el.matches('[data-srow="scripts"] textarea[data-r="text"]') ? insertPlaceholder('$' + ph.dataset.bph, el, false) : insertPlaceholder(ph.dataset.bph, el);
    }
    if (!add && !rm) return;
    const f = app.runForm = readStudyForm(), c = (add || rm).dataset.c, kind = (add || rm).dataset.badd || rm.dataset.brm;
    app.runFormDirty = true;
    const b = f.build = {...f.build, [c]: buildOf(f, c)};
    if (add) {
      b[c][kind] = [...b[c][kind], kind === 'markers' ? {file: '', marker: '', text: ''} : kind === 'scripts' ? {src: 'here', lang: 'shell', file: '', args: '', text: '', values: []} : ''];
      bOpen.set(bKey(`${c}:${kind}`), true);
    } else b[c][kind] = b[c][kind].filter((_, i) => i !== +rm.dataset.i);
    renderRunInnerKeep();
    if (add) { const rows = document.querySelectorAll(`#study-form [data-bcode="${CSS.escape(c)}"] [data-srow="${kind}"]`), r = rows[rows.length - 1], i = r && r.querySelector('input[type=text], textarea'); if (i) i.focus(); }
    updateFormTabs(); schedulePreview(100); reloadBuilds();
  });
}
export function reloadBuilds() {  // (other changes, other builds: their list again, after a pause)
  clearTimeout(app.runBuilds.timer);
  app.runBuilds.timer = setTimeout(() => { if ($('#study-form') && app.runFormTab === 'build') loadBuilds(); }, 700);
}
// --- the builds the form's runs need: their state, Build (all, or one), a log each
const runBuildsIntro = f => Object.keys(buildNames(f)).length
  ? 'one per combination of the values used at compile time (and per commit, for branches)' : 'no value is used at compile time, so one build per machine';
const buildKey = b => (b.code || '') + '\u0000' + b.target + '\u0000' + b.variant;
const BUILD_BUSY = ['queued', 'starting', 'running'];
function buildsHtml(f = app.runForm) {
  const o = app.runBuilds.out;
  if (!o && !formRuns(f)) return '<p class="meta">No builds: no runs yet (choose a code and machines).</p>';
  if (!o) return `<p class="meta${app.runBuilds.busy ? ' pulse' : ''}">${app.runBuilds.busy ? 'looking…' : ''}</p>`;
  if (o.error) return `<div class="banner err">${errHtml(o.error)}</div><button class="small" data-sbreload>Look again</button>`;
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
    return `<tr>${multi ? `<td class="mono">${esc(cT(code))}</td>` : ''}${vcol ? `<td class="mono">${esc(base)}</td>` : ''}<td>${esc(tT(b.target))}</td>${cols.map(c => `<td class="mono">${esc(b.values[c] ?? '')}</td>`).join('')}<td title="${esc(b.label || '')}">${buildBadge(b.state, code, b.target, b.variant, b.reasons)} ${info}</td><td class="num">${b.runs}</td>
      <td class="row" style="gap:4px;flex-wrap:nowrap">${!['up to date', ...BUILD_BUSY].includes(b.state) && !b.error ? `<button class="small" data-sbuild1="${esc([b.target, b.variant, b.code].map(x => encodeURIComponent(x)).join(' '))}">Build</button>` : ''}
        <a class="small" href="${href}" target="_blank" title="The build view of ${esc(cT(code))}${base !== 'default' ? ':' + esc(base) : ''} on ${esc(tT(b.target))} (${oneWindow() ? 'in place of this form: changes not saved are asked about' : 'a new tab: this form stays'}): its builds for studies are listed in its detail">build view${oneWindow() ? '' : ' ↗'}</a></td></tr>`;
  };
  return head + `<table class="runs blist" data-cards="line"><tr>${multi ? '<th>code</th>' : ''}${vcol ? '<th>variant</th>' : ''}<th data-lt>machine</th>${cols.map(c => `<th>${esc(c)}</th>`).join('')}<th>state</th><th class="num">runs</th><th></th></tr>${bs.map(row).join('')}</table>`
    + (o.problems && o.problems.length ? `<div class="banner warn" style="margin-top:6px">${itemsHtml(o.problems, errHtml, 4)}</div>` : '');
}
export async function loadBuilds(build = null) {  // build: [[target, instance]] to build, or [] (all that are not up to date)
  if (!$('#study-form') || !app.runForm) return;
  clearTimeout(app.runBuilds.timer);
  const f = readStudyForm(), body = {name: app.runNew ? null : app.runSel, location: app.runLoc, form: f};
  if (!formRuns(f)) { app.runBuilds.out = null; return updateBuildsParts(); }  // (nothing to ask: refused)
  app.runBuilds.busy = true; updateBuildsParts();
  try {
    app.runBuilds.out = await api(build ? '/api/studies/build' : '/api/studies/builds', build ? {...body, only: build.length ? build : null} : body);
    if (build) toast(app.runBuilds.out.requested.length ? `${app.runBuilds.out.requested.length} build${app.runBuilds.out.requested.length > 1 ? 's' : ''} started` : 'Nothing to build');
  } catch (e) { app.runBuilds.out = {error: e.message}; }
  app.runBuilds.busy = false; app.runBuilds.sent = JSON.stringify(f);
  updateBuildsParts();
  const busy = (app.runBuilds.out.builds || []).some(b => (b.active || []).length);
  if (busy) app.runBuilds.timer = setTimeout(() => { if ($('#study-form') && ['build', 'script', 'summary'].includes(app.runFormTab)) loadBuilds(); }, 4000);
}
function updateBuildsParts() {
  const f = readStudyForm();
  const e = $('#sf-builds'); if (e) paint(e, buildsHtml(f), {force: true});
  const o = $('#sf-boverview'); if (o && f) o.innerHTML = overviewHtml(f);
  const p = $('#sf-progs'); if (p) paint(p, progsHtml(), {force: true});
  const s = $('#sf-summary'); if (s && app.runFormTab === 'summary') paint(s, summaryHtml(), {force: true});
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
export function autoPrograms() {  // (the job script tab: once its build is done, its programs, without a click)
  const b = pickedBuild();
  if (app.runFormTab !== 'script' || !b || !b.ok || app.runProgs.busy || (b.active || []).length) return;
  const key = buildKey(b) + '\u0000' + b.ok.id;
  if (app.runProgs.key !== key) { app.runProgs.key = key; lookPrograms(); }
}
// the programs the build has (on its machine): chips that write {prefix}/bin/app into the job script
export function progsHtml() {
  const pb = pickedBuild(), act = pb && (pb.active || [])[0];
  const wait = !pb ? '' : act ? `<div class="meta pulse" style="margin-top:6px">Waiting for the build of this run (${esc(act.state === 'running' ? progText(act.progress) || 'building' : act.state)}, build ${act.id}): its programs then show here.</div>`
    : !pb.ok ? `<div class="meta" style="margin-top:6px">The build of this run is not built yet: <a${asBtn()} data-sftab="build">Build</a> it to see its programs here.</div>` : '';
  const ids = buildIds(app.runForm || {}), cur = progsBuild();
  const sw = ids.length > 1 ? `<div class="row" style="margin-top:6px;gap:6px"><span class="meta">the build of</span><span class="segs" style="margin-bottom:0">${ids.map(x => `<a${asBtn(x === cur)} class="${x === cur ? 'on' : ''}" data-sprogb="${esc(x)}" title="the programs of ${esc(buildT(x))}">${esc(buildT(x))}</a>`).join('')}</span></div>` : '';
  if (wait && !app.runProgs.out) return sw + wait;
  const o = app.runProgs.out;
  const head = sw + `<div class="row" style="margin-top:6px"><button class="small${app.runProgs.busy ? ' busy' : ''}" data-sprogs ${app.runProgs.busy ? 'disabled' : ''} title="Look on the machine what the build has installed (what a study's snapshot takes)">${o ? 'Look again' : 'Programs in the build'}</button>
    <span class="meta">${o && !o.error ? `${esc(o.instance)} on ${esc(tT(o.target))}` : 'what is in {prefix} of the build on the machine: a click writes it into the job script'}</span></div>`;
  if (!o) return head + wait;
  if (o.error) return head + wait + `<div class="banner err" style="margin:6px 0 0">${errHtml(o.error)}</div>`;
  // (the placeholder in the job script shown: in a run group's, the code's, or the build's when it has several there)
  const u = curUnit(app.runForm || {}), [bc] = (cur || '').split(':');
  const phOf = ph => !cur || u.group === undefined || !u.builds.includes(cur) ? ph : u.builds.filter(x => x.split(':')[0] === bc).length > 1 ? `${cur}.${ph}` : `${bc}.${ph}`;
  const place = p0 => {
    const p = {...p0, ph: phOf(p0.ph)};
    if (!p.exists) return `<div class="meta">${esc(p.of)}: <code>{${p.ph}}</code> is not there yet (<code>${esc(shPath(p.path))}</code>): not built yet</div>`;
    if (!p.files) return `<div class="banner warn" style="margin:6px 0 0">${esc(p.of)}: <code>{${p.ph}}</code> is empty (<code>${esc(shPath(p.path))}</code>). ${p0.ph === 'prefix'
      ? 'The install step puts nothing there, so a study has nothing to run: let it copy into <code>{prefix}</code> (<code>mkdir -p {prefix}/bin; cp app {prefix}/bin/</code>), or leave it out (then studies run <code>{build}</code>): Configuration → the code → install.' : ''}</div>`;
    return `<div style="margin-top:4px"><span class="meta">${esc(p.of)}, in <code>{${p.ph}}</code>${p.programs.length ? '' : `: ${p.files} files, none executable`}:</span> ${p.programs.map(r => `<code class="phchip"${asBtn()} data-ins="{${p.ph}}/${esc(r)}" title="write {${p.ph}}/${esc(r)} into the job script">${esc(r)}</code>`).join(' ')}</div>`;
  };
  const built = o.places.filter(p => p.exists), shown = built.length ? [built[0]] : o.places;
  return head + wait + shown.map(place).join('') + (o.install_step ? '' : '<div class="meta">The code has no install step: a study runs its build directory, <code>{build}</code>.</div>');
}
export async function lookPrograms() {
  app.runForm = readStudyForm();
  app.runProgs.busy = true; const box = $('#sf-progs'); if (box) paint(box, progsHtml(), {force: true});
  try { app.runProgs.out = await api('/api/studies/programs', {name: app.runNew ? null : app.runSel, location: app.runLoc, form: app.runForm, pick: app.runPrevPick || (app.runPrev && app.runPrev.pick), build: progsBuild()}); }
  catch (e) { app.runProgs.out = {error: e.message}; }
  app.runProgs.busy = false; const b2 = $('#sf-progs'); if (b2) paint(b2, progsHtml(), {force: true});
}
