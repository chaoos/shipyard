// What a run is, read one way everywhere: whether it is outdated, its state's place among the counts; the studies' filter (pure: no imports)
// sbatch refused it (QOSMaxNodePerJobLimit, "More processors requested than permitted" …): no job, nothing ran; a failed run
// like any other, its word its own (studies/keys.py SUBMIT_FAILED)
const SUBMIT_FAILED = 'submission failed';
export const RUN_FAILED = ['failed', 'timeout', 'oom', 'node_fail', 'cancelled', 'preempted', 'lost', SUBMIT_FAILED];
export const refused = x => !!x && x.state === SUBMIT_FAILED;
// (what sbatch said first of why: 'QOSMaxNodePerJobLimit'; of "submit: jureca: sbatch: error: …", as runs/helpers.py refused_why)
export const refusedWhy = x => ((x.error || '').split('\n').find(l => l.includes('sbatch: error: ')) || x.error || '').replace(/^.*?sbatch: error: /, '').trim();
// a run that never ran (its build failed: no job, no directory on the machine; sbatch refused it): nothing to look at there
export const neverRan = x => refused(x) || (!!x && !x.run_dir && !x.job && RUN_FAILED.includes(x.state));
// a point a machine will not take, by a rule of the study ([[never]]: studies/never.py): Try and Run leave it out; the count of them
export const NEVER = 'never run';
// why the point (its slug) is never run on target (d: the study's plan); '' it is run there; of a run of several points some of
// whose are: {its points: why}
export const neverOf = (d, target, slug) => ((d && d.never) || {})[`${target} ${slug}`] || '';
export const neverSome = (d, target, slug) => ((d && d.never_some) || {})[`${target} ${slug}`] || null;
// a run of the plan Run would submit (not one there is, with a problem, of a point never run)
export const toRun = r => !r.run && !r.problem && !r.never;
// 'build N' in a text already escaped: a link to that build in Builds (its log)
export const buildLinks = html => html.replace(/\bbuild (\d+)\b/g, '<a href="#/build/$1" title="Build $1 in the Builds view: its log">build $1</a>');
// why a run is not as it would run now: of a run of the plan (r.run.outdated) or of /runs and /process (r.outdated)
export const outdatedOf = x => (x && x.run && x.run.outdated) || (x && x.outdated) || [];
// a run among those of its point: its place among those that count (1, 2 …), #ID of one that does not (rep null)
export const repText = r => r.rep != null ? `${r.rep}` : `#${r.run ? r.run.id : r.id}`;
export const repSay = r => r.rep != null ? `r${r.rep}` : repText(r);
// the point of the study a run is of now (its own name of it, slug, may be one of before)
export const pointOf = r => r.point ?? r.slug;
// The runs of a study's plan as its table has them, a row per point: [{slug, r (one of its runs), by: {machine: {runs: [those
// there, the newest first], todo: [those Run would submit], never: why it is never run there ([[never]]), else ''}}}]
export function pointRows(runs) {
  const rows = new Map();
  for (const r of runs) {
    const slug = pointOf(r);
    if (!rows.has(slug)) rows.set(slug, {slug, r, by: {}});
    const by = rows.get(slug).by, c = by[r.target] || (by[r.target] = {runs: [], todo: [], never: ''});
    if (r.never) c.never = r.never;
    if (r.run) c.runs.unshift(r); else if (r.never) c.nv = r; else c.todo.push(r);  // (never run: nothing to run; its own entry, without a run: nv)
  }
  return [...rows.values()];
}
// The builds each point's runs run, of a study whose run groups share runs: {point: ['CODE:VARIANT', …]}; null where they are
// the same for all (points of other builds look the same otherwise: code and variant are no columns there)
export function buildsByPoint(d) {
  if (!(d.run_groups || []).length) return null;
  const by = new Map(d.runs.map(r => [pointOf(r), (r.variant || '').includes('|') ? r.variant.split('|').filter(Boolean) : [`${r.code || d.code}:${r.variant}`]]));
  return new Set([...by.values()].map(String)).size > 1 ? by : null;
}
// The study's builds that the runs ok(r) says are of (of a run group's run: each of the group's)
export function buildsOf(d, ok) {
  const key = (c, t, i) => [c || '', t, i].join('\n');
  const keys = new Set(d.runs.filter(r => r.instance && ok(r)).flatMap(r => r.instance.includes('|')
    ? r.instance.split('|').filter(Boolean).map(b => key(b.slice(0, b.indexOf(':')), r.target, b.slice(b.indexOf(':') + 1))) : [key(r.code, r.target, r.instance)]));
  return d.builds.filter(b => keys.has(key(b.code, b.target, b.variant)));
}
// How many of a point's runs on a machine count, the warm-up ones aside, of those the study wants (of a run of several
// points: the fewest of its points'; each: of each)
export function countsOf(r, d) {
  const have = r.have || {'': 0}, each = Object.entries(have).filter(([k]) => k);
  return {n: Math.min(...Object.values(have)), of: Math.max(1, (d.repeats || 1) - (d.warmup || 0)), warm: Math.min(d.warmup || 0, ...Object.values(r.warmed || {'': 0})), each};
}
// how many runs the study is, of the points and machines ok(r) says: each its repeats (not the runs there are; not of the points
// never run)
export const studyRuns = (d, ok = () => true) => new Set(d.runs.filter(r => ok(r) && !r.never).map(r => r.target + ' ' + pointOf(r))).size * (d.repeats || 1);
// A study's node-hours by machine: {toRun (the estimate of the runs Run would submit), used (by the runs there are, those no
// longer in the study too)}
export function nodeHours(d) {
  const used = {};
  for (const r of [...d.runs, ...(d.gone || [])]) {
    const h = (r.run || {}).node_hours, m = r.target.split('%')[0];
    if (h > 0) used[m] = (used[m] || 0) + h;
  }
  return {toRun: d.node_hours || {}, used};
}
// The run a point's cell shows of its runs on a machine (runs: the newest first, each counting by the server: those under
// way too): the newest that counts and is no warm-up, else the newest that counts, else the newest
export const shownOf = runs => runs.find(r => r.run.counts && !r.warm) || runs.find(r => r.run.counts) || runs[0];
// why a run counts for nothing whatever its own tick (its Try or Run), or by hand
const NO_COUNT = 'no repeat of its point, not in the results: ';
export const noCountWhy = r => NO_COUNT + (r.run.aside || 'set so by hand (Don\'t count, or its tick in Post-process)');
// why a run of a point is not the one its cell shows (shown: shownOf): outdated, not to count, failed (its state: submission
// failed too), a warm-up run, it counts too (r2), else older (newer)
export function whyNotShown(r, shown) {
  if (r === shown) return '';
  const x = r.run;
  return isOutdated(r) ? 'outdated' : x.counts === false && (x.off || asideOf(r)) ? 'does not count' : RUN_FAILED.includes(x.state) ? runStateLabel(x.state)
    : r.warm ? 'a warm-up run' : x.counts ? `counts too (${repSay(r)})` : x.id < shown.run.id ? 'older' : 'newer';
}
// the Try or Run a run is of (d.batches: those there, each as the server's batch_list has it): 'Try #12'
export const batchOf = (d, x) => (d.batches || []).find(b => b.id === x.batch);
export const batchText = b => b ? `${b.kind === 'try' ? 'Try' : 'Run'} #${b.id}` : '';
// the study with one batch's runs only (what the table shows with it chosen: nothing to run)
export const ofBatch = (d, b) => !b ? d : {...d, runs: d.runs.filter(r => r.run && r.run.batch === b.id), gone: (d.gone || []).filter(r => r.run.batch === b.id)};
// a run that does not count though it is as it would run now (unticked, or of a Try or Run that is not to count)
export const notCounted = r => !!r.run && r.run.counts === false && !r.gone && !outdatedOf(r).length && ['completed', 'waiting', 'submitting', 'pending', 'running'].includes(r.run.state);
export const isOutdated = x => outdatedOf(x).length > 0;
// (a run of one point of before a value was put in one run, what it had of it not known: outdated until it is given)
export const isShort = r => !!r.run && !!r.run.short;
// the change since it ran accepted for it (Accept as current): {at, why}, or null; of a run of the plan or of /process
export const acceptedOf = x => (x && x.run && x.run.accepted) || (x && x.accepted) || null;
export const runsN = n => `${n} run${n === 1 ? '' : 's'}`;
// why a run does not count whatever its own tick: its Try or Run is not to count (a trial of before); null
export const asideOf = x => (x && x.run && x.run.aside) || (x && x.aside) || null;
// a run that is not to count, by itself or as its Try or Run (Count: it counts by itself, its Try or Run stays not to count)
export const countOff = r => !!r.run.off || !!asideOf(r);
// (what keeps it out of the current results: not as it would run now, or that)
export const outWhy = x => [...outdatedOf(x), ...(asideOf(x) ? [asideOf(x)] : [])];
// The runs not as they would run now (outdated: the study, its build or its job script changed since; a point the
// study no longer has): kept, but not of the current ones Results, Post-process and Plot take unless others are chosen (runs/data.js)
export const oldWhy = r => !r || !r.run ? [] : r.gone ? [r.gone] : [...outWhy(r), ...(r.run.points && (r.run.subs_gone || []).includes(r.slug) ? ['no longer one of the study\'s points'] : [])];
// a run that ended and is not to count, by itself or as its Try or Run
export const setAside = r => !!r.run && (!!r.run.off || !!asideOf(r)) && !['waiting', 'submitting', 'pending', 'running'].includes(r.run.state);
// what the empty tabs say of the data points (a point on a machine) Current leaves out (left: {outdated, off, gone} of the
// server's answer; '': none, or a server of before)
export function leftOutText(left) {
  const {outdated = 0, off = 0, gone = 0} = left || {}, n = outdated + off + gone;
  const parts = [outdated && `${outdated} outdated data point${outdated > 1 ? 's' : ''}`, off && `${off} whose runs do not count`, gone && `${gone} no longer in the study`].filter(Boolean);
  return n ? `${parts.join(', ')} (Data above: “Latest per point” or “All” shows ${n > 1 ? 'them' : 'it'})` : '';
}
// what the study copies back and a completed run has not here: each with why (of how many of its points, when not all)
export const missingText = x => (x.missing || []).map(m => `${m.what}: ${m.why}${m.points ? ` (${m.points[0]} of its ${m.points[1]} points)` : ''}`);
// how many files a completed run misses: one of each point (of a run of several points) that has not one it copies back
export const missingN = x => (x.missing || []).reduce((a, m) => a + (m.n || 1), 0);
// those lines, each with where it is missing when of several points (the first ten, and how many more)
export const missingNamed = x => (x.missing || []).map((m, i) => [missingText(x)[i], ...(m.names || []).map(p => `  ${p}`),
  ...(m.n > (m.names || []).length ? [`  and ${m.n - m.names.length} more`] : [])].join('\n'));
// how many of a run's job steps failed (x.steps: runs/steps.py): '15 of 93 steps failed', '6 of 12 steps failed + batch'
// (Slurm's batch step, the job script itself, failed too: not counted); '' none (one step of a run that failed: it says so already)
export function stepsText(x) {
  const s = x && x.steps;
  if (!s || !s.failed || (s.n === 1 && s.failed === 1 && RUN_FAILED.includes(x.state))) return '';
  return `${s.failed} of ${s.n} step${s.n !== 1 ? 's' : ''} failed${s.batch ? ' + batch' : ''}`;
}
// which: '6 of 12 steps failed + batch: 3, 4, 5, 9, 10, 11' (Slurm's ids of them; without Slurm's steps their places)
export const stepsWhich = x => (t => t && x.steps.ids && x.steps.ids.length ? `${t}: ${x.steps.ids.join(', ')}${x.steps.ids.length < x.steps.failed ? ' …' : ''}` : t)(stepsText(x));
// some of a run that ended failed of its job steps, not all (the batch not counted): its badge says 'partially completed', half
// red, half green (433: completed, 2 of 28; 435: failed, 6 of 12); what it counts as stays its state (as Slurm says); not of one
// cancelled (grey)
export const mixedSteps = x => !!x && !!x.steps && x.steps.failed > 0 && x.steps.failed < x.steps.n && x.state !== 'cancelled'
  && (x.state === 'completed' || RUN_FAILED.includes(x.state));
export const MIXED = 'partially completed';
// its state as Slurm says it, with its exit: 'failed (exit 134)', 'completed (exit 0)', 'timeout'
export const trueState = x => `${runStateLabel(x.state)}${x.exit_code != null && x.exit_code !== '' ? ` (exit ${String(x.exit_code).split(':')[0]})` : ''}`;
// (the title of its badge then: its true state, its steps)
export const mixedTip = x => `its state: ${trueState(x)}; ${stepsWhich(x)}; ${x.steps.n - x.steps.failed} did not`;
// the one line of a run's red block (its errors: GET /api/run/ID/errors), what it shows closed: 'failed: aborted (exit 134) ·
// 6 of 12 steps failed · 42 error messages'; a completed run with failed steps: 'completed (exit 0) · 2 of 28 steps failed · …'
export const errorsLine = (x, d) => [RUN_FAILED.includes(x.state) && d.how ? `${runStateLabel(x.state)}: ${d.how}` : mixedSteps(x) ? trueState(x) : runStateLabel(RUN_FAILED.includes(x.state) ? x.state : 'completed'), stepsText(x),
  d.not_launched ? `${d.not_launched} of its launches did not run` : '', `${d.errors.length}${d.more ? '+' : ''} error message${d.errors.length === 1 && !d.more ? '' : 's'}`].filter(Boolean).join(' · ');
// whether the matrix says beside a run's state why it is so (how far, how long, the values it could not take): not of one that
// failed, its state says it (with the badge of its failed steps); its error is in its view's red block, a click away
export const saysWhy = x => !!x && !RUN_FAILED.includes(x.state);
// where a run running is (x.steps: runs/steps.py): 'step 12 of 93', 'step 12 of about 20', 'step 13' (more than its job
// script has); '' not known, or one step in all
export function stepText(x) {
  const s = x && x.steps;
  if (!s || x.state !== 'running' || !s.n || !(s.of > 1 || (s.about && s.of > 0))) return '';
  return s.n > s.of ? `step ${s.n}` : `step ${s.n} of ${s.about ? 'about ' : ''}${s.of}`;
}
// (its title: the step's program or file, as Slurm says it is at; why 'about')
export function stepTip(x) {
  const s = x.steps;
  return [`step ${s.n}${s.what ? `: ${s.what}` : ''} (as Slurm says)`,
    s.about ? 'srun lines in a loop or if: how many run is not known before' : s.n > s.of ? `its job script has ${s.of} srun lines` : ''].filter(Boolean).join('\n');
}
// (Fetch is at its missing files)
export const fetching = x => !!(x && x.fetching);
// the order of a study's counts (the list and its header): under way, ended, then those not run yet, those it no longer has
const COUNT_ORDER = ['running', 'pending', 'submitting', 'waiting', 'completed', 'files missing', 'outdated', ...RUN_FAILED, 'problem', 'new', NEVER, 'gone'];
const countRank = k => COUNT_ORDER.includes(k) ? COUNT_ORDER.indexOf(k) : COUNT_ORDER.length;  // (a state it does not know: last)
export const countEntries = counts => Object.entries(counts || {}).sort((a, b) => countRank(a[0]) - countRank(b[0]));
// a run state as the page says it: 'new' (no run yet) is 'to run' (Builds' new: built, not looked at yet); stored as is
const RUN_LABEL = {new: 'to run'};
export const runStateLabel = s => RUN_LABEL[s] || s;
// A study the list's filter keeps: each word typed in its name, title, codes or machines (ids, and titles: cT, tT)
export function studyMatch(st, q, {cT = c => c, tT = t => t} = {}) {
  const words = (q || '').toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const codes = (st.codes || [st.code]).filter(Boolean), targets = st.targets || [];
  const hay = [st.name, st.title, ...codes, ...codes.map(cT), ...targets, ...targets.map(tT)].filter(Boolean).join(' ').toLowerCase();
  return words.every(w => hay.includes(w));
}
