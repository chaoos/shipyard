// The form's Summary: what runs, with what, the values not used, what changed
import {app} from '../app.js';
import {udiffBox} from '../history.js';
import {buildT, cT, msgT, tT} from '../lib/names.js';
import {mdBlock} from '../lib/md.js';
import {paint} from '../lib/paint.js';
import {$, asBtn, esc, fmtH, itemsHtml, shPath, valText} from '../lib/util.js';
import {runMeta} from '../runs/study.js';
import {renderRunInnerKeep} from '../runs/view.js';
import {buildLines} from './build.js';
import {formCheckOf} from './check.js';
import {TAB_NAME} from './editor.js';
import {axisValues, errHtml, formCodes, formRuns, formUnits, jobErrs, oneJob, scalingBad, splitVals} from './fields.js';
import {jobMachines, jobProfiles, jobsOf, onScriptWide, profOf} from './jobs.js';
import {countHtml, jobScripts, programSpots} from './marks.js';
import {buildNames, calcUses, patchUses, phUses} from './phnames.js';
import {akas, buildSpots, oneRunNames, partners, phSpots, ptAdded, studyValues, usedIn, valuePlaces} from './places.js';
import {runPrevBusy, schedulePreview} from './preview.js';
import {axisText, changeHtml, formChanges, normForm, profText, readStudyForm, scalingText} from './read.js';
import {errSpot} from './spots.js';
// a study of data points: its step scripts (each its time, code, versions for other machines) and what its jobs ask for
function stepRows(n, row, res) {
  const opts = xs => xs.length ? xs.map(x => `<code>${esc(x)}</code>`).join(' ') : '<span class="meta">none</span>';
  return row('step scripts', 'steps', n.steps.length ? n.steps.map(s => `<div><code>${esc(s.name || '(no name)')}</code> <span class="meta">at most</span> ${esc(s.time || '?')}${s.code ? ` <span class="meta">of</span> ${esc(cT(s.code))}` : ''}${s.tasks ? ` · tasks <code>${esc(s.tasks)}</code>` : ''}${s.when ? ` · only if <code>${esc(s.when)}</code>` : ''}${s.machines.length ? ` · ${s.machines.map(v => `for ${v.machines.map(m => `<code>${esc(tT(m))}</code>`).join(', ') || '<span class="meta">no machine</span>'}: its own`).join('; ')}` : ''}</div>`).join('') + (n.setup ? '<div class="meta">a setup before each</div>' : '') : '<span class="meta">none</span>')
    + row('jobs', 'job', `${opts(n.sbatch ? n.sbatch.split('\n') : [])}${n.job_time ? ` · at most ${esc(n.job_time)} each` : ''}${n.core_dumps === 'all' ? ' · core dumps: all' : ''}${n.tasks ? ` · tasks <code>${esc(n.tasks)}</code>` : ''}${n.machine_rows.length ? `<br>${n.machine_rows.map(m => `for ${m.machines.map(x => `<code>${esc(tT(x))}</code>`).join(', ') || '<span class="meta">no machine</span>'}: ${[m.job_time && 'longest job ' + esc(m.job_time), m.core_dumps && 'core dumps: ' + m.core_dumps, m.tasks && `tasks <code>${esc(m.tasks)}</code>`, m.sbatch && opts(m.sbatch.split('\n')), m.setup && 'its own setup'].filter(Boolean).join(' · ') || '<span class="meta">nothing of its own</span>'}`).join('<br>')}` : ''}<div>${res}</div>`);
}
// the summary tab: the study as it is in the form (what runs, how many, with what), its problems, and what changed
const ofJob = (f, k) => jobsOf(f).length ? ` of job script ${k + 1}` : '';  // (of several)
// where each input file is named (the job scripts, another input file, profiling): [{name, places}]
function inputFilePlaces(f) {
  return (f.files || []).filter(x => (x.name || '').trim()).map(x => {
    const n = x.name.trim(), q = n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const re = new RegExp(`(^|[\\s'"=:,(<>|])(\\./)?${q}($|[\\s'"),;:<>|])`), places = [];
    const lines = (tab, label, text) => String(text || '').split('\n').forEach((l, i) => { if (re.test(l)) places.push({tab, label: `${label}, line ${i + 1}`, line: l.trim()}); });
    for (const j of jobScripts(f)) lines('script', j.label.replace(/^the /, ''), j.text);
    for (const y of f.files || []) if (y !== x) lines('files', `input file ${y.name}`, y.text);
    jobProfiles(f).forEach((pr, k) => { lines('script', 'profiling command' + ofJob(f, k), pr.command); lines('script', 'profiling setup' + ofJob(f, k), pr.setup); });
    return {name: n, places};
  });
}
// where the run settings of the configuration use the values, as the last preview says ({name: [{label, line, kind, id,
// step}]}); null: not said yet
const configUses = () => (app.runPrev && app.runPrev.config_uses) || null;
// where each value and each computed value is used (form/places.js valuePlaces, of the form as the page has it)
const formPlaces = f => valuePlaces(f, {scripts: jobScripts(f), codes: formCodes(f), config: configUses()});
const asking = f => app.runPrev ? runPrevBusy && !configUses() : !!formRuns(f);  // (whether the configuration uses them: on its way, so none said unused yet)
function valuePlacesHtml(f, vs, byJob = []) {
  const partner = partners(f);
  const other = v => partner[v.name] && (vs.find(w => w.name === partner[v.name]) || {}).used ? partner[v.name] : '';
  const go = cs => cs.map(c => `<a${asBtn()} data-vrow="${esc(c)}" title="Go to its row"><code>{${esc(c)}}</code></a>`).join(', ');
  const viaHtml = v => (on => (on.length ? `<div>used via ${go(on)}</div>` : '') + (on.length < v.via.length ? (off => `<div class="${v.used || other(v) ? 'meta' : asking(f) ? 'meta pulse' : 'warnt'}">via ${go(off)}${asking(f) ? '' : `, which ${off.length > 1 ? 'are' : 'is'} not used`}</div>`)(v.via.filter(c => !on.includes(c))) : ''))(v.via.filter(c => (vs.find(w => w.name === c) || {}).used));
  const notIn = v => byJob.filter(x => (x.names || [x.name]).includes(v.name)).map(x => (sp => `<div class="warnt">not used in ${sp ? `<a${asBtn()} class="errgo" data-errgo="${esc(JSON.stringify(sp))}" title="Go there">${esc(msgT(sp.label))}</a>` : 'one of the job scripts'}: its runs there differ only in their names</div>`)(errSpot(x.text))).join('');
  if (!vs.length) return '<p class="meta">No values yet (What varies).</p>';
  const lit = app.sfLit && Date.now() < app.sfLit.until ? app.sfLit.name : null;  // (one just gone to: drawn anew, still lit)
  return `<table class="kv vplaces">${vs.map(v => `<tr data-vname="${esc(v.name)}"${v.name === lit ? ' class="flash"' : ''}><th><code>{${esc(v.name)}}</code><div class="meta">${v.what === 'scaling' ? 'the scaling' : v.what === 'yours' ? 'your value' : v.what === 'computed' ? 'a computed value' : esc(v.what)}</div></th><td>${(v.used ? '' : other(v) ? `<div class="meta">not itself: {${esc(other(v))}} is used (the same, another way)</div>` : v.via.length ? '' : asking(f) ? '<div class="meta pulse">looking…</div>' : '<div class="warnt">not used anywhere</div>') + notIn(v) + viaHtml(v) + v.places.map(x => `<div${x.warn ? ' class="warnt"' : ''}>${x.tab ? `<a${asBtn()} data-sftab="${x.tab}"${spotAttr(x)} title="Go to it">${esc(x.label)}</a>` : x.href ? `<a href="${esc(x.href)}" title="Go to it, in the configuration">${esc(x.label)}</a>` : esc(x.label)}${x.line ? `: <code>${esc(x.line.length > 140 ? x.line.slice(0, 140) + '…' : x.line)}</code>` : ''}</div>`).join('')}</td></tr>`).join('')}</table>`;
}
// (an error Save refuses whose spot is the very field it names, e.g. an output file's condition: linked to it, not to its tab)
const atField = e => (sp => !!(sp && sp.row && Array.isArray(e.path) && sp.row === e.path[0] && sp.field === e.path[e.path.length - 1]))(errSpot(e.msg));
const spotAttr = x => x.spot ? ` data-errgo="${esc(JSON.stringify(x.spot))}"` : '';  // (the field, the line: else the tab)
// Under each value's row in What varies: where it is used, as links (at most 3: the rest in the Summary), through which
// computed values, the job scripts it is not in; a build per value (in one run: that it cannot be). A function of the
// names of a row (the scaling's: two, each said if it is used) to its HTML; the form's places worked out once
export function usedInOf(f) {
  let c = null;
  const ctx = () => c || (c = (vs => ({vs, ask: asking(f), byJob: asking(f) ? [] : unusedByJob(f, vs), build: buildNames(f), one: oneRunNames(f), partner: partners(f)}))(formPlaces(f)));
  const link = (sp, label, cls = '') => `<a${asBtn()} class="errgo${cls}" data-errgo="${esc(JSON.stringify(sp))}" title="Go there">${esc(label)}</a>`;
  const place = x => (l => x.spot ? link(x.spot, l) : x.tab ? `<a${asBtn()} data-sftab="${x.tab}" title="Go to it">${esc(l)}</a>` : x.href ? `<a href="${esc(x.href)}" title="Go to it, in the configuration">${esc(l)}</a>` : esc(l))(x.label.replace(/, line /, ' line ').replace(/ \(compile time\)$/, ''));
  const via = (v, cs) => cs.map(c => link({row: 'computed', name: c, field: 'expr', ph: v, bare: true, only: true, label: `computed value ${c}`}, `{${c}}`)).join(', ');
  const one = (n, named) => {
    const {vs, ask, byJob, build, partner} = ctx(), v = vs.find(w => w.name === n);
    if (!v) return '';
    const u = usedIn(v, {vs, partner: partner[n], asking: ask, byJob, build, one: ctx().one.includes(n)});
    if (named && (u.state === 'partner' || (u.state !== 'used' && !named.some(m => m !== n && usedOf(m))))) return '';  // (the same thing another way is used: said of it; none is: said once)
    const bits = [...(u.places.length || u.more ? [`<span class="meta">used in</span> ${[...u.places.map(place), ...(u.more ? [`<a${asBtn()} data-vrow="${esc(n)}" data-sftab="summary" title="All of them: the Summary">and ${u.more} more</a>`] : [])].join(' · ')}`] : []),
      ...(u.via.length ? [`<span class="meta">used via</span> ${via(n, u.via)}`] : []),
      ...(u.state === 'used' ? [] : u.state === 'partner' ? [`<span class="meta">not itself: {${esc(u.partner)}} is used</span>`] : u.state === 'looking' ? ['<span class="meta pulse">looking…</span>'] : ['<span class="warnt">not used</span>']),
      ...(u.viaOff.length && u.state !== 'used' ? [`<span class="meta">via</span> ${via(n, u.viaOff)}<span class="meta">, not used</span>`] : []),
      ...u.notIn.map(x => (sp => sp ? link(sp, `not in ${sp.label.replace(/^the /, '')}`, ' warnt') : '<span class="warnt">not in one of the job scripts</span>')(errSpot(x.text)))];
    const pt = u.build.filter(w => w.startsWith('patch of ')), fields = u.build.filter(w => !w.startsWith('patch of '));
    const badge = !u.build.length ? '' : !u.one ? ` <span class="badge bper" title="compiled in (${esc(u.build.join(', '))}): a build of each of its values">a build per value</span>`
      : `${fields.length ? `<div class="warnt">in one run: cannot be compiled in (${esc(fields.join(', '))})</div>` : ''}${pt.length ? `<div class="warnt">in one run: not filled into the ${esc(pt.join(', '))} (its {${esc(n)}} stays as it is there)</div>` : ''}`;
    return `<div>${named ? `<code>{${esc(n)}}</code> ` : ''}${bits.join(' · ')}${badge}</div>`;
  };
  const usedOf = n => !!(ctx().vs.find(w => w.name === n) || {}).used;
  return names => (ns => ns.length > 1 ? ns.map(n => one(n, ns)).join('') || one(ns[0], null) : ns.length ? one(ns[0], null) : '')(names.filter(Boolean));
}
// the rows' places drawn anew (What varies shown; a field typed, the preview in): each row's name as typed
export function paintUsedIn(f = readStudyForm()) {
  const es = document.querySelectorAll('#study-form [data-used]');
  if (!f || !es.length || app.runFormTab !== 'varies') return;
  const html = usedInOf(f);
  es.forEach(e => { const r = e.closest('[data-srow]'), n = r && r.querySelector('[data-r="name"]'); paint(e, html(n ? [n.value.trim()] : e.dataset.used.split(' ')), {force: true}); });
}
// the values (and computed values) that nothing uses: runs that differ only in name (vs: valuePlaces); and those the
// server says (Study.unused_values: the configuration's run settings of each machine too)
function unusedValues(f, vs) {
  const over = ((f.scaling || {}).over || 'nodes').trim() || 'nodes';
  const sc = (f.scaling || {}).kind ? {  // (what it is, its partner: the same thing another way)
    [over]: [`how many ${over} (the scaling)`, over + '_grid'], [over + '_grid']: [`how the ${over} are split per direction (the scaling)`, over],
    global_size: ['the whole problem (the scaling)', 'local_size'], local_size: [`the problem per one of the ${over} (the scaling)`, 'global_size']} : {};
  const used = n => vs.some(v => v.name === n && v.used), what = n => (sc[n] || ['a value of yours'])[0];
  // (a scaling value whose partner is used: the same thing another way, it changes with it; not unused)
  const out = vs.filter(v => !v.used && !(sc[v.name] && used(sc[v.name][1]))).map(v => ({names: [v.name], what: v.computed ? 'a computed value' : what(v.name), computed: v.computed, via: v.via}));
  const more = ((app.runPrev || {}).unused || []).filter(x => x.job === null && !out.some(y => x.names.some(n => y.names.includes(n))));
  return [...more.map(x => ({names: x.names, what: what(x.name), computed: false, via: []})), ...out];
}
// the values used, but not in each of several job scripts: their runs there differ only in name: [{name, text}] (the
// server's: Study.unused_values; else the page's own over jobScripts(f), the same rule but the configuration's)
function unusedByJob(f, vs) {
  const said = (app.runPrev || {}).unused;
  if (said) return said.filter(x => x.job !== null);
  const sc = (f.scaling || {}).kind ? (o => ({[o]: o + '_grid', [o + '_grid']: o, global_size: 'local_size', local_size: 'global_size'}))(((f.scaling || {}).over || 'nodes').trim() || 'nodes') : {};
  const inJob = (n, k) => vs.some(v => (v.name === n || v.name === sc[n]) && v.jobs[k]), sv = f.scaling || {}, over = (sv.over || 'nodes').trim() || 'nodes';
  const vals = n => sc[n] ? splitVals([over, over + '_grid'].includes(n) ? sv.counts : sv.size) : axisValues((f.axes || []).find(a => a.name.trim() === n) || {});
  return jobsOf(f).length ? vs.filter(v => !v.computed && v.used && new Set(vals(v.name).map(x => String(x).trim())).size > 1).flatMap(v => v.jobs.map((_, k) => k).filter(k => jobMachines(f, k).length && !inJob(v.name, k)).map(k => ({name: v.name, job: k,
    text: `{${v.name}} is not used in job script ${k + 1}: its runs there differ only in their names (nothing else they get uses it either)`}))) : [];
}
// values like 1x2x3x4 of which only some parts are used ({NAME[1]}) and never the whole: [{name, parts, used}] (vs:
// valuePlaces; a computed value's parts count where it is used)
function partlyUsedValues(f, vs) {
  const usedC = (f.computed || []).filter(c => vs.some(v => v.computed && v.used && v.name === c.name.trim()));
  const uses = [...phSpots(f, jobScripts(f)).flatMap(x => x.uses), ...usedC.flatMap(c => calcUses(c.expr)),
    ...(f.patches || []).flatMap(p => ptAdded(p.diff)).flatMap(patchUses), ...Object.values(configUses() || {}).flat().flatMap(x => phUses(x.line)), ...buildSpots(f, formCodes(f)).flatMap(x => x.uses)];
  const nparts = n => {  // (the most parts its values have: as typed, else the preview's runs)
    const ax = (f.axes || []).find(a => a.name.trim() === n);
    const vals = ax ? axisValues(ax) : ((app.runPrev && app.runPrev.runs) || []).map(r => r.values && r.values[n]).filter(v => v !== undefined && v !== null).map(valText);
    return Math.max(0, ...vals.map(v => String(v).trim().split('x').length));
  };
  const out = [];
  for (const {name: n} of studyValues(f)) {
    const its = uses.filter(u => akas(f, n).includes(u.name));
    if (its.some(u => u.part === null)) continue;
    const used = [...new Set(its.map(u => u.part))].sort((a, b) => a - b);
    const parts = nparts(n);
    if (used.length && parts > 1 && used.length < parts) out.push({name: n, parts, used});
  }
  return out;
}
export function summaryHtml(f = readStudyForm()) {
  if (!f) return '';
  const n = normForm(f), p = app.runPrev, codes = runMeta.codes || {}, c = codes[n.code] || {};
  const row = (label, tab, v) => `<tr><th><a${asBtn()} data-sftab="${tab}" title="Go to it">${label}</a></th><td>${v}</td></tr>`;
  const none = '<span class="meta">none</span>', list = xs => xs.length ? xs.map(x => `<code>${esc(x)}</code>`).join(' ') : none;
  const missing = [];
  if (!n.name && !n.title.trim()) missing.push(['where', 'a name']);  // (a new study: its title, the name shown; its id is given when it is created)
  if (!n.code) missing.push(['where', 'a code']);
  if (!n.targets.length) missing.push(['where', 'a machine to run on']);
  if (n.scaling.kind && !splitVals(n.scaling.counts).length) missing.push(['varies', `how many ${n.scaling.over} (the scaling)`]);
  if (n.scaling.kind && !splitVals(n.scaling.size).length) missing.push(['varies', 'the problem size (the scaling)']);
  for (const k of ['counts', 'size']) if (n.scaling.kind && scalingBad(n.scaling[k], k).length) missing.push(['varies', `${k === 'counts' ? 'how many ' + n.scaling.over : 'the problem size'} (the scaling) that reads, not ${scalingBad(n.scaling[k], k).join(', ')}`]);
  if (!f.points && !n.script.trim()) missing.push(['script', 'a job script']);
  if (f.points && !n.steps.length) missing.push(['steps', 'a step script']);
  n.steps.forEach((s, i) => { for (const [k, w] of [['name', 'its name'], ['time', 'its time'], ['script', 'its script']]) if (!s[k]) missing.push(['steps', `step ${s.name || i + 1}: ${w}`, {css: `[data-step="${i}"] [data-st="${k}"]`, tab: 'steps', label: `step ${s.name || i + 1}`}]); });
  const scriptText = f.points ? n.steps.map(s => s.script).join('\n') : n.script, scriptTab = f.points ? 'steps' : 'script';
  for (const x of ((p && p.source_files) || []).filter(x => !x.ok)) missing.push(['build', `${x.file} in the code's repository (at ${x.sha.slice(0, 10)})`]);
  if (n.profile.tool && !scriptText.includes('{profile}')) missing.push([scriptTab, `{profile} in the ${f.points ? 'step scripts' : 'job script'} (where the profiler goes)`]);
  if (n.profile.tool === 'custom' && !(n.profile.command || '').trim()) missing.push([f.points ? 'job' : 'script', 'the profiler\'s command']);
  jobsOf(n).forEach((j, i) => {
    const w = `job script ${i + 2}`;
    if (!(j.machines || []).length) missing.push(['script', `the machines of ${w}`]);
    if (!(j.script || '').trim()) missing.push(['script', w]);
    if (j.profile.tool && !(j.script || '').includes('{profile}')) missing.push(['script', `{profile} in ${w} (where the profiler goes)`]);
    if (j.profile.tool === 'custom' && !(j.profile.command || '').trim()) missing.push(['script', `the profiler's command of ${w}`]);
  });
  for (const sp of programSpots(f)) missing.push(['script', `the program to run (PROGRAM in ${sp.label}, line ${sp.line})`, sp]);
  for (const [k, P] of Object.entries(app.runProf)) if (P.out && P.out.results && P.out.results.some(r => !r.ok)) missing.push(['script', `${P.out.tool} on ${P.out.results.filter(r => !r.ok).map(r => tT(r.target)).join(', ')}`]);
  const probs = p ? [...(p.error ? [p.error] : []), ...(p.problems || []), ...jobErrs(p)] : [];
  const ck = formCheckOf(), ckErrs = ck ? ck.errors || [] : [];  // (what Save would refuse: form/check.js)
  const status = missing.length ? `<div class="banner err">Still missing: ${missing.map(([t, w, sp]) => sp ? `<a${asBtn()} class="errgo" data-errgo="${esc(JSON.stringify(sp))}" title="Go there">${esc(w)}</a>` : `<a${asBtn()} data-sftab="${t}">${esc(w)}</a>`).join(', ')}</div>`
    : ckErrs.length ? `<div class="banner err">${itemsHtml(ckErrs, e => Array.isArray(e.path) && ['steps', 'machine_rows'].includes(e.path[0]) ? `${esc(msgT(e.msg))} <a${asBtn()} class="errgo" data-errgo="${esc(JSON.stringify({path: e.path, tab: e.tab, label: TAB_NAME[e.tab] || e.tab}))}" title="Go there">→ ${esc(TAB_NAME[e.tab] || e.tab)}</a>`
      : e.tab && !oneJob(errSpot(e.msg)) && !atField(e) ? `${esc(msgT(e.msg))} <a${asBtn()} class="errgo" data-sftab="${e.tab}" title="Go there">→ ${esc(TAB_NAME[e.tab] || e.tab)}</a>` : errHtml(e.msg), 6)}</div>`
    : probs.length ? `<div class="banner err">${itemsHtml(probs, errHtml, 6)}</div>`
    : p && p.script ? `<div class="banner info">✓ It gives ${f.points ? 'data points' : 'runs'}: see <a${asBtn()} data-sftab="preview">Preview and test</a>${f.points ? '' : app.runTest ? ` · Slurm test: ${esc(app.runTest.ok ? 'accepted' : app.runTest.ok === false ? 'refused' : app.runTest.text)}` : ' (and test one with Slurm there)'}.</div>`
    : `<p class="meta${runPrevBusy ? ' pulse' : ''}">${runPrevBusy ? 'working out…' : ''}</p>`;
  const said = new Set(((p && p.unused) || []).map(x => x.text)), ws = ((p && p.warnings) || []).filter(w => !said.has(w));  // (the values not used: below, each)
  const warns = !missing.length && ws.length ? `<div class="banner warn" style="margin-top:6px">${itemsHtml(ws, errHtml)}</div>` : '';
  const res = p && p.res ? `${p.res.nodes} node${p.res.nodes !== 1 ? 's' : ''}, ${p.res.ntasks} task${p.res.ntasks !== 1 ? 's' : ''}${p.res.time ? ', at most ' + esc(p.res.time) : ''}${p.node_hours != null ? ` (${esc(fmtH(p.node_hours, '≤ '))} node-hours)` : ''} <span class="meta">for ${esc(p.pick.slug)} on ${esc(tT(p.pick.target))}</span>` : '<span class="meta">see the preview</span>';
  const sbOf = s => (xs => xs.length ? xs.map(x => `<code>${esc(x)}</code>`).join(' ') : '<span class="meta">no #SBATCH lines</span>')(
    String(s || '').split('\n').filter(l => /^#SBATCH\s/.test(l)).map(l => l.replace(/^#SBATCH\s+/, '')));
  const own = jobScripts(f).filter(j => j.k === undefined);  // (several: one per code and run group)
  const of = c => `<code>${esc(cT(c))}</code>, variant${(xs => `${xs.length !== 1 ? 's' : ''} ${list(xs)}`)(n.variants_of[c] || n.variants)}`;
  const groups = formUnits(f).filter(u => u.group !== undefined).map(u => `<code>${u.builds.map(b => esc(buildT(b))).join(' + ')}</code>`), alone = formUnits(f).some(u => u.group === undefined);
  const each = groups.length ? `<br>in one run: ${groups.join('; ')}${alone ? '; the others a run of each' : ''}` : n.codes.length > 1 ? '<br>a run of each' : '';
  const study = `<table class="kv">
    ${row('name', 'where', n.title.trim() ? esc(n.title.trim()) + (n.name ? ` <span class="meta">(id <code>${esc(n.name)}</code>)</span>` : '') : n.name ? `<code>${esc(n.name)}</code>` : none)}
    ${n.description ? row('description', 'where', mdBlock(n.description)) : ''}
    ${app.runNew ? row('in', 'where', `<code>${esc(((runMeta.locations || []).find(l => l.pattern === app.runLoc) || {}).dir || '')}/</code><i>the next number</i>, given when it is created`) : ''}
    ${row(n.codes.length > 1 ? 'programs' : 'program', 'where', n.code ? `${n.codes.map(of).join('; ')}${each} · ${n.commit === 'follow' ? 'follows the code' : 'commit pinned when first submitted'}` : none)}
    ${row('machines', 'where', list(n.targets.map(tT)))}
    ${n.never.length ? row('never run', 'where', n.never.map(x => `${x.machine ? `<code>${esc(tT(x.machine))}</code>` : 'every machine'}${x.when ? ` <span class="meta">only if</span> <code>${esc(x.when)}</code>` : ''}${x.why ? ` <span class="meta">(${esc(x.why)})</span>` : ''}`).join('<br>')) : ''}
    ${row('scaling', 'varies', esc(scalingText(n.scaling)))}
    ${row('other values', 'varies', n.axes.length ? n.axes.map(a => `<code>${esc(axisText(a))}</code>`).join('<br>') : none)}
    ${row(f.points ? 'data points' : 'runs', 'varies', countHtml(f, ['varies', 'repeats']) + (p && p.runs ? (b => b ? ` · ${b} build${b > 1 ? 's' : ''} for its compile-time values` : '')(new Set(p.runs.filter(r => r.instance && r.instance.includes('+')).map(r => r.target + ' ' + r.instance)).size) : ''))}
    ${row('builds', 'build', (o => !o || o.error || !o.builds ? '<span class="meta">see <a role="button" tabindex="0" data-sftab="build">Build</a></span>' : (bs => `${bs.filter(b => b.state === 'up to date').length} of ${bs.length} built` + [['running', 'building'], ['queued', 'queued'], ['stale', 'stale'], ['failed', 'failed']].map(([s, l]) => (k => k ? `, ${k} ${l}` : '')(bs.filter(b => b.state === s).length)).join('') + (app.runBuilds.sent !== JSON.stringify(f) ? ' <span class="meta">(before your last changes)</span>' : ''))(o.builds))(app.runBuilds.out))}
    ${f.points ? stepRows(n, row, res) : row(jobsOf(n).length ? `job script 1` : 'job script', 'script', `${jobsOf(n).length ? `for ${jobMachines(n, 0).map(m => `<code>${esc(tT(m))}</code>`).join(', ') || '<span class="meta">no machine</span>'}: ` : ''}${own.length > 1 ? own.map(j => `<div>${esc(j.label.replace('the job script ', ''))}: ${sbOf(j.text)}</div>`).join('') : sbOf(f.script)}<div>${res}</div>`)}
    ${n.profile.tool ? row(jobsOf(n).length ? 'profiling 1' : 'profiling', 'script', `<code>${esc(profText(n.profile))}</code>${profOf(0).out && profOf(0).out.results ? ' · ' + profOf(0).out.results.map(r => `${r.ok ? '✓' : '✗'} ${esc(tT(r.target))}`).join(', ') : ' <span class="meta">(not checked on the machines yet)</span>'}`) : ''}
    ${jobsOf(n).map((j, i) => row(`job script ${i + 2}`, 'script', `for ${(j.machines || []).map(m => `<code>${esc(tT(m))}</code>`).join(', ') || '<span class="meta">no machine</span>'}: ${(j.script || '').split('\n').filter(l => /^#SBATCH\s/.test(l)).map(l => `<code>${esc(l.replace(/^#SBATCH\s+/, ''))}</code>`).join(' ') || '<span class="meta">no #SBATCH lines</span>'}${j.tasks ? ` · tasks <code>${esc(j.tasks)}</code>` : ''}${j.profile.tool ? ` · profiled: <code>${esc(profText(j.profile))}</code>` : ''}`)).join('')}
    ${row('input files', 'files', n.files.length ? n.files.map(x => `<code>${esc(shPath(x.name))}</code>${x.fill ? '' : ' <span class="meta">(as it is)</span>'}`).join(' ') : none)}
    ${row('output files', 'outputs', `<code>stdout</code> <code>stderr</code> ${[...n.outputs, ...n.steps.flatMap(s => s.outputs.map(o => ({...o, step: s.name})))].map(o => `<code>${esc(o.name === o.path ? o.path : o.name + ': ' + o.path)}</code>${o.when ? ` <span class="meta">only if</span> <code>${esc(o.when)}</code>` : ''}${o.step ? ` <span class="meta">(step ${esc(o.step)})</span>` : ''}`).join(' ')} <span class="meta">(copied back)</span>`)}
    ${row('changes to the build', 'build', (xs => xs.length ? xs.join('<br>') : '<span class="meta">none: the code as it is</span>')([
      ...((n.patches || []).length ? [`${n.patches.length} file${n.patches.length > 1 ? 's' : ''} of the code edited: ${n.patches.map(p => `<code>${esc(shPath(p.file))}</code>`).join(', ')}`] : []),
      ...Object.entries(n.build).map(([c, b]) => `${n.codes.length > 1 ? `${esc(cT(c))}: ` : ''}${buildLines(b).map(x => `<code>${esc(x)}</code>`).join(' ')}`),
      ...(ns => ns.length ? [`a build per value of ${ns.map(x => `<code>{${esc(x)}}</code>`).join(', ')}`] : [])(Object.keys(buildNames(f)))]))}
    ${row('results', 'outputs', `in <code>${esc(n.results || 'results')}/</code>: <code>results.csv</code>${(kept => kept.length ? ` and <code>files/</code>: ${kept.map(x => `<code>${esc(x)}</code>`).join(', ')}` : '')([...['stdout', 'stderr'].filter(k => n.keep_std[k]), ...n.outputs.filter(o => o.keep).map(o => o.name), ...n.steps.flatMap(s => s.outputs.filter(o => o.keep).map(o => o.name))])}<br><span class="meta">${n.extract.length ? `values taken: ${n.extract.map(e => esc(e.name)).join(', ')}` : 'no values taken yet'} (the study's Post-process tab)</span>`)}
    ${n.launcher || n.array_limit || n.hooks ? row('advanced', 'where', [n.launcher && `launcher ${esc(n.launcher)}`, n.array_limit && `at most ${esc(n.array_limit)} at a time`, n.hooks && 'hooks'].filter(Boolean).join(' · ')) : ''}
  </table>`;
  const ch = formChanges(f);
  const changes = app.runNew ? '<p class="meta">A new study: nothing is saved yet. <b>Create</b> writes it (its study.toml, job script and files); nothing is submitted.</p>'
    : ch.length ? `<table class="kv">${ch.map(changeHtml).join('')}</table>${app.runFormInfo.has_runs ? (f.points ? '<p class="meta">It has attempts already: those stay as they ran (outdated where what they ran changed); the changes apply to what is collected from now on.</p>'
      : '<p class="meta">It has runs already: those stay as they ran; the changes apply to what is submitted from now on.</p>') : ''}`
    : '<p class="meta">None: the form is as it was saved.</p>';
  const vs = formPlaces(f), unused = asking(f) ? [] : unusedValues(f, vs), byJob = asking(f) ? [] : unusedByJob(f, vs);
  const warn = unused.length ? `<div class="banner warn">Not used anywhere: ${unused.map(x => `<a${asBtn()} data-sftab="varies" title="${esc(x.what)}">${x.names.map(m => `{${esc(m)}}`).join(' or ')}</a>${x.via.length ? ` <span class="meta">(only via ${x.via.map(c => `{${esc(c)}}`).join(', ')})</span>` : ''}`).join(', ')}.
${unused.every(x => x.computed) ? '' : `Each value should change something in the ${f.points ? 'data points' : 'runs'}, else they differ only in their names. Write it in the ${f.points ? `<a${asBtn()} data-sftab="steps">step script</a>` : `<a${asBtn()} data-sftab="script">job script</a>`}, an <a${asBtn()} data-sftab="files">input file</a> or a change to the <a${asBtn()} data-sftab="build">build</a>.`}${unused.some(x => x.computed) ? ' A computed value not used is only a column of the results.' : ''}</div>` : '';
  const warn7 = byJob.length ? `<div class="banner warn">${itemsHtml(byJob.map(x => x.text), errHtml)}
Use ${new Set(byJob.map(x => x.name)).size > 1 ? 'each' : 'it'} in that job script too, or where all its runs get it (an <a${asBtn()} data-sftab="files">input file</a>, <a${asBtn()} data-sftab="varies">What varies</a>).</div>` : '';
  const lonely = inputFilePlaces(f).filter(x => !x.places.length);
  const warn4 = lonely.length ? `<div class="banner warn">Input file${lonely.length > 1 ? 's' : ''} never named: ${lonely.map(x => `<a${asBtn()} data-sftab="files"><code>${esc(x.name)}</code></a>`).join(', ')}.
${lonely.length > 1 ? 'They are' : 'It is'} written into each run's directory, but the <a${asBtn()} data-sftab="script">job script</a> does not name ${lonely.length > 1 ? 'them' : 'it'}: give ${lonely.length > 1 ? 'them' : 'it'} to the program (<code>{launcher} {prefix}/bin/app ${esc(lonely[0].name)}</code>). Fine if the program opens ${lonely.length > 1 ? 'them by their fixed names' : 'it by its fixed name'}; else remove ${lonely.length > 1 ? 'them' : 'it'}.</div>` : '';
  const ms = (p && p.machines) || [], wide = (f.targets || []).length > 1 || ms.length > 1 ? onScriptWide(f) : [];
  const warn5 = wide.length ? `<div class="banner warn">The job script sets ${wide.map(o => `<code>${esc(o)}</code>`).join(', ')} for every machine (${ms.map(m => `<code>${esc(tT(m.target))}</code>`).join(', ') || 'all of them'}), over their own settings.
If it differs between them, take it out of the <a${asBtn()} data-sftab="script">job script</a> and set it per machine: Configuration → Runs (the machine's or its environment's), or a machine var (<code>#SBATCH --account={account}</code>).</div>` : '';
  const forced = ms.filter(m => m.launcher !== m.own);
  const warn6 = forced.length ? `<div class="banner warn">The study runs ${forced.map(m => `<code>${esc(tT(m.target))}</code>`).join(', ')} with ${forced[0].launcher === 'slurm' ? 'Slurm' : 'no scheduler'} (<a${asBtn()} data-sftab="where">Where → Advanced → scheduler</a>), but ${forced.length > 1 ? 'they are' : 'it is'} configured for ${forced.map(m => m.own === 'slurm' ? 'Slurm' : 'no scheduler').filter((x, i, a) => a.indexOf(x) === i).join(' / ')}.
${forced.some(m => m.launcher === 'slurm') ? 'Without Slurm there, the runs cannot be submitted. ' : ''}Leave the scheduler “as configured for each machine” to run each machine its own way.</div>` : '';
  const partly = partlyUsedValues(f, vs);
  const warn2 = partly.length ? `<div class="banner warn">Only partly used: ${partly.map(x => `<a${asBtn()} data-sftab="varies"><code>{${esc(x.name)}}</code></a> has ${x.parts} parts, only ${x.used.map(i => `<code>{${esc(x.name)}[${i}]}</code>`).join(', ')} ${x.used.length > 1 ? 'are' : 'is'} used (not ${[...Array(x.parts).keys()].filter(i => !x.used.includes(i)).map(i => `[${i}]`).join(', ')})`).join('; ')}.
Runs whose values differ only in the other parts would be the same. Use the other parts too (parts count from 0), or the whole value.</div>` : '';
  return `${status}${convertedHtml()}${warns}${warn}${warn7}${warn2}${warn4}${warn5}${warn6}<div class="subhead">The study</div>${study}<div class="subhead">Where each value is used</div>${valuePlacesHtml(f, vs, byJob)}${inputFilePlaces(f).length ? `<div class="subhead">Where each input file is named</div><table class="kv vplaces">${inputFilePlaces(f).map(x => `<tr><th><code>${esc(x.name)}</code></th><td>${x.places.length ? x.places.map(y => `<div><a${asBtn()} data-sftab="${y.tab}" title="Go to it">${esc(y.label)}</a>${y.line ? `: <code>${esc(y.line.length > 140 ? y.line.slice(0, 140) + '…' : y.line)}</code>` : ''}</div>`).join('') : '<span class="warnt">never named</span>'}</td></tr>`).join('')}</table>` : ''}<div class="subhead">Changes${ch.length ? ` (${ch.length})` : ''}</div>${changes}<div class="subhead">${app.runNew ? 'Create writes these files' : 'Save changes these files'}</div><div id="sf-ckfiles">${ckFilesHtml()}</div>`;
}
// What Save (Create) writes, as the draft check says (form/check.js): each file, its diff folded
export function ckFilesHtml() {
  const ck = formCheckOf();
  const d = app.formCheckRes;
  if (!ck) return d && d.fail && app.formCheckSent && 'form' in app.formCheckSent ? `<p class="meta">not checked: ${esc(d.fail)}</p>` : '<p class="meta pulse">checking…</p>';
  const act = x => x.same ? 'written anew: the same values, without its comments' : {create: 'new', write: 'changed', remove: 'removed'}[x.action] || x.action;
  return !ck.files.length ? '<p class="meta">None: the files are as they are.</p>'
    : ck.files.map(x => `<details class="ckfile"><summary><code>${esc(shPath(x.file))}</code> <span class="meta">${esc(act(x))}</span></summary>${udiffBox(x.diff, false)}</details>`).join('');
}
// What a study of before has converted (its [[use]], build_target, {args}: where each went), written when it is saved
// (the server's study_to_form; of the form as opened, gone once saved)
const converted = () => !app.runNew && ((app.runFormOrig || {}).converted || []).length ? app.runFormOrig.converted : [];
function convertedHtml() {
  const cs = converted();
  if (!cs.length) return '';
  const left = cs.filter(x => x.left), out = cs.some(x => x.outdates);
  return `<div class="banner ${left.length ? 'err' : 'warn'}" data-converted>Converted from an older form (written when you save): ${cs.map(x => `<code>${esc(x.what)}</code>: <a${asBtn()} data-sftab="${esc(x.tab)}" title="Go to it">${esc(x.to)}</a>`).join(' · ')}.${
    out ? ' Its runs become outdated where a value went in as an environment variable (<i>Accept as current</i> takes them).' : ''}${left.length ? ' Save refuses where {args} is left: write the flags there.' : ''}</div>`;
}
// a branch or tag added to the values of a value (the branch of the build: [build] ref)
export function addRefValue(name, r) {
  app.runForm = readStudyForm(); app.runFormDirty = true;
  const ax = (app.runForm.axes || []).find(a => a.name.trim() === name);
  if (!ax) app.runForm.axes = [...(app.runForm.axes || []), {name, values: r, zip: ''}];
  else if (!axisValues(ax).map(x => x.trim()).includes(r)) ax.values = ax.values.trim() ? ax.values.replace(/[,\s]*$/, '') + ', ' + r : r;
  renderRunInnerKeep();
  setTimeout(() => { const i = $('#sf-ref-' + name.replace(/\W/g, '_')); if (i) i.focus(); }, 0);
  return schedulePreview(100);
}
