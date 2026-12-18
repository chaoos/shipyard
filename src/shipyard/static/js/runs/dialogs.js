// The dialogs of a study's runs: Try, Run, the builds' commits
import {app} from '../app.js';
import {buildT, buildsT, mT, msgT, shownVal, shownNames, tT, valueTitle} from '../lib/names.js';
import {pairedOf} from '../lib/paired.js';
import {toast} from '../lib/toast.js';
import {api, esc, fmtH, shPath, valText} from '../lib/util.js';
import {openDialog} from '../lib/widgets.js';
import {machinesSaid} from './batches.js';
import {kbText} from './delete.js';
import {machineBadge} from './chips.js';
import {buildsByPoint, neverOf, neverSome, pointOf} from './facts.js';
// --- Try and Run: the dialogs --------------------------------------------------------------------------------------
// Try: one run of each of the points on each of the machines, asked each time (pre: {cells, points, on} of the chosen: their
// points and machines ticked, of those the chosen cells only (a box: or all of them); null: none ticked): null, or {points, on,
// values, cells (those tried; null: every point ticked on every machine ticked)}
export function askTry(d, pre = null) {
  return new Promise(res => {
    const pts = d.points || [], ts = d.all_targets || [], axes = Object.keys(d.axes || {}), J = v => JSON.stringify(v);
    const oneRun = d.one_run || [], CVG = (d.run_groups || []).length ? ['code', 'variant'] : [];
    const pairs = pairedOf(d), inPair = new Set(pairs.flatMap(g => g.names));  // (paired values: a box per row of theirs)
    const blocks = [...pairs.map(g => ({names: g.names, rows: g.rows.map(r => g.names.map(n => r[n])).filter((r, i, rs) => rs.findIndex(x => J(x) === J(r)) === i)})),
      ...Object.entries(d.axes || {}).filter(([n]) => !inPair.has(n)).map(([n, vs]) => ({names: [n], rows: (vs || []).map(v => [v])}))].filter(b => b.rows.length > 1);  // (the values to choose of)
    const blockHtml = ({names, rows}) => {  // (a value's boxes; of paired ones a box per pair)
      const n = names.join(','), shown = names.map(valueTitle).join(', '), cvg = CVG.includes(n), one = names.some(x => oneRun.includes(x)), two = names.length > 1;
      const tip = cvg ? 'run groups: a run has the builds ticked (the blocks of the others not written: # shipyard: for CODE)' : `${two ? 'paired: they go through their values together, a box each pair; ' : ''}${one ? 'in one run: each run has its values (those ticked)' : 'a run each'}`;
      return `<div><b class="mono" title="${esc(tip)}">${esc(shown)}${[cvg && 'run groups', two && 'paired', one && 'in one run'].filter(Boolean).map(x => ` <span class="meta">(${x})</span>`).join('')}</b><span class="meta">(<a href="#" data-tvn="${esc(n)}" data-on="1" title="tick every value of ${esc(shown)}">all</a> · <a href="#" data-tvn="${esc(n)}" data-on="" title="untick every value of ${esc(shown)} (then tick the ones to try)">none</a>)</span>${rows.map((r, i) =>
        `<label><input type="checkbox" data-tval="${esc(n)}" data-ti="${i}" checked><span class="mono">${esc(r.map((v, j) => valText(shownVal(names[j], v))).join(', '))}</span></label>`).join('')}</div>`;
    };
    const builds = buildsByPoint(d);
    const resText = r => !r ? '' : [r.nodes ? `${r.nodes} node${r.nodes > 1 ? 's' : ''}` : '', r.ntasks ? `${r.ntasks} task${r.ntasks > 1 ? 's' : ''}` : ''].filter(Boolean).join(', ');
    const valsText = p => (axes.length ? axes : shownNames(Object.keys(p.values))).filter(n => !oneRun.includes(n)).map(n => `${valueTitle(n)}=${p.values[n] === undefined ? '' : valText(shownVal(n, p.values[n]))}`).join('  ');
    const dl = openDialog(`<form method="dialog"><h4>Try ${esc(d.title || d.name)}</h4>
      <p class="meta">One run of each, to check that the study runs and its values come back. They are runs of the study like any other${d.warmup ? ', the first of a point its warm-up' : ''}: <b>Run…</b> adds what is missing.</p>
      ${blocks.length ? `<div class="row"><b>Values</b><span class="meta">tried: the points of those only; of values in one run, a run has only those ticked (<a href="#" data-tvall="1">all</a>)</span></div>
      <div class="tvals">${blocks.map(blockHtml).join('')}</div>` : ''}
      <div class="row"><b>Points</b><span class="meta">(<a href="#" data-tall="1">all</a> · <a href="#" data-tall="">none</a>)</span></div>
      <div class="picklist">${pts.map(p => `<label class="${p.problem ? 'off' : ''}" title="${esc(msgT(p.problem) || p.slug)}"><input type="checkbox" data-tpt="${esc(p.slug)}" ${p.problem ? 'disabled' : pre && pre.points.includes(p.slug) ? 'checked' : ''}><span><span class="mono">${esc(valsText(p))}</span>${builds ? ` <span class="meta">${esc(buildsT(builds.get(p.slug)))}</span>` : ''}<span class="mono" data-tnp></span></span><span class="meta">${esc(msgT(p.problem) || resText(p.res))}</span></label>`).join('') || '<p class="meta">The study has no points.</p>'}<p class="meta" data-tnone hidden>No point has the values ticked.</p></div>
      <b>Machines</b>
      <div class="picklist">${ts.map(t => `<label><input type="checkbox" data-ton="${esc(t)}" ${pre && pre.on.includes(t) ? 'checked' : ''}><span>${esc(tT(t))}</span></label>`).join('')}</div>
      ${pre && pre.cells ? `<label class="askopt"><input type="checkbox" data-tonly checked><span>only the ${pre.cells.length} chosen cell${pre.cells.length > 1 ? 's' : ''} of these (a point on a machine), not every point ticked on every machine ticked</span></label>` : ''}
      <p><b data-tsum></b> <span class="meta" data-tnever></span> <span class="meta" data-thours></span></p>
      <div class="row" style="justify-content:flex-end"><button value="no">Cancel</button><button value="ok" class="primary" data-tgo disabled>Try</button></div></form>`, {cls: 'ask wide'});
    const chosen = () => {  // ({name: [values ticked]} of the names not all ticked, {"NAME,NAME": [[a row]]} of paired ones; null: all)
      const out = {};
      for (const {names, rows} of blocks) {
        const n = names.join(','), on = [...dl.querySelectorAll(`[data-tval="${CSS.escape(n)}"]`)].filter(x => x.checked).map(x => rows[+x.dataset.ti]);
        if (on.length < rows.length) out[n] = names.length > 1 ? on : on.map(r => r[0]);
      }
      return Object.keys(out).length ? out : null;
    };
    const has = (sel, a) => Object.entries(sel || {}).every(([n, vs]) => {  // (row by row of the names the point has)
      const ns = n.split(','), at = ns.flatMap((x, i) => x in a ? [i] : []), rows = ns.length > 1 ? vs : vs.map(v => [v]);
      return !at.length || rows.some(r => at.every(i => J(r[i]) === J(a[ns[i]])));
    });
    const inPoint = (p, sel) => !has(sel, p.axes || {}) ? 0 : p.subs ? p.subs.filter(a => has(sel, a)).length : 1;  // (its points of the values ticked)
    const pick = () => {
      const P = [...dl.querySelectorAll('[data-tpt]:checked')].filter(x => !x.closest('label').hidden).map(x => x.dataset.tpt), T = [...dl.querySelectorAll('[data-ton]:checked')].map(x => x.dataset.ton);
      const only = dl.querySelector('[data-tonly]'), cells = only && only.checked ? pre.cells.filter(([t, p]) => P.includes(p) && T.includes(t)) : null;  // (of the chosen: those ticked)
      return {points: P, on: cells ? [...new Set(cells.map(c => c[0]))] : T, values: chosen(), cells};
    };
    const upd = () => {
      const sel = chosen(), empty = blocks.find(b => sel && sel[b.names.join(',')] && !sel[b.names.join(',')].length);
      let shown = 0;
      for (const p of pts) {
        const lab = dl.querySelector(`[data-tpt="${CSS.escape(p.slug)}"]`).closest('label'), k = empty ? 0 : inPoint(p, sel);
        lab.hidden = !k;
        shown += !!k;
        lab.querySelector('[data-tnp]').textContent = p.npoints ? `  (${k < p.npoints ? `${k} of ` : ''}${p.npoints} points: ${oneRun.join(', ')})` : '';
      }
      const none = dl.querySelector('[data-tnone]');
      if (none) none.hidden = !!shown || !pts.length;
      const x = pick(), cells = x.cells || x.points.flatMap(p => x.on.map(t => [t, p]));
      const nv = cells.filter(([t, p]) => neverOf(d, t, p)).length, n = cells.length - nv;  // (never run: left out)
      const nh = cells.reduce((a, [t, p]) => a + (neverOf(d, t, p) ? 0 : (d.per_run || {})[t + ' ' + p] || 0), 0);
      const why = empty ? `${empty.names.join(', ')}: tick at least one value` : !x.points.length ? 'choose the points' : x.cells && !x.cells.length ? 'none of the chosen cells is ticked' : !x.on.length ? 'choose the machines' : '';
      dl.querySelector('[data-tsum]').textContent = why || `${n} run${n !== 1 ? 's' : ''}`;
      dl.querySelector('[data-tnever]').textContent = !why && nv ? `· ${nv} never run, left out (a rule of the study)` : '';
      dl.querySelector('[data-thours]').textContent = !why && nh && !sel ? `${fmtH(nh, 'about ')} node-hours (time limits)` : '';
      dl.querySelector('[data-tgo]').disabled = !!why || !n;
    };
    dl.addEventListener('change', upd);
    dl.addEventListener('click', ev => {
      const v = ev.target.closest('[data-tvall]');
      if (v) { ev.preventDefault(); dl.querySelectorAll('[data-tval]').forEach(x => { x.checked = true; }); upd(); return; }
      const vn = ev.target.closest('[data-tvn]');  // (one value's: all or none of it)
      if (vn) { ev.preventDefault(); dl.querySelectorAll(`[data-tval="${CSS.escape(vn.dataset.tvn)}"]`).forEach(x => { x.checked = !!vn.dataset.on; }); upd(); return; }
      const a = ev.target.closest('[data-tall]'); if (!a) return; ev.preventDefault();
      dl.querySelectorAll('[data-tpt]:not(:disabled)').forEach(x => { if (!x.closest('label').hidden) x.checked = !!a.dataset.tall; }); upd();
    });
    dl.addEventListener('keydown', ev => { if (ev.key === 'Enter' && ev.target.tagName === 'INPUT') ev.preventDefault(); });  // (not a submit: the Cancel button)
    dl.addEventListener('close', () => { res(dl.returnValue === 'ok' ? pick() : null); });
    upd();
  });
}
// Run…: the points (of a run of several: each run) and machines, each with how many runs it has that count (current:
// under way, or completed and not outdated; warm-up runs not), and how many go in: up to the study's repeats and its
// warm-up (fill: those short of them), or N more of each after W warm-up runs; and the shared data ({shared_dir}) still on them, which can be deleted here first. {mode: fill or
// again, points ([] all), on (null all), batch: {runs, warmup}}, or null
// The study's pinned commits whose clone has moved on since (commit = "pin"): each with a box to build the newer one
// instead (re-pin); none: ''. commitsPicked: the keys ticked
export const movedPins = d => d.commit === 'pin' ? Object.entries(d.pins || {}).filter(([, p]) => p.pinned && p.now && p.key) : [];
function commitsHtml(d) {
  const ms = movedPins(d);
  return ms.length ? `<b>Commits</b> <span class="meta">(pinned: the study's builds use these; the clones have moved on since)</span>
    <div class="picklist">${ms.map(([k, p]) => `<label><input type="checkbox" data-repin="${esc(p.key)}"><span>use the clone's newer commit for <code>${esc((d.codes || []).length > 1 ? buildT(k) : k)}</code>: <span class="mono">${esc(p.sha.slice(0, 12))}</span> (pinned) → <span class="mono">${esc(p.now.slice(0, 12))}</span>${p.subject ? ` <span class="meta">“${esc(p.subject)}”</span>` : ''}</span></label>`).join('')}</div>
    <p class="meta" style="margin-top:-6px">Ticked: pinned anew, its builds of the newer commit; the runs there are of the older one are then outdated (kept: Data in Results and Plot still has them, e.g. by <code>commit</code>).</p>` : '';
}
const commitsPicked = dl => [...dl.querySelectorAll('[data-repin]:checked')].map(x => x.dataset.repin);
// Build (a study whose clones moved on since its commits were pinned): which to build of the newer commit. [keys],
// or null (cancelled)
export function askBuildCommits(d) {
  return new Promise(res => {
    const dl = openDialog(`<form method="dialog"><h4>Build ${esc(d.title || d.name)}</h4>${commitsHtml(d)}
      <div class="row" style="justify-content:flex-end;margin-top:12px"><button value="no">Cancel</button><button value="ok" class="primary">Build</button></div></form>`, {cls: 'ask wide'});
    dl.addEventListener('close', () => { res(dl.returnValue === 'ok' ? commitsPicked(dl) : null); });
  });
}
// (Run… of the chosen, pre: {cells}: a box in each cell, exactly those ticked at first, a point's or a machine's box all of
// its; {cells} then too, and on, points: theirs)
export function askRun(d, how, toBuild, pre = null) {
  return new Promise(res => {
    const R = Math.max(1, (d.repeats || 1) - (d.warmup || 0)), targets = [...new Set(d.runs.map(r => r.target))], machines = [...new Set(targets.map(t => t.split('%')[0]))];
    const builds = buildsByPoint(d), slots = new Map(), pts = new Map(), one = d.one_run || [], axes = Object.keys(d.axes || {});
    for (const r of d.runs) {
      const k = r.target + '\u0000' + r.key;
      if (!slots.has(k)) slots.set(k, {target: r.target, slug: pointOf(r), have: r.have || {'': 0}, warmed: r.warmed || {}, cold: r.cold || [], problem: r.problem, pins: r.pins || [],
        never: neverOf(d, r.target, pointOf(r)), some: neverSome(d, r.target, pointOf(r)) || {}});  // (never run: none goes in; of a run of several points: those of them)
      if (!pts.has(pointOf(r))) pts.set(pointOf(r), r);
    }
    const valsOf = r => (axes.length ? axes : Object.keys(r.values || {})).filter(n => !one.includes(n)).map(n => `${n}=${r.values[n] === undefined ? '' : valText(shownVal(n, r.values[n]))}`).join('  ') || pointOf(r);
    let repin = new Set();  // (the commits ticked to build anew: the runs there are of their builds no longer count)
    const anew = x => x.pins.some(k => repin.has(k));
    const low = x => anew(x) ? 0 : Math.min(...Object.values(x.have));
    const warm = d.warmup || 0, cold = (x, k) => Math.max(0, warm - (anew(x) ? 0 : x.warmed[k] || 0));  // (the warm-up runs a point has not yet)
    const cm = !!pre, cOn = new Set(cm ? pre.cells.map(([t, p]) => t + '\u0000' + p) : []);  // (of the chosen: a box in each cell)
    const ptOn = new Set(pts.keys()), tOn = new Set(app.runOn ? [app.runOn] : targets);
    const cellBox = (t, r) => { const x = slots.get(t + '\u0000' + r.key), off = !x || x.problem || x.never;
      return `<label class="rcell"><input type="checkbox" data-rcell data-rct="${esc(t)}" data-rcp="${esc(pointOf(r))}" aria-label="${esc(`${tT(t)}, ${valsOf(r)}`)}" ${off ? 'disabled' : cOn.has(t + '\u0000' + pointOf(r)) ? 'checked' : ''}><span data-rcv></span></label>`; };
    const dl = openDialog(`<form method="dialog"><h4>Run ${esc(d.title || d.name)}</h4>
      <p class="meta">The runs there are stay as they ran: a new one is the next repeat of its point. A cell: the runs of the point that count (under way, or completed and not outdated; warm-up runs not) of the study's ${R}${one.length ? `; a run of several points (${esc(one.join(', '))}): the fewest of its points (hover: each), the runs only of those short of them` : ''}.</p>
      ${machinesSaid(d)}${cm ? `<p class="meta">Exactly the cells ticked${pre.cells.length ? `: the ${pre.cells.length} chosen to run` : ''} (a point's box, or a machine's, ticks all of its).</p>` : ''}
      <div class="nums"><label><input type="radio" name="rhow" value="fill" ${how === 'fill' ? 'checked' : ''}> up to the study's ${R} run${R > 1 ? 's' : ''}</label>
        <label><input type="radio" name="rhow" value="more" ${how === 'more' ? 'checked' : ''}> <input type="number" min="1" step="1" data-rn value="${R}"> more of each</label>
        <label>after <input type="number" min="0" step="1" data-rw value="0"> warm-up runs</label></div>
      <div class="wrap" style="max-height:40vh;overflow:auto;margin:4px 0 10px"><table class="runs"><tr><th><input type="checkbox" data-rpall title="all the points, or none"></th><th>point</th>${one.length ? '<th>points</th>' : ''}${targets.map(t => `<th><label><input type="checkbox" data-ron="${esc(t)}" ${tOn.has(t) ? 'checked' : ''}> ${esc(tT(t))}</label>${(d.machines || {})[t] ? ` ${machineBadge(d.machines[t])}` : ''}</th>`).join('')}</tr>
        ${[...pts.values()].map(r => `<tr><td><input type="checkbox" data-rpt="${esc(pointOf(r))}" aria-label="${esc(`point ${valsOf(r)}${builds ? ' ' + buildsT(builds.get(pointOf(r))) : ''}`)}" ${ptOn.has(pointOf(r)) ? 'checked' : ''}></td><td><span class="mono">${esc(valsOf(r))}</span>${builds ? ` <span class="meta">${esc(buildsT(builds.get(pointOf(r))))}</span>` : ''}</td>${one.length ? `<td class="meta">${Math.max(...[...slots.values()].filter(x => x.slug === pointOf(r)).map(x => Object.keys(x.have).length))}</td>` : ''}${targets.map(t => `<td data-rc="${esc(t + '\u0000' + r.key)}">${cm ? cellBox(t, r) : ''}</td>`).join('')}</tr>`).join('')}</table></div>
      <p><b data-rsum></b> <span class="meta" data-rnever></span> <span class="meta" data-rhours></span><span class="meta" data-rbuild></span></p>
      ${commitsHtml(d)}
      <b>Shared data</b> <span class="meta">(<code>{shared_dir}</code>: what runs leave there for later runs, e.g. a tune cache)</span>
      <div data-shbox><p class="meta pulse">looking on ${machines.map(m => esc(mT(m))).join(', ')}…</p></div>
      <div class="row" style="justify-content:flex-end;margin-top:12px"><button value="no">Cancel</button><button value="ok" class="primary" data-rgo>Run</button></div></form>`, {cls: 'ask wide'});
    const pick = () => {
      const P = [...dl.querySelectorAll('[data-rpt]:checked')].map(x => x.dataset.rpt), T = [...dl.querySelectorAll('[data-ron]:checked')].map(x => x.dataset.ron);
      const nv = dl.querySelector('[data-rn]').value.trim(), wv = dl.querySelector('[data-rw]').value.trim();
      const cells = cm ? [...dl.querySelectorAll('[data-rcell]:checked')].map(x => [x.dataset.rct, x.dataset.rcp]) : null;
      return {how: dl.querySelector('[name=rhow]:checked').value, points: cells ? [...new Set(cells.map(c => c[1]))] : P, on: cells ? [...new Set(cells.map(c => c[0]))] : T, cells,
        n: /^\d+$/.test(nv) ? +nv : -1, w: wv === '' ? 0 : /^\d+$/.test(wv) ? +wv : -1};
    };
    const runsOf = (x, c) => {  // (how many runs go in of a point on a machine)
      if (x.problem || x.never) return 0;
      const of = Object.keys(x.have).filter(k => !(k in x.some)), most = f => Math.max(...of.map(f));  // (as the server's new_runs: of a run of several points, those lacking most)
      const need = k => cold(x, k) + (c.how === 'more' ? c.n : Math.max(0, R - (anew(x) ? 0 : x.have[k])));
      return most(k => Math.max(c.how === 'more' ? c.w - cold(x, k) : 0, need(k) && !cold(x, k) && x.cold.includes(k) ? 1 : 0)) + most(need);
    };
    const upd = () => {
      const c = pick(), P = new Set(c.points), T = new Set(c.on), C = new Set((c.cells || []).map(([t, p]) => t + '\u0000' + p));
      const inside = x => cm ? C.has(x.target + '\u0000' + x.slug) : P.has(x.slug) && T.has(x.target);
      repin = new Set(commitsPicked(dl));
      let n = 0, nh = 0, nv = 0;
      for (const [k, x] of slots) {
        const cell = dl.querySelector(`[data-rc="${CSS.escape(k)}"]`);
        if (!cell) continue;
        const go = inside(x) && c.n >= 0 && c.w >= 0 ? runsOf(x, c) : 0, h = low(x);
        n += go; nh += go * ((d.per_run || {})[x.target + ' ' + x.slug] || 0); nv += inside(x) && !!x.never;
        const each = Object.entries(x.have).filter(([s]) => s).map(([s, v]) => `${s}: ${v}`).join('\n');
        (cm ? cell.querySelector('[data-rcv]') : cell).innerHTML = x.problem ? `<span class="bad" title="${esc(msgT(x.problem))}">problem</span>` : x.never ? `<span class="meta" title="${esc(`never run: ${x.never} (a rule of the study): left out`)}">never run</span>` : `<span class="${h >= R ? 'ok' : ''}" title="${esc(`${h} of ${R} runs that count${each ? '\n' + each : ''}`)}">${h}/${R}</span>${go ? ` <b>+${go}</b>` : ''}`;
      }
      const why = c.how === 'more' && c.n < 1 ? 'how many more?' : c.w < 0 ? 'the warm-up runs: a whole number' : cm && !c.cells.length ? 'tick the cells' : !c.points.length ? 'choose the points' : !c.on.length ? 'choose the machines' : !n ? (c.how === 'fill' ? 'each has its runs: nothing to run (more of each?)' : 'nothing to run') : '';
      dl.querySelector('[data-rsum]').textContent = why || `${n} run${n > 1 ? 's' : ''}`;
      dl.querySelector('[data-rnever]').textContent = nv ? `· ${nv} never run, left out (a rule of the study)` : '';
      dl.querySelector('[data-rhours]').textContent = !why && nh ? `${fmtH(nh, 'about ')} node-hours (time limits)` : '';
      dl.querySelector('[data-rbuild]').textContent = repin.size ? '; the builds of the newer commit first' : toBuild ? `; ${toBuild} build${toBuild > 1 ? 's' : ''} first (not up to date)` : '';
      const go = dl.querySelector('[data-rgo]');
      go.disabled = !!why; go.textContent = why ? 'Run' : `Run ${n}`;
      const all = dl.querySelector('[data-rpall]'), some = (b, sel) => { const xs = [...dl.querySelectorAll(`[data-rcell]:not(:disabled)${sel}`)], k = xs.filter(x => x.checked).length; b.checked = !!k && k === xs.length; b.indeterminate = !!k && k < xs.length; };
      if (!cm) { all.checked = c.points.length === pts.size; all.indeterminate = !!c.points.length && c.points.length < pts.size; return; }
      some(all, '');  // (of the cells ticked: a point's box, a machine's, all of them)
      dl.querySelectorAll('[data-rpt]').forEach(b => some(b, `[data-rcp="${CSS.escape(b.dataset.rpt)}"]`));
      dl.querySelectorAll('[data-ron]').forEach(b => some(b, `[data-rct="${CSS.escape(b.dataset.ron)}"]`));
    };
    dl.addEventListener('input', ev => { if (ev.target.matches('[data-rn], [data-rw]')) dl.querySelector('[name=rhow][value=more]').checked = true; if (ev.target.type !== 'checkbox') upd(); });  // (a box: on change, else put back here)
    dl.addEventListener('change', ev => {
      const b = ev.target;
      if (cm && b.matches('[data-rpall], [data-rpt], [data-ron]')) {  // (all of its cells)
        const sel = b.matches('[data-rpt]') ? `[data-rcp="${CSS.escape(b.dataset.rpt)}"]` : b.matches('[data-ron]') ? `[data-rct="${CSS.escape(b.dataset.ron)}"]` : '';
        dl.querySelectorAll(`[data-rcell]:not(:disabled)${sel}`).forEach(x => { x.checked = b.checked; });
      } else if (b.matches('[data-rpall]')) dl.querySelectorAll('[data-rpt]').forEach(x => { x.checked = b.checked; });
      upd();
    });
    dl.addEventListener('keydown', ev => { if (ev.key === 'Enter' && ev.target.tagName === 'INPUT') ev.preventDefault(); });
    const show = o => {
      const box = dl.querySelector('[data-shbox]');
      if (!box) return;
      if (o.error) { box.innerHTML = `<div class="banner err">${esc(o.error)}</div>`; return; }
      const ms = (o.machines || []).filter(m => machines.includes(m.machine)), any = ms.some(m => m.dirs && m.dirs.length);
      box.innerHTML = (any ? '<div class="banner warn" style="margin:4px 0">Shared data is still there: the runs find it (tick and delete what should go first, or run with it).</div>' : '<p class="meta">none on these machines</p>')
        + ms.filter(m => m.error || (m.dirs || []).length).map(m => `<div style="margin-top:6px"><b>${esc(tT(m.machine))}</b> <span class="meta mono">${esc(shPath(m.dir))}</span>
          ${m.error ? `<div class="bad">${esc(m.error)}</div>` : `<div class="mono" style="font-size:12.5px">${m.dirs.map(x => `<label style="display:block;padding-left:${(x.depth - 1) * 18}px"><input type="checkbox" data-stsel="${esc(m.machine)}" value="${esc(x.path)}"> ${esc(shPath(x.path.split('/').pop()))} <span class="meta">${kbText(x.kb)}</span></label>`).join('')}</div>
          <button type="button" class="small danger" data-stdel="${esc(m.machine)}">Delete ticked</button>`}</div>`).join('');
    };
    const look = del => api(`/api/study/${encodeURIComponent(d.name)}/shared`, del ? {delete: del} : {}).then(show).catch(e => show({error: e.message}));
    dl.addEventListener('click', ev => {
      const b = ev.target.closest('[data-stdel]');
      if (!b) return;
      const m = b.dataset.stdel, paths = [...dl.querySelectorAll(`[data-stsel="${CSS.escape(m)}"]:checked`)].map(x => x.value);
      if (!paths.length) return toast('Tick the directories to delete first');
      if (!confirm(`Delete on ${mT(m)}: ${paths.join(', ')} (with all in ${paths.length > 1 ? 'them' : 'it'})?`)) return;
      dl.querySelector('[data-shbox]').innerHTML = '<p class="meta pulse">deleting…</p>';
      look({machine: m, paths});
    });
    dl.addEventListener('close', () => {
      const c = pick();
      res(dl.returnValue === 'ok' ? {mode: c.how === 'more' ? 'again' : 'fill', cells: c.cells, points: c.points.length === pts.size || c.cells ? [] : c.points, on: c.on.length === targets.length && !c.cells ? null : c.on,
        batch: c.how === 'more' ? {warmup: c.w, runs: c.n} : null, repin: [...repin]} : null);
    });
    upd();
    look();
  });
}
