// The placeholders no run has, marked in the job script's editor (and an input file's, filled in): red, a wavy line,
// and listed under the job script; PROGRAM of the example too. Known once a preview has answered: its placeholders
// (it failed: those of the last that did not, an unknown one being why it fails) and the form's own names (a value
// added or renamed since); none before, so an editor is never red before the server has said what there is
import {cedRepaint, hlMarks, hlPieces} from '../lib/widgets.js';
import {phCatalog} from './editor.js';
import {buildIds, formCodes} from './fields.js';
import {PH_HELP} from './model.js';
import {exprUses} from './phnames.js';
let known = null, base = null, badNamed = null;  // (the names known; the preview's last list; the one it refused)
const RUN_OWN = ['code', 'variant', 'repeat', 'point_dir', 'shared_dir', 'profile', 'ntasks'];
const BLOCK_FOR = /^[ \t]*#[ \t]*shipyard:[ \t]*for[ \t]+(.*?)[ \t]*$/gm;  // (its names: values or codes)
export function resetKnown() { known = base = badNamed = null; }
export function setKnown(f, p) {  // (after each preview)
  if (p && p.placeholders) base = p.placeholders.map(x => x.name);
  const m = p && p.error && /unknown placeholder \{([^}[\s]+)/.exec(p.error);
  badNamed = m && !(m[1].startsWith('sbatch:') && f && (f.jobs || []).length) ? m[1] : null;  // (an sbatch option one machine has not: its own job script may be another)
  if (!base || !f) return;
  const blocks = [f.script, ...Object.values(f.scripts || {}), ...(f.jobs || []).map(j => j.script)]
    .flatMap(s => [...String(s || '').matchAll(BLOCK_FOR)].flatMap(b => b[1].split(/[,\s]+/)));
  const builds = [...formCodes(f), ...buildIds(f)].flatMap(c => ['env', 'prefix', 'build', 'src', 'variant'].map(k => `${c}.${k}`));
  known = new Set([...base, ...phCatalog(f).map(x => x.name), ...Object.keys(PH_HELP), ...builds, ...RUN_OWN, ...blocks].filter(Boolean));
}
// The names a placeholder uses: {name}, {name[0]}, {code.prefix}, {code:variant.env}, {sbatch:option}; of {a[0] * b}, each value
// (not a function, not after a dot), none when it has no value known, no sbatch option and no [i] (as the server:
// {x-y} of a text, as written), nor the one the server refused. Its index: checked by the server
const PLAIN = /^((?:[A-Za-z_][\w-]*|\d+):[\w-]+\.\w+|(?:(?:[A-Za-z_]\w*|\d+)\.|sbatch:)?[A-Za-z_]\w*)(?:\[\d+\])?$/;
const phExprNames = x => (ns => /\[\d+\]/.test(x) || ns.some(n => known.has(n) || n === badNamed || n.startsWith('sbatch:')) ? ns : [])(exprUses(x).map(u => u.name));
const phNames = t => (x => (m => m ? [m[1]] : phExprNames(x))(PLAIN.exec(x)))(t.slice(1, -1));
// (an sbatch option: each machine sets its own, the list is of the run previewed: red only once the server refuses it)
const asWritten = n => n.startsWith('sbatch:') || (c => /^\d+$/.test(c) && ![...known].some(k => k.startsWith(c + '.') || k.startsWith(c + ':')))(n.split(/[.:]/)[0]);  // ({0.real}: no code 0, left as it is)
function phMark(cls, t) {
  if (!known) return '';
  if (!cls) return t === 'PROGRAM' ? 'phbad' : '';
  if (cls !== 'hp' || t.startsWith('{{')) return '';
  if (t === '{args}') return 'phbad';  // (of before: the values used as flags; ARGS_GONE)
  return phNames(t).some(n => n === badNamed || (!known.has(n) && !asWritten(n))) ? 'phbad' : '';
}
export function wirePhMarks() { hlMarks.study = phMark; }
export const unknownIn = text => [...new Set(hlPieces(String(text || ''), 'sh').filter(([, t, as]) => phMark(as, t)).map(x => x[1]))];
// The line under a job script (PROGRAM: said by its mark, form/marks.js); {args} of before: what instead
const ARGS_GONE = '{args} is no longer used: write the values ({NAME}) there';
export const phBadText = text => { const xs = unknownIn(text), bad = xs.filter(x => x !== 'PROGRAM' && x !== '{args}');
  return [...(bad.length ? [`unknown: ${bad.join(', ')}`] : []), ...(xs.includes('{args}') ? [ARGS_GONE] : [])].join(' · '); };
export function paintPhBad(root) {
  for (const e of root.querySelectorAll('[data-phbad]')) {
    const ta = e.parentElement.querySelector('textarea[data-s="script"], textarea[data-j="script"]'), s = ta ? phBadText(ta.value) : '';
    if (e.textContent !== s) e.textContent = s;
  }
}
export function phRepaint(root) { if (root) { cedRepaint(root); paintPhBad(root); } }
