// The build-system blocks of the code form (CMake, make, autotools, meson): their fields, what the project offers
import {app} from '../app.js';
import {toast} from '../lib/toast.js';
import {$, api, asBtn, esc} from '../lib/util.js';
import {fieldRow} from '../lib/widgets.js';
import {setMark} from './check.js';
import {BH_KEYS, fld} from './layers.js';
// The settings of a build system in a layer ([… .cmake], [… .make], [… .autotools], [… .meson]): fields of their own
// (BS: per system, [key, kind, label, options]; kind map: NAME = value lines, names: words, list: words (appended;
// reset), words: a list that is replaced, text, tri: as before / yes / no), kept as JSON in a hidden data-f=SYSTEM.
const FLAG_LISTS = (pairs, via) => pairs.map(([k, n, v]) => [k, 'list', n, {hint: via(v || n)}]);
export const BS = {
  cmake: {label: 'CMake', what: 'options, compilers and flags the configure command is generated from', fields: [
    ['preset', 'text', 'preset', {list: 'preset', ph: 'none', hint: "a configure preset of the project's CMakePresets.json: <code>--preset NAME</code>; the options here win over its cacheVariables"}],
    ['options', 'map', 'options', {add: true, ph: 'e.g. Kokkos_ENABLE_CUDA = true\nKokkos_ARCH_{kokkos_arch} = true\nGPU_TARGETS = {gpu_arch}',
      hint: 'NAME = value, one per line: -DNAME=value (true/false: ON/OFF); {var} in a name: one option per element of a list var. Not CMAKE_BUILD_TYPE (build type), CMAKE_*_FLAGS (the flags below) or CMAKE_*_COMPILER (compilers)'}],
    ['unset', 'names', 'unset', {ph: 'e.g. BUILD_OPENMP', hint: 'options of the layers before that this one removes'}],
    ['compilers', 'map', 'compilers', {str: true, ph: 'e.g. C = gcc\nCXX = g++', hint: 'LANG = compiler (C, CXX, CUDA, HIP, Fortran): -DCMAKE_LANG_COMPILER'}],
    ...FLAG_LISTS([['c_flags', 'C flags', 'C'], ['cxx_flags', 'C++ flags', 'CXX'], ['cuda_flags', 'CUDA flags', 'CUDA'], ['hip_flags', 'HIP flags', 'HIP'], ['fortran_flags', 'Fortran flags', 'Fortran'], ['linker_flags', 'linker flags', 'EXE_LINKER']], v => `-DCMAKE_${v}_FLAGS`),
    ['args', 'list', 'more arguments', {ph: 'e.g. --log-level=VERBOSE'}],
    ['generator', 'text', 'generator', {ph: "CMake's default (e.g. Ninja)"}],
    ['install', 'tri', 'install step', {what: 'cmake --install {build}'}], ['tests', 'tri', 'tests', {what: 'ctest --test-dir {build}'}]]},
  make: {label: 'make', what: 'what make is called with (build, install, test); no configure step', fields: [
    ['dir', 'text', 'directory', {ph: '(the source)', hint: 'make -C DIR, relative to the source'}],
    ['file', 'text', 'makefile', {ph: 'Makefile', hint: 'make -f FILE'}],
    ['targets', 'words', 'targets', {ph: 'e.g. lib', hint: "what make builds here (empty: the Makefile's first target); a later layer's replace these. Build only these targets (above) picks among them: each in the directory that lists it"}],
    ['variables', 'map', 'variables', {add: true, ph: 'e.g. OPT = -O3\nCC = mpicc', hint: "NAME = value on the command line (make NAME=value): over the Makefile's own assignments of NAME"}],
    ['environment', 'map', 'environment', {add: true, ph: 'e.g. GPU_ARCH = {gpu_arch}', hint: 'NAME = value in the environment of make: only where the Makefile leaves it to it (NAME ?= …, or not set)'}],
    ['unset', 'names', 'unset', {hint: 'variables (or environment) of the layers before that this one removes'}],
    ...FLAG_LISTS([['cflags', 'CFLAGS'], ['cxxflags', 'CXXFLAGS'], ['fflags', 'FFLAGS'], ['cppflags', 'CPPFLAGS'], ['ldflags', 'LDFLAGS']],
      v => `in the environment: the Makefile's ${v} += … adds to them (one that sets ${v} = … itself ignores them: use variables)`),
    ['programs', 'list', 'programs', {ph: 'e.g. app app_test', hint: 'files the build makes (relative to the directory), copied into {prefix}/bin at install'}],
    ['libraries', 'list', 'libraries', {ph: 'e.g. libfoo.a', hint: 'copied into {prefix}/lib at install'}],
    ['headers', 'list', 'headers', {ph: 'e.g. include/foo.h', hint: 'copied into {prefix}/include at install'}],
    ['prefix_var', 'text', 'prefix variable', {ph: 'from the Makefile: PREFIX or prefix', hint: 'make install VAR={prefix}'}],
    ['install_target', 'text', 'install target', {ph: 'install'}], ['test_target', 'text', 'test target', {ph: 'from the Makefile: test or check'}],
    ['install', 'tri', 'install step', {what: 'make install (default: if the Makefile has an install target; the files above are copied either way)'}], ['tests', 'tri', 'tests', {what: 'make test'}]]},
  autotools: {label: 'autotools', what: 'the arguments of configure (out of the source, in {build}); make builds, installs and checks', fields: [
    ['enable', 'map', 'enable', {add: true, ph: 'e.g. shared = true\nfast = false', hint: 'NAME = true / false / value: --enable-NAME, --disable-NAME, --enable-NAME=value'}],
    ['with', 'map', 'with', {add: true, ph: 'e.g. mpi = /opt/mpi\nblas = false', hint: 'NAME = value / true / false: --with-NAME=value, --with-NAME, --without-NAME'}],
    ['variables', 'map', 'variables', {ph: 'e.g. CC = mpicc', hint: 'NAME = value as arguments of configure (CC, CXX, FC, …: configure keeps them)'}],
    ['unset', 'names', 'unset'],
    ...FLAG_LISTS([['cflags', 'CFLAGS'], ['cxxflags', 'CXXFLAGS'], ['fflags', 'FCFLAGS'], ['cppflags', 'CPPFLAGS'], ['ldflags', 'LDFLAGS']], v => `${v}="…" as an argument of configure`),
    ['args', 'list', 'more arguments', {ph: 'e.g. --disable-silent-rules'}],
    ['bootstrap', 'tri', 'autoreconf', {what: 'autoreconf -fi first, if the source has no configure script (default: if the repository has none)'}],
    ['install', 'tri', 'install step', {what: 'make install'}], ['tests', 'tri', 'tests', {what: 'make check'}]]},
  meson: {label: 'meson', what: 'the options of meson setup; meson compile, install and test', fields: [
    ['options', 'map', 'options', {add: true, ph: 'e.g. fast = true\nblock = 8', hint: 'NAME = value, one per line: -DNAME=value (the build type: --buildtype from build type)'}],
    ['unset', 'names', 'unset'],
    ...FLAG_LISTS([['c_args', 'c_args'], ['cpp_args', 'cpp_args'], ['fortran_args', 'fortran_args'], ['c_link_args', 'c_link_args'], ['cpp_link_args', 'cpp_link_args']], v => `-D${v}="…"`),
    ['args', 'list', 'more arguments', {ph: 'e.g. --wrap-mode=nodownload'}],
    ['backend', 'text', 'backend', {ph: 'ninja'}],
    ['install', 'tri', 'install step', {what: 'meson install'}], ['tests', 'tri', 'tests', {what: 'meson test'}]]},
};
// A build system's settings (c) as [what, value] pairs: [options, 'A=1 B=true'], [install step: no, '']; cut: each value's
export function bsPairs(sys, c, cut = x => x) {
  const F = Object.fromEntries(BS[sys].fields.map(x => [x[0], x[2]]));
  return Object.entries(c).filter(([k]) => k !== 'dirs').map(([k, v]) => k === 'reset' ? [`reset ${v.join(', ')}`, ''] : k === 'skip' ? ['skipped here', '']
    : Array.isArray(v) ? [F[k] || k, v.map(cut).join(' ')]
    : typeof v === 'object' ? [F[k] || k, Object.entries(v).map(([n, x]) => `${n}=${cut(typeof x === 'string' ? x : JSON.stringify(x))}`).join(' ')]
    : typeof v === 'boolean' ? [`${F[k] || k}: ${v ? 'yes' : 'no'}`, ''] : [F[k] || k, cut(String(v))]);
}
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
      body = fieldRow(label, `<textarea data-c="${k}" data-lang="toml" rows="${Math.min(20, Math.max(2, text.split('\n').length + 1))}" spellcheck="false" placeholder="${esc(o.ph || '')}">${esc(text)}</textarea>`, `
        ${o.add ? `<input type="text" class="mono bs-add" data-add="${k}" aria-label="${label}: one the project declares" list="bs-${sys}-${k}" placeholder="+ one the project declares (type to search)" spellcheck="false">` : ''}${hint}`);
    } else if (kind === 'tri') {
      body = fieldRow(label, `<select data-c="${k}">${[['', inherit ? 'as before' : 'as the project has it'], ['true', 'yes'], ['false', 'no']].map(([v, n]) =>
        `<option value="${v}" ${String(c[k] ?? '') === v ? 'selected' : ''}>${n}</option>`).join('')}</select>`, ` <span class="hint">${o.what || ''}</span>`);
    } else {
      const val = kind === 'text' ? (c[k] || '') : kind === 'names' ? (c[k] || []).join(' ') : cmShowList(c[k]);
      body = fieldRow(label, `<div class="row" style="flex-wrap:nowrap"><input type="text" class="mono" data-c="${k}" value="${esc(val)}" spellcheck="false" placeholder="${ph}" style="flex:1"${o.list ? ` list="bs-${sys}-${o.list}"` : ''}>
        ${kind === 'list' && inherit ? `<label class="help" style="white-space:nowrap" title="drop what the layers before added to ${k}, then add these"><input type="checkbox" data-creset="${k}" ${rs.has(k) ? 'checked' : ''}>reset</label>` : ''}</div>`, hint);
    }
    return `<div class="bsf${hide.includes(k) && !(k in c) ? ' hide' : ''}${(inherit || show) && !(k in c) && !rs.has(k) && !(show || []).includes(k) ? ' off' : ''}" data-k="${k}">${body}</div>`;
  };
  return fields.map(field).join('');
}
// In a layer only the settings it has are shown; links add the others (the build system's ones: in its row of links)
const bsAddLinks = (sys, fields, c, dirs) => (dirs ? `<a${asBtn()} data-bsadd="dirs" data-sys="make" ${c.dirs ? 'hidden' : ''}>+ a Makefile's own</a>` : '')
  + fields.filter(([k]) => !dirs || !MAKE_TOP_ONLY.includes(k)).map(([k, , label]) => `<a${asBtn()} data-bsadd="${k}" data-sys="${sys}" ${k in c || (c.reset || []).includes(k) ? 'hidden' : ''}>+ ${label}</a>`).join('');
const BT_SYS = ['cmake', 'meson'];  // (the build systems with a build type of their own: -DCMAKE_BUILD_TYPE, --buildtype)
export function bsLayerLinks(l) {
  return Object.entries(BS).map(([sys, spec]) => {
    let c = {}; try { c = l[sys] ? JSON.parse(l[sys]) : {}; } catch { c = {}; }
    const bt = BT_SYS.includes(sys) ? `<a${asBtn()} data-lfadd="build_type" ${l.build_type && String(l.build_type).trim() ? 'hidden' : ''}>+ build type</a>` : '';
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
export const bsAll = (l, inherit) => Object.keys(BS).map(sys => bsHtml(sys, l, inherit)).join('');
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
  const d = cmProject[cmKey('make')] || {}, name = b.querySelector('[data-dirname]').value.trim().replace(/\/+$/, '');
  const m = (d.dirs || []).find(x => x.name === name), info = b.querySelector('.bs-dirinfo');
  const i = (d.dirs || []).indexOf(m);
  for (const inp of b.querySelectorAll('input.bs-add')) {
    inp.setAttribute('list', m ? `bs-mkd-${i}` : 'bs-make-none');
    inp.placeholder = m && m.variables.length ? `+ one of the ${m.variables.length} ${esc(name)}/${m.file} sets (type to search)` : '+ a name';
  }
  if (!name) { info.innerHTML = ''; return; }
  info.innerHTML = !d.dirs ? '' : !m ? `<span class="cellerr">no Makefile in ${esc(name)} of the clone</span>`
    : `${esc(name)}/${esc(m.file)}: ${m.targets.length ? 'targets ' + m.targets.slice(0, 24).map(t => `<code class="phchip"${asBtn()} data-dirtarget="${esc(t)}" title="add ${esc(t)} to the targets">${esc(t)}</code>`).join(' ') : 'no targets found'}`;
}
export function bsAddDir(det) {  // (a Makefile: a block with its directory to name, then its settings)
  det.querySelector('.bs-dirsgrp').classList.remove('off'); det.classList.add('shown'); det.open = true;
  det.querySelector('.bs-dirs').insertAdjacentHTML('beforeend', bsDirHtml('', {}, !!det.closest('.sub')));
  const b = [...det.querySelectorAll('.bs-dir')].pop();
  bsDirInfo(b); bsSync(det); app.cfgDirty = true;
  b.querySelector('[data-dirname]').focus();
}
// What the fields offer: the names the project declares (CMake options, a Makefile's variables, configure's --enable
// and --with, meson's options) and, for CMake, those in the caches of its builds and its presets (/api/project-names).
// Kept per code and build system; a code not saved yet: per the path typed (its clone's).
let cmProject = {};
const pathNow = () => { const p = $('#cfg-editor .editor input[data-f=path]'); return p ? p.value.trim() : ''; };
const cmKey = (sys, code = app.cfgSel && app.cfgSel.name, path = pathNow()) => (code || 'path:' + path) + ':' + sys;
export const bsOfferNow = () => app.cfgSel && app.cfgSel.kind === 'codes' && bsOffer({code: app.cfgSel.name, path: pathNow()});
async function bsOffer({code, path}) {
  if (!code && !path) return;
  const sel = $('#cfg-editor .editor select[data-f=build_system]'), system = sel ? sel.value : '', key = cmKey(system, code, path);
  if (system === 'custom') return;
  const fill = d => {
    const ed = $('#cfg-editor .editor'), now = ed && ed.querySelector('select[data-f=build_system]');
    if (!ed || !app.cfgSel || app.cfgSel.kind !== 'codes' || cmKey(now ? now.value : '') !== key) return;  // (another code, path or system meanwhile)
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
  const of = code ? `code=${encodeURIComponent(code)}` : `path=${encodeURIComponent(path)}`;
  try { cmProject[key] = await api(`/api/project-names?${of}&system=${encodeURIComponent(system)}`); fill(cmProject[key]); } catch (e) { /* (no suggestions) */ }
}
// A new code's build system as the files of its clone say (the path checked: config/editor.js), while it is the
// untouched custom or the one detected before (one the user chose stays); under it, why
let bsAuto = false;
export function bsDetect(c) {
  const sel = $('#cfg-editor .editor select[data-f=build_system]');
  if (!sel || 'chosen' in sel.dataset || !['custom', sel.dataset.detected].includes(sel.value)) return;
  const sys = c && BS[c.system] ? c.system : 'custom';
  let note = sel.parentElement.querySelector(':scope > .vdetect');
  if (!note) { sel.insertAdjacentHTML('afterend', '<div class="hint vdetect"></div>'); note = sel.nextElementSibling; }
  note.textContent = sys === 'custom' ? '' : `detected: ${BS[sys].label} (${c.why})`; note.hidden = sys === 'custom';
  sel.dataset.detected = sys;
  if (sel.value === sys) return;
  sel.value = sys; bsAuto = true;  // (as if chosen: its fields, what they offer, the draft check)
  try { sel.dispatchEvent(new Event('change', {bubbles: true})); } finally { bsAuto = false; }
}
function bsAddName(inp) {
  const name = inp.value.trim(), det = inp.closest('details.bsys'), k = inp.dataset.add;
  const d = cmProject[cmKey(det.dataset.sys)] || {};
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
export function bsMode() {  // the fields of the build system chosen (and of others a layer has some of)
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
  // build type: in the settings of cmake and meson (-DCMAKE_BUILD_TYPE, --buildtype); else right after the build system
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
    <a${asBtn()} data-bh-all>${all ? 'hide the empty ones' : `write one by hand${['make', 'autotools'].includes(sys) ? ' (or the build type)' : ''}…`}</a>`;
  preConfCheck(ed);
}
// pre configure where no configure step runs (make or custom, and no configure written by hand, in no layer either): the
// code's own not shown while empty (but while the cursor is in it), lines in one: it says so
export function preConfCheck(ed) {
  const s = ed.querySelector('select[data-f=build_system]');
  if (!s) return;
  const none = ['make', 'custom'].includes(s.value) && ![...ed.querySelectorAll('[data-f="configure"]')].some(e => e.value.trim());
  for (const e of ed.querySelectorAll('[data-f="pre_configure"]')) {
    const has = !!e.value.trim(), box = !e.closest('.sub') && e.closest('.fields > div');
    if (box) for (const x of [box.previousElementSibling, box]) x.hidden = none && !has && e !== document.activeElement;
    setMark(e, 'conf', none && has ? 'no configure step: these lines never run (write a configure command, or move them to pre build)' : null);
  }
}

const BS_NAMES = [['custom', 'custom: the commands as written below'], ['cmake', 'cmake: generated from the CMake settings'], ['make', 'make: make with variables, flags and targets'],
                  ['autotools', 'autotools: configure (and autoreconf), then make'], ['meson', 'meson: meson setup with options, then meson compile']];
export const buildSystemFld = l => fld('build system', 'build_system', '', {html: `<select data-f="build_system">${BS_NAMES
      .map(([v, n]) => `<option value="${v}" ${(l.build_system || 'custom') === v ? 'selected' : ''}>${n}</option>`).join('')}</select>`,
      hint: 'generated: its settings follow right here; a command written by hand (further down, or in a layer) replaces the generated one; <b>Commands</b> (above) shows each command and where every part of it comes from'});
export function wireBuildSys() {
  document.addEventListener('click', ev => {
    const rm = ev.target.closest('[data-dirrm]'), tg = ev.target.closest('[data-dirtarget]');
    if (rm) { const det = rm.closest('details.bsys'); rm.closest('.bs-dir').remove(); bsSync(det); app.cfgDirty = true; return; }
    if (tg) {
      const inp = [...tg.closest('.bs-dir').querySelectorAll('[data-c="targets"]')].find(e => e.closest('.bs-dir') === tg.closest('.bs-dir'));
      const have = cmParseList(inp.value);
      if (!have.includes(tg.dataset.dirtarget)) { inp.value = [...have, tg.dataset.dirtarget].join(' '); inp.dispatchEvent(new Event('input', {bubbles: true})); }
    }
  });

  document.addEventListener('click', ev => {
    const a = ev.target.closest('[data-diradd]');
    if (a) bsAddDir(a.closest('details.bsys'));
  });
  for (const evn of ['input', 'change']) document.addEventListener(evn, ev => {
    if (ev.target.matches('input.bs-add')) { if (evn === 'change') bsAddName(ev.target); return; }
    if (ev.target.matches('[data-dirname]')) bsDirInfo(ev.target.closest('.bs-dir'));
    const det = ev.target.closest('details.bsys');
    if (det && !ev.target.matches('input[type=hidden]')) bsSync(det);
    if (ev.target.matches('select[data-f=build_system]')) {
      if (!bsAuto) { ev.target.dataset.chosen = ''; const n = ev.target.parentElement.querySelector(':scope > .vdetect'); if (n) n.hidden = true; }  // (the user's: never detected again)
      bsMode(); bsOfferNow();
    }
  });

  document.addEventListener('click', ev => {
    if (!ev.target.closest('[data-bh-all]')) return;
    $('#cfg-editor .editor').classList.toggle('bh-all'); bsMode();
  });
}
