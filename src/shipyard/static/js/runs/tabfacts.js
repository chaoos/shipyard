// A study's run tabs, worked out (no DOM: the node harness tests it): which are open after a route, which fit in the strip's
// line, what a tab says
// The run tabs open after a route (cur: those open now, of its study). exact: as the URL says (Back, Forward, one typed in or
// loaded): none closed since is opened again (closed: their ids), Back never reopens one; else (a link, a command) those
// open stay, unless the route names them all (open). The run it shows: open too, last
export function tabsAfter(cur, r, {exact = false, closed = new Set()} = {}) {
  let ids = r.open ?? (exact ? [] : cur);
  if (exact) ids = ids.filter(id => !closed.has(id));
  if (r.run != null && !ids.includes(r.run) && !(exact && closed.has(r.run))) ids = [...ids, r.run];
  return [...new Set(ids)];
}
// Which run tabs fit in one line (ws: each one's width with its ✕; room: what the line has left for them; more: the width of
// 'N more ▾'), in their order; the one shown (active: its index) always, in place of the last that fit
export function fitTabs(ws, room, more, active = -1) {
  const sum = ws.reduce((a, w) => a + w, 0), all = ws.map((w, i) => i);
  if (sum <= room) return all;
  const shown = [];
  let used = 0;
  for (const i of all) { if (used + ws[i] > room - more) break; shown.push(i); used += ws[i]; }
  if (active >= 0 && !shown.includes(active)) {
    while (shown.length && used + ws[active] > room - more) used -= ws[shown.pop()];
    shown.push(active);
  }
  return shown;
}
// A run tab's label: its id, its environment by its short name, the values of its point that vary in the study (vals:
// [[name, text]]): '#435 a100 · nodes 1' (cut where it is long: its title has it whole)
export const runTabLabel = (id, short, vals = []) => [`#${id}${short ? ' ' + short : ''}`, ...vals.map(([n, v]) => `${n} ${v}`)].join(' · ');
// The names of the values that vary from point to point (axes: of the study, each with its values; those of one run left out)
export const varyingNames = (axes, one = []) => Object.keys(axes || {}).filter(n => !one.includes(n) && new Set((axes[n] || []).map(v => JSON.stringify(v))).size > 1);
