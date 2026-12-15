// What the code takes from before its own settings, for the build 'Values of' names (the server's inherited), under
// its own fields (not those of its by, on and variant blocks): the env lines and the run's, folded; the wrapper, the
// launcher, … as the fields' placeholders; which of the variables it requires are set.
import {app} from '../app.js';
import {cT, mT, tT} from '../lib/names.js';
import {formatRoute} from '../lib/route.js';
import {$, esc} from '../lib/util.js';
// a run table ({from: machines.M.run, machines.M.envs.E.run or codes.D.run}) as the env lines have it: {from: text, of: D | null}
function runFrom(x) {
  const [, kind, id, env] = /^(machines|codes)\.(.+?)(?:\.envs\.(.+))?\.run$/.exec(x.from);
  return kind === 'codes' ? {...x, from: `code ${cT(id)} (needs)`, of: id} : {...x, from: env ? `environment ${env} of ${mT(id)}` : `machine ${mT(id)}`, of: null};
}
// lines [{text, from, of}] folded: how many from where; open: the lines (several sources: each under its own), where to change them
function inhBlock(key, lines, d) {
  if (!lines.length) return '';
  const by = new Map();  // (from: its lines)
  for (const x of lines) by.set(x.from, [...(by.get(x.from) || []), x.text]);
  const n = k => `${k} line${k === 1 ? '' : 's'}`, m = d.machine.split('%')[0];
  const text = by.size > 1 ? [...by].map(([f, xs]) => `# ${f}\n${xs.join('\n')}`).join('\n\n') : lines.map(x => x.text).join('\n');
  const link = (kind, name, t) => `<a href="${esc(formatRoute({view: 'config', kind, name}))}">${t}</a>`;
  const at = [...new Set(lines.map(x => x.of))];  // (null: the machine's file, its environments too)
  return `<details class="inh" data-inh="${key}"><summary>inherited: ${[...by].map(([f, xs]) => `${n(xs.length)} from ${esc(f)}`).join(', ')} (for ${
    esc(tT(d.machine) + (d.variant !== 'default' ? ':' + d.variant : ''))})</summary><pre data-lang="${key === 'run_sbatch' ? 'text' : 'sh'}">${esc(text)}</pre>${
    at.length === 1 ? link(at[0] ? 'codes' : 'machines', at[0] || m, 'edit there')
      : 'edit there: ' + at.map(c => link(c ? 'codes' : 'machines', c || m, esc(c ? cT(c) : mT(m)))).join(', ')}</details>`;
}
function requiresHtml(names, d) {
  const set = {}, not = [], own = d.explain.environment.lines;  // (own: the code's lines too)
  for (const v of names) {
    const f = d.inherited.requires[v];
    if (f) (set[f] = set[f] || []).push(v);
    else if (!own.some(l => new RegExp(`^\\s*(export\\s+)?${v}=`).test(l.text))) not.push(v);
  }
  const codes = xs => xs.map(v => `<code>${v}</code>`).join(', ');
  const parts = [...Object.keys(set).length ? ['set by: ' + Object.entries(set).map(([f, xs]) => `${codes(xs)} (${esc(f)})`).join(', ')] : [],
    ...not.length ? [`not set by a line: ${codes(not)} (a module may set ${not.length > 1 ? 'them' : 'it'})`] : []];
  return parts.length ? `<div class="inh hint" data-inh="requires">${parts.join('; ')}</div>` : '';
}
const inhOpen = new Set();  // (those opened, by code: also after another tab, or while nothing is shown)
const before = x => x ? `as before: ${x.value === '' ? 'none' : x.value} (${x.from})` : null;
export function inhRender() {
  const ed = $('#cfg-editor .editor');
  if (!ed || !app.cfgSel || app.cfgSel.kind !== 'codes' || app.cfgTab !== 'form') return;
  const d = app.cmdData, x = d && d.explain && d.inherited;
  const own = (step, key) => [...ed.querySelectorAll(`[data-cpanel="${step}"] [data-f="${key}"]`)].find(e => !e.closest('.sub'));
  const instead = (e, prop, text) => {  // (its own wording again with none)
    if (!e) return;
    if (e.dataset.inh0 === undefined) e.dataset.inh0 = e[prop];
    e[prop] = text || e.dataset.inh0;
    if (prop === 'placeholder') e.title = text || '';  // (a long one is cut off in the field)
  };
  const r = x ? x.run : {}, val = k => r[k] && runFrom(r[k]), sel = own('run', 'run_launcher'), sched = val('launcher');
  instead(own('env', 'wrapper'), 'placeholder', before(x && x.wrapper));
  for (const k of ['srun', 'rank_wrapper', 'parallel']) instead(own('run', 'run_' + k), 'placeholder', before(val(k)));
  instead(sel && sel.options[0], 'textContent', sched && `as set before (${sched.value === 'shell' ? 'none' : 'Slurm'}, ${sched.from})`);
  const under = (e, html) => {  // (after its hint; the same as before: left as it is, scrolled and focused)
    const at = e && e.closest('.fields > div'), old = at && at.querySelector(':scope > .inh');
    if (!at || (old && old.inhHtml === html)) return;
    if (old) old.remove();
    if (!html) return;
    at.insertAdjacentHTML('beforeend', html);
    const b = at.lastElementChild, k = `${app.cfgSel.name || ''}/${b.dataset.inh}`;
    b.inhHtml = html;
    if (b.tagName === 'DETAILS') { b.open = inhOpen.has(k); b.addEventListener('toggle', () => inhOpen[b.open ? 'add' : 'delete'](k)); }
  };
  const req = own('env', 'requires_env');
  under(own('env', 'env'), x ? inhBlock('env', x.env, d) : '');
  under(req, x ? requiresHtml([...new Set(req.value.split(/[,\s]+/))].filter(v => /^[A-Za-z_]\w*$/.test(v)), d) : '');
  under(own('run', 'run_env'), x ? inhBlock('run_env', r.env.map(runFrom), d) : '');
  under(own('run', 'run_sbatch'), x ? inhBlock('run_sbatch', r.sbatch.map(runFrom), d) : '');
}
