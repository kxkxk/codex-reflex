from support import Case
from learning import search
from metrics import record, slope, summarize

PLUGIN = "sample-a"
INFO = dict(name=PLUGIN, version="1.0")


def series(bits):
    return summarize(
        [{"status": "ok" if bit else "failed", "elapsed_us": i} for i, bit in enumerate(bits)]
    )


class Metrics(Case):
    def test_empty_and_blocked(self):
        self.assertIsNone(summarize([])["rate"])
        blocked = summarize([dict(status="blocked", elapsed_us=9)])
        self.assertEqual(blocked["p95_us"], 9)
        self.assertIsNone(blocked["slope_pp"])
        self.assertEqual(series([0] * 9)["alerts"], [])

    def test_boundaries_and_slope(self):
        self.assertEqual(slope([1, 0]), -100)
        self.assertEqual(slope([0, 1, 1]), 50)
        self.assertNotIn("low_rate", series([1] * 9 + [0])["alerts"])
        self.assertIn("low_rate", series([1] * 8 + [0] * 2)["alerts"])
        self.assertIn("drop_10pp", series([1] * 19 + [0])["alerts"])
        self.assertNotIn("negative_slope", series([1] * 19 + [0])["alerts"])
        self.assertIn("negative_slope", series([1] * 18 + [0] * 2)["alerts"])
        self.assertEqual(series([0] * 20 + [1] * 30)["window_rate"], 1)
        self.assertEqual(series([1] * 20)["p95_us"], 18)

    def test_three_failures_pause_until_resumed(self):
        self.cli("stats")
        db = self.connect()
        for mode in ("simulation", "preview"):
            for _ in range(3):
                record(db, INFO, mode, "failed", "test", 1)
        self.assertTrue(self.cli("match", "start sample-a")["matches"])
        for _ in range(3):
            record(db, INFO, "apply", "failed", "test", 5)
        self.assertEqual(self.cli("stats")["plugins"][PLUGIN]["paused"], "consecutive_failures")
        self.assertFalse(self.cli("match", "start sample-a")["matches"])
        self.cli("resume", PLUGIN)
        record(db, INFO, "apply", "failed", "test", 2)
        self.assertTrue(self.cli("match", "start sample-a")["matches"])
        record(db, INFO, "apply", "unsafe", "rollback_failed", 1)
        self.assertFalse(self.cli("match", "start sample-a")["matches"])


class Learning(Case):
    def test_promote_and_rollback(self):
        # "maybe" is a known feature, inactive until separately labeled as useful.
        self.assertFalse(self.cli("match", "maybe sample-a")["matches"])
        self.assertEqual(self.cli("evolve", PLUGIN)["status"], "need_sessions")
        for i in range(6):
            positive = i % 2 == 0
            self.prompt("maybe sample-a" if positive else "sample-a", s=str(i))
            self.cli("feedback", PLUGIN, "missed" if positive else "irrelevant")
        result = self.cli("evolve", PLUGIN)
        self.assertEqual(result["status"], "candidate")
        self.assertEqual(result["errors_after"], [0, 0])
        self.assertFalse(self.cli("match", "maybe sample-a")["matches"])
        rid = self.cli("evolve", PLUGIN, "--promote")["revision"]
        self.assertGreater(rid, 0)
        self.assertEqual(self.cli("match", "maybe sample-a")["matches"], [PLUGIN])
        self.assertFalse(self.cli("match", "不要maybe sample-a")["matches"])
        self.assertFalse(self.cli("match", "maybe")["matches"])
        self.assertEqual(self.cli("evolve", PLUGIN)["status"], "keep")
        self.assertEqual(self.cli("rollback", PLUGIN)["revision"], 0)
        self.assertFalse(self.cli("match", "maybe sample-a")["matches"])
        self.invoke("rollback", PLUGIN, status=2)

    def test_reject_holdout_regression(self):
        data = [
            dict(session=str(i), mask=m, truth=y)
            for i, (m, y) in enumerate([(2, 1), (0, 0), (2, 1), (0, 0), (2, 1), (2, 0)])
        ]
        self.assertEqual(search([1], 2, data)["status"], "keep")
        # Duplicated attempts in one session must not manufacture a holdout set.
        self.assertEqual(search([1], 2, [data[0]] * 10)["status"], "need_sessions")
