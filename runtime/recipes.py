"""Combine only actions explicitly allowed by the local provider."""

import json
import re

from protocol import execute


def allowed(steps, ops):
    return (
        isinstance(steps, list)
        and len(steps) == 2
        and all(
            isinstance(s, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}", s) and s in ops
            for s in steps
        )
        and steps[0] != steps[1]
    )


def emit(patterns, folder, ops):
    emitted = []
    for p in patterns:
        steps = p["steps"]
        if p["sessions"] < 3 or p["days"] < 2 or not allowed(steps, ops):
            continue
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = folder / ("+".join(steps) + ".reflex.json")
        body = json.dumps({"v": 1, "do": steps}, separators=(",", ":")) + "\n"
        try:
            with path.open("x", encoding="utf-8") as f:
                f.write(body)
        except FileExistsError:
            continue
        emitted.append(dict(name=path.name, bytes=len(body)))
    return emitted


def run(db, path, provider):
    if not path.is_file() or path.stat().st_size > 256:
        raise ValueError("invalid_recipe")
    spec = json.loads(path.read_bytes())
    if (
        not isinstance(spec, dict)
        or set(spec) != {"v", "do"}
        or type(spec["v"]) is not int
        or spec["v"] != 1
        or not allowed(spec["do"], provider.OPS)
    ):
        raise ValueError("unknown_recipe_operation")
    steps = spec["do"]
    manifest = dict(name="+".join(steps), version="1")
    return execute(db, manifest, provider.Driver(), lambda _: steps, provider.verify)
