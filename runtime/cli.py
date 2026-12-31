"""Invoked in isolated mode by the native launcher. Load only installed plugins."""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parent))
import learning
import metrics
import protocol
import recipes
import report

PLUGINS = Path(os.environ["REFLEX_PLUGINS"])


def load(plugin, part):
    path = PLUGINS / plugin / (part + ".py")
    if not path.is_file():
        raise ValueError("missing_local_module")
    if str(path.parent) not in sys.path:
        sys.path.append(str(path.parent))
    spec = importlib.util.spec_from_file_location(part, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run(db, argv):
    manifests = {p.parent.name: tomllib.loads(p.read_text()) for p in PLUGINS.glob("*/match.toml")}
    names = sorted(manifests)
    parser = argparse.ArgumentParser(prog="reflex", allow_abbrev=False)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("stats").add_argument("--daily", action="store_true")
    sub.add_parser("report").add_argument("--day", help="local calendar day in YYYY-MM-DD")
    sub.add_parser("recent").add_argument("--limit", type=int, default=10)
    learn = sub.add_parser("learn", allow_abbrev=False)
    learn.add_argument("--min-sessions", type=int, default=3)
    learn.add_argument(
        "--emit", type=Path, help="emit small programs for repeated, allowlisted local actions"
    )
    sub.add_parser("run").add_argument("recipe", type=Path)
    for command in ("feedback", "pause", "resume", "rollback", "evolve"):
        p = sub.add_parser(command, allow_abbrev=False)
        p.add_argument("plugin", choices=names)
        if command == "feedback":
            p.add_argument("label", choices=metrics.LABELS.keys())
            which = p.add_mutually_exclusive_group()
            which.add_argument("--id")
            which.add_argument(
                "--new", action="store_true", help="label an opportunity outside hook coverage"
            )
        if command == "evolve":
            p.add_argument("--promote", action="store_true")
    if argv[0] in manifests:
        name = argv[0]
        plugin = load(name, "run")
        plugin.Driver.configure(sub.add_parser(name, allow_abbrev=False))
        args = parser.parse_args(argv)
        return protocol.execute(
            db, manifests[name], plugin.Driver(args), plugin.plan, load(name, "verify").check
        )
    args = parser.parse_args(argv)
    if args.cmd == "report":
        return report.report(db, manifests, args.day), 0
    if args.cmd == "stats":
        return metrics.stats(db, manifests, args.daily), 0
    if args.cmd == "recent":
        rows = db.execute(
            """SELECT id,at,plugin,version,source,revision,mask,hit,truth,reminded
                            FROM opportunities ORDER BY rowid DESC LIMIT ?""",
            (min(500, max(1, args.limit)),),
        )
        return [dict(r) for r in rows], 0
    if args.cmd == "learn":
        if args.min_sessions < 1:
            raise ValueError("invalid_min_sessions")
        result = learning.discover(db, manifests, args.min_sessions)
        if args.emit:
            result["emitted"] = recipes.emit(result["patterns"], args.emit, load("", "_actions").OPS)
        return result, 0
    if args.cmd == "run":
        return recipes.run(db, args.recipe, load("", "_actions"))
    manifest = manifests[args.plugin]
    if args.cmd == "feedback":
        return metrics.feedback(db, manifest, args.label, args.id, args.new), 0
    if args.cmd == "evolve":
        return learning.evolve(db, manifest, args.promote), 0
    if args.cmd == "rollback":
        return learning.rollback(db, manifest), 0
    with db:
        metrics.control(db, manifest, "manual" if args.cmd == "pause" else None)
    return dict(plugin=args.plugin, paused=metrics.state(db, manifest)[1]), 0


if __name__ == "__main__":
    try:
        database = sqlite3.connect(sys.argv[1], timeout=2)
        database.row_factory = sqlite3.Row
        obj, code = run(database, sys.argv[2:])
        print(
            obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        )
        sys.exit(code)
    except ValueError as error:
        print("reflex:", error, file=sys.stderr)
        sys.exit(2)
    except (OSError, sqlite3.Error, ImportError):
        print("reflex: installation or state error", file=sys.stderr)
        sys.exit(2)
