// What a step's data points took (Settings → Steps: Times… beside a step's time; a data point's tab: Times…), to choose a
// step's time limit by: a dialog, a lane per machine and environment, each attempt that completed a dot at its time (warm-ups
// and repeats apart, each a tick), one that ran out of its time a ✕, min to max a line, the middle half a box and its median
// a line (of three at least), the step's limit a dashed line (its warm-ups' another, if theirs is not the same); a table of the
// same (n, min, median, mean, 95th percentile, max, 1.5 × the longest: what Run… counts on; "use": that as the step's time of
// the kinds ticked, in Settings). Of a data point: its own, or every data point of its step (a choice)
import {tT} from '../lib/names.js';
import {isPhone} from '../lib/phone.js';
import {api, closeBtn, esc, q} from '../lib/util.js';
import {openDialog} from '../lib/widgets.js';
import {PLOT_INK, PLOT_PAL, plotDark} from '../plot/data.js';

const TM_GROWTH = 1.5;  // (as runs/pack.py: a step counted on to take 1.5 × what it took)
let tmNow = null;  // {study, step, key, slug, target, limit, warmLimit, use, scope: 'point' | 'step', warm, reps, data, err}

// o: {study, step, limit, warmLimit (the time of its repeats, of its warm-ups as the form has them now; none: the study's), use
// ((v, kind) => …, kind: 'reps', 'warm' or 'both', the kinds ticked: Settings; none: no "use"), and of a data point: key, slug, target}
export function openTimes(o) {
  tmNow = {warm: true, reps: true, scope: o.key ? 'point' : 'step', ...o, data: null, err: null};
  const dl = openDialog(`<div class="row"><h4 style="margin:0"></h4><span style="margin-left:auto">${closeBtn('data-tmclose', 'Close', '', 'Close (Esc)')}</span></div><div class="tmbody"></div>`, {id: 'times-dlg', cls: 'ask wide'});
  dl.addEventListener('click', ev => {
    if (ev.target.closest('[data-tmclose]')) return dl.close();
    const u = ev.target.closest('[data-tmuse]');
    if (u && tmNow.use) { tmNow.use(u.dataset.tmuse, u.dataset.tmkind); dl.close(); }
  });
  dl.addEventListener('change', ev => {
    const t = ev.target;
    if (t.matches('[data-tmwarm]')) tmNow.warm = t.checked;
    else if (t.matches('[data-tmreps]')) tmNow.reps = t.checked;
    else if (t.matches('[data-tmscope]')) { tmNow.scope = t.value; return tmLoad(); }
    tmDraw();
  });
  const turned = new ResizeObserver(() => { if (tmNow && tmNow.data && tmW() !== tmNow.w) tmDraw(); });
  turned.observe(dl);
  dl.addEventListener('close', () => turned.disconnect());
  tmLoad();
}
// (a phone: the figure drawn as wide as the dialog, its texts at their size; 0: as wide as it is made, scaled)
const tmW = () => { const b = isPhone() && document.querySelector('#times-dlg .tmbody'); return b ? Math.round(b.clientWidth) : 0; };
async function tmLoad() {  // (the last answer shown meanwhile, its controls too: said to be loading)
  const o = tmNow;
  o.err = null; o.busy = true;
  tmDraw();
  try {
    const d = await api(`/api/study/${encodeURIComponent(o.study)}/steptimes?` + q(o.scope === 'point' ? {key: o.key} : {step: o.step}));
    if (tmNow === o) o.data = d;
  } catch (e) { if (tmNow === o) o.err = e.message; }
  if (tmNow === o) { o.busy = false; tmDraw(); }
}
const tmTitle = o => o.scope === 'point' ? `Times of data point ${o.slug}` : `Times of step ${o.step}`;
function tmDraw() {
  const dl = document.getElementById('times-dlg'), o = tmNow;
  if (!dl || !o) return;
  dl.querySelector('h4').textContent = tmTitle(o); o.w = tmW();
  const body = dl.querySelector('.tmbody'), was = document.activeElement && dl.contains(document.activeElement) ? tmFocusKey(document.activeElement) : null;
  body.innerHTML = o.err ? `<div class="err-inline">${esc(o.err)}</div>` : !o.data ? '<p class="meta pulse">loading…</p>' : tmHtml(o);
  const back = was && body.querySelector(was);
  if (back) back.focus();
}
const tmFocusKey = e => e.matches('[data-tmwarm]') ? '[data-tmwarm]' : e.matches('[data-tmreps]') ? '[data-tmreps]' : e.matches('[data-tmscope]') ? `[data-tmscope][value="${e.value}"]` : null;

// seconds as a time: 12.3s, 4m 05s, 1h 04m (a part 0 at the end left out); slurm: 00:04:05
function tmDur(s) {
  if (s < 60) return `${s < 10 ? Math.round(s * 10) / 10 : Math.round(s)}s`;
  const t = Math.round(s), h = Math.floor(t / 3600), m = Math.floor(t / 60) % 60, x = t % 60, two = n => String(n).padStart(2, '0');
  return h ? `${h}h ${two(m)}m${x ? ` ${two(x)}s` : ''}` : `${m}m${x ? ` ${two(x)}s` : ''}`;
}
const tmSlurm = s => { const t = Math.ceil(s / 60) * 60, two = n => String(n).padStart(2, '0'); return `${two(Math.floor(t / 3600))}:${two(Math.floor(t / 60) % 60)}:00`; };
const tmSecs = t => { const m = /^(?:(\d+)-)?(\d+)(?::(\d+))?(?::(\d+))?$/.exec(String(t ?? '').trim()); if (!m) return null; const [d, a, b, c] = m.slice(1).map(x => x === undefined ? undefined : +x);
  return d !== undefined ? d * 86400 + a * 3600 + (b || 0) * 60 + (c || 0) : b === undefined ? a * 60 : c === undefined ? a * 60 + b : a * 3600 + b * 60 + c; };
const tmAt = (xs, f) => { const i = (xs.length - 1) * f, lo = Math.floor(i); return xs[lo] + (xs[Math.ceil(i)] - xs[lo]) * (i - lo); };  // (sorted; linear between)
// of a target, the samples shown: {done (sorted s), out (ran out of time), stats}
function tmOf(o, t) {
  const shown = t.samples.filter(x => x.warm ? o.warm : o.reps), done = shown.filter(x => x.state === 'completed'), out = shown.filter(x => x.state !== 'completed');
  const s = done.map(x => x.s).sort((a, b) => a - b);
  return {shown, done, out, s, n: s.length, min: s[0], max: s[s.length - 1], mean: s.reduce((a, b) => a + b, 0) / (s.length || 1),
    med: s.length ? tmAt(s, 0.5) : null, q1: s.length ? tmAt(s, 0.25) : null, q3: s.length ? tmAt(s, 0.75) : null, p95: s.length ? tmAt(s, 0.95) : null,
    longest: Math.max(0, ...shown.map(x => x.s))};
}
// the limits drawn, of the kinds ticked: [{s, label, warm}] (one, of both the same)
function tmLimits(o, rep, warm) {
  const out = [];
  if (o.reps && rep) out.push({s: rep, label: 'limit', warm: false});
  if (o.warm && warm && !(o.reps && warm === rep)) out.push({s: warm, label: o.reps ? 'warm-ups' : 'limit', warm: true});
  return out;
}
function tmHtml(o) {
  const d = o.data, rep = tmSecs(o.limit ?? d.limit) || 0, warm = tmSecs(o.warmLimit ?? d.warm_limit ?? o.limit ?? d.limit) || 0, mode = plotDark() ? 'dark' : 'light', pal = PLOT_PAL[mode];
  const lim = s => s ? esc(tmDur(s)) : 'none of its own', said = rep === warm ? lim(rep) : `repeats ${lim(rep)}, warm-ups ${lim(warm)}`;
  const sw = (c, x = false) => `<svg width="12" height="12" aria-hidden="true">${x ? `<path d="M2 2L10 10M10 2L2 10" style="stroke:${c}" stroke-width="2"/>` : `<circle cx="6" cy="6" r="4.5" fill="${c}"/>`}</svg>`;
  const scope = o.key ? `<span class="tmscope" role="radiogroup" aria-label="whose times"><label><input type="radio" name="tmscope" data-tmscope value="point" ${o.scope === 'point' ? 'checked' : ''}> this data point</label>
    <label><input type="radio" name="tmscope" data-tmscope value="step" ${o.scope === 'step' ? 'checked' : ''}> every data point of step ${esc(o.step)}</label></span>` : '';
  const ctl = `<div class="tmctl">${scope}<label><input type="checkbox" data-tmwarm ${o.warm ? 'checked' : ''}> ${sw(pal[1])} warm-ups</label>
    <label><input type="checkbox" data-tmreps ${o.reps ? 'checked' : ''}> ${sw(pal[0])} repeats</label>
    ${o.busy ? '<span class="meta pulse" role="status">loading…</span>' : ''}<span class="meta">${sw('var(--err)', true)} ran out of time · ┆ the step's limit: ${said}</span></div>`;
  if (!d.targets.length) return ctl + `<p class="meta">No machine of the study runs ${o.scope === 'point' ? 'this data point' : `step ${esc(d.step)}`}.</p>`;
  const rows = d.targets.map(t => ({t, st: tmOf(o, t)}));
  return ctl + tmSvg(o, rows, tmLimits(o, rep, warm), mode) + tmTable(o, rows)
    + `<p class="meta">Each attempt that completed, its time as Slurm measured it (of every version of the step); one that ran out of its time took at least that. Run… counts on a step taking ${TM_GROWTH} × what its data point took the last time${o.use ? '; <b>use</b> sets the step\'s time of the kinds ticked to that of a machine (the repeats\', the warm-ups\' own, or both: one time for all machines, the largest you need)' : ''}.</p>`;
}
// nice ticks of 0 … top (s): ≤ 6, at 1, 2, 5, 10, 15, 30 s, 1, 2, 5, 10, 15, 30 min, 1, 2, 3, 6, 12 h, days
function tmTicks(top) {
  const steps = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800];
  const st = steps.find(x => top / x <= 6) || steps[steps.length - 1];
  return Array.from({length: Math.floor(top / st) + 1}, (_, i) => i * st);
}
const tmJit = id => ((id * 2654435761) % 1000) / 1000 - 0.5;  // (a dot's place across its lane: of its id, the same each time)
function tmSvg(o, rows, lims, mode) {
  const ink = PLOT_INK[mode], pal = PLOT_PAL[mode], small = !!o.w, W = o.w || 720, L = small ? 12 : 170, R = 16, top = lims.length > 1 ? 36 : 22, lane = small ? 48 : 34, H = top + rows.length * lane + 26;
  const most = Math.max(...lims.map(x => x.s), ...rows.map(r => r.st.longest)) || 60, ticks = tmTicks(most * 1.04), end = Math.max(most * 1.04, ticks[ticks.length - 1]);
  const X = s => L + (W - L - R) * s / end, n = x => Math.round(x * 10) / 10;
  const out = [`<svg class="tmplot" viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${esc(`${tmTitle(o)}: each attempt's time on each machine and environment (the table below has the same)`)}" style="background:${ink.bg}">`];
  for (const s of ticks) {
    out.push(`<line x1="${n(X(s))}" x2="${n(X(s))}" y1="${top}" y2="${H - 26}" stroke="${ink.grid}"/>`,
      `<text x="${n(X(s))}" y="${H - 10}" text-anchor="middle" font-size="11" fill="${ink.muted}">${s ? esc(tmDur(s)) : '0'}</text>`);
  }
  rows.forEach(({t, st}, i) => {
    const y = top + i * lane + (small ? 32 : lane / 2), fit = small ? Math.floor((W - L - R) / 7) : 24, cut = s => s.length > fit ? s.slice(0, fit - 1) + '…' : s, name = tT(t.target);
    out.push(`<text ${small ? `x="${L}" y="${y - 17}"` : `x="${L - 10}" y="${y + 4}" text-anchor="end"`} font-size="12" fill="${ink.ink}"${t.target === o.target ? ' font-weight="bold"' : ''}><title>${esc(name)}</title>${esc(cut(name))}</text>`);
    if (i) out.push(`<line x1="${L}" x2="${W - R}" y1="${top + i * lane}" y2="${top + i * lane}" stroke="${ink.grid}"/>`);  // (a phone's: its name above it, in its lane)
    if (!st.shown.length) {
      out.push(`<text x="${L + 6}" y="${y + 4}" font-size="11" fill="${ink.muted}">${t.samples.length ? 'none of the ticked' : 'never ran here'}</text>`);
      return;
    }
    if (st.n > 1) out.push(`<line x1="${n(X(st.min))}" x2="${n(X(st.max))}" y1="${y}" y2="${y}" stroke="${ink.axis}" stroke-width="1"/>`);  // (min to max)
    if (st.n > 2) {  // (the middle half, the median: of three at least)
      out.push(`<rect x="${n(X(st.q1))}" y="${y - 9}" width="${n(Math.max(1, X(st.q3) - X(st.q1)))}" height="18" rx="2" fill="none" stroke="${ink.muted}" stroke-width="1.5"/>`,
        `<line x1="${n(X(st.med))}" x2="${n(X(st.med))}" y1="${y - 9}" y2="${y + 9}" stroke="${ink.ink}" stroke-width="2"/>`);
    }
    for (const x of st.shown) {
      const cx = n(X(x.s)), cy = n(y + tmJit(x.id) * 16), tip = `#${x.id} ${x.slug} r${x.rep}${x.warm ? ' (a warm-up)' : ''}: ${tmDur(x.s)}${x.state === 'completed' ? '' : ', ran out of time'}`;
      out.push(x.state === 'completed'
        ? `<circle cx="${cx}" cy="${cy}" r="4" fill="${x.warm ? pal[1] : pal[0]}" stroke="${ink.bg}" stroke-width="1"><title>${esc(tip)}</title></circle>`
        : `<path d="M${cx - 4} ${cy - 4}L${cx + 4} ${cy + 4}M${cx + 4} ${cy - 4}L${cx - 4} ${cy + 4}" style="stroke:var(--err)" stroke-width="2"><title>${esc(tip)}</title></path>`);
    }
  });
  lims.forEach((x, k) => {  // (the warm-ups' their colour, its label a line above the other's)
    const c = x.warm && o.reps ? pal[1] : ink.ink, ty = top - 8 - (lims.length - 1 - k) * 14;
    out.push(`<line x1="${n(X(x.s))}" x2="${n(X(x.s))}" y1="${ty + 4}" y2="${H - 26}" stroke="${c}" stroke-width="1.5" stroke-dasharray="4 3"/>`,
      `<text x="${n(X(x.s))}" y="${ty}" text-anchor="${X(x.s) > W - 90 ? 'end' : X(x.s) < 50 ? 'start' : 'middle'}" font-size="11" fill="${c}">${x.label} ${esc(tmDur(x.s))}</text>`);
  });
  return out.join('') + '</svg>';
}
const TM_KINDS = {reps: 'its repeats', warm: 'its warm-ups (their own)', both: 'its repeats and warm-ups'};
function tmTable(o, rows) {
  const kind = o.warm && o.reps ? 'both' : o.warm ? 'warm' : 'reps', c = v => `<td class="num">${v == null ? '–' : esc(tmDur(v))}</td>`;
  const body = rows.map(({t, st}) => {
    const name = `<td${t.target === o.target ? ' class="on"' : ''}>${esc(tT(t.target))}</td><td class="num">${t.points}</td>`;
    if (!st.shown.length) return `<tr>${name}<td colspan="8" class="meta">${t.samples.length ? 'none of the ticked kinds' : 'never ran here: no times'}</td></tr>`;
    const warm = st.done.filter(x => x.warm).length, want = st.longest * TM_GROWTH;
    return `<tr>${name}<td class="num" title="${warm} warm-up${warm === 1 ? '' : 's'}, ${st.n - warm} repeat${st.n - warm === 1 ? '' : 's'}">${st.n}</td>${c(st.min)}${c(st.med)}${st.n ? c(st.mean) : c(null)}${c(st.p95)}${c(st.max)}
      <td class="num${st.out.length ? ' warnt' : ''}" title="${st.out.length ? `took at least: ${esc(st.out.map(x => tmDur(x.s)).join(', '))}` : ''}">${st.out.length || ''}</td>
      <td class="num"><span title="${TM_GROWTH} × the longest (${esc(tmDur(st.longest))}), whole minutes">${tmSlurm(want)}</span>${o.use ? ` <button type="button" class="small" data-tmuse="${tmSlurm(want)}" data-tmkind="${kind}" title="The time of ${TM_KINDS[kind]}: ${tmSlurm(want)}">use</button>` : ''}</td></tr>`;
  }).join('');
  return `<table class="tmtable" data-cards="nums"><thead><tr><th data-l="">machine and environment</th><th class="num" title="its data points there">points</th><th class="num" title="attempts that completed">n</th><th class="num">min</th><th class="num">median</th><th class="num">mean</th>
    <th class="num" title="95th percentile">95%</th><th class="num">max</th><th class="num" title="attempts that ran out of their time">ran out</th><th class="num" title="${TM_GROWTH} × the longest: what Run… counts on">${TM_GROWTH} × max</th></tr></thead><tbody>${body}</tbody></table>`;
}
