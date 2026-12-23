// How a build's commands come about: each part in its layer's colour, the layers, histories, placeholders; CMake's cache
import {app} from '../app.js';
import {loadCell, renderDetail} from '../builds/detail.js';
import {buildMsgT, cT, tT} from '../lib/names.js';
import {toastError} from '../lib/toast.js';
import {agoT, api, asBtn, esc, pulse, shPath} from '../lib/util.js';
import {BS} from './buildsys.js';
import {cmdPanelRender} from './commands.js';
// How a build's commands come about (render(explain=True), /api/cell's preview.explain, /api/config/explain): each
// command with every part in the colour of the layer it comes from (hover: how that value came about), the layers in
// their order of precedence (and those that do not apply, and why), each value's history, the placeholders.
// o: {code, form: in the code's form (layers scroll to their block; Customise), target: M%E of the build}
const XCOL = ['--a7', '--a4', '--a5', '--a3', '--a6', '--a2', '--a1', '--a13'];
export const xcol = n => n === null || n === undefined ? '--muted' : XCOL[n % XCOL.length];
const MAIN_CMDS = ['configure', 'build', 'install', 'test'];
let xplFilled = false;
// (details kept open across the re-renders of the view: data-keep)
const xOpen = new Set();
export const keepOpen = k => `data-keep="${k}" ${xOpen.has(k) ? 'open' : ''}`;
const xval = (key, v) => v === null || v === undefined ? '(removed)' : key === 'install' || key === 'tests' ? (v ? 'yes' : 'no')
  : Array.isArray(v) ? (v.length ? v.join(' ') : '(empty)') : String(v);
function xlayer(x, n, short) {  // a layer's number in its colour (hover: its name)
  if (n === null || n === undefined) return `<span class="xn" style="--c:var(--muted)" title="the default of build system cmake">default</span>`;
  const l = x.layers[n];
  return `<span class="xn" style="--c:var(${xcol(n)})" title="${esc(l.name + (l.table ? ' — [' + l.table + ']' : ''))}">${n}${short ? '' : ' ' + esc(l.name)}</span>`;
}
function xevent(x, key, e, last) {
  const v = s => `<code>${esc(s)}</code>`, ly = xlayer(x, e.layer, true), why = e.why ? ` <span class="meta">(${esc(e.why)})</span>` : '';
  const old = last ? '' : ' old';
  switch (e.action) {
    case 'default': return `<span class="xev${old}">${v(xval(key, e.value))} ${ly}${why}</span>`;
    case 'set': return `<span class="xev${old}">${v(xval(key, e.value))} ${ly}${why}</span>`;
    case 'same': return `<span class="xev${old}">${v(xval(key, e.value))} again ${ly}${why}</span>`;
    case 'change': return `<span class="xev${old}"><s>${esc(xval(key, e.before))}</s> → ${v(xval(key, e.value))} ${ly} <b class="xchg">changed</b>${why}</span>`;
    case 'unset': return `<span class="xev${old}">${e.before !== null && e.before !== undefined ? `<s>${esc(xval(key, e.before))}</s> ` : ''}removed ${ly}${why}</span>`;
    case 'append': return `<span class="xev">+ ${v(xval(key, e.value))} ${ly}</span>`;
    case 'reset': return `<span class="xev">${e.before && e.before.length ? `<s>${esc(e.before.join(' '))}</s> ` : ''}reset ${ly} <b class="xchg">dropped</b></span>`;
    case 'expand': return `<span class="xev">no option ${ly}${why}</span>`;
    case 'note': return `<span class="xev"><span class="xst" style="--c:var(--warn)">note</span> ${esc(e.why || e.value || '')}</span>`;
    case 'preset': return `<span class="xev${old}">${v(xval(key, e.value))} <span class="xn" style="--c:var(--a14)" title="CMakePresets.json">CMakePresets</span>${why}</span>`;
  }
  return `<span class="xev">${esc(e.action)} ${ly}</span>`;
}
const xhist = (x, key) => {  // (the history of a value, as text: a part's tooltip)
  const v = x.values.find(y => y.key === key);
  if (!v) return '';
  const n = i => i === null || i === undefined ? 'the preset' : `${i} ${x.layers[i].name}`;
  return `${key}:\n` + v.events.map(e => `  ${e.action}${e.before !== null && e.before !== undefined && e.action !== 'append' ? ' ' + xval(key, e.before) + ' →' : ''}`
    + `${e.value !== null && e.value !== undefined ? ' ' + xval(key, e.value) : ''} (${n(e.layer)})${e.why ? ': ' + e.why : ''}`).join('\n');
};
function xref(x, l, o) {  // a layer's table: in the form, scrolls to its block; else opens the config
  if (!l.table) return '';
  const r = l.ref || [];
  const href = r[0] === 'machine' ? `#/config/machines/${encodeURIComponent(r[1])}` : `#/config/codes/${encodeURIComponent(o.code)}`;
  return `<a class="mono xtable" ${o.form && r[0] !== 'machine' ? `data-xref="${esc(JSON.stringify(r))}"` : `href="${href}"`} title="${esc(shPath(l.file))}">[${esc(l.table)}]</a>`;
}
// A command (or a part of one) with each {placeholder} in the colour of where its value comes from (hover: value and
// source), as written or filled in; filled in only where that gives exactly the text the build runs (else that text).
const PH_RE = /(^|[^$])\{((?:[A-Za-z_]\w*|\d+)\.[A-Za-z_]\w*|[A-Za-z_]\w*)\}/g;
function xph(x, tmpl, text) {
  tmpl = String(tmpl || '');
  if (xplFilled) {
    const plain = tmpl.replace(PH_RE, (all, pre, n) => n in x.placeholders ? pre + x.placeholders[n].value : all);
    if (plain.trim() !== String(text || '').trim()) return esc(text || '');
  }
  return esc(tmpl).replace(PH_RE, (all, pre, n) => {
    const p = x.placeholders[n];
    return p ? `${pre}<span class="tk ph"${asBtn()} data-xph="${esc(n)}" style="--c:var(${xcol(p.layer)})" title="${esc(`{${n}} = ${p.value === '' ? '(empty)' : p.value}\n${p.source}\n(click: where it is set, under Placeholders)`)}">${esc(xplFilled ? p.value : `{${n}}`)}</span>` : all;
  });
}
export function explainHtml(x, o = {}) {
  if (!x) return '';
  const cmds = Object.entries(x.commands).filter(([k, c]) => c.template || ['configure', 'build', 'install', 'test'].includes(k));
  const cmdHtml = ([k, c]) => {
    if (!c.template) return `<div class="xcmd"><div class="row"><b>${esc(k)}</b><span class="meta">not run: ${esc(c.why || '')}</span></div></div>`;
    const src = c.source === 'generated' ? `generated (build system ${esc(x.build_system)})` : `written by hand in ${xref(x, x.layers[c.layer], o)} ${xlayer(x, c.layer)}`;
    const body = c.tokens
      ? c.tokens.map(t => `<span class="tk${t.key ? '' : ' fixed'}" style="--c:var(${t.key ? xcol(t.layer) : '--muted'})" title="${esc(t.key ? xhist(x, t.key) : 'build system ' + x.build_system)}">${xph(x, t.template, t.text)}</span>`
          + esc(t.sep ?? (k === 'configure' ? ' \\\n  ' : ' '))).join('')
      : xph(x, c.template, c.text);
    const cust = o.form && c.source === 'generated' && o.target
      ? `<button class="small" data-xcustom="${esc(k)}" title="Copy this generated command (as written, with its placeholders) into the ${esc(k)} field of “on ${esc(tT(o.target))}”, to change it by hand there: for this build only; the others keep the generated one">Write by hand…</button>` : '';
    return `<div class="xcmd"><div class="row"><b>${esc(k)}</b><span class="meta">${src}</span>
      <span style="margin-left:auto" class="row">${cust}<button class="small" data-copy="${esc(c.text)}" title="Copy the command (placeholders filled in)">Copy</button></span></div>
      ${(w => w ? `<div class="meta">${esc(w)}</div>` : '')(c.source === 'generated' ? c.why : (c.why || '').split('; ').slice(1).join('; '))}
      <pre class="xtok">${body}</pre>
      ${c.generated ? `<details class="xgen" ${keepOpen('gen-' + k)}><summary class="meta">instead of the generated one</summary><pre>${esc(c.generated)}</pre></details>` : ''}</div>`;
  };
  const lrow = l => `<tr class="${l.empty ? 'xempty' : ''}"><td>${xlayer(x, l.n, true)}</td><td><b>${esc(l.name)}</b>${l.empty && l.name !== '(no environment)' ? ' <span class="meta">(nothing set)</span>' : ''}<div class="meta">${esc(l.why || '')}</div><div>${xref(x, l, o)}</div></td><td>${(l.decides || []).map(d => `<span class="xdec">${esc(d)}</span>`).join(' ')}</td></tr>`;
  const layers = `<table class="xtab" data-cards="mark"><tr><th></th><th data-l="">layer (a later one wins), why it applies, its table</th><th>decides</th></tr>
    ${x.layers.filter(l => l.name !== '(no environment)').map(lrow).join('')}
    ${x.inactive.map(l => `<tr class="xoff"><td><span class="xn" style="--c:var(--muted)">–</span></td><td><b>${esc(l.name)}</b><div class="meta">${esc(l.why)}</div><div>${xref(x, l, o)}</div></td><td></td></tr>`).join('')}</table>`;
  const values = x.values.length ? `<table class="xtab" data-cards><tr><th>value</th><th>now</th><th data-l="how">how it came about, layer by layer</th></tr>
    ${x.values.map(v => `<tr class="${v.changed ? 'xchanged' : ''}"><td class="mono">${esc(v.key)}</td><td><code class="xfin" style="--c:var(${xcol(v.layer)})">${esc(xval(v.key, v.final))}</code></td>
      <td>${v.events.map((e, i) => xevent(x, v.key, e, i === v.events.length - 1 || ['append', 'reset'].includes(e.action))).join('<span class="xarr">→</span>')}</td></tr>`).join('')}</table>`
    : '<p class="meta">No values of a build system: the commands are as written in the layers.</p>';
  const env = x.environment, enotes = i => ((env || {}).notes || []).filter(n => n.line === i).map(n =>
    `<div class="xenvnote ${n.level}">${n.level === 'warn' ? '⚠ ' : ''}<code>${esc(n.var)}</code>: ${esc(n.note)}</div>`).join('');
  const envWarn = ((env || {}).notes || []).filter(n => n.level === 'warn');
  const envHtml = !env || (!env.lines.length && !env.notes.length) ? '' : `<div class="subhead" id="x-env">Environment <span class="help">env.sh: the env lines of the layers, sourced before every step (each in the colour of its layer); what compilers and build tools read of them, and whether it reaches them in this build</span></div>
    <div class="xenv">${env.lines.map((l, i) => `<div class="xenvl"><div class="row" style="flex-wrap:nowrap;align-items:baseline">${l.of ? `<span class="meta" title="the environment of a code it is built against (id ${esc(l.of)})">${esc(cT(l.of))}</span>` : xlayer(x, l.layer, true)}
      <pre class="xtok" style="flex:1;margin:0"><span class="tk" style="--c:var(${l.of ? '--muted' : xcol(l.layer)})">${xph(x, l.template, l.text)}</span></pre></div>${enotes(i)}</div>`).join('')}${enotes(null)}
    ${env.lines.length ? '<p class="meta">A change of these lines makes the builds stale (their next build runs), but make and ninja do not notice a changed variable: what was compiled before stays as it was. <b>Clean</b> to rebuild everything with it.</p>' : ''}</div>`;
  const ph = Object.entries(x.placeholders);
  const phs = ph.length ? `<table class="xtab" data-cards><tr><th>placeholder</th><th>value</th><th>from</th></tr>${ph.map(([n, p]) => `<tr data-xphrow="${esc(n)}"><td class="mono">{${esc(n)}}</td>
    <td class="mono xwrap">${p.value === '' ? '<span class="meta">(empty)</span>' : esc(p.value)}</td><td>${p.layer !== null && p.layer !== undefined ? xlayer(x, p.layer, true) + ' ' : ''}<span class="meta">${esc(p.source)}</span></td></tr>`).join('')}</table>` : '';
  return `<div class="xpl">
    <div class="row xhead"><span>build system: <b>${esc(x.build_system)}</b> <span class="meta">${x.build_system !== 'custom' ? `— the commands are generated from the ${esc((BS[x.build_system] || {label: x.build_system}).label)} settings of the layers below; one written by hand in a layer replaces the generated one` : '— the commands are as written in the layers (the most specific one wins)'}</span></span>
      <label class="meta" style="margin-left:auto;display:inline-flex;gap:5px;align-items:center"><input type="checkbox" data-xfill ${xplFilled ? 'checked' : ''}>placeholders filled in</label></div>
    ${envWarn.length ? `<div class="banner warn">The environment: ${envWarn.map(n => `<code>${esc(n.var)}</code>`).join(', ')} ${envWarn.length > 1 ? 'do' : 'does'} not reach the build as written: see <a${asBtn()} data-xenv>Environment</a> below.</div>` : ''}
    ${cmds.filter(([k]) => MAIN_CMDS.includes(k)).map(cmdHtml).join('')}
    ${(more => more.length ? `<details class="xmore" ${keepOpen('more')}><summary class="meta">${more.length} more: ${more.map(([k]) => esc(k)).join(', ')}</summary>${more.map(cmdHtml).join('')}</details>` : '')(cmds.filter(([k]) => !MAIN_CMDS.includes(k)))}
    ${envHtml}
    <div class="subhead">Order of precedence <span class="help">the layers of this build, least specific first: a later one wins; the colour of each part above is that of its layer</span></div>${layers}
    <div class="subhead">How each value came about <span class="help">set, changed, appended, reset or removed, layer by layer; earlier values struck through</span></div>${values}
    ${phs ? `<div class="subhead">Placeholders <span class="help">their values for this build and where they come from</span></div>${phs}` : ''}
    ${xprojectHtml(x)}${xcacheHtml(x, o)}</div>`;
}
// what the project's clone says (scan_cmake): the defaults of install and tests come from it, presets from it
function xprojectHtml(x) {
  const p = x.project;
  if (!p) return '';
  const at = a => a.length ? a.map(f => `<code>${esc(f)}</code>`).join(' ') : '<span class="meta">none</span>';
  if (p.facts) return `<div class="subhead">The project <span class="help">what its local clone has (<span class="mono">${esc(shPath(p.path))}</span>, the working tree): the defaults of the steps come from it</span></div>
    ${!p.found ? `<p class="cellerr">Not found there (${esc(x.build_system)}).</p>` : ''}
    ${p.facts.length ? `<table class="xtab" data-cards>${p.facts.map(([k, v]) => `<tr><td>${esc(k)}</td><td class="xwrap">${esc(v)}</td></tr>`).join('')}</table>` : ''}
    ${p.error ? `<div class="cellerr">${esc(buildMsgT(p.error))}</div>` : ''}`;
  return `<div class="subhead">The project <span class="help">what its local clone declares (<span class="mono">${esc(shPath(p.path))}</span>, the working tree): the defaults of install and tests come from it</span></div>
    ${!p.found ? '<p class="cellerr">No CMakeLists.txt there.</p>' : `<table class="xtab" data-cards>
      <tr><td>CMake files</td><td>${p.files} (tracked), ${p.options} options declared (offered in the form's CMake fields)</td></tr>
      <tr><td>install() rules</td><td>${at(p.install)}</td></tr><tr><td>tests</td><td>${at(p.tests)}</td></tr>
      <tr><td>configure presets</td><td>${p.presets.length ? p.presets.map(n => `<code>${esc(n)}</code>`).join(' ') : '<span class="meta">none (CMakePresets.json)</span>'}${p.user_presets.length ? ` <span class="meta">· in CMakeUserPresets.json, not in a checkout: ${p.user_presets.map(esc).join(', ')}</span>` : ''}</td></tr></table>`}
    ${p.error ? `<div class="cellerr">${esc(buildMsgT(p.error))}</div>` : ''}`;
}
// what CMake made of the -D of the configure command (its cache in the build directory, after the last configure)
let xCacheAll = false, xCacheFilter = '';
const XSTATE = {same: ['as asked', '--ok'], differs: ['differs', '--warn'], undeclared: ['not declared', '--err'], missing: ['not in the cache', '--muted'], shell: ['from the shell', '--muted']};
// (what a state that is not as asked means, and what to do: the popover of its name)
const XSTATE_HELP = {
  differs: ['CMake ended up with another value than the configure command asked for.',
    'Either the project sets it itself (<code>set(… FORCE)</code>, or a toolchain file), and then your value is overridden every time; or the cache is older than the command: it was written by an earlier configure, and the next one updates it. Build again (a changed configure command configures again) and Read again; if it still differs, it is the project.'],
  undeclared: ['The project never declares this option: no <code>option()</code> or <code>set(… CACHE …)</code> for it.',
    'CMake keeps the value (type UNINITIALIZED), but nothing reads it: probably misspelt, or not (or no longer) an option of this version of the project. Compare the name with the options under <i>The project</i>.'],
  missing: ['The cache has no entry for it at all.',
    'The cache was written by an earlier configure, before this option was in the command. The next configure adds it: build again, then Read again.']};
function xcPopHtml(r) {
  const [what, more] = XSTATE_HELP[r.state] || ['', ''];
  return `<div class="row" style="gap:8px"><b class="mono">${esc(r.name)}</b><span class="xst" style="--c:var(${XSTATE[r.state][1]})">${XSTATE[r.state][0]}</span></div>
    <table><tr><th>asked</th><td>${esc(r.asked)}</td></tr><tr><th>in the cache</th><td>${r.cached === null ? '<span class="meta">(none)</span>' : esc(r.cached)}${r.type ? ` <span class="meta">${esc(r.type)}</span>` : ''}</td></tr></table>
    <p>${what}</p><p class="meta">${more}</p>`;
}
function xcacheHtml(x, o) {
  const c = x.cache, read = o.cell ? `<button class="small" data-xcache title="Read CMakeCache.txt in the build directory on the machine now">${c ? 'Read again' : 'Read it'}</button>` : '';
  if (!c) return x.build_system === 'cmake' || (o.cell && x.build_system === 'custom') ? `<div class="subhead">CMake's cache <span class="help">what CMake made of the options: read after every configure</span>${read}</div><p class="meta">Not read yet (no configure of this build since${o.cell ? ', or read it now' : ''}).</p>` : '';
  const bad = c.compare.filter(r => r.state !== 'same' && r.state !== 'shell');
  const rows = c.compare.map(r => `<tr><td class="mono">${esc(r.name)}</td><td class="mono xwrap">${esc(r.asked)}</td><td class="mono xwrap">${r.cached === null ? '' : esc(r.cached)}${r.type ? ` <span class="meta">${esc(r.type)}</span>` : ''}</td>
    <td>${XSTATE_HELP[r.state] ? `<button class="xcbad xst" style="--c:var(${XSTATE[r.state][1]})" data-xcpop="${esc(xcPopHtml(r))}" title="What it means">${XSTATE[r.state][0]}</button>` : `<span class="xst" style="--c:var(${XSTATE[r.state][1]})">${XSTATE[r.state][0]}</span>`}${r.why ? `<div class="meta">${esc(r.why)}</div>` : ''}</td></tr>`).join('');
  const f = xCacheFilter.toLowerCase();
  const ents = c.entries.filter(e => (xCacheAll || !e.advanced) && (!f || (e.name + ' ' + e.help + ' ' + e.value).toLowerCase().includes(f)));
  return `<div class="subhead">CMake's cache <span class="help">what CMake made of the options of the configure command (its -D and its preset), as its CMakeCache.txt says (after ${c.build ? `build ${c.build}'s configure` : 'the last configure'}, read ${agoT(c.at)}; the commands above may be newer)</span>${read}</div>
    ${bad.length ? `<p class="cellerr">${bad.length} not as asked: ${bad.map(r => `<button class="xcbad mono" data-xcpop="${esc(xcPopHtml(r))}" title="What it means">${esc(r.name)}</button>`).join(', ')}</p>` : ''}
    <table class="xtab" data-cards><tr><th>option</th><th>asked</th><th>in the cache</th><th></th></tr>${rows}</table>
    <details class="xcacheall" ${keepOpen('cache')}><summary class="meta">all ${c.entries.length} entries of the cache</summary>
      <div class="row" style="margin:6px 0"><input type="text" id="xc-filter" data-xcfilter placeholder="filter: name, value or help" value="${esc(xCacheFilter)}" style="flex:1">
        <label class="meta"><input type="checkbox" data-xcadv ${xCacheAll ? 'checked' : ''}>also advanced ones</label></div>
      <table class="xtab" data-cards><tr><th>name</th><th>value</th><th>type</th><th>help</th></tr>${ents.slice(0, 400).map(e => `<tr><td class="mono">${esc(e.name)}${e.advanced ? ' <span class="meta">adv.</span>' : ''}</td><td class="mono xwrap">${esc(e.value)}</td><td class="meta">${esc(e.type)}</td><td class="meta">${esc(e.help)}</td></tr>`).join('')}</table>
      ${ents.length > 400 ? `<p class="meta">${ents.length - 400} more: filter</p>` : ''}</details>`;
}
let xcPopWas = null;  // (what the popover showed when the click began: a click on its own button closes it, light dismiss did)
export function wireExplain() {
  document.addEventListener('toggle', ev => { const k = ev.target.dataset && ev.target.dataset.keep; if (k) ev.target.open ? xOpen.add(k) : xOpen.delete(k); }, true);  // (the commands with the placeholders filled in, or as written)

  document.addEventListener('input', ev => {
    if (!ev.target.matches('[data-xcfilter]')) return;
    xCacheFilter = ev.target.value;
    const det = ev.target.closest('details'), pos = ev.target.selectionStart;
    if (ev.target.closest('#detail')) renderDetail(); else cmdPanelRender();
    const n = document.querySelector('[data-xcfilter]'); if (n) { n.focus(); n.setSelectionRange(pos, pos); }
  });

  document.addEventListener('pointerdown', ev => { const p = document.getElementById('xc-pop'); xcPopWas = p && p.matches(':popover-open') ? p.dataset.for : null; }, true);
  document.addEventListener('click', ev => {  // (a cache entry not as asked: what it means, in a popover beside it)
    const b = ev.target.closest('[data-xcpop]');
    if (!b) return;
    if (xcPopWas === b.dataset.xcpop) { xcPopWas = null; const p = document.getElementById('xc-pop'); if (p.matches(':popover-open')) p.hidePopover(); return; }
    let pop = document.getElementById('xc-pop');
    if (!pop) { pop = document.createElement('div'); pop.id = 'xc-pop'; pop.className = 'xcpop'; pop.setAttribute('popover', 'auto'); document.body.append(pop); }
    pop.innerHTML = b.dataset.xcpop; pop.dataset.for = b.dataset.xcpop;
    pop.style.left = '0px'; pop.style.top = '0px';
    pop.showPopover();
    const r = b.getBoundingClientRect(), w = pop.offsetWidth, h = pop.offsetHeight;
    pop.style.left = Math.max(12, Math.min(r.left, innerWidth - w - 12)) + 'px';
    pop.style.top = (r.bottom + 6 + h > innerHeight - 12 ? Math.max(12, r.top - 6 - h) : r.bottom + 6) + 'px';
  });
  document.addEventListener('scroll', () => { const p = document.getElementById('xc-pop'); if (p && p.matches(':popover-open')) p.hidePopover(); }, true);
  document.addEventListener('click', async ev => {
    const b = ev.target.closest('[data-xcache]');
    if (!b) return;
    pulse(b, true);
    try { await api('/api/cmake-cache', {code: app.sel.code, machine: app.sel.machine, variant: app.sel.variant}); await loadCell(); }
    catch (e) { toastError(e); } finally { pulse(b, false); }
  });
  document.addEventListener('change', ev => {
    if (ev.target.matches('[data-xcadv]')) { xCacheAll = ev.target.checked; if (ev.target.closest('#detail')) renderDetail(); else cmdPanelRender(); }
  });
  document.addEventListener('change', ev => {
    if (!ev.target.matches('[data-xfill]')) return;
    xplFilled = ev.target.checked;
    if (ev.target.closest('#detail')) renderDetail(); else cmdPanelRender();
  });
}
