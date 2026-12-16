// The dialogs of a study's runs: Try, Run, deleting runs, the builds' commits
import {app} from '../app.js';
import {oldBadge} from '../history.js';
import {buildT, mT, shownVal, tT} from '../lib/names.js';
import {toast} from '../lib/toast.js';
import {api, esc, fmtBytes, fmtH, valText} from '../lib/util.js';
import {accBadge} from './accept.js';
import {machinesSaid} from './batches.js';
import {machineBadge} from './chips.js';
import {RUN_FAILED, isOutdated, outdatedOf, pointOf, repSay} from './facts.js';
import {runPoints, warmBadge} from './study.js';
import {runBadge} from './view.js';
// --- Try and Run: the dialogs --------------------------------------------------------------------------------------
// Try: one run of each of the points on each of the machines, asked each time (nothing chosen beforehand): null, or
// {points, on, values}
export function askTry(d) {
  return new Promise(res => {
    const dl = document.createElement('dialog');
    dl.className = 'ask wide';
    const pts = d.points || [], ts = d.all_targets || [], axes = Object.keys(d.axes || {}), J = v => JSON.stringify(v);
    const oneRun = d.one_run || [], CVG = (d.run_groups || []).length ? ['code', 'variant'] : [];
    const vary = Object.entries(d.axes || {}).filter(([, vs]) => (vs || []).length > 1);  // (the values to choose of)
    const resText = r => !r ? '' : [r.nodes ? `${r.nodes} node${r.nodes > 1 ? 's' : ''}` : '', r.ntasks ? `${r.ntasks} task${r.ntasks > 1 ? 's' : ''}` : ''].filter(Boolean).join(', ');
    const valsText = p => (axes.length ? axes : Object.keys(p.values)).filter(n => !oneRun.includes(n)).map(n => `${n}=${p.values[n] === undefined ? '' : valText(shownVal(n, p.values[n]))}`).join('  ');
    dl.innerHTML = `<form method="dialog"><h4>Try ${esc(d.title || d.name)}</h4>
      <p class="meta">One run of each, to check that the study runs and its values come back. They are runs of the study like any other${d.warmup ? ', the first of a point its warm-up' : ''}: <b>Run…</b> adds what is missing.</p>
      ${vary.length ? `<div class="row"><b>Values</b><span class="meta">tried: the points of those only; of values in one run, a run has only those ticked (<a href="#" data-tvall="1">all</a>)</span></div>
      <div class="tvals">${vary.map(([n, vs]) => `<div><b class="mono" title="${CVG.includes(n) ? 'run groups: a run has the builds ticked (the blocks of the others not written: # shipyard: for CODE)' : oneRun.includes(n) ? 'in one run: each run has its values (those ticked)' : 'a run each'}">${esc(n)}${CVG.includes(n) ? ' <span class="meta">(run groups)</span>' : oneRun.includes(n) ? ' <span class="meta">(in one run)</span>' : ''}</b><span class="meta">(<a href="#" data-tvn="${esc(n)}" data-on="1" title="tick every value of ${esc(n)}">all</a> · <a href="#" data-tvn="${esc(n)}" data-on="" title="untick every value of ${esc(n)} (then tick the ones to try)">none</a>)</span>${vs.map((v, i) =>
        `<label><input type="checkbox" data-tval="${esc(n)}" data-ti="${i}" checked><span class="mono">${esc(valText(shownVal(n, v)))}</span></label>`).join('')}</div>`).join('')}</div>` : ''}
      <div class="row"><b>Points</b><span class="meta">(<a href="#" data-tall="1">all</a> · <a href="#" data-tall="">none</a>)</span></div>
      <div class="picklist">${pts.map(p => `<label class="${p.problem ? 'off' : ''}" title="${esc(p.problem || p.slug)}"><input type="checkbox" data-tpt="${esc(p.slug)}" ${p.problem ? 'disabled' : ''}><span class="mono">${esc(valsText(p))}<span data-tnp></span></span><span class="meta">${esc(p.problem || resText(p.res))}</span></label>`).join('') || '<p class="meta">The study has no points.</p>'}<p class="meta" data-tnone hidden>No point has the values ticked.</p></div>
      <b>Machines</b>
      <div class="picklist">${ts.map(t => `<label><input type="checkbox" data-ton="${esc(t)}"><span>${esc(tT(t))}</span></label>`).join('')}</div>
      <p><b data-tsum></b> <span class="meta" data-thours></span></p>
      <div class="row" style="justify-content:flex-end"><button value="no">Cancel</button><button value="ok" class="primary" data-tgo disabled>Try</button></div></form>`;
    const chosen = () => {  // ({name: [values ticked]} of the names not all ticked; null: all)
      const out = {};
      for (const [n, vs] of vary) {
        const on = [...dl.querySelectorAll(`[data-tval="${CSS.escape(n)}"]`)].filter(x => x.checked).map(x => vs[+x.dataset.ti]);
        if (on.length < vs.length) out[n] = on;
      }
      return Object.keys(out).length ? out : null;
    };
    const has = (sel, a) => Object.entries(sel || {}).every(([n, vs]) => !(n in a) || vs.some(v => J(v) === J(a[n])));
    const inPoint = (p, sel) => !has(sel, p.axes || {}) ? 0 : p.subs ? p.subs.filter(a => has(sel, a)).length : 1;  // (its points of the values ticked)
    const pick = () => {
      const P = [...dl.querySelectorAll('[data-tpt]:checked')].filter(x => !x.closest('label').hidden).map(x => x.dataset.tpt), T = [...dl.querySelectorAll('[data-ton]:checked')].map(x => x.dataset.ton);
      return {points: P, on: T, values: chosen()};
    };
    const upd = () => {
      const sel = chosen(), empty = vary.find(([n]) => sel && sel[n] && !sel[n].length);
      let shown = 0;
      for (const p of pts) {
        const lab = dl.querySelector(`[data-tpt="${CSS.escape(p.slug)}"]`).closest('label'), k = empty ? 0 : inPoint(p, sel);
        lab.hidden = !k;
        shown += !!k;
        lab.querySelector('[data-tnp]').textContent = p.npoints ? `  (${k < p.npoints ? `${k} of ` : ''}${p.npoints} points: ${oneRun.join(', ')})` : '';
      }
      const none = dl.querySelector('[data-tnone]');
      if (none) none.hidden = !!shown || !pts.length;
      const x = pick(), n = x.points.length * x.on.length;
      const nh = x.points.reduce((a, p) => a + x.on.reduce((b, t) => b + ((d.per_run || {})[t + ' ' + p] || 0), 0), 0);
      const why = empty ? `${empty[0]}: tick at least one value` : !x.points.length ? 'choose the points' : !x.on.length ? 'choose the machines' : '';
      dl.querySelector('[data-tsum]').textContent = why || `${n} run${n > 1 ? 's' : ''}`;
      dl.querySelector('[data-thours]').textContent = !why && nh && !sel ? `about ${fmtH(nh)} node-hours (time limits)` : '';
      dl.querySelector('[data-tgo]').disabled = !!why;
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
    dl.addEventListener('close', () => { res(dl.returnValue === 'ok' ? pick() : null); dl.remove(); });
    document.body.append(dl);
    dl.showModal();
    upd();
  });
}
// Delete runs…: the runs that are not under way, with what each takes (here: its files copied back;
// there: its directory on the machine), looked up first; ticked by kind (outdated, failed, warm-up) or one by one;
// then asked. The ids to delete, or null
export function askDeleteRuns(d) {
  return new Promise(res => {
    const dl = document.createElement('dialog');
    dl.className = 'ask wide';
    dl.innerHTML = `<form method="dialog"><h4>Delete runs of ${esc(d.title || d.name)}</h4><div data-dlist><p class="meta pulse">looking here and on the machines…</p></div>
      <div class="banner warn" data-dmiss style="margin:8px 0 0" hidden></div>
      <div class="row" style="justify-content:flex-end;margin-top:12px"><span class="meta" data-dsum style="margin-right:auto"></span><button value="no">Cancel</button><button value="ok" class="primary" data-ddel disabled>Delete</button></div></form>`;
    let runs = [];
    const chosen = () => [...dl.querySelectorAll('[data-did]:checked')].map(x => +x.dataset.did);
    const upd = () => {
      const ids = new Set(chosen()), sel = runs.filter(r => ids.has(r.id)), b = dl.querySelector('[data-ddel]');
      b.disabled = !sel.length; b.textContent = `Delete ${sel.length || ''}`.trim();
      const kb = sel.reduce((a, r) => a + (r.kb || 0), 0), rk = sel.reduce((a, r) => a + (r.remote_kb || 0), 0);
      dl.querySelector('[data-dsum]').textContent = sel.length ? `${sel.length} run${sel.length > 1 ? 's' : ''}: ${kbText(kb) || '0'} here, ${kbText(rk) || '0'} on the machines` : 'tick the runs to delete';
      const n = sel.filter(r => r.fetchable).length, w = dl.querySelector('[data-dmiss]');
      w.hidden = !n; w.textContent = n ? `${n} of them still miss${n > 1 ? '' : 'es'} files that Fetch could copy back: gone with their directories then` : '';
    };
    const KINDS = [['outdated', 'outdated', isOutdated], ['failed', 'failed', r => RUN_FAILED.includes(r.state)], ['warm', 'warm-up', r => r.warm], ['all', 'all', () => true]];
    dl.addEventListener('change', upd);
    dl.addEventListener('click', ev => {
      const k = ev.target.closest('[data-dkind]');
      if (!k) return;
      ev.preventDefault();
      const f = (KINDS.find(x => x[0] === k.dataset.dkind) || [, , () => false])[2];
      dl.querySelectorAll('[data-did]').forEach(x => { x.checked = !!f(runs.find(r => r.id === +x.dataset.did)); });
      upd();
    });
    dl.addEventListener('close', () => { res(dl.returnValue === 'ok' ? chosen() : null); dl.remove(); });
    document.body.append(dl);
    dl.showModal();
    api(`/api/study/${encodeURIComponent(d.name)}/runs`, {}).then(o => {
      const box = dl.querySelector('[data-dlist]');
      if (!box) return;
      runs = o.runs;
      const tot = (f, k) => kbText(runs.filter(f).reduce((a, r) => a + (r[k] || 0), 0)) || '0';
      box.innerHTML = `<p class="meta">The runs kept (not under way): ${runs.length}, ${tot(() => true, 'kb')} here (their files copied back), ${tot(() => true, 'remote_kb')} on the machines (their directories). Each ticked one goes, and it cannot be undone: its directory on the machine, its files copied back, its row in the results and its state; the shared directory stays. A point then short of its runs: <b>Run…</b> runs it anew.</p>
        ${(o.machines || []).map(m => `<div class="banner warn" style="margin:4px 0">${esc(tT(m.machine))}: ${esc(m.error)}</div>`).join('')}
        <div class="row" style="gap:10px;margin:4px 0">tick: ${KINDS.map(([k, l, f]) => (n => `<a href="#" data-dkind="${k}">${l} (${n})</a>`)(runs.filter(f).length)).join(' · ')} · <a href="#" data-dkind="none">none</a></div>
        <div class="wrap" style="max-height:50vh;overflow:auto"><table class="runs"><tr><th></th><th>machine</th><th>point</th><th>run</th><th>state</th><th class="num">here</th><th class="num">there</th></tr>
        ${runs.map(r => `<tr><td><input type="checkbox" data-did="${r.id}" ${isOutdated(r) ? 'checked' : ''}></td><td>${esc(tT(r.target))}</td><td class="mono">${esc(r.slug)}${r.npoints ? ` <span class="meta">(${r.npoints} point${r.npoints > 1 ? 's' : ''})</span>` : ''}</td><td data-sort="${r.rep ?? ''}">${repSay(r)}${r.warm ? warmBadge(r) : ''}</td>
          <td>${runBadge(r.state)}${isOutdated(r) ? ' ' + oldBadge(r.id, outdatedOf(r)) : r.accepted ? ' ' + accBadge(r.id, r.accepted) : ''}</td><td class="num" data-sort="${r.kb || 0}">${kbText(r.kb) || '–'}</td><td class="num" data-sort="${r.remote_kb ?? -1}">${r.remote_kb == null ? '–' : kbText(r.remote_kb)}</td></tr>`).join('') || '<tr><td colspan="7" class="meta">none</td></tr>'}</table></div>`;
      upd();
    }).catch(e => { const box = dl.querySelector('[data-dlist]'); if (box) box.innerHTML = `<div class="banner err">${esc(e.message)}</div>`; });
  });
}
const kbText = k => k == null ? '' : fmtBytes(k * 1024);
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
    <p class="meta" style="margin-top:-6px">Ticked: pinned anew, its builds of the newer commit; the runs there are of the older one are then outdated (kept: Results, Plot by <code>commit</code>, when ticked).</p>` : '';
}
const commitsPicked = dl => [...dl.querySelectorAll('[data-repin]:checked')].map(x => x.dataset.repin);
// Build (a study whose clones moved on since its commits were pinned): which to build of the newer commit. [keys],
// or null (cancelled)
export function askBuildCommits(d) {
  return new Promise(res => {
    const dl = document.createElement('dialog');
    dl.className = 'ask wide';
    dl.innerHTML = `<form method="dialog"><h4>Build ${esc(d.title || d.name)}</h4>${commitsHtml(d)}
      <div class="row" style="justify-content:flex-end;margin-top:12px"><button value="no">Cancel</button><button value="ok" class="primary">Build</button></div></form>`;
    dl.addEventListener('close', () => { res(dl.returnValue === 'ok' ? commitsPicked(dl) : null); dl.remove(); });
    document.body.append(dl);
    dl.showModal();
  });
}
export function askRun(d, how, toBuild) {
  return new Promise(res => {
    const dl = document.createElement('dialog');
    dl.className = 'ask wide';
    const R = Math.max(1, (d.repeats || 1) - (d.warmup || 0)), targets = [...new Set(d.runs.map(r => r.target))], machines = [...new Set(targets.map(t => t.split('%')[0]))];
    const slots = new Map(), pts = new Map(), one = d.one_run || [], axes = Object.keys(d.axes || {});
    for (const r of d.runs) {
      const k = r.target + '\u0000' + r.key;
      if (!slots.has(k)) slots.set(k, {target: r.target, slug: pointOf(r), have: r.have || {'': 0}, warmed: r.warmed || {}, cold: r.cold || [], problem: r.problem, pins: r.pins || []});
      if (!pts.has(pointOf(r))) pts.set(pointOf(r), r);
    }
    const valsOf = r => (axes.length ? axes : Object.keys(r.values || {})).filter(n => !one.includes(n)).map(n => `${n}=${r.values[n] === undefined ? '' : valText(shownVal(n, r.values[n]))}`).join('  ') || pointOf(r);
    let repin = new Set();  // (the commits ticked to build anew: the runs there are of their builds no longer count)
    const anew = x => x.pins.some(k => repin.has(k));
    const low = x => anew(x) ? 0 : Math.min(...Object.values(x.have));
    const warm = d.warmup || 0, cold = (x, k) => Math.max(0, warm - (anew(x) ? 0 : x.warmed[k] || 0));  // (the warm-up runs a point has not yet)
    const ptOn = runPoints.size ? new Set(runPoints) : new Set(pts.keys()), tOn = new Set(app.runOn ? [app.runOn] : targets);
    dl.innerHTML = `<form method="dialog"><h4>Run ${esc(d.title || d.name)}</h4>
      <p class="meta">The runs there are stay as they ran: a new one is the next repeat of its point. A cell: the runs of the point that count (under way, or completed and not outdated; warm-up runs not) of the study's ${R}${one.length ? `; a run of several points (${esc(one.join(', '))}): the fewest of its points (hover: each), the runs only of those short of them` : ''}.</p>
      ${machinesSaid(d)}
      <div class="nums"><label><input type="radio" name="rhow" value="fill" ${how === 'fill' ? 'checked' : ''}> up to the study's ${R} run${R > 1 ? 's' : ''}</label>
        <label><input type="radio" name="rhow" value="more" ${how === 'more' ? 'checked' : ''}> <input type="number" min="1" step="1" data-rn value="${R}"> more of each</label>
        <label>after <input type="number" min="0" step="1" data-rw value="0"> warm-up runs</label></div>
      <div class="wrap" style="max-height:40vh;overflow:auto;margin:4px 0 10px"><table class="runs"><tr><th><input type="checkbox" data-rpall title="all the points, or none"></th><th>point</th>${one.length ? '<th>points</th>' : ''}${targets.map(t => `<th><label><input type="checkbox" data-ron="${esc(t)}" ${tOn.has(t) ? 'checked' : ''}> ${esc(tT(t))}</label>${(d.machines || {})[t] ? ` ${machineBadge(d.machines[t])}` : ''}</th>`).join('')}</tr>
        ${[...pts.values()].map(r => `<tr><td><input type="checkbox" data-rpt="${esc(pointOf(r))}" ${ptOn.has(pointOf(r)) ? 'checked' : ''}></td><td class="mono">${esc(valsOf(r))}</td>${one.length ? `<td class="meta">${Math.max(...[...slots.values()].filter(x => x.slug === pointOf(r)).map(x => Object.keys(x.have).length))}</td>` : ''}${targets.map(t => `<td data-rc="${esc(t + '\u0000' + r.key)}"></td>`).join('')}</tr>`).join('')}</table></div>
      <p><b data-rsum></b> <span class="meta" data-rhours></span><span class="meta" data-rbuild></span></p>
      ${commitsHtml(d)}
      <b>Shared data</b> <span class="meta">(<code>{shared_dir}</code>: what runs leave there for later runs, e.g. a tune cache)</span>
      <div data-shbox><p class="meta pulse">looking on ${machines.map(m => esc(mT(m))).join(', ')}…</p></div>
      <div class="row" style="justify-content:flex-end;margin-top:12px"><button value="no">Cancel</button><button value="ok" class="primary" data-rgo>Run</button></div></form>`;
    const pick = () => {
      const P = [...dl.querySelectorAll('[data-rpt]:checked')].map(x => x.dataset.rpt), T = [...dl.querySelectorAll('[data-ron]:checked')].map(x => x.dataset.ron);
      const nv = dl.querySelector('[data-rn]').value.trim(), wv = dl.querySelector('[data-rw]').value.trim();
      return {how: dl.querySelector('[name=rhow]:checked').value, points: P, on: T, n: /^\d+$/.test(nv) ? +nv : -1, w: wv === '' ? 0 : /^\d+$/.test(wv) ? +wv : -1};
    };
    const runsOf = (x, c) => {  // (how many runs go in of a point on a machine)
      if (x.problem) return 0;
      const of = Object.keys(x.have), most = f => Math.max(...of.map(f));  // (as the server's new_runs: of a run of several points, those lacking most)
      const need = k => cold(x, k) + (c.how === 'more' ? c.n : Math.max(0, R - (anew(x) ? 0 : x.have[k])));
      return most(k => Math.max(c.how === 'more' ? c.w - cold(x, k) : 0, need(k) && !cold(x, k) && x.cold.includes(k) ? 1 : 0)) + most(need);
    };
    const upd = () => {
      const c = pick(), P = new Set(c.points), T = new Set(c.on);
      repin = new Set(commitsPicked(dl));
      let n = 0, nh = 0;
      for (const [k, x] of slots) {
        const cell = dl.querySelector(`[data-rc="${CSS.escape(k)}"]`);
        if (!cell) continue;
        const go = P.has(x.slug) && T.has(x.target) && c.n >= 0 && c.w >= 0 ? runsOf(x, c) : 0, h = low(x);
        n += go; nh += go * ((d.per_run || {})[x.target + ' ' + x.slug] || 0);
        const each = Object.entries(x.have).filter(([s]) => s).map(([s, v]) => `${s}: ${v}`).join('\n');
        cell.innerHTML = x.problem ? `<span class="bad" title="${esc(x.problem)}">problem</span>` : `<span class="${h >= R ? 'ok' : ''}" title="${esc(`${h} of ${R} runs that count${each ? '\n' + each : ''}`)}">${h}/${R}</span>${go ? ` <b>+${go}</b>` : ''}`;
      }
      const why = c.how === 'more' && c.n < 1 ? 'how many more?' : c.w < 0 ? 'the warm-up runs: a whole number' : !c.points.length ? 'choose the points' : !c.on.length ? 'choose the machines' : !n ? (c.how === 'fill' ? 'each has its runs: nothing to run (more of each?)' : 'nothing to run') : '';
      dl.querySelector('[data-rsum]').textContent = why || `${n} run${n > 1 ? 's' : ''}`;
      dl.querySelector('[data-rhours]').textContent = !why && nh ? `about ${fmtH(nh)} node-hours (time limits)` : '';
      dl.querySelector('[data-rbuild]').textContent = repin.size ? '; the builds of the newer commit first' : toBuild ? `; ${toBuild} build${toBuild > 1 ? 's' : ''} first (not up to date)` : '';
      const go = dl.querySelector('[data-rgo]');
      go.disabled = !!why; go.textContent = why ? 'Run' : `Run ${n}`;
      const all = dl.querySelector('[data-rpall]');
      all.checked = c.points.length === pts.size; all.indeterminate = !!c.points.length && c.points.length < pts.size;
    };
    dl.addEventListener('input', ev => { if (ev.target.matches('[data-rn], [data-rw]')) dl.querySelector('[name=rhow][value=more]').checked = true; if (!ev.target.matches('[data-rpall]')) upd(); });  // (the box of all: on change, else put back here)
    dl.addEventListener('change', ev => {
      if (ev.target.matches('[data-rpall]')) dl.querySelectorAll('[data-rpt]').forEach(x => { x.checked = ev.target.checked; });
      upd();
    });
    dl.addEventListener('keydown', ev => { if (ev.key === 'Enter' && ev.target.tagName === 'INPUT') ev.preventDefault(); });
    const show = o => {
      const box = dl.querySelector('[data-shbox]');
      if (!box) return;
      if (o.error) { box.innerHTML = `<div class="banner err">${esc(o.error)}</div>`; return; }
      const ms = (o.machines || []).filter(m => machines.includes(m.machine)), any = ms.some(m => m.dirs && m.dirs.length);
      box.innerHTML = (any ? '<div class="banner warn" style="margin:4px 0">Shared data is still there: the runs find it (tick and delete what should go first, or run with it).</div>' : '<p class="meta">none on these machines</p>')
        + ms.filter(m => m.error || (m.dirs || []).length).map(m => `<div style="margin-top:6px"><b>${esc(tT(m.machine))}</b> <span class="meta mono">${esc(m.dir || '')}</span>
          ${m.error ? `<div class="bad">${esc(m.error)}</div>` : `<div class="mono" style="font-size:12.5px">${m.dirs.map(x => `<label style="display:block;padding-left:${(x.depth - 1) * 18}px"><input type="checkbox" data-stsel="${esc(m.machine)}" value="${esc(x.path)}"> ${esc(x.path.split('/').pop())} <span class="meta">${kbText(x.kb)}</span></label>`).join('')}</div>
          <button type="button" class="small" data-stdel="${esc(m.machine)}">Delete ticked</button>`}</div>`).join('');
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
      res(dl.returnValue === 'ok' ? {mode: c.how === 'more' ? 'again' : 'fill', points: c.points.length === pts.size ? [] : c.points, on: c.on.length === targets.length ? null : c.on,
        batch: c.how === 'more' ? {warmup: c.w, runs: c.n} : null, repin: [...repin]} : null);
      dl.remove();
    });
    document.body.append(dl);
    dl.showModal();
    upd();
    look();
  });
}
