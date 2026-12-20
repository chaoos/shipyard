// Convert…: a study of runs (its job script) as a study of data points (step scripts), as `shipyard study convert` does
// (runs/topoints.py; docs/plan/40-data-points.md §7): first what it would be, nothing written (study.toml as a diff, what the
// converter noted, its problems, its runs as attempts by state), then Convert: backups, the runs as jobs and attempts,
// study.toml. Refused while runs are under way, and while Settings has changes not saved
import {app} from '../app.js';
import {formDirty} from '../form/read.js';
import {udiffBox} from '../history.js';
import {toast} from '../lib/toast.js';
import {api, cls, esc} from '../lib/util.js';
import {openDialog} from '../lib/widgets.js';
import {loadRun, studyTitle} from './study.js';
export const CONVERT_BTN = '<button data-sconvert title="Make it a study of data points: each launch of its job script a step script, each run a job, each of its points × the step scripts an attempt (shows what it would be first, writes nothing until Convert; backups first)">Convert…</button>';
const many = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
// the runs as attempts: of each state how many (most first)
const convertCountsHtml = lk => !lk.attempts ? `<p class="meta">${lk.jobs ? `Its ${many(lk.jobs, 'run')} become jobs, none an attempt.` : 'It has no runs: nothing but study.toml changes.'}</p>`
  : `<p data-vcounts>${many(lk.jobs, 'run')} → <b>${many(lk.attempts, 'attempt')}</b>: ${Object.entries(lk.counts).sort((a, b) => b[1] - a[1]).map(([st, n]) => `${n} <span class="badge ${cls(st)}">${esc(st)}</span>`).join(' ')}</p>`;
// what GET …/convert said (lk): why not, the problems (to put right in Settings after), the notes, the attempts, the diff
function lookHtml(lk) {
  const diff = (lk.diff || '').split('\n').filter((l, i) => !(i < 2 && /^(---|\+\+\+) /.test(l)));
  while (diff.length && !diff[diff.length - 1]) diff.pop();
  return `${lk.refused ? `<div class="banner err" data-vrefused style="margin:0 0 10px">Not converted: ${esc(lk.refused)}.</div>` : ''}
    ${lk.problems.length ? `<div class="banner warn" data-vproblems style="margin:0 0 10px">${lk.refused ? 'Problems' : 'Problems, to put right in Settings after it is converted'}:<ul>${lk.problems.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}
    ${lk.refused && !diff.length ? '' : convertCountsHtml(lk)}
    ${lk.notes.length ? `<details data-vnotes><summary class="meta">${many(lk.notes.length, 'note')} of the converter</summary><ul class="meta">${lk.notes.map(x => `<li>${esc(x)}</li>`).join('')}</ul></details>` : ''}
    ${diff.length ? `<div class="subhead">study.toml, converted</div><div data-vdiff>${udiffBox(diff, false)}</div>` : ''}`;
}
function openConvert(name) {
  let lk = null, busy = false;
  const dl = openDialog(`<form method="dialog"><h4>Convert “${esc(studyTitle())}” (${esc(name)}) to data points</h4>
    <p>Each launch of its job script becomes a step script, the lines before them its setup; each run a job, each of its points × the step scripts an attempt, as they ran (current then, current now). On the machines nothing moves. Backups first: <code>study.toml.before-points</code>, its job scripts as <code>SCRIPT.before-points</code>, the database as <code>shipyard.sqlite.before-points</code>.</p>
    <div data-vdirty></div>
    <div data-vsaid><p class="meta pulse">working it out…</p></div>
    <div class="banner err" data-verr style="margin:8px 0 0" hidden></div>
    <div class="row" data-vbtns style="justify-content:flex-end;margin-top:12px"></div></form>`, {id: 'convert-dlg'});
  const at = s => dl.querySelector(s);
  const btns = () => {
    const dirty = formDirty(), off = !lk || !!lk.refused || dirty || busy;
    at('[data-vdirty]').innerHTML = dirty ? '<div class="banner warn" style="margin:0 0 10px">Settings has changes not saved: save or revert them first (Convert converts the study as saved).</div>' : '';
    at('[data-vbtns]').innerHTML = `<button value="no">Cancel</button><button class="primary${busy ? ' busy' : ''}" data-vgo ${off ? 'disabled' : ''} title="Back up, then write its runs as jobs and attempts and study.toml as shown">Convert</button>`;
  };
  const say = (msg = '') => { at('[data-verr]').hidden = !msg; at('[data-verr]').textContent = msg; };
  btns();
  api(`/api/study/${encodeURIComponent(name)}/convert`).then(r => {
    if (!dl.isConnected) return;
    lk = r; at('[data-vsaid]').innerHTML = lookHtml(r); btns();
    if (!r.refused && !formDirty()) at('[data-vgo]').focus();
  }).catch(e => { if (dl.isConnected) { at('[data-vsaid]').innerHTML = ''; say(e.message); } });
  const convert = async () => {
    if (!lk || lk.refused || busy || formDirty()) return;
    busy = true; say(); btns();
    let r;
    try { r = await api(`/api/study/${encodeURIComponent(name)}/convert`, {}); }
    catch (e) { busy = false; if (dl.isConnected) { btns(); say(e.message); } return; }
    busy = false;
    if (r.refused) { if (dl.isConnected) { lk = r; at('[data-vsaid]').innerHTML = lookHtml(r); btns(); } return; }
    if (dl.isConnected) dl.close();
    toast(`${name} converted: ${many(r.jobs, 'run')} → ${many(r.attempts, 'attempt')}${r.problems.length ? ` (${many(r.problems.length, 'problem')} to put right in Settings)` : ''}`, {ms: 8000});
    if (app.runSel === name) await loadRun(true);
  };
  dl.addEventListener('click', ev => {
    if (ev.target.closest('[data-vgo]')) { ev.preventDefault(); convert(); }
  });
}
export function wireStudyConvert() {
  document.addEventListener('click', ev => {
    const b = ev.target.closest && ev.target.closest('[data-sconvert]');
    if (b && app.runSel && !app.runNew) { ev.preventDefault(); openConvert(app.runSel); }
  });
}
