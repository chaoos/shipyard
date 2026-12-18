// The Runs tab's table: a row per point, a column per machine, a cell each (runs/cell.js); the others of a cell opened below
// its row; the runs no longer in the study below it
import {app} from '../app.js';
import {buildsT, instT, shownNames, shownVal, tT, valueTitle} from '../lib/names.js';
import {esc, valText} from '../lib/util.js';
import {giveBtn} from './assume.js';
import {batchShown} from './batches.js';
import {olderHtml, olderKey, pointCell, runLink, runTip, stateHtml, valuesHtml} from './cell.js';
import {batchText, buildsByPoint, ofBatch, pointRows, setAside} from './facts.js';
import {fetchBtn} from './fetch.js';
import {runPoints} from './study.js';
import {onFilter} from './view.js';
export function runsTable(study) {
  const b = batchShown(study), d = ofBatch(study, b);
  if (b && !d.runs.length) return goneHtml(d);  // (a batch of runs the study no longer has)
  const every = [...new Set(d.runs.map(r => r.target))], targets = every.filter(t => !app.runOn || t === app.runOn), axes = Object.keys(d.axes);
  const all = pointRows(d.runs), rows = all.filter(row => targets.some(t => row.by[t]));
  const one = d.one_run || [], names = (axes.length ? axes : shownNames(Object.keys((d.runs[0] || {}).values || {}))).filter(n => !one.includes(n));
  const oneTip = `In one run (What varies): ${one.join(', ')}. Each run goes through all their values, each a point of the results:`;
  const builds = buildsByPoint(study);  // (run groups, and builds in runs of their own: which a row is of)
  const cols = 1 + (builds ? 1 : 0) + names.length + (one.length ? 1 : 0) + targets.length;
  return `<table class="runs"><tr><th class="vcol"><input type="checkbox" data-ptsel-all title="Choose every point (or none)" aria-label="every point" ${rows.length && rows.every(row => runPoints.has(row.slug)) ? 'checked' : ''}>${every.length > 1 || (app.runOn && !targets.length) ? onFilter(all.flatMap(row => Object.keys(row.by).map(target => ({target}))), 'points') : ''}</th>${builds ? '<th class="vcol" title="The builds a run of the point runs: those of its run group, or one alone (Settings → What runs where)">builds</th>' : ''}${names.map(n => `<th class="vcol">${esc(valueTitle(n))}</th>`).join('')}${one.length ? `<th class="vcol" title="${esc(oneTip)}">points</th>` : ''}${targets.map(t => `<th style="width:${(100 / targets.length).toFixed(1)}%">${esc(tT(t))}</th>`).join('')}</tr>
    ${rows.map(row => { const of = Object.keys(row.r.have || {}).filter(Boolean); return `<tr><td><input type="checkbox" data-ptsel="${esc(row.slug)}" ${runPoints.has(row.slug) ? 'checked' : ''} title="Choose this point: the buttons above act on the points chosen" aria-label="choose ${esc(row.slug)}"></td>
      ${builds ? `<td class="vals">${esc(buildsT(builds.get(row.slug)))}</td>` : ''}${names.map(n => `<td class="vals mono">${esc(row.r.values[n] === undefined ? '' : valText(shownVal(n, row.r.values[n])))}</td>`).join('')}${one.length ? `<td class="meta" data-sort="${of.length || 1}" title="${esc(of.length ? oneTip + '\n' + of.join('\n') : row.slug)}" style="white-space:nowrap">${of.length || 1} × <span class="mono">${esc(one.join(', '))}</span></td>` : ''}
      ${targets.map(t => pointCell(d, t, row)).join('')}</tr>${targets.filter(t => row.by[t] && row.by[t].runs.length > 1 && app.runOlder.has(olderKey(t, row.slug))).map(t => `<tr class="older" data-under><td colspan="${cols}">${olderHtml(d, t, row, b)}</td></tr>`).join('')}`; }).join('')}${targets.length ? '' : `<tr><td colspan="${cols}" class="meta">No runs${b ? ` of ${batchText(b)}` : ''} on ${esc(tT(app.runOn))} · <a href="#" data-run="clearon">every machine</a></td></tr>`}</table>` + goneHtml(d);
}
// the runs kept that are not the study's now (a point, machine or run group it no longer has): apart, each with why
function goneHtml(d) {
  const g = d.gone || [];
  if (!g.length) return '';
  return `<div class="subhead" style="margin-top:14px">Runs no longer in the study (${g.length}${(n => n ? `, ${n} of them not to count` : '')(g.filter(setAside).length)}) <span class="help">runs of a point, a machine or a run group the study does not have now (it changed since they ran, e.g. a value was added that they were given none of): not in results.csv (Results, Post-process and Plot take them when chosen there: Data); click one for its output, its files and Delete. The study as it is now: <b>Run…</b></span>${giveBtn(g)}${fetchBtn(g)}</div>
    <table class="runs gone"><tr><th>machine</th><th>point</th><th>run</th><th>state</th><th>why it is not in the study now</th></tr>
    ${g.map(r => `<tr class="rc${app.runPick === r.run.id ? ' sel' : ''}" data-rid="${r.run.id}" title="${esc(runTip(r.run))}"><td>${esc(tT(r.target))}</td><td class="mono" title="${esc(Object.entries(r.values || {}).map(([k, v]) => `${k} = ${valText(v)}`).join('\n'))}">${esc(r.slug)}${r.run.points ? ` <span class="meta">(${r.run.points.length} points)</span>` : ''}${String(r.variant || '').includes('|') ? `<div class="meta">${esc(instT(r.variant))}</div>` : ''}</td><td>${runLink(r)}</td><td>${stateHtml(r)}${valuesHtml(r)}</td><td class="meta">${esc(r.gone)}</td></tr>`).join('')}</table>`;
}
