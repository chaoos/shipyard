// The machine and code editor: rendering, checking, gathering the form, saving and the other actions; leaving it
import {app} from '../app.js';
import {profIsHtml} from '../form/jobs.js';
import {readStudyForm} from '../form/read.js';
import {vhistHtml, vhistLoad} from '../history.js';
import {onTab, tabBack, tabOn, tabsHtml} from '../lib/keys.js';
import {failedHtml, isFailed, loadingHtml} from '../lib/load.js';
import {cT, titleOf} from '../lib/names.js';
import {focusKey, refocus} from '../lib/paint.js';
import {isPhone} from '../lib/phone.js';
import {formatRoute, parseRoute} from '../lib/route.js';
import {belowHead, headWatcher, reveal} from '../lib/reveal.js';
import {toast, toastError, toastGone} from '../lib/toast.js';
import {$, CHANGED, MEANWHILE, api, asBtn, conflictHtml, esc, fileHtml, ico, pulse, sortedJson} from '../lib/util.js';
import {canLeave, dirtyHere, focusPicked, go, plainClick, setTitle, syncRoute, view} from '../nav.js';
import {BS, bsDetect, bsMode, bsOfferNow, preConfCheck} from './buildsys.js';
import {checkCfgFields, dropSrvMarks, markCfgErrors, setMark} from './check.js';
import {cmdOpen, cmdPanelHtml, cmdRefresh, subToggle} from './commands.js';
import {cfgDraft, cfgDraftBody, cfgDraftReset, cfgDraftUrl} from './draft.js';
import {keepOf, keepTyped, typedSince} from './keep.js';
import {BUILD_VARS_HINT, EMPTY_LAYER, TUNNEL_LEAD, TUNNEL_MORE, byBlock, byMatchAll, envBlock, fld, layerFields, onBlock, parallelMarks, runEnvBlock, runFields, sourceFields, subSumAll, syncSource, variantBlock} from './layers.js';
import {cleanRender} from './cleanup.js';
import {settingsRender} from './settings.js';
import {KINDS, cfgAsks, cfgData, envChecks, loadConfig, machineChecks, renamedHide, testAll, testConnect} from './list.js';
import {FLAGS_HINT, cfgFlowsRender, cfgGoStep, cfgMarks, cfgMarksLater, cfgMarksOrig, cfgPhHtml, cfgPhRender, cfgStepMarks, cfgStepsHtml, cfgSummary, isSet, noteHtml} from './steps.js';
import {staleNote} from './summary.js';
import {TEST_TIP, cfgRootIs, cfgTest, cfgTestCancel, cfgTestMark, testLoad} from './test.js';
// The tab whose form or TOML is edited: a machine's Test tab keeps it in the page, hidden (what is typed stays, Save
// saves it, Test tests it); else the tab shown
export const cfgEditing = () => app.cfgTab === 'test' ? app.cfgEditTab : app.cfgTab;
export function renderCfgEditor() {
  setTitle();
  if (app.cfgTab === 'test' && !(app.cfgSel && app.cfgSel.kind === 'machines')) app.cfgTab = 'form';  // (a code has none)
  if (app.cfgTab === 'form' || app.cfgTab === 'toml') app.cfgEditTab = app.cfgTab;
  const ed = $('#cfg-editor');
  if (app.cfgPage === 'settings') { app.cfgShown = null; app.cfgDirty = false; cfgDraftReset(); return settingsRender({poll: true}); }  // (also when the configuration does not read)
  if (isFailed(cfgData)) { ed.innerHTML = failedHtml(cfgData.failed, 'config'); app.cfgShown = null; app.cfgDirty = false; cfgDraftReset(); return; }
  if (app.cfgPage === 'cleanup') { app.cfgShown = null; app.cfgDirty = false; cfgDraftReset(); return cleanRender(); }  // (Clean up: config/cleanup.js)
  if (!cfgData || !app.cfgSel) { ed.innerHTML = cfgData ? noneHtml() : app.cfgSel ? frameHtml(app.cfgSel) : ''; app.cfgShown = null; app.cfgDirty = false; cfgDraftReset(); return; }
  const {kind, name} = app.cfgSel, isNew = !name, e = name ? cfgData[kind][name] : null;
  if (name && !e) { ed.innerHTML = `<div class="editor">No ${kind.slice(0, -1)} ${esc(name)}.</div>`; app.cfgShown = null; cfgDraftReset(); return; }  // (there again: drawn)
  const tab = cfgEditing(), key = `${kind}/${name}/${tab}`;
  if (app.cfgShown === key) { cfgTabShow(); cfgRootIs(); return; }  // (keeps what is being typed; Test and back too)
  cfgDraftReset();
  if (app.cfgRestore && (app.cfgRestore.key !== `${kind}/${name || ''}` || tab !== 'toml')) app.cfgRestore = null;
  const cc = app.cfgCarry;  // (the other tab's changes: on the tab they were carried to only)
  if (cc && (cc.key !== `${kind}/${name || ''}` || tab !== (cc.from === 'form' ? 'toml' : 'form'))) app.cfgCarry = null;
  const carry = app.cfgCarry;
  const kept = isNew && (app.cfgRestore ? (app.cfgRestore.raw.match(new RegExp(`^\\s*\\[${kind}\\.([\\w-]+)`, 'm')) || [])[1]
    : carry && carry.restore_of && carry.restore_of.split('~')[0]);  // (a removed one restored: its own; in the form too, the server's kept_id)
  const id = name || kept || (cfgData.next_id || {})[kind] || 'ID', what = kind.slice(0, -1);  // (a new one's: the next number, given when added)
  app.cfgShown = key; app.cfgBase = e ? e.base : null; app.cfgDirty = false; app.cfgOut = '';
  if (kind === 'codes' && isNew && !Object.keys(cfgData.machines).length) {  // (as the list's Add: no form, nothing to leave)
    ed.innerHTML = `<div class="editor"><div class="ehead"><div class="row"><h3>${ico('code')}New code</h3></div></div>
      <div class="banner info">A code is built on machines, and there is none yet: <a href="#/config/machines/_new">add one</a> first (one without a host is this computer).</div></div>`;
    eheadWatch(ed); app.cfgOrig = ''; app.cfgPrefill = null; app.cfgShown = null; return;  // (drawn again: a machine added meanwhile, the form)
  }
  if (kind === 'machines') setTimeout(testLoad, 0);  // (its Test: going on, its last; the tab's mark)
  const f = carry ? carry.form : e ? e.form : (kind === 'machines' ? {host: '', root: '', description: '', env: '', wrapper: '', jobs: '', max_builds: '', vars: '', envs: {}}
    : {path: '', description: '', branch: '', current: false, machines: [], on: {}, variants: {}, ...EMPTY_LAYER});
  const file = e ? (e.alone ? `<div class="meta">file ${fileHtml(e.file)}</div>`
    : `<div class="meta">defined in ${fileHtml(e.file)} with others: saving moves it into ${fileHtml(`${cfgData.dir}/${kind}/${name}.toml`)} (the rest of that file stays as it is)</div>`)
    : `<div class="meta">goes into ${fileHtml(`${cfgData.dir}/${kind}/${id}.toml`)}</div>`;
  const comments = e && /(^|\n)\s*#|\s#/.test(e.raw);
  let body;
  if (tab === 'history') {
    body = `<p class="help">Each save of the ${kind.slice(0, -1)} is a version (from the form, the TOML, a restore); a change made outside shipyard is kept as one when shipyard next looks; between them what was done (Build, Test, Connect, Clean up, …, of it or of a study on it) and what came of it. <b>Restore</b> loads a version into the TOML tab, not saved: <b>Save</b> there makes it the current one (checked as a whole first).</p>
      <div class="vhist">${vhistHtml(kind, name)}</div>`;
  } else if (tab === 'toml') {
    const raw = app.cfgRestore ? app.cfgRestore.raw : carry ? carry.raw : e ? e.raw : (kind === 'machines' ? `[machines.${id}]\ntitle = ""         # the name shown\nhost = ""          # ssh host; empty: this computer\nroot = "~/shipyard"\n\n[machines.${id}.envs.default]  # (every machine needs an environment)\nenv = \'\'\'\n\'\'\'\n`
      : `[codes.${id}]\ntitle = ""  # the name shown\npath = ""   # the local clone, e.g. ~/projects/quda\nbuild = \'\'\'\n\n\'\'\'\n`);
    body = `${app.cfgRestore ? `<div class="banner info" style="margin:8px 0">${app.cfgRestore.of ? `Version ${app.cfgRestore.n} of the removed ${kind.slice(0, -1)} ${esc(app.cfgRestore.shown)}, not saved: <b>Add</b> makes it again (its history goes on; checked as a whole first). <a${asBtn()} data-hback>Start empty instead</a>`
      : `Version ${app.cfgRestore.n} of the ${kind.slice(0, -1)}, not saved: <b>Save</b> makes it the current one (checked as a whole first). <a${asBtn()} data-hback>Back to how it is now</a>`}</div>` : ''}
      ${carry ? `<div class="banner info" style="margin:8px 0">From the form, not saved${comments ? ': the file\'s comments are not in it' : ''}. <a${asBtn()} data-hback>The TOML as saved</a></div>` : ''}
      <p class="help">The ${what} as TOML: comments stay. The tables must all be <code>[${kind}.ID…]</code> of this one ${what}. The id (the table's key) is chosen once and never changes; its title can.</p>
      <textarea class="raw" id="cfg-raw" data-lang="toml" spellcheck="false">${esc(raw)}</textarea>
      <div id="cfg-check" class="meta" role="status" aria-live="polite">checking…</div>
      <div class="row" style="margin-top:8px">${noteHtml()}</div>`;
  } else if (kind === 'machines') {
    body = cfgStepsHtml(kind, isNew, {machine: `<div class="fields">
      ${titleFld(kind, id, f.title, isNew)}
      ${fld('description', 'description', f.description, {md: true, hint: 'Markdown: **bold**, *italic*, `code`, - lists, | tables |, [links](https://…)'})}
      ${fld('host', 'host', f.host, {mono: true, ph: 'empty: this computer', hint: 'ssh host, as in ~/.ssh/config', combo: ((cfgData || {}).ssh_hosts || []).map(h => [h, '~/.ssh/config'])})}
      ${fld('root', 'root', f.root, {mono: true, ph: '~/shipyard', hint: 'where repositories, sources, builds and installs go there; $VARIABLES are expanded there<div class="meta" id="cfg-rootis"></div>'})}
    </div>`, builds: `<div class="fields">
      ${fld('build vars', 'vars', f.vars, {area: true, ph: 'e.g. gpu_arch = sm_90', hint: BUILD_VARS_HINT + ' An environment adds its own (they win); a code can override them, and choose its settings by them (By property)'})}
      ${fld('wrapper', 'wrapper', f.wrapper, {mono: true, ph: 'e.g. uenv run --view=default prgenv-gnu/24.11:v1 --', hint: 'command prefix every build runs inside (e.g. a uenv, or srun … to build on a compute node)'})}
      ${fld('jobs', 'jobs', f.jobs, {mono: true, ph: '$(nproc)', hint: '{jobs}: parallel compile jobs'})}
      ${fld('builds at once', 'max_builds', f.max_builds, {mono: true, ph: '1', hint: 'builds at the same time on this machine'})}
      ${fld('flags', 'flags', f.flags || '', {area: true, lang: 'text', ph: 'e.g. cxx = -O3 -march=native\nld = -L/opt/lib', hint: FLAGS_HINT + '; an environment adds its own'})}
    </div>`,
      ...(envs => ({
        envs: `<div id="cfg-envs" data-had="${Object.keys(f.envs || {}).length || isNew ? 1 : 0}">${envs.map(([n, l, id]) => envBlock(n, l, false, id)).join('') || '<p class="cellerr">No environment yet: nothing is built on this machine until it has one.</p>'}</div>`,
        run: `<div class="fields">${runFields(f, '')}</div>`,
        runenvs: `<div id="cfg-runenvs">${envs.map(([n, l, id]) => runEnvBlock(n, l, id)).join('')}<p class="meta renvnone"${envs.length ? ' hidden' : ''}>No environment yet: add one in Build environments.</p></div>`}))(
        (Object.keys(f.envs || {}).length ? Object.entries(f.envs) : isNew ? [['default', {}]] : []).map(([n, l]) => [n, l, ++app.envSeq]))});
  } else {
    const lf = layerFields(f, false);
    body = cfgStepsHtml(kind, isNew, {code: `<div class="fields">
      ${titleFld(kind, id, f.title, isNew)}
      ${fld('description', 'description', f.description, {md: true, hint: 'Markdown: **bold**, *italic*, `code`, - lists, | tables |, [links](https://…)'})}
      ${fld('path', 'path', f.path, {mono: true, ph: 'e.g. ~/projects/app', hint: 'the local clone the code comes from'})}
      ${sourceFields(f, false)}</div>`,
      where: Object.keys(cfgData.machines).length ? `<div class="fields">
      ${fld('machines', 'machines', '', {html: machineChecks('machines', f.machines), hint: 'where it is built (a machine: in each of its environments; M%E: in that one only); none checked: everywhere'})}
      ${envChecks(f.envs, false)}<div class="meta wherecount" id="cfg-wherecount"></div></div>`
        : `<p class="cellerr">No machine yet: <a href="#/config/machines/_new">add one</a> first; until then nothing is built.</p>${machineChecks('machines', f.machines)}`,
      env: `<div class="fields">${lf.env}</div>`,
      build: `<div class="fields">${lf.build}</div>`,
      tunnel: TUNNEL_LEAD + `<details class="tunmore"${isSet(f.tunnel) ? ' open' : ''}><summary>How it works, good to know</summary>${TUNNEL_MORE}</details><div class="fields">${lf.tunnel}</div>`,
      by: `<div id="cfg-by">${Object.entries(f.by || {}).flatMap(([v, t]) => Object.entries(t).map(([val, l]) => byBlock(v, val, l))).join('')}</div>`,
      on: `<div id="cfg-on">${Object.entries(f.on || {}).map(([m, l]) => onBlock(m, l)).join('')}</div>`,
      variants: `<div id="cfg-variants">${Object.entries(f.variants || {}).map(([v, l]) => variantBlock(v, l)).join('')}</div>`,
      run: `<div class="fields">${runFields(f, 'of the machine and environment')}</div>`});
  }
  const withCmd = cmdOpen && kind === 'codes' && tab !== 'history';  // (kept open: back on the form, there again)
  const was = onTab('ctab'), ae = document.activeElement;
  const keep = app.cfgKeep && app.cfgKeep.key === key && app.cfgKeep.ed === ed.firstElementChild ? app.cfgKeep : null, fk = keep && (focusKey(ae, ed) || ae === document.body && keep.fk);
  app.cfgKeep = null;
  const edit = `${tab === 'form' && comments ? `<p class="help">Saving the form rewrites the ${kind.slice(0, -1)}'s TOML, without its comments (the TOML tab keeps them).</p>` : ''}
    ${tab === 'form' && carry ? `<div class="banner info" style="margin:8px 0">From the TOML, not saved. <a${asBtn()} data-hback>The form as saved</a></div>` : ''}
    ${kind === 'codes' && tab === 'form' ? `<div class="sgrid"><div class="smain">${body}</div><aside class="sph" id="cfg-ph">${cfgPhHtml()}</aside></div>` : body}`;
  const test = app.cfgTab === 'test';  // (a machine's: its form or TOML beside it, hidden)
  ed.innerHTML = `<div class="editor${withCmd ? ' withcmd' : ''}">
    <div class="ehead"><div class="row"><h3>${ico(kind === 'machines' ? 'machine' : 'code')}${isNew ? 'New ' + KINDS[kind].toLowerCase() : KINDS[kind] + ' ' + esc(e.title || name)}</h3>
      <span class="meta mono idchip" title="${ID_TIP[kind]}">id ${esc(id)}${isNew ? ' when added' : ''}</span>${isNew ? '' : `<button class="small" data-copy="${esc(name)}" title="Copy the id">Copy</button>`}
      <span class="chg unsaved" id="cfg-unsaved" hidden title="the form or TOML differs from the saved one">• not saved</span>
      <span style="margin-left:auto" class="row">
        ${isNew ? '' : e.named_in && e.named_in.length ? `<button class="danger" data-cfg="delete" aria-disabled="true" title="named in ${esc(namedIn(e))}: change those first">Delete</button>` : '<button class="danger" data-cfg="delete">Delete</button>'}
        ${kind === 'machines' && !isNew ? `<a class="btn" href="${formatRoute({view: 'config', kind: 'cleanup', machine: name})}" title="Clean up: directories there of codes and variants it no longer builds (renamed, removed), snapshots no study used for days">Clean up…</a>` : ''}
        ${kind === 'machines' ? `<button data-cfg="test" title="${TEST_TIP}">Test</button>` : ''}
        ${kind === 'codes' && app.cfgTab !== 'history' ? `<button data-cmd-open class="${cmdOpen ? 'on' : ''}" title="How the commands of a build of this code come about with the settings as they are here (also before saving): every part of them, the layer it comes from, and why">Commands</button>` : ''}
        ${app.cfgTab === 'history' ? '' : `<button class="primary" data-cfg="save" title="${isNew ? 'Add' : 'Save'} (Ctrl+S)">${isNew ? 'Add' : 'Save'}</button>`}</span></div>
    ${file}<div id="cfg-out" role="alert"></div></div>
    ${tabsHtml(cfgTabs(kind, isNew), app.cfgTab, 'ctab', {label: `The ${what}`})}
    ${kind === 'machines' ? `<div class="cedit"${test ? ' hidden' : ''}>${edit}</div><div id="cfg-test" role="tabpanel" aria-label="Test"${test ? '' : ' hidden'}></div>` : edit}
    ${withCmd ? cmdPanelHtml() : ''}</div>`;
  tabBack('ctab', was);
  eheadWatch(ed);
  ed.querySelectorAll('.fields').forEach(syncSource);
  if (carry && carry.renames && tab === 'form') {  // (renamed in the form before: still renamed, its builds go along)
    const back = Object.fromEntries(Object.entries(carry.renames).map(([o, n]) => [n, o]));
    ed.querySelectorAll('.sub[data-layer=envs] [data-key], .sub[data-layer=variants] [data-key]').forEach(k => { if (k.value in back && back[k.value]) k.dataset.orig = back[k.value]; });
  }
  if (tab === 'history') vhistLoad(kind, name);
  if (app.cfgRestore || carry) app.cfgDirty = true;
  bsMode();
  app.cfgOrig = cfgSnap(); cfgMarksOrig();
  if (keep) {  // (just saved: what is typed since stays, not saved; the focus where it was)
    if (keepTyped(ed.firstElementChild, keep)) { app.cfgDirty = true; ed.querySelectorAll('.fields').forEach(syncSource); bsMode(); }
    if (fk) ed.contains(ae) ? refocus(ed, fk, ae) : refocus(ed, fk);
  }
  if (kind === 'codes' && (name || f && f.path)) bsOfferNow();  // (the TOML tab's carry has no form)
  validateCfg(); cfgStepMarks(); cfgMarks(); subSumAll(ed);
  if (app.cfgStep === 'summary' && tab === 'form') cfgSummary();
  cfgDraft.now();  // (checked as drawn, at once: the TOML tab's line, the steps' marks, the builds that would fail)
  if (kind === 'codes' && tab === 'form') { cfgFlowsRender(); byMatchAll(); }
  if (withCmd || (kind === 'codes' && tab === 'form')) { app.cmdData = null; cfgPhRender(); cmdRefresh(); }
  const p = app.cfgPrefill; app.cfgPrefill = null;
  if (p && isNew && kind === 'machines' && tab === 'form') prefill(ed, p);
  if (kind === 'machines') cfgTestMark();
}
// The editor's tabs: a machine's Test (a new one's too: before Add), History of a saved one
const cfgTabs = (kind, isNew) => [['form', 'Form'], ['toml', 'TOML'], ...kind === 'machines' ? [['test', 'Test', TEST_TIP]] : [],
  ...isNew ? [] : [['history', 'History', 'Its versions: each save one, what it changed, restoring one']]];
// Form or TOML ↔ Test, the editor as it is: the one panel hidden, the other shown, the tab on
function cfgTabShow() {
  const ed = $('#cfg-editor .editor'), t = app.cfgTab === 'test', c = ed && ed.querySelector(':scope > .cedit'), o = $('#cfg-test');
  if (!c || !o) return;
  c.hidden = t; o.hidden = !t;
  tabOn(ed.querySelector('[data-ctab]').parentElement, 'ctab', app.cfgTab);
  cfgTestMark();
}
// Before the first answer (the page just opened on it): its heading and tabs, what it waits for
const frameHtml = ({kind, name}) => `<div class="eframe"><div class="ehead"><div class="row"><h3>${ico(kind === 'machines' ? 'machine' : 'code')}${name ? KINDS[kind] + ' ' + esc(titleOf(kind, name)) : 'New ' + KINDS[kind].toLowerCase()}</h3>
    ${name ? `<span class="meta mono idchip" title="${ID_TIP[kind]}">id ${esc(name)}</span>` : ''}</div></div>
  ${tabsHtml(cfgTabs(kind, !name), app.cfgTab, 'ctab', {label: `The ${kind.slice(0, -1)}`})}${loadingHtml(`the ${kind.slice(0, -1)}`)}</div>`;
// Nothing chosen: the first steps while there is no machine or no code (the banner says what is wrong, if anything)
const noneHtml = () => cfgData.error ? ''
  : !Object.keys(cfgData.machines).length ? `<div class="editor"><h3>No machines yet.</h3><p class="help">First the machines it builds on, then the codes.</p>
    <div class="row"><button class="primary" data-cfg-first="here">Add this computer</button><button data-cfg-first="ssh">Add a machine over ssh</button></div></div>`
  : !Object.keys(cfgData.codes).length ? '<div class="editor"><h3>No codes yet.</h3><p class="help">Next the codes built on the machines.</p><div class="row"><button class="primary" data-cfg-new="codes">Add a code</button></div></div>'
  : '<div class="editor meta">Choose a machine or code, or add one.</div>';
// A new machine's fields as the first run's button gives them (after cfgOrig: as typed, leaving asks), the cursor where to go on
function prefill(ed, p) {
  const t = ed.querySelector('input[data-f="title"]');
  if (p.title && t) { t.value = p.title; t.dispatchEvent(new Event('input', {bubbles: true})); }
  const f = ed.querySelector(`input[data-f="${p.focus}"]`); if (f) f.focus();
  app.cfgDirty = true;
}

// The form's values checked as typed (config/check.js), then, of a code, a build type that no command uses: the
// configure fields get a red border and say so; a pre configure with no configure step (buildsys.js). Used: {build_type} or {cmake_build_type} in configure, build or a var
// (of any layer of the code). The steps with a field marked: '!'
function validateCfg() {
  const ed = $('#cfg-editor .editor');
  if (!ed || !app.cfgSel || cfgEditing() !== 'form') return;
  checkCfgFields(ed); parallelMarks(ed);
  if (app.cfgSel.kind === 'codes') { buildTypeCheck(ed); preConfCheck(ed); }
  cfgStepMarks();
}
function buildTypeCheck(ed) {
  const fields = [...ed.querySelectorAll('[data-f]')];
  const bsys = fields.find(e => e.dataset.f === 'build_system' && !e.closest('.sub'));
  const val = f => fields.filter(e => e.dataset.f === f).map(e => e.value || '').join('\n');
  const set = fields.filter(e => e.dataset.f === 'build_type').map(e => e.value.trim()).filter(Boolean);
  const used = /\{(cmake_)?build_type\}/.test(val('configure') + val('build') + val('install') + val('test') + val('vars'));
  const literal = set.length && set.every(t => (val('configure') + val('build')).includes(`CMAKE_BUILD_TYPE=${t}`));
  const bad = set.length && !used && !literal;
  for (const c of fields.filter(e => e.dataset.f === 'configure')) {
    const top = !c.closest('.sub');
    // (one with text, or the code's that runs: under a generated build system an empty one is the generated, which has {cmake_build_type})
    const on = bad && (!!c.value.trim() || (top && (!bsys || bsys.value === 'custom')));
    setMark(c, 'bt', on ? `build_type ${esc(set.join(', '))} is set, but no command uses it: add <code>{cmake_build_type}</code> (or <code>-DCMAKE_BUILD_TYPE={build_type}</code>)` : null, {html: true});
  }
}

// The title: the name shown (any text; empty: the id); the id is given (a new one's: the next number) and never changes
const ID_TIP = {machines: 'its id: in files (machines = […], targets), in code@machine, in the directories on the machines; it never changes',
  codes: 'its id: in files (needs, a study\'s code), in code@machine, in the directories on the machines; it never changes'};
const cliNote = (t, id) => t && !/^[\w.-]+$/.test(t) ? ` · the CLI names it by its id, <code>${esc(id)}</code> (spaces and @ % : , separate a spec)` : '';
const titleFld = (kind, id, title, isNew) => fld('title', 'title', title || '', {ph: isNew ? 'e.g. ' + (kind === 'machines' ? 'Daint GPU' : 'QUDA') : id,
  hint: `the name shown; any text, unique among ${kind}; empty: its id<span data-clinote="${esc(id)}">${cliNote(title, id)}</span>`});

export function gatherLayer(root) {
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

export function gatherForm() {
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
// where codes name it (Delete is refused): each code by its title and the key there; html: the TOML path its tooltip
const namedIn = (e, html) => e.named_in.map(r => html ? `<span title="codes.${esc(r.code)}${esc(r.where)}">${esc(cT(r.code))} (${esc(r.where)})</span>` : `${cT(r.code)} (${r.where})`).join(', ');
// the head (title, buttons, file line, what Save or Delete said) sticks below the page's header: its height, --ehead,
// keeps the Placeholders aside clear of it
const eheadAt = headWatcher(), outAt = headWatcher('--cfgout');
// (on a phone the head scrolls away, Save is in a bar at the bottom, what it says above it: --cfgout its height there)
const eheadWatch = ed => { eheadAt(ed, ed.querySelector('.ehead')); outAt(document.documentElement, ed.querySelector('#cfg-out')); };
// what Save and Delete say: in the head (#cfg-out), in sight (Test's, below the form: config/test.js)
function cfgShowOut(html) { app.cfgOut = html; const o = $('#cfg-out'); if (o) o.innerHTML = html; }

// A Save on its way, till its answer is drawn ({sel, done}: the other tab waits for it, cfgLive comes after it; once
// per editor, by whichever of its buttons)
let cfgSaving = null, cfgMissed = false;
function cfgSave(force = false) {
  if (cfgSaving && cfgSaving.sel === app.cfgSel) return cfgSaving.done;
  const s = cfgSaving = {sel: app.cfgSel};
  return s.done = cfgAction('save', force).finally(() => { if (cfgSaving === s) cfgSaving = null; if (cfgMissed) { cfgMissed = false; cfgLive(); } });
}
async function cfgAction(what, force = false) {  // (force: Save mine anyway, over a change since it was opened)
  const sel = app.cfgSel, {kind, name} = sel, tab = cfgEditing();
  try {
    if (what === 'save') {
      let body;
      const r0 = app.cfgRestore || {}, c = app.cfgCarry || {};  // (carried: the version it was restored from, the renames of the form)
      if (tab === 'toml') body = {raw: $('#cfg-raw').value, restore: r0.n || c.restore || null, restore_of: r0.of || c.restore_of || null, renames: c.renames || null};
      else body = {form: gatherForm(), restore: c.restore || null, restore_of: c.restore_of || null};
      if (name) Object.assign(body, {base: app.cfgBase, force});
      const note = body.note = $('#cfg-note')?.value.trim() || null;
      const l = cfgDraft.last, stale = l && JSON.stringify(l.body) === JSON.stringify(cfgDraftBody()) ? staleNote(l.result) : '';  // (the draft of what is saved)
      const keep = {...keepOf($('#cfg-editor .editor')), fk: focusKey(document.activeElement, $('#cfg-editor'))};  // (fk: Save's own, off meanwhile)
      const r = await api(name ? `/api/config/${kind}/${encodeURIComponent(name)}` : `/api/config/${kind}`, body);
      const here = view === 'config' && app.cfgSel === sel && keep.ed.isConnected;  // (else left meanwhile: what is shown instead stays)
      if (here) {
        app.cfgDirty = typedSince(keep); app.cfgShown = null; app.cfgRestore = null; app.cfgCarry = null;
        app.cfgKeep = {...keep, key: `${kind}/${r.id}/${tab}`};
      }
      const moved = r.moved && r.moved.length ? ` Builds moved along: ${r.moved.join('; ')} (stale until built again; Clean up on the machines removes the old directories).` : '';
      const some = xs => xs.slice(0, 5).join(', ') + (xs.length > 5 ? ` and ${xs.length - 5} more` : ''), of = k => (r.also || []).filter(a => a.kind === k).map(a => a.title);
      const also = r.also && r.also.length ? ` Also rewritten: ${[of('codes').length ? 'codes ' + some(of('codes')) : '', of('studies').length ? 'studies ' + some(of('studies')) : ''].filter(Boolean).join('; ')}.` : '';
      const lost = note && !r.version ? ' Nothing changed: no new version, the note is not kept.' : '';
      toastGone('Not saved: ');  // (of the try before)
      toast(`Saved ${r.title}: ${r.file}.` + stale + moved + also + lost, moved || also ? 8000 : stale || lost ? 6000 : 3000);
      if (!here) { const s = app.cfgSel; if (s && s.kind === kind && s.name === name) cfgMissed = true; else await loadConfig(true); return; }  // (there again: cfgLive)
      if (r.id !== name) { app.cfgSel = cfgSaving.sel = {kind, name: r.id, ...sel.token ? {token: sel.token} : {}}; if (!app.cfgDirty) app.cfgStep = ''; }  // (added: its id given, in place of the new one; on the tab it was saved from; its Test under way followed on)
      await loadConfig();
      if (r.id !== name) syncRoute();
    } else if (what === 'delete') {
      const t = titleOf(kind, name), e = cfgData[kind][name];
      if (e.named_in && e.named_in.length) {  // (refused: not asked first)
        cfgShowOut(`<div class="err-inline">${esc(t)} is named in ${namedIn(e, true)}: change those first</div>`); reveal('#cfg-out');
        if (!isPhone()) toast(`${t} is named in ${namedIn(e)}: change those first`, {kind: 'error'});
        return;
      }
      const runs = e.studies && e.studies.length ? ` Studies ${e.studies.map(s => s.title).join(', ')} run there: they no longer plan without it.` : '';
      if (!confirm(`Delete ${kind.slice(0, -1)} ${t}? (Its builds stay on the machines and in the history.)${runs}`)) return;
      const r = await api(`/api/config/${kind}/${encodeURIComponent(name)}/delete`, {});
      toast(`Removed ${t} from ${r.file}`); app.cfgDirty = false; app.cfgShown = null; app.cfgCarry = null; go({view: 'config'}, {push: false});
    }
  } catch (e) {
    if (app.cfgSel !== sel) return toastError(e, `${titleOf(kind, name || '')}${name ? ': ' : ''}not ${what === 'save' ? 'saved' : 'deleted'}: `);  // (left meanwhile: not in what is shown now)
    const err = `<div class="err-inline">${esc(e.message)}</div>`;
    if (what === 'save' && e.status === 409) { cfgShowOut(conflictHtml(CHANGED)); reveal('#cfg-out'); return; }  // (nothing written)
    cfgShowOut(err); if (!isPhone()) toastError(e, what === 'save' ? 'Not saved: ' : 'Not deleted: ');  // (an error toast: until closed; a phone's bar has it in sight already)
    const el = what === 'save' && markCfgErrors(e);  // (a value's: at its field, on its step, the cursor in it)
    if (!el) { reveal('#cfg-out'); return; }
    if (app.cfgTab === 'test') { app.cfgTab = app.cfgEditTab; cfgTabShow(); syncRoute(); }  // (saved from Test: the form, at it)
    const p = el.closest('[data-cpanel]'); if (p) cfgGoStep(p.dataset.cpanel, true);
    cfgStepMarks(); el.focus({preventScroll: true}); reveal(el);
  }
}

// The form or TOML differs from the machine or code as shown (cfgDirty: something was typed or clicked there; a field
// left as it was, a block opened and closed: no change); a version restored, not saved: changed
function cfgSnap() {
  if (cfgEditing() === 'toml') { const r = $('#cfg-raw'); return r ? r.value : ''; }
  if (cfgEditing() !== 'form' || !$('#cfg-editor .editor')) return '';
  const bs = x => Object.fromEntries(Object.entries(x).map(([k, v]) => [k, k in BS && typeof v === 'string' && v ? JSON.parse(v)  // (a build system's
    : v && typeof v === 'object' && !Array.isArray(v) ? bs(v) : v]));                                                    // settings: JSON, their order as touched)
  try { return sortedJson(bs(gatherForm())); } catch (e) { return 'error: ' + e.message; }
}
export const cfgChanged = () => app.cfgDirty && (!!app.cfgRestore || !!app.cfgCarry || cfgSnap() !== app.cfgOrig);
// The configuration changed on disk or in another page (live.js): the lists anew, and the machine or code shown anew
// when it changed and nothing was changed in the editor; else, changed in it, nothing anew: a banner (Save would overwrite it)
export async function cfgLive() {
  let d;
  const n = cfgAsks;
  if (cfgSaving) { cfgMissed = true; return; }  // (its own, as a rule; once it is done)
  try { d = await api('/api/config'); } catch { return; }  // (no answer: the banner under the header; the next refresh)
  if (cfgSaving) { cfgMissed = true; return; }
  if (n !== cfgAsks) return;  // (asked again since)
  const s = app.cfgSel, was = s && s.name && cfgData && !isFailed(cfgData) && (cfgData[s.kind] || {})[s.name];
  const now = was && (d[s.kind] || {})[s.name], moved = was && (!now || now.base !== app.cfgBase);
  if (cfgChanged()) { if (moved && view === 'config' && !$('#cfg-out .conflict')) cfgShowOut(conflictHtml(MEANWHILE)); return; }  // (a Save refused: said so already)
  if (moved) app.cfgShown = null;
  return loadConfig(true, d);
}
export function leaveCfg() {  // (discarded: not asked again, as the hash changes)
  if (!canLeave()) return false;
  app.cfgDirty = false; return true;
}
// Form ↔ TOML with changes not saved: they go along (app.cfgCarry), as the server reads them (the draft check's): the
// form's as the TOML its Save would write, the TOML's as its form. What does not go across: said, and asked whether to
// discard it (no: it stays as it is). History: asked, as leaving. Test: the form or TOML stays as it is, hidden (back
// to it: as it was; to the other one: from it, as from that tab)
let cfgCarrying = false;  // (a switch on its way: the clicks meanwhile not)
async function cfgSwitchTab(to) {
  if (cfgSaving && cfgSaving.sel === app.cfgSel) await cfgSaving.done;
  const on = app.cfgTab, from = cfgEditing(), s = app.cfgSel;
  if (to === on || cfgCarrying || !s) return;
  if (on !== 'history' && (to === 'test' || to === from)) { app.cfgTab = to; renderCfgEditor(); syncRoute(); return; }  // (the editor as it is)
  const go1 = () => {  // (the note typed: on the other tab too)
    const note = $('#cfg-note')?.value;
    app.cfgTab = to; app.cfgShown = null; renderCfgEditor(); syncRoute();
    if (note && $('#cfg-note')) $('#cfg-note').value = note;
  };
  if (to === 'history' || on === 'history' || !cfgChanged()) { if (leaveCfg()) { app.cfgCarry = null; go1(); } return; }
  const {kind, name} = s, e = name ? cfgData[kind][name] : null, was = app.cfgCarry;
  const restore = app.cfgRestore ? {restore: app.cfgRestore.n, restore_of: app.cfgRestore.of || null}
    : was ? {restore: was.restore, restore_of: was.restore_of} : {restore: null, restore_of: null};
  let d, body;
  cfgCarrying = true;
  try {
    body = cfgDraftBody();
    const l = cfgDraft.last;
    d = l && l.key === cfgDraftUrl() + ' ' + JSON.stringify(body) ? l.result : await api(cfgDraftUrl(), body);
    if (from === 'form' ? d.toml == null : !d.form) throw new Error(d.error || 'not read');
  } catch (err) {
    if (app.cfgSel !== s || app.cfgTab !== on) return;  // (another one meanwhile)
    toastError(err, 'Not carried over: ');
    if (leaveCfg()) { app.cfgRestore = null; app.cfgCarry = null; go1(); }  // (the saved one; no: as typed)
    return;
  } finally { cfgCarrying = false; }
  if (app.cfgSel !== s || app.cfgTab !== on) return;
  const key = `${kind}/${name || ''}`;
  if (from === 'form') app.cfgCarry = {key, from, raw: d.toml, renames: body.form.renames || null, ...restore};
  else if (e && sortedJson(d.form) === sortedJson(e.form)) {  // (the values as saved: the form as it is)
    if ($('#cfg-raw').value !== app.cfgOrig && !confirm('The TOML\'s changes are not values (comments, layout): the form does not hold them. Discard them?')) return;
    app.cfgRestore = null; app.cfgCarry = null;
  } else app.cfgCarry = {key, from, form: d.form, renames: was && was.renames || null, ...restore};
  go1();
}
// A code's path as typed (a new code, or its path changed): there, a git clone? Under it a warning, or nothing; a new
// code's build system as its files say (bsDetect); what the build system's fields offer, of that clone
let pathTimer = 0, pathSeq = 0;
async function pathCheck(inp) {
  const n = ++pathSeq, s = app.cfgSel, p = inp.value.trim();
  let c = null;
  if (p) { try { c = await api(`/api/path-check?path=${encodeURIComponent(p)}`); } catch (e) { return; } }
  if (n !== pathSeq || app.cfgSel !== s || !inp.isConnected) return;
  let w = inp.parentElement.querySelector(':scope > .vwarn');
  if (!w) { inp.insertAdjacentHTML('afterend', '<div class="vwarn"></div>'); w = inp.nextElementSibling; }
  w.textContent = !c ? '' : !c.dir ? 'not a directory here' : !c.git ? 'not a git clone (no .git)' : ''; w.hidden = !w.textContent;
  if (!s.name) bsDetect(c);
  bsOfferNow();
}
export function wireConfigEditor() {
  document.addEventListener('input', ev => {
    if (!ev.target.closest('#cfg-editor')) return;
    if (ev.target.matches('input[data-f=path]') && app.cfgSel && app.cfgSel.kind === 'codes') { const t = ev.target; clearTimeout(pathTimer); pathTimer = setTimeout(() => pathCheck(t), 400); }
    if (ev.target.matches('[data-f=title]')) ev.target.dataset.typed = '';  // (a new one's: needed from now on)
    dropSrvMarks(ev.target);  // (the server's word on it: no longer of what is there)
    validateCfg();
    const n = ev.target.matches('[data-f=title]') && ev.target.parentElement.querySelector('[data-clinote]');
    if (n) n.innerHTML = cliNote(ev.target.value.trim(), n.dataset.clinote);
  });
  document.addEventListener('toggle', ev => { if (ev.target.matches && ev.target.matches('details.jpick')) app.jobPickOpen = ev.target.open ? +ev.target.dataset.job : app.jobPickOpen === +ev.target.dataset.job ? null : app.jobPickOpen; }, true);
  document.addEventListener('input', ev => {  // (the profiler's command: what {profile} is)
    const o = $('#sf-profis');
    if (o && ev.target.matches('[data-s="profile.command"]')) o.innerHTML = profIsHtml(readStudyForm().profile);
    const c = ev.target.closest('[data-jcard]'), k = c && +c.dataset.jcard, oj = c && $(`#sf-profis${k}`);
    if (oj && ev.target.matches('[data-j="profile.command"]')) oj.innerHTML = profIsHtml((readStudyForm().jobs[k - 1] || {}).profile || {});
  });

  document.addEventListener('input', ev => { if (ev.target.closest('#cfg-editor') && !ev.target.closest('#cfg-cleanup, #cfg-settings')) app.cfgDirty = true; });
  document.addEventListener('change', ev => {
    if (ev.target.closest('#cfg-editor') && !ev.target.closest('#cfg-cleanup, #cfg-settings')) app.cfgDirty = true;  // (what to clean up: no setting; Settings: each kept as it is changed)
  });
  // a textarea tabbed to under the editor's sticky head (the scroll to its caret sees no scroll-margin): below it
  document.addEventListener('focusin', ev => {
    const t = ev.target, h = t.matches('textarea') && t.closest('#cfg-editor') && !t.closest('#cmdpanel') && $('#cfg-editor .ehead');
    if (h) belowHead(t, h);
  });
  document.addEventListener('click', ev => {
    const t = ev.target;
    const li = t.closest('#cfg-list a.item[href]');  // (a removed one: its history opened, nothing left; asked as one is restored)
    const lr = li && parseRoute(li.getAttribute('href')), s = app.cfgSel;
    if (lr && s && lr.kind === s.kind && lr.name === s.name) {  // (the one shown: discarded, as it is again)
      if (!plainClick(ev)) return;
      ev.preventDefault();
      if (cfgChanged()) { if (!leaveCfg()) return; app.cfgCarry = null; app.cfgShown = null; renderCfgEditor(); }
      focusPicked(li, ev); return;
    }
    if (li && !leaveCfg()) { ev.preventDefault(); return; }
    if (lr && s && s.name && lr.kind === s.kind && plainClick(ev)) { ev.preventDefault(); if (go({...lr, step: app.cfgStep})) focusPicked(li, ev); return; }  // (another machine, another code: on the same step)
    const tm = t.closest('#cfg-list a.tmark');  // (the one shown: its Test tab, what is typed kept)
    if (tm && s && s.kind === 'machines' && s.name === tm.dataset.m && plainClick(ev)) { ev.preventDefault(); cfgSwitchTab('test'); return; }
    if (t.closest('#cfg-list [data-tall]')) { testAll(); return; }
    const tc = t.closest('#cfg-list [data-tconnect]');
    if (tc) { testConnect(tc.dataset.tconnect); return; }
    const rh = t.closest('[data-renamed-hide]');
    if (rh) { renamedHide(rh.dataset.renamedHide); return; }
    const first = t.closest('#cfg-editor [data-cfg-first]');
    if (first) {
      if (!leaveCfg()) return;
      app.cfgPrefill = first.dataset.cfgFirst === 'here' ? {title: cfgData.hostname, focus: 'root'} : {focus: 'host'};
      app.cfgShown = null; go({view: 'config', kind: 'machines', isNew: true, tab: 'form'}); return;
    }
    const n = t.closest('[data-cfg-new]');
    if (n) {
      if (!leaveCfg()) return;
      const r = {view: 'config', kind: n.dataset.cfgNew, isNew: true};
      app.cfgShown = null;
      if (formatRoute(r) !== location.hash) { go(r); return; }
      app.cfgSel = {kind: r.kind, name: null}; app.cfgCarry = null; renderCfgEditor(); return;  // (the new one shown: begun anew)
    }
    const ct = t.closest('[data-ctab]');
    if (ct) { cfgSwitchTab(ct.dataset.ctab).then(() => tabBack('ctab')); return; }  // (refused: on the one shown)
    if (t.closest('#cfg-editor [data-hback]')) { if (leaveCfg()) { app.cfgRestore = null; app.cfgCarry = null; app.cfgShown = null; renderCfgEditor(); } return; }
    const cf = t.closest('#cfg-editor [data-conflict]');
    if (cf && cf.dataset.conflict === 'load') { if (leaveCfg()) { app.cfgRestore = null; app.cfgCarry = null; app.cfgShown = null; loadConfig(); } return; }
    if (cf) { if (!cf.classList.contains('busy')) { pulse(cf, true); cfgSave(true).finally(() => pulse(cf, false)); } return; }
    const c = t.closest('[data-cfg]');
    if (c && c.dataset.cfg === 'test') { if (!c.classList.contains('busy')) cfgSwitchTab('test').then(() => { if (app.cfgTab === 'test') cfgTest(); }); return; }  // (to its tab, and started)
    if (c) { if (c.classList.contains('busy')) return; pulse(c, true); (c.dataset.cfg === 'save' ? cfgSave() : cfgAction(c.dataset.cfg)).finally(() => pulse(c, false)); return; }
    const tb = t.closest('#cfg-test [data-test]');
    if (tb) { if (!tb.disabled) (tb.dataset.test === 'cancel' ? cfgTestCancel : cfgTest)(); return; }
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
      bsMode(); bsOfferNow();
      validateCfg(); byMatchAll();
      return;
    }
    const cp = t.closest('[data-cfg-copy]');
    if (cp) {  // (an environment: a new one with its settings, and its run settings, below it)
      const s = cp.closest('.sub[data-layer=envs]'), rb = document.querySelector(`#cfg-runenvs .sub[data-envid="${s.dataset.envid}"]`);
      const n = s.querySelector('[data-key]').value.trim(), names = new Set([...document.querySelectorAll('#cfg-envs .sub[data-layer=envs] [data-key]')].map(e => e.value.trim()));
      let name = `${n}-copy`; for (let i = 2; names.has(name); i++) name = `${n}-copy${i}`;
      const l = {...gatherLayer(s), ...(rb ? gatherLayer(rb) : {})}, id = ++app.envSeq;
      s.insertAdjacentHTML('afterend', envBlock(name, l, false, id, true));
      if (rb) { rb.insertAdjacentHTML('afterend', runEnvBlock(name, l, id)); subSumAll(rb.parentNode); }  // (its line, closed)
      const nb = s.nextElementSibling, k = nb.querySelector('[data-key]');
      subToggle(nb, true); k.focus(); k.select();
      app.cfgDirty = true; bsMode(); validateCfg(); cfgStepMarks(); cfgMarksLater();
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
      s.remove(); validateCfg(); byMatchAll();
    }
  });
  window.addEventListener('beforeunload', ev => { if (dirtyHere()) { ev.preventDefault(); ev.returnValue = ''; } });
}
