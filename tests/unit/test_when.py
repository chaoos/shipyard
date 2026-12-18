"""The condition of an output file (studies/when.py: when = "code == kronos and nodes > 10"): what it reads, how it
compares, what it says of what is wrong, and None where a name is not known of a run."""

import unittest

from tests.support import SRC  # noqa: F401  (src on the path)

from shipyard.studies import calc
from shipyard.studies.when import When, WhenError, run_res, when_env

KNOWN = {"code": ("code", {"Kronos LQCD": "kronos", "kronos": "kronos", "tmlqcd": "tmlqcd"}),
         "machine": ("machine", {"Daint": "daint", "daint": "daint", "beverin": "beverin"})}
NAMES = ["lattice", "P", "N", "solver", "nodes_grid"]
ENV = when_env({"lattice": "8x8x4x4", "P": 5, "code": "kronos", "solver": "cg", "nodes_grid": "2x2x1x1"}, variant="default", branch="main",
               target="daint%prgenv-gnu/25.07", res={"nodes": 16, "ntasks": 64}, repeat=2)


def holds(text, env=ENV):
  return When(text, NAMES, KNOWN).test(env)


class WhenTest(unittest.TestCase):
  def test_the_users_examples(self):
    for text, want in [("code=kronos", True), ("code = tmlqcd", False), ("nodes > 10", True), ("nodes > 16", False),
                       ("prod(lattice) == 256", False), ("prod(lattice) == 1024", True), ("P != 5", False), ("P != 4", True)]:
      with self.subTest(text=text):
        self.assertIs(holds(text), want)

  def test_and_or_not_and_their_order(self):
    for text, want in [("code == kronos and nodes > 10", True), ("code == tmlqcd or nodes > 10 and P == 4", False),
                       ("(code == tmlqcd or nodes > 10) and P == 5", True), ("not P == 5 or repeat == 2", True), ("not (P == 5 or repeat == 2)", False),
                       ("1 < nodes <= 16", True), ("1 < nodes < 16", False), ("8 >= P > 4", True)]:
      with self.subTest(text=text):
        self.assertIs(holds(text), want)

  def test_texts_and_quotes(self):
    for text, want in [('env == "prgenv-gnu/25.07"', True), ("env = 'prgenv-gnu/25.07'", True), ('solver == "a = b"', False),
                       ('solver != "cg"', False), ("solver == cg", True), ("cg == solver", True), ("target == 'daint%prgenv-gnu/25.07'", True),
                       ("branch == main", True), ("variant == default", True), ("{solver} == cg and {nodes} > 10", True)]:
      with self.subTest(text=text):
        self.assertIs(holds(text), want)

  def test_ids_or_titles(self):
    self.assertIs(holds("code == 'Kronos LQCD'"), True)
    self.assertIs(holds("code == 'kronos lqcd'"), True)  # (as the configuration finds them: case aside)
    self.assertIs(holds("machine in [Daint, beverin]"), True)
    with self.assertRaisesRegex(ValueError, r"code 'kronso' is not one of the study's \(kronos, tmlqcd\): renamed\?"):
      holds("code == kronso")
    with self.assertRaisesRegex(ValueError, "machine 'todi' is not one of the study's"):
      holds("machine == todi")

  def test_a_code_or_machine_not_there_lax(self):
    """lax (an output's condition): one not there (renamed in the configuration) is said, not raised; of no point then."""
    w = When("code == kronso and P == 5 or machine == todi", NAMES, KNOWN, "s: output file a: when", lax=True)
    self.assertEqual(w.gone, ["s: output file a: when = 'code == kronso and P == 5 or machine == todi': code 'kronso' is not one of the study's (kronos, tmlqcd): renamed?",
                              "s: output file a: when = 'code == kronso and P == 5 or machine == todi': machine 'todi' is not one of the study's (daint, beverin): renamed?"])
    self.assertIsNone(w.test(ENV))
    self.assertEqual(When("code == kronos", NAMES, KNOWN, lax=True).gone, [])
    with self.assertRaisesRegex(ValueError, "x: no name"):  # (what is wrong otherwise: as before)
      When("x > 1", NAMES, KNOWN, lax=True)

  def test_grids_and_lists(self):
    for text, want in [("lattice == 8x8x4x4", True), ("lattice == 8x8x8x8", False), ("lattice != 8x8x8x8", True), ("lattice[0] * 2 == 16", True),
                       ("nodes_grid == 2x2x1x1", True), ("P in [1, 5]", True), ("P in (1, 2)", False), ("P not in (1, 2)", True),
                       ("code in [kronos, 'tmlqcd']", True), ("lattice in [8x8x4x4, 4x4x4x4]", True), ("nodes / 32 < 1", True), ("sum(lattice) >= 24", True)]:
      with self.subTest(text=text):
        self.assertIs(holds(text), want)

  def test_numbers_as_numbers(self):
    env = when_env({"P": "5", "x": 2.0, "t": "1e3"})
    for text, want in [("P == 5", True), ("P == 5.0", True), ("P < 10", True), ("x == 2", True), ("P == '5'", True)]:
      with self.subTest(text=text):
        self.assertIs(When(text, ["P", "x", "t"]).test(env), want)
    self.assertIs(When("t > 999", ["t"]).test(env), True)

  def test_a_name_not_known_of_a_run(self):
    env = when_env({"P": 5}, code="kronos")
    for text, want in [("nodes > 10", None), ("nodes > 10 and P == 4", False), ("nodes > 10 or P == 5", True), ("not nodes > 10", None),
                       ("nodes > 10 and P == 5", None), ("branch == main", None), ("P in [nodes, 5]", True), ("P in [nodes, 4]", None)]:
      with self.subTest(text=text):
        self.assertIs(When(text, ["P"], KNOWN).test(env), want)

  def test_what_it_reads(self):
    self.assertEqual(When("code == kronos and prod(lattice) > nodes", NAMES).names, ["code", "lattice", "nodes"])

  def test_what_is_wrong(self):
    for text, why in [("nodes", "nodes is no yes or no"), ("P + 1", "is no yes or no"), ("", "a condition"),
                      ("code == kronso", "code 'kronso' is not one of the study's"), ("x > 1", "x: no name of a run's"),
                      ("env == prgenv-gnu/25.07", r'prgenv: no name .*in quotes \(env == "prgenv-gnu/25.07"\)'),
                      ("env == prgenv-gnu/25.07-6.3.3", r'invalid syntax .*in quotes'),
                      ("code < 3", "a text or a grid has no order"), ("lattice < 8x8x8x8", r"prod\(lattice\) < …"), ("P > 'a'", "no order"),
                      ("P in 4", "in: a list"), ("P is 5", "only = == != < > <= >="), ("solver == 'cg", "a text not ended"),
                      ("P == True", "only names, numbers"), ("P + kronos == 1", "kronos: no name"), ("(P == 1) == 2", "a yes or no where a value")]:
      with self.subTest(text=text), self.assertRaisesRegex(ValueError, why):
        When(text, NAMES, KNOWN, "s: output file big.h5: when")
    with self.assertRaisesRegex(ValueError, r"^s: output file big.h5: when = 'nodes': "):
      When("nodes", NAMES, KNOWN, "s: output file big.h5: when")

  def test_what_cannot_be_worked_out_at_a_point(self):
    for text, why in [("nodes / (P - 5) > 1", "division by zero"), ("lattice[7] == 1", "has 4 part"), ("lattice > 4", "compare numbers"),
                      ("solver * 2 == 4", "not a number")]:
      with self.subTest(text=text), self.assertRaisesRegex(WhenError, why):
        holds(text)

  def test_the_names_of_a_run(self):
    self.assertEqual(when_env({"nodes": 3, "a": None}, code="k", target="daint%gpu", res={"nodes": 4, "ntasks": "{x}"}, repeat=1),
                     {"code": "k", "target": "daint%gpu", "machine": "daint", "env": "gpu", "repeat": 1, "nodes": 3})  # (a value of the study wins)
    self.assertEqual(run_res({"res": {"nodes": 2, "ntasks": 8}, "sbatch": ["--nodes=9"]}), {"nodes": 2, "ntasks": 8})
    self.assertEqual(run_res({"sbatch": ["--nodes=4", "--ntasks-per-node=4"]}), {"nodes": 4, "ntasks": 16})  # (a run of before)
    self.assertEqual(run_res({"sbatch": ["--time=1:00:00"]}), {"nodes": 1})
    self.assertEqual(run_res({}), {})

  def test_calc_as_before(self):
    self.assertEqual(calc("prod(L) / 2", {"L": "4x4"}), 8)
    self.assertEqual(calc("L * 2x1", {"L": "4x4"}), [8, 4])
    with self.assertRaisesRegex(ValueError, "does not divide"):
      calc("5 / 2", {})
    self.assertEqual(calc("5 / 2", {}, exact=False), 2.5)
    with self.assertRaisesRegex(ValueError, "division by zero"):
      calc("1 // 0", {})


if __name__ == "__main__":
  unittest.main()
