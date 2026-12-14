// The code form's Commands drawer, its blocks (open, closed, scrolled to) and Customise
import {app} from '../app.js';
import {tT} from '../lib/names.js';
import {toast} from '../lib/toast.js';
import {$, api, closeBtn, esc} from '../lib/util.js';
import {bsMode} from './buildsys.js';
import {draftFailing} from './draft.js';
import {gatherForm, gatherLayer} from './editor.js';
import {explainHtml} from './explain.js';
import {EMPTY_LAYER, onBlock, subKey, subOpen, subSumOf} from './layers.js';
import {cfgFlowsRender, cfgGoStep, cfgPhRender} from './steps.js';
import {buildChange} from './summary.js';
// The code form's command panel: how the commands of one of its builds come about with the form as it is (not
// saved), updated as you type.
export let cmdOpen = false;
let cmdWant = {machine: null, variant: null}, cmdTimer = null, cmdSeq = 0;
export function cmdPanelHtml() {
  return `<div id="cmdpanel"><div class="row"><b>Commands</b><select id="cmd-target" title="the build shown">${(app.cmdData && app.cmdData.targets || []).map(([m, v]) =>
      `<option value="${esc(JSON.stringify([m, v]))}" ${app.cmdData.machine === m && app.cmdData.variant === v ? 'selected' : ''}>${esc(tT(m))}${v !== 'default' ? ':' + esc(v) : ''}</option>`).join('')}</select>
    <span class="meta" id="cmd-state"></span><span class="meta" id="cmd-change"></span><span style="margin-left:auto">${closeBtn('data-cmd-close', 'Close', 'small', 'Close (Esc)')}</span></div>
    <p class="help">With the settings as they are in the form, not saved yet: how the commands of this build come about.</p>
    <div id="cmd-body"><p class="meta">Loading…</p></div></div>`;
}
export function cmdPanelRender() {
  const b = $('#cmd-body');
  if (!b) return;
  const d = app.cmdData;
  if (!d) return;
  const sel = $('#cmd-target');
  if (sel) sel.innerHTML = (d.targets || []).map(([m, v]) => `<option value="${esc(JSON.stringify([m, v]))}" ${d.machine === m && d.variant === v ? 'selected' : ''}>${esc(tT(m))}${v !== 'default' ? ':' + esc(v) : ''}</option>`).join('');
  const keep = b.scrollTop;
  b.innerHTML = (d.error ? `<div class="err-inline">${esc(d.error)}</div>` : '')
    + (d.explain ? explainHtml(d.explain, {code: app.cfgSel && app.cfgSel.name || '', form: app.cfgTab === 'form', target: d.machine}) : '');
  b.scrollTop = keep;
  cmdTargetsMark();
}
// The builds to choose from (Commands', the placeholders'): ' ✗' after one that fails in the last draft check, its
// message as its title; beside the one Commands shows: whether it goes stale with it
export function cmdTargetsMark() {
  const d = app.cfgDraftRes, me = app.cfgSel && (app.cfgSel.name || (d && d.id));
  const ch = $('#cmd-change');
  if (ch) [ch.textContent, ch.title] = app.cmdData ? buildChange(d, me, app.cmdData.machine, app.cmdData.variant) : ['', ''];
  const bad = new Map(draftFailing(d).filter(t => t.code === me).map(t => [JSON.stringify([t.machine, t.variant]), t.error]));
  for (const o of document.querySelectorAll('#cmd-target option, #cph-target option')) {
    if (o.dataset.l === undefined) o.dataset.l = o.textContent;
    const e = bad.get(o.value);
    o.textContent = o.dataset.l + (e ? ' ✗' : ''); o.title = e || '';
  }
}
export async function cmdRefresh() {
  if (!app.cfgSel || app.cfgSel.kind !== 'codes' || app.cfgTab === 'history' || !($('#cmdpanel') || $('#cfg-ph'))) return;  // (Commands, or the placeholders' values)
  const seq = ++cmdSeq, st = $('#cmd-state');
  let body;
  try {
    body = app.cfgTab === 'toml' ? {raw: $('#cfg-raw').value} : {form: gatherForm()};
  } catch (e) { app.cmdData = {...(app.cmdData || {}), explain: null, error: e.message}; cfgPhRender(); return cmdPanelRender(); }
  if (st) st.textContent = 'updating…';
  try {
    const r = await api('/api/config/explain', {...body, name: app.cfgSel.name || '', machine: cmdWant.machine, variant: cmdWant.variant});
    if (seq !== cmdSeq) return;
    app.cmdData = r;
    cmdPanelRender(); cfgPhRender();
  } catch (e) { if (seq === cmdSeq) { app.cmdData = {...(app.cmdData || {}), explain: null, error: e.message}; cmdPanelRender(); cfgPhRender(); } }
  const st2 = $('#cmd-state'); if (st2 && seq === cmdSeq) st2.textContent = '';
}
const cmdLater = () => { clearTimeout(cmdTimer); cmdTimer = setTimeout(cmdRefresh, 500); };
// The command panel opens or closes without losing what is being typed: the editor keeps its fields.
function toggleCmdPanel() {
  const ed = $('#cfg-editor .editor');
  if (!ed) return;
  ed.classList.toggle('withcmd', cmdOpen);
  const p = $('#cmdpanel');
  if (cmdOpen && !p) { ed.insertAdjacentHTML('beforeend', cmdPanelHtml()); app.cmdData = null; cmdRefresh(); }
  if (!cmdOpen && p) p.remove();
  const b = ed.querySelector('[data-cmd-open]'); if (b) b.classList.toggle('on', cmdOpen);
}
export function subToggle(sub, open) {
  if (open === !sub.classList.contains('closed')) return;
  if (!open) {  // (its line: what it says now)
    const s = sub.querySelector(':scope > .row .subsum');
    if (s) s.textContent = subSumOf(gatherLayer(sub), sub.dataset.layer);
  }
  sub.classList.toggle('closed', !open);
  const k = sub.querySelector(':scope > .row [data-key]'), k2 = sub.querySelector(':scope > .row [data-key2]');
  const key = subKey(sub.dataset.layer, sub.dataset.layer === 'runenvs' ? sub.dataset.subname : (k ? k.dataset.orig || k.value : '') + (k2 ? '=' + k2.value : ''));
  open ? subOpen.add(key) : subOpen.delete(key);
}
function xblock(ref) {  // the form's block of a layer ([kind, key, key2])
  const ed = $('#cfg-editor .editor');
  if (!ed || !ref) return null;
  if (ref[0] === 'code') return ed;
  return [...ed.querySelectorAll(`.sub[data-layer="${ref[0]}"]`)].find(b => {
    const k = b.querySelector('[data-key]'), k2 = b.querySelector('[data-key2]');
    return k && k.value.trim() === ref[1] && (ref[0] !== 'by' || (k2 && k2.value.trim() === ref[2]));
  }) || null;
}
function xgoto(ref) {
  const b = xblock(ref);
  if (!b) return toast(`Not in the form (yet): ${ref.join(' ')}`);
  if (b.classList.contains('coll')) subToggle(b, true);
  const el = ref[0] === 'code' ? b.querySelector('[data-cpanel="build"] .fields') || b.querySelector('.fields') : b;
  const p = el.closest('[data-cpanel]'); if (p) cfgGoStep(p.dataset.cpanel, true);
  el.scrollIntoView({behavior: 'smooth', block: 'start'});
  el.classList.remove('flash'); void el.offsetWidth; el.classList.add('flash');
}
function xcustomise(cmd) {
  const d = app.cmdData, c = d && d.explain && d.explain.commands[cmd];
  if (!c || !c.template) return;
  let b = xblock(['on', d.machine]);
  if (!b) { $('#cfg-on').insertAdjacentHTML('beforeend', onBlock(d.machine, EMPTY_LAYER, true)); b = xblock(['on', d.machine]); bsMode(); }
  subToggle(b, true);
  const f = b.querySelector(`.lf[data-lf="${cmd}"]`);
  if (f) f.classList.remove('off');
  const add = b.querySelector(`[data-lfadd="${cmd}"]`); if (add) add.hidden = true;
  const ta = b.querySelector(`[data-f="${cmd}"]`);
  if (ta.value.trim() && !confirm(`on ${tT(d.machine)} has a ${cmd} command already: replace it?`)) return;
  ta.value = c.template;
  ta.dispatchEvent(new Event('input', {bubbles: true}));
  app.cfgDirty = true;
  xgoto(['on', d.machine]);
  toast(`The generated ${cmd} command is now in “on ${tT(d.machine)}”: change it there (Save to keep it)`, 6000);
}
// The Commands drawer closed (✕, Escape)
export function closeCmd() { cmdOpen = false; toggleCmdPanel(); }
export function wireCommands() {
  for (const evn of ['input', 'change']) document.addEventListener(evn, ev => {
    if (ev.target.id === 'cmd-target' || ev.target.id === 'cph-target') { [cmdWant.machine, cmdWant.variant] = JSON.parse(ev.target.value); return cmdRefresh(); }
    if ((cmdOpen || $('#cfg-ph')) && ev.target.closest('#cfg-editor') && !ev.target.closest('#cmdpanel, #cfg-ph')) cmdLater();
    if (ev.target.closest('#cfg-editor [data-cpanel]')) cfgFlowsRender();
  });
  document.addEventListener('click', ev => {
    const t = ev.target;
    if (t.closest('[data-cmd-open]')) { cmdOpen = !cmdOpen; toggleCmdPanel(); return; }
    if (t.closest('[data-cmd-close]')) return closeCmd();
    const xp = !t.closest('[data-jenv], [data-jblk], .jfile') && t.closest('.xpl [data-xph]');  // (a caret in it, or the file it opened: theirs only)
    if (xp) {  // (a placeholder in a command: its row under Placeholders, highlighted)
      const row = [...xp.closest('.xpl').querySelectorAll('tr[data-xphrow]')].find(r => r.dataset.xphrow === xp.dataset.xph);
      if (row) { row.scrollIntoView({behavior: 'smooth', block: 'center'}); row.classList.remove('xhl'); void row.offsetWidth; row.classList.add('xhl'); }
      return;
    }
    if (t.closest('[data-xenv]')) { const e = t.closest('.xpl').querySelector('#x-env'); if (e) e.scrollIntoView({behavior: 'smooth', block: 'start'}); return; }
    const r = t.closest('[data-xref]');
    if (r) { ev.preventDefault(); return xgoto(JSON.parse(r.dataset.xref)); }
    const cu = t.closest('[data-xcustom]');
    if (cu) return xcustomise(cu.dataset.xcustom);
  });

  document.addEventListener('click', ev => {
    const row = ev.target.closest('.sub.coll > .row');
    if (!row || (ev.target.closest('input, button, select, label, textarea') && !ev.target.closest('[data-subtog]'))) return;
    const sub = row.parentElement;
    subToggle(sub, sub.classList.contains('closed'));
  });
}
