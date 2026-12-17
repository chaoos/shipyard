// The form's Summary: what runs, with what, the values not used, what changed
import {app} from '../app.js';
import {udiffBox} from '../history.js';
import {buildT, cT, msgT, tT} from '../lib/names.js';
import {formatRoute} from '../lib/route.js';
import {mdBlock} from '../lib/md.js';
import {$, asBtn, esc, fmtH, itemsHtml, shPath, valText} from '../lib/util.js';
import {runMeta} from '../runs/study.js';
import {renderRunInnerKeep} from '../runs/view.js';
import {buildLines, normBuild} from './build.js';
import {formCheckOf} from './check.js';
import {TAB_NAME} from './editor.js';
import {axisValues, errHtml, formRuns, formUnits, jobErrs, oneJob, scalingBad, splitVals} from './fields.js';
import {jobMachines, jobProfiles, jobsOf, onScriptWide, profOf} from './jobs.js';
import {countHtml, jobScripts, programSpots} from './marks.js';
import {USE_KIND, useNames, useText} from './model.js';
import {ptAdded, ptMark} from './patch.js';
import {buildNames, calcUses, patchUses, phUses, tasksUses, usedVia, viaUses} from './phnames.js';
import {runPrevBusy, schedulePreview} from './preview.js';
import {axisText, changeHtml, formChanges, normForm, profText, readStudyForm, scalingText} from './read.js';
import {errSpot} from './spots.js';
// the summary tab: the study as it is in the form (what runs, how many, with what), its problems, and what changed
// the values a use selects that it does not use (its text has no {}, {NAME}, {NAME[i]}, nor it in arithmetic; a script written here: no $NAME)
const has = (us, n) => us.some(u => u.name === n);
// a name and those it also goes by: {global_size} of a scaling is {size} too
const akas = (f, n) => (f.scaling || {}).kind && n === 'global_size' ? [n, 'size'] : [n];
const hasOf = (f, us, n) => akas(f, n).some(m => has(us, m));
function useRefs(u) {
  const names = useNames(u).filter(Boolean), t = String(u.text || ''), k = n => n.replace(/\W/g, '');
  if (['env', 'template'].includes(u.as)) return names;  // (the whole value, always)
  if (u.as === 'patch')  // (in the lines the edits chosen add)
    return names.filter(n => ((app.runForm && app.runForm.patches) || []).filter(p => (u.patches || []).includes(p.file)).some(p => ptAdded(p.diff).some(l => has(patchUses(l), n))));
  if (u.as === 'script' && u.src !== 'repo')  // (its environment: $NAME, ${NAME}, os.environ["NAME"], getenv("NAME"); the first also $VALUE)
    return names.filter((n, j) => new RegExp(`(\\$\\{?${k(n)}\\b|["']${k(n)}["'])`).test(t) || (j === 0 && /(\$\{?VALUE\b|["']VALUE["'])/.test(t)));
  if (!t.trim()) return names.slice(0, 1);  // (the default text: the value)
  return names.filter((n, j) => has(phUses(t), n) || (j === 0 && t.includes('{}')));
}
export function useWarnHtml(u) {
  if (u.as === 'patch' && u.value) {
    if (!(u.patches || []).length) return '<div class="usewarn">⚠ Choose the edit(s) it is filled into (tab <a role="button" tabindex="0" data-sftab="build">Build</a>, Patches).</div>';
    if (!useRefs(u).length) return `<div class="usewarn">⚠ <code>${esc(u.value)}</code> is chosen, but the edits chosen do not have <code>{${esc(u.value)}}</code> (or <code>{${esc(u.value)}[0]}</code> …) in a line they add: write it there (tab <a${asBtn()} data-sftab="build">Build</a>, Patches).</div>`;
    return '';
  }
  const miss = useNames(u).filter(Boolean).filter(n => !useRefs(u).includes(n));
  if (!miss.length) return '';
  const where = u.as === 'script' ? (u.src === 'repo' ? 'its arguments' : 'the script') : 'its text';
  const how = u.as === 'script' && u.src !== 'repo' ? miss.map(n => '$' + n).join(', ') : miss.map(n => `{${n}}` + (useNames(u)[0] === n ? ' or {}' : '')).join(', ');
  return `<div class="usewarn">⚠ ${miss.map(n => `<code>${esc(n)}</code>`).join(', ')} ${miss.length > 1 ? 'are' : 'is'} chosen, but ${where} ${where === 'its arguments' ? 'do' : 'does'} not use ${miss.length > 1 ? 'them' : 'it'} (<code>${esc(how)}</code>)${u.as === 'script' && u.src === 'repo' ? `: fine only if the script reads ${miss.map(n => '<code>$' + esc(n) + '</code>').join(', ')} from its environment` : ''}.</div>`;
}
export function usePatchLinesHtml(u) {  // (the lines of the edits chosen that have the value)
  const re = new RegExp(`\\{${String(u.value || '').replace(/\W/g, '')}(\\[\\d+\\])?\\}`);
  const ls = ((app.runForm && app.runForm.patches) || []).filter(p => (u.patches || []).includes(p.file)).flatMap(p => ptAdded(p.diff).filter(l => u.value && re.test(l)).map(l => [p.file, l.trim()]));
  return ls.length ? `<pre class="log" style="max-height:9em;margin:4px 0">${ls.slice(0, 12).map(([fl, l]) => `<span class="meta">${esc(fl)}:</span> ${ptMark(esc(l), [u.value])}`).join('\n')}${ls.length > 12 ? `\n… ${ls.length - 12} more` : ''}</pre>` : '';
}
const ofJob = (f, k) => jobsOf(f).length ? ` of job script ${k + 1}` : '';  // (of several)
// where each input file is named (the job scripts, a use's text, another input file, profiling): [{name, places}]
function inputFilePlaces(f) {
  return (f.files || []).filter(x => (x.name || '').trim()).map(x => {
    const n = x.name.trim(), q = n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const re = new RegExp(`(^|[\\s'"=:,(<>|])(\\./)?${q}($|[\\s'"),;:<>|])`), places = [];
    const lines = (tab, label, text) => String(text || '').split('\n').forEach((l, i) => { if (re.test(l)) places.push({tab, label: `${label}, line ${i + 1}`, line: l.trim()}); });
    for (const j of jobScripts(f)) lines('script', j.label.replace(/^the /, ''), j.text);
    for (const u of f.uses || []) if (u.as !== 'file' && re.test(String(u.text || ''))) places.push({tab: 'varies', label: (USE_KIND[u.as] || USE_KIND.flag)[2], line: useText(u)});
    for (const y of f.files || []) if (y !== x) lines('files', `input file ${y.name}`, y.text);
    jobProfiles(f).forEach((pr, k) => { lines('script', 'profiling command' + ofJob(f, k), pr.command); lines('script', 'profiling setup' + ofJob(f, k), pr.setup); });
    return {name: n, places};
  });
}
// the study's own values (the scaling's, those of What varies): [{name, what}]
export function studyValues(f) {
  const sc = f.scaling || {}, over = (sc.over || 'nodes').trim() || 'nodes';
  return [...(sc.kind ? [over, over + '_grid', 'global_size', 'local_size'].map(n => [n, 'scaling']) : []),
    ...(f.axes || []).map(a => [a.name.trim(), (a.about || '').trim() || 'yours']).filter(([n]) => n)].map(([name, what]) => ({name, what}));
}
// the form's texts the server fills in, with the values each line uses (form/phnames.js): [{tab, label, line, uses,
// job (of one job script: its index; else none)}]; not the computed values' (a value there is used through it: valuePlaces' via)
function phSpots(f) {
  const out = [], add = (tab, label, line, uses, job) => { if (uses.length) out.push({tab, label, line: line.trim(), uses, job}); };
  const lines = (tab, label, text, job) => String(text || '').split('\n').forEach((l, i) => add(tab, `${label}, line ${i + 1}`, l, phUses(l), job));
  for (const j of jobScripts(f)) lines('script', j.label.replace(/^the /, ''), j.text, j.k || 0);
  [f, ...jobsOf(f)].forEach((j, k) => add('script', 'tasks per run' + ofJob(f, k), String(j.tasks || ''), tasksUses(j.tasks), k));
  for (const x of f.files || []) if (x.fill !== false) lines('files', `input file ${x.name || '(no name)'}`, x.text);
  for (const o of f.outputs || []) add('outputs', `output file ${o.name || o.path}`, o.path || '', phUses(o.path));
  jobProfiles(f).forEach((pr, k) => { lines('script', 'profiling command' + ofJob(f, k), pr.command, k); lines('script', 'profiling setup' + ofJob(f, k), pr.setup, k); });
  return out;
}
// the changes to the build with the values each uses (tab Build): [{label, line, uses}] (a script: the values it is given too)
function buildSpots(f) {
  const out = [], multi = Object.keys(normBuild(f)).length > 1 || (f.codes || []).length > 1;
  for (const [c, b] of Object.entries(normBuild(f))) {
    const who = multi ? ` (${c})` : '', add = (label, line, uses) => { if (uses.length) out.push({label: 'Build: ' + label + who, line, uses}); };
    add('the branch', b.ref, phUses(b.ref));
    for (const m of b.markers) add(`marker ${m.marker} in ${m.file}`, m.text, phUses(m.text));
    for (const s of b.scripts) add(`script ${s.file || 'on the source'}`, s.src === 'repo' ? s.args : `given ${s.values.join(', ')}`, [...s.values.map(name => ({name, part: null})), ...phUses(s.args)]);
    for (const a of b.cmake_args) add('CMake arguments', a, phUses(a));
    for (const a of b.make_args) add('make arguments', a, phUses(a));
  }
  return out;
}
// where a computed value, a column of the results, is used once the runs are there (no tab of the form)
const afterRuns = (f, n) => [...(f.extract || []).filter(e => has(phUses(e.where), n)).map(e => `value taken ${e.name} (Post-process)`),
  ...(f.derive || []).filter(d => has([...calcUses(d.expr), ...phUses(d.expr)], n)).map(d => `derived column ${d.name} (Post-process)`),
  ...(f.plots || []).filter(p => Object.values(p).flat().some(x => x === n || (typeof x === 'string' && has(phUses(x), n))) || n in (p.fixed || {})).map(p => `plot ${p.name || p.title || ''}`.trim())]
  .map(label => ({tab: '', label, line: ''}));
// where the run settings of the configuration use the values, as the last preview says ({name: [{label, line, kind, id,
// step}]}); null: not said yet
const configUses = () => (app.runPrev && app.runPrev.config_uses) || null;
// where each of them and each computed value is used: [{name, what, computed, places: [{tab (or href), label, line}],
// via (the computed values it is in), used (a place, or a via that is used)}]
function valuePlaces(f) {
  const spots = phSpots(f), k = n => n.replace(/\W/g, ''), in1 = viaUses(f.computed);
  const computed = (f.computed || []).filter(c => c.name.trim()).map(c => ({name: c.name.trim(), what: (c.about || '').trim() || 'computed', computed: true}));
  const vs = [...studyValues(f), ...computed].map(v => {  // (a place with warn: chosen, but not used there)
    const n = v.name, places = [];
    for (const u of f.uses || []) {
      if (akas(f, n).some(m => useRefs(u).includes(m)) || (['flag', 'file'].includes(u.as || 'flag') && hasOf(f, phUses(u.text), n))) places.push({tab: 'varies', label: (USE_KIND[u.as] || USE_KIND.flag)[2], line: useText(u)});
      else if (akas(f, n).some(m => useNames(u).includes(m))) places.push({tab: 'varies', label: `chosen in a ${(USE_KIND[u.as] || USE_KIND.flag)[2]}, but not in its ${u.as === 'script' && u.src === 'repo' ? 'arguments' : 'text'}`, line: useText(u), warn: true});
    }
    if (!v.computed) for (const p of f.patches || []) for (const l of ptAdded(p.diff)) if (hasOf(f, patchUses(l), n) && (!Array.isArray(p.values) || akas(f, n).some(m => p.values.includes(m)))) places.push({tab: 'build', label: `patch of ${p.file} (compile time)`, line: l.trim()});
    for (const x of buildSpots(f)) if (hasOf(f, x.uses, n)) places.push({tab: 'build', label: x.label, line: x.line});
    for (const {uses, ...x} of spots) if (hasOf(f, uses, n)) places.push(x);
    if (akas(f, n).some(m => new RegExp(`["']${k(m)}["']`).test(String(f.hooks || '')))) places.push({tab: 'where', label: 'hooks', line: ''});
    places.push(...akas(f, n).flatMap(m => (configUses() || {})[m] || []).map(x => ({href: formatRoute({view: 'config', kind: x.kind, name: x.id, tab: 'form', step: x.step}), label: x.label, line: x.line})));
    if (v.computed) places.push(...afterRuns(f, n));
    return {...v, places, via: [...new Set(akas(f, n).flatMap(m => Object.hasOwn(in1, m) ? in1[m] : []))].filter(c => c !== n)};
  });
  const via = Object.fromEntries(vs.map(v => [v.name, v.via])), usedIn = k => usedVia(via, new Set(vs.filter(v => v.places.some(x => !x.warn && (k === undefined || x.job === undefined || x.job === k))).map(v => v.name)));
  const used = usedIn(), byJob = [f, ...jobsOf(f)].map((_, k) => usedIn(k));  // (of each job script: its own places and those of all)
  return vs.map(v => ({...v, used: used.has(v.name), jobs: byJob.map(u => u.has(v.name))}));
}
const asking = f => app.runPrev ? runPrevBusy && !configUses() : !!formRuns(f);  // (whether the configuration uses them: on its way, so none said unused yet)
function valuePlacesHtml(f, vs, byJob = []) {
  const sc = f.scaling || {}, over = (sc.over || 'nodes').trim() || 'nodes';
  const partner = {[over]: over + '_grid', [over + '_grid']: over, global_size: 'local_size', local_size: 'global_size'};
  const other = v => sc.kind && partner[v.name] && (vs.find(w => w.name === partner[v.name]) || {}).used ? partner[v.name] : '';
  const go = cs => cs.map(c => `<a${asBtn()} data-vrow="${esc(c)}" title="Go to its row"><code>{${esc(c)}}</code></a>`).join(', ');
  const viaHtml = v => (on => (on.length ? `<div>used via ${go(on)}</div>` : '') + (on.length < v.via.length ? (off => `<div class="${v.used || other(v) ? 'meta' : asking(f) ? 'meta pulse' : 'warnt'}">via ${go(off)}${asking(f) ? '' : `, which ${off.length > 1 ? 'are' : 'is'} not used`}</div>`)(v.via.filter(c => !on.includes(c))) : ''))(v.via.filter(c => (vs.find(w => w.name === c) || {}).used));
  const notIn = v => byJob.filter(x => (x.names || [x.name]).includes(v.name)).map(x => (sp => `<div class="warnt">not used in ${sp ? `<a${asBtn()} class="errgo" data-errgo="${esc(JSON.stringify(sp))}" title="Go there">${esc(msgT(sp.label))}</a>` : 'one of the job scripts'}: its runs there differ only in their names</div>`)(errSpot(x.text))).join('');
  if (!vs.length) return '<p class="meta">No values yet (What varies).</p>';
  return `<table class="kv vplaces">${vs.map(v => `<tr data-vname="${esc(v.name)}"><th><code>{${esc(v.name)}}</code><div class="meta">${v.what === 'scaling' ? 'the scaling' : v.what === 'yours' ? 'your value' : v.what === 'computed' ? 'a computed value' : esc(v.what)}</div></th><td>${(v.used ? '' : other(v) ? `<div class="meta">not itself: {${esc(other(v))}} is used (the same, another way)</div>` : v.via.length ? '' : asking(f) ? '<div class="meta pulse">looking…</div>' : '<div class="warnt">not used anywhere</div>') + notIn(v) + viaHtml(v) + v.places.map(x => `<div${x.warn ? ' class="warnt"' : ''}>${x.tab ? `<a${asBtn()} data-sftab="${x.tab}" title="Go to it">${esc(x.label)}</a>` : x.href ? `<a href="${esc(x.href)}" title="Go to it, in the configuration">${esc(x.label)}</a>` : esc(x.label)}${x.line ? `: <code>${esc(x.line.length > 140 ? x.line.slice(0, 140) + '…' : x.line)}</code>` : ''}</div>`).join('')}</td></tr>`).join('')}</table>`;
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
  const textual = u => ['flag', 'file', 'cmake', 'make'].includes(u.as) || (u.as === 'script' && u.src === 'repo');
  const usedC = (f.computed || []).filter(c => vs.some(v => v.computed && v.used && v.name === c.name.trim()));
  const uses = [...phSpots(f).flatMap(x => x.uses), ...usedC.flatMap(c => calcUses(c.expr)), ...(f.uses || []).filter(textual).flatMap(u => phUses(u.text)),
    ...(f.patches || []).flatMap(p => ptAdded(p.diff)).flatMap(patchUses), ...Object.values(configUses() || {}).flat().flatMap(x => phUses(x.line)), ...buildSpots(f).flatMap(x => x.uses)];
  const nparts = n => {  // (the most parts its values have: as typed, else the preview's runs)
    const ax = (f.axes || []).find(a => a.name.trim() === n);
    const vals = ax ? axisValues(ax) : ((app.runPrev && app.runPrev.runs) || []).map(r => r.values && r.values[n]).filter(v => v !== undefined && v !== null).map(valText);
    return Math.max(0, ...vals.map(v => String(v).trim().split('x').length));
  };
  const wholeUse = n => (f.uses || []).some(u => {
    if (!useNames(u).includes(n)) return false;
    if (!textual(u)) return true;  // (env, template, branch, a script written here: the whole value)
    const t = String(u.text || '').trim();
    return !t || (useNames(u)[0] === n && t.includes('{}'));
  });
  const out = [];
  for (const {name: n} of studyValues(f)) {
    const its = uses.filter(u => akas(f, n).includes(u.name));
    if (its.some(u => u.part === null) || akas(f, n).some(wholeUse)) continue;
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
  if (!n.script.trim()) missing.push(['script', 'a job script']);
  if (n.uses.some(u => u.as === 'flag') && !n.script.includes('{args}')) missing.push(['script', '{args} in the job script (where the flags go)']);
  for (const x of ((p && p.source_files) || []).filter(x => !x.ok)) missing.push([(f.uses || []).some(u => u.as === 'script' && (u.file || '').trim() === x.file) ? 'varies' : 'build', `${x.file} in the code's repository (at ${x.sha.slice(0, 10)})`]);
  if (n.profile.tool && !n.script.includes('{profile}')) missing.push(['script', '{profile} in the job script (where the profiler goes)']);
  if (n.profile.tool === 'custom' && !(n.profile.command || '').trim()) missing.push(['script', 'the profiler\'s command']);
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
    : ckErrs.length ? `<div class="banner err">${itemsHtml(ckErrs, e => e.tab && !oneJob(errSpot(e.msg)) ? `${esc(msgT(e.msg))} <a${asBtn()} class="errgo" data-sftab="${e.tab}" title="Go there">→ ${esc(TAB_NAME[e.tab] || e.tab)}</a>` : errHtml(e.msg), 6)}</div>`
    : probs.length ? `<div class="banner err">${itemsHtml(probs, errHtml, 6)}</div>`
    : p && p.script ? `<div class="banner info">✓ It gives runs: see <a${asBtn()} data-sftab="preview">Preview and test</a>${app.runTest ? ` · Slurm test: ${esc(app.runTest.ok ? 'accepted' : app.runTest.ok === false ? 'refused' : app.runTest.text)}` : ' (and test one with Slurm there)'}.</div>`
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
    ${row('scaling', 'varies', esc(scalingText(n.scaling)))}
    ${row('other values', 'varies', n.axes.length ? n.axes.map(a => `<code>${esc(axisText(a))}</code>`).join('<br>') : none)}
    ${row('used as', 'varies', n.uses.length ? n.uses.map(u => `<code>${esc(useText(u))}</code>${USE_KIND[u.as] && USE_KIND[u.as][1] === 'build' ? ' <span class="pill build">a build per value</span>' : ''}`).join('<br>') : '<span class="meta">only as placeholders</span>')}
    ${row('runs', 'varies', countHtml(f, ['varies', 'repeats']) + (p && p.runs ? (b => b ? ` · ${b} build${b > 1 ? 's' : ''} for its compile-time values` : '')(new Set(p.runs.filter(r => r.instance && r.instance.includes('+')).map(r => r.target + ' ' + r.instance)).size) : ''))}
    ${row('builds', 'build', (o => !o || o.error || !o.builds ? '<span class="meta">see <a role="button" tabindex="0" data-sftab="build">Build</a></span>' : (bs => `${bs.filter(b => b.state === 'up to date').length} of ${bs.length} built` + [['running', 'building'], ['queued', 'queued'], ['stale', 'stale'], ['failed', 'failed']].map(([s, l]) => (k => k ? `, ${k} ${l}` : '')(bs.filter(b => b.state === s).length)).join('') + (app.runBuilds.sent !== JSON.stringify(f) ? ' <span class="meta">(before your last changes)</span>' : ''))(o.builds))(app.runBuilds.out))}
    ${row(jobsOf(n).length ? `job script 1` : 'job script', 'script', `${jobsOf(n).length ? `for ${jobMachines(n, 0).map(m => `<code>${esc(tT(m))}</code>`).join(', ') || '<span class="meta">no machine</span>'}: ` : ''}${own.length > 1 ? own.map(j => `<div>${esc(j.label.replace('the job script ', ''))}: ${sbOf(j.text)}</div>`).join('') : sbOf(f.script)}<div>${res}</div>`)}
    ${n.profile.tool ? row(jobsOf(n).length ? 'profiling 1' : 'profiling', 'script', `<code>${esc(profText(n.profile))}</code>${profOf(0).out && profOf(0).out.results ? ' · ' + profOf(0).out.results.map(r => `${r.ok ? '✓' : '✗'} ${esc(tT(r.target))}`).join(', ') : ' <span class="meta">(not checked on the machines yet)</span>'}`) : ''}
    ${jobsOf(n).map((j, i) => row(`job script ${i + 2}`, 'script', `for ${(j.machines || []).map(m => `<code>${esc(tT(m))}</code>`).join(', ') || '<span class="meta">no machine</span>'}: ${(j.script || '').split('\n').filter(l => /^#SBATCH\s/.test(l)).map(l => `<code>${esc(l.replace(/^#SBATCH\s+/, ''))}</code>`).join(' ') || '<span class="meta">no #SBATCH lines</span>'}${j.tasks ? ` · tasks <code>${esc(j.tasks)}</code>` : ''}${j.profile.tool ? ` · profiled: <code>${esc(profText(j.profile))}</code>` : ''}`)).join('')}
    ${row('input files', 'files', n.files.length ? n.files.map(x => `<code>${esc(shPath(x.name))}</code>${x.fill ? '' : ' <span class="meta">(as it is)</span>'}`).join(' ') : none)}
    ${row('output files', 'outputs', `<code>stdout</code> <code>stderr</code> ${n.outputs.map(o => `<code>${esc(o.name === o.path ? o.path : o.name + ': ' + o.path)}</code>${o.when ? ` <span class="meta">only if</span> <code>${esc(o.when)}</code>` : ''}`).join(' ')} <span class="meta">(copied back)</span>`)}
    ${row('changes to the build', 'build', (xs => xs.length ? xs.join('<br>') : '<span class="meta">none: the code as it is</span>')([
      ...((n.patches || []).length ? [`${n.patches.length} file${n.patches.length > 1 ? 's' : ''} of the code edited: ${n.patches.map(p => `<code>${esc(shPath(p.file))}</code>`).join(', ')}`] : []),
      ...Object.entries(n.build).map(([c, b]) => `${n.codes.length > 1 ? `${esc(cT(c))}: ` : ''}${buildLines(b).map(x => `<code>${esc(x)}</code>`).join(' ')}`),
      ...(ns => ns.length ? [`a build per value of ${ns.map(x => `<code>{${esc(x)}}</code>`).join(', ')}`] : [])(Object.keys(buildNames(f)))]))}
    ${row('results', 'outputs', `in <code>${esc(n.results || 'results')}/</code>: <code>results.csv</code>${(kept => kept.length ? ` and <code>files/</code>: ${kept.map(x => `<code>${esc(x)}</code>`).join(', ')}` : '')([...['stdout', 'stderr'].filter(k => n.keep_std[k]), ...n.outputs.filter(o => o.keep).map(o => o.name)])}<br><span class="meta">${n.extract.length ? `values taken: ${n.extract.map(e => esc(e.name)).join(', ')}` : 'no values taken yet'} (the study's Post-process tab)</span>`)}
    ${n.launcher || n.array_limit || n.hooks ? row('advanced', 'where', [n.launcher && `launcher ${esc(n.launcher)}`, n.array_limit && `at most ${esc(n.array_limit)} at a time`, n.hooks && 'hooks'].filter(Boolean).join(' · ')) : ''}
  </table>`;
  const ch = formChanges(f);
  const changes = app.runNew ? '<p class="meta">A new study: nothing is saved yet. <b>Create</b> writes it (its study.toml, job script and files); nothing is submitted.</p>'
    : ch.length ? `<table class="kv">${ch.map(changeHtml).join('')}</table>${app.runFormInfo.has_runs ? '<p class="meta">It has runs already: those stay as they ran; the changes apply to what is submitted from now on.</p>' : ''}`
    : '<p class="meta">None: the form is as it was saved.</p>';
  const vs = valuePlaces(f), unused = asking(f) ? [] : unusedValues(f, vs), byJob = asking(f) ? [] : unusedByJob(f, vs);
  const warn = unused.length ? `<div class="banner warn">Not used anywhere: ${unused.map(x => `<a${asBtn()} data-sftab="varies" title="${esc(x.what)}">${x.names.map(m => `{${esc(m)}}`).join(' or ')}</a>${x.via.length ? ` <span class="meta">(only via ${x.via.map(c => `{${esc(c)}}`).join(', ')})</span>` : ''}`).join(', ')}.
${unused.every(x => x.computed) ? '' : `Each value should change something in the runs, else they differ only in their names. Use it in <a${asBtn()} data-sftab="varies">What varies</a> (how it gets into the runs), or write it in the <a${asBtn()} data-sftab="script">job script</a>, an <a${asBtn()} data-sftab="files">input file</a> or a change to the <a${asBtn()} data-sftab="build">build</a>.`}${unused.some(x => x.computed) ? ' A computed value not used is only a column of the results.' : ''}</div>` : '';
  const warn7 = byJob.length ? `<div class="banner warn">${itemsHtml(byJob.map(x => x.text), errHtml)}
Use ${new Set(byJob.map(x => x.name)).size > 1 ? 'each' : 'it'} in that job script too, or where all its runs get it (an <a${asBtn()} data-sftab="files">input file</a>, <a${asBtn()} data-sftab="varies">What varies</a>).</div>` : '';
  const notInUse = (f.uses || []).map(u => [u, useNames(u).filter(Boolean).filter(n => !useRefs(u).includes(n))]).filter(([, m]) => m.length);
  const warn3 = notInUse.length ? `<div class="banner warn">Chosen in a use, but not used by it: ${notInUse.map(([u, m]) => `${m.map(n => `<code>${esc(n)}</code>`).join(', ')} in <a${asBtn()} data-sftab="varies"><code>${esc(useText(u))}</code></a>`).join('; ')}.
Write it in the use's text (<code>{NAME}</code>, <code>{NAME[0]}</code> …, <code>{}</code> for the first), or leave it out of the use.</div>` : '';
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
  return `${status}${warns}${warn3}${warn}${warn7}${warn2}${warn4}${warn5}${warn6}<div class="subhead">The study</div>${study}<div class="subhead">Where each value is used</div>${valuePlacesHtml(f, vs, byJob)}${inputFilePlaces(f).length ? `<div class="subhead">Where each input file is named</div><table class="kv vplaces">${inputFilePlaces(f).map(x => `<tr><th><code>${esc(x.name)}</code></th><td>${x.places.length ? x.places.map(y => `<div><a${asBtn()} data-sftab="${y.tab}" title="Go to it">${esc(y.label)}</a>${y.line ? `: <code>${esc(y.line.length > 140 ? y.line.slice(0, 140) + '…' : y.line)}</code>` : ''}</div>`).join('') : '<span class="warnt">never named</span>'}</td></tr>`).join('')}</table>` : ''}<div class="subhead">Changes${ch.length ? ` (${ch.length})` : ''}</div>${changes}<div class="subhead">${app.runNew ? 'Create writes these files' : 'Save changes these files'}</div><div id="sf-ckfiles">${ckFilesHtml()}</div>`;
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
// a branch or tag added to the values of a value (a use "branch of the code")
export function addRefValue(name, r) {
  app.runForm = readStudyForm(); app.runFormDirty = true;
  const ax = (app.runForm.axes || []).find(a => a.name.trim() === name);
  if (!ax) app.runForm.axes = [...(app.runForm.axes || []), {name, values: r, zip: ''}];
  else if (!axisValues(ax).map(x => x.trim()).includes(r)) ax.values = ax.values.trim() ? ax.values.replace(/[,\s]*$/, '') + ', ' + r : r;
  renderRunInnerKeep();
  setTimeout(() => { const i = $('#sf-ref-' + name.replace(/\W/g, '_')); if (i) i.focus(); }, 0);
  return schedulePreview(100);
}
