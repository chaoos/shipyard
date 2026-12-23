// Why runs are outdated, and Accept as current: what changed since they ran, shown, and accepted by hand where it does not
// matter (a comment, an echo): of one run, or of the runs shown (a Try or Run, the points chosen), those of the same
// change together; undone
import {asBtn, esc, fmtWhen} from '../lib/util.js';
const COUNTS_TIP = 'it counts as the study is now; another change makes it outdated again';
// the badge of a run (id) whose change was accepted (a: {at, why}): click, what changed, and Undo
export const accBadge = (id, a) => `<span class="badge accepted oldb"${asBtn()} data-outdated="${id}" title="${esc(`Accepted as current ${fmtWhen(a.at)}, though: ${a.why.join('; ')}: ${COUNTS_TIP} (click: what changed, Undo)`)}">accepted</span>`;
