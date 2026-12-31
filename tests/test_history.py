import json
from support import Case


def lines(*items):
    return "".join(
        json.dumps(dict(type=k, payload=p, timestamp="2026-01-01T10:00:00Z")) + "\n" for k, p in items
    )


def cmd(i, text):
    return (
        "response_item",
        dict(type="function_call", name="exec_command", call_id=i, arguments=json.dumps({"cmd": text})),
    )


class History(Case):
    def test_replay_is_incremental_and_private(self):
        f = self.tmp / "history.jsonl"
        prefix = lines(
            ("session_meta", {"id": "s"}),
            ("turn_context", {"turn_id": "t"}),
            ("response_item", dict(type="reasoning", text="synthetic_dummy demo second")),
            cmd("c1", "demo first"),
        )
        tail = lines(
            (
                "response_item",
                dict(
                    type="custom_tool_call",
                    name="exec",
                    call_id="c2",
                    input='await tools.exec_command({cmd:"demo second synthetic_dummy"})',
                ),
            )
        )
        f.write_text(prefix + tail[:12])
        self.assertEqual(self.cli("ingest", f)["new_events"], 1)
        f.write_text(prefix + tail)
        self.assertEqual(self.cli("ingest", self.tmp)["new_events"], 1)
        self.assertEqual(self.cli("ingest", f)["new_events"], 0)
        self.call("demo second synthetic_dummy", "c2")
        patterns = self.cli("learn", "--min-sessions", "1")["patterns"]
        self.assertEqual(patterns[0]["steps"], ["step.a", "step.b"])
        self.assertEqual(self.connect().execute("SELECT count(*) FROM events").fetchone()[0], 2)
        self.assertEqual(
            self.connect().execute("SELECT ok FROM events WHERE tag='step.b'").fetchone()[0], 1
        )
        f.write_text(prefix)
        self.assertEqual(self.cli("ingest", f)["new_events"], 0)
        for item in self.home.iterdir():
            self.assertNotIn(b"synthetic_dummy", item.read_bytes())

    def test_subagent_exclusion_and_no_cross_turn_patterns(self):
        f = self.tmp / "child.jsonl"
        f.write_text(
            lines(
                ("session_meta", dict(id="sub", source={"subagent": {}})),
                ("turn_context", {"turn_id": "1"}),
                cmd("x", "demo second"),
            )
        )
        self.assertEqual(self.cli("ingest", f)["new_events"], 0)
        self.call("demo first", "c1", t="one")
        self.call("demo second", "c2", t="two")
        self.assertEqual(self.cli("learn", "--min-sessions", "1")["patterns"], [])

    def test_fail_recover_and_session_support(self):
        for s in ("one", "two", "three"):
            for t in ("1", "2"):
                self.call("demo second", t + "a", s, t, 1)
                self.call("demo third", t + "b", s, t)
                self.call("demo second", t + "c", s, t)
        patterns = self.cli("learn")["patterns"]
        (recovery,) = (p for p in patterns if p["kind"] == "recovery")
        self.assertEqual(recovery["steps"], ["step.b", "step.c", "step.b"])
        self.assertEqual((recovery["sessions"], recovery["turns"]), (3, 6))
        self.assertFalse(self.cli("learn", "--min-sessions", "4")["patterns"])
