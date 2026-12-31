// Copy…: a new study of this one's settings as saved (study.toml and the files it names) and its pinned commits, nothing
// else: its title, id and location asked; the copy's Settings then. Changes not saved asked first: Save first, or Copy the
// saved version, what is typed staying (the copy is not opened then: leaving would discard it)
import {app} from '../app.js';
import {formDirty} from '../form/read.js';
import {buildT} from '../lib/names.js';
import {toast} from '../lib/toast.js';
import {api, esc, shPath} from '../lib/util.js';
import {fieldRow, openDialog} from '../lib/widgets.js';
import {go} from '../nav.js';
import {plotsDirty} from '../plot/data.js';
import {savePlots} from '../plot/tab.js';
import {postDirty, savePost} from './post.js';
import {loadRun, saveSettings, studyTitle} from './study.js';
const unsaved = () => [formDirty() && 'Settings', postDirty() && 'Post-process', plotsDirty() && 'Plot'].filter(Boolean);
const namesList = (xs, n = 8) => esc(xs.slice(0, n).join(', ')) + (xs.length > n ? ` <span class="meta">+${xs.length - n} more</span>` : '');
// what is copied and what not, of what GET …/copy said (lk)
function saidHtml(lk) {
  const files = lk.files.slice(1), pins = Object.entries(lk.pins || {}), v = lk.version ? `v${lk.version}` : 'it as saved';
  return `<p>Copies the settings of ${v}: ${esc(lk.files[0] || 'study.toml')}${files.length ? ` and the files it names (${namesList(files)})` : ''}${pins.length
    ? `, and its pinned commits (${pins.map(([k, sha]) => `${esc(buildT(k))} <span class="mono">${esc(String(sha).slice(0, 12))}</span>`).join(', ')})` : ''}.
    No runs, Tries, results, history or data on the machines.</p>`
    + lk.absent.map(x => `<p class="meta">Not copied: <code>${esc(x.name)}</code>, ${esc(x.why)}.</p>`).join('')
    + lk.selections.map(x => `<p class="meta">The plot${x.plots.length > 1 ? 's' : ''} ${esc(x.plots.join(', '))} use${x.plots.length > 1 ? '' : 's'} the saved selection <b>${esc(x.name)}</b>: not copied, ${x.plots.length > 1 ? 'they take' : 'it takes'} the current runs.</p>`).join('');
}
function openCopy(name) {
  let lk = null, idTyped = false, titleTyped = false, busy = false;
  const dl = openDialog(`<form method="dialog"><h4>Copy study “${esc(studyTitle())}” (${esc(name)})</h4>
    <div data-cdirty></div>
    <div class="fields" style="grid-template-columns:max-content minmax(0,1fr);margin:0 0 12px">
      ${fieldRow('Title', '<input type="text" data-ctitle value="" placeholder="loading…" disabled>')}
      ${fieldRow('Id', '<input type="text" data-cid class="mono" value="" placeholder="loading…" spellcheck="false" autocomplete="off" disabled style="width:12em">', '<div class="hint">its directory, its runs, its paths on the machines, the CLI: the next free one, or another</div><div class="verr" data-ciderr hidden></div>')}
      ${fieldRow('Location', '<span data-cloc class="meta pulse">loading…</span>')}
    </div>
    <div data-csaid><p class="meta pulse">loading…</p></div>
    <div class="banner err" data-cerr style="margin:8px 0 0" hidden></div>
    <div class="row" data-cbtns style="justify-content:flex-end;margin-top:12px"></div></form>`, {id: 'copy-dlg'});
  const at = s => dl.querySelector(s);
  const btns = () => {  // (with changes not saved: Save first, Copy the saved one; else Copy)
    const ch = unsaved(), v = lk && lk.version ? ` v${lk.version}` : '', off = !lk || !!lk.error || busy ? 'disabled' : '';
    at('[data-cdirty]').innerHTML = ch.length ? `<div class="banner warn" style="margin:0 0 10px">This study has changes not saved (${esc(ch.join(', '))}). <b>Save first</b> saves them, then copies it; <b>Copy saved${esc(v)}</b> copies it as saved, the changes stay here, not saved.</div>` : '';
    at('[data-cbtns]').innerHTML = `<button value="no">Cancel</button>${ch.length
      ? `<button data-cgo="saved" ${off} title="The study as saved${esc(v)}, without the changes: they stay here, not saved, and the copy is not opened">Copy saved${esc(v)}</button><button class="primary${busy ? ' busy' : ''}" data-cgo="save" ${off} title="Save the changes (as Save does), then copy the study as saved then and open the copy">Save first</button>`
      : `<button class="primary${busy ? ' busy' : ''}" data-cgo="copy" ${off}>Copy</button>`}`;
  };
  const say = (msg = '') => {  // (an id refused: under the field; else above the buttons)
    const onId = /^id /.test(msg);
    at('[data-ciderr]').hidden = !onId; at('[data-ciderr]').textContent = onId ? msg : '';
    at('[data-cerr]').hidden = !msg || onId; at('[data-cerr]').textContent = onId ? '' : msg;
  };
  btns();
  api(`/api/study/${encodeURIComponent(name)}/copy`).then(r => {
    if (!dl.isConnected) return;
    lk = r;
    const t = at('[data-ctitle]'), id = at('[data-cid]'), locs = r.locations || [], own = locs.find(l => l.pattern === r.location) || locs[0];
    t.value = r.title || ''; t.placeholder = ''; id.value = own ? own.id : ''; id.placeholder = '';
    t.disabled = id.disabled = !!r.error;
    at('[data-cloc]').outerHTML = locs.length > 1 ? `<select data-cloc style="width:auto">${locs.map(l => `<option value="${esc(l.pattern)}" ${l === own ? 'selected' : ''}>${esc(shPath(l.dir))}/</option>`).join('')}</select>`
      : `<span data-cloc class="mono">${own ? esc(shPath(own.dir)) + '/' : '–'}</span>`;
    at('[data-csaid]').innerHTML = r.error ? '' : saidHtml(r);
    say(r.error || '');
    btns();
    if (!r.error) t.focus();
  }).catch(e => { if (dl.isConnected) { at('[data-csaid]').innerHTML = ''; say(e.message); } });
  const copy = async how => {
    if (!lk || lk.error || busy) return;
    busy = true; say(); btns();
    if (how === 'save') {
      const ok = await saveAll();
      if (!ok || !dl.isConnected) { busy = false; if (dl.isConnected) dl.close(); return; }  // (what failed: said where Save says it)
    }
    const loc = at('[data-cloc]'), title = how === 'save' && !titleTyped ? '' : at('[data-ctitle]').value.trim();  // (saved first: of its title then)
    let r;
    try { r = await api(`/api/study/${encodeURIComponent(name)}/copy`, {id: at('[data-cid]').value.trim(), title, location: loc.value ?? lk.location}); }
    catch (e) { busy = false; if (dl.isConnected) { btns(); say(e.message); (/^id /.test(e.message) ? at('[data-cid]') : at('[data-cgo]')).focus(); } return; }
    busy = false;
    if (dl.isConnected) dl.close();
    const anew = r.notes.filter(n => /^study\.toml/.test(n));  // (the rest the dialog said)
    if (unsaved().length) {  // (Copy saved: what is typed stays, so does the page)
      toast(`Copied to ${r.name}${anew.length ? ': ' + anew.join('; ') : ''}`, {ms: 10000, action: {label: 'Open', fn: () => go({view: 'runs', study: r.name, tab: 'settings'})}});
      return loadRun(true);
    }
    toast(`Copied to ${r.name}: its settings${anew.length ? '; ' + anew.join('; ') : ''}`);
    go({view: 'runs', study: r.name, tab: 'settings'});
  };
  dl.addEventListener('click', ev => {
    const b = ev.target.closest('[data-cgo]');
    if (b) { ev.preventDefault(); copy(b.dataset.cgo); }
  });
  dl.addEventListener('input', ev => {
    if (ev.target.matches('[data-cid]')) { idTyped = true; say(); }
    if (ev.target.matches('[data-ctitle]')) titleTyped = true;
  });
  dl.addEventListener('change', ev => {  // (another location: its next id, unless one was typed)
    if (!ev.target.matches('select[data-cloc]') || idTyped || !lk) return;
    const l = lk.locations.find(x => x.pattern === ev.target.value);
    if (l) at('[data-cid]').value = l.id;
  });
  dl.addEventListener('keydown', ev => {  // (Enter in a field: the primary button's)
    if (ev.key !== 'Enter' || !ev.target.matches('input')) return;
    ev.preventDefault();
    const b = at('[data-cgo].primary');
    if (b && !b.disabled) copy(b.dataset.cgo);
  });
}
// Save first: the changes of each part saved as its Save would; false: one failed (said where its Save says it)
async function saveAll() {
  if (formDirty() && !(await saveSettings())) return false;
  if (postDirty() && !(await savePost())) return false;
  if (plotsDirty() && !(await savePlots())) return false;
  return true;
}
export function wireStudyCopy() {
  document.addEventListener('click', ev => {
    const b = ev.target.closest && ev.target.closest('[data-scopy]');
    if (b && app.runSel && !app.runNew) { ev.preventDefault(); openCopy(app.runSel); }
  });
}
