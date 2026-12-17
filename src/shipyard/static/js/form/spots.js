// Where a problem is in the study's form, from its text (the server's messages, with or without 'STUDY: ' before them):
// the job script (a line of it; of several the one named: job, of), a machine's sbatch options or env lines, an output
// file, a computed value, an input file, a value's use, a patch, a value's name or values, the scaling, the repeats, and
// the field with an unknown {placeholder} (where the text names no field, or within the one it names). {css | row, name (names: the first of
// them there), key, field; line; ph (the placeholder's name), bare (it is a name in an expression), tab (only the tab),
// job ({n: its number} or {on: [its machines]}: that one's field, css is of the study's own), of ({code} or {group: its
// number, builds}: the one of that code or run group, where each has its own; the tasks per run are the study's),
// or (where else, if not there; over: only if the scaling is over that name), soft (only if that row is there: no
// link to it), label}; null: none. Pure (no DOM): form/fields.js's errField finds the field
import {JOB_FOR, JOB_OF} from '../lib/names.js';
const NAME = '[A-Za-z_]\\w*';
// Of several job scripts the one a problem names first: 'job script 2', 'the job script for daint, eiger, line 3' (its
// machines; 'no machine': the study's own with none left)
function jobOf(s) {
  const m = s.match(new RegExp(`\\bjob script (\\d+)\\b|\\b(?:job script|tasks per run\\*?)${JOB_FOR}`));
  if (!m) return null;
  return m[1] ? {n: +m[1]} : {on: m[2].startsWith('no machine') ? [] : m[2].replace(/[:;.)]+$/, '').split(', ')};
}
// Whose the first job script named is, of one per code and run group
function scriptOf(s) {
  const m = s.match(new RegExp(`\\bjob script(?:${JOB_FOR})?(?:${JOB_OF})?`));
  return m && m[2] ? {group: +m[2].slice(10), builds: m[3].split(' + ')} : m && m[4] ? {code: m[4]} : null;
}
// A change to the build a problem names ('[build] marker @N@ in a.h.in: …', '[build.kronos] CMake argument '-DN={x}': …'):
// its field (tab Build), of a code where it says (the first of the kind and text, else)
function buildSpot(s, code) {
  const of = code ? `[data-bcode="${code}"] ` : '', who = code ? ` (${code})` : '';
  let m;
  if (/^ref\b/.test(s)) return {css: of + '[data-b="ref"]', tab: 'build', label: 'Build: source' + who};
  if (/^target\b/.test(s)) return {css: code ? `[data-bcode="${code}"] [data-b="target"]` : '[data-b="target"]', tab: 'build', label: 'Build: build target' + who};
  if ((m = s.match(/^marker (\S+) in ([^\s:]+)/))) return {row: 'markers', key: 'marker', name: m[1], field: 'text', tab: 'build', label: `Build: marker ${m[1]} in ${m[2]}${who}`};
  if ((m = s.match(/^(CMake|make) argument '((?:[^'\\]|\\.)*)'/))) return {row: m[1] === 'CMake' ? 'cmake_args' : 'make_args', key: 'arg', name: m[2], field: 'arg', tab: 'build', label: `Build: ${m[1]} argument ${m[2]}${who}`};
  if ((m = s.match(/^script(?:(?! of )\s+([^\s:]+))?/))) return m[1] ? {row: 'scripts', key: 'file', name: m[1], field: 'args', tab: 'build', label: `Build: script ${m[1]}${who}`} : {tab: 'build', label: 'Build: script on the source' + who};
  return {tab: 'build', label: 'Build' + who};
}
// The change to the build a value is compiled in by, as studies/build.py's build_names says it ('CMake arguments (kronos)',
// 'marker @N@ in a.h.in'): its field (tab Build; the arguments: the one with the value)
function compiledAt(w) {
  const m = w.match(/^(.*?)(?: \(([\w-]+)\))?$/), code = m[2], of = code ? `[data-bcode="${code}"]` : undefined, label = 'Build: ' + w;
  let x;
  if (m[1] === 'the branch') return {css: (of ? of + ' ' : '') + '[data-b="ref"]', tab: 'build', label};
  if ((x = m[1].match(/^marker (\S+) in (\S+)$/))) return {row: 'markers', key: 'marker', name: x[1], field: 'text', in: of, tab: 'build', label};
  if ((x = m[1].match(/^script (\S+)$/))) return {row: 'scripts', key: 'file', name: x[1], field: 'args', in: of, tab: 'build', label};
  if ((x = m[1].match(/^(CMake|make) arguments$/))) return {row: x[1] === 'CMake' ? 'cmake_args' : 'make_args', field: 'arg', in: of, tab: 'build', label};
  return {tab: 'build', label};
}
export function errSpot(msg) {
  const s = String(msg || ''), ph = (s.match(/unknown placeholder \{([^}\[\s]+)/) || [])[1] || null, job = jobOf(s), unit = scriptOf(s);
  const of = !job ? '' : job.n ? ` ${job.n}` : ` for ${job.on.join(', ') || 'no machine'}`;
  let m, at = null;
  if (/\*tasks per run\*|(?:^|: )tasks per run(?: for .+?)? (?:=|uses) |\bjob script \d+: tasks = /.test(s)) at = {css: '[data-s="tasks"]', label: 'tasks per run' + (job && job.n ? ` of job script${of}` : of)};
  else if (/\{shared_dir\}: the repeats of a point share it/.test(s)) at = {css: '[data-s="warmup"]', label: 'warm-up repeats'};
  else if (/\{shared_dir\}: \[shared\] scope/.test(s)) at = {css: '[data-s="shared.scope"]', label: 'shared directory'};
  else if ((m = s.match(/(?:^|: )([^\s:]+) is taken from (\S+), which/))) at = {pp: m[1], ppfile: m[2], label: `value ${m[1]} (Post-process)`};
  else if ((m = s.match(new RegExp(`job script(?:${JOB_FOR})?(?:${JOB_OF})?(?:, line (\\d+))?`)))) {
    at = {css: '[data-s="script"]', line: m[5] ? +m[5] : null, label: 'job script' + of + (!unit ? '' : ` of ${unit.code || `run group ${unit.group}`}`) + (m[5] ? `, line ${m[5]}` : '')};
  } else if ((m = s.match(/\bon\.(\S+?) (env|sbatch)\b/))) at = {css: `[data-srow="on"][data-key="${m[1].replace(/["\\]/g, '\\$&')}"] [data-r="${m[2]}"]`, label: `${m[2] === 'env' ? 'env lines' : 'sbatch options'} on ${m[1]}`};
  else if ((m = s.match(/output file '?([^\s:']+)'?: when = /))) at = {row: 'outputs', name: m[1], field: 'when', label: `output file ${m[1]}: only if`};
  else if ((m = s.match(/output file ([^\s:]+)/))) at = {row: 'outputs', name: m[1], field: 'path', label: `output file ${m[1]}`};
  else if ((m = s.match(/computed value ([^\s:=]+)/))) at = {row: 'computed', name: m[1], field: 'expr', bare: true, label: `computed value ${m[1]}`};
  else if ((m = s.match(/(?:^|: )file ([^\s:]+)/))) at = {row: 'files', name: m[1], field: 'text', label: `input file ${m[1]}`};
  else if ((m = s.match(/patch of ([^\s:]+)/))) at = {tab: 'build', label: `patch of ${m[1]}`};
  else if ((m = s.match(/\[build(?:\.([\w-]+))?\] /))) at = buildSpot(s.slice(m.index + m[0].length), m[1]);
  else if ((m = s.match(new RegExp(`(?:^|: )(${NAME}) is in one run, but used at compile time \\((.+?)\\): a build per value`)))) at = {...compiledAt(m[2]), ph: m[1]};
  else if (/(?:^|: )scaling: '[^']*': a name/.test(s)) at = {css: '[data-s="scaling.over"]', label: 'scaled resource'};
  else if ((m = s.match(/(?:^|: )(?:value )?'([^']+)': a name \(letters/))) at = {row: 'axes', name: m[1], field: 'name', label: `value ${m[1]}`};
  else if ((m = s.match(new RegExp(`(?:^|: )(${NAME}) twice(?: \\(a value and a computed value\\))?$`)))) {
    at = {row: 'axes', name: m[1], field: 'name', or: {row: 'computed', name: m[1], field: 'name'}, label: `value ${m[1]}`};
  } else if ((m = s.match(new RegExp(`(?:^|: )(${NAME}) = .*: not a number or a grid$`)))) {
    at = {row: 'axes', name: m[1], field: 'values', or: {css: '[data-s="scaling.counts"]', over: m[1]}, label: `value ${m[1]}`};
  } else if (/(?:^|: )repeats(?::| = )/.test(s)) at = {css: '[data-s="repeats"]', label: 'repeats'};
  else if (/(?:^|: )warm-up repeats:/.test(s)) at = {css: '[data-s="warmup"]', label: 'warm-up repeats'};
  else if (!ph && (m = [...s.matchAll(new RegExp(`(?<=^|: )(${NAME})(?=: .)`, 'g'))].map(x => x[1])).length) {  // (NAME: what is wrong with its values)
    at = {row: 'axes', name: m[0], names: m, field: 'values', soft: true, label: `value ${m[0]}`};
  }
  if (!at && !ph) return null;
  if (job && at && /^\[data-s="(tasks|script)"\]$/.test(at.css)) Object.assign(at, {job, tab: 'script'});
  if (unit && at && /^\[data-s="(tasks|script)"\]$/.test(at.css)) at.of = unit;
  return {...(at || {label: `the field with {${ph}}`}), ph: ph || (at && at.ph) || null};
}
