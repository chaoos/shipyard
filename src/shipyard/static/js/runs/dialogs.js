// The dialogs of a study's runs: Try, Run, the builds' commits
import {buildT} from '../lib/names.js';
import {esc} from '../lib/util.js';
import {openDialog} from '../lib/widgets.js';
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
