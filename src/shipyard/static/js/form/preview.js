// Preview and Try: the job scripts of a point, the placeholders, the source as patched, a test of the script
import {app} from '../app.js';
import {keepOpen, xcol} from '../config/explain.js';
import {tabOn, tabsHtml} from '../lib/keys.js';
import {textView} from '../lib/log.js';
import {cT, msgT, tT} from '../lib/names.js';
import {paint, unpressed} from '../lib/paint.js';
import {isPhone, onPhone, phoneFold} from '../lib/phone.js';
import {stepInSight} from '../lib/reveal.js';
import {$, api, asBtn, esc, fmtH, foldBtn, ico, itemsHtml, shPath} from '../lib/util.js';
import {helpFold, langOf} from '../lib/widgets.js';
import {syncRoute} from '../nav.js';
import {loadOutMatches} from '../runs/post.js';
import {phCatalog, phFrom} from './editor.js';
import {curUnit, errHtml, formRuns, formUnits, jobErrs, rangeNoteHtml} from './fields.js';
import {autoPrograms, blockOpen, loadBuilds, updateBuildParts} from './build.js';
import {profWarnHtml} from './jobs.js';
import {markFields} from './marks.js';
import {PH_GROUPS, PH_HELP, runTry, srcCheckHtml} from './model.js';
import {loadPatchFiles} from './patch.js';
import {phRepaint, setKnown} from './phcheck.js';
import {pointsHtml} from './ptable.js';
import {readStudyForm} from './read.js';
import {studyValues} from './places.js';
import {paintUsedIn, summaryHtml} from './summary.js';
export let runPrevBusy = false;
let runPrevTimer = null, runTestBusy = false, runPrevAsk = null;  // (runPrevAsk: the preview asked, until it is answered)
function tryHtml() {
  const o = runTry.out;
  if (!o) return '';
  if (o.error) return `<div class="banner err" style="margin:6px 0 0">${esc(o.error)}</div>`;
  const vals = Object.entries(o.values || {});
  return `${vals.length ? `<table class="kv" style="margin-top:6px">${vals.map(([k, v]) => `<tr><th>${esc(k)}</th><td class="mono">${esc(JSON.stringify(v))}</td></tr>`).join('')}</table>` : ''}
    ${(o.problems || []).length ? `<div class="banner err" style="margin:6px 0 0">${itemsHtml(o.problems)}</div>` : vals.length ? '' : '<p class="meta">Nothing found.</p>'}
    ${runTry.src && o.files ? `<div class="meta">its files: ${o.files.map(x => `<code>${esc(x)}</code>`).join(' ')}</div>` : ''}`;
}
export async function tryExtract() {
  app.runForm = readStudyForm();
  runTry.busy = true; runTry.out = null;
  const b = $('[data-stry]'); if (b) { b.disabled = true; b.classList.add('busy'); }
  const body = {name: app.runNew ? null : app.runSel, form: app.runForm, ...(runTry.src ? {run: +runTry.src} : {sample: {file: runTry.file || 'stdout', text: runTry.text}})};
  try { runTry.out = await api('/api/studies/extract', body); } catch (e) { runTry.out = {error: e.message}; }
  runTry.busy = false;
  if (b && document.body.contains(b)) { b.disabled = false; b.classList.remove('busy'); }
  const o = $('#sf-tryout'); if (o) o.innerHTML = tryHtml();
}
// ({launcher} on each machine of the study: it is the machine's)
function phEach(name) {
  const ms = (app.runPrev && app.runPrev.machines) || [];
  if (name !== 'launcher' || ms.length < 2) return '';
  return ms.map(m => `<div class="phc part" title="{launcher} on ${esc(tT(m.target))} (${m.launcher === 'slurm' ? 'Slurm' : 'no scheduler'})${m.launch_error ? ': ' + esc(msgT(m.launch_error)) : ''}"><span class="meta mono">${m.code ? esc(cT(m.code)) + ' @ ' : ''}${esc(tT(m.target))}</span><span class="mono">${m.launch === undefined ? '–' : esc(m.launch) || '<i class="meta">empty</i>'}</span></div>`).join('');
}
// Several job scripts (a code's builds that run alone, a run group: formUnits): the run previewed is one of the job
// script shown, in the tab Job script; in Preview any can be picked
const manyScripts = f => !!f && !f.one_script && formUnits(f).length > 1;
const isOf = (r, u) => !!(r && (r.builds || []).length && r.builds.every(b => u.builds.includes(b)));
const pickedRun = p => ((p && p.pick && p.runs) || []).find(r => r.target === p.pick.target && r.slug === p.pick.slug && r.rep === p.pick.rep);
export function runOfUnit(p, u, near) {  // (the first without a problem: at near's point, else on its machine)
  const rs = ((p && p.runs) || []).filter(r => r.target && !r.problem && isOf(r, u)), n = near || {};
  return rs.find(r => r.target === n.target && r.slug === n.slug) || rs.find(r => r.target === n.target) || rs[0] || null;
}
const toFollow = f => app.runFormTab === 'script' && manyScripts(f) && pickedRun(app.runPrev) && !isOf(pickedRun(app.runPrev), curUnit(f)) ? runOfUnit(app.runPrev, curUnit(f), app.runPrev.pick) : null;
export function pickRun(r) { app.runPrevPick = r && {target: r.target, slug: r.slug, rep: r.rep}; app.runTest = null; }
function followUnit(f) {  // (a run of the job script shown picked, unless it was already)
  const r = toFollow(f), k = app.runPrevPick;
  if (!r || (k && k.target === r.target && k.slug === r.slug && k.rep === r.rep)) return;
  pickRun(r); schedulePreview(0);
}
function valuesOfHtml(f, p) {
  if (toFollow(f)) return '<span class="pulse">working out the values…</span>';
  const run = manyScripts(f) && pickedRun(p), u = run && formUnits(f).find(x => isOf(run, x));
  return `Values: of ${esc(p.pick.slug)} on ${esc(tT(p.pick.target))}${u ? ` (the runs of ${esc(u.label)}${app.runFormTab === 'script' && u.key !== curUnit(f).key ? `: ${esc(curUnit(f).label)} has none without a problem` : ''})` : ''}.`;
}
export function placeholdersHtml(f = app.runForm) {
  const p = app.runPrev, cat = phCatalog(f), has = !!(p && p.placeholders && p.placeholders.length);
  const head = `<div class="help"><code>{NAME}</code> is replaced by the run's value in the job script and the files. Click one to write it where the cursor is; the number is the tab that defines it.
    ${has ? valuesOfHtml(f, p) : runPrevBusy ? '<span class="pulse">working out the values…</span>' : 'Values: once the form gives a run (see Preview).'}</div>`;
  const syntax = `<div class="help" style="margin-top:10px">${helpFold('ph', '', `<ul><li><code>{NAME[0]}</code>, <code>{NAME[1]}</code>, …: the parts of a value like <code>2x3x4</code>, counted from 0 (<code>{nodes_grid[0]}</code> is 2, <code>{nodes_grid[2]}</code> is 4); listed under each such value below. In a script on the source, the whole value is <code>$VALUE</code>: <code>IFS=x read PX PY PZ &lt;&lt;&lt; "$VALUE"</code></li><li><code>{nodes_grid[0] * node_ranks[0]}</code>, <code>{size[3] / nodes_grid[3]}</code>, <code>{max(nodes, 2)}</code>: arithmetic of values and their parts (<code>+ - * / // % **</code>, <code>( )</code>, prod, sum, min, max, round …), worked out for each run; grids part by part (<code>{nodes_grid * node_ranks}</code>: <code>1x1x2x2 * 1x2x2x2</code> = <code>1x2x4x4</code>). To name one: a computed value (What varies)</li><li><code>{sbatch:cpus_per_task}</code>: an sbatch option the configuration sets (of the machine, its environment or the code: under Machine), also in arithmetic: <code>{min(ntasks, sbatch:ntasks_per_node)}</code></li><li><code>{{NAME}}</code>: writes <code>{NAME}</code> itself</li><li><code>\${VAR}</code>: the shell's, left alone</li></ul>`, 'syntax: <code>{NAME[0]}</code>, arithmetic, <code>{{NAME}}</code>')}</div>`;  // (after the chips: what you look for first)
  return phoneFold('sf-phfold', 'Placeholders', head + PH_GROUPS.map(([g, title]) => {
    const items = cat.filter(x => x.group === g);
    if (!items.length) return '';
    // (a grid, 2x3x4: its parts too; a value in one run, all its values, 1x2 2x2: each part of each, 1 2 and 2 2)
    const GRID = /^\d+(\.\d+)?(x\d+(\.\d+)?)+$/, vs = x => String(x.value ?? '').split(' ').filter(Boolean);
    const parts = x => { const gs = vs(x).map(v => GRID.test(v) ? v.split('x') : null); return gs.length && gs.every(g => g && g.length === gs[0].length) ? gs[0].map((_, i) => gs.map(g => g[i]).join(' ')) : []; };
    return `<div class="phg"><b>${title}</b>${items.map(x => `<div class="phc${x.where ? ' withsrc' : ''}"${asBtn()} data-ph="${esc(x.name)}" title="${esc((PH_HELP[x.name] || [...(f.axes || []), ...(f.computed || [])].find(a => a.name.trim() === x.name && a.about) ? (PH_HELP[x.name] || [...(f.axes || []), ...(f.computed || [])].find(a => a.name.trim() === x.name && a.about).about) + '\n' : '') + (x.where ? (g === 'computed' ? `computed: ${x.name} ${x.where}, for each run\n` : `${g === 'runvars' ? 'a run var' : g === 'machine' ? `the sbatch option --${x.name.slice(7).replaceAll('_', '-')}` : 'a build var'} of ${x.where}\n`) : '') + (x.value ?? ''))}">${phFrom(x.from)}<code>{${esc(x.name)}}</code><span class="mono">${x.value === undefined ? '–' : esc(x.value)}</span>${x.where ? `<span class="phwhere">${g === 'computed' ? '' : 'from '}${esc(x.where)}</span>` : ''}</div>${phEach(x.name)}`
      + parts(x).map((v, i) => `<div class="phc part"${asBtn()} data-ph="${esc(x.name)}[${i}]" title="part ${i + 1} of ${esc(x.name)} (counted from 0)${vs(x).length > 1 ? `: of each of its values (in one run: in a # shipyard: for ${esc(x.name)} block, that value's)` : ''}">${phFrom(x.from)}<code>{${esc(x.name)}[${i}]}</code><span class="mono">${esc(v)}</span></div>`).join('')).join('')}</div>`;
  }).join('') + syntax);
}
export function previewHtml() {
  const p = app.runPrev;
  if (!p) return `<p class="meta${runPrevBusy ? ' pulse' : ''}">${runPrevBusy ? 'working out…' : 'Shown as soon as the form gives a run.'}</p>`;
  if (p.error && !p.script) return `<div class="banner err">${errHtml(p.error)}</div>`;
  const opts = (p.runs || []).filter(r => r.target);
  const key = r => [r.target, r.slug, r.rep].map(x => encodeURIComponent(x)).join(' '), cur = key(p.pick);  // (not \0: an attribute cannot hold it)
  const tabs = p.points ? [['script', 'step.sh'], ['job', 'its job'], ...Object.keys(p.files || {}).map(k => ['file:' + k, k])] : [['script', 'job script'], ...Object.keys(p.files || {}).map(k => ['file:' + k, k]), ...(p.build ? [['build', 'the build (compile-time values)']] : []), ...((p.build && p.build.edits) || app.runSrc.out || app.runSrc.busy ? [['source', 'changes to the source']] : [])];
  if (!tabs.some(t => t[0] === app.runPrevTab)) app.runPrevTab = 'script';
  const text = app.runPrevTab === 'script' ? p.script : app.runPrevTab === 'job' ? p.job_script : app.runPrevTab === 'build' ? buildText(p.build) : (p.files || {})[app.runPrevTab.slice(5)];
  const t = app.runTest, probs = [...(p.problems || []), ...jobErrs(p)];
  return `<div class="row"><select id="sf-pick" style="max-width:100%">${opts.map(r => `<option value="${esc(key(r))}" ${key(r) === cur ? 'selected' : ''} ${r.problem ? 'disabled' : ''}>${esc(tT(r.target))} · ${esc(r.slug)}${r.code && p.points && !r.slug.includes('code=') ? ' · ' + esc(cT(r.code)) : ''}${r.rep > 1 ? ' · repeat ' + r.rep : ''}${r.problem ? ' (problem)' : ''}</option>`).join('')}</select>
      ${p.points ? '' : `<button data-stest class="${runTestBusy ? 'busy' : ''}" ${runTestBusy || p.launcher !== 'slurm' ? 'disabled' : ''} title="${p.launcher === 'slurm' ? 'sbatch --test-only on the machine: whether Slurm accepts it, and when it would start (nothing runs)' : 'runs without Slurm (the shell launcher)'}">Test with Slurm</button>`}</div>
    ${t ? `<div class="banner ${t.ok ? 'info' : 'err'}" style="margin:8px 0 0">${t.ok === null ? '' : t.ok ? '✓ ' : '✗ '}${esc(t.text)}</div>` : ''}
    <div class="meta" style="margin-top:6px">${esc(p.launcher === 'slurm' ? 'Slurm' : 'without Slurm (one after another)')} · ${p.res.nodes} node${p.res.nodes !== 1 ? 's' : ''}, <span title="${esc(p.res.ntasks_from ? 'from ' + p.res.ntasks_from : 'nothing gives the number of tasks: set tasks per run (Job script)')}">${p.res.ntasks} task${p.res.ntasks !== 1 ? 's' : ''}${p.res.ntasks_from ? '' : ' <span class="bad">(a guess)</span>'}</span>${p.res.time ? ', at most ' + esc(p.res.time) : ''}${p.node_hours != null ? ` · ${esc(fmtH(p.node_hours, '≤ '))} node-hours` : ' · no --time: node-hours unknown'} · in <span class="mono">${esc(shPath(p.run_dir))}</span></div>
    ${p.res.aside ? `<div class="meta" style="color:var(--warn)">${esc(p.res.aside.replace(/^; /, ''))}</div>` : ''}
    ${p.dropped && p.dropped.length ? `<div class="meta" style="color:var(--warn)">left out (shipyard sets them): ${p.dropped.map(x => `<code>${esc(x)}</code>`).join(' ')}</div>` : ''}
    ${probs.length ? `<div class="banner err" style="margin:6px 0 0">${itemsHtml(probs, errHtml, 5)}</div>` : ''}
    ${p.points ? `<div class="meta" style="margin-top:4px">an attempt of ${esc(p.pick.slug)} (step ${esc(p.pick.step || '')}), run in its own directory as <code>bash step.sh</code>; its job here alone (a Run puts the other data points of its machine and options into the same job)</div>` : ''}
    ${tabsHtml(tabs.map(([k, l]) => [k, esc(l)]), app.runPrevTab, 'sptab', {label: 'What the run gets'})}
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
    return {caret: `<span class="jcaret"${foldBtn(open, 'the env.sh')} data-k="je:${esc(key)}" data-jenv="${esc(key)}" data-d="${open ? '▾' : '▸'}" title="${open ? 'Close' : 'Show'} what it loads: the env.sh of the build${slot === 'env' ? '' : ' ' + esc(slot)} (as its recipe writes it)"></span>`,
            box: open ? `<span class="jfile" data-d="${esc(shPath(path))}:">${esc(String(text).replace(/\n$/, ''))}</span>` : '',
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
    return `<span class="tk ph"${asBtn()} data-xph="${esc(t.ph)}" style="--c:var(${col(x.layer)})" title="${esc(`${t.raw} = ${t.value === '' ? '(empty)' : t.value}\n${x.source || ''}\n(click: where it comes from, under Placeholders)`)}">${body}</span>`;
  }).join('');
  const hist = o => `${o.name}:\n` + o.events.map(e => `  ${e.action === 'set' ? 'set' : e.action === 'same' ? 'again' : 'changed to'} ${e.text} (${e.layer === null ? 'shipyard' : e.layer + ' ' + L[e.layer].name})${e.why ? ': ' + e.why : ''}`).join('\n');
  // (in the script: the badges and notes are drawn, not text: a copy of it is the script)
  const pbadge = n => n === null || n === undefined ? `<span class="xn" style="--c:var(--muted)" data-d="shipyard" title="shipyard itself"></span>`
    : `<span class="xn" style="--c:var(${col(n)})" data-d="${n}" title="${esc(L[n].name + (L[n].table ? ' — ' + L[n].table : ''))}"></span>`;
  const line = (body, n) => `<span class="jl">${body}</span>${pbadge(n)}\n`;
  const slurm = j.launcher === 'slurm', sb = slurm ? '#SBATCH ' : '# (#SBATCH) ';
  let out = j.points ? `<span class="jc"># the job's #SBATCH options (its allocation: shipyard's job script for the data points of this machine and options)</span>\n`
    : `<span class="jc">#!/bin/bash</span>\n<span class="jc"># shipyard: study ${esc(j.study || '')}, ${esc(p.pick.target)}${slurm ? `, a job array of ${j.ntasks} run${j.ntasks !== 1 ? 's' : ''}` : `, ${j.ntasks} run${j.ntasks !== 1 ? 's' : ''} one after another (no scheduler)`}</span>\n`;
  out += j.own.map(o => line(`<span class="tk fixed" style="--c:var(--muted)" title="${esc(o.why)}">${sb}${esc(o.text)}</span>`, null)).join('');
  out += j.sbatch.map(o => line(`<span class="tk" style="--c:var(${col(o.layer)})" title="${esc(hist(o))}">${sb}${toks(o.tokens)}</span>${o.events.length > 1 ? `<span class="jrep" title="${esc(hist(o))}" data-d="replaces ${esc(o.events.slice(0, -1).map(e => e.text.split('=').slice(1).join('=') || e.text).reverse().join(', '))}"></span>` : ''}`, o.layer)).join('');
  out += `\n<span class="jc"># 1. ${j.points ? 'the attempt\'s own directory (each attempt of the job: a job step there)' : 'this run, its own directory (task table: tasks/INDEX.sh, by the array index)'}</span>\n`;
  out += line(`<span class="tk" style="--c:var(${col(L.findIndex(l => /^this (run|attempt)/.test(l.name)))})">cd ${esc(shPath(j.run_dir))}</span>`, L.findIndex(l => /^this (run|attempt)/.test(l.name)));
  out += `<span class="jc"># 2. ${j.points ? 'its step.sh, run there with: bash step.sh (the environment, the setup, the step script); its {env} loads the environment' : `the run's script: ${esc('job.sh')} in its directory, run there with: bash job.sh; its {env} loads the environment`}${jobFilled ? '' : ' (tick “placeholders filled in” to see it)'}${(j.outputs || []).length ? `; when it ends, shipyard copies ${esc(j.outputs.join(', '))} into its directory (the lines it adds: in its job.sh, below)` : ''}</span>\n<span class="jsep"></span>`;
  // a # shipyard: for block (values in one run, several builds of a code): open, each copy with its own values (as
  // job.sh has them, after a comment naming it); closed, as written; the caret before it switches
  const treeHtml = (items, path) => {
    let s = '', run = [];
    const flush = () => { if (run.length) { s += toks(run, run); run = []; } };
    for (const x of items) {
      if (!x.block) { run.push(x); continue; }
      flush();
      const b = x.block, key = `${path}${b.n}`, open = !jobShut.has(key), n = b.copies.length, ind = (b.head.match(/^[ \t]*/) || [''])[0];
      const caret = `<span class="jcaret"${foldBtn(open, 'the block')} data-k="jb:${esc(key)}" data-jblk="${esc(key)}" data-d="${open ? '▾' : '▸'}" title="${open ? 'Close it: the block as written' : `Open it: its ${n} cop${n === 1 ? 'y' : 'ies'}, each with its own values, as job.sh has them`}"></span>`;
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
  const opts = `<table class="xtab" data-cards><tr><th>option</th><th>now</th><th data-l="how">how it came about, layer by layer</th></tr>
    ${j.own.map(o => `<tr><td class="mono">${esc(o.text.split('=')[0])}</td><td class="xwrap"><code>${esc(o.text.split('=').slice(1).join('='))}</code></td><td>${badge(null)} <span class="meta">${esc(o.why)}</span></td></tr>`).join('')}
    ${j.sbatch.map(o => `<tr class="${o.events.length > 1 ? 'xchanged' : ''}"><td class="mono">${esc(o.name)}</td><td class="xwrap"><code class="xfin" style="--c:var(${col(o.layer)})">${esc(o.text.split('=').slice(1).join('=') || '(set)')}</code></td><td>${evh(o)}</td></tr>`).join('')}</table>
    ${j.dropped.length ? `<p class="meta">Left out of the job script's #SBATCH lines (shipyard sets them): ${j.dropped.map(o => `<code>${esc(o)}</code>`).join(' ')}</p>` : ''}`;
  const layers = `<table class="xtab" data-cards="mark"><tr><th></th><th data-l="">layer (a later one wins), why it applies</th><th>decides</th></tr>
    ${L.map(l => `<tr class="${l.decides.length ? '' : 'xempty'}"><td>${badge(l.n)}</td><td><b>${esc(l.name)}</b>${l.table ? ` <span class="mono meta">${esc(l.table)}</span>` : ''}<div class="meta">${esc(l.why)}</div></td><td>${l.decides.map(d => `<span class="xdec">${esc(d)}</span>`).join(' ')}</td></tr>`).join('')}</table>`;
  const phRow = ([n, x]) => `<tr data-xphrow="${esc(n)}"><td class="mono">{${esc(n)}}</td><td class="mono xwrap">${x.value === '' ? '<span class="meta">(empty)</span>' : esc(x.value)}</td><td>${badge(x.layer)} <span class="meta">${esc(x.source)}</span></td></tr>`;
  const used = Object.entries(ph).filter(([, x]) => x.used), rest = Object.entries(ph).filter(([, x]) => !x.used);
  const phs = `<table class="xtab" data-cards><tr><th>placeholder</th><th>value</th><th>from</th></tr>${used.map(phRow).join('')}</table>
    ${rest.length ? `<details ${keepOpen('job-ph-more')}><summary class="meta">${rest.length} more, not used in it: ${rest.map(([n]) => esc(n)).join(', ')}</summary><table class="xtab" data-cards>${rest.map(phRow).join('')}</table></details>` : ''}`;
  const ms = pvMachines(p);
  const isPick = m => m.target === p.pick.target && (!m.code || m.code === (p.pick.unit ?? p.pick.code));
  const machines = ms.length > 1 ? `<span class="segs" style="margin-bottom:0">${ms.map(m => `<a${asBtn(isPick(m))} class="${isPick(m) ? 'on' : ''}" ${m.script && !isPick(m) ? `data-spickm="${esc([m.target, m.slug, m.rep].map(x => encodeURIComponent(x)).join(' '))}"` : ''} title="${esc(msgT(m.launch_error) || `the same point on ${tT(m.target)}`)}">${ico('machine')}${m.code ? esc(cT(m.code)) + ' @ ' : ''}${esc(tT(m.target))}${m.launch_error ? ' ⚠' : ''}</a>`).join('')}</span>` : '';
  return `<div class="xpl">
    <div class="row xhead">${machines}<span class="meta">${j.points ? `what an attempt of ${esc(p.pick.slug)} runs` : slurm ? 'what is submitted with sbatch, for this run' : 'what runs, for this run (no scheduler: the #SBATCH lines are comments)'}; each part in the colour of where it comes from (hover: how; a placeholder: click, where its value comes from)</span>
      <label class="meta" style="margin-left:auto;display:inline-flex;gap:5px;align-items:center"><input type="checkbox" data-jfill ${jobFilled ? 'checked' : ''}>placeholders filled in</label></div>
    <pre class="xtok jobscript">${out}</pre>
    <div class="subhead">Order of precedence <span class="help">where the parts come from, the least specific first: a later one wins (the machine's options, then the environment's, the code's, the job script's, the study's own on the machine); then where the placeholders come from</span></div>${layers}
    <div class="subhead">#SBATCH options <span class="help">how each came about: an option given again replaces the earlier one</span></div>${opts}
    <div class="subhead">Placeholders <span class="help">their values for this ${j.points ? 'attempt' : 'run'} and where they come from</span></div>${phs}
    ${j.points ? `<details ${keepOpen('job-files')}><summary class="meta">the files as shipyard writes them on the machine: the job's script, the attempt's step.sh</summary>
      <p class="meta">${esc(shPath(j.jobdir))}/job.sh <span class="help">(the job: its attempts one after another, each a job step)</span></p><pre class="log" data-lang="sh" style="max-height:40vh">${esc(p.job_script || '')}</pre>
      <p class="meta">${esc(shPath(j.run_dir))}/step.sh <span class="help">(the attempt's)</span></p><pre class="log" data-lang="sh" style="max-height:40vh">${esc(p.script || '')}</pre></details></div>` : `<details ${keepOpen('job-files')}><summary class="meta">the files as shipyard writes them on the machine: the array's script, the run's task file, the run's job.sh</summary>
      <p class="meta">${esc(shPath(j.jobdir))}/job.sh <span class="help">(the job array: one for the runs on ${esc(tT(p.pick.target))} with the same build and options; submitted with sbatch)</span></p><pre class="log" data-lang="sh" style="max-height:40vh">${esc(p.array_script || '')}</pre>
      <p class="meta">${esc(shPath(j.jobdir))}/tasks/INDEX.sh <span class="help">(this run's: sourced by its task)</span></p><pre class="log" data-lang="sh">${esc(j.task || '')}</pre>
      <p class="meta">${esc(shPath(j.run_dir))}/job.sh <span class="help">(the run's script)</span></p><pre class="log" data-lang="sh" style="max-height:40vh">${esc(p.script || '')}</pre></details></div>`}`;
}
export function wireJobView() {
  onPhone(() => { if ($('#study-form')) updatePreviewParts(); });
  document.addEventListener('change', ev => { if (ev.target.matches && ev.target.matches('[data-jfill]')) { jobFilled = ev.target.checked; updatePreviewParts(); } });
  document.addEventListener('click', ev => { const c = ev.target.closest && ev.target.closest('[data-jenv]'); if (c) { const k = c.dataset.jenv; jobEnvOpen.has(k) ? jobEnvOpen.delete(k) : jobEnvOpen.add(k); updatePreviewParts(); } });
  document.addEventListener('click', ev => { const c = ev.target.closest && ev.target.closest('[data-jblk]'); if (c) { const k = c.dataset.jblk; jobShut.has(k) ? jobShut.delete(k) : jobShut.add(k); updatePreviewParts(); } });
}
// The job script on each machine of the study (several): the same point, each as it runs there.
const pvMachines = p => (p.machines || []).filter(m => m.script || m.launch_error);
function pvMachinesHtml(p) {
  return pvMachines(p).map(m => {
    const cur = m.target === p.pick.target && (!m.code || m.code === (p.pick.unit ?? p.pick.code)), other = m.slug && (m.slug !== p.pick.slug || m.rep !== p.pick.rep);
    const r = m.res || {};
    return `<div class="pvm" style="margin:10px 0"><div class="row" style="gap:8px"><b class="mono">${m.code ? esc(cT(m.code)) + ' @ ' : ''}${esc(tT(m.target))}</b>
        <span class="meta">${m.launcher === 'slurm' ? 'Slurm' : 'no scheduler'}${m.script ? ` · {launcher} = <code>${esc(m.launch) || '(empty)'}</code> · ${r.nodes} node${r.nodes !== 1 ? 's' : ''}, ${r.ntasks} task${r.ntasks !== 1 ? 's' : ''}${other ? ` · ${esc(m.slug)}${m.rep > 1 ? ' repeat ' + m.rep : ''} (the point picked has no run here)` : ''}` : ''}</span>
        <span style="margin-left:auto"></span>${cur ? '<span class="meta">picked: the other tabs show this one</span>' : m.script ? `<button class="small" data-spickm="${esc([m.target, m.slug, m.rep].map(x => encodeURIComponent(x)).join(' '))}" title="Show its files, job array and test with Slurm in the other tabs">Pick</button>` : ''}</div>
      ${m.script ? `${m.run_sbatch && m.run_sbatch.length ? `<div class="meta">sbatch: ${m.run_sbatch.map(o => `<code>${esc(o)}</code>`).join(' ')}</div>` : ''}<pre class="log" data-lang="sh" style="max-height:40vh">${esc(m.script)}</pre>` : `<div class="banner err">${errHtml(m.launch_error)}</div>`}</div>`;
  }).join('');
}
// the study's changes to the source (markers filled in, scripts run) for the run picked, tried on a throwaway copy of the code
const srcPrevKey = () => JSON.stringify({form: readStudyForm(), pick: app.runPrevPick || (app.runPrev && app.runPrev.pick), loc: app.runLoc});
export function gitDiffHtml(d) {
  return d.split('\n').map(l => `<span class="${/^(\+\+\+|---|diff |index |new file|deleted file|similarity|rename )/.test(l) ? 'dh' : l[0] === '+' ? 'da' : l[0] === '-' ? 'dr' : l.startsWith('@@') ? 'dc' : 'dl'}">${esc(l)}</span>`).join('\n');
}
export function showFormTab(k) {  // (only shows another part of the form: the fields stay as they are)
  app.runFormTab = k;
  document.querySelectorAll('#study-form [data-sfpanel]').forEach(x => { x.hidden = x.dataset.sfpanel !== app.runFormTab; });
  tabOn($('#study-form .stabs'), 'sftab', app.runFormTab);
  if (app.runFormTab === 'summary') $('#sf-summary').innerHTML = summaryHtml();
  if (app.runFormTab === 'varies') paintUsedIn();
  if (app.runFormTab === 'build' && blockOpen('patches', (readStudyForm().patches || []).length > 0)) loadPatchFiles();
  if (app.runFormTab === 'outputs') loadOutMatches();
  if (['build', 'script', 'summary'].includes(app.runFormTab) && !app.runBuilds.busy && (!app.runBuilds.out || app.runBuilds.sent !== JSON.stringify(readStudyForm()) || app.runFormTab === 'build')) loadBuilds();
  else if (app.runFormTab === 'script') autoPrograms();
  if (['script', 'steps'].includes(app.runFormTab)) { const f = readStudyForm(); followUnit(f); $('#sf-ph').innerHTML = placeholdersHtml(f); }
  syncRoute();
  const g = $('#study-form .sgrid'), h = $('#study-form > .shead');  // (the tab's top, under the sticky head: in sight)
  if (isPhone()) stepInSight($('#study-form .stabs'), g);
  else if (g.getBoundingClientRect().top < h.getBoundingClientRect().bottom) g.scrollIntoView({block: 'start'});
}
function srcPrevHtml() {
  const o = app.runSrc.out, stale = o && app.runSrc.sent !== srcPrevKey();
  const head = `<div class="row" style="margin-top:6px"><button data-ssrctry class="${app.runSrc.busy ? 'busy' : ''}" ${app.runSrc.busy ? 'disabled' : ''}>${o ? 'Try again' : 'Try them on a copy of the source'}</button>
    <span class="meta">The markers filled in and the scripts run, one after another, for the run picked above, on a throwaway copy of the code at the commit its build uses: here, not on the machine (scripts: without the build's environment). The code's clone is not changed.</span></div>`;
  if (!o) return head + (app.runSrc.busy ? '<p class="meta pulse">trying…</p>' : '');
  if (o.error) return head + `<div class="banner err">${errHtml(o.error)}</div>`;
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
export async function sourcePreview() {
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
// An output file's path outside the run's directory (/…, ~/…, $VAR/…): shipyard copies it there when the job script ends
export const elsewhere = p => /^\s*[/~$]/.test(p || '');
export function outCopiesHtml(f) {  // (below the job script: the lines it gets for them)
  const ps = ((f && f.outputs) || []).map(o => (o.path || '').trim()).filter(elsewhere);
  return ps.length ? `Shipyard adds lines to it: when it ends, ${ps.map(p => `<code>${esc(p)}</code>`).join(', ')} ${ps.length > 1 ? 'are' : 'is'} copied into the run's directory (tab <a${asBtn()} data-sftab="outputs">Output</a>). They do not count for whether a run is outdated.` : '';
}
export const outName = p => String(p || '').split('/').pop().replace(/\$?\{[^}]*\}|\$\w+|[*?]/g, '').replace(/[._-]+(?=\.|$)/g, '').replace(/\.[^.]*$/, '');
export function outFileSelect(cur, attr, title) {  // stdout, stderr and the output files (a file of before: as it is)
  const outs = ((app.runForm && app.runForm.outputs) || []).filter(o => (o.path || '').trim()).map(o => [(o.name || '').trim() || o.path.trim(), o.path.trim()]);
  const opts = [['stdout', ''], ['stderr', ''], ...outs.map(([n, p]) => [n, n === p ? '' : p])];
  cur = cur || 'stdout';
  if (!opts.some(o => o[0] === cur)) opts.push([cur, (o => o ? `the path of ${o[0]}` : 'not an output file')(outs.find(o => o[1] === cur))]);
  return `<select ${attr} class="mono" title="${esc(title)}">${opts.map(([n, p]) => `<option value="${esc(n)}" ${n === cur ? 'selected' : ''}>${esc(n)}${p ? ' — ' + esc(p) : ''}</option>`).join('')}</select>`;
}
export function runDirHtml() {  // (where a run's files are: its directory on the machine)
  const d = app.runPrev && app.runPrev.run_dir;
  return d ? `for the run of the preview: <code>${esc(shPath(d))}</code>` : '<code>&lt;root&gt;/studies/NAME/runs/MACHINE/POINT/ID</code> (ID: its number) on the machine';
}
// a computed value in the run of the preview: its value, or what is wrong with it (red)
export function computedValHtml(n) {
  const p = app.runPrev, x = ((p && p.placeholders) || []).find(q => q.name === n);
  const errs = p ? [...(p.error ? [p.error] : []), ...(p.problems || [])].filter(e => n && e.includes(`computed value ${n} `)) : [];
  if (errs.length) return `<span class="bad" title="${esc(errs.join('\n'))}">✗ ${esc(errs[0].replace(/^.*?computed value \S+ = .*?: /, ''))}</span>`;
  return x ? `<span class="meta mono" title="its value in the run of the preview${p.pick ? ` (${esc(p.pick.slug)} on ${esc(tT(p.pick.target))})` : ''}">= ${esc(x.value)}</span>` : '';
}
export function wireRanges() {
  document.addEventListener('input', ev => {  // (a value's ranges: what they give, as typed)
    const t = ev.target;
    if (!t.matches || !t.matches('[data-srow="axes"] [data-r="values"]')) return;
    const n = t.parentElement.querySelector('[data-rng]'), h = rangeNoteHtml(t.value);
    if (n && n.innerHTML !== h) n.innerHTML = h;
  });
}
// An output file's condition (only if): the names it can read (the study's values, the computed ones, those of each run),
// and of how many of the preview's runs it is copied back
const WHEN_OWN = ['code', 'variant', 'branch', 'machine', 'target', 'env', 'nodes', 'ntasks', 'repeat'];
export const whenNames = f => [...new Set([...studyValues(f).map(v => v.name), ...(f.computed || []).map(c => c.name.trim()).filter(Boolean), ...WHEN_OWN])];
export function whenCountHtml(o) {
  const x = String(o.when || '').trim() && app.runPrev && !app.runPrev.error && (app.runPrev.expected || {})[(o.name || '').trim() || (o.path || '').trim()];
  if (!x) return '';
  const [n, of] = x;
  return n ? (n < of ? `expected of ${n} of ${of} runs` : of > 1 ? `expected of all ${of} runs` : 'expected of the one run') : `<span class="warn">⚠ expected of no run (of ${of})</span>`;
}
export function updatePreviewParts() {  // (the focus kept: a placeholder, a link)
  document.querySelectorAll('[data-srow="computed"]').forEach(r => { const e = r.querySelector('[data-cval]'), n = r.querySelector('[data-r="name"]'); if (e && n) e.innerHTML = computedValHtml(n.value.trim()); });
  document.querySelectorAll('[data-rundir]').forEach(e => { e.innerHTML = runDirHtml(); });
  const fo = (readStudyForm() || {}).outputs || [];
  document.querySelectorAll('[data-owhen]').forEach(e => { const o = fo[+e.dataset.owhen]; e.innerHTML = o ? whenCountHtml(o) : ''; });
  document.querySelectorAll('[data-srcfile]').forEach(e => {  // (the path as typed now)
    const inp = e.closest('[data-srow]').querySelector('[data-r=file]');
    e.innerHTML = srcCheckHtml(inp ? inp.value : e.dataset.srcfile);
  });
  for (const [id, fn] of [['#sf-preview', previewHtml], ['#sf-ph', () => placeholdersHtml(readStudyForm())], ['#sf-points', pointsHtml], ['#sf-summary', summaryHtml], ['#sf-profwarn', profWarnHtml], ['#sf-outcopies', () => outCopiesHtml(readStudyForm())]]) { const e = $(id); if (e) paint(e, fn(), {force: true}); }
  updateBuildParts();  // (what the changes to the build give, the line over them)
  paintUsedIn();  // (where each value is used: the configuration's uses came)
  markFields();
}
export function schedulePreview(ms = 700) {
  clearTimeout(runPrevTimer);
  runPrevTimer = setTimeout(() => unpressed(loadPreview), ms);
}
// none to come (one asked: its answer waited for): the study is being deleted (app.runDeleting; a preview of it then: 404)
export async function stopPreview() {
  clearTimeout(runPrevTimer);
  if (runPrevAsk) await runPrevAsk.catch(() => {});
  clearTimeout(runPrevTimer);
}
export async function loadPreview() {
  if (!$('#study-form') || !app.runForm || (!app.runNew && app.runDeleting === app.runSel)) return;
  const f = readStudyForm();
  if (!formRuns(f)) { app.runPrev = null; runPrevBusy = false; updatePreviewParts(); return; }  // (no run yet: Summary says what is missing)
  const body = {name: app.runNew ? null : app.runSel, location: app.runLoc, form: f, pick: app.runPrevPick};
  runPrevBusy = true;
  const sent = JSON.stringify(body);
  try { app.runPrev = await (runPrevAsk = api('/api/studies/preview', body).finally(() => { runPrevAsk = null; })); }
  catch (e) { app.runPrev = {error: e.message, runs: []}; }
  runPrevBusy = false;
  if ((app.runNew ? null : app.runSel) === body.name && $('#study-form')) { setKnown(readStudyForm(), app.runPrev); phRepaint($('#study-form')); }  // (what is known now: the editors marked again; not of another study)
  if (JSON.stringify({name: app.runNew ? null : app.runSel, location: app.runLoc, form: readStudyForm(), pick: app.runPrevPick}) !== sent) return schedulePreview(300);
  followUnit(f);
  updatePreviewParts();
}
export async function testScript(btn) {
  runTestBusy = true; app.runTest = null; updatePreviewParts();
  try { app.runTest = await api('/api/studies/test', {name: app.runNew ? null : app.runSel, location: app.runLoc, form: readStudyForm(), pick: app.runPrevPick || (app.runPrev && app.runPrev.pick)}); }
  catch (e) { app.runTest = {ok: false, text: e.message}; }
  runTestBusy = false; updatePreviewParts();
}
