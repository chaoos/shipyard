// The code form's Commands drawer, its blocks (open, closed, scrolled to) and Customise
import {app} from '../app.js';
import {focusBack, focusIn} from '../lib/keys.js';
import {buildMsgT, tT} from '../lib/names.js';
import {paint} from '../lib/paint.js';
import {listReveal, motion} from '../lib/reveal.js';
import {toast} from '../lib/toast.js';
import {$, api, closeBtn, esc} from '../lib/util.js';
import {bsMode} from './buildsys.js';
import {draftFailing} from './draft.js';
import {gatherForm} from './editor.js';
import {explainHtml} from './explain.js';
import {EMPTY_LAYER, blockBuild, onBlock, subKey, subOpen, subSumSet} from './layers.js';
import {cfgFlowsRender, cfgGoStep, cfgPhRender} from './steps.js';
import {buildChange} from './summary.js';
// The code form's command panel: how the commands of one of its builds come about with the form as it is (not
// saved), updated as you type.
export let cmdOpen = false;
let cmdWant = {machine: null, variant: null}, cmdTimer = null, cmdSeq = 0;
let cmdHand = cmdWant, cmdFor = null, cmdSub = null;  // (the build chosen by hand last, also in the next code; the code cmdWant is of; the block last followed)
export function cmdPanelHtml() {
  return `<div id="cmdpanel"><div class="cmdgrip" title="drag: wider or narrower; double click: as it was"></div><div class="row"><b tabindex="-1">Commands</b><select id="cmd-target" title="the build shown">${(app.cmdData && app.cmdData.targets || []).map(([m, v]) =>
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
  paint(b, (d.error ? `<div class="err-inline">${esc(buildMsgT(d.error))}</div>` : '')
    + (d.explain ? explainHtml(d.explain, {code: app.cfgSel && app.cfgSel.name || '', form: app.cfgTab === 'form', target: d.machine}) : ''), {force: true});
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
  if (cmdFor !== app.cfgSel.name) { cmdFor = app.cfgSel.name; app.cmdPicked = false; cmdWant = {...cmdHand}; cmdSub = null; }  // (another code)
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
// The build shown follows the block (by, on, variant) the user opens or edits, unless one was chosen by hand; later: with
// the refresh that follows the typing
function cmdFollow(sub, later = false) {
  if (app.cmdPicked || !sub.matches('#cfg-by .sub, #cfg-on .sub, #cfg-variants .sub')) return;
  const d = app.cmdData || {}, m = (d.targets || []).some(t => t[0] === cmdWant.machine) ? cmdWant.machine : d.machine;  // (asked for, maybe not shown yet)
  const b = blockBuild(sub, {machine: m, variant: cmdWant.variant || d.variant || 'default'});
  if (!b || (b[0] === cmdWant.machine && b[1] === cmdWant.variant)) return;
  cmdWant = {machine: b[0], variant: b[1]};
  if (!later) cmdRefresh();
}
const cmdLater = () => { clearTimeout(cmdTimer); cmdTimer = setTimeout(cmdRefresh, 500); };
// The command panel opens or closes without losing what is being typed: the editor keeps its fields.
function toggleCmdPanel() {
  const ed = $('#cfg-editor .editor');
  if (!ed) return;
  ed.classList.toggle('withcmd', cmdOpen);
  const p = $('#cmdpanel');
  if (cmdOpen && !p) { ed.insertAdjacentHTML('beforeend', cmdPanelHtml()); app.cmdData = null; cmdRefresh(); }
  if (!cmdOpen && p) {
    const list = $('#cfg-list'), away = !list.offsetParent;
    p.remove(); if (away) listReveal(list);  // (there again: the one chosen in sight)
  }
  const b = ed.querySelector('[data-cmd-open]'); if (b) b.classList.toggle('on', cmdOpen);
}
export function subToggle(sub, open) {
  if (open === !sub.classList.contains('closed')) return;
  if (!open) subSumSet(sub);  // (its line: what it says now)
  sub.classList.toggle('closed', !open);
  sub.querySelector(':scope > .row [data-subtog]').setAttribute('aria-expanded', open);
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
  el.scrollIntoView({behavior: motion(), block: 'start'});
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
// The drawer's width (--cmdw), dragged at its left edge: kept for the next time (no w: as it was)
const CMDW_KEY = 'shipyard.cmdw';
function cmdWidth(w, keep) {
  const s = document.documentElement.style;
  if (w) s.setProperty('--cmdw', w + 'px'); else s.removeProperty('--cmdw');
  if (keep) try { w ? localStorage.setItem(CMDW_KEY, w) : localStorage.removeItem(CMDW_KEY); } catch { }
}
function wireCmdGrip() {
  try { cmdWidth(parseInt(localStorage.getItem(CMDW_KEY), 10) || 0); } catch { }
  let drag = null;  // (from where: the pointer, the width; w: as dragged)
  document.addEventListener('pointerdown', ev => {
    if (ev.button || !ev.target.closest('.cmdgrip')) return;
    ev.preventDefault(); ev.target.setPointerCapture(ev.pointerId);  // (no text chosen; also over what is beside it)
    drag = {x: ev.clientX, from: $('#cmdpanel').offsetWidth, w: 0};
  });
  document.addEventListener('pointermove', ev => {
    const dx = drag ? drag.x - ev.clientX : 0;
    if (drag && (drag.w || Math.abs(dx) > 2)) cmdWidth(drag.w = Math.round(Math.max(320, Math.min(innerWidth * .7, drag.from + dx))));  // (a click: no drag)
  });
  for (const evn of ['pointerup', 'pointercancel']) document.addEventListener(evn, () => { if (drag && drag.w) cmdWidth(drag.w, true); drag = null; });
  document.addEventListener('dblclick', ev => { if (ev.target.closest('.cmdgrip')) cmdWidth(0, true); });
}
// The Commands drawer closed (✕, Escape)
export function closeCmd() { cmdOpen = false; toggleCmdPanel(); focusBack('cmdpanel', '#cfg-editor [data-cmd-open]'); }
export function wireCommands() {
  wireCmdGrip();
  for (const evn of ['input', 'change']) document.addEventListener(evn, ev => {
    if (ev.target.id === 'cmd-target' || ev.target.id === 'cph-target') {
      const [machine, variant] = JSON.parse(ev.target.value);
      cmdWant = {machine, variant}; cmdHand = cmdWant; app.cmdPicked = true;
      return cmdRefresh();
    }
    if (ev.target.matches('#cfg-editor .sub > .row :is([data-key], [data-key2])')) cmdFollow(ev.target.closest('.sub'), true);  // (what it is for, changed: a new one's too)
    if ((cmdOpen || $('#cfg-ph')) && ev.target.closest('#cfg-editor') && !ev.target.closest('#cmdpanel, #cfg-ph')) cmdLater();
    if (ev.target.closest('#cfg-editor [data-cpanel]')) cfgFlowsRender();
  });
  document.addEventListener('click', ev => {
    const t = ev.target;
    const op = t.closest('[data-cmd-open]');
    if (op) { if (cmdOpen) return closeCmd(); cmdOpen = true; toggleCmdPanel(); return focusIn($('#cmdpanel'), {opener: op}); }
    if (t.closest('[data-cmd-close]')) return closeCmd();
    const xp = !t.closest('[data-jenv], [data-jblk], .jfile') && t.closest('.xpl [data-xph]');  // (a caret in it, or the file it opened: theirs only)
    if (xp) {  // (a placeholder in a command: its row under Placeholders, highlighted)
      const row = [...xp.closest('.xpl').querySelectorAll('tr[data-xphrow]')].find(r => r.dataset.xphrow === xp.dataset.xph);
      if (row) { row.scrollIntoView({behavior: motion(), block: 'center'}); row.classList.remove('xhl'); void row.offsetWidth; row.classList.add('xhl'); }
      return;
    }
    if (t.closest('[data-xenv]')) { const e = t.closest('.xpl').querySelector('#x-env'); if (e) e.scrollIntoView({behavior: motion(), block: 'start'}); return; }
    const r = t.closest('[data-xref]');
    if (r) { ev.preventDefault(); return xgoto(JSON.parse(r.dataset.xref)); }
    const cu = t.closest('[data-xcustom]');
    if (cu) return xcustomise(cu.dataset.xcustom);
  });

  document.addEventListener('click', ev => {
    const row = ev.target.closest('.sub.coll > .row');
    if (!row || (ev.target.closest('input, button, select, label, textarea') && !ev.target.closest('[data-subtog]'))) return;
    const sub = row.parentElement, open = sub.classList.contains('closed');
    subToggle(sub, open);
    if (open) { cmdSub = sub; cmdFollow(sub); }  // (not in subToggle: the marks open blocks too)
  });
  document.addEventListener('focusin', ev => {  // (once per block, until another is opened or has the focus)
    const sub = ev.target.closest('#cfg-editor .sub');
    if (sub === cmdSub || ev.target.closest('[data-cfg-rm], [data-subtog]')) return;  // (its ▸: once it opens it, above)
    cmdSub = sub;
    if (sub) cmdFollow(sub);
  });
}
