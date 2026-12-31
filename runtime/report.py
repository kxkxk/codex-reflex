"""A local Markdown view of outcomes, separate from historical command counts."""

from datetime import date

from metrics import stats


def pct(rate):
    return f"{rate:.1%}" if rate is not None else "—"


def report(db, manifests, day=None):
    summary = stats(db, manifests, daily=bool(day))
    period = date.fromisoformat(day).isoformat() if day else "all"
    out = [
        f"# Reflex · {day or '全部记录'}",
        "",
        "## 执行验收",
        "",
        "| 插件与版本 | 模式 | 通过 / 有效 | 近 30 次成功率 | 斜率（百分点/次） | P95（ms） | 状态 |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for row in summary["executions"]:
        if row["period"] != period:
            continue
        rate = pct(row["window_rate"])
        slope = row["slope_pp"]
        state = summary["plugins"].get(row["plugin"], {})
        alerts = list(row["alerts"])
        if state.get("version") == row["version"] and state.get("paused"):
            alerts.append("已暂停")
        if row["counts"].get("blocked"):
            alerts.append(f"受阻 {row['counts']['blocked']} 次")
        if row["observing"]:
            alerts.append("观察中")
        out.append(
            f"| {row['plugin']} {row['version']} | {row['mode']} | {row['counts'].get('ok', 0)} / "
            f"{row['valid']} | {rate} | {slope if slope is not None else '—'} | "
            f"{row['p95_us'] / 1000:.2f} | {', '.join(alerts) or '正常'} |"
        )
    if not any(r["period"] == period for r in summary["executions"]):
        out[-2:] = ["暂无插件执行记录，成功率未知。"]
    out += [
        "",
        "## 触发质量",
        "",
        "| 插件与策略版本 | 精确率 | 召回率 | 漏触发 | 提醒 | 未标注 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for r in summary["triggers"]:
        if r["period"] == period:
            out.append(
                f"| {r['plugin']} {r['version']} r{r['revision']} | {pct(r['precision'])} | "
                f"{pct(r['recall'])} | {r['missed']} | {r['reminded']} | {r['unlabeled']} |"
            )
    if not any(r["period"] == period for r in summary["triggers"]):
        out[-2:] = ["暂无触发记录。"]
    out += ["", "## 动作标签", "", "| 动作 | 次数 | 会话 | 轮次 |", "|---|---:|---:|---:|"]
    for row in summary["activity"]:
        if row["period"] == period:
            out.append(f"| {row['tag']} | {row['occurrences']} | {row['sessions']} | {row['turns']} |")
    if not any(r["period"] == period for r in summary["activity"]):
        out[-2:] = ["暂无观察到的动作。"]
    out += ["", "无有效样本时用 — 表示未知。动作标签只统计出现频率，执行成功率来自独立验收。"]
    return "\n".join(out)
