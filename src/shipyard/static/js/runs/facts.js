// What a run is, read one way everywhere: whether it is outdated, its state's place among the counts; the studies' filter (pure: no imports)
export const RUN_FAILED = ['failed', 'timeout', 'oom', 'node_fail', 'cancelled', 'preempted', 'lost'];
// a run that never ran (its build failed: no job, no directory on the machine): nothing to look at there
export const neverRan = x => !!x && !x.run_dir && !x.job && RUN_FAILED.includes(x.state);
// 'build N' in a text already escaped: a link to that build in Builds (its log)
export const buildLinks = html => html.replace(/\bbuild (\d+)\b/g, '<a href="#/build/$1" title="Build $1 in the Builds view: its log">build $1</a>');
// why a run is not as it would run now: of a run of the plan (r.run.outdated) or of /runs and /process (r.outdated)
export const outdatedOf = x => (x && x.run && x.run.outdated) || (x && x.outdated) || [];
// a run among those of its point: its place among those that count (1, 2 …), #ID of one that does not (rep null)
export const repText = r => r.rep != null ? `${r.rep}` : `#${r.run ? r.run.id : r.id}`;
export const repSay = r => r.rep != null ? `rep ${r.rep}` : repText(r);
export const isOutdated = x => outdatedOf(x).length > 0;
// why a run does not count whatever its own tick: its Try or Run is not to count (a trial of before); null
export const asideOf = x => (x && x.run && x.run.aside) || (x && x.aside) || null;
// (what keeps it out of the results unless ticked: not as it would run now, or that)
export const outWhy = x => [...outdatedOf(x), ...(asideOf(x) ? [asideOf(x)] : [])];
// The runs not as they would run now (outdated: the study, its build or its job script changed since; a point the
// study no longer has): kept, but Results, Post-process and Plot leave them out unless ticked (runOld, not saved)
export const oldWhy = r => !r || !r.run ? [] : r.gone ? [r.gone] : [...outWhy(r), ...(r.run.points && (r.run.subs_gone || []).includes(r.slug) ? ['no longer one of the study\'s points'] : [])];
// how many runs are not as they would run now (why: outWhy, or oldWhy), each once: of the rows of /process (a row
// per point: id) or of the plan (pointsOf's too: run.id)
export const oldRunCount = (rows, why = outWhy) => new Set(rows.filter(r => why(r).length).map(r => r.id ?? (r.run && r.run.id))).size;
// the order of a study's counts (the list and its header): under way, ended, then those not run yet, those it no longer has
const COUNT_ORDER = ['running', 'pending', 'submitting', 'waiting', 'completed', 'outdated', ...RUN_FAILED, 'problem', 'new', 'gone'];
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
