// The Data selector: which of the study's runs Results, Post-process and Plot take: the current ones, the latest of each
// point, those of some Tries and Runs or versions, all; with conditions; as it is or saved under a name. One choice for the
// three tabs, kept per study while the page is open (app.dataOf), in the URL (?data=): the text of a selection
// (lib/selection.js), or the name of a saved one
import {app} from '../app.js';
import {tT} from '../lib/names.js';
import {paint} from '../lib/paint.js';
import {NUMBERED, isSpec, parseSel, rangesOf, selText} from '../lib/selection.js';
import {toastError} from '../lib/toast.js';
import {$, api, apiKept, closeBtn, esc, itemsHtml} from '../lib/util.js';
import {dropHtml, openDialog} from '../lib/widgets.js';
import {syncRoute} from '../nav.js';
import {plotChosen} from '../plot/data.js';
import {loadPlotData} from '../plot/tab.js';
import {batchLabel} from './chips.js';
import {loadPostPreview} from './post.js';
import {isPoints} from '../points/facts.js';
import {pointsNow} from '../points/grid.js';
import {RUN_ENDED, worked} from './study.js';
import {pointsOf, renderRun} from './view.js';
export const dataNow = () => app.dataOf[app.runSel] || 'current';
export const isCurrent = () => dataNow() === 'current';
const USES = [['current', 'Current', 'what the study is now: the runs that count, as results.csv has them'], ['latest', 'Latest per point', 'of each point on each machine its newest completed run, of any version, also one that does not count'],
  ['batches', 'Tries and Runs…', 'the runs of those ticked'], ['versions', 'Versions…', 'the runs the study ran with those of its versions (each save is one: History)'], ['all', 'All', 'every run that ended, also one outdated, failed, or that does not count']];
// of a study of data points: its attempts
const PT_USES = [['current', 'Current', 'what the study is now: of each repeat the attempt that counts, as results.csv has them'], ['latest', 'Latest per repeat', 'of each repeat its newest completed attempt, of any version, also one that does not count'],
  ['collects', 'Runs…', 'the attempts of those ticked'], ['versions', 'Versions…', 'the attempts the study ran with those of its versions (each save is one: History)'], ['all', 'All', 'every attempt that ended, also one outdated, failed, or that does not count']];
const FILTERS = {state: 'state', submitted_as: 'try or run', current: 'current', machine: 'machine', batch: 'batch', version: 'version', warmup: 'warm-up', at: 'day'};
const SAID = {yes: 'yes (as it would run now)', '': '(none)', try: 'Try', run: 'Run'};
const byValue = new Intl.Collator(undefined, {numeric: true});  // (numbers in their order; batches, versions, days: the newest first)
let adding = null;  // (a condition begun, nothing ticked yet: {study, name})
// What is chosen: {name: of a saved one, or null, sel: the selection (null: it does not read, or is not there)}
function chosenNow(d) {
  const t = dataNow(), name = isSpec(t) ? null : t, saved = name && (d.selections || []).find(x => x.name === name);
  try { return {name, sel: name && !saved ? null : parseSel(name ? saved.data : t)}; } catch { return {name, sel: null}; }
}
const asText = v => typeof v === 'boolean' ? (v ? '1' : '0') : Array.isArray(v) ? v.map(asText).join('x') : String(v);  // (as the server's value_text)
const versionOf = (d, x) => (d.versions && x.settings != null && d.versions.ids[x.settings]) || null;
// {a name a condition can have: {each value of it in the study's ended runs: how many runs}}: the columns, then the values of their points
function valuesNow(d) {
  if (isPoints(d)) return ptValues(d, pointsNow());
  const of = {}, kind = new Map((d.batches || []).map(b => [b.id, b.kind]));
  for (const r of [...d.runs, ...(d.gone || [])].filter(x => x.run && RUN_ENDED.includes(x.run.state))) {
    const x = r.run;
    for (const p of pointsOf(r)) {
      const row = {state: x.state, submitted_as: kind.get(x.batch), current: x.current && (x.subs_gone || []).includes(p.slug) ? 'not in the study' : x.current,
        machine: r.target, batch: x.batch, version: versionOf(d, x), warmup: p.warm ? 'yes' : 'no', at: x.day, ...p.values};
      for (const [k, v] of Object.entries(row)) { const vs = of[k] || (of[k] = new Map()), t = v == null ? '' : asText(v); vs.set(t, (vs.get(t) || new Set()).add(x.id)); }
    }
  }
  return of;
}
// of a study of data points (P: its points' answer): its ended attempts', by their data point and repeat
function ptValues(d, P) {
  const of = {}, add = (row, id) => { for (const [k, v] of Object.entries(row)) { const vs = of[k] || (of[k] = new Map()), t = v == null ? '' : asText(v); vs.set(t, (vs.get(t) || new Set()).add(id)); } };
  for (const p of (P && P.points) || []) for (const x of p.slots) for (const id of x.attempts || new Set([x.attempt, x.newest].filter(i => i != null))) {  // (slot_shown: attempts only if others)
    const a = P.attempts[id];
    if (a && RUN_ENDED.includes(a.state)) add({state: a.state, current: a.current, machine: p.target, batch: a.collect, version: versionOf(d, a), warmup: x.warm ? 'yes' : 'no', ...p.values}, id);
  }
  return of;
}
const ptCollects = () => [...((pointsNow() || {}).collects || [])].reverse();  // (the newest first)
const collectLabel = c => `#${c.id}${c.note ? ` “${c.note}”` : ''}${c.counts ? '' : ' (does not count)'}`;
const verText = (d, n) => `v${n}${(d.versions.names || {})[n] ? ` “${d.versions.names[n]}”` : ''}${n === d.versions.now ? ' (now)' : ''}`;
const valueText = (d, k, v) => k in FILTERS && v in SAID && k !== 'warmup' ? SAID[v] : k === 'machine' ? tT(v) : k === 'batch' && v && isPoints(d) ? collectLabel(ptCollects().find(c => String(c.id) === v) || {id: v, counts: true}) : k === 'batch' && v ? batchLabel((d.batches || []).find(b => String(b.id) === v) || {id: v, counts: true})
  : k === 'version' && v && d.versions ? verText(d, +v) : v === '' ? '(none)' : v;
// what of the choice is not there, as the tab's answer says
function saidNow() {
  const out = app.runTab === 'results' ? app.runRes && app.runRes.name === app.runSel && app.runRes.out : app.runTab === 'process' ? ((app.runPost || {}).out || {}).data : plotChosen();
  return (out && out.said) || [];
}
export function dataBarHtml(d) {
  const {name, sel} = chosenNow(d), use = sel ? sel.use : '', where = (sel && sel.where) || {}, vals = valuesNow(d), saved = d.selections || [], bs = d.batches || [], pts = isPoints(d), cs = pts ? ptCollects() : [];
  const opt = (v, l, t, on) => `<option value="${esc(v)}" title="${esc(t)}" ${on ? 'selected' : ''}>${esc(l)}</option>`;
  const vers = [...new Set([...Object.keys(Object.fromEntries(vals.version || [])).filter(Boolean).map(Number), ...(use === 'versions' ? sel.versions.filter(([a, b]) => a === b).map(([a]) => a) : [])])].sort((a, b) => b - a);
  const inV = n => sel.versions.some(([a, b]) => a <= n && n <= b);
  const names = [...Object.keys(where), ...(adding && adding.study === d.name && !(adding.name in where) ? [adding.name] : [])];
  const more = [...Object.keys(FILTERS), ...Object.keys(vals).filter(k => !(k in FILTERS))].filter(k => !names.includes(k) && vals[k] && vals[k].size > 1 && !(NUMBERED.includes(use) && k === 'batch') && !(use === 'versions' && k === 'version'));
  return `<label class="meta">Data <select id="data-use" title="The runs Results, Post-process and Plot take: the same for the three, kept while the page is open, in its address">
      ${(pts ? PT_USES : USES).filter(([v]) => v === use || v !== 'versions' && !NUMBERED.includes(v) || (v === 'batches' ? bs.length : v === 'collects' ? cs.length : vers.length)).map(([v, l, t]) => opt(v, l, t, !name && v === use)).join('')}${!name && !sel ? opt('', `${dataNow()}: not read`, '', true) : ''}
      ${saved.length || name ? `<optgroup label="saved">${saved.map(x => opt('=' + x.name, x.name, x.data, x.name === name)).join('')}${name && !sel ? opt('=' + name, `${name} (not there)`, '', true) : ''}</optgroup>` : ''}</select></label>
    ${use === 'batches' ? dropHtml('batches', sel.batches.map(i => '#' + i).join(', '), 'the Tries and Runs whose runs are taken', bs.map(b => [b.id, batchLabel(b), sel.batches.includes(b.id)])) : ''}
    ${use === 'collects' ? dropHtml('collects', sel.collects.map(i => '#' + i).join(', '), 'the Runs whose attempts are taken', cs.map(c => [c.id, collectLabel(c), sel.collects.includes(c.id)])) : ''}
    ${use === 'versions' ? dropHtml('versions', selText({use, versions: sel.versions}).replace('versions:', 'v').replace(/,/g, ', v'), 'the versions of the study whose runs are taken', vers.map(n => [n, verText(d, n), inV(n), ((vals.version || new Map()).get(String(n)) || {size: 0}).size])) : ''}
    ${names.map(k => { const on = where[k] || [], all = [...new Set([...(vals[k] || new Map()).keys(), ...on])].sort((a, b) => byValue.compare(a, b) * (['batch', 'version', 'at'].includes(k) ? -1 : 1)), l = pts && k === 'batch' ? 'Run' : FILTERS[k] || k;
      return dropHtml('w-' + k, `${l}: ${on.map(v => k === 'batch' && v ? '#' + v.replace('#', '') : k === 'version' && v ? 'v' + v.replace('v', '') : valueText(d, k, v)).join(', ') || 'choose…'}`, `only the runs with one of these: ${l}`, all.map(v => [v, valueText(d, k, v), on.includes(v), k === 'batch' ? undefined : ((vals[k] || new Map()).get(v) || {size: 0}).size]),
        {more: closeBtn(`data-dwrm="${esc(k)}"`, `Any ${l} again`)}); }).join('')}
    ${isCurrent() && !pts && d.left && d.left.outdated ? `<span class="meta" title="points with completed runs, none of which is as it would run now">${d.left.outdated} outdated data point${d.left.outdated > 1 ? 's' : ''}</span><button class="small" data-dlatest title="Data: Latest per point: the newest completed run of each point, also where an older one counts">Show</button>` : ''}
    ${sel && more.length ? `<select id="data-add" aria-label="add a condition" title="Only the runs with some values: of a column of the results, or of a value of the study"><option value="">+ Filter…</option>${more.map(k => `<option value="${esc(k)}">${esc(pts && k === 'batch' ? 'Run' : FILTERS[k] || k)}</option>`).join('')}</select>` : ''}
    ${sel && !(isCurrent()) ? `<button class="small" data-dsave title="Save this choice under a name: it is then in this list, and a plot can take it whatever the others show (its data)">Save as…</button>` : ''}
    ${name && sel ? `<button class="small danger" data-dforget title="Delete the saved choice “${esc(name)}” (its runs stay; a plot that names it takes the current ones then, and says so)">Delete “${esc(name)}”</button>` : ''}
    ${isCurrent() || !sel ? '' : `<code class="meta" title="This choice as text: shipyard study results ${esc(d.name)} --data '…' on the command line, data = '…' of a plot in study.toml">${esc(selText(sel))}</code>`}
    ${saidNow().length ? `<div class="banner warn" style="flex-basis:100%;margin:0">${itemsHtml(saidNow(), x => esc(x))}</div>` : ''}`;
}
export const paintDataBar = () => { const d = app.runData; if (d && d.runs && d.name === app.runSel) paint($('#databar'), dataBarHtml(d)); };
// the runs a tab shows are of the choice of before, or gone since (some deleted): those of the one now (Results: always anew)
export async function loadDataTab() {
  if (app.runTab === 'results') { const p = loadResults(); renderRun(); await p; return renderRun(); }
  const of = app.runTab === 'process' ? app.runPost : app.runTab === 'plot' ? app.runPlot : null;
  if (of && of.name === app.runSel && of.data !== undefined && (of.data !== dataNow() || !of.out && !of.busy)) await (app.runTab === 'process' ? loadPostPreview() : loadPlotData());
}
// The results of a choice other than the current ones (those: in the study's plan; of a study of data points those too): app.runRes {name, data, out, failed}
let resSeq = 0;
export async function loadResults(now = false, pts = false) {
  const name = app.runSel, data = dataNow(), seq = ++resSeq;
  if (isCurrent() && !pts && !isPoints(app.runData) && !isPoints(app.runHead)) { app.runRes = null; worked('results'); return; }  // (a study of data points: Current too)
  if (!app.runRes || app.runRes.name !== name || app.runRes.data !== data) app.runRes = {name, data, out: null, busy: true};
  let got, r = {};
  try { r = await apiKept(`/api/study/${encodeURIComponent(name)}/results?data=${encodeURIComponent(data)}`, {now}); got = {out: r.data, busy: !r.data}; } catch (e) { got = {out: null, failed: e}; }
  if (seq !== resSeq || app.runSel !== name) return;
  worked('results', r);
  app.runRes = {name, data, ...got};
}
// the rows of these results as the plan's runs have them (the run's badges; its place among those that count; at: which of them, as in results.csv)
export function resultRows(d, rows) {
  const by = new Map([...d.runs, ...(d.gone || [])].filter(r => r.run).map(r => [r.run.id, r]));
  return rows.map((x, at) => {
    const r = by.get(x.run), p = r && (pointsOf(r).find(q => q.slug === x.slug) || pointsOf(r)[0]), run = p ? p.run : {id: x.run, batch: x.batch};
    return {...(p || {rep: x.rep}), at, target: x.target, slug: x.slug, values: x.values, warm: x.warm, version: x.version, in: true, run: {...run, state: x.state, metrics: x.metrics, elapsed: x.elapsed, node_hours: x.node_hours, nnodes: x.nnodes, ...(p ? {} : {current: x.current})}};
  });
}
function setData(text) {
  if (text === 'current') delete app.dataOf[app.runSel]; else app.dataOf[app.runSel] = text;
  syncRoute(); paintDataBar();
  return loadDataTab().then(paintDataBar);
}
// its name asked: null, or the name
function askName(d, was) {
  return new Promise(res => {
    const dl = openDialog(`<form method="dialog"><h4>Save the data chosen</h4><p class="meta"><code>${esc(selText(chosenNow(d).sel))}</code>: worked out anew each time, with the runs there are then.</p>
      <p><label>Name <input type="text" data-dname maxlength="80" value="${esc(was || '')}" placeholder="e.g. before the OpenMP fix" spellcheck="false" autofocus></label></p><p class="meta" data-dnsay></p>
      <div class="row" style="justify-content:flex-end"><button type="button" value="no" data-dnno>Cancel</button><button value="ok" class="primary">Save</button></div></form>`);
    const inp = dl.querySelector('[data-dname]'), ok = dl.querySelector('button.primary'), named = () => inp.value.trim().replace(/\s+/g, ' ');
    const upd = () => {
      const n = named(), there = (d.selections || []).some(x => x.name === n), spec = isSpec(n);
      ok.disabled = !n || spec; ok.dataset.off = spec ? 'That is a choice itself: another name' : 'A name first';
      dl.querySelector('[data-dnsay]').textContent = spec ? 'That is a choice itself: another name' : there ? `It replaces the one saved as “${n}”` : '';
    };
    dl.addEventListener('input', upd);
    dl.querySelector('[data-dnno]').addEventListener('click', () => dl.close('no'));
    dl.addEventListener('close', () => { res(dl.returnValue === 'ok' ? named() : null); });
    upd();
  });
}
async function saveData(d, body, then) {
  try {
    const r = await api(`/api/study/${encodeURIComponent(d.name)}/selections`, body);
    if (app.runData && app.runData.name === d.name) app.runData.selections = r.selections;
    if (app.runSel === d.name) await setData(then);
  } catch (e) { toastError(e); }
}
export function wireData() {
  const v = $('#run-view');
  v.addEventListener('change', ev => {
    const d = app.runData, t = ev.target;
    if (!t.closest('#databar') || !d || d.name !== app.runSel) return;
    const {sel} = chosenNow(d);
    if (t.id === 'data-use') {
      adding = null;
      if (t.value.startsWith('=')) return setData(t.value.slice(1));
      const now = {use: t.value, ...(sel && sel.where ? {where: {...sel.where}} : {})};  // (its conditions stay)
      if (now.where) { delete now.where[{batches: 'batch', collects: 'batch', versions: 'version'}[now.use]]; if (!Object.keys(now.where).length) delete now.where; }
      if (now.use === 'batches') now.batches = [d.batches[0].id];  // (the newest; then those ticked)
      if (now.use === 'collects') now.collects = [ptCollects()[0].id];
      if (now.use === 'versions') { const n = Math.max(...[...valuesNow(d).version.keys()].filter(Boolean).map(Number)); now.versions = [[n, n]]; }
      return setData(selText(now)).then(() => { const x = $(`#data-d-${now.use}`); if (x && sel && sel.use !== now.use) { x.open = true; x.querySelector('summary').focus(); } });
    }
    if (t.id === 'data-add' && t.value) {  // (its boxes; a condition once one is ticked)
      adding = {study: d.name, name: t.value};
      paintDataBar();
      const x = document.getElementById('data-d-w-' + adding.name);
      if (x) { x.open = true; x.querySelector('summary').focus(); }
      return;
    }
    if (t.dataset.dv === undefined || !sel) return;
    const id = t.dataset.dv, on = [...v.querySelectorAll(`[data-dv="${CSS.escape(id)}"]:checked`)].map(x => x.value), now = {...sel};
    if (NUMBERED.includes(id) || id === 'versions') {
      if (!on.length) { t.checked = true; return; }  // (at least one)
      now[id] = NUMBERED.includes(id) ? on.map(Number).sort((a, b) => a - b) : rangesOf(on.map(Number));
    } else {
      const k = id.slice(2);
      now.where = {...(sel.where || {}), [k]: on};
      adding = on.length ? null : {study: d.name, name: k};  // (none: no condition, its boxes still there)
      if (!on.length) delete now.where[k];
      if (!Object.keys(now.where).length) delete now.where;
    }
    setData(selText(now));
  });
  v.addEventListener('click', async ev => {
    const d = app.runData, t = ev.target;
    if (!t.closest('#databar') || !d || d.name !== app.runSel) return;
    const {name, sel} = chosenNow(d), rm = t.closest('[data-dwrm]');
    if (rm && sel) {
      const now = {...sel, where: {...(sel.where || {})}}, was = rm.dataset.dwrm in now.where;
      delete now.where[rm.dataset.dwrm]; adding = null;
      if (!Object.keys(now.where).length) delete now.where;
      if (was) setData(selText(now)); else paintDataBar();
      const a = $('#data-add') || $('#data-use'); if (a) a.focus();
    } else if (t.closest('[data-dlatest]')) {
      await setData('latest');
      const u = $('#data-use'); if (u) u.focus();
    } else if (t.closest('[data-dsave]') && sel) {
      const n = await askName(d, name);
      if (n) await saveData(d, {name: n, data: selText(sel)}, n);
    } else if (t.closest('[data-dforget]') && name && sel) {
      if (confirm(`Delete the saved choice “${name}” of ${d.title || d.name}? Its runs stay${(app.runPlot && app.runPlot.name === d.name && app.runPlot.plots.some(p => p.data === name)) ? '; a plot names it: it takes the current ones then, and says so' : ''}.`)) await saveData(d, {delete: name}, selText(sel));
    }
  });
}
