"""The triggers of common.py that write a run's history: no rowcount nor lastrowid changed."""

from tests.unit.test_submitting import JOB, SubmitCase


class RowsTest(SubmitCase):
  def setUp(self):
    super().setUp()
    self.study("repeats = 1", axes="n = [1, 2]", script=JOB)

  def test_rowcount_and_lastrowid(self):
    """As without the triggers: x gives them back, and code relies on them."""
    ids = [self.run_(state="waiting") for _ in range(2)]
    self.assertEqual(ids[1], self.y.q("SELECT MAX(id) AS m FROM runs")[0]["m"])
    self.assertEqual(self.y.x(f"UPDATE runs SET state='cancelled' WHERE id IN ({ids[0]}, {ids[1]})")[1], 2)
    self.assertEqual(self.y.x("UPDATE runs SET state='cancelled' WHERE id=? AND state='waiting'", (ids[0],))[1], 0)
    bid = self.y.x("INSERT INTO batches (study, kind, created) VALUES (?, 'try', 1)", (self.name,))[0]
    self.assertEqual(bid, self.y.q("SELECT MAX(id) AS m FROM batches")[0]["m"])


del SubmitCase  # (its tests run where it is)
