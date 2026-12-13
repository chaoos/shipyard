// The page's shortcuts, in one registry: shortcut(spec, when, fn), spec '/', 'Escape' or 'Mod+s' (Mod: Ctrl or Cmd).
// A key goes to the first registered whose when() holds (its default prevented then). Not ours: a key handled
// already (defaultPrevented: #pt-text's own Ctrl+S, Escape on a toast), and any while a dialog is open (its own keys).
import {isTextEntry} from './paint.js';

const shortcuts = [];  // ({key, mod, when, fn}), in the order registered
export function shortcut(spec, when, fn) {
  const mod = spec.startsWith('Mod+'), key = mod ? spec.slice(4).toLowerCase() : spec;
  shortcuts.push({key, mod, when, fn});
}
// the focus where keys are text: a field, a textarea, a code editor
export const typing = () => isTextEntry(document.activeElement);
// in a code editor (Escape is its own there: then Tab leaves it)
export const inEditor = () => !!(document.activeElement && document.activeElement.matches('textarea.ced-ta, #pt-text'));
export function wireShortcuts() {  // (after wireCombo: an open list keeps its keys, stopImmediatePropagation)
  document.addEventListener('keydown', ev => {
    if (ev.defaultPrevented || ev.isComposing || ev.altKey || document.querySelector('dialog[open]')) return;
    const mod = ev.ctrlKey || ev.metaKey, key = mod ? ev.key.toLowerCase() : ev.key;
    if (mod && ev.shiftKey) return;
    const s = shortcuts.find(x => x.key === key && x.mod === mod && x.when());
    if (!s) return;
    ev.preventDefault();
    s.fn(ev);
  });
}
