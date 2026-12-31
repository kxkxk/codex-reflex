import json
from concurrent.futures import ThreadPoolExecutor
from support import Case

A = "sample-a"
B = "sample-b"


class Engine(Case):
    def test_list(self):
        self.assertEqual(
            self.invoke("list").stdout.splitlines(),
            ["sample-a  v1.0  测试条目", "sample-b  v1.0  测试条目"],
        )
        entries = self.cli("list", "--json")
        self.assertEqual([p["name"] for p in entries], [A, B])
        self.assertEqual(
            set(entries[0]), {"name", "version", "hint", "topics", "exclude", "signals", "rules"}
        )
        self.invoke("list", "--unknown", status=2)
        self.assertFalse(self.home.exists())

    def test_alignment_fallback_and_empty_catalog(self):
        item = self.plugins / B
        manifest = item / "match.toml"
        data = manifest.read_text().replace(B, "longer-name").split("summary =")[0]
        manifest.write_text(data.replace("reflex longer-name", "reflex\\nlonger-name"))
        item.rename(self.plugins / "longer-name")
        self.assertEqual(
            self.invoke("list").stdout.splitlines(),
            ["longer-name  v1.0  reflex longer-name", "sample-a     v1.0  测试条目"],
        )
        self.plugins.rename(self.tmp / "away")
        self.assertEqual(self.cli("list", "--json"), [])
        self.assertIn("暂无", self.invoke("list").stdout)
        self.assertFalse(self.home.exists())

    def test_match(self):
        for text, expected in [
            ("start sample-a", [A]),
            ("START SAMPLE-B", [B]),
            ("不要 start sample-a", []),
            ("先做方案 start sample-b", []),
            ("skip start sample-b", []),
            ("start", []),
            ("sample-b", []),
            ("start sample-b and sample-a", [A, B]),
        ]:
            with self.subTest(text=text):
                self.assertEqual(self.cli("match", text)["matches"], expected)
        self.assertFalse(self.home.exists())

    def test_ambiguous_and_implicit_writes(self):
        for text in ("unknown", "start sample-a sample-b"):
            self.invoke("do", text, status=2)
        self.invoke("do", "start sample-a", "--apply", status=2)
        self.assertFalse(self.home.exists())

    def test_one_hint_per_turn_and_pause(self):
        self.assertIn(A, str(self.prompt("start sample-a")))
        self.assertEqual(self.prompt("start sample-a"), {})
        self.assertEqual(self.call("demo second", "x", event="PreToolUse"), {})
        self.cli("pause", A)
        self.assertEqual(self.prompt("start sample-a", "other"), {})
        self.assertFalse(self.cli("match", "start sample-a")["matches"])
        self.cli("resume", A)
        self.assertEqual(self.cli("match", "start sample-a")["matches"], [A])

    def test_pre_tool_requires_same_turn(self):
        self.assertEqual(self.call("demo second", "x", event="PreToolUse"), {})
        self.assertEqual(self.prompt("sample-a"), {})
        self.assertEqual(self.call("demo second", "z", t="different", event="PreToolUse"), {})
        hint = self.call("demo second", "x", event="PreToolUse")
        self.assertIn(A, str(hint))
        self.assertEqual(self.call("demo second", "y", event="PreToolUse"), {})

    def test_feedback_and_reminders(self):
        self.prompt("start sample-b", "0")
        self.cli("feedback", B, "correct")
        self.prompt("start sample-b", "1")
        self.cli("feedback", B, "false")
        self.prompt("sample-b", "2")
        self.prompt("又忘了 start sample-b", "3")
        self.assertEqual(self.prompt("又忘了 start sample-b", "3"), {})
        row = self.cli("stats")["triggers"][0]
        self.assertEqual(
            (row["correct"], row["missed"], row["false_positive"], row["reminded"]), (1, 1, 1, 1)
        )
        self.assertEqual((row["precision"], row["recall"], row["reminder_rate"]), (0.5, 0.5, 0.5))
        self.assertFalse(self.cli("stats")["executions"])

    def test_feedback_unknown_and_relabel(self):
        self.prompt("start sample-a")
        sample = self.cli("recent")[0]
        self.assertIsNone(self.cli("stats")["triggers"][0]["precision"])
        self.cli("feedback", A, "false", "--id", sample["id"])
        self.cli("feedback", A, "correct", "--id", sample["id"])
        self.assertEqual(self.cli("stats")["triggers"][0]["precision"], 1)
        self.invoke("feedback", A, "correct", "--id", "no-such-event", status=2)

    def test_feedback_without_hook_never_trains_or_overwrites(self):
        self.assertIn("成功率未知", self.invoke("report").stdout)
        self.prompt("start sample-a")
        original = self.cli("recent")[0]["id"]
        for _ in range(6):
            self.cli("feedback", A, "reminded", "--new")
        self.invoke("feedback", A, "reminded", "--id", original, "--new", status=2)
        stats = self.cli("stats")
        self.assertEqual(stats["triggers"][0]["missed"], 6)
        self.assertEqual(stats["triggers"][0]["unlabeled"], 1)
        self.assertEqual(self.cli("evolve", A)["sessions"], 0)
        self.assertEqual(self.cli("feedback", A, "correct")["id"], original)

    def test_no_raw_data_and_safe_failure(self):
        secret = "SYNTHETIC_CREDENTIAL_ABCDE"
        p = self.prompt("start sample-a " + secret, secret, secret)
        self.call("demo first SECRET_ARG; demo second " + secret, secret, secret, secret)
        r = self.invoke("hook", payload='{"prompt":"' + secret)
        self.assertEqual(json.loads(r.stdout), {})
        self.assertNotIn(secret, str(p) + r.stdout + r.stderr)
        self.assertEqual(self.home.stat().st_mode & 0o777, 0o700)
        for f in self.home.iterdir():
            self.assertNotIn(secret.encode(), f.read_bytes())
            self.assertNotIn(b"SECRET_ARG", f.read_bytes())
            self.assertEqual(f.stat().st_mode & 0o077, 0)

    def test_concurrent_duplicate_hooks(self):
        with ThreadPoolExecutor(6) as pool:
            results = list(pool.map(lambda _: self.prompt("start sample-b"), range(20)))
        self.assertEqual(sum(map(bool, results)), 1)
        self.assertEqual(len(self.cli("recent")), 1)

    def test_catalog_never_executes_modules_or_scans_the_working_directory(self):
        plugin = self.plugins / A
        (plugin / "run.py").write_text('raise AssertionError("must not load code during list")')
        self.assertIn(A, self.invoke("list").stdout)
        self.assertEqual(self.cli("match", "start sample-a")["matches"], [A])
        self.plugins = self.tmp / "elsewhere"
        self.assertEqual(self.cli("list", "--json"), [])
        self.plugins = "plugins"
        self.assertIn("absolute", self.invoke("list", status=2).stderr)

    def test_one_local_driver(self):
        p = self.plugins / A
        (p / "value.py").write_text("N = 7")
        (p / "run.py").write_text("""from value import N
def plan(x): return x + 1
class Driver:
    mode = "inspect"
    def configure(parser): pass
    def __init__(self, args): pass
    def prepare(self): return N
    def act(self, x, y): return y
    def commit(self, x, y, value): return value
    def abort(self): pass
""")
        (p / "verify.py").write_text("def check(x, y, value): assert value == x + 1")
        self.assertEqual(self.cli("do", "start sample-a")["result"], 8)
