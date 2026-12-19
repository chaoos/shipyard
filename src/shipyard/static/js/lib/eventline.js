// A line of the event log (the server's events.py: GET /api/activity): where it links to, its mark, who it is about.
// Pure: no DOM
import {cT, mT} from './names.js';
const HIST = {study: 'studies', machine: 'machines', code: 'codes'};
// the study an event is of: its subject, or the first it names
const studyOf = e => e.kind === 'study' && e.subject ? e.subject : ((e.of || {}).study || [])[0] || null;
const runsHash = (s, more = '') => `#/runs/${encodeURIComponent(s)}${more}`;
// [href, label]: its batch (the study with that one's runs), its one build (its log), its one run, its version (the History
// of what it is a version of), else what it is about; a batch, build or run deleted since (gone): its study. None: ['', '']
export function eventLink(e) {
  const r = e.refs || {}, g = e.gone || {}, s = studyOf(e), builds = r.builds || [], runs = r.runs || [];
  if (r.batch != null && s) return g.batch ? [runsHash(s), ''] : [runsHash(s, `/runs?batch=${r.batch}`), `#${r.batch}`];
  if (builds.length === 1 && !(g.builds || []).length) return [`#/build/${builds[0]}`, `build ${builds[0]}`];
  if (runs.length === 1 && !(g.runs || []).length) return [`#/run/${runs[0]}`, `run ${runs[0]}`];
  if (builds.length > 1 && s) return [runsHash(s, '/builds'), `${builds.length} builds`];
  const k = HIST[e.kind], v = (e.detail || {}).n;
  if (r.version != null && e.subject && k) return [k === 'studies' ? runsHash(e.subject, '/settings') : `#/config/${k}/${encodeURIComponent(e.subject)}/history`, v ? `v${v}` : 'its version'];
  if (s) return [runsHash(s), ''];
  if (e.subject && k && k !== 'studies') return [`#/config/${k}/${encodeURIComponent(e.subject)}`, ''];
  return ['', ''];
}
// its mark: what was done, by its what; else by its group
const MARK = {run: '▶', try: '▶', again: '▶', cancel: '■', delete: '✕', delete_shared: '✕', prune: '✕', removed: '✕', removed_outside: '✕',
  count: '+', dont_count: '−', accept: '✓', unaccept: '↶', assume: '=', fetch: '↓', fetch_clone: '↓', verify: '✓', test_machine: '✓',
  build: '⚒', configure: '⚒', compile: '⚒', install: '⚒', clean: '⚒', test: '⚒', connect: '⇄', disconnect: '⇄', name_version: '✎', copy: '⧉',
  batch_done: '●', rename: '✎'};
export const eventIcon = e => MARK[e.what] || (e.group === 'outcome' ? '●' : e.group === 'change' ? '✎' : '•');
export const WHO_SAID = {you: 'by you', shipyard: 'by shipyard', outside: 'noticed (outside shipyard)'};
// who it is about, said before its line where that is not the thing whose log it is in (kind, name: that one; the line has no
// subject of its own): 'study 2: ', 'machine Daint: '; '' of the thing itself or of none
export function eventAbout(e, kind, name) {
  if (!e.subject || (e.kind === kind && e.subject === name)) return '';
  return `${e.kind} ${e.kind === 'machine' ? mT(e.subject) : e.kind === 'code' ? cT(e.subject) : e.subject}: `;
}
