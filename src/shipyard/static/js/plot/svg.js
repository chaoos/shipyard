// Plots drawn as SVG: ticks, units, scales, axes, the marks, a figure of several
import {app} from '../app.js';
import {esc} from '../lib/util.js';
import {colKeys, ppPost, showUnit} from '../runs/post.js';
import {textWidth} from './pdffont.js';
import {BASE_NAMES, PLOT_INK, PLOT_MARKS, PLOT_PAL, plotAlso, plotAlsoName, plotAlsoText, plotDashAttr, plotData, plotDrawnIn, plotFill, plotFits, plotFns, plotLook, plotMany, plotNames, plotNoBase, plotNum, plotRuns, plotShown, plotTuples, plotTitle, plotUniq, plotXText, plotYText} from './data.js';
// --- drawing: an SVG (its own colours: on the page as the theme, in a download light) ---
function plotTicks(a, b, n = 6) {  // (nice ticks over [a, b])
  const span = b - a || Math.abs(a) || 1, s0 = span / n, mag = 10 ** Math.floor(Math.log10(s0)), f = s0 / mag;
  const step = (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * mag, lo = Math.floor(a / step) * step, hi = Math.ceil(b / step) * step, t = [];
  for (let v = lo; v <= hi + step / 2; v += step) t.push(+v.toPrecision(12));
  return {lo, hi, t};
}
function plotLogTicks(a, b, two) {  // (a log axis over [a, b]: powers of 2, or 1 2 5 × 10ⁿ, thinned)
  let t = [];
  if (two) for (let k = Math.ceil(Math.log2(a) - 1e-9); 2 ** k <= b * (1 + 1e-9); k++) t.push(2 ** k);
  else {
    const dec = Math.log10(b / a), mult = dec > 3 ? [1] : dec > 1.5 ? [1, 3] : [1, 2, 5];
    for (let k = Math.floor(Math.log10(a)); 10 ** k <= b; k++) for (const m of mult) { const v = +(m * 10 ** k).toPrecision(12); if (v >= a * (1 - 1e-9) && v <= b * (1 + 1e-9)) t.push(v); }
  }
  while (t.length > 9) t = t.filter((_, i) => i % 2 === 0);
  return t;
}
export const plotFmt = v => { if (!plotNum(v)) return String(v); const a = Math.abs(v); return a && (a >= 1e5 || a < 1e-3) ? v.toExponential(a >= 1e5 && Number.isInteger(v / 10 ** Math.floor(Math.log10(a))) ? 0 : 1).replace('e+', 'e') : String(+v.toPrecision(4)); };
// Units of the values (Post-process: unit of a value taken or a derived column; as edited there), for labels: bw [GB/s]
export function unitOf(k) {
  const f = app.runPost && app.runPost.name === app.runSel && app.runPost.form, p = f ? ppPost(f) : {extract: [], derive: []}, xs = [...p.extract, ...p.derive], i = colKeys(xs).indexOf(k);
  if (i >= 0) return showUnit(xs[i]);  // (its column's: the unit in the results)
  const u = (app.runData && app.runData.units) || {};
  return u[k] || {elapsed_s: 's', elapsed: 's'}[k] || '';
}
export const withUnit = (n, u) => u && !String(n).endsWith(` [${u}]`) ? `${n} [${u}]` : n;  // (time_M [µs], a name in several units: as it is)
// the units a unit field offers: those of the study's other values first, then common ones
const UNITS = [['time', ['s', 'ms', 'µs', 'ns', 'min', 'h']], ['rate', ['GB/s', 'MB/s', 'GiB/s', 'TB/s', 'MFlop/s', 'GFlop/s', 'TFlop/s', 'Flop/s', 'it/s', 'sites/s']],
               ['size', ['B', 'kB', 'MB', 'GB', 'GiB', 'TB']], ['other', ['%', 'W', 'J', 'Hz', 'GHz', 'iterations']]];
export function unitOpts(f) {
  const used = [...new Set([...(f.extract || []), ...(f.derive || [])].flatMap(x => [x.unit, x.show]).filter(Boolean))];
  return [...used.map(u => [u, 'in this study']), ...UNITS.flatMap(([g, us]) => us.filter(u => !used.includes(u)).map(u => [u, g]))];
}
function plotYUnits(p) {  // (a plot's y label with units: one shared unit at the end, else each its own)
  const ys = p.y || [], us = ys.map(unitOf), one = us.every(u => u === us[0]);
  if ((p.as || 'value') === 'per_x') { const xu = unitOf(p.x); return withUnit(`${ys.join(', ')} / ${p.x}`, one && us[0] ? (xu ? `${us[0]}/${xu}` : us[0]) : ''); }
  return one ? withUnit(ys.join(', '), us[0]) : ys.map((y, i) => withUnit(y, us[i])).join(', ');
}
export const plotLabelY = p => p.ylabel || ({speedup: 'speedup', efficiency: 'parallel efficiency', per_x: plotYUnits(p), value: plotYUnits(p)}[p.as || 'value'] || (p.y || []).join(', '));
export const plotColor = (p, l, i, mode) => (p.colors || {})[l.label] || PLOT_PAL[mode][i % 8];
function plotMark(shape, x, y, r, fill, ring) {
  const st = `fill="${fill}" stroke="${ring}" stroke-width="1.5"`;
  if (shape === 'square') return `<rect x="${x - r * .9}" y="${y - r * .9}" width="${r * 1.8}" height="${r * 1.8}" rx="1" ${st}/>`;
  if (shape === 'triangle') return `<path d="M${x},${y - r * 1.15}L${x + r * 1.1},${y + r * .8}L${x - r * 1.1},${y + r * .8}Z" ${st}/>`;
  if (shape === 'down') return `<path d="M${x},${y + r * 1.15}L${x + r * 1.1},${y - r * .8}L${x - r * 1.1},${y - r * .8}Z" ${st}/>`;
  if (shape === 'diamond') return `<path d="M${x},${y - r * 1.25}L${x + r * 1.05},${y}L${x},${y + r * 1.25}L${x - r * 1.05},${y}Z" ${st}/>`;
  if (shape === 'cross') return `<path d="M${x - r},${y - r}L${x + r},${y + r}M${x - r},${y + r}L${x + r},${y - r}" stroke="${fill}" stroke-width="2.2" fill="none"/>`;
  return `<circle cx="${x}" cy="${y}" r="${r}" ${st}/>`;
}
// An axis's scale, as matplotlib's (x_scale, y_scale): linear, log (base: x_base; none: 10, x: 2
// where the x are powers of 2), symlog (log both ways, linear within ±linthresh: none 2), logit (0 to 1), asinh
// (smooth, linear within about ±linear_width: none 1)
export const PLOT_SCALES = [['linear', 'linear'], ['log', 'log'], ['symlog', 'symlog'], ['logit', 'logit'], ['asinh', 'asinh']];
export const PLOT_SCALE_TIP = 'the axis scale (as matplotlib\'s): linear; log (positive values only); symlog: log both ways, linear around 0 (within ± the linear range), for values of both signs; logit: for fractions between 0 and 1 (log of p/(1−p)); asinh: like symlog, but smooth';
export const PLOT_BASES = [['', 'auto'], ['10', '10'], ['2', '2'], [String(Math.E), 'e']];
export function plotScale(p, ax) {
  const kind = p[ax + '_scale'] || 'linear';
  return {kind: PLOT_SCALES.some(x => x[0] === kind) ? kind : 'linear', base: +p[ax + '_base'] || 0, lin: +p[ax + '_linthresh'] || 0};
}
// a non-linear axis over the values vs: {kind, f (value → axis units), ticks, lo, hi (axis units), label}; null: linear
// (asked, or a value it cannot show: log ≤ 0, logit outside 0 to 1)
function plotAxis(sc, vs, autoBase) {
  const k = sc.kind;
  if (k === 'linear' || !vs.length || (k === 'log' && vs.some(v => v <= 0)) || (k === 'logit' && vs.some(v => v <= 0 || v >= 1))) return null;
  const b = sc.base || autoBase || 10, lb = Math.log(b), c = sc.lin || (k === 'symlog' ? 2 : 1), L = 1 / (1 - 1 / b);
  const f = {log: v => Math.log(v) / lb, logit: v => Math.log10(v / (1 - v)), asinh: v => Math.asinh(v / c),
    symlog: v => Math.abs(v) <= c ? v / c * L : Math.sign(v) * (L + Math.log(Math.abs(v) / c) / lb)}[k];
  const inv = {log: t => b ** t, logit: t => 1 / (1 + 10 ** -t), asinh: t => c * Math.sinh(t),
    symlog: t => Math.abs(t) <= L ? t * c / L : Math.sign(t) * c * b ** (Math.abs(t) - L)}[k];
  const ts = vs.map(f);
  let lo = Math.min(...ts), hi = Math.max(...ts);
  const pad = hi > lo ? (hi - lo) * .06 : .5; lo -= pad; hi += pad;
  let cand = [];  // (the ticks it may have: powers of the base; 1 2 5 × 10ⁿ; 0.5, 0.9, 0.99 …)
  if (k === 'log' && b === 10) cand = plotLogTicks(inv(lo), inv(hi), false);
  else if (k === 'log' || k === 'symlog') {
    for (let e = Math.floor(lo) - 1; e <= Math.ceil(hi) + 1; e++) cand.push(+(b ** e).toPrecision(12));
    if (k === 'symlog') { cand = cand.filter(v => v >= c); cand = [0, c, ...cand, ...cand.map(v => -v), -c]; }
  } else if (k === 'logit') { for (let e = 1; e <= 8; e++) cand.push(10 ** -e, 1 - 10 ** -e); cand.push(.5, .2, .8); }
  else for (let e = -6; e <= 12; e++) for (const m of [1, 2, 5]) { const v = +(m * 10 ** e * (sc.lin || 1)).toPrecision(12); cand.push(v, -v); }
  cand = [...new Set(cand)].filter(v => Number.isFinite(f(v)) && f(v) >= lo - 1e-9 && f(v) <= hi + 1e-9).sort((x, y) => f(x) - f(y));
  const ticks = [], gap = (hi - lo) / 9;
  for (const v of cand) if (!ticks.length || f(v) - f(ticks[ticks.length - 1]) >= gap) ticks.push(v);
  if (ticks.length < 2) { ticks.length = 0; ticks.push(+inv(lo + pad).toPrecision(2), +inv(hi - pad).toPrecision(2)); }
  const bn = b === 10 ? '' : b === 2 ? '₂' : Math.abs(b - Math.E) < 1e-9 ? ' e' : ' ' + b;
  return {kind: k, f, inv, ticks, lo, hi, base: b, lin: c, label: k === 'log' ? (Math.abs(b - Math.E) < 1e-9 ? 'ln' : 'log' + bn) : k === 'symlog' ? 'symlog' + bn : k};
}
// The legend's entries, one below another from ly on
const legendShown = e => e.label.length > 36 && !e.whole ? e.label.slice(0, 35) + '…' : e.label;
const legendWidth = e => Math.ceil(44 + 1.1 * textWidth(legendShown(e), 11.5));  // (system-ui: a little wider than Helvetica)
const legendRow = (e, lx, y, th) => (e.ideal ? `<path d="M${lx + 8},${y}h22" fill="none" stroke="${e.c}" stroke-width="1.5" stroke-dasharray="5 4"/>`
  : (e.look.dash !== 'none' ? `<path d="M${lx + 8},${y}h22" fill="none" stroke="${e.c}" stroke-width="2"${plotDashAttr(e.look.dash)}/>` : '') + (e.look.mark ? plotMark(e.look.mark, lx + 19, y, 4, e.c, th.bg) : ''))
  + `<text x="${lx + 36}" y="${y + 4}" font-size="11.5" fill="${th.ink}">${esc(legendShown(e))}</text>`;
// Below the figure (W wide, y0 high) or above its plots (from y0 on), as many beside each other as there is room for; cols: in columns
// of one width, from the y-axis on (a phone: each as wide as it is, over the whole width): {svg, w: 0, h (how much higher the figure is), n (columns)}
function legendAcross(ent, W, y0, th, cols) {
  const x0 = cols ? 62 : 8, es = ent.map(q => ({...q, label: plotCut(q.label, 11.5, W - x0 - 44), whole: true})), one = cols ? Math.max(...es.map(legendWidth)) : 0;
  let x = x0, y = y0 + 10, svg = '';
  for (const e of es) {
    const w = one || legendWidth(e);
    if (x > x0 && x + w > W - 4) { x = x0; y += 20; }
    svg += legendRow(e, x, y, th); x += w + 6;
  }
  return {svg, w: 0, h: y - y0 + 16, n: Math.max(1, Math.floor((W - 4 - x0 + 6) / (one + 6)))};
}
// Beside it (H high), from x on, one below another from top on: {svg, w (how much wider the figure is), h (higher: more of them than it has room for)}
function legendBeside(ent, x, H, top, th) {
  const es = ent.map(q => ({...q, label: plotCut(q.label, 11.5, 360), whole: true}));
  return {svg: es.map((e, i) => legendRow(e, x, top + 8 + 18 * i, th)).join(''), w: Math.max(...es.map(legendWidth)), h: Math.max(0, top + 18 * es.length + 8 - H)};
}
// (a text in lines of at most w px; one line cut to it)
const wide = (t, size) => 1.1 * textWidth(t, size);
function plotLines(text, size, w) {
  const out = [];
  for (const t of text.split(' ')) { const l = out.length ? `${out[out.length - 1]} ${t}` : t; if (out.length && wide(l, size) <= w) out[out.length - 1] = l; else out.push(t); }
  return out;
}
const plotCut = (t, size, w) => { if (wide(t, size) <= w) return t; while (t.length > 1 && wide(t + '…', size) > w) t = t.slice(0, -1); return t + '…'; };
// The rows under the x-axis (x_also), below its label: a thin axis each, a mark where its points are (of all lines; those
// within 1 px one place, their values together), the values of those that have room from the left (the same places in each
// row; the last one always), its name. y0: the x-axis; out: [[name, [[x, text]]]] (the script's)
function plotAlsoSvg(p, d, ks, lines, sx, y0, x0, x1, th, out) {
  const at = [], R = v => Math.round(v * 10) / 10;
  const pts = lines.flatMap(l => l.pts).filter(q => q.also && ks.some(k => k in q.also)).map(q => ({X: sx(q.x), q})).filter(a => Number.isFinite(a.X)).sort((a, b) => a.X - b.X);
  for (const {X, q} of pts) {
    let a = at[at.length - 1];
    if (!a || X - a.X > 1) at.push(a = {X, x: q.x, vs: {}});
    for (const k of ks) if (q.also[k]) a.vs[k] = [...(a.vs[k] || []), ...q.also[k]];
  }
  for (const a of at) { a.t = ks.map(k => a.vs[k] ? plotAlsoText(k, plotUniq(a.vs[k])) : ''); a.w = Math.max(...a.t.map(t => 1.1 * textWidth(t, 11))); }  // (system-ui: a little wider than Helvetica)
  const room = (a, b) => b.X - a.X >= (a.w + b.w) / 2 + 6, keep = [], last = at[at.length - 1];
  for (const a of at) if (!keep.length || room(keep[keep.length - 1], a)) keep.push(a);
  if (last && keep[keep.length - 1] !== last) { while (keep.length && !room(keep[keep.length - 1], last)) keep.pop(); keep.push(last); }
  let svg = '';
  ks.forEach((k, i) => {
    const y = y0 + 46 + 32 * i, name = plotAlsoName(p, d, k);
    svg += `<line x1="${x0}" x2="${x1}" y1="${y}" y2="${y}" stroke="${th.axis}"/>`;
    for (const a of at) if (a.vs[k]) svg += `<line x1="${R(a.X)}" x2="${R(a.X)}" y1="${y - 3}" y2="${y}" stroke="${th.muted}"/>`;
    for (const a of keep) if (a.t[i]) svg += `<text x="${R(a.X)}" y="${y + 12}" text-anchor="middle" font-size="11" fill="${th.muted}">${esc(a.t[i])}</text>`;
    svg += `<text x="${(x0 + x1) / 2}" y="${y + 26}" text-anchor="middle" font-size="12" fill="${th.muted}">${esc(name)}</text>`;
    if (out) out.push([name, keep.filter(a => a.t[i]).map(a => [a.x, a.t[i]])]);
  });
  return svg;
}
// o (a plot of a plot series): k its index (data-pt="k:line:point"), at [x, y] in the figure, title, idx (line label →
// its index in all: the same colour and marker in each), cat, cats, xv, yv (shared axes: all the plots' values in its
// range), noXLab, noYLab (shared: the ticks' numbers and the label once, bottom row, left column), ent (the legend in it; none: none),
// over (left free between its title and the plot, of H: a legend above it),
// alsoN (the rows under the x-axis it has room for; none: all), alsoLines (their points: shared x, of all the column's plots),
// places (an array: the rows' places pushed, the script's), small (on a phone, W wide on the screen as here: less at its sides, its
// title in lines, its ticks named where there is room; its height put in: h)
function plotSvg(p, d, mode, W = 760, H = 440, hit = true, o = {}) {
  const th = PLOT_INK[mode], L = d.lines, xe = v => esc(String(v));
  const title = o.title !== undefined ? o.title : plotTitle(p, d), cat = o.cat ?? d.cat, cats = o.cats || d.cats;
  const gi = (l, li) => (o.idx ? o.idx.get(l.label) : l.at) ?? li;
  const also = plotAlso(p), nA = o.alsoN ?? also.length;
  const sm = !!o.small, names = sm && title ? plotLines(title, 14, W - 20) : [], catT = v => String(plotShown(p.x, v));
  const ml = sm ? 52 : 70, mr = sm ? 10 : 20, pw = W - ml - mr;
  const room = sm && cat ? pw / cats.length : 0, tilt = room && cats.some(c => wide(catT(c), 11) > room - 6), tiltW = tilt ? Math.min(110, Math.max(...cats.map(c => wide(catT(c), 11)))) : 0;  // (names that do not fit beside each other: at a slant)
  if (sm && !o.at) { H += Math.round(.6 * tiltW); o.small.h = H; }
  const mt = (sm && title ? 14 + 18 * names.length : title ? 36 : 14) + (o.over || 0), mb = 48 + 32 * nA + Math.round(.6 * tiltW), ph = H - mt - mb;
  const font = 'font-family="system-ui, -apple-system, Segoe UI, Helvetica, Arial, sans-serif"';
  let svg = `<svg xmlns="http://www.w3.org/2000/svg"${o.at ? ` x="${o.at[0]}" y="${o.at[1]}"` : ''} viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" ${font}><rect width="${W}" height="${H}" fill="${th.bg}"/>`;
  if (sm) names.forEach((t, i) => { svg += `<text x="10" y="${19 + 18 * i}" font-size="14" font-weight="600" fill="${th.ink}">${xe(t)}</text>`; });
  else if (title) svg += `<text x="${ml}" y="22" font-size="14" font-weight="600" fill="${th.ink}">${xe(title)}</text>`;
  const pts = L.flatMap(l => l.pts), ideal = L.flatMap(l => l.ideal);
  const fns = cat ? [] : plotFns(p, o.idx ? o.idx.size : (d.order || L).length, mode, d.vars);  // (y = f(x): over the x of the points, or its own range)
  // x
  const xsAll = cat ? [] : [...pts.map(q => q.x), ...(o.xv || []), ...fns.flatMap(f => [f.from, f.to]).filter(plotNum)];
  const xax = cat ? null : plotAxis(plotScale(p, 'x'), [...xsAll, ...ideal.map(i => i[0])].filter(plotNum), xsAll.length && xsAll.every(x => Number.isInteger(Math.log2(x))) ? 2 : 10);
  let sx, xt;
  if (cat) { const n = cats.length; sx = v => ml + pw * (cats.indexOf(String(v)) + .5) / n; xt = cats; }
  else {
    const xs = xsAll;
    let a = Math.min(...xs), b = Math.max(...xs);
    if (xax) {
      xt = xax.ticks;
      sx = v => ml + pw * (xax.f(v) - xax.lo) / (xax.hi - xax.lo);
    } else {
      if (a === b) { a -= 1; b += 1; }
      const tk = plotTicks(a, b, 7), pad = (b - a) * .04;
      a = Math.min(tk.lo, a - pad); b = Math.max(tk.hi, b + pad); xt = tk.t.filter(t => t >= a && t <= b);
      sx = v => ml + pw * (v - a) / (b - a);
    }
  }
  // the functions' points: evenly along the x-axis as drawn (a log one too); their markers at the x of the points
  const ysc = plotScale(p, 'y').kind, yOk = v => plotNum(v) && (ysc !== 'log' || v > 0) && (ysc !== 'logit' || v > 0 && v < 1);
  const dxs = [...new Set(pts.map(q => q.x).filter(plotNum))].sort((u, v) => u - v);
  for (const fn of fns) {
    const lo = fn.from ?? dxs[0], hi = fn.to ?? dxs[dxs.length - 1];
    fn.pts = []; fn.marks = [];
    if (!plotNum(lo) || !plotNum(hi) || hi < lo) continue;
    const ok = x => !xax || (xax.kind !== 'log' || x > 0) && (xax.kind !== 'logit' || x > 0 && x < 1);
    const at = xax && ok(lo) && ok(hi) ? k => xax.inv(xax.f(lo) + (xax.f(hi) - xax.f(lo)) * k / 240) : k => lo + (hi - lo) * k / 240;
    const val = x => { try { const v = fn.e.f(x); return yOk(v) ? v : null; } catch { return null; } };
    for (let k = 0; k <= 240; k++) { const x = at(k); fn.pts.push([x, ok(x) ? val(x) : null]); }
    if (fn.look.mark) fn.marks = dxs.filter(x => x >= lo && x <= hi).map(x => [x, val(x)]).filter(q => q[1] !== null);
  }
  // y
  const ys = [...pts.flatMap(q => [q.lo, q.hi, q.y]), ...ideal.map(i => i[1]), ...(o.yv || []), ...fns.flatMap(f => f.pts.map(q => q[1]))].filter(plotNum);
  const yax = plotAxis(plotScale(p, 'y'), ys, 10);
  let ya = Math.min(...ys), yb = Math.max(...ys), sy, yt;
  if (yax) {
    yt = yax.ticks;
    sy = v => mt + ph - ph * (yax.f(v) - yax.lo) / (yax.hi - yax.lo);
  } else {
    if (ya >= 0) ya = 0;
    if (ya === yb) { yb = ya + 1; }
    yb += (yb - ya) * .03;  // (a point on top: not on the edge)
    const tk = plotTicks(ya, yb, 6); ya = tk.lo; yb = tk.hi; yt = tk.t;
    sy = v => mt + ph - ph * (v - ya) / (yb - ya);
  }
  const R = v => Math.round(v * 10) / 10;
  let last = -1e9;
  const named = !sm || cat ? xt : xt.filter(t => { const w = wide(plotFmt(t), 11) / 2, x = sx(t); if (x - w < last + 5) return false; last = x + w; return true; });  // (the ticks with their number)
  const catText = t => tilt ? `<text transform="translate(${R(sx(t)) + 4} ${mt + ph + 14}) rotate(-37)" text-anchor="end" font-size="11" fill="${th.muted}">${xe(plotCut(catT(t), 11, Math.min(tiltW, (sx(t) + 2) / .8)))}</text>` : null;
  // grid, axes, ticks
  for (const t of yt) svg += `<line x1="${ml}" x2="${ml + pw}" y1="${R(sy(t))}" y2="${R(sy(t))}" stroke="${th.grid}" stroke-width="1"/>${o.noYLab ? '' : `<text x="${ml - 8}" y="${R(sy(t)) + 4}" text-anchor="end" font-size="11" fill="${th.muted}">${xe(plotFmt(t))}</text>`}`;
  for (const t of xt) svg += `<line x1="${R(sx(t))}" x2="${R(sx(t))}" y1="${mt}" y2="${mt + ph}" stroke="${th.grid}" stroke-width="1"/>${o.noXLab || !named.includes(t) ? '' : catText(t) || `<text x="${R(sx(t))}" y="${mt + ph + 17}" text-anchor="middle" font-size="11" fill="${th.muted}">${xe(cat ? (s => s.length > 14 ? s.slice(0, 13) + '…' : s)(String(plotShown(p.x, t))) : plotFmt(t))}</text>`}`;
  svg += `<line x1="${ml}" x2="${ml + pw}" y1="${mt + ph}" y2="${mt + ph}" stroke="${th.axis}"/><line x1="${ml}" x2="${ml}" y1="${mt}" y2="${mt + ph}" stroke="${th.axis}"/>`;
  const said = (t, w) => sm ? plotCut(t, 12, w) : t, y1 = mt + ph + Math.round(.6 * tiltW);
  if (!o.noXLab) svg += `<text x="${ml + pw / 2}" y="${y1 + 38}" text-anchor="middle" font-size="12" fill="${th.muted}">${xe(said(plotXText(p, d) + (xax ? ` (${xax.label})` : ''), pw))}</text>`;
  if (!o.noXLab && nA) svg += plotAlsoSvg(p, d, also, o.alsoLines || L, sx, y1, ml, ml + pw, th, o.places);
  if (!o.noYLab) svg += `<text transform="translate(${sm ? 12 : 16} ${mt + ph / 2}) rotate(-90)" text-anchor="middle" font-size="12" fill="${th.muted}">${xe(said(plotYText(p, d) + (yax ? ` (${yax.label})` : ''), ph + 40))}</text>`;
  const cid = 'pc' + Math.random().toString(36).slice(2, 9);
  svg += `<clipPath id="${cid}"><rect x="${ml}" y="${mt - 6}" width="${pw}" height="${ph + 12}"/></clipPath><g clip-path="url(#${cid})">`;
  L.forEach((l, li) => {  // (ideal lines first: under the data)
    if (l.ideal.length > 1) svg += `<path d="${l.ideal.map((q, i) => `${i ? 'L' : 'M'}${R(sx(q[0]))},${R(sy(q[1]))}`).join('')}" fill="none" stroke="${plotColor(p, l, gi(l, li), mode)}" stroke-width="1.5" stroke-dasharray="5 4" opacity=".55"/>`;
  });
  const dx = l => +((p.offsets || {})[l.label]) || 0;  // (a line moved sideways by hand, in pixels of the 760 wide plot)
  const ox = W / 760;
  for (const fn of fns) {  // (the functions: under the data; a gap where it has no value)
    let dpath = '', on = false;
    for (const [x, y] of fn.pts) { if (y === null) { on = false; continue; } dpath += `${on ? 'L' : 'M'}${R(sx(x))},${R(sy(y))}`; on = true; }
    if (dpath && fn.look.dash !== 'none') svg += `<path d="${dpath}" fill="none" stroke="${fn.c}" stroke-width="1.8" stroke-linejoin="round"${plotDashAttr(fn.look.dash)}/>`;
    for (const [x, y] of fn.marks) svg += plotMark(fn.look.mark, R(sx(x)), R(sy(y)), 4.5, fn.c, th.bg);
  }
  L.forEach((l, li) => {
    const c = plotColor(p, l, gi(l, li), mode), sxl = x => sx(x) + dx(l) * ox, lk = plotLook(p, l, gi(l, li));
    const mk = lk.mark || (!lk.own && lk.dash !== 'none' && l.pts.length === 1 ? PLOT_MARKS[gi(l, li) % PLOT_MARKS.length] : null);  // (one point, no marker of its own: shown)
    if (lk.dash !== 'none' && l.pts.length > 1) svg += `<path d="${l.pts.map((q, i) => `${i ? 'L' : 'M'}${R(sxl(q.x))},${R(sy(q.y))}`).join('')}" fill="none" stroke="${c}" stroke-width="2" stroke-linejoin="round"${plotDashAttr(lk.dash)}/>`;
    for (const q of l.pts) if (q.hi > q.lo && (!yax || (yax.kind !== 'log' || q.lo > 0) && (yax.kind !== 'logit' || q.lo > 0 && q.hi < 1))) { const x = R(sxl(q.x)); svg += `<path d="M${x},${R(sy(q.lo))}V${R(sy(q.hi))}M${x - 4},${R(sy(q.lo))}h8M${x - 4},${R(sy(q.hi))}h8" stroke="${c}" stroke-width="1.5" fill="none"/>`; }
    for (const q of l.pts) svg += mk ? plotMark(mk, R(sxl(q.x)), R(sy(q.y)), 4.5, c, th.bg) : '';
  });
  svg += '</g>';
  if (hit) L.forEach((l, li) => l.pts.forEach((q, pi) => { svg += `<circle cx="${R(sx(q.x) + dx(l) * ox)}" cy="${R(sy(q.y))}" r="${sm ? 17 : 11}" fill="transparent" data-pt="${o.k || 0}:${li}:${pi}" style="cursor:pointer"/>`; }));
  // legend
  const ent = o.ent || [], where = p.legend || 'top right';
  if (ent.length) {
    const lw = Math.min(280, Math.max(...ent.map(legendWidth))), lh = 8 + 18 * ent.length;
    const lx = where.endsWith('left') ? ml + 10 : ml + pw - lw - 10, ly = where.startsWith('top') ? mt + 8 : mt + ph - lh - 8;
    svg += `<rect x="${lx}" y="${ly}" width="${lw}" height="${lh}" rx="5" fill="${th.bg}" fill-opacity=".88" stroke="${th.grid}"/>`;
    ent.forEach((e, i) => { svg += legendRow(e, lx, ly + 15 + 18 * i, th); });
  }
  return svg + '</svg>';
}
// A plot, or a plot series (panels: a plot per value of p.panels, of several names per combination of theirs there is, side
// by side, columns of them in a row): {d (the plot of all its runs: its title, the values of its texts), list: [{v ({name:
// value} of the plot), d, title}] (one: the plot; without those that have no line ticked), lines (each label once), all (with
// those not ticked, in their order), at (a line and its place in lines → that of its colour and
// marker, the same in every plot; idx: by its label, of a plot series), n (how many those are), cols, rows, warn, none, panels}
export const plotPanelTitle = pan => pan.map(k => `${k} = {${k}}`).join(' · ');
export function plotAll(p) {
  const pan = plotNames(p.panels);
  if (!pan.length) { const d = plotData(p); return {d, list: [{d}], lines: d.lines, all: d.all, at: (l, j) => l.at ?? j, n: d.order.length, cols: 1, rows: 1, warn: [...d.warn, ...(d.none ? [] : plotNoBase(p, [{d}])), ...plotMany(d.lines.length), ...plotAlsoNone(p, d.lines)], note: d.note, none: d.none, panels: false}; }
  const fixed = {...(p.fixed || {})}; for (const k of pan) delete fixed[k];
  const all = plotData({...p, fixed}), names = all.cat && p.baseline !== undefined, runs = plotRuns(p).filter(r => plotFits(r, fixed));
  const every = all.none ? [] : plotTuples(runs, pan).map(v => {
    const pd = plotData({...p, baseline: names ? undefined : p.baseline, fixed: {...fixed, ...v}});  // (names in one of the plots: names in all)
    return {v, d: pd, title: plotFill(p.panel_title || plotPanelTitle(pan.filter(k => k in v)), {...(pd.vars || all.vars || {}), ...Object.fromEntries(pan.map(k => [k, k in v ? plotShown(k, v[k]) : '–']))})};
  }), list = every.filter(q => !q.d.off);
  // (a line the baseline leaves out of one plot, not of all: the figure's texts, {nruns}, of what is drawn)
  const d = list.some(q => q.d.noBase.length) && list.some(q => !q.d.none) ? plotData({...p, fixed}, plotDrawnIn(list)) : all;
  const once = ls => { const seen = new Map(); for (const l of ls) if (!seen.has(l.label)) seen.set(l.label, l); return [...seen.values()]; };
  const lines = once([...d.lines, ...list.flatMap(q => q.d.lines)]), n = list.length, grid = plotGrid(p, pan, list), cols = grid ? grid.cols : Math.max(1, Math.min(Math.round(+p.columns) || Math.min(n, 3), n || 1)), places = grid ? grid.list : list;
  const none = d.none || (!n ? every.length ? every[0].d.none : `No run has a value of ${pan.length > 1 ? 'each of ' : ''}${pan.map(k => `<code>${esc(k)}</code>`).join(', ')}.` : list.every(q => q.d.none) ? list[0].d.none : null);
  const idx = new Map([...new Set([d, ...every.map(q => q.d)].flatMap(x => x.order))].map((l, j) => [l, j]));
  const those = once([...lines, ...all.all, ...every.flatMap(q => q.d.all)]).sort((a, b) => idx.get(a.label) - idx.get(b.label));
  return {d, list: places, lines, all: those, idx, at: (l, j) => idx.get(l.label) ?? j, n: idx.size, cols, rows: Math.ceil(places.length / cols), panels: true, grid: !!grid, count: n, none, note: d.note,
    warn: [...new Set([...(names ? [BASE_NAMES] : []), ...list.flatMap(q => q.d.warn)]), ...(none ? [] : plotNoBase(p, list)), ...plotMany(lines.length), ...plotAlsoNone(p, list.flatMap(q => q.d.lines))]};
}
// the plots of a plot series (columns = one of its names, Nf) in a grid: a column per value of it, a row per combination of the others
// (step); one without a value of it (its step has none): in the first column of a row of its own. {cols, list: row by row, k: its
// place there; a place without a plot: hole}; null: so many in a row
function plotGrid(p, pan, list) {
  const c = p.columns;
  if (!pan.includes(c) || !list.length) return null;
  const vals = plotUniq(list.map(q => q.v[c])), row = q => [...pan.filter(k => k !== c).map(k => String(q.v[k])), c in q.v].join('\u0000'), out = [], cols = Math.max(1, vals.length);
  const hole = () => ({hole: true, v: {}, title: '', d: {none: ' ', lines: [], all: [], order: [], noBase: [], warn: []}});
  for (const r of new Set(list.map(row))) {
    const mine = list.filter(q => row(q) === r);
    for (let j = 0; j < cols; j++) out.push(mine.find(q => c in q.v ? q.v[c] === vals[j] : !j) || hole());
  }
  return {cols, list: out.map((q, k) => ({...q, k}))};
}
// a row under the x-axis no point has a value of: said (its name stays, empty)
const plotAlsoNone = (p, ls) => ls.length ? plotAlso(p).filter(k => !ls.some(l => l.pts.some(q => q.also && k in q.also))).map(k => `no value of <code>${esc(k)}</code> in these runs`) : [];
// the size of the figure: a plot 760 × 440; a plot series: each plot smaller the more in a row, a title on top; each row
// under the x-axis 32 higher (the plot itself as large): of a plot series the rows of plots with them (shared x: the bottom
// one of each column), rh: their heights
const plotAlsoHere = (p, P, k) => !P.list[k].d.none && (!p.share_x || !P.list.some((q, j) => j > k && (j - k) % P.cols === 0 && !q.d.none));  // (a plot of a plot series with its x-axis' numbers, label, rows: shared, the last one drawn of its column)
export function plotDims(p, P, small = null) {
  const n = 32 * plotAlso(p).length;
  if (small && !P.panels) return {W: small.w, H: Math.round(Math.min(small.w * .8, small.h)) + n};
  if (!P.panels) return {W: 760, H: 440 + n};
  const pw = small ? small.w / P.cols : P.cols === 1 ? 760 : P.cols === 2 ? 540 : 430, ph = small ? Math.round(Math.min(pw * .85, small.h)) : P.cols === 1 ? 400 : 340;
  const top = !plotTitle(p, P.d) ? 6 : small ? 12 + 20 * plotLines(plotTitle(p, P.d), 16, small.w - 20).length : 34;
  const rh = [...Array(P.rows).keys()].map(r => ph + (P.list.some((_, k) => Math.floor(k / P.cols) === r && plotAlsoHere(p, P, k)) ? n : 0));
  return {pw, ph, top, rh, W: pw * P.cols, H: top + rh.reduce((a, b) => a + b, 0)};
}
// The legend's entries: the lines (each once), the functions, the ideal one. None for one line alone (one of several y, or
// the only one ticked: named)
function plotLegend(p, P, mode) {
  const ent = [...P.lines.map((l, j) => ({label: l.text, c: plotColor(p, l, P.at(l, j), mode), look: plotLook(p, l, P.at(l, j))})),
    ...(P.d.cat ? [] : plotFns(p, P.n, mode, P.d.vars).map(f => ({label: f.label, c: f.c, look: f.look})))];
  if (P.list.some(q => q.d.lines.some(l => l.ideal.length > 1))) ent.push({label: 'ideal', c: PLOT_INK[mode].muted, ideal: true});
  return p.legend !== 'none' && (ent.length > 1 || (p.y || []).length > 1 || P.all.length > P.lines.length) ? ent : [];
}
// The legend outside the plot, one for all the plots of a plot series: below them, above (under the title), or on the right or left from
// the first row's top on; a phone's always below. {svg, w, h}: how much wider, higher the figure (W × H, plotDims) is with it, x, y: how
// far the plots move for it; none: 0
export const plotOutside = p => String(p.legend || '').startsWith('outside');
function legendOutside(p, P, mode, W, H, small) {
  const ent = small || plotOutside(p) ? plotLegend(p, P, mode) : [], th = PLOT_INK[mode];
  if (!ent.length) return {svg: '', w: 0, h: 0, x: 0, y: 0};
  if (small || p.legend === 'outside below') return {...legendAcross(ent, W, H, th, !small), x: 0, y: 0};
  const title = plotTitle(p, P.d);
  if (p.legend === 'outside above') { const a = legendAcross(ent, W, title ? 30 : 2, th, true); return {...a, x: 0, y: a.h}; }
  const left = p.legend === 'outside left', b = legendBeside(ent, left ? 0 : W - 10, H, P.panels ? plotDims(p, P).top + 36 : title ? 36 : 14, th);
  return {...b, x: left ? b.w : 0, y: 0};
}
// the size of the figure with its legend (a download's); n: the columns of one below or above it
export function plotFigDims(p, P) { const {W, H} = plotDims(p, P), lg = legendOutside(p, P, 'light', W, H); return {W: W + lg.w, H: H + lg.h, n: lg.n}; }
const figOpen = (W, H, th, max = W) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" style="max-width:${max}px" font-family="system-ui, -apple-system, Segoe UI, Helvetica, Arial, sans-serif"><rect width="${W}" height="${H}" fill="${th.bg}"/>`;
// The figure (SVG): the plot, or the plots of a plot series in a grid; shared x, y: one range in all (the numbers once).
// places: an array, the places of the rows under the x-axis of each plot (k) put in (the script's)
// small: {w, h}, on a phone: drawn as wide as it is shown (its texts then of a size to read), at most h high (each plot), the
// plots of a plot series below one another where they have no room beside each other, the legend below them all
export function plotFigSvg(p, P, mode, hit = true, places = null, small = null) {
  const inIt = small || plotOutside(p) ? null : plotLegend(p, P, mode);
  if (!P.panels) {
    const {W, H} = plotDims(p, P, small), o = {ent: inIt, places: places ? (places[0] = []) : undefined, small: small && {}};
    let lg = small ? null : legendOutside(p, P, mode, W, H, small);
    const one = plotSvg(p, P.d, mode, W, H + (lg ? lg.y : 0), hit, lg && lg.svg ? {...o, at: [lg.x, 0], over: lg.y} : o), h = small ? o.small.h : H;
    if (small) lg = legendOutside(p, P, mode, W, h, small);  // (as high as it came to be)
    else if (!lg.svg) return one;
    return figOpen(W + lg.w, h + lg.h, PLOT_INK[mode], small ? W : Math.round((W + lg.w) * 860 / 760)) + one + lg.svg + '</svg>';  // (the plot as large as without it: css/study.css .plotfig)
  }
  if (small) { const cols = Math.max(1, Math.min(P.cols, Math.floor(small.w / 340))), list = cols < P.cols ? P.list.filter(q => !q.hole) : P.list; P = {...P, list, cols, rows: Math.ceil(list.length / cols)}; }  // (a grid that has no room: its plots one after another)
  const th = PLOT_INK[mode], {pw, ph, top, rh, W, H} = plotDims(p, P, small), title = plotTitle(p, P.d), nA = plotAlso(p).length;
  const ls = P.list.flatMap(q => q.d.lines), pts = ls.flatMap(l => l.pts), ideal = ls.flatMap(l => l.ideal);
  const cat = P.d.cat, xv = p.share_x && !cat ? [...pts.map(q => q.x), ...ideal.map(i => i[0])].filter(plotNum) : null;
  const yv = p.share_y ? [...pts.flatMap(q => [q.lo, q.hi, q.y]), ...ideal.map(i => i[1])].filter(plotNum) : null;
  const lg = legendOutside(p, P, mode, W, H, small);
  let svg = figOpen(W + lg.w, H + lg.h, th) + lg.svg;
  if (small && title) plotLines(title, 16, W - 20).forEach((t, i) => { svg += `<text x="10" y="${22 + 20 * i}" font-size="16" font-weight="600" fill="${th.ink}">${esc(t)}</text>`; });
  else if (title) svg += `<text x="${lg.x + 16}" y="24" font-size="16" font-weight="600" fill="${th.ink}">${esc(title)}</text>`;
  const first = P.list.findIndex(q => !q.d.none);  // (the first one drawn has the legend in it; of a row, the y-axis' numbers shared)
  P.list.forEach((q, k) => {
    const r = Math.floor(k / P.cols), h = rh[r], at = [lg.x + pw * (k % P.cols), lg.y + top + rh.slice(0, r).reduce((a, b) => a + b, 0)];
    if (places) places[k] = [];
    if (q.hole) return;
    if (q.d.none) { svg += `<svg x="${at[0]}" y="${at[1]}" width="${pw}" height="${h}"><text x="70" y="22" font-size="14" font-weight="600" fill="${th.ink}">${esc(q.title)}</text><text x="${pw / 2}" y="${ph / 2}" text-anchor="middle" font-size="12" fill="${th.muted}">no points</text></svg>`; return; }
    const cats = !cat ? null : p.share_x ? P.d.cats : q.d.cat ? q.d.cats : [...new Set(q.d.lines.flatMap(l => l.pts.map(x => String(x.x))))];
    svg += plotSvg(p, q.d, mode, pw, h, hit, {k: q.k ?? k, at, title: q.title, idx: P.idx, cat, cats, xv, yv, ent: k === first ? inIt : null, small: small && {},
      noYLab: !!p.share_y && P.list.some((x, j) => j < k && Math.floor(j / P.cols) === r && !x.d.none), noXLab: !plotAlsoHere(p, P, k), alsoN: h > ph ? nA : 0, places: places ? places[k] : undefined,
      alsoLines: p.share_x ? P.list.filter((_, j) => j % P.cols === k % P.cols).flatMap(x => x.d.lines) : undefined});
  });
  return svg + '</svg>';
}
