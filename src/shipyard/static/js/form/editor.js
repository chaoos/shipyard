// The study form's HTML: its steps and tabs, the placeholders' chips and where they flow
import {app} from '../app.js';
import {tabsHtml} from '../lib/keys.js';
import {placeholder} from '../lib/load.js';
import {cT, inOrder, mT, sizeNames, tT} from '../lib/names.js';
import {formatRoute} from '../lib/route.js';
import {asBtn, closeBtn, esc, foldBtn, ico, pathCopy, shPath} from '../lib/util.js';
import {comboHtml, fieldRow, helpFold, langOf} from '../lib/widgets.js';
import {loadOutMatches, outMatchHead, outMatchHtml, scriptOutPaths} from '../runs/post.js';
import {conflictBox, restoreBanner, runList, runMeta, runToml, studyHistHtml, studyTomlHtml, studyTomlSeg} from '../runs/study.js';
import {prereqHtml} from '../runs/view.js';
import {ONE_TIP, axisValues, buildIds, codeSelHtml, curUnit, errHtml, formCodes, formUnits, rangeNoteHtml, runGroupsHtml, scalingBad, scalingBadText, scriptCodesHtml, sfld, sselect, tasksHint, unitCodes, zipOf} from './fields.js';
import {hadHtml} from './had.js';
import {PROFILERS, buildTargetHtml, buildsHtml, jobAddHtml, jobCardsHtml, jobCaret, jobIsOpen, jobPickHtml, jobProfiles, jobsOf, profCommand, profWarnHtml, profileHtml, progsHtml, runBuildsIntro, runShared, sharedHtml} from './jobs.js';
import {countHtml} from './marks.js';
import {PH_HELP, USE_KIND, USE_KINDS, callPreviewHtml, srcCheckHtml, useDefault, useNames} from './model.js';
import {patchHtml, ptAdded, ptNamesFor, sfFileKey, sfFileShown, sfFileSum} from './patch.js';
import {phBadText} from './phcheck.js';
import {computedValHtml, outCopiesHtml, outFileSelect, outName, placeholdersHtml, previewHtml, runDirHtml, whenCountHtml, whenNames} from './preview.js';
import {pointsHtml} from './ptable.js';
import {FORM_TAB, formChanges, formDirty, matchHtml, readStudyForm} from './read.js';
import {addRefValue, summaryHtml, usePatchLinesHtml, useWarnHtml} from './summary.js';
// help: its text, or [lead, more, key]: the rest folded after the lead
export const step = (n, title, help, body, extra = '') => `<section class="step"><h4><span class="num">${n}</span>${title}${extra}</h4>${help ? `<div class="help">${Array.isArray(help) ? helpFold(help[2], help[0], help[1]) : help}</div>` : ''}${body}</section>`;
// the machines row with none to tick: no code chosen; the codes chosen built on no machine (Configuration: theirs); or
// not in the variants chosen
function noTargetsHtml(fc, codes) {
  if (!fc.length) return '<span class="cellerr">choose a code first</span>';
  if (fc.some(x => Object.values((codes[x] || {}).variants || {}).some(ts => ts.length))) return '<span class="cellerr">built nowhere: choose a variant</span>';
  return `<span class="cellerr">built on no machine</span><span class="meta">: ${fc.length > 1 ? 'their' : 'its'} machines in Configuration → ${fc.map(x => `<a href="${esc(formatRoute({view: 'config', kind: 'codes', name: x}))}">${esc(cT(x))}</a>`).join(', ')}</span>`;
}
export function studyEditorHtml(isNew) {
  const f = app.runForm, L = runMeta.locations || [], codes = runMeta.codes || {};
  if (!f) return app.runFormInfo.loadError ? `<div class="banner err">${esc(app.runFormInfo.loadError)}</div>` : '<p class="meta pulse">loading…</p>';
  if (!isNew && runToml && runToml.hist && runToml.name === app.runSel) return studyHistHtml();
  if (!isNew && runToml && runToml.on && runToml.name === app.runSel) return studyTomlHtml();
  const close = isNew ? closeBtn('data-rnew-cancel', 'Close without creating', '') : '';
  const head = `<div class="row"><h3>${ico('study')}New study</h3><span style="margin-left:auto">${close}</span></div>`;
  if (!isNew && !Array.isArray(runList)) return placeholder(runList, {retry: 'studies'}) || '';  // (the codes and machines to choose from come with the list)
  const wait = isNew && (!L.length || prereqHtml(runMeta)) ? placeholder(runList, {retry: 'studies'}) : null;  // (the list not in: not known what there is)
  if (wait) return `<div class="editor">${head}${wait}</div>`;
  const first = isNew && Array.isArray(runList) ? prereqHtml(runMeta, head) : '';  // (no machine or no code: what first, no form)
  if (first) return first;
  if (isNew && !L.length) return `<div class="editor">${head}
    <p>First, where studies go: a directory with one directory per study.</p>
    <div class="fields">${fieldRow('directory', '<input type="text" id="rglob" value="~/studies/*/study.toml" spellcheck="false">', `
      <div class="hint">* is the study's id (a number: 1, 2, …). Kept in the configuration (${esc(runMeta.config_path ? shPath(runMeta.config_path) : 'shipyard.toml')}).</div>`)}</div>
    <p><button class="primary" data-rglob>Use it</button></p></div>`;
  if (isNew && !L.some(l => l.pattern === app.runLoc)) app.runLoc = L[0].pattern;
  const c = codes[f.code] || {variants: {}}, vs = Object.keys(c.variants);
  const fc = formCodes(f), multi = fc.length > 1;
  const chosenOf = x => (((f.variants_of || {})[x]) || (x === f.code ? f.variants : null) || ['default']).filter(v => v in ((codes[x] || {}).variants || {}));
  const chosen = chosenOf(f.code);
  const built = new Set(fc.flatMap(x => chosenOf(x).flatMap(v => ((codes[x] || {}).variants || {})[v] || [])));
  const checks = (k, items) => items.length ? `<div class="checkrow">${items.map(([v, l, on, title]) => `<label class="meta" title="${esc(title || '')}"><input type="checkbox" data-sl="${k}" value="${esc(v)}" ${on ? 'checked' : ''}> <span>${l}</span></label>`).join('')}</div>` : '';
  const tItems = [];
  for (const [m, ts] of inOrder(runMeta.machines, (runMeta.order || {}).machines)) {  // (in the configuration's order)
    const here = ts.filter(t => built.has(t));
    if (!here.length) continue;
    if (ts.length > 1 || ts[0] !== m) tItems.push([m, `<b>${esc(mT(m))}</b> (all)`, f.targets.includes(m), `every environment of ${mT(m)} it is built in`]);
    for (const t of here) tItems.push([t, esc(tT(t)), f.targets.includes(t)]);
  }
  for (const t of f.targets) if (!tItems.some(x => x[0] === t)) tItems.push([t, `<span class="cellerr">${esc(tT(t))} (not built there)</span>`, true]);
  const sc = f.scaling || {}, over = (sc.over || 'nodes').trim() || 'nodes';
  const axisRow = (a, i) => `<div class="vrow" data-srow="axes"><span class="vdesc"><input type="text" data-r="about" value="${esc(a.about || '')}" placeholder="what it is (optional)" spellcheck="false" title="what the value is: shown with it"></span>
    <span class="vname"><input type="text" data-r="name" value="${esc(a.name)}" placeholder="SOLVER" spellcheck="false" class="mono" title="a name: {NAME} is its value in the job script and the files"></span>
    <span class="vfield"><input type="text" data-r="values" value="${esc(a.values)}" placeholder="cg, gmres, bicgstab  or  4:16:4" spellcheck="false" class="mono" title="its values, separated by commas; whole numbers also as a range, start:stop:step (stop included: 4:16:4 is 4, 8, 12, 16) or start:stop (step 1: 1:4 is 1, 2, 3, 4), alone or among others (1, 2, 8:32:8); &quot;4:16&quot; in quotes: a text"><div data-rng>${rangeNoteHtml(a.values)}</div></span>
    <span class="vextra"><select data-r="zip" class="zipsel${zipOf(a) ? ' on' : ''}" title="Paired: goes through its values together with the others of its group (1st with 1st, 2nd with 2nd …) instead of every combination; the groups (A, B …) are crossed with each other and with the values not paired. E.g. v1, v2 in A and v3, v4 in B: each pair of v1, v2 with each pair of v3, v4">${
      [...new Set(['', 'A', 'B', 'C', 'D', ...(f.axes || []).map(zipOf).filter(Boolean)])].map(g => `<option value="${esc(g)}" ${g === zipOf(a) ? 'selected' : ''}>${g ? 'paired ' + esc(g) : 'not paired'}</option>`).join('')}</select>
    <label class="onerun${a.one_run ? ' on' : ''}" title="${esc(ONE_TIP)}"><input type="checkbox" data-r="one_run" ${a.one_run ? 'checked' : ''}>in one run</label>
    <button class="small" data-srm="axes" data-i="${i}">Remove</button></span>${hadHtml(f, a.name.trim())}</div>`;
  const computedRow = (c, i) => `<div class="vrow" data-srow="computed"><span class="vdesc"><input type="text" data-r="about" value="${esc(c.about || '')}" placeholder="what it is (optional)" spellcheck="false" title="what the value is: shown with it"></span>
    <span class="vname"><input type="text" data-r="name" value="${esc(c.name)}" placeholder="ranks_grid" spellcheck="false" class="mono" title="a name: {NAME} is its value in the job script and the files"></span>
    <span class="vfield"><input type="text" data-r="expr" value="${esc(c.expr)}" placeholder="nodes_grid * node_ranks" spellcheck="false" class="mono" title="how it is worked out: values, numbers, grids (2x2x1), + - * / // % **, ( ), x[0], prod, sum, len, mean, min, max, abs, round, sqrt …"></span>
    <span class="vextra"><span data-cval="${esc(c.name.trim())}">${computedValHtml(c.name.trim())}</span>
    <button class="small" data-srm="computed" data-i="${i}">Remove</button></span></div>`;
  const fileRow = (x, i) => `<div class="srow fcoll${!x.name || sfFileShown.has(sfFileKey(x.name)) ? '' : ' closed'}" data-srow="files" data-source="${esc(x.source || '')}"><div class="row"><a${foldBtn(!x.name || sfFileShown.has(sfFileKey(x.name)), x.name)} class="subtog" title="open / close: its text">▸</a><input type="text" data-r="name" value="${esc(x.name)}" placeholder="input.txt" spellcheck="false" class="mono" style="max-width:260px" title="its name in the run's directory">
    <label class="meta" title="replace {NAME} by the run's values; off: written exactly as it is"><input type="checkbox" data-r="fill" ${x.fill !== false ? 'checked' : ''}> fill in placeholders</label>
    ${codeSelHtml(f, x.code, 'the runs of which code get it (all: every code\'s)', true)}
    <span class="meta fsum">${sfFileSum(x.text)}</span>
    <span style="margin-left:auto"><button class="small" data-srm="files" data-i="${i}">Remove</button></span></div>
    <textarea data-r="text" data-lang="${langOf(x.name)}"${x.fill !== false ? ' data-hlmark="study"' : ''} class="mono" rows="${Math.min(20, (x.text || '').split('\n').length + 2)}" spellcheck="false" placeholder="global_size = {global_size}\nsolver = {SOLVER}">${esc(x.text || '')}</textarea></div>`;
  const valueNames = [...(sc.kind ? [over, over + '_grid', 'global_size', 'local_size'] : []), ...(f.axes || []).map(a => a.name.trim()).filter(Boolean)];
  const useRow = (u, i) => {
    const k = USE_KIND[u.as] || USE_KIND.flag, opts = valueNames.includes(u.value) || !u.value ? valueNames : [u.value, ...valueNames];  // ({size}: {global_size}'s name of before)
    const grp = (when, label) => `<optgroup label="${label}">${USE_KINDS.filter(x => x[1] === when).map(x => `<option value="${x[0]}" ${x[0] === k[0] ? 'selected' : ''}>${x[2]}</option>`).join('')}</optgroup>`;
    const sel = useNames(u).filter(Boolean);
    const valueField = k[0] === 'script' ? `<details class="mval" data-mvals><summary class="mono" title="the values the script sets (one or several): the first is {} and $VALUE">${esc(sel.join(', ') || 'choose…')}</summary><div class="mval-list"><div class="meta">the values it sets in one go (the first: <code>{}</code>, <code>$VALUE</code>)</div>${valueNames.map(m => `<label><input type="checkbox" data-mv value="${esc(m)}" ${sel.includes(m) ? 'checked' : ''}> <code>${esc(m)}</code></label>`).join('')}</div></details>` : '';
    return `<div class="srow use" data-srow="uses"><div class="row">
      ${valueField || `<select data-r="value" title="the value">${opts.map(n => `<option value="${esc(n)}" ${n === u.value ? 'selected' : ''}>${esc(n)}${valueNames.includes(n) || (sc.kind && n === 'size') ? '' : ' (no such value)'}</option>`).join('') || '<option value="">(add a value first)</option>'}</select>`}
      <span class="meta">used as</span>
      <select data-r="as" title="how it gets into the runs">${grp('run', 'at run time: the same build for every value')}${grp('build', 'at compile time: a build per value')}</select>
      ${codeSelHtml(f, u.code, k[1] === 'build' ? 'the code it is compiled into' : 'the runs of which code it is used in (all: every code\'s)', k[1] !== 'build')}
      ${k[0] === 'file' ? comboHtml('sf-usefile-' + i, u.file || '', (f.files || []).filter(x => x.name).map(x => [x.name, 'files of the run (step Input)']), 'input.txt', false, {attrs: 'data-r="file"', width: '150px', title: 'the run\'s file'}) : ''}
      ${k[0] === 'patch' ? (ps => `<details class="mval" data-upatches><summary class="mono" title="the edits of the code it is filled into (tab Patch)">${esc((u.patches || []).join(', ') || 'choose…')}</summary><div class="mval-list"><div class="meta">the edits it is filled into</div>${ps.length ? ps.map(p => `<label><input type="checkbox" data-upatch value="${esc(p.file)}" ${(u.patches || []).includes(p.file) ? 'checked' : ''}> <code>${esc(p.file)}</code></label>`).join('') : '<div class="meta">no edits yet: tab <a role="button" tabindex="0" data-sftab="patch">Patch</a></div>'}${(u.patches || []).filter(x => !ps.some(p => p.file === x)).map(x => `<label><input type="checkbox" data-upatch value="${esc(x)}" checked> <code>${esc(x)}</code> (no such edit)</label>`).join('')}</div></details>`)(f.patches || []) : ''}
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
    return `<div class="srcchk refs row" style="gap:6px"><span class="meta">add a branch or tag of ${esc(cT(f.code))} to ${esc(n)}:</span>${comboHtml('sf-ref-' + n.replace(/\W/g, '_'), '', opts,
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
    ${comboHtml('sf-outpath-' + i, o.path, () => scriptOutPaths(readStudyForm()), 'out/timings_{N}.json', false, {attrs: 'data-r="path"', full: true, paths: true, none: 'the job script writes no file: no shipyard_capture -f FILE, no > FILE', title: "its path relative to the run's directory, or where the program writes it ($SCRATCH/out.json: shipyard copies it into the run's directory when the job script ends): wildcards (*, ?, **/) and the run's values ({N}) can be used; ▾: the files the job script writes (shipyard_capture -f, > 2> >> 2>> &>)"})}
    <input type="text" data-r="about" value="${esc(o.about || '')}" placeholder="what is in it (optional)" spellcheck="false">
    <label class="meta" title="also in the results folder"><input type="checkbox" data-r="keep" ${o.keep !== false ? 'checked' : ''}> in results/</label>
    <button class="small" data-srm="outputs" data-i="${i}">Remove</button>
    <div class="owhen"><label class="meta" for="sf-owhen-${i}">only if</label><input type="text" id="sf-owhen-${i}" data-r="when" value="${esc(o.when || '')}" placeholder="nodes > 10 and code == kronos" spellcheck="false" class="mono" title="copied back only of the runs where it holds (of a run of several points: each point); empty: always. and, or, not, ( ), = != < > <= >=, in [1, 2], the arithmetic of the placeholders (prod(lattice) == 256); a text with - / : % or spaces in quotes">
      <span class="meta" data-owhen="${i}">${whenCountHtml(o)}</span><span class="wnames meta">${whenNames(f).map(n => `<code class="phchip"${asBtn()} data-wname="${esc(n)}" title="write ${esc(n)} where the cursor is">${esc(n)}</code>`).join(' ')}</span></div>
    <div class="omatch meta" data-omatch="${i}">${outMatchHtml(o)}</div></div>`;
  const doneRuns = !isNew && app.runData && app.runData.runs ? app.runData.runs.filter(r => r.run && r.run.state === 'completed') : [];
  const ch = isNew ? [] : formChanges(app.runForm), dirty = isNew ? app.runFormDirty : formDirty(app.runForm), save = saveHtml(isNew, dirty);
  const radio = (v, label, help) => `<label class="choice${(sc.kind || '') === v ? ' on' : ''}"><input type="radio" name="sf-kind" data-s="scaling.kind" value="${v}" ${(sc.kind || '') === v ? 'checked' : ''}><b>${label}</b><span>${help}</span></label>`;
  const vhead = `<div class="vrow vhead meta"><span>description</span><span>name</span><span>values</span><span></span></div>`;
  const chead = `<div class="vrow vhead meta"><span>description</span><span>name</span><span>worked out as</span><span>this run</span></div>`;
  const vrow = (desc, name, field, hint, extra = '', had = '') => `<div class="vrow"><span class="vdesc">${desc}</span><span class="vname">${name}</span><span class="vfield">${field}</span><span class="vextra">${extra}</span>${hint ? `<div class="hint vhint">${hint}</div>` : ''}${had ? hadHtml(f, had) : ''}</div>`;
  const scaling = `<div class="choices">${radio('', 'No scaling', 'only the values below')}${radio('strong', 'Strong scaling', 'the same problem on more and more resources: the time should drop')}${radio('weak', 'Weak scaling', 'the problem grows with the resources: the time should stay the same')}</div>
    ${sc.kind ? `<div class="vtab">
      ${vhead}
      ${vrow('scaled resource', '<span class="meta">its name: the placeholder below</span>', comboHtml('sf-over', sc.over || 'nodes', [...['nodes', 'ntasks', 'gpus', 'threads'].map(x => [x, 'usual']), ...(f.axes || []).map(a => a.name.trim()).filter(n => n && !['nodes', 'ntasks', 'gpus', 'threads'].includes(n)).map(n => [n, 'values of the study'])], 'nodes', false, {attrs: 'data-s="scaling.over"', width: '160px'}),
        `what grows from run to run: <code>nodes</code>, <code>ntasks</code>, <code>gpus</code>, <code>threads</code> …; use its placeholder in the job script, e.g. <code>#SBATCH --nodes={nodes}</code>`)}
      ${vrow(`how many ${esc(over)}`, `${phChip(over)} ${phChip(over + '_grid')}`, `<input type="text" data-s="scaling.counts" value="${esc(sc.counts || '')}" placeholder="1, 2, 4, 8, 16" spellcheck="false" class="mono${scalingBad(sc.counts, 'counts').length ? ' invalid' : ''}"><div class="err-inline" style="margin-top:4px" data-scbad="counts">${scalingBadText(scalingBad(sc.counts, 'counts'), 'counts')}</div>`,
        `one run each (times the other values). A problem split per direction: grids like <code>1x1x1, 2x1x1, 2x2x1</code>; then <code>{${esc(over)}}</code> is the product and <code>{${esc(over)}_grid}</code> the grid (a count alone: the count)`, '', over)}
      ${(sz => vrow(sc.kind === 'strong' ? 'problem size (the whole)' : `size per one of ${esc(over)}`,
        `${phChip(sz.given)}<span class="vderived" data-derived="${sz.derived}">${phChip(sz.derived)} <i>derived: ${esc(sz.how)}</i></span>`,
        `<input type="text" data-s="scaling.size" value="${esc(sc.size || '')}" placeholder="${sc.kind === 'strong' ? '1000000  or  256x256x256' : '100000  or  64x64x64'}" spellcheck="false" class="mono${scalingBad(sc.size, 'size').length ? ' invalid' : ''}"><div class="err-inline" style="margin-top:4px" data-scbad="size">${scalingBadText(scalingBad(sc.size, 'size'), 'size')}</div>`,
        sc.kind === 'strong' ? `the same in every run (several: a curve each): <code>{global_size}</code>. Shipyard works out the part of each one of ${esc(over)}: <code>{local_size}</code> = global size / ${esc(over)} (per direction for grids; it must divide)`
          : `the same in every run (several: a curve each): <code>{local_size}</code>. Shipyard works out the whole problem: <code>{global_size}</code> = local size × ${esc(over)} (per direction for grids)`,
        '', sc.kind === 'strong' ? 'size' : 'local_size'))(sizeNames(sc))}
    </div>` : ''}`;
  const sections = [
    ['where', 'Where', 'What runs where', 'A study runs a program that shipyard builds, on the machines you choose, once for every combination of the values in <i>What varies</i>.', `<div class="fields">
      ${isNew ? sfld('in', '', '', {html: `<select id="sf-location">${L.map(l => `<option value="${esc(l.pattern)}" ${l.pattern === app.runLoc ? 'selected' : ''}>${esc(shPath(l.dir))}/</option>`).join('')}</select>`, hint: 'where shipyard keeps it (its own directory, numbered): results and copied-back outputs go there too'}) : ''}
      ${sfld('name', 'title', f.title, {ph: 'Solver scaling on daint', hint: 'the name shown: any text, changed any time (nothing moves)'})}
      ${sfld('directory', '', '', {html: isNew ? `<span class="meta">${esc(shPath(((L.find(l => l.pattern === app.runLoc) || {}).dir) || ''))}/<i>the next number</i>, given when it is created</span>`
        : pathCopy(app.runFormInfo.dir || ''), hint: isNew ? 'its id: the directory, its runs, its paths on the machines, the CLI (it never changes)'
        : `its id <code>${esc(f.name)}</code>: the directory, its runs, its paths on the machines, the CLI (<code>shipyard study submit ${esc(f.name)}</code>); it never changes`})}
      ${sfld('description', 'description', f.description, {md: true, ph: 'How the solver scales on 1 to 16 nodes', hint: 'Markdown: **bold**, *italic*, `code`, - lists, | tables |, [links](https://…)'})}
      ${sfld(multi ? 'codes' : 'code', '', '', {html: checks('codes', inOrder(codes, (runMeta.order || {}).codes).map(([x]) => [x, esc(cT(x)), fc.includes(x)])),
        hint: multi ? 'each code its builds (its variants, below): each build its own runs (<code>{code}</code> and <code>{variant}</code> are values of the points, columns of the results), unless builds share runs (run group, below)'
          : 'the program, as configured under Configuration → codes (several: each is compared)'})}
      ${multi ? sfld('variants', '', '', {html: fc.map(x => `<div class="row" style="gap:8px"><span class="mono" style="min-width:90px">${esc(cT(x))}</span>${checks('variants:' + x, Object.keys((codes[x] || {}).variants || {}).map(v => [v, esc(v), chosenOf(x).includes(v)])) || '<span class="meta">none</span>'}</div>`).join(''),
          hint: 'which builds of each code (several: each is compared)'})
        : sfld('variants', '', '', {html: checks('variants', vs.map(v => [v, esc(v), chosen.includes(v)])) || '<span class="meta">none</span>', hint: 'which builds of it (several: each is compared)'})}
      ${buildIds(f).length > 1 ? sfld('run group', '', '', {html: runGroupsHtml(f),
          hint: 'builds with the same number share a run: one job, one job script that runs each (<code>{CODE.env}</code>, <code>{CODE.prefix}</code> of each code; several builds of a code: a <code># shipyard: for CODE</code> block, once per build), a point of each in the results. –: a run of its own (tab Job script: one job script for all, each code’s lines in a <code># shipyard: for CODE</code> block, or a job script each)'}) : ''}
      ${sfld('machines', '', '', {html: checks('targets', tItems) || noTargetsHtml(fc, codes), hint: 'where it runs (where the chosen variants are built)'})}
      ${sfld('commit', '', '', {html: sselect('commit', f.commit, [['pin', 'the commit when first submitted (later changes of the code do not change the study)'], ['follow', 'whatever the code is when a run is submitted']])})}
    </div>
    <details style="margin-top:14px"${f.hooks || f.array_limit || f.launcher ? ' open' : ''}><summary class="meta">Advanced: how the runs are launched, hooks</summary><div class="fields">
      ${sfld('scheduler', '', '', {html: sselect('launcher', f.launcher, [['', 'as configured for each machine (default: Slurm)'], ['slurm', 'Slurm job arrays'], ['shell', 'none: one run after another']]),
        hint: 'how the runs are queued. How each is started, the launcher (<code>{launcher}</code>: <code>mpirun -n {ntasks}</code>, <code>srun</code> …): Configuration → Runs (the machine\'s or its environment\'s)'})}
      ${sfld('array limit', 'array_limit', f.array_limit, {mono: true, ph: 'none', hint: 'at most this many runs of a job array at the same time'})}
      ${sfld('hooks (Python)', 'hooks', f.hooks, {area: true, mono: true, rows: 8, lang: 'py', ph: 'def check(p):\n    if p["nodes"] > 8 and p["global_size"] < 1000: return "too small for 8 nodes"', hint: 'optional: point(p) → p (changed values), None, or False (skip the point); check(p) → a problem (text) or None; extract(run_dir, p) → {name: value}'})}
    </div></details>`],
    ['patch', 'Patch', 'Patch: edits of the code', `Edits of the files of ${f.code ? `<code>${esc(cT(f.code))}</code>` : 'the code'}, made here on the source the study builds (the commit of its builds) and applied to the checkout (<code>git apply</code>) before it is built, before the values used as markers or scripts change it: every build of the study has them. Choose a file, edit it, <i>Save edit</i>: each edit is listed with its diff, to edit again or remove. The study's <i>Save</i> keeps them (in its <code>patches/</code>).`,
      `<div id="sf-patch">${patchHtml()}</div>`],
    ['varies', 'What varies', 'What varies between runs', 'Each run is one <i>point</i>: one value of everything that varies. Choose a scaling study and/or add values of your own; every combination is run, except that values <i>paired</i> in a group (A, B …) go through their values together (1st with 1st …), and the groups are crossed with the rest. Each name becomes a placeholder, <code>{NAME}</code>, for the job script and the files.', `
      ${scaling}
      <div class="subhead">Other values <span class="help">anything else to compare: e.g. <code>SOLVER</code> = <code>cg, gmres</code>, <code>BLOCK</code> = <code>8, 16, 32</code>, an input deck.${helpFold('axes', '', `Paired values go through their values together instead of every combination. <i>In one run</i>: all of a value's values go into each run (one job goes through them: <code># shipyard: for NAME</code> … <code># shipyard: end</code> in the job script), each still a point of the results`)}</span><button class="small" data-sadd="axes">+ Value</button><button class="small" data-sbranches title="A value BRANCH whose values are branches of the code: a build of each">+ Compare branches</button></div>
      ${(f.axes || []).length ? `<div class="vtab">${vhead}${(f.axes || []).map(axisRow).join('')}</div>` : ''}
      <div class="subhead">Computed values <span class="help">worked out for each run from the others, e.g. <code>ranks_grid</code> = <code>nodes_grid * node_ranks</code> (with a run var <code>node_ranks</code> of each run environment: how one node's ranks split), <code>local_lattice</code> = <code>size / ranks_grid</code>.${helpFold('computed', '', `Grids go part by part: <code>2x3x4 * 3</code> = <code>6x9x12</code>, <code>2x3x4 * 5x6x7</code> = <code>10x18x28</code>; <code>/</code> must divide (<code>//</code> rounds down); <code>prod(g)</code>, <code>sum</code>, <code>min</code>, <code>max</code>, <code>g[0]</code>. Each is a placeholder, <code>{NAME}</code>, and a column of the results`)}</span><button class="small" data-sadd="computed">+ Computed value</button></div>
      ${(f.computed || []).length ? `<div class="vtab">${chead}${(f.computed || []).map(computedRow).join('')}</div>` : ''}
      <div class="subhead">How each value gets into the runs <span class="help">a value can be used several ways (e.g. a CMake flag and a flag of the program). Values used at compile time make a build for each of their values; the rest share one build. A value used no way is a placeholder: <code>{NAME}</code> wherever you write it (job script, files, build parameters)</span><button class="small" data-sadd="uses" ${valueNames.length ? '' : 'disabled title="add a value first"'}>+ Use</button></div>
      ${(f.uses || []).map(useRow).join('')}
      ${valueNames.length ? `<div class="meta" style="margin:4px 0">${usesSummary}</div>` : ''}

      <div class="meta" id="sf-count" style="margin:8px 0 4px">${countHtml(f, ['varies'])}</div>
      <div id="sf-points">${pointsHtml()}</div>`],
    ['repeats', 'Repeats', 'Repeats of each point', `How many times each point runs (for the noise of the measurements), and whether the first of them only warm up. <code>{repeat}</code> is the repeat of a run: 1, 2, … (the place it goes in at; the runs there are stay, each new one the next)`,
      `<div class="fields">${sfld('repeats', 'repeats', f.repeats, {mono: true, ph: '1', hint: 'runs of each point; <code>summary.csv</code> combines them (Post-process)'})}${sfld('warm-up repeats', 'warmup', f.warmup, {mono: true, ph: '0', hint: 'the first repeats of each point only warm up (e.g. tune, writing what the others use): they run first, the other repeats of the point start once they completed (Slurm: an array per repeat), and they are left out of <code>summary.csv</code>'})}
      ${(sh => sfld('shared directory', '', '', {html: `<div class="row"><code>{shared_dir}</code> <span class="meta">shared by</span>
        <select data-s="shared.scope" style="width:auto">${[['point', 'the repeats of a point'], ['target', 'the points of a machine'], ['study', "all the study's runs on a machine"]].map(([v, l]) => `<option value="${v}" ${sh.scope === v ? 'selected' : ''}>${l}</option>`).join('')}</select>
        <label class="meta"><input type="checkbox" data-s="shared.per_build" ${sh.per_build !== false ? 'checked' : ''}> a new one for each build</label>
        ${isNew ? '' : `<button class="small${runShared.busy ? ' busy' : ''}" data-shlist title="List the study's shared directories on its machines (ssh), with their sizes: to delete old ones">On the machines…</button>`}</div>
        <div id="sf-shared" class="notform">${sharedHtml()}</div>`,
        hint: 'a directory on the machine for what runs pass on to each other, e.g. a tune cache: <code>export KTUNE_CACHE_FILE={shared_dir}/ktune_cache.dat</code> in the job script. The job makes it; shipyard never empties it and does not copy it back. With repeats: warm-up repeats write it first, the others read it. A new one for each build: a rebuild never reads what an old build wrote'}))(f.shared || {})}</div>
      <div class="meta" id="sf-rcount" style="margin:8px 0 4px">${countHtml(f, ['varies', 'repeats'])}</div>${(f.profile || {}).tool && (f.profile.runs || 'first') === 'first' ? `<p class="meta">Profiling (Job script) profiles repeat 1 only${+f.warmup > 0 ? ': a warm-up repeat' : ''}.</p>` : ''}`],
    ['build', 'Build', 'Build', `The builds the runs need, on each machine: ${runBuildsIntro(f)}. Build them now to see that they compile (and what they install) before you submit: building goes on while you edit the other tabs. A study submitted later uses these builds (a build is named by its compile-time values and its commit); one whose values you change is simply no longer used.`,
      `${buildTargetHtml(f)}<div id="sf-builds">${buildsHtml()}</div>`],
    ['files', 'Input', 'Input files for each run', `Files the program reads (an input deck, a parameter file, …), written into each run's directory before the job script runs. With <i>fill in placeholders</i>, <code>{NAME}</code> is replaced by the run's value; off: written exactly as it is. A file that is on the machine already: give its path in the job script.`,
      (f.files || []).map(fileRow).join('') || '<p class="meta">None.</p>',
      `<button class="small" data-sadd="files">+ File</button><button class="small" data-sexample="file" title="A file with a line for each value">+ Example</button>`],
    ['script', 'Job script', 'Job script', ["The script of one run: shipyard fills in the placeholders, writes it into the run's own directory and runs it there, as one task of a Slurm job array.", `<ul><li><code>#SBATCH</code> lines: what the run needs, e.g. <code>--nodes</code>, <code>--ntasks-per-node</code>, <code>--time</code>, <code>--partition</code>. The machine's options (Configuration → Runs) come first and yours win; what only they set counts too (nodes, tasks, time). Shipyard sets <code>--array</code>, <code>--job-name</code> and <code>--output</code> itself.</li>
      <li>Before it runs, the build's environment is loaded (its modules, paths) and the run settings of the machine and code.</li>
      <li><code>{launcher}</code> is the launch command configured for the machine (e.g. <code>srun --cpu-bind=cores</code>; empty without Slurm; its value on each machine: beside, under Placeholders), <code>{prefix}</code> where the build is installed.</li>
      <li>What it prints goes to <code>stdout</code> and <code>stderr</code> of the run; its exit code says whether the run worked (0).</li>
      <li><code># shipyard: for NAME</code> … <code># shipyard: end</code>: lines shipyard writes several times into the script, one copy each; no loop variable of its own: in each copy the placeholders are that copy's. A copy per value the run has, so the script stays the same however the runs are made. NAME is
        a value (What varies): <i>in one run</i> a copy per value, <code>{NAME}</code> that value; otherwise written once, with the run's; or
        a code: written into the runs that have a build of it and left out of the others; in a run group a copy per build of the code (e.g. <code>kronos:a</code> and <code>kronos:b</code>), <code>{code}</code>, <code>{variant}</code>, <code>{kronos.env}</code>, <code>{kronos.prefix}</code>, <code>{kronos.build}</code>, <code>{kronos.src}</code>, <code>{kronos.variant}</code> that build's (each copy starts with a comment <code># kronos:a</code>); in the runs of a build alone written once, <code>{kronos.env}</code>, <code>{kronos.prefix}</code> its <code>{env}</code>, <code>{prefix}</code>. So one job script serves every run of a study of several codes, each code's lines in its block. Instead of a block: each build by name, <code>{kronos:a.env}</code>, <code>{kronos:a.prefix}</code> …. A study of one code needs no block (<code>{env}</code>, <code>{prefix}</code>).</li></ul>`, 'script'],
      `${jobsOf(f).length ? `<div class="row jhead">${jobCaret(f, 0)}<b class="jtitle" data-jtoggle="0">Job script 1</b>${jobPickHtml(f, 0)}</div>` : ''}<div class="jbody" data-jbody="0" ${jobIsOpen(f, 0) ? '' : 'hidden'}>${scriptCodesHtml(f)}<textarea data-s="script" data-unit="${esc(curUnit(f).key)}" data-lang="sh" data-hlmark="study" class="mono" rows="${Math.max(10, Math.min(30, (f.script || '').split('\n').length + 2))}" spellcheck="false">${esc(f.script || '')}</textarea>
      <div class="fielderr" data-phbad>${esc(phBadText(f.script))}</div>
      <div class="meta" id="sf-outcopies">${outCopiesHtml(f)}</div>
      <div class="fields" style="margin-top:8px">${sfld('tasks per run', 'tasks', f.tasks || '', {mono: true, ph: tasksHint(f), hint: `<div class="fielderr" data-ferr="tasks"></div>the number of tasks (MPI ranks) of a run: <code>{ntasks}</code> in the launch command (<code>mpirun -n {ntasks}</code>) and the script, and <code>--ntasks</code> for Slurm unless the script sets it. A number, or with the values: <code>{gpus}</code> (one per GPU), <code>{nodes} * 4</code>, <code>min({n}, prod({grid}))</code>. Empty: from the <code>#SBATCH</code> lines and the configuration's sbatch options (<code>--ntasks</code>, <code>--ntasks-per-node</code>, <code>--gpus</code> with <code>--gpus-per-task</code>)`})}</div>
      <div id="sf-progs">${progsHtml()}</div>
      ${profileHtml(f)}</div>
      ${jobCardsHtml(f)}
      <div id="sf-profwarn">${profWarnHtml()}</div>`,
      `${jobAddHtml(f)}<button class="small" data-sexample="script" title="Replace it with an example that fits the study: its codes and how their builds share runs, the values (in one run or not), the scaling; only the PROGRAM line is yours to fill in">Example</button>`],
    ['preview', 'Preview and test', 'Preview and test', 'One run as it will be: its job script as shipyard submits it on each machine, with where each part comes from (the #SBATCH options of the machine, its environment, the code, the job script and the study; the run environment; every placeholder), and its files with the values filled in. <b>Test with Slurm</b> asks the machine whether Slurm accepts it (<code>sbatch --test-only</code>: nothing runs).',
      `<div id="sf-preview">${previewHtml()}</div>`],
    ['outputs', 'Output', 'Output files of each run', [`The files each run writes that you want: copied back after each run, to keep and to take values from (in the study's <b>Post-process</b> tab, once runs have finished: text patterns, CSV columns, JSON keys, tried live on their output). They do not exist yet: give each a path, <b>relative to the run's own directory</b>, the directory its job script runs in, one per run (<span data-rundir>${runDirHtml()}</span>), or where the program writes it (<code>$SCRATCH/out.json</code>).`,
      `<ul><li><b>path:</b> <code>timings.json</code>, <code>out/timings.json</code>; wildcards: <code>bench_out/*.csv</code> (<code>*</code> and <code>?</code> within a directory), <code>**/*.csv</code> (in any directory), <code>*</code> (every file the run writes); a directory (<code>bench_out</code>): all of it; the run's values: <code>out_{N}.json</code>; <code>{point_dir}/out.json</code>: each point's own directory (a run of several points, values in one run or a run group: a directory of each in the run's; else the run's own), the same path however the runs are made, written by the job script as <code>&gt; {point_dir}/out.json</code> inside its <code># shipyard: for</code> block (or <code>cd {point_dir}</code> there). Shipyard's own files (<code>job.sh</code>, <code>shipyard.*</code>) and hidden ones are not taken. Below each: what it matches in the last finished run; a file of 100 MB or more is marked (it is copied back after every run)</li>
      <li><b>written elsewhere:</b> <code>$SCRATCH/out_{N}.json</code>, <code>~/out.json</code>, <code>/…</code>: when the job script ends, also if it fails, shipyard copies what the run wrote there into its directory, by the file's name (<code>out_4.json</code>; a run of several points: into each <code>{point_dir}</code>), with lines it adds to the job script (tab Job script; they do not outdate a run). A file older than the run is not taken. Repeats run at the same time: <code>{repeat}</code> in the path, in the job script too, gives each its own</li>
      <li>each is copied back after the run, into the study's <code>runs/MACHINE/POINT/ID/</code> (ID: the run's number, its own); with <b>in results/</b> also into the results folder (<code>files/MACHINE/POINT/ID/</code>, its path a column of <code>results.csv</code>)</li>
      <li><code>stdout</code> and <code>stderr</code> are always copied back: a value you think of later can be read from them</li></ul>`, 'outputs'],
      `${(() => { const ks = f.keep_std || {}, kb = k => `<label class="meta" title="also in the results folder"><input type="checkbox" data-skeep="${k}" ${ks[k] !== false ? 'checked' : ''}> in results/</label>`;
        return `<div class="srow outfile head meta"><span>name</span><span>path in the run's directory</span><span>what is in it</span><span title="also in the results folder: results/files/MACHINE/POINT/ID/">in results/</span><span></span></div>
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
  const at = sections.findIndex(x => x[0] === app.runFormTab), changed = new Set(ch.map(([k]) => FORM_TAB[k]));
  const nav = (i, label) => i >= 0 && i < sections.length ? `<button data-sftab="${sections[i][0]}">${label}</button>` : '';
  return `<div class="editor" id="study-form" style="${isNew ? '' : 'margin-top:8px'}">
    <div class="shead"><div class="row"><h3>${ico('study')}${isNew ? 'New study' : 'Settings'}</h3>${!isNew && runToml ? studyTomlSeg('form') : ''}<span class="unsaved" data-sfdirty>${dirty && !isNew ? NOT_SAVED : ''}</span>
      <span class="row" data-sfacts="${actsKey(dirty, ch.length)}" style="margin-left:auto">${formActsHtml(isNew, dirty, ch.length)}</span></div>
    ${tabsHtml(sections.map(([k, short, title], i) => [k, `<span class="num">${i + 1}</span>${short}<span class="chg" ${changed.has(k) ? '' : 'hidden'} title="changed since it was saved">•</span>`, title]), app.runFormTab, 'sftab', {cls: 'tabs stabs', label: 'The steps of the study'})}</div>
    ${restoreBanner()}${conflictBox()}
    ${app.runFormErr ? `<div class="banner err" style="margin-top:8px">${errHtml(app.runFormErr)}</div>` : ''}
    <div class="sgrid"><div class="smain">
    ${sections.map(([k, , title, help, body, extra], i) => `<div data-sfpanel="${k}" ${k === app.runFormTab ? '' : 'hidden'}>${step(i + 1, title, help, `<div id="sf-flow-${k}">${phFlowHtml(k, f)}</div>` + body, extra)}
      <div class="row" style="margin-top:14px">${nav(i - 1, '← ' + (sections[i - 1] || [])[1])}<span style="margin-left:auto"></span>${nav(i + 1, (sections[i + 1] || [])[1] + ' →')}${k === 'summary' ? save : ''}</div></div>`).join('')}
    </div><aside class="sph" id="sf-ph">${placeholdersHtml()}</aside></div></div>`;
}
// The head's buttons: Revert only with changes; Save green only with them (Create: always), else it writes the study again
export const NOT_SAVED = '• not saved', SAVE_SAME = 'Nothing changed: Save writes the study again (normalized, without the TOML\'s comments)', actsKey = (dirty, n) => dirty ? 'n' + n : '';
const saveHtml = (isNew, dirty) => `<button class="${isNew || dirty ? 'primary' : ''}" data-ssave${isNew || dirty ? '' : ` title="${esc(SAVE_SAME)}"`}>${isNew ? 'Create' : 'Save'}</button>`;
export function formActsHtml(isNew, dirty, n) {
  return (isNew ? '' : '<button class="danger" data-sdelete title="Remove the study, its results and collected outputs">Delete</button><span class="sep"></span>')
    + (dirty ? `<button data-srevert title="${isNew ? 'Start the new study again' : `Back to the study as saved (${n} change${n !== 1 ? 's' : ''})`}">Revert</button>` : '')
    + saveHtml(isNew, dirty) + (isNew ? closeBtn('data-rnew-cancel', 'Close without creating', '') : '');
}
// The placeholders a study's form has, and the tab that defines each (from): the panel beside the form and the
// "defines / can use" of each tab come from this (with the values of the previewed run, once there is one).
const TAB_NUM = {};  // (tab: its number, as shown)
export const TAB_NAME = {where: 'What runs where', varies: 'What varies', repeats: 'Repeats', patch: 'Patch', build: 'Build', script: 'Job script', files: 'Input', preview: 'Preview and test', outputs: 'Output', summary: 'Summary', config: 'the configuration'};
export function phCatalog(f) {
  const sc = (f && f.scaling) || {}, over = (sc.over || 'nodes').trim() || 'nodes', out = [];
  const add = (group, from, names) => names.forEach(n => { if (n && !out.some(x => x.name === n)) out.push({name: n, group, from}); });
  if (sc.kind) add('scaling', 'varies', [over, over + '_grid', 'global_size', 'local_size']);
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
  for (const x of ((p && p.placeholders) || []).filter(x => !x.alias)) add(x.group, x.group === 'point' ? 'varies' : x.group === 'vars' || x.group === 'runvars' || x.name.startsWith('sbatch:') ? 'config' : 'where', [x.name]);  // (vars, …)
  const vals = Object.fromEntries(((p && p.placeholders) || []).map(x => [x.name, x]));
  const exprOf = Object.fromEntries(((f && f.computed) || []).map(c => [c.name.trim(), '= ' + String(c.expr || '').trim()]));  // (as typed: before the preview)
  const prof = f && f.profile && f.profile.tool ? profCommand(f.profile) : '';  // (of a run profiled: as the form has it)
  return out.map(x => ({...x, value: x.name === 'profile' ? prof : (vals[x.name] || {}).value, where: x.group === 'computed' ? exprOf[x.name] : (vals[x.name] || {}).where}));
}
const phHelp = n => PH_HELP[n] || (m => m ? {env: `the environment of ${m[1]}: its build's env.sh and run settings (a line of its own, before its launch; best in a subshell of its own)`,
  prefix: `where ${m[1]}'s build is installed`, build: `${m[1]}'s build directory`, src: `${m[1]}'s source`,
  variant: `${m[1]}'s variant`}[m[2]] : null)(/^([\w-]+(?::[\w-]+)?)\.(env|prefix|build|src|variant)$/.exec(n)) || 'click: write it where the cursor is';
export const phChip = n => `<code class="phchip"${asBtn()} data-ph="${esc(n)}" title="${esc(phHelp(n))}">{${esc(n)}}</code>`;
export const phFrom = k => k === 'config' ? '<span class="phfrom" title="from the configuration of the machine and code (Configuration → Runs)">⚙</span>'
  : `<a${asBtn()} class="phfrom" data-sftab="${k}" title="defined in ${esc(TAB_NAME[k] || k)}">${TAB_NUM[k] || '?'}</a>`;
export function phFlowHtml(key, f) {
  const cat = phCatalog(f), chips = xs => xs.map(x => phChip(x.name)).join(' ');
  const of = from => cat.filter(x => x.from === from);
  const values = cat.filter(x => x.group === 'scaling' || x.group === 'point');
  const row = (label, html) => `<b>${label}</b><span>${html}</span>`;
  const flows = {
    where: [row('defines', chips(of('where')) + ' <span class="meta">(of the run and its build)</span>'), row('can use', '<span class="meta">no placeholders: it decides what the others have</span>')],
    varies: [row('defines', chips(of('varies')) + (values.length ? '' : ' <span class="meta">and a placeholder for each value you add</span>')),
             row('can use', '<span class="meta">in the text of a use: <code>{}</code>, its value; a flag or a line of a file also any value of the run; a compile-time use only its own value (a script: the values it sets, chosen in its first field)</span>')],
    script: [row('defines', chips(of('script')) + ' <span class="meta">({nodes} and {ntasks} from its #SBATCH lines, the configuration\'s sbatch options and tasks per run, in those lines too, unless a value has the name; {profile} from Profiling)</span>'), row('can use', '<span class="meta">every placeholder on the right</span>')],
    files: [row('defines', '<span class="meta">no placeholders: files in the run\'s directory</span>'), row('can use', '<span class="meta">every placeholder on the right (with <i>fill in placeholders</i>)</span>')],
    preview: [row('shows', '<span class="meta">every placeholder with the value of the run chosen</span>')],
    outputs: [row('defines', '<span class="meta">no placeholders: the files Post-process reads, and the results folder keeps</span>'), row('can use', `<span class="meta">in a path: the run's values</span> ${chips(values) || '<span class="meta">(the values of What varies)</span>'} <span class="meta">and wildcards <code>*</code> <code>?</code> <code>**/</code>; relative to the run's directory, or elsewhere (<code>$SCRATCH/…</code>, there also <code>{repeat}</code>)</span>`)],
    results: [row('defines', '<span class="meta">no placeholders: the columns of the results table</span>'), row('can use', '<span class="meta">no placeholders: the files are stdout, stderr and the output files</span>')],
    summary: []};
  const r = flows[key] || [];
  return r.length ? `<div class="phflow">${r.join('')}</div>` : '';
}
