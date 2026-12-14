// What Save changes, as the draft check says it (config/draft.js): every file it writes with its diff (the codes and
// studies a rename rewrites too), the builds that go stale, new, no longer built; 'Nothing changed' when the table
// stays as saved (its layout and comments do not count)
import {udiffBox} from '../history.js';
import {cT, tT} from '../lib/names.js';
import {cellHash} from '../lib/route.js';
import {esc} from '../lib/util.js';
const ownOf = d => (d.files || []).find(x => x.file === d.file);
// the same table as saved, and no other file changes (a new one never)
export function nothingChanged(d) {
  const own = d && !d.fail && ownOf(d);
  return !!own && own.same && d.files.every(x => x === own || !(x.diff || []).length);
}
const hasComment = l => l.replace(/"(?:[^"\\]|\\.)*"|'[^']*'/g, '').includes('#');  // (a '#' not in a string)
const goesComments = x => (x.diff || []).some(l => l[0] === '-' && hasComment(l.slice(1)));
export function nothingHtml(d, isNew) {
  const own = ownOf(d), layout = (own.diff || []).length > 0;
  return `<div class="banner info">Nothing changed since it was saved: <b>${isNew ? 'Add' : 'Save'}</b> writes it again${layout ? ` (in the form's layout${goesComments(own) ? ', without the comments of the file' : ''})` : ''}.</div>`;
}
const ACTS = {create: 'new', write: 'changed', remove: 'removed', unchanged: 'not rewritten'};
export function saveFilesHtml(d, isNew) {
  const fs = d && !d.fail ? d.files || [] : [];
  if (!fs.length) return '';
  const one = x => {
    const own = x.file === d.file, ls = x.diff || [], head = (act, more = '') => `<code title="${esc(x.file)}">${esc(x.file)}</code> <span class="meta">${act}${x.why ? ': ' + esc(x.why) : ''}</span>${more}`;
    if (own && x.action === 'create') return head(x.same ? 'new: the same values, out of the file it shares (As TOML below)' : 'new: As TOML below');
    if (own && x.same) return head(ls.length ? 'the same values' : 'as it is', ls.length ? `<details><summary class="meta">layout only${goesComments(x) ? ', its comments go' : ''}</summary>${udiffBox(ls, false)}</details>` : '');
    return head(ACTS[x.action] || x.action, ls.length ? udiffBox(ls, false) : '');
  };
  return `<div class="subhead">What ${isNew ? 'Add' : 'Save'} changes</div>` + fs.map(x => `<div class="vhfile">${one(x)}</div>`).join('');
}
// A build in a line: its code (unless it is the code edited), variant, machine; a link to its cell (not a new one)
const buildLabel = (t, code) => code ? `${cT(t.code)}${t.variant !== 'default' ? ':' + t.variant : ''} on ${tT(t.machine)}` : `${tT(t.machine)}${t.variant !== 'default' ? ':' + t.variant : ''}`;
const cellLinks = (ts, code, link = true) => ts.slice(0, 6).map(t => link ? `<a href="${esc(cellHash(t))}" title="its builds">${esc(buildLabel(t, code))}</a>` : esc(buildLabel(t, code))).join(', ')
  + (ts.length > 6 ? `, … ${ts.length - 6} more` : '');
export const nOf = (n, w) => `${n} ${w}${n !== 1 ? 's' : ''}`;
// The Summary's builds row: which go stale with it (built, their recipe changes), new, no longer built ('' while it
// is not known: refused before the builds)
export function buildsImpact(d, kind, me) {
  if (!d || d.fail || (d.errors || []).length) return '';
  const mine = kind === 'codes' ? t => t.code === me : t => t.machine.split('%')[0] === me;
  const of = (d.targets || []).filter(mine), stale = d.stale || [], fresh = of.filter(t => t.new), gone = d.dropped || [];
  if (!of.length && !gone.length && !stale.length) return '';
  const own = kind === 'codes' ? stale.filter(mine) : stale, other = kind === 'codes' ? stale.filter(t => !mine(t)) : [];
  const codes = new Set(stale.map(t => t.code)).size;
  return (!own.length && fresh.length === of.length ? ''  // (all new, or none left: none was there to go stale)
    : `<div>${!own.length ? `none of its ${nOf(of.length, 'build')} becomes stale`
      : kind === 'codes' ? `stale with it: ${own.length} of ${of.length} — ${cellLinks(own, false)}`
      : `stale with it: ${nOf(own.length, 'build')} of ${nOf(codes, 'code')} — ${cellLinks(own, true)}`}</div>`)
    + (other.length ? `<div>stale with it, of other codes: ${cellLinks(other, true)}</div>` : '')
    + (fresh.length ? `<div>new: ${cellLinks(fresh, kind !== 'codes', false)}</div>` : '')
    + (gone.length ? `<div>no longer built: ${cellLinks(gone, kind !== 'codes')}</div>` : '');
}
// after Save: the builds it made stale (of the draft of what was saved)
export function staleNote(d) {
  const s = d && !d.fail && d.stale || [];
  return s.length ? ` ${nOf(s.length, 'build')} stale: ${s.slice(0, 5).map(t => buildLabel(t, true)).join(', ')}${s.length > 5 ? ' …' : ''}.` : '';
}
// The build Commands shows, with the form as it is: [what, why] ('': not known, or it fails: ✗ says it)
export function buildChange(d, code, machine, variant) {
  const t = d && !d.fail && (d.targets || []).find(x => x.code === code && x.machine === machine && x.variant === variant);
  if (!t || t.error) return ['', ''];
  return t.new ? ['· new with this change', 'Not a build as saved'] : t.stale ? ['· stale with this change', 'Its recipe changes, and it was built: once saved, it is stale until built again']
    : t.changes ? ['· changes (not built yet)', 'Its recipe changes; it was never built'] : ['· unchanged', 'Its recipe stays as saved'];
}
