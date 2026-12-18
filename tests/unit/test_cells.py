"""What the page chose on Runs, done to exactly those (runs/submit.py, runs/never.py): Run… and Try… of the chosen cells
submit those points on those machines only, not the points × machines rectangle around them; Never run… of many cells
drafts a rule per machine (nodes in [32, 64] where one value differs, else or), checked as typed (each alone, together,
how many of the chosen), saved in one version. The fixture: test_never's (study 1's shape: two environments, 4 points,
kind/w in one run)."""

import tomllib
import unittest

from tests.unit.test_never import A100, CPU, P1, P32, P64, NeverCase
from tests.unit.test_refused import QOS

from shipyard.studies import SUBMIT_FAILED, never_when_of

P2 = "nodes=1x1x1x2_size=64x64x64x128"
SIZE = 'size == "64x64x64x128"'


class WhenOfTest(unittest.TestCase):
  def test_drafted(self):
    """One point: its values; points differing in one value: the others == and that one in [its values], in the plan's order;
    in more, or a value one has not: each point's, or'ed (in parentheses where it has several)."""
    a, b, c = ({"nodes": 32, "size": "64x64x64x128"}, ["nodes", "size"]), ({"nodes": 64, "size": "64x64x64x128"}, ["nodes", "size"]), ({"nodes": 64, "size": "8x8"}, ["nodes", "size"])
    self.assertEqual(never_when_of([a]), f"nodes == 32 and {SIZE}")
    self.assertEqual(never_when_of([b, a]), f"nodes in [64, 32] and {SIZE}")
    self.assertEqual(never_when_of([a, b, b]), f"nodes in [32, 64] and {SIZE}")
    self.assertEqual(never_when_of([a, c]), f'(nodes == 32 and {SIZE}) or (nodes == 64 and size == "8x8")')
    self.assertEqual(never_when_of([({"n": 1}, ["n"]), ({"n": 2, "m": "x"}, ["n", "m"])]), 'n == 1 or (n == 2 and m == "x")')
    self.assertEqual(never_when_of([({"mode": "a b"}, ["mode"]), ({"mode": "c"}, ["mode"])]), 'mode in ["a b", "c"]')


class CellsTest(NeverCase):
  def test_run_of_the_cells(self):
    """Run… (fill, more of each) and Try… of cells on two machines and points: those only, not cpu's 32 nor a100's 1."""
    self.kronos()
    cells = {(CPU, P1), (A100, P32)}
    for mode in ("fill", "again", "try"):
      with self.subTest(mode=mode):
        new, left = self.fill(mode, cells=cells, **({"batch": {"runs": 1, "warmup": 0}} if mode == "again" else {}))
        self.assertEqual(self.slots(new), sorted(cells))
        self.assertEqual(left, [])
    new, _ = self.fill("fill", only=[P1, P32], on=[CPU, A100])
    self.assertEqual(len(self.slots(new)), 4)  # (the rectangle: what it was)

  def test_submitted(self):
    """Submitted: one batch of exactly those (a Try needs no points nor machines then); one never run: left out, said; a
    cell the study has not: refused, nothing in; none: refused."""
    self.kronos(tail=f'\n[[never]]\nmachine = "{A100}"\nwhen = "nodes >= 32"\n')
    r = self.y.submit_study(self.name, "try", cells=[[CPU, P2], [A100, P1], [A100, P64]])
    self.assertEqual((r["runs"], r["never"]), (2, 1))
    self.assertEqual(sorted((x["target"], x["slug"]) for x in self.rows()), sorted([(CPU, P2), (A100, P1)]))
    self.assertEqual({x["batch"] for x in self.rows()}, {r["batch"]})
    self.assertEqual(self.y.one("SELECT kind FROM batches WHERE id=?", (r["batch"],))["kind"], "try")
    r = self.y.submit_study(self.name, "fill", cells=[[CPU, P32]])
    self.assertEqual(r["runs"], 1)
    self.assertEqual(sorted(x["slug"] for x in self.rows() if x["batch"] == r["batch"]), [P32])
    n = len(self.rows())
    for cells, said in (([[CPU, "nodes=3"]], f"no point nodes=3 on {CPU}"), ([["local%nope", P1]], f"no point {P1} on local%nope"), ([], "choose the cells"), ([[CPU]], r"cells: \[\[target, point\]\]")):
      with self.subTest(cells=cells), self.assertRaisesRegex(ValueError, said):
        self.y.submit_study(self.name, "fill", cells=cells)
    self.assertEqual(len(self.rows()), n)


class ManyNeverTest(NeverCase):
  def test_drafts(self):
    """A rule per machine, in the plan's order: a100's 32 and 64 nodes as one (in [32, 64], sbatch's why of a run of them it
    refused), cpu's 1; each catches its chosen only, together all of them."""
    self.kronos()
    a = self.run_(P32, state=SUBMIT_FAILED, error=QOS, target=A100, job=None)
    done = self.run_(P1, target=CPU)
    cells = [[A100, P64], [CPU, P1], [A100, P32]]
    rules = self.y.never_drafts(self.name, cells, [a, done])
    self.assertEqual(rules, [{"machine": CPU, "when": f"nodes == 1 and {SIZE}", "why": ""},
                             {"machine": A100, "when": f"nodes in [32, 64] and {SIZE}", "why": "QOSMaxNodePerJobLimit"}])
    dry = self.y.add_nevers(self.name, rules, dry=True, cells=cells)
    self.assertEqual((dry["catches"], dry["of"], dry["chosen"], dry["some"]), (3, 8, 3, 0))
    self.assertEqual([x["catches"] for x in dry["each"]], [1, 2])
    self.assertEqual(sorted(dry["each"][1]["points"]), sorted([f"{A100} {P32}", f"{A100} {P64}"]))
    wide = [rules[0], {**rules[1], "when": "nodes >= 16"}]
    self.assertEqual(self.y.add_nevers(self.name, wide, dry=True, cells=cells)["catches"], 3)  # (16 is none of the points)
    with self.assertRaisesRegex(ValueError, f"no point nodes=3 on {CPU}"):
      self.y.never_drafts(self.name, [[CPU, "nodes=3"]])

  def test_wrong_one(self):
    """A rule that does not read: which of them (at), what is wrong; nothing written."""
    self.kronos(tail=f'\n[[never]]\nmachine = "{CPU}"\nwhen = "nodes > 100"\n')
    f = self.y.study_entry(self.name)[0]
    was = f.read_text()
    x = self.y.add_nevers(self.name, [{"machine": CPU, "when": "nodes == 1"}, {"machine": A100, "when": "nodez > 1"}], dry=True)
    self.assertEqual((x["at"], x["error"][:6]), (1, "when ="))
    self.assertEqual(self.y.add_nevers(self.name, [{"why": "x"}], dry=True)["at"], 0)
    with self.assertRaisesRegex(ValueError, "nodez"):
      self.y.add_nevers(self.name, [{"machine": CPU, "when": "nodes == 1"}, {"machine": A100, "when": "nodez > 1"}])
    self.assertEqual(f.read_text(), was)

  def test_saved_in_one_version(self):
    """Saved: both appended to study.toml as it is, one version (never run); the runs there are stay; counts say them never run."""
    self.kronos()
    self.run_(P1, target=CPU)
    f = self.y.study_entry(self.name)[0]
    was, rows = f.read_text(), self.rows()
    versions = lambda: self.y.one("SELECT COUNT(*) AS n FROM versions WHERE kind='studies' AND name=?", (self.name,))["n"]
    n = versions()
    rules = self.y.never_drafts(self.name, [[A100, P32], [A100, P64], [CPU, P2]])
    out = self.y.add_nevers(self.name, rules)
    self.assertEqual(out["catches"], 3)
    self.assertEqual(out["base"], self.y.study_base(self.name))
    self.assertTrue(f.read_text().startswith(was + "\n[[never]]\n"))  # (as it is, then they)
    self.assertEqual(tomllib.loads(f.read_text())["never"], [{"machine": CPU, "when": f"nodes == 2 and {SIZE}"}, {"machine": A100, "when": f"nodes in [32, 64] and {SIZE}"}])
    self.assertEqual(self.y.history_last("studies", self.name)["origin"], "never run")
    self.assertEqual(versions(), n + 1)
    self.assertEqual(self.rows(), rows)
    self.assertEqual(self.counts(), {"completed": 1, "new": 4, "never run": 3})


if __name__ == "__main__":
  unittest.main()
