// The Plot tab's model: its looks, the fields and values of the runs, the data of a plot, its titles and labels
import {app} from '../app.js';
import {cT, tT, valueTitle} from '../lib/names.js';
import {pairedOf} from '../lib/paired.js';
import {esc} from '../lib/util.js';
import {isCurrent} from '../runs/data.js';
import {batchText, leftOutText, outWhy} from '../runs/facts.js';
import {ppPost, ppSelected, splitNames, unitsText} from '../runs/post.js';
import {JOB_WIDE, RUN_ENDED, repsDirty, repsOk, repsText} from '../runs/study.js';
import {plotFmt, plotLabelY, unitOf, withUnit} from './svg.js';
// --- the study's Plot tab: plots of the values Post-process gives (as edited there, saved or not), drawn here; each
// downloaded on request (SVG, PNG, its data, a matplotlib script), saved into study.toml ([[plot]]) ----------------
export const PLOT_PAL = {light: ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647'],
  dark: ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef', '#eb6263']};
export const PLOT_INK = {light: {bg: '#ffffff', ink: '#191919', muted: '#666666', grid: '#e7e7e7', axis: '#c2c2c2'},
  dark: {bg: '#1f1f22', ink: '#efefef', muted: '#9c9c9c', grid: '#303030', axis: '#474747'}};
export const PLOT_MARKS = ['circle', 'square', 'triangle', 'diamond', 'down', 'cross'];
// a line's look: its line (solid, dashed, dotted, dashdot, none) and marker (a shape, none); per line over the plot's
// lines and markers (line_styles, marker_styles); a function's its own
export const PLOT_LS = [['solid', '━ solid'], ['dashed', '╍ dashed'], ['dotted', '┈ dotted'], ['dashdot', '─·─ dash-dot'], ['none', 'no line']];
export const PLOT_MS = [['circle', '● circle'], ['square', '■ square'], ['triangle', '▲ triangle'], ['diamond', '◆ diamond'], ['down', '▼ down'], ['cross', '✕ cross'], ['none', 'no marker']];
const PLOT_DASH = {solid: '', dashed: '7 4', dotted: '1.5 3.5', dashdot: '8 4 1.5 4'};
export const PLOT_PYLS = {solid: '-', dashed: '--', dotted: ':', dashdot: '-.', none: 'none'};
export const PLOT_PYMK = {circle: 'o', square: 's', triangle: '^', diamond: 'D', down: 'v', cross: 'x'};
export function plotLook(p, l, j) {  // ({dash, mark (a shape, or null)}; set: what the line has of its own)
  const ls = (p.line_styles || {})[l.label], ms = (p.marker_styles || {})[l.label];
  const dash = ls || (p.lines !== false ? 'solid' : 'none');
  const mark = ms ? (ms === 'none' ? null : ms) : p.markers !== false || dash === 'none' ? PLOT_MARKS[j % PLOT_MARKS.length] : null;
  return {dash, mark, own: !!ms};
}
export const plotDashAttr = dash => PLOT_DASH[dash] ? ` stroke-dasharray="${PLOT_DASH[dash]}"${dash === 'dotted' ? ' stroke-linecap="round"' : ''}` : '';
// a function of a plot, y = f(x): {f (x → y), py (as Python), text} or {error}; as the server reads it (plot_expr): y = and
// f(x) = before it left out, 2x for 2*x, ^ for **, -x^2 is -(x^2); x, pi, e and PLOT_FN
const PLOT_FN = {sqrt: [Math.sqrt, 1], exp: [Math.exp, 1], log: [Math.log, 1], log2: [Math.log2, 1], log10: [Math.log10, 1], abs: [Math.abs, 1],
  sin: [Math.sin, 1], cos: [Math.cos, 1], tan: [Math.tan, 1], min: [Math.min, 0], max: [Math.max, 0], pow: [Math.pow, 2]};
const plotExprMemo = new Map();
export function plotExpr(text) {
  const key = String(text ?? '');
  if (plotExprMemo.has(key)) return plotExprMemo.get(key);
  const s = key.replace(/^\s*(y\s*=\s*)?(f\s*\(\s*x\s*\)\s*=\s*)?/, '').trim(), names = ['x', 'pi', 'e', ...Object.keys(PLOT_FN)];
  const bad = `${s}: not a formula (e.g. 2*x + 1, x^2, 3*log(x))`;
  let r;
  try {
    const raw = s.match(/\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?|[A-Za-z_]\w*|\*\*|[-+*\/^(),]|\S/g) || [];
    if (!raw.length) throw new Error('a function of x, e.g. 2*x + 1');
    const toks = []; let prev = null;
    for (const k of raw) {
      const kind = /^[\d.]/.test(k) ? 'num' : /^[A-Za-z_]/.test(k) ? 'name' : k;
      if (kind === 'name' && !names.includes(k)) throw new Error(`${k}: unknown (x, pi, e, ${Object.keys(PLOT_FN).join(', ')})`);
      if (kind !== 'num' && kind !== 'name' && !['+', '-', '*', '/', '^', '**', '(', ')', ','].includes(k)) throw new Error(`${k}: not allowed in a function (numbers, x, + - * / ^, ( ), ${Object.keys(PLOT_FN).join(', ')})`);
      if (['num', ')', 'var'].includes(prev) && (kind === 'num' || kind === 'name' || k === '(')) toks.push('*');  // (2x, 2(x+1), (x+1)(x-1))
      toks.push(k === '^' ? '**' : k);
      prev = kind === 'name' ? (k in PLOT_FN ? 'func' : 'var') : kind;
    }
    let i = 0;
    const peek = () => toks[i], eat = k => { if (toks[i] !== k) throw new Error(bad); i++; };
    const expr = () => { let a = term(); while (peek() === '+' || peek() === '-') { const o = toks[i++], b = term(), l = a; a = o === '+' ? x => l(x) + b(x) : x => l(x) - b(x); } return a; };
    const term = () => { let a = unary(); while (peek() === '*' || peek() === '/') { const o = toks[i++], b = unary(), l = a; a = o === '*' ? x => l(x) * b(x) : x => l(x) / b(x); } return a; };
    const unary = () => { if (peek() === '-') { i++; const a = unary(); return x => -a(x); } if (peek() === '+') { i++; return unary(); } return power(); };
    const power = () => { const a = atom(); if (peek() === '**') { i++; const b = unary(); return x => a(x) ** b(x); } return a; };
    const atom = () => {
      const k = toks[i++];
      if (k === undefined) throw new Error(bad);
      if (/^[\d.]/.test(k)) { const v = +k; if (!isFinite(v)) throw new Error(bad); return () => v; }
      if (k === 'x') return x => x;
      if (k === 'pi') return () => Math.PI;
      if (k === 'e') return () => Math.E;
      if (k === '(') { const a = expr(); eat(')'); return a; }
      if (k in PLOT_FN) {
        eat('(');
        const args = [expr()];
        while (peek() === ',') { i++; args.push(expr()); }
        eat(')');
        const [fn, n] = PLOT_FN[k];
        if (n && args.length !== n) throw new Error(`${k}( ): ${n} value${n > 1 ? 's' : ''}`);
        return x => fn(...args.map(a => a(x)));
      }
      throw new Error(bad);
    };
    const f = expr();
    if (i < toks.length) throw new Error(bad);
    r = {f, py: toks.join(' '), text: s};
  } catch (e) { r = {error: e.message}; }
  if (plotExprMemo.size > 500) plotExprMemo.clear();
  plotExprMemo.set(key, r);
  return r;
}
// a plot's functions as drawn: [{j, e (plotExpr), c, label, look, from, to}] (n: the lines of the data, the colours after theirs)
const plotFnNum = v => v === undefined || v === null || String(v).trim() === '' || !isFinite(+v) ? null : +v;
export function plotFns(p, n, mode, vars) {
  return (p.functions || []).map((f, j) => ({f, j, e: plotExpr(f.expr)})).filter(x => String(x.f.expr || '').trim() && !x.e.error).map(({f, j, e}) => ({
    j, e, c: f.color || PLOT_PAL[mode][(n + j) % 8], label: plotFill(f.label || `y = ${e.text}`, vars || {}),
    look: {dash: f.line_style || 'solid', mark: f.marker && f.marker !== 'none' ? f.marker : null}, from: plotFnNum(f.from), to: plotFnNum(f.to)}));
}
export const PLOT_AS = [['value', 'the value'], ['speedup', 'speedup t₀/t'], ['efficiency', 'parallel efficiency'], ['per_x', 'per x (value / x)']];
export const PLOT_ERR = [['std', 'standard deviation'], ['sem', 'standard error'], ['ci95', '95% confidence'], ['minmax', 'min – max'], ['none', 'none']];
export const PLOT_TPL = [['strong', 'strong scaling'], ['weak', 'weak scaling'], ['throughput', 'throughput'], ['free', 'free']];
export const plotNum = v => typeof v === 'number' && isFinite(v);
const plotCmp = (a, b) => plotNum(a) && plotNum(b) ? a - b : String(a).localeCompare(String(b), undefined, {numeric: true});
export const plotDark = () => { const c = getComputedStyle(document.documentElement).getPropertyValue('--bg').trim(); return /^#/.test(c) && parseInt(c.slice(1, 3), 16) < 0x80; };
// the plots changed, not saved (asked before leaving them); what Save and Revert go by: those, or other repeats ticked
// than saved (looking: not asked for)
export const plotsDirty = () => !!(app.runPlot && app.runPlot.name === app.runSel && app.runPlot.orig !== undefined && JSON.stringify(app.runPlot.plots) !== app.runPlot.orig);
export const plotDirty = () => plotsDirty() || repsDirty();
// A run's value of a name: a value of its point, a derived column, a value taken, its machine, time, nodes, repeat.
export function plotField(r, k) {
  if (k === 'machine') return r.target;
  for (const src of [r.values, r.derived, r.metrics]) if (src && Object.prototype.hasOwnProperty.call(src, k)) {
    const v = src[k];  // (a number as text, as a computed value is: a number; 4x4, main: as they are)
    return typeof v === 'string' && /^\s*-?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?\s*$/i.test(v) ? +v : v;
  }
  return {elapsed_s: r.elapsed, node_hours: r.node_hours, nodes: r.nnodes, repeat: r.rep ?? r.ran_rep, commit: r.commit ?? undefined, version: r.version ? `v${r.version}` : NO_VERSION, batch: r.batch ? `#${r.batch}` : undefined}[k];
}
// a value taken with a result for each Nf (Post-process): a run has a row for each, Nf among its values. The names of these; whether a run
// has none because its step (its code) has none (WilsonDirac no Nf): it is not of one of them, so in none of them left out (fixed, a
// plot, a line of its own); the names a number of a row is of ([] the whole run's: elapsed_s: in each of its rows, counted once)
export const plotBy = () => (app.runPlot && app.runPlot.out && app.runPlot.out.by) || [];
const byThere = new WeakMap(), plotStepKey = (r, k) => [k, (r.values || {}).code, (r.values || {}).step].join('\u0000');
function plotWithout(r, k) {
  if (!plotBy().includes(k) || plotField(r, k) !== undefined) return false;
  const o = app.runPlot.out;
  if (!byThere.has(o)) byThere.set(o, new Set((o.runs || []).flatMap(q => Object.keys(q.by || {}).map(n => plotStepKey(q, n)))));
  return !byThere.get(o).has(plotStepKey(r, k));
}
const plotOf = (r, y) => !r.by ? [] : y in r.by ? [y] : y in (r.metrics || {}) || y in (r.derived || {}) ? (r.fewer || {})[y] || Object.keys(r.by) : [];
export const plotFits = (r, fixed) => Object.entries(fixed).every(([k, v]) => String(plotField(r, k)) === String(v) || plotWithout(r, k));
// what the runs are of beside their values, as a value to plot by (x, series, plot series, fixed): the machine, the
// commit of the build, the study's version (its settings then: History), the Try or Run; those that differ between the runs
const NO_VERSION = 'v?';  // (a run of before its study's versions were kept: not left out of a series of them)
const RUN_FIELDS = ['machine', 'commit', 'version', 'batch'];
// a value as shown (lines, ticks, titles): a machine or code by its title, a version with its name, a batch as Try #12;
// the line's key and the CSV keep the id
export const plotShown = (k, v) => k === 'machine' ? tT(v) : k === 'code' && typeof v === 'string' ? cT(v) : k === 'version' ? versionShown(v) : k === 'batch' ? batchShownAs(v) : v;
const runsOfStudy = () => app.runData && app.runPlot && app.runData.name === app.runPlot.name ? app.runData : {};  // (its names of them)
const versionShown = v => v === NO_VERSION ? 'no version' : (n => n ? `${v} “${n}”` : v)(((runsOfStudy().versions || {}).names || {})[String(v).slice(1)]);
const batchShownAs = v => batchText((runsOfStudy().batches || []).find(b => `#${b.id}` === v)) || v;
const shownVars = vars => Object.fromEntries(Object.entries(vars).map(([k, v]) => [k, plotShown(k, v)]));
export const plotRunFields = runs => RUN_FIELDS.filter(k => new Set(runs.map(r => String(plotField(r, k)))).size > 1);
// the values that vary together ([zip], code with its variants): fixed together (lib/paired.js)
export const plotPairs = () => pairedOf(runsOfStudy(), true);
// the names that x, the series or the plot series (by) decide: a partner of one with one value for each of its values in the runs
export function plotDecided(runs, pairs, by) {
  const out = new Set();
  for (const b of by.filter(Boolean)) for (const o of pairs.filter(g => g.names.includes(b)).flatMap(g => g.names)) {
    const one = new Map();
    if (o !== b && runs.every(r => { const k = String(plotField(r, b)), v = String(plotField(r, o)); if (!one.has(k)) one.set(k, v); return one.get(k) === v; })) out.add(o);
  }
  return out;
}
// a plot's own data as the server read it (/process: sets): {data, name, said, runs: {id: [its points]}}; null: it has none
export const plotOwn = p => (p && p.data && ((app.runPlot.out || {}).sets || {})[p.data]) || null;
// the same of the runs chosen for all the plots (runs/data.js); null: the current ones
export const plotChosen = () => (app.runPlot && app.runPlot.data && app.runPlot.data !== 'current' && ((app.runPlot.out || {}).sets || {})[app.runPlot.data]) || null;
// whether a plot draws the current runs: of no data of its own, none chosen
export const plotCurrent = p => !(p && p.data) && isCurrent();
// The runs plotted: ended (completed, or failed with the values it has: a point without a number is not drawn), in the
// results (Post-process → Runs, as edited), of the repeats chosen (runReps). Of a plot p with data of its own (a selection,
// or the name of a saved one), or with others chosen than the current ones: those it takes.
export function plotRuns(p) {
  const o = app.runPlot && app.runPlot.out;
  if (!o || !o.runs || !app.runPost || !app.runPost.form) return [];
  const own = plotOwn(p) || plotChosen();
  if (own) return o.runs.filter(r => (own.runs[r.id] || []).includes(r.slug) && repsOk(r, o.warmup) && ppSelected(app.runPost.form, r.name));
  return o.runs.filter(r => RUN_ENDED.includes(r.state) && repsOk(r, o.warmup) && !outWhy(r).length && !r.off && ppSelected(app.runPost.form, r.name));
}
export function plotFields(runs) {  // ({values: of the points, numbers: what can be plotted})
  const vals = new Set(), nums = new Set();
  for (const r of runs) {
    Object.keys(r.values || {}).forEach(k => vals.add(k));
    for (const src of [r.metrics, r.derived]) for (const [k, v] of Object.entries(src || {})) if (plotNum(v)) nums.add(k);
  }
  if (runs.some(r => plotNum(r.elapsed))) nums.add('elapsed_s');
  if (runs.some(r => plotNum(r.node_hours))) nums.add('node_hours');
  if (!vals.has('nodes') && runs.some(r => plotNum(r.nnodes))) vals.add('nodes');
  if (new Set(runs.map(r => (r.values || {}).step)).size < 2) vals.delete('step');  // (of one step: not a value to plot by)
  return {values: [...vals], numbers: [...nums]};
}
// of a study of data points (its runs: attempts, step a value): the one step whose runs have the number n (a value of one
// step's extract: offered only with that step, and fixed to it when it is chosen); null: of several, or no steps
function plotOneStep(runs, n) {
  const all = new Set(runs.map(r => (r.values || {}).step)), has = new Set(runs.filter(r => [r.metrics, r.derived].some(s => s && plotNum(s[n]))).map(r => (r.values || {}).step));
  return all.size > 1 && has.size === 1 && [...has][0] != null ? [...has][0] : null;
}
// the numbers a plot offers as y: with step fixed, those of its runs only
export const plotNumbers = (runs, p) => plotFields(((p.fixed || {}).step ?? null) === null ? runs : runs.filter(r => String((r.values || {}).step) === String(p.fixed.step))).numbers;
// a plot with y chosen: step fixed to the one step of a y (when x, the series or the plot series are not step)
export function plotStepFix(runs, p) {
  if ([p.x, ...plotNames(p.series), ...plotNames(p.panels)].includes('step')) return;
  const st = (p.y || []).map(y => plotOneStep(runs, y)).find(x => x != null);
  if (st != null) p.fixed = {...(p.fixed || {}), step: st};
}
// the names of a plot's series or plot series: one (a text) or several (a list); none: []
export const plotNames = v => Array.isArray(v) ? v : v ? [v] : [];
// the combinations of the values of names ks there are in the runs, [{k: value}], each once, sorted name by name; a run without
// one of them: in none (but plotWithout: a combination without it, the last). tupleKey: a combination as a key (of one name: the value as a text)
const tupleKey = (ks, t) => ks.map(k => String(t[k])).join('\u0000');
export function plotTuples(runs, ks) {
  const at = new Map();
  for (const r of runs) {
    const t = {};
    if (!ks.every(k => { const v = plotField(r, k); if (v === undefined || v === null) return plotWithout(r, k); t[k] = v; return true; })) continue;
    const key = tupleKey(ks, t);
    if (!at.has(key)) at.set(key, t);
  }
  return [...at.values()].sort((a, b) => { for (const k of ks) { const c = k in a && k in b ? plotCmp(a[k], b[k]) : (k in b) - (k in a); if (c) return c; } return 0; });
}
export const plotUniq = vs => [...new Set(vs.filter(v => v !== undefined && v !== null).map(v => JSON.stringify(v)))].map(v => JSON.parse(v)).sort(plotCmp);  // (each once, sorted)
export const plotDistinct = (runs, k) => plotUniq(runs.map(r => plotField(r, k)));
// t for a two-sided 95% interval, df degrees of freedom
const T95 = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042];
const t95 = df => df <= 30 ? T95[df - 1] : 1.96 + 2.4 / df;
function plotStat(ys, stat, err) {  // a point of its repeats: {y, lo, hi, n, sd}
  const n = ys.length, s = [...ys].sort((a, b) => a - b), mean = ys.reduce((a, b) => a + b, 0) / n;
  const y = stat === 'median' ? (n % 2 ? s[(n - 1) / 2] : (s[n / 2 - 1] + s[n / 2]) / 2) : stat === 'min' ? s[0] : mean;
  const sd = n > 1 ? Math.sqrt(ys.reduce((a, b) => a + (b - mean) ** 2, 0) / (n - 1)) : 0;
  let lo = y, hi = y;
  if (err === 'minmax') { lo = s[0]; hi = s[n - 1]; }
  else if (err !== 'none' && n > 1) { const e = err === 'sem' ? sd / Math.sqrt(n) : err === 'ci95' ? t95(n - 1) * sd / Math.sqrt(n) : sd; lo = y - e; hi = y + e; }
  return {y, lo, hi, n, sd};
}
// whether a run has a point of y in a plot (missing, or the whole run's of one that did not complete: not drawn)
const plotDrawn = (r, y) => plotNum(plotField(r, y)) && !(JOB_WIDE.includes(y) && r.state !== 'completed');
// the x a plot's baseline can be (x₀, whose time is t₀): of its points before it, above 0
const plotBases = (runs, p, ser) => plotUniq(runs.filter(r => ser.every(k => (plotField(r, k) ?? null) !== null || plotWithout(r, k)) && (p.y || []).some(y => plotDrawn(r, y))).map(r => plotField(r, p.x))).filter(x => plotNum(x) && x > 0);
// the lines without a point at the baseline (list: a plot's, or those of a plot series, [{d, title}]), said
export function plotNoBase(p, list) {
  const ls = list.flatMap(q => q.d.noBase.map(l => q.title ? `${q.title}: ${l}` : l)), n = ls.length;
  if (!n) return [];
  return [`${esc(ls.slice(0, 8).join(', '))}${n > 8 ? ` and ${n - 8} more` : ''}: no point at the baseline, <code>${esc(p.x)}</code> = ${p.baseline}, so ${['speedup', 'efficiency'].includes(p.as) ? 'not drawn' : 'no ideal line'}`];
}
export const BASE_NAMES = 'the baseline needs x as numbers: not used';
// the runs of the points drawn in the plots of a plot series ([{d}]), by their y
const plotRunKey = (y, id, slug, by) => `${y}\u0000${id}\u0000${slug ?? ''}\u0000${JSON.stringify(by || {})}`;
export const plotDrawnIn = list => new Set(list.flatMap(q => q.d.lines.flatMap(l => l.pts.flatMap(t => t.runs.map(r => plotRunKey(l.y, r.id ?? r.name, r.slug, r.by))))));
// What a plot shows: {lines: [{label, y, key, at, pts: [{x, y, lo, hi, n, runs, also}], ideal: [[x, y]]}], all (those and the
// ones not ticked, p.hidden: as if not there, but for their place), off (none of them ticked), order (the labels of all
// its lines, also of those the baseline leaves out: a line's place there, at, is its colour and marker), cat (x not numbers),
// cats, bases (the x its baseline can be), noBase (the lines without a point there), warn: [why it may mislead], mixed: [values
// mixed into a point], none (why there is nothing)}. With a baseline (p.baseline, an x): of the runs from this x on only.
// only (plotDrawnIn): of the points of these alone
export function plotData(p, only = null) {
  const all = plotRuns(p), fixed = p.fixed || {}, ser = plotNames(p.series), as = p.as || 'value', scaling = p.scaling || 'strong';
  let runs = all.filter(r => plotFits(r, fixed));
  const also = plotAlso(p), axes = ((app.runPlot.out || {}).axes || []).concat(plotRunFields(all));
  const out = {lines: [], all: [], off: false, warn: [], mixed: [], cat: false, cats: [], bases: [], noBase: [], order: []};
  if (!all.length) {  // (none: those there outdated; or none ended yet)
    const own = plotOwn(p), n = own || plotChosen() ? '' : leftOutText(runsOfStudy().left);
    out.none = own || plotChosen() ? `None of ${own ? 'its runs (data)' : 'the runs chosen (Data above)'} ended${(app.runPlot.out || {}).warmup ? ` (${repsText()})` : ''}, or none is in the results (Post-process → Runs).` : n ? `No current runs: ${n}.`
      : `No ended runs in the results yet${(app.runPlot.out || {}).warmup ? ` (${repsText()})` : ''}.`;
    return out;
  }
  if (!runs.length) { out.none = 'No run has the values chosen under “fixed”.'; return out; }
  // (a line's key: y if several, then each name's value, k=value, the machine's alone; of one name as it always was: colours, labels … of saved plots go on)
  const nameOf = (y, tu, show) => [p.y.length > 1 ? y : '', ...ser.filter(k => tu[k] !== undefined).map(k => (v => k === 'machine' ? v : `${k}=${v}`)(show ? plotShown(k, tu[k]) : String(tu[k])))].filter(Boolean).join(' · ') || y;
  const each = runs, hide = new Set(p.hidden || []);  // (each: the lines are of all of them)
  if (hide.size) {  // (what the plot is of: the runs of the lines ticked)
    const on = runs.filter(r => { const tu = Object.fromEntries(ser.map(k => [k, plotField(r, k)])); return (p.y || []).some(y => !hide.has(nameOf(y, tu))); });
    if (on.length) runs = on;
  }
  const xs = runs.map(r => plotField(r, p.x)).filter(v => v !== undefined && v !== null);
  out.cat = xs.some(v => !plotNum(v));
  const base = out.cat ? null : p.baseline ?? null, first = pts => base === null ? pts[0] : pts.find(q => q.x === base);  // (x₀, t₀: at the baseline; none: each line's smallest x)
  if (out.cat && p.baseline !== undefined) out.warn.push(BASE_NAMES);
  else out.bases = plotBases(each, p, ser);
  if (base !== null) runs = runs.filter(r => plotField(r, p.x) >= base);
  out.cats = out.cat ? plotDistinct(runs, p.x).map(String) : [];
  out.vars = plotVars(runs, all);
  const mixed = new Set(), tuples = ser.length ? plotTuples(each, ser) : [{}], of = new Map(tuples.map(t => [tupleKey(ser, t), []]));
  for (const r of each) { const k = ser.length ? tupleKey(ser, Object.fromEntries(ser.map(n => [n, plotField(r, n)]))) : ''; if (of.has(k)) of.get(k).push(r); }  // (the runs of each line, once)
  for (const y of p.y || []) for (const tu of tuples) {
    const groups = new Map(), sk = tupleKey(ser, tu), mix = new Set(), once = new Set();
    let any = false;  // (a point, also before the baseline)
    for (const r of of.get(sk)) {
      const xv = plotField(r, p.x), yv = plotField(r, y);
      if (xv === undefined || xv === null || !plotDrawn(r, y)) continue;
      any = true;
      if (base !== null && !(xv >= base) || only && !only.has(plotRunKey(y, r.id ?? r.name, r.sub === undefined ? null : r.slug, r.by))) continue;
      const k = String(xv), mine = plotOf(r, y);
      if (r.by && mine.length < Object.keys(r.by).length) {  // (a number of the whole run, in each of its rows: once)
        const q = [k, r.id, r.slug, ...mine.map(n => r.by[n])].join('\u0000');
        if (once.has(q)) continue;
        once.add(q);
      }
      if (!groups.has(k)) groups.set(k, {x: out.cat ? String(xv) : xv, rs: []});
      groups.get(k).rs.push({r, y: yv});
    }
    let pts = [...groups.values()].sort((a, b) => plotCmp(a.x, b.x)).map(g => {
      for (const a of axes) if (a !== 'batch' && a !== p.x && !ser.includes(a) && !(a in fixed) && (!plotBy().includes(a) || g.rs.some(q => plotOf(q.r, y).includes(a))) && new Set(g.rs.map(q => String(plotField(q.r, a)))).size > 1) mix.add(a);
      return {x: g.x, ...plotStat(g.rs.map(q => q.y), p.stat || 'mean', p.error || 'std'), runs: g.rs.map(q => ({name: q.r.name, id: q.r.id, slug: q.r.sub === undefined ? null : q.r.slug, y: q.y, state: q.r.state, by: q.r.by})),
        also: Object.fromEntries(also.map(k => [k, plotDistinct(g.rs.map(q => q.r), k)]).filter(([, vs]) => vs.length))};  // (under the x-axis: each value of its runs once)
    });
    const label = nameOf(y, tu, false), vars = {y, ...out.vars, ...Object.fromEntries(ser.map(k => [k, tu[k] ?? '–']))};
    if (!('nruns' in out.vars)) vars.nruns = plotNruns(pts);  // (in a line's label: the runs of the line)
    const own = (p.labels || {})[label], set = own !== undefined && own !== '' ? own : p.label;
    const shown = nameOf(y, tu, true), text = plotFill(set || shown, shownVars(vars)), data = plotFill(set || label, vars);  // (data: the CSV's, by id)
    const line = {label, shown, text, data, y, key: sk, at: out.order.length, pts, ideal: []};
    if (!any) continue;
    out.order.push(label);
    const derived = as === 'speedup' || as === 'efficiency', b = first(pts), numeric = !out.cat && pts.every(q => q.x > 0);
    if (base !== null && !b && (derived || p.ideal && pts.length) && !hide.has(label)) out.noBase.push(text);
    if (!pts.length || base !== null && !b && derived) continue;  // (nothing from the baseline on, or nothing to divide by)
    out.all.push(line);
    if (hide.has(label)) continue;
    if (as !== 'value' || p.ideal) {
      if (!numeric) { if (as !== 'value') out.warn.push(`${PLOT_AS.find(a => a[0] === as)[1]} needs x as positive numbers`); }
      else {
        const half = q => (q.hi - q.lo) / 2, rel = q => q.y ? half(q) / Math.abs(q.y) : 0;
        if (as === 'per_x') pts = pts.map(q => ({...q, y: q.y / q.x, lo: q.lo / q.x, hi: q.hi / q.x}));
        else if (as !== 'value') pts = pts.map(q => {
          const v = as === 'speedup' ? b.y / q.y : scaling === 'weak' ? b.y / q.y : b.y * b.x / (q.x * q.y);
          const e = q === b ? 0 : Math.abs(v) * Math.hypot(rel(b), rel(q));
          return {...q, y: v, lo: v - e, hi: v + e};
        });
        line.pts = pts;
        if (p.ideal && b) {
          const b2 = first(pts), f = as === 'value' ? (scaling === 'weak' ? () => b.y : x => b.y * b.x / x)
            : as === 'speedup' ? (scaling === 'weak' ? () => 1 : x => x / b.x) : as === 'efficiency' ? () => 1 : () => b2.y;
          line.ideal = pts.map(q => [q.x, f(q.x)]);
        }
      }
    }
    out.lines.push(line); mix.forEach(a => mixed.add(a));
  }
  if (!('nruns' in out.vars)) out.vars.nruns = plotNruns(out.lines.flatMap(l => l.pts));  // (the runs in the plot's points)
  const one = (app.runData && app.runData.one_run) || [], jobWide = (p.y || []).filter(y => ['elapsed_s', 'node_hours'].includes(y));
  if (jobWide.length && [p.x, ...ser].some(k => one.includes(k))) out.warn.push(`${jobWide.map(y => `<code>${y}</code>`).join(', ')} ${jobWide.length > 1 ? 'are' : 'is'} the whole run's, and ${one.filter(k => [p.x, ...ser].includes(k)).map(k => `<code>${esc(k)}</code>`).join(', ')} varies within a run (in one run): each of its points shows the same`);
  const ofFailed = new Set(out.lines.flatMap(l => l.pts.flatMap(q => q.runs.filter(r => r.state !== 'completed').map(r => r.id ?? r.name))));
  if (ofFailed.size) out.note = `${ofFailed.size} run${ofFailed.size > 1 ? 's' : ''} that did not complete (failed, timeout …): ${ofFailed.size > 1 ? 'their' : 'its'} points with numbers are shown, the others not`;
  out.mixed = [...mixed];
  const pairs = plotPairs(), said = new Set(), what = [];  // (paired ones once: kind (with w))
  for (const a of out.mixed) {
    if (said.has(a)) continue;
    const w = [...new Set(pairs.filter(g => g.names.includes(a)).flatMap(g => g.names))].filter(o => o !== a && mixed.has(o));
    w.forEach(o => said.add(o));
    what.push(`<code>${esc(a)}</code>${w.length ? ` (with ${w.map(o => `<code>${esc(o)}</code>`).join(', ')})` : ''}`);
  }
  if (what.length) out.warn.push(`a point mixes runs with different ${what.join(', ')}: fix ${what.length > 1 ? 'them' : 'it'} (below) or use ${what.length > 1 ? 'one' : 'it'} as series`);
  const sp = app.runPost && app.runPost.form ? (pp => splitNames([...pp.extract, ...pp.derive]))(ppPost(app.runPost.form)) : {};
  for (const y of [p.x, ...(p.y || [])]) if (sp[y]) out.warn.push(`<code>${esc(y)}</code> is in ${Object.keys(sp[y]).length} units in the results, so ${Object.keys(sp[y]).length} columns: ${unitsText(y, sp[y])}. Plot one of them, or give <code>${esc(y)}</code> one unit in the results (Post-process)`);
  if ((p.functions || []).some(f => String(f.expr || '').trim())) {  // (a plot's functions: x as numbers; each a formula)
    if (out.cat) out.warn.push('the functions (y = f(x)) need x as numbers: not drawn');
    (p.functions || []).forEach((f, j) => { const e = String(f.expr || '').trim() && plotExpr(f.expr); if (e && e.error) out.warn.push(`function ${j + 1}: ${esc(e.error)}`); });
  }
  out.off = !out.lines.length && out.all.length > 0 && !out.noBase.length;
  if (out.off) out.none = 'No line is shown: tick one of them.';
  else if (!out.lines.length) out.none = out.order.length ? `${out.noBase.length ? `No line${out.all.length ? ' shown' : ''} has a point at the baseline` : 'No points from the baseline on'} (<code>${esc(p.x)}</code> = ${base}): choose another.` : `No numbers of ${(p.y || []).map(y => `<code>${esc(y)}</code>`).join(', ') || 'y'} over <code>${esc(p.x)}</code> in these runs.`;
  return out;
}
// The values one plot's texts can name ({NAME}, {NAME[i]}: a part of 4x8): those with one value in its runs (fixed, or
// the same in all); a line's label also its series value and {y}; {nruns} the number of runs (in a line's label: of the line). Other braces stay as they are.
function plotVars(runs, all) {
  const names = [...new Set([...plotFields(all).values, ...((app.runPlot.out || {}).axes || []), ...RUN_FIELDS])], out = {};
  for (const a of names) { const v = plotDistinct(runs, a); if (v.length === 1 && !(a === 'version' && v[0] === NO_VERSION)) out[a] = v[0]; }
  return out;
}
const plotNruns = pts => new Set(pts.flatMap(q => q.runs.map(r => r.id ?? r.name))).size;  // (how many runs these points are of)
// The arithmetic of placeholders (as the server's, calc): numbers, values (a grid, 16x16x8: its parts, part by part),
// grids written in, + - * / // % **, ( ), x[0], prod, sum, len, mean, min, max (of a grid or part by part), abs,
// round, int, float, sqrt, log, log2, log10, exp (part by part). Unknown names, anything else: throws
function calcJs(expr, vars) {
  const toks = String(expr).match(/\d+(?:\.\d+)?(?:x\d+(?:\.\d+)?)+(?![\w.])|\d+(?:\.\d*)?(?:e[+-]?\d+)?|[A-Za-z_]\w*|\*\*|\/\/|[-+*/%()[\],]|\S/g) || [];
  let at = 0;
  const peek = () => toks[at], take = t => { if (t !== undefined && toks[at] !== t) throw new Error(`${t} expected`); return toks[at++]; };
  const grid = v => { const ps = (Array.isArray(v) ? v : String(v).trim().split(/[x\s,]+/).filter(Boolean)).map(x => { const n = Number(x); if (x === '' || Number.isNaN(n)) throw new Error(`${v}: not a number`); return n; }); if (!ps.length) throw new Error('empty'); return ps.length === 1 ? ps[0] : ps; };
  const each = (f, ...a) => { const gs = a.filter(Array.isArray); if (!gs.length) return f(...a); if (gs.some(g => g.length !== gs[0].length)) throw new Error('grids of other sizes'); return gs[0].map((_, i) => f(...a.map(x => Array.isArray(x) ? x[i] : x))); };
  const RED = {prod: xs => xs.reduce((a, b) => a * b, 1), sum: xs => xs.reduce((a, b) => a + b, 0), len: xs => xs.length, mean: xs => xs.reduce((a, b) => a + b, 0) / xs.length};
  const PART = {abs: Math.abs, round: (x, d = 0) => Math.round(x * 10 ** d) / 10 ** d, int: Math.trunc, float: x => x, sqrt: Math.sqrt, log: Math.log, log2: Math.log2, log10: Math.log10, exp: Math.exp};
  const OPS = {'+': (a, b) => a + b, '-': (a, b) => a - b, '*': (a, b) => a * b, '/': (a, b) => a / b, '//': (a, b) => Math.floor(a / b), '%': (a, b) => a % b, '**': (a, b) => a ** b};
  const atom = () => {
    const t = take();
    if (t === undefined) throw new Error('incomplete');
    if (t === '(') { const v = sum(); take(')'); return v; }
    if (/^\d+(\.\d+)?(x\d+(\.\d+)?)+$/.test(t)) return t.split('x').map(Number);
    if (/^\d/.test(t)) return Number(t);
    if (!/^[A-Za-z_]/.test(t)) throw new Error(`${t}?`);
    if (peek() === '(') {
      take('('); const args = [];
      if (peek() !== ')') { args.push(sum()); while (peek() === ',') { take(','); args.push(sum()); } }
      take(')');
      if (RED[t]) return RED[t](Array.isArray(args[0]) ? args[0] : [args[0]]);
      if (t === 'min' || t === 'max') return args.length === 1 ? (Array.isArray(args[0]) ? Math[t](...args[0]) : args[0]) : each((...xs) => Math[t](...xs), ...args);
      if (PART[t]) return each(PART[t], ...args);
      throw new Error(`${t}()?`);
    }
    if (!vars || !Object.prototype.hasOwnProperty.call(vars, t)) throw new Error(`unknown ${t}`);
    return grid(vars[t]);
  };
  const post = () => { let v = atom(); while (peek() === '[') { take('['); const i = sum(); take(']'); const ps = Array.isArray(v) ? v : [v]; if (!Number.isInteger(i) || i >= ps.length || i < -ps.length) throw new Error('[i]?'); v = ps.at(i); } return v; };
  const unary = () => { if (peek() === '-' || peek() === '+') { const o = take(), v = unary(); return o === '-' ? each(x => -x, v) : v; } return power(); };
  const power = () => { const v = post(); if (peek() === '**') { take(); return each(OPS['**'], v, unary()); } return v; };
  const prod = () => { let v = unary(); while (['*', '/', '//', '%'].includes(peek())) { const o = take(); v = each(OPS[o], v, unary()); } return v; };
  const sum = () => { let v = prod(); while (['+', '-'].includes(peek())) { const o = take(); v = each(OPS[o], v, prod()); } return v; };
  const v = sum();
  if (at < toks.length) throw new Error(`${toks[at]}?`);
  const one = x => Number.isInteger(x) ? String(x) : String(+x.toPrecision(12));
  return Array.isArray(v) ? v.map(one).join('x') : one(v);
}
export function plotFill(text, vars) {  // ({name}, {name[0]}, {prod(lattice)}: the plot's values; one it cannot: as it is)
  return String(text ?? '').replace(/\{([^{}]+)\}/g, (m, e) => {
    const s = /^\s*([A-Za-z_]\w*)\s*$/.exec(e);
    if (s) return vars && Object.prototype.hasOwnProperty.call(vars, s[1]) ? String(vars[s[1]]) : m;  // (a text value: as it is)
    const pi = /^\s*([A-Za-z_]\w*)\[(\d+)\]\s*$/.exec(e);  // (a part of any value: of a text too, a,b)
    if (pi) { if (!vars || !Object.prototype.hasOwnProperty.call(vars, pi[1])) return m; const ps = String(vars[pi[1]]).trim().split(/[x\s,]+/).filter(Boolean); return +pi[2] < ps.length ? ps[+pi[2]] : m; }
    try { return calcJs(e, vars); } catch { return m; }
  });
}
export const plotTitle = (p, d) => plotFill(p.title !== undefined && p.title !== '' ? p.title : p.name, shownVars(d.vars || {}));
export const plotXText = (p, d) => plotFill(p.xlabel || withUnit(valueTitle(p.x), unitOf(p.x)), shownVars(d.vars || {}));
export const plotYText = (p, d) => plotFill(plotLabelY(p), shownVars(d.vars || {}));
// the values under a plot's x-axis (x_also: a row each), not x; a row's name; the text of a place (its points' values:
// one as shown, numbers least–most, others a/b; csv: as the data has them, whole)
export const plotAlso = p => plotNames(p.x_also).filter(k => k && k !== p.x);
export const plotAlsoName = (p, d, k) => plotFill((p.x_also_labels || {})[k] || withUnit(valueTitle(k), unitOf(k)), shownVars(d.vars || {}));
export function plotAlsoText(k, vs, csv = false) {
  const one = v => csv ? (plotNum(v) ? String(+v.toPrecision(10)) : String(v)) : plotNum(v) ? plotFmt(v) : String(plotShown(k, v));
  const t = !vs.length ? '' : vs.length === 1 ? one(vs[0]) : vs.every(plotNum) ? `${one(Math.min(...vs))}–${one(Math.max(...vs))}` : vs.map(one).join('/');
  return !csv && t.length > 14 ? t.slice(0, 13) + '…' : t;
}
export const plotLineLabel = p => [(p.y || []).length > 1 ? '{y}' : '', ...plotNames(p.series).map(k => k === 'machine' ? '{machine}' : `${k}={${k}}`)].filter(Boolean).join(' · ') || '{y}';
// more lines than a legend and 8 colours tell apart: said (n: the lines)
export const plotMany = n => n > 20 ? [`${n} lines: fix some values, or use them as plot series`] : [];
