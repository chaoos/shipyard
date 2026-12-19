// What a study's Overview says, worked out (no DOM: the node harness tests it): which of Needs attention's items are the
// study's, its Tries and Runs under way and how far, its builds and its Verify in a few numbers, its machines by their short
// names
const stillGoing = s => ['waiting', 'submitting', 'pending', 'running'].includes(s);
export const machineOf = t => { const i = (t || '').indexOf('%'); return i < 0 ? t || '' : t.slice(0, i); };
// The shortest leading '/'-segments of each target's environment that tell it apart from the others of its machine:
// {target: 'gpu/mi300'} (beverin%gpu/mi300/prgenv-gnu/…, beverin%gpu/mi200/…); a machine without an environment: ''
export function targetShort(targets) {
  const by = new Map(), out = {};
  for (const t of targets) { const m = machineOf(t); if (!by.has(m)) by.set(m, []); by.get(m).push(t); }
  for (const ts of by.values()) {
    const segs = ts.map(t => t.includes('%') ? t.slice(t.indexOf('%') + 1).split('/') : []), most = Math.max(1, ...segs.map(s => s.length));
    let k = 1;
    while (k < most && new Set(segs.map(s => s.slice(0, k).join('/'))).size < new Set(ts).size) k++;
    ts.forEach((t, i) => { out[t] = segs[i].slice(0, k).join('/'); });
  }
  return out;
}
// Needs attention's items (GET /api/attention) of the study name: its own (a Try or Run that failed or is done, runs pending
// long, outdated, files to fetch, Verify); a build that failed of its codes on its machines; of the builds done and not looked
// at, those (one item, its text of them); a machine not connected with its runs under way there (going: the machines they are
// on, each with how many, said when the item's runs are not all its own; null: not known, any of its). codes, targets: the
// study's
export function attnOfStudy(items, name, {codes, targets, going: on = null}) {
  const ms = new Set(targets.map(machineOf)), cs = new Set(codes);
  const has = (x, k, set) => ((x.of || {})[k] || []).some(n => set.has(n));
  return items.flatMap(x => {
    if (x.kind === 'build') return has(x, 'code', cs) && has(x, 'machine', ms) ? [x] : [];
    if (x.kind === 'builds') {
      const bs = (x.builds || []).filter(b => cs.has(b.code) && ms.has(machineOf(b.machine)));
      return bs.length ? [{...x, builds: bs, text: `${bs.length} build${bs.length > 1 ? 's' : ''} finished`}] : [];
    }
    if (x.kind === 'machine') {
      if (!ms.has(x.machine) || on && !on.has(x.machine)) return [];
      const k = on && on.get(x.machine), all = +((/(\d+) runs? /.exec(x.text) || [])[1] || 0);
      return [k && all > k ? {...x, text: `${x.text} (${k} of them its own)`} : x];
    }
    if (x.kind === 'test') return [];  // (the machine's, in its own place)
    return ((x.of || {}).study || []).includes(name) ? [x] : [];
  });
}
// the machines the study's runs are under way on: how many there (each run once; a run of several points is in the plan once per point)
export function goingOn(d) {
  const ids = new Map();
  for (const r of [...d.runs, ...(d.gone || [])]) if (r.run && stillGoing(r.run.state)) ids.set(r.run.id, machineOf(r.target));
  const out = new Map();
  for (const m of ids.values()) out.set(m, (out.get(m) || 0) + 1);
  return out;
}
// Each Try and Run of the study with a run under way, the newest first, and the runs under way in none (of before: id null):
// [{id, kind, n (its runs), ended, running, pending, waiting, est (Slurm's earliest start of those pending), targets}]
export function underWayOf(d) {
  const out = [];
  for (const [id, all] of runsByBatch(d)) {
    const xs = id == null ? all.filter(x => stillGoing(x.state)) : all, n = (...ss) => xs.filter(x => ss.includes(x.state)).length;
    if (!xs.some(x => stillGoing(x.state))) continue;
    const b = id == null ? null : (d.batches || []).find(y => y.id === id);
    const est = xs.filter(x => x.state === 'pending' && x.est_start && !['N/A', 'Unknown'].includes(x.est_start)).map(x => String(x.est_start)).sort()[0] || null;
    out.push({id, kind: b ? b.kind : null, n: xs.length, ended: xs.filter(x => !stillGoing(x.state)).length, running: n('running'), pending: n('pending'),
      waiting: n('waiting', 'submitting'), est, targets: [...new Set(xs.map(x => x.target))]});
  }
  return out.sort((a, b) => (b.id ?? -1) - (a.id ?? -1));
}
// the study's runs (each once: a run of several points is in the plan once per point) by their Try or Run (none: null)
function runsByBatch(d) {
  const runs = new Map(), by = new Map();
  for (const r of [...d.runs, ...(d.gone || [])]) if (r.run && !runs.has(r.run.id)) runs.set(r.run.id, {...r.run, target: r.target});
  for (const x of runs.values()) { const k = x.batch ?? null; if (!by.has(k)) by.set(k, []); by.get(k).push(x); }
  return by;
}
// a Try or Run of the study as it is now: {n (its runs), targets, counts: {state: how many}}
export function batchNow(d, id) {
  const xs = runsByBatch(d).get(id) || [], counts = {};
  for (const x of xs) counts[x.state] = (counts[x.state] || 0) + 1;
  return {n: xs.length, targets: [...new Set(xs.map(x => x.target))], counts};
}
// the study's builds in numbers: {n, building, failed, error, stale (not up to date, to build), ok (up to date)}
export function buildsSaid(builds) {
  const out = {n: builds.length, building: 0, failed: 0, error: 0, stale: 0, ok: 0};
  for (const b of builds) {
    const k = (b.active || []).length || ['running', 'starting', 'queued'].includes(b.state) ? 'building' : b.state === 'error' || b.error ? 'error'
      : ['failed', 'lost'].includes(b.state) ? 'failed' : b.state === 'up to date' ? 'ok' : 'stale';
    out[k]++;
  }
  return out;
}
// Verify's units in numbers: {n, verified, failed, outdated, not (never verified), offline}
export function verifySaid(units) {
  const out = {n: units.length, verified: 0, failed: 0, outdated: 0, not: 0, offline: 0};
  for (const u of units) {
    if (u.offline) out.offline++;
    out[{verified: 'verified', failed: 'failed', outdated: 'outdated'}[u.state] || 'not']++;
  }
  return out;
}
// Since you last looked, of the study's log (GET /api/activity of it, newest first) seen up to upto (where you left off: the
// log's, or the study's own mark, the later): above, what came since (fresh: how many of them are new: not your own, those are
// never news), then before: a few seen already, under the line where you left off
export function sinceOf(events, upto, seenShown = 3) {
  const i = events.findIndex(e => e.id <= upto), above = i < 0 ? events : events.slice(0, i);
  return {above, fresh: above.filter(e => e.who !== 'you').length, before: i < 0 ? [] : events.slice(i, i + seenShown)};
}
