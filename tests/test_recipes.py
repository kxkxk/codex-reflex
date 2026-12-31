import json

from support import Case


class Recipe(Case):
    def setUp(self):
        super().setUp()
        (self.plugins / "_actions.py").write_text(
            """OPS = {"step.a","step.b"}
class Driver:
    mode = "inspect"
    def prepare(self): return None
    def act(self, ctx, steps): return list(steps)
    def commit(self, ctx, steps, result): return result
    def abort(self): pass
def verify(ctx, steps, result): assert result == steps
"""
        )

    def test_mine_and_run(self):
        lines = []
        for i in range(3):
            for kind, payload in (
                ("session_meta", dict(id=f"session-{i}")),
                ("turn_context", dict(turn_id=f"turn-{i}")),
                *[
                    (
                        "response_item",
                        dict(
                            name="exec_command",
                            type="function_call",
                            arguments=json.dumps({"cmd": cmd}),
                            call_id=str(j),
                        ),
                    )
                    for j, cmd in enumerate(("demo first", "demo second", "demo third imaginary"))
                ],
            ):
                lines.append(
                    json.dumps(
                        dict(timestamp=f"2026-01-0{i + 1}T12:00:00Z", type=kind, payload=payload)
                    )
                )
        path = self.tmp / "data.jsonl"
        path.write_text("\n".join(lines) + "\n")
        out = self.tmp / "programs"
        self.cli("ingest", path)
        summary = self.cli("stats", "--daily")
        self.assertEqual(len(summary["activity"]), 9)
        report = self.invoke("report").stdout
        self.assertIn("step.b | 3 | 3 | 3", report)
        self.assertNotIn("step.b", self.invoke("report", "--day", "2025-12-05").stdout)
        self.assertNotIn("imaginary", report)
        self.assertEqual(summary["activity"][0]["known_outcomes"], 0)
        (one,) = self.cli("learn", "--emit", out)["emitted"]
        self.assertLess(one["bytes"], 64)
        self.assertFalse(self.cli("learn", "--emit", out)["emitted"])
        recipe = out / one["name"]
        self.assertEqual(json.loads(recipe.read_bytes()), {"v": 1, "do": ["step.a", "step.b"]})
        r = self.cli("run", recipe)
        self.assertEqual(r["result"], ["step.a", "step.b"])
        self.assertEqual(self.cli("stats")["executions"][0]["rate"], 1)

    def test_missing_provider(self):
        (self.plugins / "_actions.py").unlink()
        self.assertIn("missing_local_module", self.invoke("learn", "--emit", self.tmp, status=2).stderr)

    def test_no_arbitrary_command(self):
        f = self.tmp / "untrusted.json"
        for bad in ("unknown", "step.c", "step.b;touch ran", "step.a", 4):
            f.write_text(json.dumps({"v": 1, "do": ["step.a", bad]}))
            self.invoke("run", f, status=2)
        self.assertFalse((self.tmp / "ran").exists())
