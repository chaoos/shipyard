"""What a study's Overview says, worked out (runs/glance.js, in node): its machines by short names, which of Needs
attention's items are its own, its Tries and Runs under way and as they are now, its builds and Verify in numbers, since you
last looked of its log."""

import json
import unittest

from tests import support  # noqa: F401  (src on the path)
from tests.jsrun import need_node, run_js

BEV = ["beverin%gpu/mi300/prgenv-gnu/25.07:v12", "beverin%gpu/mi200/prgenv-gnu/25.07:v12", "beverin%cpu/mi300/prgenv-gnu/25.07:v12"]
JUR = ["jureca%a100/st26_gcc-14-3_cuda-13_ompi", "jureca%epyc7742/st26_gcc-14-3_ompi"]


def run(state, rid, batch, target="local%default", **kw):
  return {"target": target, "run": {"id": rid, "state": state, "batch": batch, **kw}}


class OverviewFactsTest(unittest.TestCase):
  def setUp(self):
    need_node(self)

  def js(self, expr):
    return run_js("runs/glance.js", expr)

  def test_target_short(self):
    """The fewest leading '/'-parts that tell a machine's environments apart, per machine; one alone: its first; none: ''."""
    got = self.js(f"m.targetShort({json.dumps(BEV + JUR + ['daint%hopper/linalg-complex/25.10:v1', 'local'])})")
    self.assertEqual(got, {BEV[0]: "gpu/mi300", BEV[1]: "gpu/mi200", BEV[2]: "cpu/mi300", JUR[0]: "a100", JUR[1]: "epyc7742",
                           "daint%hopper/linalg-complex/25.10:v1": "hopper", "local": ""})
    self.assertEqual(self.js("m.targetShort(['m%a/x', 'm%a/y/z', 'm%a/y/w'])"), {"m%a/x": "a/x", "m%a/y/z": "a/y/z", "m%a/y/w": "a/y/w"})

  def test_attention_of_the_study(self):
    """Its own items; a build of its codes on its machines; of the builds done those of it (its text of them); a machine with
    its runs under way (not known: any of its); not another study's, another code's, a machine's test."""
    of = lambda **k: {"study": [], "machine": [], "code": [], **k}
    items = [
      {"item": "batch:3", "kind": "failed", "of": of(study=["s"]), "text": "Try #3: 1 run failed"},
      {"item": "batch:4", "kind": "done", "of": of(study=["t"]), "text": "Run #4 done"},
      {"item": "build:7", "kind": "build", "of": of(code=["kronos"], machine=["beverin"]), "text": "build 7 failed"},
      {"item": "build:8", "kind": "build", "of": of(code=["quda"], machine=["beverin"]), "text": "build 8 failed"},
      {"item": "builds", "kind": "builds", "of": of(), "text": "3 builds finished", "builds": [
        {"id": 1, "code": "kronos", "machine": BEV[0]}, {"id": 2, "code": "kronos", "machine": "qbig%gpu"}, {"id": 5, "code": "kronos", "machine": JUR[1]}]},
      {"item": "machine:jureca", "kind": "machine", "machine": "jureca", "of": of(machine=["jureca"]), "text": "disconnected, 36 runs under way there"},
      {"item": "machine:qbig", "kind": "machine", "machine": "qbig", "of": of(machine=["qbig"]), "text": "disconnected"},
      {"item": "test:beverin", "kind": "test", "machine": "beverin", "of": of(machine=["beverin"]), "text": "its test failed"},
      {"item": "outdated:s", "kind": "outdated", "of": of(study=["s"]), "text": "2 outdated data points"}]
    study = {"codes": ["kronos"], "targets": BEV + JUR}
    pick = lambda going: self.js(f"m.attnOfStudy({json.dumps(items)}, 's', {{...{json.dumps(study)}, going: {going}}}).map(x => [x.item, x.text, (x.builds || []).map(b => b.id)])")
    self.assertEqual(pick("null"), [["batch:3", "Try #3: 1 run failed", []], ["build:7", "build 7 failed", []], ["builds", "2 builds finished", [1, 5]],
                                    ["machine:jureca", "disconnected, 36 runs under way there", []], ["outdated:s", "2 outdated data points", []]])
    self.assertEqual([x[0] for x in pick("new Map([['beverin', 2]])")], ["batch:3", "build:7", "builds", "outdated:s"])  # (none of its runs under way on jureca)
    self.assertIn(["machine:jureca", "disconnected, 36 runs under way there (20 of them its own)", []], pick("new Map([['jureca', 20]])"))  # (of all studies: its own said)
    self.assertIn(["machine:jureca", "disconnected, 36 runs under way there", []], pick("new Map([['jureca', 36]])"))
    self.assertEqual(self.js(f"m.attnOfStudy({json.dumps(items[4:5])}, 's', {{codes: ['quda'], targets: ['local'], going: null}})"), [])

  def test_under_way(self):
    """Each Try and Run with a run under way, the newest first, how far (a run of two points once), Slurm's first start of those
    pending; the runs under way in none: of before; a Try that ended: not there."""
    d = {"batches": [{"id": 9, "kind": "try"}, {"id": 7, "kind": "run"}, {"id": 5, "kind": "try"}],
         "runs": [run("completed", 1, 7, BEV[0]), run("running", 2, 7, BEV[1]), run("pending", 3, 7, JUR[0], est_start="2026-12-19T07:06:00"),
                  run("pending", 4, 7, JUR[1], est_start="2026-12-19T06:00:00"), run("pending", 4, 7, JUR[1], est_start="2026-12-19T06:00:00"),
                  run("failed", 5, 7, BEV[0]), run("submitting", 6, 9), run("completed", 8, 5), run("pending", 10, None, est_start="N/A"),
                  run("completed", 11, None), {"target": "local%default", "slug": "n=1"}],
         "gone": [run("waiting", 12, 9)]}
    self.assertEqual(self.js(f"m.underWayOf({json.dumps(d)})"), [
      {"id": 9, "kind": "try", "n": 2, "ended": 0, "running": 0, "pending": 0, "waiting": 2, "est": None, "targets": ["local%default"]},
      {"id": 7, "kind": "run", "n": 5, "ended": 2, "running": 1, "pending": 2, "waiting": 0, "est": "2026-12-19T06:00:00", "targets": [BEV[0], BEV[1], JUR[0], JUR[1]]},
      {"id": None, "kind": None, "n": 1, "ended": 0, "running": 0, "pending": 1, "waiting": 0, "est": None, "targets": ["local%default"]}])
    self.assertEqual(self.js(f"m.batchNow({json.dumps(d)}, 7)"), {"n": 5, "targets": [BEV[0], BEV[1], JUR[0], JUR[1]], "counts": {"completed": 1, "running": 1, "pending": 2, "failed": 1}})
    self.assertEqual(self.js(f"[...m.goingOn({json.dumps(d)})].sort()"), [["beverin", 1], ["jureca", 2], ["local", 3]])  # (run 4, of two points: once)
    self.assertEqual(self.js("m.underWayOf({runs: [], batches: []})"), [])

  def test_builds_and_verify_in_numbers(self):
    bs = [{"state": "up to date"}, {"state": "up to date", "active": [3]}, {"state": "queued"}, {"state": "failed"}, {"state": "lost"},
          {"state": "error"}, {"state": "stale", "error": "no such variant"}, {"state": "stale"}, {"state": "never built"}]
    self.assertEqual(self.js(f"m.buildsSaid({json.dumps(bs)})"), {"n": 9, "building": 2, "failed": 2, "error": 2, "stale": 2, "ok": 1})
    us = [{"state": "verified"}, {"state": "verified", "offline": True}, {"state": "failed"}, {"state": "outdated"}, {"state": "not verified"}]
    self.assertEqual(self.js(f"m.verifySaid({json.dumps(us)})"), {"n": 5, "verified": 2, "failed": 1, "outdated": 1, "not": 1, "offline": 1})

  def test_since_you_last_looked(self):
    """Of its log, newest first, seen up to an id: those after it above (new: not yours), a few seen before under the line; none
    seen yet: all above; all seen: none above."""
    ev = lambda i, who="shipyard": {"id": i, "who": who}
    log = [ev(9), ev(8, "you"), ev(7, "outside"), ev(5), ev(4, "you"), ev(3), ev(2), ev(1)]
    ids = lambda x: {k: [e["id"] for e in v] if isinstance(v, list) else v for k, v in x.items()}
    since = lambda upto, *more: ids(self.js(f"m.sinceOf({json.dumps(log)}, {upto}{''.join(', ' + str(x) for x in more)})"))
    self.assertEqual(since(6), {"above": [9, 8, 7], "fresh": 2, "before": [5, 4, 3]})
    self.assertEqual(since(5, 2), {"above": [9, 8, 7], "fresh": 2, "before": [5, 4]})
    self.assertEqual(since(0), {"above": [9, 8, 7, 5, 4, 3, 2, 1], "fresh": 6, "before": []})
    self.assertEqual(since(9), {"above": [], "fresh": 0, "before": [9, 8, 7]})
    self.assertEqual(since(8), {"above": [9], "fresh": 1, "before": [8, 7, 5]})
    self.assertEqual(self.js("m.sinceOf([{id: 3, who: 'you'}], 1)"), {"above": [{"id": 3, "who": "you"}], "fresh": 0, "before": []})  # (yours: since, never new)


if __name__ == "__main__":
  unittest.main()
