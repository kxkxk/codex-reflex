"""Measure complete warm-cache process launches without touching real state."""

import argparse
import json
from math import ceil
from pathlib import Path
import os
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "target/release/reflex"


def measure(cmd, stdin, n, env):
    samples = []
    for i in range(n + 10):
        start = perf_counter_ns()
        result = subprocess.run(
            [BIN, *cmd],
            input=stdin.replace(b"TURN_ID", str(i).encode()),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
            env=env,
            timeout=3,
        )
        us = (perf_counter_ns() - start) // 1000
        if result.stderr or not result.stdout:
            raise RuntimeError("launcher failed")
        if i >= 10:
            samples.append(us)
    return {"p50_us": median(samples), "p95_us": sorted(samples)[ceil(0.95 * n) - 1]}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--samples", type=int, default=300)
    n = p.parse_args().samples
    if n < 1:
        p.error("positive sample count required")
    with TemporaryDirectory() as tmp:
        plugins = Path(tmp) / "plugins"
        sample = plugins / "sample"
        sample.mkdir(parents=True)
        (sample / "match.toml").write_text(
            'name="sample"\nversion="1"\nhint="demo"\ntopics=["sample"]\nexclude=[]\nsignals=[["start"]]\nrules=[1]\n'
        )
        env = dict(os.environ, REFLEX_HOME=tmp, REFLEX_PLUGINS=str(plugins))
        stats = {"samples": n, "binary_bytes": BIN.stat().st_size}
        cases = [
            ("miss", ["match", "查看变更记录"], b""),
            ("match", ["match", "start sample"], b""),
            ("hook_miss", ["hook"], b'{"hook_event_name":"UserPromptSubmit","prompt":"not a task"}'),
            (
                "hook_hit",
                ["hook"],
                b'{"hook_event_name":"UserPromptSubmit","prompt":"start sample","session_id":"bench","turn_id":"TURN_ID"}',
            ),
            ("miss_with_state", ["match", "查看变更记录"], b""),
            ("match_with_state", ["match", "start sample"], b""),
        ]
        for name, cmd, stdin in cases:
            stats[name] = measure(cmd, stdin, n, env)
        print(json.dumps(stats, indent=2))
