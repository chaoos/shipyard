// The parts of a study, asked for beside each other and drawn each when it is in; what is shown of it until then: its head
// (/api/study/ID/head), the plan last seen; what of that is as of before, being worked out anew (no DOM: the node harness tests it)
import {app} from '../app.js';
import {esc} from '../lib/util.js';
const asked = {}, drawn = {};  // ({part: how many times it was asked for; which of them the answer had is of})
// A part (key) is in (answer: its promise): draw(it, its error) — not when another study was chosen meanwhile (any: then too)
// or one asked for later is there already (a slow one before it is drawn until then). false: not drawn
export async function part(key, answer, draw, {any = false} = {}) {
  const n = asked[key] = (asked[key] || 0) + 1, of = app.runSel;
  let r = null, error = null;
  try { r = await answer; } catch (e) { error = e; }
  if (!any && app.runSel !== of || n < (drawn[key] || 0)) return false;
  drawn[key] = n;
  await draw(r, error);
  return true;
}
// The last plan of the KEPT studies seen last (app.runKept: {data, at: as of when}): shown at once on coming back
const KEPT = 4;
export function keepPlan(name, data, at) {
  app.runKept.delete(name);
  if (data.error) return;
  app.runKept.set(name, {data, at});
  for (const k of [...app.runKept.keys()].slice(0, -KEPT)) app.runKept.delete(k);
}
// (the studies there are: another's id may be given again once it is deleted)
export function keepPlansOf(names) { for (const k of [...app.runKept.keys()]) if (!names.includes(k)) app.runKept.delete(k); }
// What is known of the study shown before its plan is in (or when it could not be): its head, else its entry of the list;
// counts: null while they are not known
export function headNow(list) {
  const st = (Array.isArray(list) && list.find(x => x.name === app.runSel)) || {name: app.runSel, title: app.runSel};
  const h = app.runHead && app.runHead.name === app.runSel ? app.runHead : {};
  return {...st, ...h, title: h.title || st.title || st.name, counts: h.counts ?? st.counts ?? null, done: h.done ?? st.done ?? null};
}
// as of when what is shown of the study is, of each of its parts being worked out anew (app.runWorking; the list apart)
export const workingOf = () => Object.entries(app.runWorking).filter(([k]) => k !== 'list').map(([, at]) => at);
export const planOld = () => app.runWorking.plan !== undefined;
export const workingTip = () => !workingOf().length ? '' : (at => at ? `What is shown is as of ${new Date(at * 1000).toLocaleTimeString()}; what changed since is being worked out` : 'Being worked out the first time')(Math.min(...workingOf()));
export const workingHtml = () => `<span class="meta working" data-working${workingOf().length ? '' : ' hidden'} title="${esc(workingTip())}">being worked out…</span>`;
