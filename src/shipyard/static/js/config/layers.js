// The fields and blocks of a machine's or a code's form: layers, sources, variants, environments, run settings
import {app} from '../app.js';
import {cT, inOrder, tT} from '../lib/names.js';
import {$, asBtn, esc} from '../lib/util.js';
import {comboHtml, fieldRow, mdField} from '../lib/widgets.js';
import {BS, bsAddDir, bsAll, bsLayerLinks, bsMode, bsPairs, buildSystemFld} from './buildsys.js';
import {gatherLayer} from './editor.js';
import {cfgData, envChecks, envsOf, machineChecks, machineIds, targetsOf} from './list.js';
import {FLAGS_HINT, RUN_NAMES, isSet} from './steps.js';
import {byMatches, codeTargets, targetVars, targetsOfMachine, whereTargets} from './where.js';
export function fld(label, key, value, o = {}) {
  const ph = o.ph ? ` placeholder="${esc(o.ph)}"` : '';
  const rows = Math.min(24, String(value || '').split('\n').length + 1);  // (as high as its content, a list over lines too)
  const lang = o.lang || ({vars: 'toml', run_vars: 'toml', run_sbatch: 'text'}[key] || 'sh');
  const input = o.md ? mdField(`<textarea data-f="${key}" class="mdta" rows="${Math.max(3, rows)}" spellcheck="true"${ph}>${esc(value)}</textarea>`, value, `${(app.cfgSel || {}).kind}/${(app.cfgSel || {}).name || ''}:${key}`, label)
    : o.area ? `<textarea data-f="${key}" data-lang="${lang}" class="${o.area === 'big' ? 'big' : ''}" rows="${rows}" spellcheck="false"${ph}>${esc(value)}</textarea>`
    : o.html ? o.html
    : o.combo ? comboHtml(`cfg-${key}-${++comboSeq}`, value ?? '', o.combo, o.ph || '', !!o.multi, {attrs: `data-f="${key}"`, full: true, cls: o.mono ? 'mono' : ''})
    : `<input type="text" data-f="${key}" class="${o.mono ? 'mono' : ''}" value="${esc(value)}" spellcheck="false"${ph}>`;
  const hint = o.more ? `<details class="hint"><summary>${o.hint}</summary>${o.more}</details>` : o.hint ? `<div class="hint">${o.hint}</div>` : '';  // (more: a long hint, folded)
  return fieldRow(label, input, hint);
}

// In the tables of a machine, a property or a variant only the settings they have are shown, with links to
// add the others (a table usually changes one or two things).
export const LAYER_FIELDS = [['env', 'env'], ['pre_configure', 'pre configure'], ['pre_build', 'pre build'], ['pre_install', 'pre install'], ['pre_test', 'pre test'], ['targets', 'build only targets'], ['configure', 'configure'], ['build', 'build'], ['install', 'install'], ['build_target', 'build target'], ['install_target', 'install target'], ['test', 'test'],
                      ['test_target', 'test target'], ['list_targets', 'list targets'], ['list_tests', 'list tests'], ['test_wrapper', 'test wrapper'], ['test_on_build', 'test on build'], ['wrapper', 'wrapper'], ['vars', 'build vars'],
                      ['needs', 'needs'], ['tunnel', 'tunnel'], ['build_type', 'build type'], ['requires_env', 'requires env']];
export const CODE_ENV_KEYS = ['env', 'wrapper', 'vars', 'needs', 'requires_env'];  // (the code's own: in its step Environment)
export const BH_KEYS = ['configure', 'build', 'install', 'build_target', 'install_target', 'test', 'test_target', 'list_targets', 'list_tests'];
export function layerFields(l, inherit) {
  const all = layerFieldsAll(l, inherit);
  const wrap = document.createElement('div');
  wrap.innerHTML = all;
  if (!inherit) {  // (the build system's settings right under its choice; the commands written by hand, which replace the generated ones, together)
    const kids = [...wrap.children];
    for (let i = 0; i < kids.length; i += 2) {
      const key = kids[i + 1].querySelector('[data-f]').dataset.f;
      if (BH_KEYS.includes(key) || key === 'build_type') for (const e of [kids[i], kids[i + 1]]) { e.classList.add('bh'); e.dataset.bh = key; }
      if (key === BH_KEYS[0]) kids[i].insertAdjacentHTML('beforebegin', '<div class="bh-bar"></div>');
      if (key === 'list_tests') kids[i + 1].insertAdjacentHTML('afterend',  // (the code's own: what a test run of some tests offers)
        fld('tests', 'test_targets', l.test_targets || '', {area: true, mono: true, ph: 'e.g. unit_.*', hint: 'tests (names or regexes, one per line) offered first to run alone, with the test target command'}));
    }
    const take = keys => {  // (label and field of these keys: out of the rest)
      const els = kids.filter((e, i) => keys.includes(kids[i - i % 2 + 1].querySelector('[data-f]').dataset.f));
      const h = els.map(e => e.outerHTML).join(''); els.forEach(e => e.remove()); return h;
    };
    const env = take(CODE_ENV_KEYS), tunnel = take(['tunnel']), bt = take(['build_type']);  // (its place, data-bt-home: after the build system; bsMode moves it)
    return {env, tunnel, build: buildSystemFld(l) + bsAll(l, false) + '<span data-bt-home hidden></span>' + bt + wrap.innerHTML};  // (the code's own: the steps Environment, Tunnel and Build)
  }
  const out = [], kids = [...wrap.children];
  for (let i = 0; i < kids.length; i += 2) {  // (label, field)
    const key = kids[i + 1].querySelector('[data-f]').dataset.f, has = !!l[key] && String(l[key]).trim() !== '';
    out.push(`<div class="lf${has ? '' : ' off'}" data-lf="${key}">${kids[i].outerHTML}${kids[i + 1].outerHTML}</div>`);
  }
  const add = ([k, n]) => `<a${asBtn()} data-lfadd="${k}" ${k === 'build_type' ? 'class="bt-gen" ' : ''}${l[k] && String(l[k]).trim() ? 'hidden' : ''}>+ ${n}</a>`;
  return bsAll(l, true) + out.join('') + `<div class="lfadd">${bsLayerLinks(l)}${LAYER_FIELDS.filter(([k]) => !BH_KEYS.includes(k)).map(add).join('')}
    <span class="lfadd-bh"><span class="help">by hand (replaces the generated one):</span> ${LAYER_FIELDS.filter(([k]) => BH_KEYS.includes(k)).map(add).join('')}</span></div>`;
}
// the targets offered for "build only these targets": those the code's configuration names, and what its builds listed
function knownTargetOpts(inherit) {
  const c = app.cfgSel && app.cfgSel.kind === 'codes' && ((cfgData || {}).codes || {})[app.cfgSel.name], k = (c && c.targets_known) || {};
  const out = [...(inherit ? [['*', 'all of them again']] : []), ...(k.configured || []).map(x => [x, 'named in its configuration']), ...(k.listed || []).map(x => [x, 'listed by its builds'])];
  return out.filter((x, i) => out.findIndex(y => y[0] === x[0]) === i);
}
const tunnelHosts = () => [...new Set(Object.values((cfgData || {}).codes || {}).flatMap(c => [c.form || {}, ...Object.values((c.form || {}).variants || {}), ...Object.values((c.form || {}).on || {})])
  .flatMap(l => (l.tunnel || '').split(/[\s,]+/)).filter(h => h && h !== 'all' && h !== 'none'))];
export const TUNNEL_LEAD = `<div class="tunhelp">
  <p>Some servers answer this computer but not the machines, e.g. a GitLab that turns away a cluster's addresses (git then fails with
  <code>remote-curl: bad line length character: &lt;!do</code>: it got a web page). With a tunnel the build's downloads go out from this computer
  instead, as if shipyard fetched them itself.</p></div>`;
export const TUNNEL_MORE = `<div class="tunhelp">
  <p><b>How.</b> shipyard runs a small proxy here and opens a port to it on the machine, on <code>127.0.0.1</code> there, over the ssh connection it
  has anyway (<code>ssh -O forward -R</code>). The build's environment points to that port:</p>
  <ul>
    <li><b>hosts</b>, e.g. <code>gitlab.jsc.fz-juelich.de</code>: <b>git only</b>, to these hosts (git's <code>http.&lt;url&gt;.proxy</code>). That covers what
      git fetches during the build: CMake's FetchContent and ExternalProject, submodules, … Everything else goes out from the machine, as before.
      <code>*.example.org</code>: its subdomains; <code>host:8443</code>: another port than 443 and 80. Needs git 2.31 or newer on the machine.</li>
    <li><b>all</b>: <b>every download</b> of programs that heed <code>http_proxy</code> and <code>https_proxy</code> (git, curl, wget, CMake's
      <code>file(DOWNLOAD)</code>, pip, spack …), to any host; <code>localhost</code> not (<code>no_proxy</code>).</li>
    <li><b>empty</b>: no tunnel. In a variant, by machine property or on a machine: empty is as for the code, <b>none</b> switches it off.</li>
  </ul>
  <p><b>Good to know.</b></p>
  <ul>
    <li>Builds only (update, configure, build, install): not test runs, not the runs of studies.</li>
    <li>shipyard must run while the build downloads: the proxy is in it (the web page, or <code>shipyard update</code> following the build).
      A build whose shipyard stopped meanwhile downloads nothing (<code>Connection refused</code>): build it again.</li>
    <li>The port is on the node the build starts on (the login node): a wrapper that runs the build on another node (<code>srun …</code>) leaves it
      behind; <code>uenv run …</code> stays on the node. The build's log says whether it answers there (<code>[shipyard] tunnel: …</code>).</li>
    <li>The machine's ssh server must allow forwarding (<code>AllowTcpForwarding</code>, on by default); if not, the build fails and says so.</li>
    <li>Only what the tunnel names gets through, and only with the build's password (random, in the build's environment only, in no file):
      other users of the machine reach <code>127.0.0.1</code> too. shipyard's log lists each connection (<code>tunnel: build N: CONNECT host:443</code>).</li>
    <li>Not part of the build's recipe: changing it makes no build stale.</li>
  </ul></div>`;
function layerFieldsAll(l, inherit) {
  const over = inherit ? ' (empty: as for the code)' : '';
  return fld('env', 'env', l.env, {area: true, ph: 'e.g. module load …', hint: 'shell lines that set up the environment' + (inherit ? ', added to those of the code' : '')})
    + [['configure', 'e.g. patch -N -p1 < {src}/fix.patch || true'], ['build', 'e.g. python3 {src}/scripts/gen_kernels.py'], ['install', 'e.g. mkdir -p {prefix}/share'], ['test', 'e.g. export OMP_NUM_THREADS=4']].map(([k, ph]) =>
      fld(`pre ${k}`, `pre_${k}`, l[`pre_${k}`] || '', {area: true, ph: inherit ? '' : ph,
        hint: `shell lines run before the ${k} step, in its script (${k}.sh: in {src}, in the environment${k === 'test' ? ', inside the test wrapper' : ''}), whatever writes the ${k} commands (a build system, or by hand); only when that step runs${k === 'configure' ? '; changing them configures again' : k === 'test' ? '' : '; changing them builds again'}` + over})).join('')
    + fld('build only these targets', 'targets', l.targets || '', {mono: true, multi: true, ph: inherit ? '* (all of them again), or e.g. app_test' : 'e.g. app app_test', combo: knownTargetOpts(inherit),
        hint: 'optional: these targets only, on every update, instead of everything (empty: everything' + (inherit ? ', or as for the code; * alone: all of them again' : '') + '). The build step is the build target command with them ({build_target}; generated: <code>cmake --build … --target …</code>, <code>meson compile … NAME</code>, <code>make … NAME</code>, with several Makefiles each in the directory that lists it); no install step unless install target says one (studies then run {build}). Changing them makes the build stale; a study\'s targets (its step Build) and a Build of some targets replace them'})
    + fld('configure', 'configure', l.configure, {area: true, ph: inherit ? '' : 'e.g. cmake -S {src} -B {build} -DCMAKE_INSTALL_PREFIX={prefix}',
          hint: 'shell lines, run in {src} before build: the first time, when they, the environment or the wrapper changed, or with Configure; empty: no configure step (e.g. make)' + over})
    + fld('build', 'build', l.build, {area: 'big', ph: inherit ? '' : 'e.g. cmake --build {build} -j {jobs}',
          hint: 'shell lines, run in {src} every time' + over})
    + fld('install', 'install', l.install, {area: true, ph: inherit ? '' : 'e.g. cmake --install {build}',
          hint: 'shell lines, run after a successful build: copy into {prefix}, shipyard\'s install directory of this build (cp app {prefix}/bin/, cmake --install {build} --prefix {prefix}, make install PREFIX={prefix}); studies run what is in it. Empty: no install step (studies run the build directory, {build})' + over})
    + fld('build target', 'build_target', l.build_target, {area: true, ph: inherit ? '' : 'e.g. make -j {jobs} {build_target}',
          hint: 'optional: what a build of only some targets runs instead of build (build only these targets, a study\'s step Build, a Build of some targets), {build_target} the targets (e.g. cmake --build {build} -j {jobs} --target {build_target}); a generated build system has its own' + over})
    + fld('install target', 'install_target', l.install_target, {area: true, ph: inherit ? '' : 'e.g. mkdir -p {prefix}/bin && cp {build_target} {prefix}/bin/',
          hint: 'optional: the install step of such a build, instead of install (which may need, or build, every target); empty: such a build has no install step' + over})
    + fld('test', 'test', l.test, {area: true, ph: inherit ? '' : 'e.g. ctest --test-dir {build} -j 4 --output-on-failure',
          hint: 'shell lines, run with Test, or after every update (test on build); failing tests do not fail the build. ctest\'s summary gives the counts' + over})
    + fld('test target', 'test_target', l.test_target, {area: true, ph: inherit ? '' : 'e.g. ctest --test-dir {build} --output-on-failure -R {test_target}',
          hint: 'optional: what a test run of some tests only runs (Builds → a build → test only), {test_target} the test name or regex, shell-quoted' + over})
    + fld('list targets', 'list_targets', l.list_targets, {area: true, ph: inherit ? '' : 'e.g. cmake --build {build} --target help',
          hint: 'optional: prints the targets of the build, one per line (make\'s "... name" and ninja\'s "name: phony" too); run in the build directory after every build of all, and with List. The page offers them for build only' + over})
    + fld('list tests', 'list_tests', l.list_tests, {area: true, ph: inherit ? '' : 'e.g. ctest --test-dir {build} -N',
          hint: 'optional: prints the tests (ctest -N\'s "Test #1: name", or a name per line); the page offers them for test only' + over})
    + fld('test wrapper', 'test_wrapper', l.test_wrapper, {mono: true, ph: 'e.g. srun -N1 -p gpu -t 30 --',
          hint: 'command prefix the tests run inside (e.g. on a node with GPUs)' + over})
    + fld('test on build', 'test_on_build', '', {html: `<div class="checks"><label><input type="checkbox" data-f="test_on_build" ${l.test_on_build ? 'checked' : ''}>run the tests after every build</label></div>`})
    + fld('wrapper', 'wrapper', l.wrapper, {mono: true, ph: 'e.g. uenv run --view=default prgenv-gnu/24.11:v1 --', hint: 'command prefix the build runs inside' + over})
    + fld('build vars', 'vars', l.vars, {area: true, ph: 'e.g. gpu_arch = sm_90\nflags = ["-DA=1", "-DB=2"]', hint: BUILD_VARS_HINT + (inherit ? ' Added to those of the machine and the code; of the same name: these win (the most specific table)' : ' Over those of the machine of the same name; a table below (by, on, variant) can override them')})
    + fld('needs', 'needs', l.needs, {mono: true, ph: needsPh(), multi: true, combo: needCodes()
        .flatMap(([c, x]) => [[c, 'codes', tHint(c)], ...Object.keys((x.form || {}).variants || {}).map(v => [`${c}:${v}`, 'variants of codes', tHint(c)])]), hint: 'codes it is built against: {quda.prefix}, …' + needsIds() + over})
    + fld('tunnel', 'tunnel', l.tunnel || '', {mono: true, ph: inherit ? 'empty: as for the code' : 'empty: none; all; or hosts: gitlab.example.org …',
        combo: [['all', 'every download (http_proxy, https_proxy)'], ...(inherit ? [['none', 'no tunnel (over the code\'s)']] : []), ...tunnelHosts().map(h => [h, 'hosts of the tunnels of codes'])],
        hint: inherit ? 'downloads of the build through shipyard (this computer), as in the step Tunnel: hosts (git to them only), or all; empty: as for the code; none: no tunnel'
          : 'hosts, separated by spaces (git to them only), or all (every download); empty: none'})
    + fld('build type', 'build_type', l.build_type, {mono: true, ph: inherit ? '' : 'e.g. Release',
        combo: [...((app.cfgSel && app.cfgSel.kind === 'codes' && ((cfgData || {}).codes || {})[app.cfgSel.name] || {}).build_types || []).map(x => [x, 'the project\'s own']),
                ...((cfgData || {}).standard_build_types || []).map(x => [x, 'CMake'])].filter((x, i, a) => a.findIndex(y => y[0] === x[0]) === i),
          hint: 'CMAKE_BUILD_TYPE: {build_type}, and {cmake_build_type} = -DCMAKE_BUILD_TYPE=…' + (inherit ? ' (empty: as for the code)' : ' (empty: none)')
            + '; e.g. Debug, Release, RelWithDebInfo, MinSizeRel, or the project\'s own'})
    + fld('requires env', 'requires_env', l.requires_env, {mono: true, ph: 'e.g. MPI_HOME, MPI_INCLUDE, GCC',
          hint: 'environment variables the environment must set: a build stops before configuring if one is not set' + (inherit ? '; added to those of the code' : '')});
}

// the codes a code can need (not itself), in the configuration's order; codes by id: those whose title is another
const needCodes = () => inOrder((cfgData || {}).codes, ((cfgData || {}).order || {}).codes).filter(([c]) => !(app.cfgSel && app.cfgSel.kind === 'codes' && app.cfgSel.name === c));
const needsPh = () => {  // (an example: the first two of them)
  const [a, b] = needCodes();
  return 'e.g. ' + (!a ? 'lib, other:debug' : a[0] + (b ? `, ${b[0]}${((b[1].form || {}).variants || {}).debug ? ':debug' : ''}` : ''));
};
const tHint = c => cT(c) !== c ? cT(c) : '';
const needsIds = () => (ids => ids.length ? `; by id: ${ids.map(([c]) => `${esc(c)} = ${esc(cT(c))}`).join(', ')} (a title typed is saved as the id)` : '')(needCodes().filter(([c]) => tHint(c)));
// machines and environments (M%E) of a code's on tables: by title, the values ids
export const onChoices = () => machineIds().flatMap(m => envsOf(m).length ? [m, ...targetsOf(m)] : [m]);
export const onBlock = (m, l, isNew) => `<div class="${subCls('on', isNew ? '' : m)}" data-layer="on"><div class="row">${subHead('on', isNew ? '' : m)}<b>on</b><select data-key>${[...new Set([...onChoices(), m])].map(x =>
  `<option value="${esc(x)}" ${x === m ? 'selected' : ''}>${esc(tT(x))}</option>`).join('')}</select><span class="meta subsum"></span><span style="margin-left:auto"><button class="small" data-cfg-rm>Remove</button></span></div>
  <div class="fields">${layerFields(l, true)}</div></div>`;
// What is built: a branch, tag or commit of the local clone, or (checkbox, instead) its current state.
let comboSeq = 0;  // (combo boxes added more than once, e.g. a variant's: an id each)
const REF_LABEL = {branch: 'branches', origin: 'branches on origin', tag: 'tags'};
const codeRefOpts = () => ((app.cfgSel && app.cfgSel.kind === 'codes' && cfgData && (cfgData.codes[app.cfgSel.name] || {}).refs) || []).map(([r, k]) => [r, REF_LABEL[k] || k]);
export const sourceFields = (l, inherit) => fld('branch', 'branch', l.current ? '' : (l.branch || ''), {mono: true,
    html: (opts => comboHtml('cfg-branch-' + (++comboSeq), l.current ? '' : (l.branch || ''), opts,
      inherit ? 'empty: as for the code' : 'empty: what is checked out (with uncommitted changes to tracked files)', false,
      {attrs: 'data-f="branch"', full: true, title: opts.length ? `${opts.length} branches and tags of the local clone (▾, or type to search); also a commit hash` : ''}))(codeRefOpts()),
    ph: inherit ? 'empty: as for the code' : 'empty: what is checked out (with uncommitted changes to tracked files)',
    hint: 'a branch, tag or commit hash of the local clone: exactly that commit (a branch not there locally: origin/branch, as of the last git fetch)'})
  + fld('current state', 'current', '', {html: `<div class="checks"><label><input type="checkbox" data-f="current" ${l.current ? 'checked' : ''}>the current state of the code (whatever is checked out, with uncommitted changes and untracked files; not those .gitignore leaves out)</label></div>`,
    hint: 'instead of a branch' + (inherit ? ', also if the code has one' : '')});
export function syncSource(fields) {
  const cb = [...fields.querySelectorAll('input[data-f=current]')].find(e => e.closest('.fields') === fields);
  const br = [...fields.querySelectorAll('input[data-f=branch]')].find(e => e.closest('.fields') === fields);
  if (cb && br) { br.disabled = cb.checked; if (cb.checked) br.value = ''; }
}
// (an environment, a variant: closed but for those opened before, in this machine or code; a new one open)
export const subOpen = new Set();
export const subKey = (layer, n) => `${app.cfgSel ? app.cfgSel.kind + '/' + app.cfgSel.name : ''}/${layer}/${n}`;
const subShut = (layer, n) => !!n && !subOpen.has(subKey(layer, n));
const subCls = (layer, n) => `sub coll${subShut(layer, n) ? ' closed' : ''}`;
// A closed block's line: its description, then what it sets (its fields that have something, with the first line of
// each, a value over 40 characters cut; an environment's build block not its run settings, its run block only those);
// full: one per line, nothing cut (the line's title)
const SUB_NAMES = () => ({...Object.fromEntries(LAYER_FIELDS), ...RUN_NAMES, machines: 'machines', envs: 'environments', jobs: 'jobs',
  flags: 'flags', build_system: 'build system', current: 'the current state', max_builds: 'builds at once'});
const cut40 = v => v.length > 40 ? v.slice(0, 39) + '…' : v;
function subSumOf(l, layer, full = false) {
  const names = SUB_NAMES(), desc = (l.description || '').trim(), first = t => t.split('\n')[0];
  const says = v => full ? v : cut40(first(v)) + (v.includes('\n') && first(v).length <= 40 ? ' …' : '');
  const sets = Object.entries(l).filter(([k, v]) => k !== 'description' && isSet(v) && (layer === 'runenvs' ? RUN_NAMES[k] : !RUN_NAMES[k]))
    .map(([k, v]) => BS[k] ? bsSetsOf(k, v, full) : (names[k] || k.replace(/_/g, ' '))
      + (typeof v === 'boolean' ? '' : ': ' + (Array.isArray(v) ? (k === 'machines' ? v.map(tT) : v).join(', ') : says(v.trim()))));
  return [...desc ? [full ? desc : first(desc)] : [], ...sets.length ? sets : [layer === 'runenvs' ? 'as in Runs' : 'sets nothing yet']].join(full ? '\n' : ' · ');
}
function bsSetsOf(sys, json, full) {  // (CMake: options A=1 B=2; compilers C=gcc; a Makefile's: DIR: targets lib)
  let c; try { c = JSON.parse(json) || {}; } catch { return BS[sys].label; }
  const says = x => bsPairs(sys, x, full ? undefined : cut40).map(([n, v]) => v ? `${n} ${v}` : n);
  const all = [...says(c), ...Object.entries(c.dirs || {}).map(([d, dc]) => `${d}: ${says(dc).join(', ') || 'as above'}`)];
  return BS[sys].label + (all.length ? ': ' + all.join('; ') : '');
}
export function subSumSet(s) {  // (from the fields as they are)
  const e = s.querySelector(':scope > .row .subsum'), l = e && gatherLayer(s);
  if (e) { e.textContent = subSumOf(l, s.dataset.layer); e.title = subSumOf(l, s.dataset.layer, true); }
}
export const subSumAll = root => root.querySelectorAll('.sub.coll').forEach(subSumSet);
const subName = (n, ph, orig = n) => `<input type="text" data-key data-orig="${esc(orig)}" value="${esc(n)}" size="${Math.max(14, n.length + 1)}" class="subname" placeholder="${ph}"`;
const subHead = (layer, n) => `<button type="button" class="subtog" data-subtog aria-expanded="${!subShut(layer, n)}" aria-label="open or close" title="open / close">▸</button>`;  // (layer, n: as of subCls)
export const variantBlock = (v, l) => `<div class="${subCls('variants', v)}" data-layer="variants"><div class="row">${subHead('variants', v)}<b>variant</b>${subName(v, 'debug')} title="letters, digits, _, -, ., : and / (e.g. feature/x)"><span class="meta subsum"></span>
  <span style="margin-left:auto"><button class="small" data-cfg-rm>Remove</button></span></div>
  <div class="fields">${fld('description', 'description', l.description || '', {hint: 'shown as a tooltip on the variant'})}${fld('machines', 'machines', '', {html: machineChecks('machines', l.machines || []), hint: 'none checked: those of the code'})}${envChecks(l.envs, true)}<div class="meta wherecount"></div>${sourceFields(l, true)}${layerFields(l, true)}</div></div>`;
// An environment of a machine ([machines.M.envs.E]); adopt: the first one added to a machine that had none can take
// over its builds so far (stale: they were built without it, in other directories). fresh: a new one (a copy), not
// a rename of n.
export const envBlock = (n, l, adopt, id = ++app.envSeq, fresh = false) => `<div class="${subCls('envs', n)}" data-layer="envs" data-envid="${id}"><div class="row">${subHead('envs', n)}<b>environment</b>${subName(n, 'gnu', fresh ? '' : n)} title="letters, digits, _, -, ., : and / (e.g. gnu/12, gnu:12)"><span class="help envren" hidden></span><span class="meta subsum"></span>
  ${adopt ? `<label class="help" style="display:inline-flex;gap:5px;align-items:center"><input type="checkbox" data-adopt checked>takes over the builds so far (stale until built again in it)</label>` : ''}
  <span style="margin-left:auto"><button class="small" data-cfg-copy title="a new environment with these settings">Copy</button> <button class="small" data-cfg-rm>Remove</button></span></div>
  <div class="fields">${fld('description', 'description', l.description || '')}
    ${fld('env', 'env', l.env || '', {area: true, ph: 'e.g. module load PrgEnv-gnu', hint: 'shell lines that enter this environment (before those of the codes)'})}
    ${fld('wrapper', 'wrapper', l.wrapper || '', {mono: true, ph: "empty: the machine's", hint: "instead of the machine's wrapper"})}
    ${fld('build vars', 'vars', l.vars || '', {area: true, ph: 'e.g. compiler = gcc', hint: BUILD_VARS_SHORT, more: BUILD_VARS_HINT + ' A code can override them, and choose its settings by them (By property).'})}
    ${fld('jobs', 'jobs', l.jobs || '', {mono: true, ph: "empty: the machine's"})}
    ${fld('flags', 'flags', l.flags || '', {area: true, lang: 'text', ph: 'e.g. cxx = -Wno-error=unused-parameter', hint: FLAGS_SHORT, more: FLAGS_HINT})}</div></div>`;
// A saved environment renamed: the codes and studies that name it, which Save rewrites
function envRenameHelp(b) {
  const inp = b.querySelector('[data-key]'), h = b.querySelector('.envren'), o = inp.dataset.orig, n = inp.value.trim();
  const e = app.cfgSel && cfgData.machines[app.cfgSel.name], x = o && n && n !== o && e && (e.env_named || {})[o];
  h.hidden = !x;
  if (x) h.textContent = 'renaming also rewrites ' + [x.codes.length ? 'codes ' + x.codes.map(cT).join(', ') : '',
    x.studies.length ? 'studies ' + x.studies.map(s => s.title).join(', ') : ''].filter(Boolean).join('; ') + ' (Summary: what changes)';
}
// The same environment in Run environments: how runs start in it ([machines.M.envs.E.run]); its name is the build
// environment's (renamed, added and removed there)
export const runEnvBlock = (n, l, id) => `<div class="${subCls('runenvs', n)}" data-layer="runenvs" data-envid="${id}" data-subname="${esc(n)}"><div class="row">${subHead('runenvs', n)}<b>environment</b>
  <span class="mono renvname">${n ? esc(n) : '<i class="meta">(no name yet)</i>'}</span><span class="meta subsum"></span></div>
  <div class="fields">${runFields(l, 'of the machine (Runs)', true)}</div></div>`;
// "By machine property": a table for the machines whose var has a value ([codes.C.by.VAR.VALUE]; VALUE
// default: for the others). The machines' vars from their forms (name = value lines), for suggestions.
function byMatchText(v, val, {targets, siblings}) {  // ([html, title]; targets: those the code is built on)
  if (!v || !val) return ['', ''];
  const ms = cfgData.machines, ts = byMatches(ms, targets, v, val, siblings);
  if (ts.length) return [`for ${ts.map(t => esc(tT(t))).join(', ')}`, `for\n${ts.map(tT).join('\n')}`];
  const some = byMatches(ms, whereTargets(ms, {}), v, val, siblings).length;  // (on a machine it is not built on)
  const none = val === 'unset' ? (some ? `every build of it sets ${v}` : `every machine sets ${v}`) : val === 'default' ? 'no other machine'
    : some ? `no build of it has ${v} = ${val}` : `no machine has ${v} = ${val}`;
  return [`<span class="cellerr">${esc(none)}</span>`, none];
}
// The Where step and the variants' machines and environments as they are in the form
function whereOfForm() {
  const p = $('#cfg-editor [data-cpanel=where] .fields'), w = p ? gatherLayer(p) : {};
  const variants = Object.fromEntries([...document.querySelectorAll('#cfg-variants .sub[data-layer=variants]')].map((b, i) =>
    [b.querySelector('[data-key]').value.trim() || `#${i}`, (l => ({machines: l.machines, envs: l.envs}))(gatherLayer(b))]));
  return {machines: w.machines, envs: w.envs, variants};
}
// How many builds the Where step makes (#cfg-wherecount) and each variant (.wherecount), which, as the form is
const inOrd = ts => (ord => ts.sort((a, b) => ord.indexOf(a.split('%')[0]) - ord.indexOf(b.split('%')[0])))(machineIds());
const countText = ts => ts.length ? `builds: ${ts.length} — ${inOrd(ts).map(t => esc(tT(t))).join(', ')}` : '<span class="cellerr">builds: 0 — built nowhere</span>';
function whereCountAll() {
  if (!cfgData) return;
  const w = whereOfForm(), ms = cfgData.machines, ts = whereTargets(ms, w), el = $('#cfg-wherecount');
  if (el) el.innerHTML = countText(ts);  // (no machine: not there, the Where step says so)
  document.querySelectorAll('#cfg-variants .sub[data-layer=variants]').forEach(b => {
    const l = gatherLayer(b), own = (l.machines || []).length || (l.envs || []).length;
    b.querySelector('.wherecount').innerHTML = own ? countText(whereTargets(ms, w, l)) : `builds: ${ts.length} (as for the code)`;
  });
}
const byKey = b => [b.querySelector('[data-key]').value.trim(), b.querySelector('[data-key2]').value.trim()];
const bySiblings = b => new Set([...document.querySelectorAll('#cfg-by .sub[data-layer=by]')].filter(o => o !== b && byKey(o)[0] === byKey(b)[0]).map(o => byKey(o)[1]));
// Each by table's 'for …': the builds of the code (Where, variants) it applies to, beside the other tables of its var
// (and the counts of Where and the variants: the same moments)
export function byMatchAll() {
  whereCountAll();
  const subs = [...document.querySelectorAll('#cfg-by .sub[data-layer=by]')];
  if (!subs.length || !cfgData) return;
  const targets = inOrd(codeTargets(cfgData.machines, whereOfForm()));
  for (const b of subs) {
    const e = b.querySelector('.bymatch');
    [e.innerHTML, e.title] = byMatchText(...byKey(b), {targets, siblings: bySiblings(b)});
  }
}
// The build a by, on or variant block is about, with the form as it is: [target, variant]; null: none. now ({machine,
// variant}: the one shown): its variant; its machine where the block is for it too, else the block's first
export function blockBuild(b, now) {
  const ms = cfgData.machines, w = whereOfForm(), k = b.querySelector('[data-key]').value.trim();
  const pick = ts => ts.includes(now.machine) ? now.machine : ts[0];
  if (b.dataset.layer === 'variants') {
    const t = k && pick(inOrd(whereTargets(ms, w, gatherLayer(b))));
    return t ? [t, k] : null;
  }
  const all = inOrd(codeTargets(ms, w));
  const t = pick(b.dataset.layer === 'by' ? byMatches(ms, all, ...byKey(b), bySiblings(b)) : all.includes(k) ? [k] : all.filter(x => x.split('%')[0] === k));
  return t ? [t, now.variant] : null;
}
function machineVarMap() {  // {var: Set of its values} of all machines (and their environments)
  const vars = {}, ms = (cfgData || {}).machines || {};
  for (const t of Object.keys(ms).flatMap(m => targetsOfMachine(ms, m))) for (const [k, v] of Object.entries(targetVars(ms, t))) (vars[k] = vars[k] || new Set()).add(String(v));
  return vars;
}
export const byBlock = (v, val, l) => (vars => `<div class="${subCls('by', val ? `${v}=${val}` : '')}" data-layer="by"><div class="row">${subHead('by', val ? `${v}=${val}` : '')}<b>by</b>
  ${comboHtml('cfg-byvar-' + (++comboSeq), v, Object.keys(vars).map(k => [k, 'vars of the machines']), 'gpu', false, {attrs: 'data-key', width: '140px', title: 'a var of the machines'})}
  <b>=</b>${comboHtml('cfg-byval-' + (++comboSeq), val, [...Object.entries(vars).flatMap(([k, s]) => [...s].map(x => [x, k])), ['unset', 'the machines that do not set it'], ['default', 'the others']], 'nvidia', false,
    {attrs: 'data-key2', width: '160px', title: 'its value; unset: for the machines (environments) that do not set the var at all; default: for the machines without a table of their own'})}
  <span class="meta subsum"></span><span class="meta bymatch"></span>
  <span style="margin-left:auto"><button class="small" data-cfg-rm>Remove</button></span></div>
  <div class="fields">${layerFields(l, true)}</div></div>`)(machineVarMap());
// vars: the user's own placeholders. Build vars ([… ] vars): {name} in the build's settings and, through the build,
// in its runs; run vars ([… .run] vars): only in running (job script, input files, run settings)
const VARS_LIST = 'a list <code>["-DA=ON", "-DB=ON"]</code> (also over several lines) becomes its elements separated by spaces';
export const BUILD_VARS_HINT = 'Build vars: your own placeholders. <code>name = value</code>, one per line; then <code>{name}</code> is replaced by the value '
  + 'in the build settings (env lines, configure, build, install and test commands, wrappers, other vars) and in the runs of its builds '
  + '(a study\'s job script, input files and run settings). The value may use other placeholders (<code>{root}</code>, another var); ' + VARS_LIST
  + '. In the placeholders lists: under Build vars, with where each comes from.';
const RUN_VARS_HINT = 'Run vars: your own placeholders for running only. <code>name = value</code>, one per line; then <code>{name}</code> is replaced by the value '
  + 'in a study\'s job script, its input files and the run settings (launcher, run env, rank wrapper, sbatch options), not in the build: changing one rebuilds nothing. '
  + 'The value may use the build\'s placeholders (<code>{prefix}</code>, a build var) and the run\'s (<code>{run_dir}</code>, <code>{study_dir}</code>, a value of the study). '
  + 'Machine → environment → code: the more specific wins; over a build var of the same name. In the study\'s placeholders list: under Run vars, with where each comes from.';
// (an environment's: the short hints, the long ones folded)
const BUILD_VARS_SHORT = '<code>name = value</code> lines, used as <code>{name}</code>; over the machine\'s (these win)';
const FLAGS_SHORT = 'KIND = flags, one line per kind (c, cxx, fortran, cuda, hip, ld); after the machine\'s';
const RUN_VARS_SHORT = '<code>name = value</code> lines, used as <code>{name}</code> in running only, not in the build; over the machine\'s (these win)';
// How the binaries run (studies): [... .run], layered machine → environment → codes it needs → code → study.
// short: the run vars' hint folded (an environment's)
// The scheduler's choices: a machine's (no what) Slurm or none, scheduler = "slurm" as its file has it kept so
const launcherOptions = (l, what) => [['', what ? 'as set before (default: Slurm)' : 'Slurm job arrays (default)'], ...what ? [['slurm', 'Slurm job arrays']] : [],
  ['shell', 'none: one run after another (a workstation)'], ...!what && l.run_launcher === 'slurm' ? [['slurm', 'Slurm job arrays (as written: the same)']] : []];
export const runFields = (l, what, short) => fld('run vars', 'run_vars', l.run_vars || '', {area: true, ph: 'e.g. ranks_per_gpu = 1\ninput_dir = {root}/inputs',
  ...short ? {hint: RUN_VARS_SHORT, more: RUN_VARS_HINT} : {hint: RUN_VARS_HINT + (what ? ` (these over those ${what})` : '')}})
  + fld('scheduler', 'run_launcher', '', {html: `<select data-f="run_launcher">${launcherOptions(l, what).map(([v, n]) => `<option value="${v}" ${v === (l.run_launcher || '') ? 'selected' : ''}>${n}</option>`).join('')}</select>`, hint: 'how the runs are queued; how each is started is the launcher below'})
  + fld('launcher', 'run_srun', l.run_srun || '', {mono: true, ph: what ? 'as set before (default: srun with Slurm, none without)' : 'srun with Slurm, none without', hint: 'the launch command, {launcher} in the job script (the most specific one wins): e.g. <code>srun --cpu-bind=cores</code>, or <code>mpirun -n {ntasks}</code> ({nodes}, {ntasks}: of the job script\'s #SBATCH lines and, with Slurm, the sbatch options below)'})
  + fld('run env', 'run_env', l.run_env || '', {area: true, ph: 'e.g. export MPICH_GPU_SUPPORT_ENABLED=1', hint: `shell lines before each run (after env.sh of the build${what ? ', and those ' + what : ''})`})
  + fld('rank wrapper', 'run_rank_wrapper', l.run_rank_wrapper || '', {mono: true, ph: 'e.g. ./select_gpu.sh', hint: 'a command between the launcher and the program'})
  + fld('sbatch options', 'run_sbatch', l.run_sbatch || '', {area: true, ph: 'e.g. --account=s1234\n--partition=normal', hint: 'one per line (they add up). In the job script <code>{sbatch:cpus_per_task}</code> is the value of <code>--cpus-per-task</code> here, and so on (a - is a _). <code>--nodes</code>, <code>--ntasks</code>, <code>--ntasks-per-node</code>, <code>--time</code> … count for its <code>{nodes}</code>, <code>{ntasks}</code> and the node-hours where its #SBATCH lines do not set them'})
  + fld('requires', 'run_requires_run_env', l.run_requires_run_env || '', {mono: true, ph: 'e.g. MPICH_GPU_SUPPORT_ENABLED', hint: 'environment variables the run settings must set (checked when a study is planned)'})
  + fld('runs at once', 'run_parallel', l.run_parallel || '', {mono: true, ph: what ? 'as set before (default 1)' : '1', hint: '<span data-paronly hidden>only </span>without a scheduler: how many runs at once on the machine, of all studies (1: one after another, nothing else running beside a timed run). With Slurm, Slurm decides: whole nodes for each job with <code>--exclusive</code> in the sbatch options'});
// Runs at once while Slurm decides: dimmed, not disabled (Save keeps it). A machine's: its own scheduler, an
// environment's else the machine's; a code's: only where it says Slurm (the machine is not known)
export function parallelMarks(ed) {
  const own = ed.querySelector('[data-cpanel="run"] [data-f="run_launcher"]'), machine = app.cfgSel.kind === 'machines';
  for (const s of ed.querySelectorAll('[data-f="run_launcher"]')) {
    const off = (s.value || (machine ? own.value || 'slurm' : '')) === 'slurm', p = s.closest('.fields').querySelector('[data-f="run_parallel"]'), box = p.parentElement;
    for (const x of [box.previousElementSibling, p]) x.classList.toggle('off', off);
    box.querySelector('[data-paronly]').hidden = !off;
  }
}
export const EMPTY_LAYER = {env: '', tunnel: '', targets: '', pre_configure: '', pre_build: '', pre_install: '', pre_test: '', configure: '', build: '', install: '', test: '', test_wrapper: '', test_on_build: false, requires_env: '', build_type: '', wrapper: '', vars: '', needs: ''};
export function wireLayers() {
  document.addEventListener('click', ev => {
    const a = ev.target.closest('[data-lfadd]');
    if (!a) return;
    const sub = a.closest('.fields'), f = sub.querySelector(`.lf[data-lf="${a.dataset.lfadd}"]`);
    f.classList.remove('off');
    for (const x of sub.querySelectorAll(`[data-lfadd="${a.dataset.lfadd}"]`)) x.hidden = true;  // (build type: in two rows)
    const input = f.querySelector('[data-f]');
    bsMode();
    if (input) input.focus();  // (after it: it moves the build type)
  });
  document.addEventListener('click', ev => {
    const a = ev.target.closest('[data-bsadd]');
    if (!a) return;
    const b = a.closest('.bs-dir'), sub = a.closest('.fields');
    const det = a.closest('details.bsys') || sub.querySelector(`:scope > details.bsys[data-sys="${a.dataset.sys}"]`);
    if (a.dataset.bsadd === 'dirs') { a.hidden = true; return bsAddDir(det); }
    const f = (b || det).querySelector(`:scope > .fields > .bsf[data-k="${a.dataset.bsadd}"], :scope > .bs-shared > .fields > .bsf[data-k="${a.dataset.bsadd}"]`);
    det.classList.add('shown'); det.open = true;
    f.classList.remove('off', 'hide'); a.hidden = true;
    const input = f.querySelector('input.bs-add') || f.querySelector('[data-diradd]') || f.querySelector('[data-c]'); if (input) input.focus();
  });

  document.addEventListener('change', ev => {  // (the current state replaces the branch)
    if (ev.target.matches('input[data-f=current]')) syncSource(ev.target.closest('.fields'));
  });

  document.addEventListener('input', ev => {  // (a build environment renamed: its run environment too)
    const b = ev.target.matches('[data-key]') && ev.target.closest('#cfg-envs .sub[data-layer=envs]');
    const r = b && document.querySelector(`#cfg-runenvs .sub[data-envid="${b.dataset.envid}"]`);
    if (!r) return;
    const n = ev.target.value.trim();
    if (subOpen.has(subKey('runenvs', r.dataset.subname))) { subOpen.delete(subKey('runenvs', r.dataset.subname)); subOpen.add(subKey('runenvs', n)); }
    r.dataset.subname = n;
    r.querySelector('.renvname').innerHTML = n ? esc(n) : '<i class="meta">(no name yet)</i>';
    envRenameHelp(b);
  });
  document.addEventListener('input', ev => {
    if (ev.target.closest('#cfg-by') && (ev.target.matches('[data-key]') || ev.target.matches('[data-key2]'))) byMatchAll();
  });
  document.addEventListener('change', ev => {  // (where it is built: the code's, a variant's)
    if (ev.target.closest('#cfg-editor [data-cpanel=where]') || ev.target.closest('#cfg-variants [data-f=machines], #cfg-variants [data-f=envs]')) byMatchAll();
  });
}
