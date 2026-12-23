// A study's Verify tab: its job scripts on the machines, with what is built: on a login node, in the run's
// uenv, the run environment loaded, every program of a {launcher} line found and ldd run on it (every library
// found?); remembered per machine, code and build until the job script, environment or build changes. Run…, Try…
// and Run again ask first while a machine is not verified (verifyGate)
import {app} from '../app.js';
import {errHtml} from '../form/fields.js';
import {isFailed, placeholder} from '../lib/load.js';
import {buildMsgT, buildT, cT, instT, mT, msgT, specWord, tT, targetHtml} from '../lib/names.js';
import {toast, toastError} from '../lib/toast.js';
import {$, agoT, api, apiKept, asBtn, cls, esc, shPath} from '../lib/util.js';
import {openDialog} from '../lib/widgets.js';
import {connLost, outage} from '../live.js';
import {go, view} from '../nav.js';
import {showRunTab} from './events.js';
import {guideHtml} from './guide.js';
import {studyTitle, worked} from './study.js';
import {renderRun} from './view.js';
const VERIFY_TIP = {verified: 'verified: the environment loads, the programs are there, ldd finds every library (click: what ran)',
  failed: 'the last check failed (click: why)', outdated: 'verified, but the job script, the environment or the build changed since: verify again (click: the last check)',
  'not verified': 'never verified on this machine (with this build)', checking: 'being checked on the machine now',
  disconnected: 'the machine is not connected: nothing is checked there (click: why, how to connect it)'};
const checking = {};  // {study: what is being verified of it (runVerify.busy)}: there again on coming back to it
const shownVerify = () => app.runVerify && app.runVerify.name === app.runSel ? app.runVerify : null;
const verifyUnits = () => (v => v && v.data && !isFailed(v.data) ? v.data.units : [])(shownVerify());
export const verifyKnown = () => (v => v ? v.data : null)(shownVerify());  // (the Overview's line: null, not known yet; {failed}; {units})
function verifyOf(name) {  // (the study's, made when another's was there)
  if (!app.runVerify || app.runVerify.name !== name) app.runVerify = {name, data: null, busy: checking[name] = checking[name] || new Set(), seq: 0};
  return app.runVerify;
}
export async function loadVerify(render = true, now = false) {
  const name = app.runSel, v = verifyOf(name), n = ++v.seq;
  const late = () => app.runSel !== name || app.runVerify !== v || v.seq !== n;  // (another study meanwhile, or asked anew, or verified)
  let data, r = {};
  try { r = await apiKept(`/api/study/${encodeURIComponent(name)}/verify`, {now}); data = r.data || v.data; }  // (none known yet: told when it is)
  catch (e) {
    if (late()) return;
    if (connLost(e)) { outage(e); return; }  // (no answer, signed out: the banner under the header; what was shown stays)
    data = {failed: e};  // (the tab says so, with Retry: lib/load.js)
  }
  if (late()) return;
  worked('verify', r);
  v.data = data;
  if (render) verifyDraw(name);
}
// What shows a study's verification, drawn anew: the tab, where it is open, else its label only (what is typed elsewhere stays)
function verifyDraw(name) {
  if (app.runSel !== name || app.runNew) return;
  if (app.runTab === 'verify') return renderRun();
  const t = $('#run-view [data-rtab="verify"]');
  if (t) t.innerHTML = verifyTabLabel();
}
export function verifyTabLabel() {
  const v = (x => x && !isFailed(x.data) && x.data)(shownVerify());
  const bad = v ? v.units.filter(u => u.state !== 'verified').length : 0;
  return v && v.units.length ? (bad ? `Verify <span class="badge s-not-verified" title="${bad} not verified (or changed since)">${bad}</span>` : 'Verify ✓') : 'Verify';
}
const verifyUnit = u => [u.target, u.instance, u.code, ...(u.step ? [u.step] : [])];  // (its key, also in the API; code null: a run group)
const verifyKey = u => verifyUnit(u).join('\u0000');
const verifyBusy = (v, u) => v.busy.has('all') || v.busy.has(verifyKey(u));
const verifyShown = (u, busy) => busy ? 'checking' : u.offline ? 'disconnected' : u.state;  // (the state column)
async function doVerify(units) {  // (units: [verifyUnit]; none: all)
  const name = app.runSel, title = studyTitle(), key = units && units.length === 1 ? units[0].join('\u0000') : 'all';
  const here = () => view === 'run' && app.runSel === name, of = () => here() ? '' : `${title}: `;  // (gone elsewhere meanwhile: whose it is)
  const {busy} = verifyOf(name);
  busy.add(key); verifyDraw(name);
  try {
    const data = await api(`/api/study/${encodeURIComponent(name)}/verify`, units ? {units} : {});
    if (app.runVerify.name === name) { app.runVerify.data = data; app.runVerify.seq++; }  // (a state asked for before: late)
    const asked = data.units.filter(u => !units || units.some(x => x.join('\u0000') === verifyKey(u)));
    const off = asked.filter(u => u.offline), bad = asked.filter(u => !u.offline && u.state !== 'verified');
    toast(of() + [off.length ? `${[...new Set(off.map(u => tT(u.target)))].join(', ')}: disconnected` : '', bad.length ? `${bad.length} failed` : '',
           !off.length && !bad.length ? (asked.length > 1 ? `Verified on all ${asked.length}` : 'Verified') : ''].filter(x => x).join('; ')
          + ((off.length || bad.length) && here() ? ' (click the state for why)' : ''), off.length || bad.length ? 6000 : 3000);
  } catch (e) { toastError(e, of()); }
  finally { busy.delete(key); verifyDraw(name); }
}
// a program: as the user wrote it, its line of the job script
const wordHtml = p => `<span class="mono">${esc(p.word)}</span>`;
const lineHtml = p => p.line && p.in ? `<span class="meta">${p.in === 'setup' ? 'setup' : 'step script'}, line ${p.line}${p.text ? `: <code>${esc(p.text)}</code>` : ''}</span>` : p.line ? `<span class="meta">line ${p.line}${p.text ? `: <code>${esc(p.text)}</code>` : ''}</span>` : '';
const whyHtml = p => p.why ? ` <span class="${p.bad ? 'cellerr' : 'meta'}" title="${esc(msgT(p.why))}">(${p.bad ? 'no program to check' : 'not checked'})</span>` : '';
const whyT = p => msgT((p.why || '').replace(`: ${p.path}`, ''));  // (its path is there already)
const libsHtml = p => `${(p.missing || []).length ? `<div class="cellerr">not found: ${p.missing.map(x => `<code>${esc(x)}</code>`).join(', ')}</div>` : ''}${p.error ? `<div class="cellerr">${esc(p.error)}</div>` : ''}`;
const verifyPre = t => t ? `<pre class="log" style="max-height:40vh;overflow:auto;white-space:pre-wrap;margin:4px 0">${esc(t)}</pre>` : '';
function verifyResultHtml(r) {  // (the modal: all of a check, what ran first)
  const env = r.env || {};
  return `${r.error ? `<div class="banner err">${esc(buildMsgT(r.error))}</div>` : ''}
    ${r.commands ? `<h5 style="margin:10px 0 2px">What ran</h5>${verifyPre(r.commands)}` : ''}
    ${r.env ? `<h5 style="margin:10px 0 2px">The run environment</h5><div>${env.ok ? '✓ it loads' : `<span class="cellerr">✗ ${env.unset && env.unset.length ? `not set: ${esc(env.unset.join(', '))} (requires_run_env)` : 'it failed'}</span>`}${r.uenv ? ` <span class="meta">(in <code>${esc(r.uenv)}</code>)</span>` : ''}</div>
      ${env.text ? `<div class="meta">what loading it printed:</div>${verifyPre(env.text)}` : ''}` : ''}
    ${r.launcher ? `<h5 style="margin:10px 0 2px">The launcher</h5><div>${r.launcher.ok ? `✓ <code>${esc(r.launcher.command)}</code> <span class="meta">${esc(shPath(r.launcher.path))}</span>`
      : r.launcher.ok === false ? `<span class="cellerr">✗ <code>${esc(r.launcher.command)}</code> is not found in the run environment</span>` : `– <code>${esc(r.launcher.command)}</code> <span class="meta">not checked (the run environment failed)</span>`}</div>` : ''}
    ${r.slurm ? `<h5 style="margin:10px 0 2px">Slurm (sbatch --test-only)</h5><div>${r.slurm.ok ? '✓' : '<span class="cellerr">✗</span>'} ${esc(r.slurm.summary)}</div>${verifyPre(r.slurm.text)}` : ''}
    ${(r.changed || []).length ? `<h5 style="margin:10px 0 2px">⚠ The environment since the build</h5>${r.changed.map(e => `<div style="margin-top:4px"><b class="mono">${esc(buildT(e.build))}</b>
      ${e.error ? `<span class="cellerr">${esc(buildMsgT(e.error))}</span>` : `<span class="meta">changed since build ${esc(String(e.id || ''))} (a module, the uenv, the compiler …: it may not run as built; build it again)</span>`}
      ${(e.missing || []).length ? `<div class="cellerr">not set: ${esc(e.missing.join(', '))} (requires_env)</div>` : ''}${(e.diff || []).length ? verifyPre(e.diff.join('\n')) : ''}</div>`).join('')}` : ''}
    ${(r.programs || []).length ? '<h5 style="margin:10px 0 2px">The programs</h5>' : ''}
    ${(r.programs || []).map(p => `<div style="margin-top:6px">${p.ok ? '✓' : p.ok === null ? '–' : '<span class="cellerr">✗</span>'} ${p.n > 1 ? `${wordHtml(p)} <span class="meta">${p.n} programs (by the values of the points)${p.failed.length ? '' : ', the first:'}</span>`
      : p.line ? wordHtml(p) : ''} ${lineHtml(p)}${p.path && !(p.n > 1 && p.failed.length) ? ` <span class="mono">${esc(shPath(p.path))}</span>` : p.line ? '' : ` ${wordHtml(p)}`}
      ${p.why && !(p.n > 1) ? `<span class="${p.ok === null ? 'meta' : 'cellerr'}">${esc(p.line ? whyT(p) : msgT(p.why))}</span>` : ''}${p.static ? ' <span class="meta">(static, or not a dynamic executable: no libraries to find)</span>' : ''}${p.script ? ` <span class="meta">(a script: <code>${esc(p.script)}</code>)</span>` : ''}
      ${p.n > 1 ? p.failed.map(x => `<div><span class="cellerr">✗</span> <span class="mono">${esc(x.path ? shPath(x.path) : p.word)}</span> <span class="cellerr">${esc(whyT(x))}</span>${libsHtml(x)}</div>`).join('') : libsHtml(p)}
      ${(p.node_only || []).length ? `<div class="meta">not found on the login node (often only on compute nodes: the GPU driver, the network): ${p.node_only.map(x => `<code>${esc(x)}</code>`).join(', ')}</div>` : ''}
      ${p.ldd ? verifyPre(p.ldd) : ''}</div>`).join('')}`;
}
// the check by hand: what to type in a shell there (open if it failed); of a check of before, none: Verify again; the machine not
// connected: the last check's, with when
function guideSecHtml(u, last) {
  const r = u.result || {};
  if (!r.guide) return r.env ? '<h5 style="margin:10px 0 2px">In a shell there</h5><p class="meta">Verify again to have the commands.</p>' : '';
  return `<details class="guidesec"${r.ok ? '' : ' open'}><summary><h5 style="display:inline-block;margin:10px 0 2px">In a shell there</h5> <span class="meta">the check by hand${last && u.at ? `, as the last check had it (${agoT(u.at)})` : ''}</span></summary>
    <p class="meta" style="margin:2px 0">Its env.sh and job.sh are those Verify left on the machine (in the study's directory there, <code>verify/</code>); gone (a scratch emptied): Verify writes them anew.</p>${guideHtml(r.guide)}</details>`;
}
// what of the study a unit is: CODE:VARIANT, of a run group its builds
const whatT = u => u.code ? buildT(`${u.code}:${u.instance}`) : `${u.label}: ${instT(u.instance)}`;
function verifyShow(u) {  // (a state clicked: all of it, in a modal)
  const st = verifyShown(u, false), m = u.target.split('%')[0], o = u.offline;
  const last = u.at ? `<span class="meta">checked ${agoT(u.at)}</span>` : '';
  const body = o ? `<p>${esc(mT(m))} is not connected (${esc(o.state)}): nothing is checked there until it is.${u.at ? ` The last check there (${agoT(u.at)}): <span class="badge ${cls(u.state)}">${esc(u.state)}</span>.` : ''}</p>
      ${o.error ? `<h5 style="margin:10px 0 2px">The error</h5>${verifyPre(o.error)}` : ''}
      <p>Connect it: the page's connections (the machine, Connect), or in a terminal <code>shipyard connect ${esc(specWord('machines', m))}</code>${o.hint ? `; a host that asks for a password or MFA: <code>${esc(o.hint)}</code>` : ''}. Then Verify.</p>${guideSecHtml(u, true)}`
    : u.result ? `${u.state === 'outdated' ? '<p class="meta">The job script, the environment or the build changed since this check: Verify again.</p>' : ''}${verifyResultHtml(u.result)}${guideSecHtml(u)}`
    : `<p>${esc(VERIFY_TIP[u.state] || '')}${u.not_built.length ? ` It is not built yet (${esc(u.not_built.map(buildT).join(', '))}): build it first (tab Builds).` : ''}</p>
      ${u.programs.length ? `<div>What it would check${u.script ? ` (of <code>${esc(u.script)}</code>)` : ''}:</div>${u.programs.map(p => `<div style="margin-top:4px">${wordHtml(p)}${p.n > 1 ? ` <span class="meta">${p.n} programs (by the values of the points)</span>` : ''} ${lineHtml(p)}${p.why ? ` <span class="${p.bad ? 'cellerr' : 'meta'}">${p.bad ? '' : 'not checked: '}${esc(msgT(p.why))}</span>` : ''}</div>`).join('')}` : `<p class="cellerr">${esc(msgT(u.problem || 'no program found').replace(/\*([^*]+)\*/g, '$1'))}</p>`}`;
  openDialog(`<form method="dialog"><h4>${targetHtml(u.target)} <span class="mono meta">${esc(whatT(u))}</span> <span class="badge ${cls(st)}">${esc(st)}</span> ${last}</h4>
    <div style="max-height:70vh;overflow:auto">${body}</div>
    <div class="row" style="justify-content:flex-end;margin-top:12px"><button value="close" class="primary">Close</button></div></form>`, {cls: 'ask wide'});
}
export function verifyHtml(d) {
  const v = shownVerify();
  const ph = placeholder(v && v.data, {isEmpty: x => !x.units.length, empty: 'No runs to verify (none without problems).', retry: 'verify'});
  if (ph) return ph;
  const us = v.data.units, multi = (d.codes || []).length > 1, steps = us.some(u => u.step);  // (a study of data points: each step script's)
  const ofUnit = (u, p) => p.in === 'setup' ? 'the setup' : u.step ? `step ${u.step}` : u.script || 'the job script';
  const busyAll = v.busy.has('all');
  return `<div class="row" style="padding:10px 12px"><span class="meta">${steps ? "Each machine's step scripts, each as an attempt runs it (its setup first), with what is built:" : "Each machine's job script, with what is built:"} on a login node (in the run's uenv, if it has one), the build's env.sh and the run environment are loaded,
      the variables it must set checked, the launcher (<code>srun</code>, <code>mpirun</code> …) and every program of a line with <code>{launcher}</code> (what it goes through, e.g. <code>numactl</code>, a profiler, a wrapper script, and the program; as each point's runs get it), or of one that begins with <code>{prefix}/…</code>, found and <code>ldd</code> run on it;
      Slurm asked whether it accepts the job array (<code>sbatch --test-only</code>), and each build's environment compared with the one it was built with (a change: a warning).
      Remembered until the ${steps ? 'step script' : 'job script'}, the environment or the build changes; ${steps ? 'Run…' : 'Run… and Try…'} ask${steps ? 's' : ''} first while a machine is not verified. Click a state for all of it.</span>
    <button data-verify="all" class="primary${busyAll ? ' busy' : ''}" style="margin-left:auto" ${busyAll ? 'disabled' : ''} title="Verify on every machine (with what is built there)">Verify${us.length > 1 ? ` all ${us.length}` : ''}</button></div>
    <table class="runs" data-cards="line"><tr><th>target</th>${multi ? '<th>code</th>' : ''}<th>build</th>${steps ? '<th>step</th>' : ''}<th>programs</th><th>state</th><th>checked</th><th></th></tr>
    ${us.map((u, i) => {
      const busy = verifyBusy(v, u), st = verifyShown(u, busy);
      return `<tr><td>${targetHtml(u.target)}</td>${multi ? `<td${u.code ? ' class="mono"' : ''}>${esc(u.code ? cT(u.code) : u.label)}</td>` : ''}<td class="mono">${esc(instT(u.instance))}${u.not_built.length ? ` <span class="meta" title="Build it first (tab Builds): nothing to verify before">(not built)</span>` : ''}</td>${steps ? `<td class="mono">${esc(u.step || '')}</td>` : ''}
        <td class="mono">${u.programs.map(p => `<span title="${esc(`${ofUnit(u, p)}, line ${p.line}${p.text ? ': ' + p.text : ''}`)}">${esc(p.word)}</span>${p.n > 1 ? ` <span class="meta" title="by the values of the points">(${p.n} programs)</span>` : ''}${whyHtml(p)}`).join('<br>') || `<span class="cellerr">${u.problem ? errHtml(u.problem) : 'none found'}</span>`}</td>
        <td>${busy ? `<span class="badge ${cls(st)}" title="${esc(VERIFY_TIP.checking)}">checking …</span>` : `<a${asBtn()} data-vshow="${i}" style="cursor:pointer" title="${esc(VERIFY_TIP[st] || '')}"><span class="badge ${cls(st)}">${esc(st)}</span>${u.result && u.result.warnings && !u.offline ? ` <span class="badge s-not-verified" title="${u.result.warnings} warning(s): click">⚠ ${u.result.warnings}</span>` : ''}</a>`}</td>
        <td class="meta" data-sort="${u.at || 0}">${agoT(u.at)}</td>
        <td><button class="small${busy ? ' busy' : ''}" data-verify="${i}" ${busy ? 'disabled' : ''} title="Verify on ${esc(tT(u.target))}${us.filter(x => x.target === u.target).length > 1 ? ` (${esc(whatT(u))})` : ''} only">Verify</button></td></tr>`;
    }).join('')}</table>`;
}
// (before runs go in: true to go on; the machines not verified: ask. name: another study than the one open, Activity's Try again:
// Verify first goes to its tab Verify)
export async function verifyGate(on, name = app.runSel) {
  const mine = name === app.runSel, still = () => !mine || app.runSel === name;  // (another study chosen meanwhile: not its runs)
  let st;
  try { st = await api(`/api/study/${encodeURIComponent(name)}/verify` + (on && on.length ? '?on=' + encodeURIComponent(on.join(',')) : '')); }
  catch (e) { return still(); }  // (no answer: no reason to stop)
  if (!still()) return false;
  const bad = st.units.filter(u => u.state !== 'verified');
  if (!bad.length) return true;
  const said = await new Promise(res => {
    const dl = openDialog(`<form method="dialog"><h4>Not verified</h4>
      <p>The ${bad.some(u => u.step) ? 'step scripts are' : 'job script is'} not verified on ${bad.length === 1 ? 'this machine' : `these ${bad.length}`} (tab Verify: the run environment loads, the programs are there, <code>ldd</code> finds their libraries):</p>
      <ul>${bad.map(u => `<li><b>${targetHtml(u.target)}</b> <span class="mono">${esc(new Set(st.units.map(x => x.code)).size > 1 ? whatT(u) : instT(u.instance))}${u.step ? ` · step ${esc(u.step)}` : ''}</span>: <span class="badge ${cls(u.state)}">${esc(u.state)}</span>${u.not_built.length ? ' <span class="meta">(not built yet: it is built first; verify once it is)</span>' : ''}</li>`).join('')}</ul>
      <div class="row" style="justify-content:flex-end;margin-top:14px"><button value="no">Cancel</button><button value="anyway">${bad.some(u => u.step) ? 'Run' : 'Run'} anyway</button><button value="verify" class="primary">Verify first</button></div></form>`);
    dl.addEventListener('close', () => res(dl.returnValue));
  });
  if (!still()) return false;
  if (said === 'verify' && !mine) go({view: 'runs', study: name, tab: 'verify'});
  else if (said === 'verify' && await showRunTab('verify') && app.runSel === name) {
    const units = bad.filter(u => !u.not_built.length).map(verifyUnit);
    if (units.length) doVerify(units);
  }
  return said === 'anyway';
}
export function wireVerify() {
  $('#run-view').addEventListener('click', ev => {
    const sh = ev.target.closest('[data-vshow]');
    if (sh) return verifyShow(verifyUnits()[+sh.dataset.vshow]);
    const b = ev.target.closest('[data-verify]');
    if (!b) return;
    const u = b.dataset.verify === 'all' ? null : verifyUnits()[+b.dataset.verify];  // (by its row: a key with \u0000 does not survive an attribute)
    if (b.dataset.verify === 'all' || u) doVerify(u ? [verifyUnit(u)] : null);
  });
}
