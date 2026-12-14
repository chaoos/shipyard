// Where a problem is in the study's form, from its text (the server's messages, with or without 'STUDY: ' before them):
// the job script (a line of it), a machine's sbatch options or env lines, an output file, a computed value, an input
// file, a value's use, a patch, a value's name or values, the scaling, the repeats, and the field with an unknown
// {placeholder} (where the text names no field, or within the one it names). {css | row, name (names: the first of
// them there), key, field; line; ph (the placeholder's name), bare (it is a name in an expression), tab (only the tab),
// or (where else, if not there; over: only if the scaling is over that name), soft (only if that row is there: no
// link to it), label}; null: none. Pure (no DOM): form/fields.js's errField finds the field
const NAME = '[A-Za-z_]\\w*';
export function errSpot(msg) {
  const s = String(msg || ''), ph = (s.match(/unknown placeholder \{([^}\[\s]+)/) || [])[1] || null;
  let m, at = null;
  if (/\*tasks per run\*/.test(s)) at = {css: '[data-s="tasks"]', label: 'tasks per run'};
  else if (/\{shared_dir\}: the repeats of a point share it/.test(s)) at = {css: '[data-s="warmup"]', label: 'warm-up repeats'};
  else if (/\{shared_dir\}: \[shared\] scope/.test(s)) at = {css: '[data-s="shared.scope"]', label: 'shared directory'};
  else if ((m = s.match(/(?:^|: )([^\s:]+) is taken from (\S+), which/))) at = {pp: m[1], ppfile: m[2], label: `value ${m[1]} (Post-process)`};
  else if ((m = s.match(/job script(?:, line (\d+))?/))) at = {css: '[data-s="script"]', line: m[1] ? +m[1] : null, label: 'job script' + (m[1] ? `, line ${m[1]}` : '')};
  else if ((m = s.match(/\bon\.(\S+?) (env|sbatch)\b/))) at = {css: `[data-srow="on"][data-key="${m[1].replace(/["\\]/g, '\\$&')}"] [data-r="${m[2]}"]`, label: `${m[2] === 'env' ? 'env lines' : 'sbatch options'} on ${m[1]}`};
  else if ((m = s.match(/output file ([^\s:]+)/))) at = {row: 'outputs', name: m[1], field: 'path', label: `output file ${m[1]}`};
  else if ((m = s.match(/computed value ([^\s:=]+)/))) at = {row: 'computed', name: m[1], field: 'expr', bare: true, label: `computed value ${m[1]}`};
  else if ((m = s.match(/(?:^|: )file ([^\s:]+)/))) at = {row: 'files', name: m[1], field: 'text', label: `input file ${m[1]}`};
  else if ((m = s.match(/(?:^|: )(\w+) used as /))) at = {row: 'uses', key: 'value', name: m[1], field: 'text', label: `${m[1]} used as …`};
  else if ((m = s.match(/patch of ([^\s:]+)/))) at = {tab: 'patch', label: `patch of ${m[1]}`};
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
  return {...(at || {label: `the field with {${ph}}`}), ph};
}
