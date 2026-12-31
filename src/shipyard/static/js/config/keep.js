// What is typed in the editor between a Save and the editor drawn anew with what was saved: kept, not saved yet, as a
// study's form does. The steps (or the TOML) changed since are taken over as they are: their blocks, the caret, the undo
const editorParts = ed => new Map([...ed.querySelectorAll('[data-cpanel]')].filter(p => p.dataset.cpanel !== 'summary').map(p => [p.dataset.cpanel, p])
  .concat([...ed.querySelectorAll('#cfg-raw')].map(r => ['raw', r.closest('.ced') || r])));
const noteOf = ed => { const n = ed.querySelector('#cfg-note'); return n ? n.value : ''; };
// a part as it is, also what is no setting yet (a name missing, a row just added)
const asTyped = p => JSON.stringify([...p.querySelectorAll('input, textarea, select')].map(e => e.type === 'checkbox' || e.type === 'radio' ? e.checked : e.value));
// The editor as a Save takes it: {ed, parts (each part's values), names (its blocks' names: element → name), note}
export const keepOf = ed => ({ed, note: noteOf(ed), parts: new Map([...editorParts(ed)].map(([k, p]) => [k, asTyped(p)])),
  names: new Map([...ed.querySelectorAll('[data-key][data-orig]')].map(k => [k, k.value.trim()]))});
const typedIn = k => [...editorParts(k.ed)].filter(([n, p]) => asTyped(p) !== k.parts.get(n)).map(([n]) => n);
export const typedSince = k => typedIn(k).length > 0;
// ed, the editor drawn anew as saved (in k.ed's place): the parts typed in since in it; whether any.
// The names of their blocks as saved: renamed from now on is renamed from those
export function keepTyped(ed, k) {
  const typed = typedIn(k), was = editorParts(k.ed), now = editorParts(ed);
  if (typed.includes('envs') !== typed.includes('runenvs')) typed.push(typed.includes('envs') ? 'runenvs' : 'envs');  // (an environment's two blocks share an id)
  for (const n of typed) {
    const p = was.get(n), q = now.get(n);
    if (!p || !q) continue;
    for (const [e, name] of k.names) if (p.contains(e)) { e.dataset.orig = name; const a = e.closest('.sub').querySelector('[data-adopt]'); if (a) a.closest('label').remove(); }
    if (n === 'envs') p.querySelector('#cfg-envs').dataset.had = q.querySelector('#cfg-envs').dataset.had;
    const t = /^(machine|code)$/.test(n) && p.querySelector('input[data-f="title"]');
    if (t) t.placeholder = q.querySelector('input[data-f="title"]').placeholder;  // (one just added: its id)
    p.hidden = q.hidden;
    q.replaceWith(p);
  }
  const note = noteOf(k.ed), n = ed.querySelector('#cfg-note');
  if (n && note !== k.note) n.value = note;
  return typed.length > 0;
}
