"""Search a finite, auditable space of trigger rules. No shell or model calls."""

from collections import defaultdict
from datetime import datetime
from itertools import combinations, groupby
import json

from metrics import now, state, stats


def discover(db, manifests, minimum):
    support = defaultdict(set)
    dates = defaultdict(set)
    turns = defaultdict(int)
    events = db.execute("SELECT * FROM events ORDER BY session,turn,at,rowid")
    for (sid, _), rows in groupby(events, lambda r: (r["session"], r["turn"])):
        seq = []
        found = set()
        for r in rows:
            item = (r["tag"], r["ok"])
            if seq and seq[-1] == item:
                continue
            seq.append(item)
            if len(seq) >= 2 and seq[-2][0] != item[0]:
                found.add(("pair", seq[-2][0], item[0]))
            if (
                len(seq) >= 3
                and seq[-3] == (item[0], 0)
                and item[1] == 1
                and seq[-2][1] == 1
                and seq[-2][0] != item[0]
            ):
                found.add(("recovery", item[0], seq[-2][0], item[0]))
        for k in found:
            support[k].add(sid)
            turns[k] += 1
            dates[k].add(datetime.fromtimestamp(r["at"] / 1000).date())
    patterns = [
        dict(kind=k[0], steps=list(k[1:]), sessions=len(sids), days=len(dates[k]), turns=turns[k])
        for k, sids in support.items()
        if len(sids) >= minimum
    ]
    patterns.sort(key=lambda p: (-p["sessions"], -p["days"], p["steps"]))
    summary = stats(db, manifests)
    review = [e for e in summary["executions"] if e["alerts"] and e["mode"] != "simulation"]
    candidates = [evolve(db, plugin, False) for plugin in manifests.values()]
    return dict(patterns=patterns, review=review, triggers=summary["triggers"], candidates=candidates)


def predict(rules, mask):
    return any(mask & r == r for r in rules)


def score(rules, samples):
    # Errors are minimized before program size. Equal error counts favor
    # fewer false positives. An extra literal carries a small complexity cost.
    fp = fn = 0
    for mask, label in samples:
        if predict(rules, mask):
            fp += 1 - label
        else:
            fn += label
    return (fp + fn, fp, len(rules), sum(x.bit_count() for x in rules))


def simplify(rules):
    return tuple(sorted(x for x in rules if not any(y != x and x & y == y for y in rules)))


def neighbors(rules, bits, positives):
    """Try one edit: drop, specialize or add a clause of up to three signals."""
    yield rules
    for r in rules:
        rest = set(rules) - {r}
        if rest:
            yield simplify(rest)
        for bit in bits:
            yield simplify(rest | {r | bit})
    for size in range(1, 4):
        for group in combinations(bits, size):
            clause = sum(group)
            if any(m & clause == clause for m in positives):
                yield simplify(set(rules) | {clause})


def search(baseline, n, samples):
    # Group by whole session first. Hold back the newest sessions. The search
    # cannot see holdout labels, and results from subagents or tool hints are excluded.
    sessions = defaultdict(list)
    for row in samples:
        sessions[row["session"]].append((row["mask"], row["truth"]))
    if len(sessions) < 6:
        return dict(status="need_sessions", sessions=len(sessions))
    groups = list(sessions.values())
    held = max(2, (len(groups) + 3) // 4)
    train = [s for g in groups[:-held] for s in g]
    test = [s for g in groups[-held:] for s in g]
    if any({y for _, y in split} != {0, 1} for split in (train, test)):
        return dict(status="need_positive_and_negative_examples", train=len(train), held=len(test))

    bits = [1 << i for i in range(n)]
    positive = {m for m, y in train if y}
    baseline = tuple(sorted(baseline))
    candidates = set(neighbors(baseline, bits, positive))
    best = min(candidates, key=lambda rules: (score(rules, train), rules))
    before = [score(baseline, s) for s in (train, test)]
    after = [score(best, s) for s in (train, test)]
    # A win must be real on both splits. Never trade an existing correct
    # decision for an improvement on more common examples.
    improved = all(a[0] < b[0] for b, a in zip(before, after))
    regression = any(predict(baseline, m) == y != predict(best, m) for m, y in train + test)
    safe = improved and not regression
    return dict(
        status="candidate" if safe else "keep",
        baseline=list(baseline),
        rules=list(best),
        tried=len(candidates),
        train=len(train),
        held=len(test),
        errors_before=[s[0] for s in before],
        errors_after=[s[0] for s in after],
    )


def rules_at(db, plugin, revision):
    if not revision:
        return plugin["rules"]
    return json.loads(
        db.execute(
            "SELECT rules FROM revisions WHERE plugin=? AND version=? AND id=?",
            (plugin["name"], plugin["version"], revision),
        ).fetchone()[0]
    )


def evolve(db, plugin, promote):
    name, version = plugin["name"], plugin["version"]
    revision, paused, _ = state(db, plugin)
    rules = rules_at(db, plugin, revision)
    samples = list(
        db.execute(
            """SELECT session,mask,truth FROM opportunities
        WHERE plugin=? AND version=? AND truth IS NOT NULL AND source='prompt'
        ORDER BY at,rowid""",
            (name, version),
        )
    )
    result = search(rules, len(plugin["signals"]), samples)
    result.update(plugin=name, revision=revision)
    if promote and result["status"] == "candidate":
        with db:
            db.execute("BEGIN IMMEDIATE")
            if paused or state(db, plugin)[:2] != (revision, None):
                raise ValueError("policy_changed_or_paused")
            new_id = db.execute(
                """INSERT INTO revisions(at,plugin,version,parent,rules,evidence)
                VALUES(?,?,?,?,?,?)""",
                (now(), name, version, revision, json.dumps(result["rules"]), json.dumps(result)),
            ).lastrowid
            db.execute(
                """INSERT INTO controls(plugin,version,revision) VALUES(?,?,?)
                        ON CONFLICT(plugin,version) DO UPDATE SET revision=excluded.revision""",
                (name, version, new_id),
            )
        result.update(status="promoted", revision=new_id)
    return result


def rollback(db, plugin):
    with db:
        db.execute("BEGIN IMMEDIATE")
        current = state(db, plugin)[0]
        name, version = plugin["name"], plugin["version"]
        if current == 0:
            raise ValueError("already_at_base")
        parent = db.execute(
            "SELECT parent FROM revisions WHERE plugin=? AND version=? AND id=?",
            (name, version, current),
        ).fetchone()[0]
        db.execute(
            "UPDATE controls SET revision=? WHERE plugin=? AND version=?", (parent, name, version)
        )
    return dict(plugin=name, previous=current, revision=parent)
