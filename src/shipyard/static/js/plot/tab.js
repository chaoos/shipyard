// The Plot tab: its plots' cards and figures, the data loaded for them, editing them
import {app} from '../app.js';
import {shownNames, valueTitle} from '../lib/names.js';
import {focusKey, paint, refocus, unpressed} from '../lib/paint.js';
import {isPhone} from '../lib/phone.js';
import {fixPaired, pairImplied, pairSame} from '../lib/paired.js';
import {toast, toastError} from '../lib/toast.js';
import {$, api, asBtn, badge, closeBtn, esc, foldBtn, itemsHtml, nfmt} from '../lib/util.js';
import {dropHtml} from '../lib/widgets.js';
import {dataNow, paintDataBar} from '../runs/data.js';
import {runsN} from '../runs/facts.js';
import {discardPost, dontCount, loadPost, postDirty, ppPost, splitNames} from '../runs/post.js';
import {repsArg, repsHtml, repsText} from '../runs/study.js';
import {PLOT_AS, PLOT_ERR, PLOT_LS, PLOT_MS, PLOT_PAL, PLOT_TPL, plotAlso, plotAlsoName, plotAlsoText, plotBy, plotDark, plotDirty, plotDecided, plotDistinct, plotExpr, plotField, plotFields, plotLineLabel, plotLook, plotNames, plotNum, plotPairs, plotRunFields, plotChosen, plotCurrent, plotNumbers, plotOwn, plotRuns, plotShown, plotStepFix, plotsDirty} from './data.js';
import {plotDownload, plotPdfAll} from './export.js';
import {PLOT_BASES, PLOT_SCALES, PLOT_SCALE_TIP, plotAll, plotColor, plotFigSvg, plotFmt, plotLabelY, plotPanelTitle, plotScale, unitOf} from './svg.js';
// --- the tab ---
const plotAsRun = (runs, k, v) => plotDistinct(runs, k).find(x => pairSame(x, v)) ?? v;  // (a value of study.toml as the runs have it: 1, not "1")
function plotDefaults(tpl) {  // (new plots from a template: what the study's runs suggest)
  const runs = plotRuns(), o = app.runPlot.out || {}, axes = o.axes || [], nums = plotFields(o.runs || []).numbers;
  const vary = axes.filter(a => plotDistinct(runs, a).length > 1), numeric = a => runs.length && runs.every(r => plotNum(plotField(r, a)));
  let x = ['nodes', 'ntasks', 'ranks', 'gpus', 'threads'].find(a => vary.includes(a)) || vary.find(numeric) || vary[0] || (plotNum((runs[0] || {}).nnodes) ? 'nodes' : axes[0] || '');
  const time = nums.find(n => /time|elapsed|sec|dur|wall/i.test(n) && n !== 'elapsed_s') || nums.find(n => n !== 'node_hours' && n !== 'elapsed_s') || 'elapsed_s';
  const rate = nums.find(n => /flop|rate|throughput|per_s|bandwidth|gb|perf/i.test(n)) || time;
  const pairs = plotPairs(), rest = vary.filter(a => a !== x && !plotDecided(runs, pairs, [x]).has(a)), multi = new Set(runs.map(r => r.target)).size > 1;
  const series = multi ? 'machine' : rest[0] || '', decided = plotDecided(runs, pairs, [series]);
  let fixed = {};  // (each of the others its first value; what goes with it with it: values that vary together)
  for (const a of rest) if (a !== series && !decided.has(a) && !(a in fixed) && !pairImplied(fixed, pairs, a)) fixed = fixPaired(fixed, pairs, a, plotDistinct(runs, a)[0], [x, series]);
  fixed = Object.fromEntries(Object.entries(fixed).map(([k, v]) => [k, plotAsRun(runs, k, v)]));
  const names = new Set(app.runPlot.plots.map(p => p.name)), uniq = n => { let m = n, i = 2; while (names.has(m)) m = `${n}${i++}`; names.add(m); return m; };
  const base = {template: tpl, x, series, fixed, stat: 'mean', error: 'std', lines: true, markers: true, legend: 'top right'};
  const fix = q => { plotStepFix(o.runs || [], q); return q; };  // (y of one step: step fixed to it)
  if (tpl !== 'free') return plotDefaultsOf(tpl, base, uniq, time, rate).map(fix);
  return [fix({...base, name: uniq('plot'), y: [time], as: 'value', scaling: 'strong', ideal: false})];
}
function plotDefaultsOf(tpl, base, uniq, time, rate) {
  if (tpl === 'strong') return [{...base, name: uniq('strong scaling'), y: [time], as: 'value', scaling: 'strong', x_scale: 'log', y_scale: 'log', ideal: true},
    {...base, name: uniq('efficiency'), y: [time], as: 'efficiency', scaling: 'strong', x_scale: 'log', ideal: true}];
  if (tpl === 'weak') return [{...base, name: uniq('weak scaling'), y: [time], as: 'value', scaling: 'weak', x_scale: 'log', ideal: true},
    {...base, name: uniq('efficiency'), y: [time], as: 'efficiency', scaling: 'weak', x_scale: 'log', ideal: true}];
  return [{...base, name: uniq('throughput'), y: [rate], as: 'per_x', scaling: 'strong', x_scale: 'log', ideal: true}];
}
const plotSaid = () => plotsDirty() ? 'not saved yet: saving writes the plots into study.toml' : plotDirty() ? 'shown with other repeats than saved: Save keeps them so' : app.runPlot.plots.length ? 'as saved' : '';
export function plotTabHtml() {
  if (app.runSel && !app.runNew && (!app.runPost || app.runPost.name !== app.runSel)) setTimeout(loadPost, 0);  // (another study: its own)
  if (!app.runPost || app.runPost.name !== app.runSel || !app.runPost.form || !app.runPlot || app.runPlot.name !== app.runSel) {
    if (app.runPost && app.runPost.error && !app.runPost.form) return `<div class="banner err" style="margin-top:8px">${esc(app.runPost.error)}</div>`;
    return '<p class="meta pulse" style="padding:8px">loading…</p>';
  }
  const o = app.runPlot.out, dirty = plotDirty();
  const head = `<div class="row" style="margin:8px 0"><button class="primary${app.runPlot.saving ? ' busy' : ''}" data-plsave data-off="Nothing changed since it was saved" title="Save (Ctrl+S)" ${dirty && !app.runPlot.saving ? '' : 'disabled'}>Save</button>
    <button data-plrevert data-off="Nothing changed since it was saved" ${dirty ? '' : 'disabled'}>Revert</button>
    <span class="meta">${plotSaid()}</span>
    <span style="margin-left:auto" class="row"><select data-pladd style="width:auto" title="A new plot (from a template: change anything after)"><option value="">+ Plot…</option>${PLOT_TPL.map(([k, l]) => `<option value="${k}">${l}</option>`).join('')}</select>
    ${repsHtml(o && o.warmup)}${app.runPlot.plots.length ? '<button class="small" data-plpdf title="All plots in one PDF, a page each (those without points left out)">PDF of all</button>' : ''}<button class="small" data-plrefresh title="The runs anew (e.g. after more finished)">Refresh</button></span></div>
    <div class="meta">The values of Post-process${postDirty() ? ' <b>as edited there (not saved yet)</b>' : ''}: ${plotCurrent() ? 'the completed runs in the results' : 'the runs chosen (Data above)'}${o && o.warmup ? `, ${repsText()}` : ''}; each point the repeats of its runs combined, its error bar their spread.</div>${o && o.total > (o.shown ?? (o.runs || []).length)
      ? `<div class="banner warn" data-plcut style="margin-top:8px">Only the first ${nfmt(o.shown ?? o.runs.length)} of ${nfmt(o.total)} runs are plotted (by machine, then data point): the plots lack the others, of the last machines most. Choose fewer runs (Data above) to see all of those.</div>` : ''}`;
  if (!o) return head + `<p class="meta${app.runPlot.busy ? ' pulse' : ''}" style="padding:8px">${app.runPlot.busy ? 'taking the values from the runs…' : ''}</p>`;
  if (o.error) return head + `<div class="banner err" style="margin-top:8px">${esc(o.error)}</div>`;
  app.runPlot.cache = [];
  const cards = app.runPlot.plots.map((p, i) => plotCardHtml(p, i)).join('');
  return head + (cards || `<p class="meta" style="padding:8px">No plots yet: <b>+ Plot…</b> — <i>strong scaling</i> (time over ${esc((o.axes || []).includes('nodes') ? 'nodes' : 'the resources')}, log–log, with the ideal line; and the parallel efficiency), <i>weak scaling</i>, <i>throughput</i> (a value per node), or <i>free</i> (any x, any y, any series).</p>`);
}
// an axis's scale (a dropdown), with its base (log, symlog) and linear range (symlog, asinh)
function plotScaleCtl(p, ax, cat = false) {
  if (cat) return `<label title="the x are names, not numbers (categories): no scale">x scale <select disabled style="width:auto"><option>categories</option></select></label>`;
  const sc = plotScale(p, ax), o = (v, cur, l) => `<option value="${esc(v)}" ${String(v) === String(cur) ? 'selected' : ''}>${esc(l)}</option>`;
  const base = ['log', 'symlog'].includes(sc.kind) ? `<label title="the base of the log (auto: 10${ax === 'x' ? '; 2 where the x are powers of 2' : ''})">base <select data-pk="${ax}_base" style="width:auto">${PLOT_BASES.map(([v, l]) => o(v, p[ax + '_base'] === undefined ? '' : String(+p[ax + '_base']), l)).join('')}${p[ax + '_base'] && !PLOT_BASES.some(([v]) => +v === +p[ax + '_base']) ? o(String(p[ax + '_base']), String(p[ax + '_base']), String(p[ax + '_base'])) : ''}</select></label>` : '';
  const lin = ['symlog', 'asinh'].includes(sc.kind) ? `<label title="${sc.kind === 'symlog' ? 'linthresh: linear within ± this (empty: 2)' : 'linear_width: about linear within ± this (empty: 1)'}">linear ± <input type="number" data-pk="${ax}_linthresh" value="${esc(p[ax + '_linthresh'] ?? '')}" placeholder="${sc.kind === 'symlog' ? 2 : 1}" min="0" step="any" style="width:70px"></label>` : '';
  return `<label title="${esc(PLOT_SCALE_TIP)}">${ax} scale <select data-pk="${ax}_scale" style="width:auto">${PLOT_SCALES.map(([v, l]) => o(v, sc.kind, l)).join('')}</select></label>${base}${lin}`;
}
// open or closed, by its place in the list (not saved): the first open at first, a new one or a copy open
const plotOpen = i => (app.runPlot.open || [])[i] ?? i === 0;
function plotOpenSplice(i, del, ...add) { const o = app.runPlot.plots.map((_, j) => plotOpen(j)); o.splice(i, del, ...add); app.runPlot.open = o; }
function plotCardHtml(p, i) {
  const ser = plotNames(p.series), pan = plotNames(p.panels), open = plotOpen(i);
  const what = `${(p.y || []).join(', ') || '–'}${p.as && p.as !== 'value' ? ` (${(PLOT_AS.find(a => a[0] === p.as) || [, p.as])[1]})` : ''} over ${p.x || '–'}${p.baseline === undefined ? '' : ` from ${p.baseline}`}${ser.length ? `, a line per ${ser.join(', ')}` : ''}${pan.length ? `, a plot per ${pan.join(', ')}` : ''}${p.data ? `; data: ${p.data}` : ''}`;
  const small = isPhone(), dl = `<span class="meta">download</span>
      <button class="small" data-pldl="svg" title="The plot as SVG (light)">SVG</button><button class="small" data-pldl="png" title="The plot as PNG (light, 2×)">PNG</button><button class="small" data-pldl="pdf" title="The plot as PDF (light, vector, its text as text)">PDF</button>
      <button class="small" data-pldl="csv" title="Its points: x, value, error bar, repeats, ideal (CSV)">data</button><button class="small" data-pldl="py" title="A matplotlib script with the data in it: python3 NAME.py writes NAME.pdf and NAME.png">script</button>
      <button class="small" data-plcopy title="A copy of this plot">Copy</button><button class="small" data-plrm title="Remove this plot">Remove</button>`;
  const head = `<div class="row"><a${foldBtn(open, p.name)} class="subtog" data-pltog title="${open ? 'Close' : 'Open'}">▸</a><input type="text" data-pk="name" value="${esc(p.name)}" class="mono" style="width:220px;font-weight:600" spellcheck="false" title="its name (also of its downloads)">
      <span class="meta">${esc((PLOT_TPL.find(t => t[0] === p.template) || [, ''])[1])}</span><span class="meta plsum" data-pltog title="Open">${esc(what)}</span>
      ${small ? '' : `<span style="margin-left:auto;gap:4px" class="row">${dl}</span>`}</div>`;
  if (!open) { app.runPlot.cache[i] = null; return `<div class="plotcard closed" data-plot="${i}">${head}</div>`; }
  const runs = plotRuns(p), o = app.runPlot.out || {}, {values: vals} = plotFields(o.runs || []), numbers = plotNumbers(o.runs || [], p), values = shownNames(vals);  // (y: with step fixed, its numbers)
  const more = plotRunFields(runs), axes = (o.axes || []).concat(more);  // (machine, commit, version, batch: to fix too)
  const opt = (v, cur, l) => `<option value="${esc(v)}" ${String(v) === String(cur) ? 'selected' : ''}>${esc(l ?? v)}</option>`;
  const sel = (k, cur, opts, title, w) => `<select data-pk="${k}" style="width:auto${w ? ';max-width:' + w : ''}" title="${esc(title || '')}">${opts.map(o2 => Array.isArray(o2) ? opt(o2[0], cur, o2[1]) : opt(o2, cur)).join('')}${opts.some(o2 => String(Array.isArray(o2) ? o2[0] : o2) === String(cur ?? '')) ? '' : opt(cur, cur, `${cur} (not in the runs)`)}</select>`;
  const chk = (k, l, title, def = false) => `<label title="${esc(title)}"><input type="checkbox" data-pk="${k}" ${(p[k] ?? def) ? 'checked' : ''}> ${l}</label>`;
  const txt = (k, ph, w, title) => `<input type="text" data-pk="${k}" value="${esc(p[k] || '')}" placeholder="${esc(ph)}" style="width:${w}" spellcheck="false" title="${esc(title)}">`;
  const xs = [...new Set([...values, ...numbers, 'machine', ...more])].map(v => [v, valueTitle(v)]);
  const names = (k, on, other, title) => {  // (the series, the plot series: boxes, those ticked first in their order; not x, not what the other has)
    const all = [...more.map(v => [v, v]), ...values.map(v => [v, valueTitle(v)])], offer = all.filter(([v]) => v !== p.x && !other.includes(v));
    const items = [...on.map(v => [v, (all.find(o => o[0] === v) || [, `${v} (not in the runs)`])[1], true]), ...offer.filter(([v]) => !on.includes(v)).map(([v, l]) => [v, l, false])];
    return dropHtml(k, on.map(valueTitle).join(', ') || 'none', title, items, {attr: 'data-pser', pre: `pl${i}-`});
  };
  const also = plotAlso(p), alsoHtml = dropHtml('x_also', also.map(valueTitle).join(', ') || 'none', 'more rows of labels under the x-axis: another value (or number) of the same points, at each of them',
    [...also.map(v => [v, (xs.find(o => o[0] === v) || [, `${v} (not in the runs)`])[1], true]), ...xs.filter(([v]) => v !== p.x && !also.includes(v)).map(([v, l]) => [v, l, false])], {attr: 'data-pser', pre: `pl${i}-`});
  const as = p.as || 'value';
  const P = plotAll(p), d = P.d;
  app.runPlot.cache[i] = P;
  const pairs = plotPairs(), fixed = p.fixed || {}, by = [p.x, ...ser, ...pan], decided = plotDecided(runs, pairs, by);  // (one x, the series or the plot series decides: not offered)
  const others = [...new Set([...axes.filter(a => !by.includes(a) && !decided.has(a) && plotDistinct(runs, a).length > 1), ...Object.keys(fixed).filter(a => !pan.includes(a))])];
  const fixedHtml = others.map(a => {
    const imp = fixed[a] === undefined ? pairImplied(fixed, pairs, a) : null;  // (paired with one fixed: what goes with it)
    const tip = imp ? `goes with ${imp.by.map(b => `${valueTitle(b)} = ${plotShown(b, fixed[b])}`).join(', ')} (they vary together)` : `only the runs with this ${valueTitle(a)} (all: they are mixed into the points)`;
    return `<label title="${esc(tip)}">${esc(valueTitle(a))} <select data-pfix="${esc(a)}" style="width:auto">${opt('', fixed[a] ?? '', imp ? `${plotShown(a, imp.v)} (with ${imp.by.map(valueTitle).join(', ')})` : 'all')}${plotDistinct(runs, a).map(v => opt(String(v), String(fixed[a] ?? ''), String(plotShown(a, v)))).join('')}${fixed[a] === undefined || plotDistinct(runs, a).some(v => String(v) === String(fixed[a])) ? '' : opt(String(fixed[a]), String(fixed[a]), `${plotShown(a, fixed[a])} (not in the runs)`)}</select></label>`;
  }).join('');
  // (of a scaling plot, or one that has it, or had it just now: its field keeps the focus)
  const ae = document.activeElement, baseHtml = p.baseline !== undefined || ae && ae.matches(`.plotcard[data-plot="${i}"] [data-pk="baseline"]`) || !d.cat && (as === 'speedup' || as === 'efficiency' || p.ideal || ['strong', 'weak'].includes(p.template))
    ? `<label>baseline ${sel('baseline', p.baseline ?? '', [['', `smallest ${valueTitle(p.x)}`], ...d.bases.map(x => [x, `${valueTitle(p.x)} = ${x}`])], 'the x whose time is t₀: what the speedup and the efficiency divide by, and where the ideal line starts. The plot shows this x and the larger ones. Smallest: each line from its own first point')}</label>` : '';
  const yRows = (p.y || []).map((y, j) => `<span class="row" style="gap:2px">${`<select data-py="${j}" style="width:auto;max-width:200px" title="a number of the runs: a value taken, a derived column, elapsed_s, node_hours">${numbers.map(n => opt(n, y)).join('')}${numbers.includes(y) ? '' : opt(y, y, `${y} (${(sp => sp ? `in ${Object.keys(sp).length} units: choose one` : 'not in the runs')((app.runPost && app.runPost.form ? (pp => splitNames([...pp.extract, ...pp.derive]))(ppPost(app.runPost.form)) : {})[y])})`)}</select>`}${p.y.length > 1 ? closeBtn(`data-pyrm="${j}"`, 'Remove this y') : ''}</span>`).join('');
  const has = k => p[k] && Object.keys(p[k]).length;
  const mode = plotDark() ? 'dark' : 'light', selS = (attr, cur, opts, title, auto) => `<select ${attr} class="psel${cur ? ' on' : ''}" title="${esc(title)}">${auto ? `<option value="">${esc(auto)}</option>` : ''}${opts.map(([v, l]) => opt(v, cur || '', l)).join('')}</select>`;
  const hide = new Set(p.hidden || []), off = P.all.filter(l => hide.has(l.label)).length;
  const resets = (off ? '<button class="small" data-pallon title="Every line in the plot again">show all</button>' : '') + (has('offsets') ? '<button class="small" data-poffreset title="Every line where its values are again">no shifts</button>' : '')
    + (has('colors') ? '<button class="small" data-pcolreset title="The default colours again">default colours</button>' : '') + (has('line_styles') || has('marker_styles') ? '<button class="small" data-pstyreset title="The lines and markers of the plot again (lines, markers)">default styles</button>' : '') + (has('labels') ? '<button class="small" data-plabreset title="The labels of the line label again">default labels</button>' : '');
  const colors = P.all.map((l, j) => { const li = P.at(l, j), lk = plotLook({...p, line_styles: {}, marker_styles: {}}, l, li); const on = !hide.has(l.label), box = `<label title="${esc(l.shown)} in the plot and its downloads, or not; the others keep their colours and markers"><input type="checkbox" data-pline="${esc(l.label)}" aria-label="show ${esc(l.shown)}"${on ? ' checked' : ''}> ${small ? `<span>${esc(l.text)}</span>` : 'line'}</label>`;  // (a phone: its label field is some rows below)
    return `<span class="row pline${on ? '' : ' off'}" style="gap:5px">${box}<input type="color" data-pcol="${esc(l.label)}" value="${plotColor(p, l, li, mode)}" title="the colour of ${esc(l.shown)}" style="width:26px;height:20px;padding:0;border:0;background:none"><span class="meta" title="move the line sideways">x-shift</span><input type="number" data-poff="${esc(l.label)}" value="${esc(String((p.offsets || {})[l.label] || 0))}" step="1" min="-200" max="200" class="poff${(p.offsets || {})[l.label] ? ' on' : ''}" title="move ${esc(l.shown)} sideways by this many pixels (negative: left), e.g. when its markers lie on top of another line's; its values stay as they are">${selS(`data-plsty="${esc(l.label)}"`, (p.line_styles || {})[l.label], PLOT_LS, `the line of ${l.shown} (default: the plot's, lines)`, `${(PLOT_LS.find(x => x[0] === lk.dash) || [, ''])[1]} (plot's)`)}${selS(`data-pmk="${esc(l.label)}"`, (p.marker_styles || {})[l.label], PLOT_MS, `the marker of ${l.shown} (default: the plot's, markers: a shape per line)`, `${lk.mark ? (PLOT_MS.find(x => x[0] === lk.mark) || [, ''])[1] : 'no marker'} (plot's)`)}<input type="text" data-plabel="${esc(l.label)}" value="${esc((p.labels || {})[l.label] || '')}" placeholder="${esc(l.text)}" class="plab" spellcheck="false" title="its label in the legend (empty: the line label below, ${esc(p.label || plotLineLabel(p))}); {NAME} of a value is filled in"></span>`; }).join('');
  const fnRows = (p.functions || []).map((f, j) => {
    const e = String(f.expr || '').trim() ? plotExpr(f.expr) : null, c = f.color || PLOT_PAL[mode][(P.n + j) % 8];
    return `<span class="row pline" data-pfn="${j}" style="gap:3px"><span class="meta">y =</span><input type="text" data-fk="expr" value="${esc(f.expr || '')}" placeholder="2*x + 1" class="mono${e && e.error ? ' bad' : ''}" style="width:150px" spellcheck="false" title="${esc(e && e.error ? e.error : 'a function of x: numbers, x, + - * / ^ (2x: 2*x), ( ), pi, e, sqrt, exp, log (natural), log2, log10, abs, sin, cos, tan, min, max, pow')}">
      <input type="color" data-fk="color" value="${c}" title="its colour" style="width:26px;height:20px;padding:0;border:0;background:none">${selS('data-fk="line_style"', f.line_style || 'solid', PLOT_LS, 'its line')}${selS('data-fk="marker"', f.marker || 'none', PLOT_MS, 'its markers: at the x of the plot\'s points')}
      <input type="text" data-fk="label" value="${esc(f.label || '')}" placeholder="${esc(e && !e.error ? `y = ${e.text}` : 'its label')}" class="plab" spellcheck="false" title="its label in the legend; {NAME} of a value is filled in">
      <span class="meta" title="its x range (empty: the plot's points')">x</span><input type="text" data-fk="from" value="${esc(f.from ?? '')}" placeholder="from" style="width:52px" title="from this x (empty: the smallest x of the points)"><span class="meta">–</span><input type="text" data-fk="to" value="${esc(f.to ?? '')}" placeholder="to" style="width:52px" title="to this x (empty: the largest x of the points)">
      ${closeBtn(`data-pfnrm="${j}"`, 'Remove this function')}</span>`;
  }).join('');
  const vars = d.vars || {}, perLine = [...ser, ...('y' in vars ? [] : ['y'])];
  const chips = [...Object.keys(vars).filter(n => !ser.includes(n) && !pan.includes(n)).map(n => [n, n === 'nruns' && !plotFields(runs).values.includes(n) ? `the number of runs in the plot (${vars[n]}; in a line's label: of the line)` : `${n} = ${vars[n]}`]), ...perLine.map(n => [n, `${n}: each line's`]),
    ...pan.map(n => [n, `${n}: each plot's (of the plot series: in its title, its lines' labels)`])];
  const chipsHtml = chips.length ? `<div class="row meta" style="gap:6px;margin:2px 0 4px">in these texts: ${chips.map(([n, t]) => `<a${asBtn()} class="phchip" data-plph="{${esc(n)}}" title="${esc(t)}: insert {${esc(n)}} at the cursor${n === 'nruns' ? '' : ` (a part of 4x8: {${esc(n)}[0]}, {${esc(n)}[1]})`}"><code>{${esc(n)}}</code></a>`).join(' ')}</div>` : '';
  const pk = app.runPlot.pick && app.runPlot.pick.i === i ? app.runPlot.pick : null, pq = pk && P.list[pk.k || 0], pd = pq && pq.d;
  const pick = pd && pd.lines[pk.li] && pd.lines[pk.li].pts[pk.pi];
  const byText = r => r.by && pick.runs.some(q => JSON.stringify(q.by) !== JSON.stringify(r.by)) ? ` <span class="meta">${esc(Object.entries(r.by).map(([k, v]) => `${k} = ${v}`).join(', '))}</span>` : '';  // (a point that mixes them)
  const pickHtml = pick ? `<div class="plotpick"><div class="row">${P.panels ? `<span class="meta">${esc(pq.title)}:</span> ` : ''}<b>${esc(pd.lines[pk.li].text)}</b> <span class="meta">at ${esc(p.x)} = ${esc(plotFmt(pick.x))}: ${pick.runs.length} run${pick.runs.length > 1 ? 's' : ''} (${esc(plotLabelY(p) === (p.y || []).join(', ') ? '' : 'the y of each run: ')}${esc(pd.lines[pk.li].y)})</span><button class="small" data-plpickx style="margin-left:auto">Close</button></div>
    <table class="runs"><tr><th>run</th><th class="num">y</th><th></th></tr>${pick.runs.map(r => `<tr><td class="mono">${esc(r.name)}${byText(r)}${r.state && r.state !== 'completed' ? ' ' + badge(r.state) : ''}</td><td class="num mono">${esc(plotFmt(r.y))}</td><td>${plotCurrent(p) ? `<button class="small" data-plout="${r.id}" data-plslug="${esc(r.slug ?? '')}" title="Not to count: out of the results and the plots${r.by ? ', all its results' : ''}, no repeat of its point (as unticking it in Post-process)">Leave out</button>` : ''}</td></tr>`).join('')}</table></div>` : '';
  const set = `<div class="plotctl"><label>x ${sel('x', p.x, xs, 'along the x-axis: a value of the runs, or a number', '180px')}</label><span class="plnames" title="more rows of labels under the x-axis: another value (or number) of the same points, at each of them">also under x ${alsoHtml}</span>${plotScaleCtl(p, 'x', d.cat)}
      <label>y ${yRows}</label><button class="small" data-pyadd title="Another number on the same axis (same unit)">+ y</button>${plotScaleCtl(p, 'y')}
      <label>as ${sel('as', as, PLOT_AS, 'speedup t₀/t and the efficiency take the time at the baseline as t₀, x₀ its x (strong: t₀·x₀/(x·t); weak: t₀/t); per x: the value divided by x (e.g. GFLOP/s per node)')}</label>
      ${as !== 'value' && as !== 'per_x' || p.ideal ? `<label>scaling ${sel('scaling', p.scaling || 'strong', [['strong', 'strong'], ['weak', 'weak']], 'strong: the same problem on more (ideal: t₀·x₀/x); weak: the problem grows with x (ideal: t₀)')}</label>` : ''}
      ${baseHtml}
      ${chk('ideal', 'ideal line', 'the ideal of each line, from its point at the baseline (dashed)')}</div>
    <div class="plotctl"><span class="plnames" title="a plot per value of these (of several: per combination of theirs there is), side by side (columns of them in a row); in each the lines of the series">plot series ${names('panels', pan, ser, 'a plot per value of these, side by side (a plot series); of several a plot per combination there is')}</span>
      ${pan.length ? `<label>columns ${sel('columns', p.columns ?? '', [['', `auto (${Math.min(P.count || 1, 3)})`], ...new Set([1, 2, 3, 4, 5, 6, ...(p.columns > 6 ? [p.columns] : [])]), ...pan.map(k => [k, `one per ${valueTitle(k)}`])], 'the plots in a row, then the next row; or a column per value of one of the plot series: then a row per value of the others')}</label>
        ${chk('share_x', 'shared x', 'one x-axis range in all the plots (its numbers under the bottom row only)')}${chk('share_y', 'shared y', 'one y-axis range in all the plots (its numbers in the left column only)')}
        <label>plot title ${txt('panel_title', plotPanelTitle(pan), '150px', 'the title of each plot: {NAME} of its value filled in; the figure\'s title (title, below) above them all')}</label>` : ''}</div>
    <div class="plotctl"><span class="plnames">series ${names('series', ser, pan, 'a line (and colour) per value of these; of several a line per combination there is')}</span>
      ${fixedHtml ? `<span class="meta">fixed:</span>${fixedHtml}` : ''}</div>
    <div class="plotctl"><label>point ${sel('stat', p.stat || 'mean', [['mean', 'mean'], ['median', 'median'], ['min', 'minimum']], 'how the repeats of a point make the point')}</label>
      <label>error bars ${sel('error', p.error || 'std', PLOT_ERR, 'the spread of the repeats: standard deviation; standard error of the mean (σ/√n); 95% confidence interval of the mean (t-distribution); their minimum and maximum; derived (speedup, efficiency): the relative errors of t₀ and t combined')}</label>
      ${chk('lines', 'lines', 'lines between the points', true)}${chk('markers', 'markers', 'a marker on each point (a shape per line)', true)}
      <label>legend ${sel('legend', p.legend || 'top right', ['top right', 'top left', 'bottom right', 'bottom left', ['outside right', 'outside, right'], ['outside left', 'outside, left'], ['outside above', 'outside, above'], ['outside below', 'outside, below'], 'none'], 'in a corner of the plot (of a plot series: of its first one), or outside: on the right, on the left, above (under the title) or below, one for all the plots, its labels in full. On a phone always below')}</label></div>
    <div class="plotctl"><label>title ${txt('title', p.name, '200px', 'empty: its name; {NAME} of a value with one value in the plot is filled in (e.g. N = {N}), and arithmetic of it as in a placeholder (V = {prod(lattice)})')}</label><label>x label ${txt('xlabel', p.x, '150px', 'e.g. nodes; {NAME} of a value is filled in')}</label>${also.map(k => `<label>${esc(valueTitle(k))} label <input type="text" data-palso="${esc(k)}" value="${esc((p.x_also_labels || {})[k] || '')}" placeholder="${esc(plotAlsoName({...p, x_also_labels: {}}, d, k))}" style="width:130px" spellcheck="false" title="the name of its row under the x-axis (empty: the value with its unit); {NAME} of a value is filled in"></label>`).join('')}<label>y label ${txt('ylabel', plotLabelY({...p, ylabel: ''}), '180px', 'e.g. time per step [s]; {NAME} of a value is filled in')}</label>
      ${P.all.length > 1 || p.label ? `<label>line label ${txt('label', plotLineLabel(p), '170px', 'the label of each line in the legend: {NAME} of its series value, {y} its number, {nruns} its runs, or a value with one value in the plot (a line\'s own label: beside its colour)')}</label>` : ''}</div>
    ${chipsHtml}${colors ? `<div class="plotctl plines">${colors}${resets ? `<span class="row" style="gap:6px">${resets}</span>` : ''}</div>` : ''}
    <div class="plotctl plines">${fnRows}<button class="small" data-pfnadd title="A line y = f(x) drawn into the plot, e.g. 2*x + 1 (its colour, line, markers, label as a line's)">+ function</button></div>`, fig = `<div class="plotfig" data-fig="${i}">${plotFigHtml(p, i, P)}</div>${pickHtml}`;
  // (a phone: the figure first, below it all that sets it, folded)
  return `<div class="plotcard" data-plot="${i}">
    ${head}${plotDataHtml(p)}
    ${small ? `${fig}<details class="plotset" id="pl${i}-set"><summary>Settings, download${off ? ` (${off} line${off > 1 ? 's' : ''} not shown)` : ''}</summary><div class="plotctl">${dl}</div>${set}</details>` : `${set}
    ${fig}`}<div class="plottip"></div></div>`;
}
// the runs of a plot with data of its own (study.toml: data): which, how many; what of it is not there
function plotDataHtml(p) {
  const own = plotOwn(p);
  if (!own) return '';
  return `<div class="meta plotdata" title="The runs this plot takes, whatever the others show: data in its [[plot]] of study.toml (Settings → TOML)">data: <b>${esc(own.name || own.data)}</b>${own.name ? ` (<code>${esc(own.data)}</code>)` : ''}, ${runsN(Object.keys(own.runs).length)}</div>`
    + (own.said.length ? `<div class="banner warn" style="margin:6px 0">${itemsHtml(own.said, x => esc(x))}</div>` : '');
}
function plotFigHtml(p, i, P) {
  figW = phoneW();
  P = P || plotAll(p); app.runPlot.cache[i] = P;
  const warn = (P.warn.length ? `<div class="banner warn" style="margin:6px 0">${itemsHtml(P.warn, x => x)}</div>` : '') + (P.note ? `<p class="meta" style="margin:4px 0">${esc(P.note)}</p>` : '');
  if (P.none) return warn + `<p class="meta" style="padding:8px">${P.none}</p>`;
  return warn + plotFigSvg(p, P, plotDark() ? 'dark' : 'light', true, null, figW ? {w: figW, h: Math.max(250, innerHeight - 90)} : null);
}
// how wide a figure is on a phone: the study's own frame (css/phone.css .plotfig); 0 elsewhere (760, shrunk with its column).
// figW: as those shown are drawn; the phone turned: drawn anew
let figW = 0;
const phoneW = () => isPhone() ? ($('#run-view').clientWidth || innerWidth - 16) - 2 : 0;
// (a finger's places of points overlap: the one nearest to it)
function plotPointAt(c, ev) {
  const far = e => { const r = e.getBoundingClientRect(); return Math.hypot(r.x + r.width / 2 - ev.clientX, r.y + r.height / 2 - ev.clientY); };
  return isPhone() ? [...c.querySelectorAll('[data-pt]')].reduce((a, b) => far(b) < far(a) ? b : a) : ev.target.closest('[data-pt]');
}
export function rerenderPlot() { const el = $('#pl'); if (el) paint(el, plotTabHtml(), {force: true}); }
function rerenderPlotCard(i) {
  if (rerenderPlotCard.busy) return;  // (a field left while the card is drawn anew: its change is in already)
  rerenderPlotCard.busy = true;
  try { plotCardAnew(i); } finally { rerenderPlotCard.busy = false; }
}
function plotCardAnew(i) {
  const c = document.querySelector(`.plotcard[data-plot="${i}"]`);
  if (!c) return rerenderPlot();
  const ae = document.activeElement, k = ae && c.contains(ae) ? focusKey(ae, c) : null, open = [...c.querySelectorAll('details[open][id]')].map(x => x.id);
  c.outerHTML = plotCardHtml(app.runPlot.plots[i], i);
  updatePlotHead();
  const n = document.querySelector(`.plotcard[data-plot="${i}"]`);  // (a dropdown open as it was, the focus where it was: a box by its value, they move)
  for (const id of open) { const x = document.getElementById(id); if (x) x.open = true; }
  if (n && k) refocus(n, k, ae.dataset.pser !== undefined ? n.querySelector(`[data-pser="${ae.dataset.pser}"][value="${CSS.escape(ae.value)}"]`) : undefined);
}
function updatePlotHead() {
  const sv = $('[data-plsave]'), rv = $('[data-plrevert]'), dirty = plotDirty();
  if (sv) { sv.disabled = !dirty || app.runPlot.saving; sv.classList.toggle('busy', !!app.runPlot.saving); } if (rv) rv.disabled = !dirty;
  const m = sv && sv.parentElement.querySelector('.meta'); if (m) m.textContent = plotSaid();
}
export async function loadPlotData() {
  if (!app.runPost || !app.runPost.form || !app.runPlot || app.runPlot.name !== app.runSel) return;
  const seq = app.runPlot.seq = (app.runPlot.seq || 0) + 1;
  const data = dataNow();  // (the runs chosen for all; plots may have data of their own)
  if (data !== app.runPlot.data) app.runPlot.pick = null;
  app.runPlot.data = data;
  if (app.runPlot.out && data !== 'current' && !plotChosen()) { app.runPlot.out = null; app.runPlot.cache = []; }
  app.runPlot.busy = true; if (!app.runPlot.out) rerenderPlot();
  let out;
  try { out = await api(`/api/study/${encodeURIComponent(app.runSel)}/process`, {post: {...ppPost(), combine: ''}, all: true, sets: [...new Set([...app.runPlot.plots.map(p => p.data), data === 'current' ? '' : data].filter(Boolean))]}); }
  catch (e) { out = {error: e.message}; }
  if (seq !== app.runPlot.seq || app.runTab !== 'plot') return;
  app.runPlot.busy = false; app.runPlot.out = out; rerenderPlot(); paintDataBar();
}
// The plots' changes not saved gone (Revert, or leaving them, asked): as saved
// Plot's Save (also Copy…'s Save first): whether they were saved (else said why)
export async function savePlots() {
  const bad = app.runPlot.plots.find(p => !String(p.name || '').trim());
  if (bad) { toast('Each plot needs a name', 6000); return false; }
  const P = app.runPlot, sent = JSON.stringify(P.plots);
  let ok = false;
  P.saving = true; updatePlotHead();
  try {
    const shown = repsArg();
    await api(`/api/study/${encodeURIComponent(app.runSel)}/plots`, {plots: app.runPlot.plots, show_repeats: shown});
    P.orig = sent; ok = true; toast('Plots saved');  // (what is typed since: not saved)
    if (app.runPlot === P) { if (app.runData) app.runData.show_repeats = shown; app.runReps = null; }
    if (app.runTab !== 'settings') app.runFormFor = undefined;  // (else as a change from elsewhere: what is typed there stays)
  }
  catch (e) { toastError(e); }
  P.saving = false; updatePlotHead();
  return ok;
}
export function discardPlots() {
  if (plotsDirty()) { app.runPlot.plots = JSON.parse(app.runPlot.orig); app.runPlot.pick = null; }
}
// Leaving Post-process and Plot (from one to the other: both stay): what is not saved of either asked first; false: refused
export function leavePost() {
  const what = [postDirty() && 'post-processing', plotsDirty() && 'plots'].filter(Boolean);
  if (what.length && !confirm(`Discard the ${what.join(' and the ')} you have not saved?`)) return false;
  discardPost(); discardPlots();
  return true;
}
// --- editing ---
// a plot's series or plot series: one name a text (as it always was), several a list, none no key; a name no longer of the plot
// series: a title that names it gone (of the plot series before)
function plotNamesSet(p, k, ns) {
  if (k === 'panels') {  // (columns: one per value of one of them; Nf, a result for each, ticked beside another: that)
    const b = plotBy().find(n => ns.includes(n));
    if (typeof p.columns === 'string' && !ns.includes(p.columns)) delete p.columns;
    if (b && ns.length > 1 && ns.length > plotNames(p.panels).length && p.columns === undefined) p.columns = b;
  }
  if (k === 'panels' && plotNames(p.panels).some(n => !ns.includes(n) && String(p.panel_title || '').includes(`{${n}`))) delete p.panel_title;
  if (ns.length > 1) p[k] = ns; else if (ns.length) p[k] = ns[0]; else delete p[k];
}
function plotSet(i, k, v) {
  const p = app.runPlot.plots[i];
  if (k === 'series' || k === 'panels') { plotNamesSet(p, k, plotNames(v)); v = p[k]; }
  if (k === 'baseline' && v !== '' && v !== undefined) v = +v;
  if (k === 'x') delete p.baseline;  // (an x of the one before)
  if (k === 'x_also') v = plotNames(v).length ? plotNames(v) : undefined;
  if (/^[xy]_(base|linthresh)$/.test(k) && v !== '' && v !== undefined) v = +v > 0 ? +v : '';
  if (v === '' || v === undefined) delete p[k]; else p[k] = v;
  if (/^[xy]_scale$/.test(k) && v === 'linear') delete p[k];
  if (k === 'x' && plotNames(p.x_also).includes(p.x)) plotSet(i, 'x_also', plotNames(p.x_also).filter(n => n !== p.x));  // (x: no longer under it)
  if (k === 'x_also' && p.x_also_labels) {  // (a row's own name: gone with its row)
    p.x_also_labels = Object.fromEntries(Object.entries(p.x_also_labels).filter(([n]) => plotNames(p.x_also).includes(n)));
    if (!Object.keys(p.x_also_labels).length) delete p.x_also_labels;
  }
  if (k === 'columns' && p.columns !== undefined && !plotNames(p.panels).includes(p.columns)) { const c = Math.round(+p.columns); if (c >= 1) p.columns = c; else delete p.columns; }
  if (k === 'x' || k === 'series' || k === 'panels') {  // (a name is x, a series or a plot series: the last one chosen; what is one of them is no longer fixed, nor what it alone decided with it)
    const now = k === 'x' ? [p.x] : plotNames(p[k]);
    for (const o of ['series', 'panels']) if (o !== k && plotNames(p[o]).some(n => now.includes(n))) plotNamesSet(p, o, plotNames(p[o]).filter(n => !now.includes(n)));
    let f = {...(p.fixed || {})};
    for (const n of [p.x, ...plotNames(p.series), ...plotNames(p.panels)]) if (n) f = fixPaired(f, plotPairs(), n, undefined);
    p.fixed = f;
  }
}
export function wirePlot() {
  document.addEventListener('themechange', rerenderPlot);  // (its colours: the theme's as it was drawn)
  window.addEventListener('resize', () => { if (app.runTab === 'plot' && $('#pl') && phoneW() !== figW) rerenderPlot(); });
  $('#run-view').addEventListener('input', ev => {
    const t = ev.target, c = t.closest('.plotcard');
    if (app.runPlot && c && t.matches('input[data-poff]')) {  // (a line moved sideways: the figure only, the field keeps its focus)
      const i = +c.dataset.plot, p = app.runPlot.plots[i], o = {...(p.offsets || {})}, v = Math.max(-200, Math.min(200, Math.round(+t.value || 0)));
      if (v) o[t.dataset.poff] = v; else delete o[t.dataset.poff];
      if (Object.keys(o).length) p.offsets = o; else delete p.offsets;
      t.classList.toggle('on', !!v);
      const fig = c.querySelector('.plotfig'); if (fig) fig.innerHTML = plotFigHtml(p, i);
      return updatePlotHead();
    }
    if (app.runPlot && c && t.matches('[data-pfn] input[type=text][data-fk]')) {  // (a function's formula, label, range: the figure only)
      const i = +c.dataset.plot, p = app.runPlot.plots[i], j = +t.closest('[data-pfn]').dataset.pfn, f = (p.functions || [])[j];
      if (!f) return;
      if (t.value.trim() || t.dataset.fk === 'expr') f[t.dataset.fk] = t.value.trim(); else delete f[t.dataset.fk];
      if (t.dataset.fk === 'expr') {
        const e = f.expr ? plotExpr(f.expr) : null;
        t.classList.toggle('bad', !!(e && e.error));
        t.title = e && e.error ? e.error : 'a function of x';
        const lab = t.closest('[data-pfn]').querySelector('[data-fk="label"]'); if (lab) lab.placeholder = e && !e.error ? `y = ${e.text}` : 'its label';
      }
      const fig = c.querySelector('.plotfig'); if (fig) fig.innerHTML = plotFigHtml(p, i);
      return updatePlotHead();
    }
    if (!app.runPlot || !c || !t.matches('input[type=text][data-pk], input[type=text][data-plabel], input[type=text][data-palso]')) return;
    const i = +c.dataset.plot;
    if (t.dataset.plabel !== undefined || t.dataset.palso !== undefined) {  // (a line's own label: an empty one is the line label's; a row's under x: the value's)
      const p = app.runPlot.plots[i], [k, n] = t.dataset.palso !== undefined ? ['x_also_labels', t.dataset.palso] : ['labels', t.dataset.plabel], l = {...(p[k] || {})};
      if (t.value.trim()) l[n] = t.value.trim(); else delete l[n];
      if (Object.keys(l).length) p[k] = l; else delete p[k];
      const fig = c.querySelector('.plotfig'); if (fig) fig.innerHTML = plotFigHtml(p, i);
      return updatePlotHead();
    }
    plotSet(i, t.dataset.pk, t.dataset.pk === 'name' ? t.value : t.value.trim());
    if (t.dataset.pk === 'name') app.runPlot.plots[i].name = t.value;
    const fig = c.querySelector('.plotfig'); if (fig) fig.innerHTML = plotFigHtml(app.runPlot.plots[i], i);
    updatePlotHead();
  });
  $('#run-view').addEventListener('focusin', ev => {  // (the text a value chip goes into)
    const t = ev.target;
    if (app.runPlot && t.closest && t.closest('.plotcard') && t.matches('input[type=text]:not([data-pk="name"])')) app.runPlot.lastText = t;
  });
  $('#run-view').addEventListener('change', ev => {
    const t = ev.target;
    if (!app.runPlot || !t.closest('#pl')) return;
    if (t.matches('[data-pladd]')) {
      if (!t.value) return;
      const add = plotDefaults(t.value); plotOpenSplice(app.runPlot.plots.length, 0, ...add.map(() => true));
      app.runPlot.plots.push(...add); t.value = ''; rerenderPlot();
      const cs = document.querySelectorAll('.plotcard'); if (cs.length) cs[cs.length - 1].scrollIntoView({block: 'nearest'});
      return;
    }
    const c = t.closest('.plotcard'); if (!c) return;
    const i = +c.dataset.plot, p = app.runPlot.plots[i];
    if (t.matches('input[type=text], input[data-poff]')) return;
    if (t.matches('[data-pk]')) plotSet(i, t.dataset.pk, t.type === 'checkbox' ? t.checked : t.value);
    else if (t.matches('[data-pser]')) {  // (a name ticked: after those ticked before, in the order ticked)
      const k = t.dataset.pser, was = plotNames(p[k]);
      plotSet(i, k, t.checked ? [...was.filter(n => n !== t.value), t.value] : was.filter(n => n !== t.value));
    }
    else if (t.matches('[data-py]')) { p.y[+t.dataset.py] = t.value; plotStepFix((app.runPlot.out || {}).runs || [], p); }  // (a value of one step's: step fixed to it)
    else if (t.matches('[data-pfix]')) {  // (values that vary together with it: fixed with it, or freed)
      const a = t.dataset.pfix, runs = plotRuns(p), was = p.fixed || {}, v = t.value === '' ? undefined : plotDistinct(runs, a).find(x => String(x) === t.value) ?? t.value;
      const f = fixPaired(was, plotPairs(), a, v, [p.x, ...plotNames(p.series), ...plotNames(p.panels)]);
      for (const k of Object.keys(f)) if (k !== a && f[k] !== was[k]) f[k] = plotAsRun(runs, k, f[k]);
      p.fixed = f;
    }
    else if (t.matches('[data-pline]')) {  // (a line in the plot or not; what is not: kept by its name, as its colour)
      const l = t.dataset.pline, ls = (p.hidden || []).filter(x => x !== l);
      if (!t.checked) ls.push(l);
      if (ls.length) p.hidden = ls.sort(); else delete p.hidden;
    }
    else if (t.matches('[data-pcol]')) p.colors = {...(p.colors || {}), [t.dataset.pcol]: t.value};
    else if (t.matches('[data-plsty], [data-pmk]')) {  // (a line's own line or marker; empty: the plot's)
      const k = t.dataset.plsty !== undefined ? 'line_styles' : 'marker_styles', l = t.dataset.plsty ?? t.dataset.pmk, o = {...(p[k] || {})};
      if (t.value) o[l] = t.value; else delete o[l];
      if (Object.keys(o).length) p[k] = o; else delete p[k];
    }
    else if (t.matches('[data-pfn] [data-fk]')) { const f = (p.functions || [])[+t.closest('[data-pfn]').dataset.pfn]; if (f) f[t.dataset.fk] = t.value; }
    app.runPlot.pick = null;
    unpressed(() => rerenderPlotCard(i));  // (a number left by a click on a button: after it)
  });
  $('#run-view').addEventListener('click', async ev => {
    const t = ev.target;
    if (!app.runPlot || !t.closest('#pl')) return;
    if (t.closest('[data-plrefresh]')) return loadPlotData();
    if (t.closest('[data-plpdf]')) return plotPdfAll();
    if (t.closest('[data-plrevert]')) { discardPlots(); app.runReps = null; return rerenderPlot(); }
    if (t.closest('[data-plsave]')) return savePlots();
    const c = t.closest('.plotcard'); if (!c) return;
    const i = +c.dataset.plot, p = app.runPlot.plots[i];
    const dl = t.closest('[data-pldl]'); if (dl) return plotDownload(i, dl.dataset.pldl);
    if (t.closest('[data-pltog]')) { plotOpenSplice(i, 1, !plotOpen(i)); if (app.runPlot.pick && app.runPlot.pick.i === i) app.runPlot.pick = null; return rerenderPlotCard(i); }
    if (t.closest('[data-plrm]')) { plotOpenSplice(i, 1); app.runPlot.plots.splice(i, 1); app.runPlot.pick = null; return rerenderPlot(); }
    if (t.closest('[data-plcopy]')) {
      const q = JSON.parse(JSON.stringify(p)), names = new Set(app.runPlot.plots.map(x => x.name)); let n = 2; while (names.has(`${p.name} ${n}`)) n++;
      q.name = `${p.name} ${n}`; plotOpenSplice(i + 1, 0, true); app.runPlot.plots.splice(i + 1, 0, q); return rerenderPlot();
    }
    if (t.closest('[data-pyadd]')) { const nums = plotNumbers((app.runPlot.out || {}).runs || [], p); p.y = [...(p.y || []), nums.find(n => !(p.y || []).includes(n)) || nums[0] || 'elapsed_s']; return rerenderPlotCard(i); }
    if (t.closest('[data-pyrm]')) { p.y.splice(+t.closest('[data-pyrm]').dataset.pyrm, 1); return rerenderPlotCard(i); }
    if (t.closest('[data-pallon]')) { delete p.hidden; app.runPlot.pick = null; return rerenderPlotCard(i); }
    if (t.closest('[data-pcolreset]')) { delete p.colors; return rerenderPlotCard(i); }
    if (t.closest('[data-poffreset]')) { delete p.offsets; return rerenderPlotCard(i); }
    if (t.closest('[data-plabreset]')) { delete p.labels; return rerenderPlotCard(i); }
    if (t.closest('[data-pstyreset]')) { delete p.line_styles; delete p.marker_styles; return rerenderPlotCard(i); }
    if (t.closest('[data-pfnadd]')) { p.functions = [...(p.functions || []), {expr: ''}]; rerenderPlotCard(i); const e = document.querySelectorAll(`.plotcard[data-plot="${i}"] [data-pfn] [data-fk="expr"]`); if (e.length) e[e.length - 1].focus(); return; }
    if (t.closest('[data-pfnrm]')) { p.functions.splice(+t.closest('[data-pfnrm]').dataset.pfnrm, 1); if (!p.functions.length) delete p.functions; return rerenderPlotCard(i); }
    const ph = t.closest('[data-plph]');
    if (ph) {  // (a value at the cursor of the text last typed in: the title if none)
      const ae = app.runPlot.lastText && c.contains(app.runPlot.lastText) ? app.runPlot.lastText : c.querySelector('[data-pk="title"]');
      const a = ae.selectionStart ?? ae.value.length, b = ae.selectionEnd ?? a;
      ae.value = ae.value.slice(0, a) + ph.dataset.plph + ae.value.slice(b);
      ae.focus(); ae.setSelectionRange(a + ph.dataset.plph.length, a + ph.dataset.plph.length);
      return ae.dispatchEvent(new Event('input', {bubbles: true}));
    }
    if (t.closest('[data-plpickx]')) { app.runPlot.pick = null; return rerenderPlotCard(i); }
    const out = t.closest('[data-plout]');
    if (out) return dontCount([[+out.dataset.plout, out.dataset.plslug || null]], true);  // (a run left out: as unticking it in Post-process)
    const pt = t.closest('[data-pt]') && plotPointAt(c, ev);
    if (pt) {
      const [k, li, pi] = pt.dataset.pt.split(':').map(Number); app.runPlot.pick = {i, k, li, pi}; rerenderPlotCard(i);
      if (isPhone()) { const e = $(`#pl [data-plot="${i}"] .plotpick`); if (e) e.scrollIntoView({block: 'nearest'}); }  // (its runs, below the figure: in sight)
      return;
    }
  });
  $('#run-view').addEventListener('mousemove', ev => {
    if (!app.runPlot) return;
    const c = ev.target.closest && ev.target.closest('.plotcard'); if (!c) return;
    const tip = c.querySelector('.plottip'), pt = ev.target.closest('[data-pt]');
    if (!tip) return;  // (a closed plot)
    if (!pt) { tip.style.display = 'none'; return; }
    const i = +c.dataset.plot, p = app.runPlot.plots[i], P = app.runPlot.cache[i], [k, li, pi] = pt.dataset.pt.split(':').map(Number);
    const pq = P && P.list[k], l = pq && pq.d.lines[li], q = l && l.pts[pi]; if (!q) return;
    const err = q.hi > q.lo ? (Math.abs(q.hi - q.y - (q.y - q.lo)) < 1e-9 * Math.abs(q.y || 1) ? ` ± ${plotFmt(q.hi - q.y)}` : ` (${plotFmt(q.lo)} – ${plotFmt(q.hi)})`) : '';
    tip.innerHTML = `${P.panels ? `<span class="meta">${esc(pq.title)}</span><br>` : ''}<b>${esc(l.shown)}</b><br>${esc(p.x)} = ${esc(plotFmt(q.x))}${esc(unitOf(p.x) ? ' ' + unitOf(p.x) : '')}<br>${plotAlso(p).filter(k => q.also && q.also[k]).map(k => `${esc(k)} = ${esc(plotAlsoText(k, q.also[k]))}<br>`).join('')}${esc((p.y || []).length > 1 ? l.y : plotLabelY(p).replace(/ \[[^\]]*\]$/, ''))} = <b>${esc(plotFmt(q.y))}</b>${esc(err)}${esc((p.as || 'value') === 'value' && unitOf(l.y) ? ' ' + unitOf(l.y) : '')}<br><span class="meta">${q.n} repeat${q.n > 1 ? 's' : ''}${q.n > 1 && (p.as || 'value') === 'value' ? `, σ ${esc(plotFmt(q.sd))}` : ''} · click: its runs</span>`;
    const r = c.getBoundingClientRect();
    tip.style.display = 'block';
    const x = ev.clientX - r.left + 14, y = ev.clientY - r.top + 14;
    tip.style.left = Math.min(x, r.width - tip.offsetWidth - 6) + 'px'; tip.style.top = y + 'px';
  });
  $('#run-view').addEventListener('mouseleave', () => document.querySelectorAll('.plottip').forEach(t => { t.style.display = 'none'; }), true);
}
