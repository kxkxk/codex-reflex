"""Black-box harness. Every test owns a private database and work directory."""

import json
from pathlib import Path
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))
BIN = ROOT / "target/release/reflex"


class Case(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = Path(d.name)
        self.home = self.tmp / "state"
        self.plugins = self.tmp / "plugins"
        for name in ("sample-b", "sample-a"):
            base = self.plugins / name
            base.mkdir(parents=True)
            (base / "match.toml").write_text(
                f'name = "{name}"\nversion = "1.0"\nhint = "reflex {name}"\n'
                f'topics = ["{name}"]\nexclude = ["skip"]\n'
                'signals = [["start"], ["maybe"]]\nrules = [1]\n'
                'before = ["step.b"]\nsummary = "测试条目"\n'
            )
        (self.plugins / "_events.toml").write_text(
            '[[event]]\ntool="demo"\nargs=["first"]\ntag="step.a"\n'
            '[[event]]\ntool="demo"\nargs=["second"]\ntag="step.b"\n'
            '[[event]]\ntool="demo"\nargs=["third"]\ntag="step.c"\n'
        )

    def invoke(self, *args, payload="", status=0):
        result = subprocess.run(
            [BIN, *args],
            cwd=self.tmp,
            input=payload,
            capture_output=True,
            text=True,
            timeout=10,
            env=dict(os.environ, REFLEX_HOME=str(self.home), REFLEX_PLUGINS=str(self.plugins)),
        )
        self.assertEqual(result.returncode, status, result.stderr + result.stdout)
        return result

    def cli(self, *args, **kwargs):
        return json.loads(self.invoke(*args, **kwargs).stdout)

    def prompt(self, text, t="t", s="s"):
        return self.cli(
            "hook",
            payload=json.dumps(
                dict(hook_event_name="UserPromptSubmit", session_id=s, turn_id=t, prompt=text)
            ),
        )

    def call(self, cmd, call, s="s", t="t", status=0, event="PostToolUse"):
        payload = dict(
            hook_event_name=event,
            session_id=s,
            turn_id=t,
            tool_name="Bash",
            tool_input=dict(command=cmd),
            tool_use_id=call,
            tool_response={"exit_code": status},
        )
        return self.cli("hook", payload=json.dumps(payload))

    def connect(self):
        db = sqlite3.connect(self.home / "reflex.sqlite3")
        db.row_factory = sqlite3.Row
        self.addCleanup(db.close)
        return db
