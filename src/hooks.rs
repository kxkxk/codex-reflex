use crate::catalog::{classify, Plugin};
use crate::events::{field, Call, Rules};
use crate::{store, Result};
use rusqlite::{params, Connection};
use serde_json::{json, Value};
use std::io::{self, Read};
use std::path::Path;

fn context(event: &str, lines: Vec<String>) -> Value {
    if lines.is_empty() {
        return json!({});
    }
    json!({"hookSpecificOutput":{"hookEventName":event,"additionalContext":lines.join("\n")}})
}

// Anonymous opportunities are independent of action outcomes. A correction belongs
// to the original request even if the plugin then runs successfully.
pub fn prompt(
    plugins: &[Plugin],
    text: &str,
    session: &str,
    turn: &str,
    source: &str,
) -> Result<Value> {
    if classify(plugins, text, None)?.is_empty() {
        return Ok(json!({}));
    }
    let mut db = store::open()?;
    let tx = db.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)?;
    let mut lines = vec![];
    let session_key = store::key(&[session]);
    let turn_key = store::key(&[&session_key, turn]);

    let reminder = [
        "又忘了",
        "又得提醒",
        "忘了用",
        "我都说过",
        "再次提醒",
        "还要我提醒",
    ]
    .iter()
    .any(|token| text.contains(token));
    for o in classify(plugins, text, Some(&tx))? {
        let id = store::key(&[session, turn, o.plugin]);
        if !session.is_empty() && !turn.is_empty() {
            if reminder {
                // A retry of a correction must not relabel an earlier opportunity.
                let added = tx.execute("INSERT OR IGNORE INTO reminders(id) VALUES(?)", [&id])?;
                if added == 0 {
                    continue;
                }
            }
            let added = tx.execute(
                "INSERT OR IGNORE INTO opportunities
                 (id,session,turn,at,plugin,version,revision,source,mask,hit)
                 VALUES(?,?,?,?,?,?,?,?,?,?)",
                params![
                    id,
                    session_key,
                    turn_key,
                    store::now(),
                    o.plugin,
                    o.version,
                    o.revision,
                    source,
                    o.mask,
                    o.hit
                ],
            )?;
            if added == 0 {
                if reminder {
                    tx.execute(
                        "UPDATE opportunities SET truth=1,reminded=1 WHERE id=?",
                        [&id],
                    )?;
                }
                continue;
            }
            if reminder {
                let changed = tx.execute(
                    "UPDATE opportunities SET truth=1,reminded=1 WHERE id=(
                     SELECT id FROM opportunities WHERE session=? AND plugin=? AND id<>?
                     AND truth IS NULL AND at>=? ORDER BY rowid DESC LIMIT 1)",
                    params![session_key, o.plugin, id, store::now() - 3600000],
                )?;
                if changed > 0 {
                    tx.execute("DELETE FROM opportunities WHERE id=?", [&id])?;
                } else {
                    tx.execute(
                        "UPDATE opportunities SET truth=1,reminded=1 WHERE id=?",
                        [&id],
                    )?;
                }
            }
        }
        if o.hit {
            lines.push(format!("Local reflex available: {}", o.hint));
        }
    }
    tx.commit()?;
    Ok(context("UserPromptSubmit", lines))
}

fn pre(
    db: &Connection,
    session: &str,
    turn: &str,
    plugins: &[Plugin],
    actions: &[&str],
) -> Result<Value> {
    let sid = store::key(&[session]);
    let tid = store::key(&[&sid, turn]);
    let mut lines = vec![];
    for p in plugins {
        if !p.before.iter().any(|tag| actions.contains(&tag.as_str()))
            || store::policy(db, &p.name, &p.version)?.paused.is_some()
        {
            continue;
        }
        let changed = db.execute(
            "UPDATE opportunities SET hit=1,source='tool'
             WHERE session=? AND turn=? AND plugin=? AND version=? AND hit=0
             AND reminded=0 AND truth IS NULL",
            params![sid, tid, p.name, p.version],
        )?;
        if changed > 0 {
            lines.push(format!("Local reflex available: {}", p.hint));
        }
    }
    Ok(context("PreToolUse", lines))
}

pub fn handle(dir: &Path, plugins: &[Plugin], v: &Value) -> Result<Value> {
    let session = field(v, "session_id");
    let turn = field(v, "turn_id");
    let event = field(v, "hook_event_name");
    if !field(v, "agent_id").is_empty() {
        return Ok(json!({}));
    }
    if event == "UserPromptSubmit" {
        return prompt(plugins, field(v, "prompt"), session, turn, "prompt");
    }
    if !matches!(event, "PreToolUse" | "PostToolUse")
        || !matches!(
            field(v, "tool_name"),
            "Bash" | "exec_command" | "shell_command"
        )
    {
        return Ok(json!({}));
    }
    let input = &v["tool_input"];
    let raw = match input.get("command").or_else(|| input.get("cmd")) {
        Some(Value::String(s)) => s,
        _ => return Ok(json!({})),
    };
    let rules = Rules::load(dir)?;
    let actions = rules.tags(raw);
    if actions.is_empty() || session.is_empty() || turn.is_empty() {
        return Ok(json!({}));
    }
    if event == "PreToolUse" {
        if plugins.iter().any(|p| !p.before.is_empty()) && store::path()?.is_file() {
            return pre(&store::open()?, session, turn, plugins, &actions);
        }
    } else {
        let call = field(v, "tool_use_id");
        if !call.is_empty() {
            let ok = if raw.trim_end().contains([';', '&', '|', '\n']) {
                None
            } else {
                v["tool_response"]["exit_code"].as_i64().map(|c| c == 0)
            };
            let mut conn = store::open()?;
            let tx = conn.transaction()?;
            let sid = store::key(&[session]);
            Call {
                session: &sid,
                turn: &store::key(&[&sid, turn]),
                call: &store::key(&[call]),
                at: store::now(),
                origin: "hook",
                ok,
            }
            .record(&tx, &actions)?;
            tx.commit()?;
        }
    }
    Ok(json!({}))
}

pub fn read_event() -> Result<Value> {
    let mut buf = Vec::new();
    io::stdin().take(1024 * 1024 + 1).read_to_end(&mut buf)?;
    if buf.len() > 1024 * 1024 {
        return Ok(json!({}));
    }
    Ok(serde_json::from_slice(&buf)?)
}
