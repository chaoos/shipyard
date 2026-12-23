// The plan of Run… as its dialog shows it (runs/pack.py collect_plan): what it runs, the jobs it submits (single jobs, arrays
// and their tasks, the steps in each, the longest --time), what they cost in node-hours (at most: each job's --time × its
// nodes; about: each step as it took before, else its step's limit), then per machine and options each job; what it leaves
// out and why, the builds first, what does not fit, its problems; the plan as text (shipyard study plan) folded. Above it the
// time limit of each job of this Run (empty: the study's longest job of each machine; changed: the plan again)
import {tT} from '../lib/names.js';
import {esc, fmtH, itemsHtml} from '../lib/util.js';
const pl = (n, w, ws = w + 's') => `${n.toLocaleString('en-US')} ${n === 1 ? w : ws}`;
// a --time as Slurm has it (seconds, up to the minute): H:MM, D-HH:MM past a day
const limitText = s => { const m = Math.max(1, Math.ceil((s || 0) / 60)), d = Math.floor(m / 1440), h = Math.floor(m % 1440 / 60), mm = String(m % 60).padStart(2, '0'); return d ? `${d}-${String(h).padStart(2, '0')}:${mm}` : `${h}:${mm}`; };
// a time as the server takes it back (H:MM:00, D-HH:MM:00)
const slurmTime = s => `${limitText(s)}:00`;
const range = (lo, hi) => lo === hi ? `${lo}` : `${lo}–${hi}`;
const firstWhat = steps => steps.some(x => x.warm) ? steps.some(x => !x.warm) ? 'warm-ups, each with its r1' : 'warm-ups' : 'the first repeats';
export function planHtml(p) {
  const n = p.repeats + p.warmups, lo = p.per_job[0], hi = p.per_job[1], tasks = p.jobs - p.single;
  const fact = (k, v, tip = '') => `<tr${tip ? ` title="${esc(tip)}"` : ''}><th>${k}</th><td>${v}</td></tr>`;
  const facts = !n ? '<p><b>Nothing to run.</b></p>' : `<table class="pfacts">
    ${fact('runs', `<b>${pl(n, 'repeat')}</b> of ${pl(p.points, 'data point')} on ${pl(p.machines.length, 'machine')} <span class="meta">(${pl(p.warmups, 'warm-up')}, ${pl(p.repeats, 'repeat')})</span>`)}
    ${fact('Slurm jobs', `<b>${pl(p.jobs, 'job')}</b> <span class="meta">(${pl(p.single, 'single job')}${p.arrays ? `, ${pl(p.arrays, 'array')} of ${pl(tasks, 'task')} in all` : ''})</span>`, 'each job and each task of an array is a job of its own to Slurm, queued and billed as one')}
    ${fact('steps per job', `<b>${range(lo, hi)}</b> <span class="meta">(${pl(p.steps, 'step')} in all: a step is one repeat of a data point)</span>`)}
    ${fact('longest job', `<b>${limitText(p.longest)}</b> <span class="meta">(its --time)</span>`)}
    ${fact('node-hours', `at most <b>${fmtH(p.node_hours_max)}</b> <span class="meta">(each job's --time × its nodes)</span> · about <b>${fmtH(p.node_hours)}</b> <span class="meta">(${p.measured === p.steps ? 'every step as it took before' : p.measured ? `${pl(p.measured, 'step')} of ${p.steps} as it took before, the others at their step's time limit` : 'none ran before: each step at its time limit'})</span>`,
      'Slurm bills a job its time × its nodes: at most its --time; about: the time each step took the last time its data point ran there (a step not run before: its limit)')}
    ${p.builds.length ? fact('builds first', p.builds.map(b => `<code>${esc(b.code)}@${esc(tT(b.target))}:${esc(b.variant)}</code> <span class="meta">(${esc(b.state)})</span>`).join(', ')) : ''}</table>`;
  const row = (what, k, steps, j, after) => `<tr><td>${what}</td><td class="num">${k}</td><td class="num">${steps}</td><td class="num">${j.limit ? limitText(j.limit) : '<span class="meta" title="no --time: a step of no limit of its own, not measured yet, and no longest job: the machine\'s">the machine\'s</span>'}</td><td class="num">${j.limit ? fmtH(j.hours_max) : '?'}</td><td class="num">${fmtH(j.hours)}</td><td class="meta">${after}</td></tr>`;
  const shapes = p.shapes.map(sh => {
    const head = `<tr class="pshape"><th colspan="7">${esc(tT(sh.target))} <span class="meta">· ${pl(sh.nodes, 'node')} · ${pl(sh.points, 'data point')}${sh.sbatch.length ? ` · <span class="mono">${esc(sh.sbatch.join(' '))}</span>` : ''}${sh.after > 0 ? ` · after job j${sh.after} (its warm-ups under way)` : sh.after ? ` · after attempt #${-sh.after} (a warm-up under way)` : ''}</span></th></tr>`;
    return head + sh.chunks.map(ch => (ch.first ? row(`job: ${firstWhat(ch.first.steps)}`, 1, ch.first.steps.length, ch.first, '') : '')
      + (ch.array ? (ls => row('array: a repeat of each data point per task', ch.array.tasks.length, range(Math.min(...ls), Math.max(...ls)), ch.array, ch.warm ? 'after the job above: each step once its warm-up exited 0' : ''))(ch.array.tasks.map(t => t.length)) : '')).join('');
  }).join('');
  const jobs = p.shapes.length ? `<table class="pjobs" data-cards="nums"><thead><tr><th data-l="">job</th><th class="num" title="jobs (an array: its tasks)">jobs</th><th class="num" title="steps in each job (an array: in each task)">steps each</th><th class="num" title="the --time of each">--time each</th><th class="num" title="node-hours at most: the --time × the nodes, all of them">≤ node-h</th><th class="num" title="node-hours about: each step as it took before, else its limit">~ node-h</th><th></th></tr></thead><tbody>${shapes}</tbody></table>` : '';
  const left = Object.entries(p.left).sort((a, b) => b[1] - a[1]);
  const notes = [left.length ? `<p class="meta">Left out: ${left.map(([why, k]) => `${k.toLocaleString('en-US')} ${esc(why)}`).join(' · ')}</p>` : '',
    p.long.length ? `<div class="banner warn">Left out, each longer alone than a job may take (raise the time limit to run them): ${itemsHtml(p.long, x => esc(x))}</div>` : '',
    p.problems.length ? `<div class="banner err">${itemsHtml(p.problems, x => esc(x))}</div>` : ''].join('');
  return `${facts}${jobs}${notes}<details class="ptext"><summary class="meta">as text (shipyard study plan)</summary><pre class="ptplan">${esc(p.text.join('\n'))}</pre></details>`;
}
// the study's longest job of the machines of a plan, said once (as runs/pack.py limits_said)
export function studyLimits(p) {
  const e = Object.entries(p.time_limit.study), vals = new Set(e.map(([, v]) => v || ''));
  return vals.size <= 1 ? [...vals][0] || 'no limit' : e.map(([t, v]) => `${tT(t)} ${v || 'no limit'}`).join(', ');
}
// what the time limit's field says beside it: data points left out (a link raising it to what they need), the fewest jobs
// from (a link), the study's again (a link)
export function timeLimitHint(p) {
  const L = p.time_limit, set = (v, text, c = '') => `<a href="#" data-pcjtset="${esc(v)}"${c ? ` class="${c}"` : ''}>${text}</a>`, out = p.long.length ? p.long.length : 0;
  return [out ? `<span class="warn">${out} data point${out === 1 ? '' : 's'} left out, longer alone:</span> ${set(slurmTime(L.need), `raise to ${limitText(L.need)}`)}` : '',
    L.fewest ? set(slurmTime(L.fewest), `fewest jobs from ${limitText(L.fewest)}`) : '',
    L.given ? set('', `the study's (${esc(studyLimits(p))})`) : `<span>empty: the study's (${esc(studyLimits(p))})</span>`].filter(Boolean).join(' · ');
}
