// The Runs tab as a list (runs/matrix.js: as a matrix): a row per point on a machine, grouped by point (its row: its tick, its
// values, how many of each state, ▾/▸ folding it, how many chosen in it then); a cell's columns: its tick, the machine, the
// state, the run, its Try or Run, how many count, when, what it does now (never run: why; to run: ~nh), its values, its
// others (opened below it, a row each, with why each is not shown). The same ticks and bar as the matrix's (runs/chosen.js,
// runs/cmdbar.js)
import {cellsIn} from './matrix.js';
// the cells of the list in its order ([target, point]), those of a folded point (folded: their points) left out
export const listCells = (rows, targets, folded = new Set()) => cellsIn(rows.filter(row => !folded.has(row.slug)), targets);
// the cells from a to b, both in, in the list's order (cells); a or b not there: b alone
export function listRange(cells, a, b) {
  const at = c => cells.findIndex(x => x[0] === c[0] && x[1] === c[1]), i = at(a), j = at(b);
  return i < 0 || j < 0 ? [b] : cells.slice(Math.min(i, j), Math.max(i, j) + 1);
}
