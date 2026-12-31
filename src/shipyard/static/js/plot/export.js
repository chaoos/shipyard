// A plot's downloads: SVG, PNG, PDF, its data (CSV), a matplotlib script; all plots in one PDF
import {app} from '../app.js';
import {toast} from '../lib/toast.js';
import {studyTitle} from '../runs/study.js';
import {PLOT_ERR, PLOT_MARKS, PLOT_PYLS, PLOT_PYMK, plotAlso, plotAlsoText, plotFns, plotLook, plotNames, plotNum, plotTitle, plotXText, plotYText} from './data.js';
import {pdfOf} from './pdf.js';
import {plotAll, plotColor, plotDims, plotFigDims, plotFigSvg, plotOutside, plotScale} from './svg.js';
// --- downloads: made here (light) ---
export function saveBlob(name, blob) { const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000); }
const plotFile = p => `${studyTitle()}-${String(p.name || 'plot').trim()}`.replace(/[^\w.-]+/g, '_');
// figs: [{svg, W, H}], a page each; title: the document's
function pdfSave(name, figs, title) {
  let r;
  try { r = pdfOf(figs, title); }
  catch (e) { return toast(`The PDF could not be made (${e.message}): download the SVG`, {kind: 'error'}); }
  saveBlob(name + '.pdf', new Blob([r.bytes], {type: 'application/pdf'}));
  if (r.odd.length) toast(`PDF: no letters for ${r.odd.join(', ')} in its fonts, shown as ?: the SVG has them`, 8000);
}
const PLOT_CSV = ['series', 'y', 'value', 'low', 'high', 'repeats', 'ideal'];
// a plot series: the column of each of its names' value, as the name (one called like another column: plot, a second such plot_NAME)
function plotPanelCols(p) {
  const used = new Set([...PLOT_CSV, p.x]);
  return plotNames(p.panels).map(k => { const c = !used.has(k) ? k : !used.has('plot') ? 'plot' : `plot_${k}`; used.add(c); return c; });
}
// the values under the x-axis: a column each at the end, as the name (one of the plot series: in its column already; called
// like another column: also_NAME); [[name, column]]
function plotAlsoCols(p, P) {
  const pan = P.panels ? plotNames(p.panels) : [], used = new Set([...PLOT_CSV, p.x, ...(P.panels ? plotPanelCols(p) : [])]);
  return plotAlso(p).filter(k => !pan.includes(k)).map(k => [k, used.has(k) ? `also_${k}` : k]);
}
function plotCsv(p, P) {
  const q = v => /[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v), f = v => plotNum(v) ? String(+v.toPrecision(10)) : '';
  const pan = P.panels ? plotNames(p.panels) : [], also = plotAlsoCols(p, P), rows = [[...(P.panels ? plotPanelCols(p) : []), 'series', 'y', p.x, 'value', 'low', 'high', 'repeats', 'ideal', ...also.map(a => a[1])]];
  for (const pq of P.list) for (const l of pq.d.lines) l.pts.forEach((pt, j) => rows.push([...pan.map(k => pq.v[k] ?? ''), l.data ?? l.text, l.y, P.d.cat ? pt.x : f(pt.x), f(pt.y), f(pt.lo), f(pt.hi), pt.n, l.ideal[j] ? f(l.ideal[j][1]) : '',
    ...also.map(([k]) => (pt.also || {})[k] ? plotAlsoText(k, pt.also[k], true) : '')]));
  return rows.map(r => r.map(q).join(',')).join('\n') + '\n';
}
// the script's legend outside the plots, once they have their place
function pyOutside(p, P, title) {
  const where = p.legend.slice(8), first = P.panels ? 'axes[0][0]' : 'ax', n = plotFigDims(p, P).n;
  const at = (of, place) => `${of}.legend(*ordered(${P.panels ? 'list(handles.values()), list(handles.keys())' : '*ax.get_legend_handles_labels()'}), ${place}, frameon=False, fontsize=9)\n`;
  if (where === 'below') return at('fig', `loc="upper center", bbox_to_anchor=(0.5, 0), ncol=${n}`);
  if (where === 'right') return at(P.grid ? 'fig' : P.panels ? 'axes[0][-1]' : 'ax', `loc="upper left", bbox_to_anchor=(${P.grid ? '1, 0.92' : '1.02, 1'}), borderaxespad=0`);
  if (where === 'left') return at('fig', `loc="upper right", bbox_to_anchor=(0, ${first}.get_position().y1), borderaxespad=0`);
  // (above: the title over it)
  if (!P.panels) return at('legend = ax', `loc="lower left", bbox_to_anchor=(0, 1), borderaxespad=0.2, ncol=${n}`) + (title ? `fig.canvas.draw()
ax.set_title(ax.get_title("left"), loc="left", pad=6 + legend.get_window_extent().height * 72 / fig.dpi)
` : '');
  return `fig.canvas.draw()
top = max(ax.get_tightbbox(fig.canvas.get_renderer()).y1 for ax in axes.flat if ax.get_visible()) / fig.bbox.height
` + at('legend = fig', `loc="lower left", bbox_to_anchor=(${first}.get_position().x0, top), borderaxespad=0.2, ncol=${n}`) + (title ? `fig.canvas.draw()
fig.suptitle(${JSON.stringify(title)}, x=0.01, y=legend.get_window_extent().y1 / fig.bbox.height + 0.01, ha="left", va="bottom", fontweight="bold")
` : '');
}
function plotPy(p, P) {
  const drawn = P.list.filter(q => !q.d.none), columns = Math.min(P.cols, drawn.length);
  if (P.panels && !P.grid) P = {...P, list: drawn, cols: columns, rows: Math.ceil(drawn.length / columns)};  // (a plot of a plot series without points: not in the script; in a grid its place stays empty)
  const d = P.d, xsc = plotScale(p, 'x'), ysc = plotScale(p, 'y');
  const pyScale = (ax, sc, b) => sc.kind === 'log' ? `ax.set_${ax}scale("log"${b !== 10 ? `, base=${b}` : ''})\n`
    : sc.kind === 'symlog' ? `ax.set_${ax}scale("symlog"${b !== 10 ? `, base=${b}` : ''}${sc.lin ? `, linthresh=${sc.lin}` : ''})\n`
    : sc.kind === 'logit' ? `ax.set_${ax}scale("logit")\n` : sc.kind === 'asinh' ? `ax.set_${ax}scale("asinh"${sc.lin ? `, linear_width=${sc.lin}` : ''})\n` : '';
  const has = o => !!o && Object.keys(o).length > 0, ind = t => t.replace(/^(?=.)/gm, '    ');
  const py = v => JSON.stringify(v), name = plotFile(p);
  const loc = {'top right': 'upper right', 'top left': 'upper left', 'bottom right': 'lower right', 'bottom left': 'lower left'}[p.legend || 'top right'];
  const pan = plotNames(p.panels), panKey = q => pan.length > 1 ? pan.map(k => String(q.v[k] ?? '')) : String(q.v[pan[0]] ?? ''), cols = plotPanelCols(p), ls = P.list.flatMap(q => q.d.lines), two = !d.cat && ls.flatMap(l => l.pts).every(q => Number.isInteger(Math.log2(q.x)));
  const colors = {}, marks = {}, styles = {};
  for (const q of P.list) q.d.lines.forEach((l, li) => {  // (a line: the same colour, line and marker in each plot)
    const j = P.at(l, li), lk = plotLook(p, l, j);
    if (!(l.text in colors)) {
      colors[l.text] = plotColor(p, l, j, 'light'); styles[l.text] = PLOT_PYLS[lk.dash];
      marks[l.text] = PLOT_PYMK[lk.mark || (!lk.own && lk.dash !== 'none' && l.pts.length === 1 ? PLOT_MARKS[j % PLOT_MARKS.length] : '')] || '';
    }
  });
  const fns = d.cat ? [] : plotFns(p, P.n, 'light', d.vars), pyNum = v => v === null ? 'None' : String(v);
  const title = plotTitle(p, d), out = plotOutside(p), named = (loc || out) && (P.all.length > 1 || (p.y || []).length > 1 || fns.length > 0), legend = named && loc;
  // (outside the plots, one for all: put there once they have their place, the files as much larger)
  const outside = !named || !out ? '' : `${P.panels ? `handles = {}  # (the legend: each line once)
for ax in ${P.grid ? 'axes.flat' : 'axes.flat[:len(PLOTS)]'}:
    for h, label in zip(*ax.get_legend_handles_labels()):
        handles.setdefault(label, h)
` : ''}${pyOutside(p, P, title)}`, tight = outside ? ', bbox_inches="tight"' : '';
  const places = [], {H, top} = (plotFigSvg(p, P, 'light', false, places), plotDims(p, P)), also = plotAlso(p).length > 0;  // (the rows under the x-axis: where the figure has their labels)
  const axes = `${d.cat ? 'ax.set_xmargin(0.15)\n' : ''}${d.cat ? '' : pyScale('x', xsc, xsc.base || (two ? 2 : 10))}${pyScale('y', ysc, ysc.base || 10)}${ysc.kind === 'log' ? `ax.yaxis.set_major_formatter(LogFormatter(${(ysc.base || 10) !== 10 ? `base=${ysc.base}, ` : ''}labelOnlyBase=False))\nax.yaxis.set_minor_formatter(LogFormatter(${(ysc.base || 10) !== 10 ? `base=${ysc.base}, ` : ''}labelOnlyBase=False, minor_thresholds=(2, 0.6)))\n` : ''}${ysc.kind === 'linear' ? 'ax.set_ylim(bottom=min(0, ax.get_ylim()[0]))\n' : ''}${two && xsc.kind === 'log' && (xsc.base || 2) === 2 && !d.cat ? `ax.set_xticks(sorted({num(r[${py(p.x)}]) for r in ${P.panels && p.share_x ? 'ROWS' : 'rows'}}))\nax.get_xaxis().set_major_formatter(plt.ScalarFormatter())\n` : ''}ax.grid(True, alpha=0.3)\n`;
  const main = !P.panels ? `fig, ax = plt.subplots(figsize=(7.6, ${H / 100}))
draw(ax, ROWS)
${also ? 'also(ax, ALSO)\n' : ''}ax.set_xlabel(XLABEL)
ax.set_ylabel(YLABEL)
ax.set_title(${py(title)}, loc="left")
${legend ? `ax.legend(*ordered(*ax.get_legend_handles_labels()), loc=${py(loc)})\n` : ''}` : `PLOTS = ${py(P.list.filter(q => !q.d.none).map(q => [panKey(q), q.title]))}  # (each plot: its ${pan.join(', ')}, its title)
${P.grid ? `AT = ${py(drawn.map(q => q.k))}  # (its place, row by row: a column per ${p.columns})\n` : ''}${also ? `ALSO = ${py(P.list.map((q, k) => [panKey(q), places[k]]).filter((_, k) => !P.list[k].d.none))}  # (each plot: its key, its rows under the x-axis${p.share_x ? ': shared x, under the bottom row' : ''})\n` : ''}${(({pw}) => `COLUMNS = ${P.cols}
fig, axes = plt.subplots(${P.rows}, COLUMNS, figsize=(${pw / 100 * P.cols}, ${+((H - top) / 100 + (title ? .4 : 0)).toFixed(2)}), sharex=${p.share_x ? 'True' : 'False'}, sharey=${p.share_y ? 'True' : 'False'}, squeeze=False)`)(plotDims(p, P))}
for k, (key, title) in ${P.grid ? 'zip(AT, PLOTS)' : 'enumerate(PLOTS)'}:
    ax = axes[k // COLUMNS][k % COLUMNS]
    draw(ax, [r for r in ROWS if ${pan.length > 1 ? `[${cols.map(c => `r[${py(c)}]`).join(', ')}]` : `r[${py(cols[0])}]`} == key])
${also ? `    also(ax, ALSO[${P.grid ? 'AT.index(k)' : 'k'}][1])\n` : ''}    ax.set_title(title, loc="left", fontsize=11)
    if ${!p.share_x ? 'True' : P.grid ? 'not any(j > k and j % COLUMNS == k % COLUMNS for j in AT)' : 'k + COLUMNS >= len(PLOTS)'}:  # (shared x: under the bottom row only)
        ax.set_xlabel(XLABEL)
        ax.xaxis.set_tick_params(labelbottom=True)
    if ${!p.share_y ? 'True' : P.grid ? 'not any(j < k and j // COLUMNS == k // COLUMNS for j in AT)' : 'k % COLUMNS == 0'}:  # (shared y: in the left column only)
        ax.set_ylabel(YLABEL)
${P.grid ? '        ax.yaxis.set_tick_params(labelleft=True)\nfor k, ax in enumerate(axes.flat):\n    ax.set_visible(k in AT)\n' : 'for ax in axes.flat[len(PLOTS):]:\n    ax.set_visible(False)\n'}${legend ? `handles = {}  # (the legend: each line once, in the first plot)
for ax in ${P.grid ? 'axes.flat' : 'axes.flat[:len(PLOTS)]'}:
    for h, label in zip(*ax.get_legend_handles_labels()):
        handles.setdefault(label, h)
${P.grid ? 'axes.flat[AT[0]]' : 'axes[0][0]'}.legend(*ordered(list(handles.values()), list(handles.keys())), loc=${py(loc)})
` : ''}${title ? `fig.suptitle(${py(title)}, x=0.01, ha="left", fontweight="bold")\n` : ''}`;
  return `#!/usr/bin/env python3
"""${title.replace(/\\/g, '\\\\').replace(/"""/g, '\\"\\"\\"')}: study ${studyTitle()}, as shipyard's tab Plot drew it. python3 ${name}.py writes ${name}.pdf and ${name}.png.
The points: ${PLOT_ERR.find(e => e[0] === (p.error || 'std'))[1]} error bars, ${p.stat || 'mean'} of the repeats (the data below: also the plot's "data" download)${P.panels ? `; a plot per ${pan.join(', ')}` : ''}."""
import csv
import io

import matplotlib.pyplot as plt
${fns.length ? 'from math import cos, e, exp, log, log2, log10, pi, sin, sqrt, tan  # noqa: F401 (the functions\' names)\n' : ''}${has(p.offsets) ? 'from matplotlib.transforms import ScaledTranslation\n' : ''}${ysc.kind === 'log' ? 'from matplotlib.ticker import LogFormatter\n' : ''}
DATA = """${plotCsv(p, P).replace(/\\/g, '\\\\').replace(/"""/g, '\\"\\"\\"')}"""
COLORS = ${py(colors)}
MARKERS = ${py(marks)}  # ("": none)
LINESTYLES = ${py(styles)}
${fns.length ? `FUNCTIONS = [  # (y = f(x), drawn into ${P.panels ? 'each plot' : 'the plot'} over the x of its points, or from, to)
${fns.map(f => `    dict(f=lambda x: ${f.e.py}, label=${py(f.label)}, color=${py(f.c)}, linestyle=${py(PLOT_PYLS[f.look.dash])}, marker=${py(PLOT_PYMK[f.look.mark] || '')}, start=${pyNum(f.from)}, end=${pyNum(f.to)}),`).join('\n')}
]
LOG_X = ${!d.cat && xsc.kind === 'log' ? 'True' : 'False'}  # (the functions' points: evenly along a log x-axis)
` : ''}
CATEGORIES = ${d.cat ? 'True' : 'False'}  # (x: names, not numbers)
XLABEL = ${py(plotXText(p, d))}
YLABEL = ${py(plotYText(p, d))}
${has(p.offsets) ? `OFFSETS = ${py(Object.fromEntries(ls.filter(l => (p.offsets || {})[l.label]).map(l => [l.text, p.offsets[l.label] / 100])))}  # (lines moved sideways by hand, in inches: their values as they are)\n` : ''}
${also && !P.panels ? `ALSO = ${py(places[0])}  # (rows of labels under the x-axis: [its name, [[x, text], …]])\n` : ''}ROWS = list(csv.DictReader(io.StringIO(DATA)))
ORDER = ${py([...new Set([...ls.map(l => l.text), ...fns.map(f => f.label)])])}  # (the legend: the lines, then the functions)
num = lambda v: float(v) if v != "" else float("nan")  # noqa: E731


def ordered(handles, labels):
    """The legend's entries in the order of ORDER."""
    pairs = sorted(zip(handles, labels), key=lambda hl: ORDER.index(hl[1]) if hl[1] in ORDER else len(ORDER))
    return [h for h, _ in pairs], [label for _, label in pairs]

${also ? `
def also(ax, rows):
    """Further labels under the x-axis: rows, [[its name, [[x, text], …]], …]."""
    for i, (name, at) in enumerate(rows):
        for x, text in at:
            ax.annotate(text, (x, 0), xycoords=("data", "axes fraction"), xytext=(0, -40 - 27 * i), textcoords="offset points",
                        ha="center", va="top", fontsize=8, color="0.4")
        ax.annotate(name, (0.5, 0), xycoords="axes fraction", xytext=(0, -50 - 27 * i), textcoords="offset points", ha="center", va="top")

` : ''}
def draw(ax, rows):
    """The lines of a plot: rows, those of DATA in it."""
    for label in dict.fromkeys(r["series"] for r in rows):
        rs = [r for r in rows if r["series"] == label]
        x = [r[${py(p.x)}] if CATEGORIES else num(r[${py(p.x)}]) for r in rs]
        y = [num(r["value"]) for r in rs]
        err = [[v - num(r["low"]) for v, r in zip(y, rs)], [num(r["high"]) - v for v, r in zip(y, rs)]]
        ax.errorbar(x, y, yerr=err, color=COLORS.get(label), marker=MARKERS.get(label) or None, markersize=5,
                    linestyle=LINESTYLES.get(label, "-"), linewidth=1.8, capsize=3, label=label${has(p.offsets) ? `,
                    transform=ax.transData + ScaledTranslation(OFFSETS.get(label, 0), 0, fig.dpi_scale_trans)` : ''})
        if any(r["ideal"] for r in rs):
            ax.plot(x, [num(r["ideal"]) for r in rs], linestyle="--", linewidth=1.2, color=COLORS.get(label), alpha=0.6)
${fns.length ? `    xs = sorted({num(r[${py(p.x)}]) for r in rows if r[${py(p.x)}] != ""})
    for fn in FUNCTIONS:
        lo = fn["start"] if fn["start"] is not None else (xs[0] if xs else None)
        hi = fn["end"] if fn["end"] is not None else (xs[-1] if xs else None)
        if lo is None or hi is None or hi < lo:
            continue
        if LOG_X and lo > 0:
            grid = [lo * (hi / lo) ** (k / 240) for k in range(241)]
        else:
            grid = [lo + (hi - lo) * k / 240 for k in range(241)]
        at = [x for x in xs if lo <= x <= hi]  # (its markers: at the x of the points)
        grid = sorted(set(grid) | set(at))

        def val(x, f=fn["f"]):
            try:
                return float(f(x))
            except (ArithmeticError, ValueError, TypeError):
                return float("nan")
        ax.plot(grid, [val(x) for x in grid], color=fn["color"], linestyle=fn["linestyle"], linewidth=1.6,
                marker=fn["marker"] or None, markevery=[grid.index(x) for x in at], markersize=5, label=fn["label"])
` : ''}${ind(axes)}

${main}fig.tight_layout()
${outside}fig.savefig(${py(name + '.pdf')}${tight})
fig.savefig(${py(name + '.png')}, dpi=200${tight})
`;
}
export function plotDownload(i, kind) {
  const p = app.runPlot.plots[i], P = plotAll(p), name = plotFile(p), {W, H} = plotFigDims(p, P);
  if (P.none) return toast('Nothing to download: the plot has no points');
  if (kind === 'csv') return saveBlob(name + '.csv', new Blob([plotCsv(p, P)], {type: 'text/csv'}));
  if (kind === 'py') return saveBlob(name + '.py', new Blob([plotPy(p, P)], {type: 'text/x-python'}));
  const svg = plotFigSvg(p, P, 'light', false);
  if (kind === 'pdf') return pdfSave(name, [{svg, W, H}], `${studyTitle()}: ${plotTitle(p, P.d) || p.name || 'plot'}`);
  if (kind === 'svg') return saveBlob(name + '.svg', new Blob([svg], {type: 'image/svg+xml'}));
  const img = new Image();
  img.onload = () => {
    const c = document.createElement('canvas'); c.width = W * 2; c.height = H * 2;
    const g = c.getContext('2d'); g.scale(2, 2); g.drawImage(img, 0, 0);
    c.toBlob(b => saveBlob(name + '.png', b), 'image/png');
  };
  img.onerror = () => toast('The PNG could not be made: download the SVG', 6000);
  img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
}
// All plots in one PDF, a page each in their order (closed ones too); those without points left out
export function plotPdfAll() {
  const figs = [];
  let none = 0;
  for (const p of app.runPlot.plots) {
    const P = plotAll(p), {W, H} = plotFigDims(p, P);
    if (P.none) none++; else figs.push({svg: plotFigSvg(p, P, 'light', false), W, H});
  }
  if (!figs.length) return toast(`Nothing to download: ${none > 1 ? 'no plot has' : 'the plot has no'} points`);
  pdfSave(`${studyTitle()}-plots`.replace(/[^\w.-]+/g, '_'), figs, `${studyTitle()}: plots`);
  if (none) toast(`${none} plot${none > 1 ? 's' : ''} without points left out`, 6000);
}
