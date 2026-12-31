// What to type in a shell on the machine, to do it by hand: Verify's check (ssh, the uenv, its env.sh, the launcher, each
// program, Slurm), a run's environment as its job had it. Numbered, each with its Copy, and Copy all; the programs that did
// not fail folded below those that did
import {esc, pathCopy} from '../lib/util.js';
// one step: why, the command (a Copy), a program's path (a Copy)
const guideStepHtml = g => `<li><div class="meta">${esc(g.why || '')}</div><div class="row guidecmd"><pre class="log" data-lang="sh" data-bare>${esc(g.text)}</pre><button class="small" data-copy="${esc(g.text)}" title="Copy, to paste into the shell there">Copy</button></div>
  ${g.path ? `<div class="meta">its path: ${pathCopy(g.path, 'its path')}</div>` : ''}</li>`;
// g: [{text, why, path, failed (a program's), what}]; fold: those of the programs that did not fail, where some did
export function guideHtml(g) {
  const bad = g.some(x => x.what === 'program' && x.failed), folded = x => bad && x.what === 'program' && !x.failed;
  const parts = [];  // (runs of steps: shown, or folded)
  g.forEach((x, i) => { const f = folded(x), last = parts[parts.length - 1];
    if (last && last.f === f) last.xs.push([x, i]); else parts.push({f, xs: [[x, i]]}); });
  const ol = xs => `<ol class="guide" start="${xs[0][1] + 1}">${xs.map(([x]) => guideStepHtml(x)).join('')}</ol>`;
  return `${parts.map(p => p.f ? `<details class="guidefold"><summary class="meta">${p.xs.length} other program${p.xs.length > 1 ? 's' : ''} (those that did not fail)</summary>${ol(p.xs)}</details>` : ol(p.xs)).join('')}
    ${g.length > 1 ? `<div class="row"><button class="small" data-copy="${esc(g.map(x => x.text).join('\n'))}" title="Copy all of it, one line after the other">Copy all</button></div>` : ''}`;
}
