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
