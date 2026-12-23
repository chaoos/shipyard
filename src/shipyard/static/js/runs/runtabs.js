// A study's tab strip: the fixed tabs, then the data points' tabs open (points/ptab.js, each closed by its ✕); a tab left:
// where it was scrolled to, for when it is shown again
import {app} from '../app.js';
import {tabsHtml} from '../lib/keys.js';
import {closeBtn, esc} from '../lib/util.js';
import {pointTabItems} from '../points/ptab.js';

// The tab shown left: where it was scrolled to (a data point's tab: its own)
export function leaveTab() {
  app.ptRange = null;  // (a phone's Select range: ended)
  if (app.runTab === 'point' && app.ptTabs.has(app.ptPick)) { app.ptTabs.get(app.ptPick).scroll = window.scrollY; return; }
  app.tabScroll[app.runTab] = window.scrollY;
}
// What a route says of the tab shown (nav.js): a run's tab or Runs, links of before: Data points
export function routeTabs(r) {
  leaveTab();
  app.runTab = ['run', 'runs'].includes(r.tab) ? 'points' : r.tab;
}
// the strip: the fixed tabs (items: tabsHtml's), a divider, a tab per data point open (its ✕)
export function studyTabsHtml(items) {
  const cur = app.runTab === 'point' ? `pt:${app.ptPick}` : app.runTab, pts = pointTabItems();
  const extra = k => k === 'settings' && pts.length ? '<span class="tsep" role="presentation"></span>'
    : k.startsWith('pt:') ? closeBtn(`data-ptclose="${esc(k.slice(3))}"`, `Close ${k.slice(3)}`, 'brx', 'Close (Escape in it; a middle click)') : '';
  return tabsHtml([...items, ...pts], cur, 'rtab', {label: 'The study', extra});
}
