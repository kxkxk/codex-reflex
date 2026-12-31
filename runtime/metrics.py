"""Count actions, trigger opportunities and interventions independently."""

from collections import Counter, defaultdict
from datetime import datetime
from math import ceil
from time import time_ns


def now():
    return time_ns() // 1_000_000


def ratio(n, total):
    return round(n / total, 5) if total else None


def slope(bits):
    """Least-squares success trend in percentage points per observation."""
    n = len(bits)
    if n < 2:
        return None
    return round(600 * sum((2 * i - n + 1) * y for i, y in enumerate(bits)) / (n * (n * n - 1)), 3)


def summarize(rows):
    counts = Counter(row["status"] for row in rows)
    outcomes = [int(r["status"] == "ok") for r in rows if r["status"] in ("ok", "failed", "unsafe")]
    window = outcomes[-30:]
    delays = sorted(row["elapsed_us"] for row in rows)
    alerts = []
    if len(window) >= 10 and sum(window) * 10 < 9 * len(window):
        alerts.append("low_rate")
    if len(window) >= 20:
        if sum(window[-10:]) <= sum(window[-20:-10]) - 1:
            alerts.append("drop_10pp")
        if slope(window) <= -0.5 and slope(window[:-1]) <= -0.5:
            alerts.append("negative_slope")
    return dict(
        counts=dict(counts),
        reasons=dict(
            Counter(r["reason"] for r in rows if r["status"] != "ok" and "reason" in r.keys())
        ),
        valid=len(outcomes),
        rate=ratio(sum(outcomes), len(outcomes)),
        window_n=len(window),
        window_rate=ratio(sum(window), len(window)),
        slope_pp=slope(window),
        p95_us=delays[ceil(0.95 * len(delays)) - 1] if delays else None,
        alerts=alerts,
        observing=len(window) < 10,
    )


def trigger_stats(rows):
    tp = sum(r["hit"] == 1 and r["truth"] == 1 and not r["reminded"] for r in rows)
    fp = sum(r["hit"] == 1 and r["truth"] == 0 for r in rows)
    fn = sum((r["hit"] == 0 or r["reminded"]) and r["truth"] == 1 for r in rows)
    reminders = sum(r["reminded"] for r in rows)
    return dict(
        correct=tp,
        false_positive=fp,
        missed=fn,
        reminded=reminders,
        unlabeled=sum(r["truth"] is None for r in rows),
        precision=ratio(tp, tp + fp),
        recall=ratio(tp, tp + fn),
        reminder_rate=ratio(reminders, tp + fn),
    )


def state(db, plugin):
    row = db.execute(
        "SELECT revision,paused,resumed_at FROM controls WHERE plugin=? AND version=?",
        (plugin["name"], plugin["version"]),
    ).fetchone()
    return tuple(row) if row else (0, None, 0)


def control(db, plugin, reason):
    db.execute(
        """INSERT INTO controls(plugin,version,paused,resumed_at)
                  VALUES(?,?,?,COALESCE((SELECT max(id) FROM runs),0))
                  ON CONFLICT(plugin,version) DO UPDATE SET paused=excluded.paused,
                  resumed_at=excluded.resumed_at""",
        (plugin["name"], plugin["version"], reason),
    )


def record(db, plugin, mode, status, reason, us):
    name, version = plugin["name"], plugin["version"]
    with db:
        rid = db.execute(
            """INSERT INTO runs(at,plugin,version,mode,status,reason,elapsed_us)
                            VALUES(?,?,?,?,?,?,?)""",
            (now(), name, version, mode, status, reason, us),
        ).lastrowid
        _, paused, last = state(db, plugin)
        if status == "unsafe":
            control(db, plugin, "unsafe")
        elif status == "failed" and not paused and mode not in ("simulation", "preview"):
            recent = db.execute(
                """SELECT status FROM runs WHERE plugin=? AND version=? AND mode=?
                                   AND id>? AND status IN ('ok','failed') ORDER BY id DESC LIMIT 3""",
                (name, version, mode, last),
            )
            if [row[0] for row in recent] == ["failed"] * 3:
                control(db, plugin, "consecutive_failures")
    return rid


def stats(db, manifests, daily=False):
    def day(row):
        if not daily:
            return "all"
        return datetime.fromtimestamp(row["at"] / 1000).date().isoformat()

    actions, labels = defaultdict(list), defaultdict(list)
    for r in db.execute("SELECT * FROM runs ORDER BY id"):
        actions[day(r), r["plugin"], r["version"], r["mode"]].append(r)
    for r in db.execute("SELECT * FROM opportunities ORDER BY rowid"):
        labels[day(r), r["plugin"], r["version"], r["revision"]].append(r)
    plugins = {}
    for n, p in manifests.items():
        rev, paused, _ = state(db, p)
        plugins[n] = dict(version=p["version"], revision=rev, paused=paused)
    period = "date(at/1000, 'unixepoch', 'localtime')" if daily else "'all'"
    activity = db.execute(f"""SELECT {period} AS period,tag,COUNT(*) AS occurrences,
                    count(DISTINCT session) AS sessions, count(DISTINCT turn) AS turns,
                    sum(ok=1) AS observed_ok, count(ok) AS known_outcomes
                    FROM events GROUP BY period,tag ORDER BY period,occurrences DESC,tag""")
    return dict(
        plugins=plugins,
        activity=[dict(row) for row in activity],
        executions=[
            dict(period=d, plugin=p, version=v, mode=m, **summarize(rs))
            for (d, p, v, m), rs in sorted(actions.items())
        ],
        triggers=[
            dict(period=d, plugin=p, version=v, revision=i, **trigger_stats(rs))
            for (d, p, v, i), rs in sorted(labels.items())
        ],
    )


LABELS = {
    "correct": (1, 1, 0),
    "false": (1, 0, 0),
    "missed": (0, 1, 0),
    "reminded": (0, 1, 1),
    "irrelevant": (0, 0, 0),
}


def feedback(db, plugin, label, event_id=None, new=False):
    name, ver = plugin["name"], plugin["version"]
    with db:
        db.execute("BEGIN IMMEDIATE")
        if new:
            # A manual label counts towards recall. It carries no fabricated
            # prompt features and cannot qualify as a training session.
            event_id = db.execute("SELECT lower(hex(randomblob(16)))").fetchone()[0]
            hit, truth, reminder = LABELS[label]
            db.execute(
                """INSERT INTO opportunities
                (id,session,turn,at,plugin,version,revision,source,mask,hit,truth,reminded)
                VALUES(?,'','',?,?,?,?,'manual',0,?,?,?)""",
                (event_id, now(), name, ver, state(db, plugin)[0], hit, truth, reminder),
            )
            return dict(id=event_id, label=label)
        row = db.execute(
            """SELECT id,hit FROM opportunities WHERE plugin=? AND version=?
                            AND ((? IS NULL AND truth IS NULL) OR id=?) ORDER BY rowid DESC LIMIT 1""",
            (name, ver, event_id, event_id),
        ).fetchone()
        if row is None:
            raise ValueError("no_matching_opportunity")
        hit, truth, reminder = LABELS[label]
        if label != "reminded" and hit != row["hit"]:
            raise ValueError("label_conflicts_with_observation")
        db.execute(
            "UPDATE opportunities SET truth=?,reminded=? WHERE id=?", (truth, reminder, row["id"])
        )
    return dict(id=row["id"], label=label)
