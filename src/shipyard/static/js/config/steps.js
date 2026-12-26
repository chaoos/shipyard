// The configuration editor in steps, its Summary, the placeholders panel
import {app} from '../app.js';
import {phChip, step} from '../form/editor.js';
import {insertPlaceholder} from '../form/jobs.js';
import {tabOn, tabsHtml} from '../lib/keys.js';
import {buildMsgT, cT, mT, tT} from '../lib/names.js';
import {paint} from '../lib/paint.js';
import {isPhone, onPhone, phoneFold} from '../lib/phone.js';
import {stepInSight} from '../lib/reveal.js';
import {cellHash, formatRoute} from '../lib/route.js';
import {mdBlock} from '../lib/md.js';
import {$, asBtn, esc, fileHtml, sortedJson} from '../lib/util.js';
import {syncRoute} from '../nav.js';
import {BS, bsMode, bsPairs} from './buildsys.js';
import {cmdTargetsMark, subToggle} from './commands.js';
import {cfgDraft, draftFailing, draftWorse, errStep} from './draft.js';
import {cfgChanged, gatherForm} from './editor.js';
import {inhRender} from './inherit.js';
import {BH_KEYS, CODE_ENV_KEYS, LAYER_FIELDS, onChoices} from './layers.js';
import {cfgData} from './list.js';
import {buildsImpact, nOf, nothingChanged, nothingHtml, saveFilesHtml} from './summary.js';
import {cfgRootIs, cfgTestMark} from './test.js';
import {pathOf} from './tomlpath.js';
import {codeBuilds} from './where.js';
// The form of a machine or a code in steps, as a study's: a tab each, one shown at a time (the others stay in the
// page: Save takes them all), and at the end a Summary: what it will be, what is missing, the TOML it is saved as.
const CFG_STEPS = isNew => ({
  machines: [['machine', 'Machine', 'The machine', 'Where it is: its ssh host (empty: this computer) and the directory there that shipyard keeps everything in.'],
    ['builds', 'Build settings', 'What every build there shares', 'A command prefix every build runs inside (a uenv, or srun … to build on a compute node), parallel compile jobs, builds at once, vars the codes use as <code>{name}</code>, and compiler flags for every code.'],
    ['envs', 'Build environments', 'Build environments', 'Compilers, modules …: every code is built in each (code@machine%gnu), against what it needs built in the same one; the Build settings are common to all. A machine needs at least one: without, nothing is built there. How runs start in each: Run environments.',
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
      () => `<select id="cfg-add-on">${onChoices().map(m => `<option value="${esc(m)}">${esc(tT(m))}</option>`).join('')}</select><button class="small" data-cfg-add="on">+ Add</button>`],
    ['variants', 'Variants', 'Variants', 'Other builds of the same code (e.g. debug), as rows of their own: each changes some settings. Optional.',
      '<button class="small" data-cfg-add="variants">+ Add</button>'],
    ['run', 'Runs', 'Runs', 'How studies start its programs: scheduler, launcher, sbatch options, environment, over those of the machine and environment. Optional.'],
    ['summary', 'Summary', 'Summary', isNew ? 'The code as it will be added, what is still missing, and its TOML.' : 'The code as it will be saved, what is wrong, and its TOML.']]});
// a note for the version a Save makes (Summary, the TOML tab): no field of the form (no data-f), nor a change by itself
export const noteHtml = () => '<input type="text" id="cfg-note" placeholder="note for History (optional)" aria-label="note for History" maxlength="200" title="Why, in a line: kept with the version that Save makes, shown in History">';
export function cfgStepsHtml(kind, isNew, parts) {
  const S = CFG_STEPS(isNew)[kind];
  if (!S.some(x => x[0] === app.cfgStep)) app.cfgStep = S[0][0];
  const nav = (i, label) => `<button data-cstep="${S[i][0]}">${label}</button>`;
  const save = `<button class="primary" data-cfg="save" title="${isNew ? 'Add' : 'Save'} (Ctrl+S)">${isNew ? 'Add' : 'Save'}</button>`;
  return tabsHtml(S.map(([k, short, title], i) => [k, `<span class="num">${i + 1}</span>${short}<span class="chg" hidden title="changed (not saved yet)">•</span>`, title]), app.cfgStep, 'cstep', {cls: 'tabs stabs csteps', label: `The steps of the ${kind.slice(0, -1)}`})
    + S.map(([k, , title, help, extra], i) => `<div data-cpanel="${k}" ${k === app.cfgStep ? '' : 'hidden'}>${step(i + 1, title, help, (kind === 'codes' ? `<div data-cflow="${k}"></div>` : '') + (k === 'summary' ? '<div id="cfg-summary"></div>' : parts[k] || ''), (typeof extra === 'function' ? extra() : extra) || '')}
      <div class="row" style="margin-top:14px">${i ? nav(i - 1, '← ' + S[i - 1][1]) : ''}<span style="margin-left:auto"></span>${i + 1 < S.length ? nav(i + 1, S[i + 1][1] + ' →') : noteHtml() + save}</div></div>`).join('');
}
export function cfgGoStep(k, quiet) {
  const ed = $('#cfg-editor .editor');
  if (!ed || !ed.querySelector(`[data-cpanel="${k}"]`)) return;
  app.cfgStep = k;
  ed.querySelectorAll('[data-cpanel]').forEach(x => { x.hidden = x.dataset.cpanel !== k; });
  tabOn(ed.querySelector('.csteps'), 'cstep', k);
  if (k === 'summary') { cfgSummary(); cfgDraft.now(); }  // (checking… until the draft check's answer of the form as it is)
  syncRoute();
  if (quiet) return;
  if (isPhone()) stepInSight(ed.querySelector('.csteps'), ed.querySelector(`[data-cpanel="${k}"]`));
  else ed.querySelector('.csteps').scrollIntoView({block: 'nearest'});
}
// A step's values as shown, in order (its fields, the names of its blocks, their checks): its tab's mark is on while
// they differ from those it was drawn with (a build system's settings: their JSON's order is as touched, not compared)
function panelSnap(p) {
  return sortedJson([...p.querySelectorAll('[data-f], [data-key], [data-key2], [data-adopt]')].filter(e => !e.closest('#cfg-ph, #cmdpanel')).map(e =>
    e.hasAttribute('data-multi') ? [...e.querySelectorAll('input:checked')].map(x => x.value)
      : e.type === 'checkbox' ? e.checked
      : e.dataset.f in BS && e.value ? (() => { try { return JSON.parse(e.value); } catch { return e.value; } })() : e.value));
}
export function cfgMarksOrig() {  // (as drawn: no step changed)
  app.cfgPanelOrig = new Map([...document.querySelectorAll('#cfg-editor [data-cpanel]')].map(p => [p.dataset.cpanel, panelSnap(p)]));
}
export function cfgMarks() {  // (the • of each step that differs from it as shown (a saved one's), and • not saved beside the title)
  const ed = $('#cfg-editor .editor');
  if (!ed) return;
  for (const c of ed.querySelectorAll('.csteps [data-cstep] .chg')) {
    const k = c.parentNode.dataset.cstep, p = ed.querySelector(`[data-cpanel="${k}"]`);
    c.hidden = !(app.cfgSel && app.cfgSel.name) || !p || panelSnap(p) === app.cfgPanelOrig.get(k);
  }
  const u = $('#cfg-unsaved'); if (u) u.hidden = !cfgChanged();
  cfgTestMark(); cfgRootIs();
}
let marksTimer = 0;
export const cfgMarksLater = () => { clearTimeout(marksTimer); marksTimer = setTimeout(cfgMarks, 150); };
export function cfgStepMarks() {  // (a step with something wrong in it, or that the draft check names: ! on its tab, its title the first message; an environment or variant: open)
  const ed = $('#cfg-editor .editor');
  if (!ed) return;
  if (ed.matches('.is-generated:not(.bh-all)') && ed.querySelector('.fields > .bh.empty .invalid')) { ed.classList.add('bh-all'); bsMode(); }  // (a field written by hand, hidden: shown)
  for (const s of ed.querySelectorAll('.sub.coll.closed')) if (s.querySelector('.invalid, details.bsys.bad')) subToggle(s, true);
  for (const a of ed.querySelectorAll('.csteps [data-cstep]')) {
    const k = a.dataset.cstep, p = ed.querySelector(`[data-cpanel="${k}"]`), bad = !!(p && p.querySelector('.invalid, details.bsys.bad'));
    if (a.dataset.t0 === undefined) a.dataset.t0 = a.title;
    const msg = app.cfgDraftSteps.get(k) || (bad && ((p.querySelector('.verr') || {}).textContent || '').trim());
    a.classList.toggle('haserr', bad || app.cfgDraftSteps.has(k));
    a.title = msg ? `${a.dataset.t0}\n${msg}` : a.dataset.t0;
  }
}
// The Summary: what the form says (step by step), what is missing, and the TOML it is saved as (the draft check's
// answer d, config/draft.js: and whether the configuration would still be valid with it; none: checking…).
const sumVal = (v, lines = 6) => { const t = String(v ?? '').trim(); if (!t) return ''; const ls = t.split('\n');
  return `<code>${esc(ls.slice(0, lines).join('\n'))}</code>${ls.length > lines ? ` <span class="meta">… ${ls.length - lines} more lines</span>` : ''}`; };
export const isSet = v => Array.isArray(v) ? v.length > 0 : typeof v === 'boolean' ? v : !!(v && String(v).trim());
function bsSummary(sys, json) {  // (a build system's settings in a line: options A=1 B; preset x; directory main: …)
  let c; try { c = JSON.parse(json); } catch { return ''; }
  const says = x => bsPairs(sys, x).map(([n, v]) => esc(n) + (v ? ` <code>${esc(v)}</code>` : '')).join('; ');
  return [says(c), ...Object.entries(c.dirs || {}).map(([d, dc]) => `<div>directory <code>${esc(d)}</code>: ${says(dc) || 'as above'}</div>`)].filter(Boolean).join('');
}
export const RUN_NAMES = {run_launcher: 'scheduler', run_srun: 'launcher', run_env: 'run env', run_rank_wrapper: 'rank wrapper', run_sbatch: 'sbatch options', run_requires_run_env: 'requires', run_parallel: 'runs at once', run_vars: 'run vars'};
function layerSummary(l) {  // (what a layer (by, on, variant, environment) sets)
  const names = {...Object.fromEntries(LAYER_FIELDS), ...RUN_NAMES, branch: 'branch', current: 'current state', machines: 'machines', envs: 'environments', jobs: 'jobs'};
  const out = [];
  for (const [k, v] of Object.entries(l)) {
    if (!isSet(v) || k === 'description') continue;
    if (BS[k]) out.push(`<div><b>${BS[k].label}</b>: ${bsSummary(k, v)}</div>`);
    else out.push(`<div>${esc(names[k] || k)} ${typeof v === 'boolean' ? '' : sumVal(Array.isArray(v) ? (k === 'machines' ? v.map(tT) : v).join(', ') : v, 3)}</div>`);  // (machines by title)
  }
  return out.join('') || '<span class="meta">nothing yet</span>';
}
export function cfgSummary(d = null) {
  const box = $('#cfg-summary');
  if (!box || !app.cfgSel) return;
  const {kind, name} = app.cfgSel, isNew = !name;
  let f;
  try { f = gatherForm(); } catch (e) { box.innerHTML = `<div class="banner err">${esc(e.message)}</div>`; return; }
  const row = (label, st, v) => `<tr><th><a${asBtn()} data-cstep="${st}" title="Go to it">${label}</a></th><td>${v || '<span class="meta">—</span>'}</td></tr>`;
  const missing = [], warn = [];
  if (isNew && !isSet(f.title)) missing.push(['a title', kind === 'machines' ? 'machine' : 'code']);
  const id = name || (cfgData.next_id || {})[kind] || 'ID', titleRow = st => row('title', st, isSet(f.title) ? sumVal(f.title) : `<span class="meta">none: its id, ${esc(id)}</span>`);
  let rows = '', nowhere = false;  // (a code built nowhere: not Ready)
  const run = Object.keys(RUN_NAMES).filter(k => isSet(f[k])).map(k => `<div>${RUN_NAMES[k]} ${sumVal(f[k], 3)}</div>`).join('');
  if (kind === 'machines') {
    const envs = Object.entries(f.envs || {});
    if (!envs.length) warn.push(['no environment: nothing is built there', 'envs']);
    rows = titleRow('machine') + (isSet(f.description) ? row('description', 'machine', mdBlock(f.description)) : '')
      + row('host', 'machine', isSet(f.host) ? sumVal(f.host) : 'this computer') + row('root', 'machine', isSet(f.root) ? sumVal(f.root) : '<span class="meta">~/shipyard</span>')
      + row('build settings', 'builds', ['wrapper', 'jobs', 'max_builds', 'vars', 'flags'].filter(k => isSet(f[k])).map(k => `<div>${{max_builds: 'builds at once'}[k] || k} ${sumVal(f[k], 4)}</div>`).join(''))
      + row('build environments', 'envs', envs.map(([n, l]) => `<div><b>${esc(n)}</b>${l.description ? ` <span class="meta">${esc(l.description)}</span>` : ''}${layerSummary(Object.fromEntries(Object.entries(l).filter(([k]) => k !== 'description' && !RUN_NAMES[k]))).replace(/^<span class="meta">nothing yet<\/span>$/, '')}</div>`).join(''))
      + row('runs', 'run', run || '<span class="meta">as by default (Slurm, srun)</span>')
      + row('run environments', 'runenvs', envs.filter(([, l]) => Object.keys(RUN_NAMES).some(k => isSet(l[k]))).map(([n, l]) => `<div><b>${esc(n)}</b>${layerSummary(Object.fromEntries(Object.entries(l).filter(([k]) => RUN_NAMES[k])))}</div>`).join('') || '<span class="meta">as in Runs</span>');
  } else {
    if (!isSet(f.path)) missing.push(['the path of its local clone', 'code']);
    const sys = f.build_system || 'custom', gen = sys !== 'custom';
    const hand = BH_KEYS.filter(k => isSet(f[k]));
    if (!gen && !isSet(f.build)) warn.push(['no build command (custom): a build does nothing', 'build']);
    const nMs = Object.keys(cfgData.machines).length, nBs = codeBuilds(cfgData.machines, f);
    if (!nMs) warn.push(['no machine yet: nothing is built', 'where']);
    else if (!nBs) warn.push(['built nowhere: none of the machines checked has an environment', 'where']);
    nowhere = !nBs;
    rows = titleRow('code') + (isSet(f.description) ? row('description', 'code', mdBlock(f.description)) : '')
      + row('path', 'code', sumVal(f.path))
      + row('commit', 'code', f.current ? 'the current state of the clone (uncommitted changes too)' : isSet(f.branch) ? `the commit of ${sumVal(f.branch)}` : 'what is checked out')
      + row('where', 'where', !nMs ? 'no machine yet' : (isSet(f.machines) ? f.machines.map(t => esc(tT(t))).join(', ') : 'every machine') + (isSet(f.envs) ? ` <span class="meta">in</span> ${f.envs.map(esc).join(', ')}` : '')
        + ` <span class="meta">(${isSet(f.machines) ? '' : nOf(nMs, 'machine') + ', '}${nOf(nBs, 'build')})</span>`)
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
      + row('on a machine', 'on', Object.entries(f.on || {}).map(([m, l]) => `<div><b>${esc(tT(m))}</b>${layerSummary(l)}</div>`).join(''))
      + row('variants', 'variants', Object.entries(f.variants || {}).map(([v, l]) => `<div><b>${esc(v)}</b>${l.description ? ` <span class="meta">${esc(l.description)}</span>` : ''}${layerSummary({...l, description: ''})}</div>`).join(''))
      + row('running studies', 'run', run || '<span class="meta">as for the machine</span>');
  }
  for (const w of d && !d.fail ? d.warnings || [] : []) warn.push([w, 'code']);  // (the draft's: a path that is no clone here)
  const impact = buildsImpact(d, kind, name || (d && d.id));
  if (impact) rows += kind === 'codes' ? row('builds', 'where', impact) : row('builds there', 'envs', impact);
  const head = () => missing.length ? `<div class="banner err">Still missing: ${missing.map(([w, st]) => `<a${asBtn()} data-cstep="${st}">${esc(w)}</a>`).join(', ')}</div>` : '';
  const warns = warn.map(([w, st]) => `<div class="banner warn"><a${asBtn()} data-cstep="${st}">${esc(w)}</a></div>`).join('');
  const fails = draftFailing(d), worse = new Set(d && !d.fail ? draftWorse(d) : []), works = !missing.length && d && !d.error && !d.fail;
  const files = saveFilesHtml(d, isNew);
  const generic = d && (d.fail || (d.error && ((d.errors || []).length || !worse.size)));  // (what the builds' banners do not say)
  paint(box, head() + (generic ? `<div class="banner err">${d.fail ? esc(d.fail) : `With it, the configuration would not be valid: ${esc(buildMsgT(d.error))}`}</div>` : '')
    + failBanners(fails, worse, (d && d.targets || []).length, kind, name || (d && d.id), isNew)
    + (d && !d.fail ? d.notes || [] : []).map(n => `<div class="banner ${n.level === 'err' ? 'err' : n.level}"><a${asBtn()} data-cstep="${esc(n.step)}">${esc(n.msg)}</a></div>`).join('')  // (a machine's: what else Save does)
    + warns + (works && !fails.length ? nothingChanged(d) ? nothingHtml(d, isNew) : nowhere ? '' : `<div class="banner info">✓ Ready: <b>${isNew ? 'Add' : 'Save'}</b> writes it, as below.</div>`
      : works ? `<div class="banner info">✓ ${isNew ? 'Add' : 'Save'} works, but ${fails.length > 1 ? fails.length + ' builds fail' : '1 build fails'} (above).</div>` : '')
    + (files ? files + `<div class="subhead">The ${kind === 'machines' ? 'machine' : 'code'}</div>` : '')
    + `<table class="kv">${rows}</table>`
    + (d && d.toml ? `<div class="subhead">As TOML <span class="help">what ${isNew ? 'Add' : 'Save'} writes${d.file ? ` into ${fileHtml(d.file)}` : ''}${isNew ? '' : ' (without the comments the file has)'}</span></div><pre data-lang="toml">${esc(d.toml)}</pre>`
      : !d ? '<p class="meta pulse">checking…</p>' : ''), {force: true});  // (the check's answer: the focus kept)
}
// The builds that would fail with it, one banner per message: each build (its cell's link, if it is there as saved),
// the message, where it is (the step of its TOML path; another code's or a machine's: that one); red: Save refuses it
// (it fails anew), else 'already so before this change'. A message that starts with its build (CODE@M%E:VARIANT): without
function failBanners(fails, worse, of, kind, me, isNew) {
  const groups = new Map(), msgOf = t => { const b = `${t.code}@${t.machine}:${t.variant} `; return t.error.startsWith(b) ? t.error.slice(b.length) : t.error; };
  for (const t of fails) { const k = (worse.has(t) ? 'err ' : 'warn ') + msgOf(t); groups.has(k) ? groups.get(k).push(t) : groups.set(k, [t]); }
  const S = Object.fromEntries(CFG_STEPS(isNew)[kind].map(x => [x[0], x[1]]));
  const one = t => { const l = esc(`${cT(t.code)}${t.variant !== 'default' ? ':' + t.variant : ''} on ${tT(t.machine)}`);
    return t.new ? l : `<a href="${esc(cellHash(t))}" title="its builds">${l}</a>`; };
  const where = t => {
    const p = (pathOf(t.error) || '').split('.'), go = (k, n) => `<a href="${esc(formatRoute({view: 'config', kind: k, name: n}))}">${k === 'codes' ? 'code ' + esc(cT(n)) : 'machine ' + esc(mT(n))}</a>`;
    const st = kind === 'codes' ? errStep(t.error, me, t) : p[0] === 'machines' && p[1] === me ? (p[2] === 'envs' ? 'envs' : 'builds') : null;
    if (st) return `<a${asBtn()} data-cstep="${st}" title="Go to it">${esc(S[st] || st)}</a>`;
    return p[0] === 'machines' || p[0] === 'codes' ? go(p[0], p[1]) : kind === 'machines' ? go('codes', t.code) : '';
  };
  return [...groups].map(([k, ts]) => { const old = k.startsWith('warn');
    return `<div class="banner ${old ? 'warn' : 'err'}">${ts.length} of ${of} build${of > 1 ? 's' : ''} would fail: ${ts.slice(0, 6).map(one).join(', ')}${ts.length > 6 ? `, … ${ts.length - 6} more` : ''}: ${esc(buildMsgT(msgOf(ts[0])))}${where(ts[0]) ? ' — ' + where(ts[0]) : ''}${old ? '; already so before this change' : ''}</div>`;
  }).join('');
}
export const FLAGS_HINT = 'KIND = flags, one line per kind (c, cxx, fortran, cuda, hip, ld), for every code built here before its own (a layer of a code drops them with reset): generated build systems put them into <code>-DCMAKE_CXX_FLAGS</code>, make\'s and configure\'s <code>CXXFLAGS=…</code>, meson\'s <code>-Dcpp_args</code>; commands written by hand use <code>{cflags}</code> <code>{cxxflags}</code> <code>{fflags}</code> <code>{cudaflags}</code> <code>{hipflags}</code> <code>{ldflags}</code>. Better than exporting CXXFLAGS in env (which a build system ignores once it is given flags)';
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
  return `<a${asBtn()} class="phfrom" data-cstep="${k}" title="defined in the step ${esc(i >= 0 ? S[i][1] : k)}">${i + 1}</a>`;
}
export function cfgPhHtml() {
  const d = app.cmdData, items = cphItems(), tg = (d && d.targets) || [], has = !!(d && d.explain);
  const pick = tg.length ? `Values: of <select id="cph-target" style="max-width:100%">${tg.map(([m, v]) => `<option value="${esc(JSON.stringify([m, v]))}" ${d.machine === m && d.variant === v ? 'selected' : ''}>${esc(tT(m))}${v !== 'default' ? ':' + esc(v) : ''}</option>`).join('')}</select>` : '';
  const state = d && d.error && !(app.cfgSel && app.cfgSel.name) && !tg.length ? 'Values: once it has a path and somewhere to be built.'
    : d && d.error ? `<div class="cellerr">No values: ${esc(d.error)}</div>` : !d ? '<span class="pulse">working out the values…</span>' : !has && !tg.length ? 'Values: once it is built somewhere (Where).' : '';
  const head = `<div class="help"><code>{NAME}</code> is replaced by its value in env, the commands, the wrapper and vars. Click one to write it where the cursor is; the number is the step that defines it (⚙ the machine, · shipyard).
    <ul><li><code>{name|-DX_*=ON}</code>: the pattern once per element of the var (<code>*</code> the element; nothing if it is empty or not set)</li><li><code>\${VAR}</code>: the shell's, left alone</li></ul>${pick}${state}</div>`;
  return phoneFold('cfg-phfold', 'Placeholders', head + CPH_GROUPS.map(([g, title]) => {
    const xs = items.filter(x => cphGroupOf(x) === g);
    const where = x => x.group === 'var' ? cphVarWhere(x) : x.group === 'needs' ? (x.source || '').replace(/ this one is built against \(needs\)$/, '') : '';
    return xs.length ? `<div class="phg"><b>${title}</b>${xs.map(x => `<div class="phc${where(x) ? ' withsrc' : ''}"${asBtn()} data-ph="${esc(x.name)}" title="${esc((x.source || CPH_HELP[x.name] || '') + (x.value !== undefined ? '\n' + (x.value || '(empty)') : ''))}">${cphFrom(x.from)}<code>{${esc(x.name)}}</code><span class="mono">${x.value === undefined ? '–' : x.value === '' ? '<i class="meta">empty</i>' : esc(x.value)}</span>${where(x) ? `<span class="phwhere">${esc(where(x))}</span>` : ''}</div>`).join('')}</div>` : '';
  }).join(''));
}
// where a build var is set: "machine daint, environment gnu", "by gpu=nvidia", "variant debug" (of the explain's source)
function cphVarWhere(x) {
  const m = /^var \S+ of (.*?)(?: \(([^()]*)\))?$/.exec(x.source || '');
  return m ? 'from ' + m[1] : '';
}
export function cfgPhRender() { const e = $('#cfg-ph'); if (e) paint(e, cfgPhHtml(), {force: true}); cfgFlowsRender(); cmdTargetsMark(); inhRender(); }
// what a step defines and what it can use (its vars and needs as typed: a code's title as its id, as saved)
const needId = x => !x || (cfgData && x in cfgData.codes) ? x : (Object.entries((app.titles || {}).codes || {}).find(([, t]) => t.toLowerCase() === x.toLowerCase()) || [x])[0];
const varNamesOf = text => (text || '').split('\n').map(l => (l.match(/^\s*([A-Za-z_][\w-]*)\s*=/) || [])[1]).filter(Boolean);
function cfgFlowHtml(k) {
  const P = s => `#cfg-editor [data-cpanel="${k}"] ${s}`;
  const vars = [...new Set([...document.querySelectorAll(P('[data-f="vars"]'))].flatMap(e => varNamesOf(e.value)))];
  const needs = [...new Set([...document.querySelectorAll(P('[data-f="needs"]'))].flatMap(e => e.value.split(/[,\s]+/).map(x => needId(x.split(':')[0])).filter(Boolean)))];
  const chips = ns => ns.map(n => phChip(n)).join(' '), m = t => `<span class="meta">${t}</span>`;
  const row = (label, html) => `<b>${label}</b><span>${html}</span>`, all = m(`every placeholder ${isPhone() ? 'below' : 'on the right'}`);
  const own = (more = '') => [chips(vars), chips(needs.flatMap(n => [n + '.prefix', n + '.src', n + '.build'])), more].filter(Boolean).join(' ');
  const flows = {
    code: [row('defines', chips(['code', 'src']) + ' ' + m('(shipyard checks the code out there for each build)')), row('can use', m('no placeholders'))],
    where: [row('defines', chips(['machine', 'env']) + ' ' + m('and, from the machines checked: {root} {jobs}, their vars and compiler flags')), row('can use', m('no placeholders: it decides which builds there are'))],
    env: [row('defines', own() || m('a var per line <code>name = value</code> of vars; <code>{other.prefix}</code> <code>{other.src}</code> <code>{other.build}</code> of each code it needs')), row('can use', all + ' ' + m('(a var also the other vars)'))],
    build: [row('defines', chips(['build_type', 'cmake_build_type'])), row('can use', all + ' ' + m('(a command for some targets or tests also <code>{build_target}</code>, <code>{test_target}</code>)'))],
    by: [row('defines', own() ? own() + ' ' + m('(for those machines: over those of the code)') : m('the vars of its blocks, for those machines')), row('can use', all)],
    on: [row('defines', own() ? own() + ' ' + m('(on that machine: over those of the code)') : m('the vars of its blocks, on that machine')), row('can use', all)],
    variants: [row('defines', chips(['variant']) + ' ' + (own() ? own() + ' ' + m('(in that variant)') : m('and the vars of each variant'))), row('can use', all)],
    run: [row('defines', m('no placeholders')), row('can use', m("a study run's: its values and those of its build (<code>{prefix}</code> …); the launcher also <code>{nodes}</code> <code>{ntasks}</code> of the job script's #SBATCH lines and the sbatch options"))]};
  const r = flows[k] || [];
  return r.length ? `<div class="phflow">${r.join('')}</div>` : '';
}
export function cfgFlowsRender() { document.querySelectorAll('#cfg-editor [data-cflow]').forEach(e => { e.innerHTML = cfgFlowHtml(e.dataset.cflow); }); }
export function wireSteps() {
  onPhone(cfgPhRender);
  document.addEventListener('click', ev => {
    const a = ev.target.closest('[data-cstep]');
    if (a && a.closest('#cfg-editor')) { ev.preventDefault(); cfgGoStep(a.dataset.cstep); }
  });
  for (const evn of ['input', 'change', 'click']) document.addEventListener(evn, ev => {  // (a click: a block added or removed, a build system's setting)
    const t = ev.target;
    if (!t.closest || !t.closest('#cfg-editor') || t.closest('#cfg-cleanup, #cfg-settings, #cfg-test, #cfg-ph, #cmdpanel, .inh')) return;
    if (evn !== 'click') cfgStepMarks();
    cfgMarksLater(); cfgDraft.kick();  // (the form or TOML as it is now, checked once the typing pauses)
  });

  document.addEventListener('focusin', ev => {
    const t = ev.target;
    if (t.closest('#cfg-editor') && !t.closest('#cfg-ph, #cmdpanel, #cfg-note') && (t.tagName === 'TEXTAREA' || (t.tagName === 'INPUT' && t.type === 'text'))) cfgLastField = t;
  });
  document.addEventListener('mousedown', ev => { if (ev.target.closest('#cfg-editor [data-ph]') && !ev.target.closest('[data-cstep]')) ev.preventDefault(); });  // (the field keeps its cursor)
  document.addEventListener('click', ev => {
    const p = ev.target.closest('#cfg-editor [data-ph]');
    if (p && !ev.target.closest('[data-cstep]')) insertPlaceholder(p.dataset.ph, cfgLastField);
  });
}
