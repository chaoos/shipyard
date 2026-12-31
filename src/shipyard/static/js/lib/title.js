// The browser tab's title: what runs and what failed (also seen from another tab), what is open, its view. Pure: no imports
const VIEWS = {activity: 'Activity', builds: 'Builds', run: 'Runs', config: 'Configuration'};
// What the tabs Builds and Runs say and the title counts: activity (the server's: the builds and each study's runs under way,
// its runs finished since it was looked at), ended ({cell: [its newest finished job, how it ended]}), unseen(cell, job):
// finished since the cell was looked at
const BAD = ['failed', 'cancelled', 'lost', 'skipped'];
export function tabCounts(activity, ended, unseen) {
  const {builds: b, studies} = activity || {builds: {}, studies: {}}, ss = Object.values(studies);
  const act = k => ss.reduce((n, s) => n + (s.active[k] || 0), 0), all = ss.flatMap(s => Object.entries(s.new || {}));
  const fresh = Object.entries(ended).filter(([k, [id]]) => unseen(k, id)), sum = xs => xs.reduce((n, [, x]) => n + x, 0);
  const failed = fresh.filter(([, [, how]]) => BAD.includes(how)).length;
  return {builds: {running: (b.running || 0) + (b.starting || 0), queued: b.queued || 0, done: fresh.length - failed, failed},
          runs: {running: act('running'), queued: act('waiting') + act('submitting') + act('pending'),
                 done: sum(all.filter(([k]) => k === 'completed')), failed: sum(all.filter(([k]) => k !== 'completed'))}};
}
// (tab: a study's tab shown, or its run, before it: what is then the study, the view not said)
export const pageTitle = ({view, what = '', tab = '', running = 0, failed = 0}) =>
  `${running ? `▶${running} ` : ''}${failed ? `✕${failed} ` : ''}${tab && what ? `${tab} · ${what}` : `${what ? what + ' · ' : ''}${VIEWS[view]}`} — Shipyard`;
