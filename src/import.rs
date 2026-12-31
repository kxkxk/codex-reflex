//! Opt-in, incremental extraction from a local JSONL transcript. No transcript
//! strings cross the boundary into SQL, except timestamps parsed as numbers.
use crate::events::{field, Call, Rules};
use crate::store::key;
use crate::Result;
use rusqlite::{params, Connection, OptionalExtension};
use serde_json::{json, Value};
use std::fs::{self, File};
use std::io::{BufRead, BufReader, Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};

const LIMIT: u64 = 1024 * 1024;

fn enumerate(path: &Path, files: &mut Vec<PathBuf>) -> Result<()> {
    if path.is_symlink() {
        return Ok(());
    }
    if path.is_file() && path.extension().is_some_and(|s| s == "jsonl") {
        files.push(path.to_owned());
    } else if path.is_dir() {
        for child in fs::read_dir(path)? {
            enumerate(&child?.path(), files)?;
        }
    }
    Ok(())
}

fn command(p: &Value) -> Option<String> {
    match (field(p, "type"), field(p, "name")) {
        ("function_call", "exec_command" | "shell_command" | "Bash") => {
            let a: Value = serde_json::from_str(field(p, "arguments")).ok()?;
            Some(
                a.get("cmd")
                    .or_else(|| a.get("command"))?
                    .as_str()?
                    .to_owned(),
            )
        }
        ("custom_tool_call", "exec") => {
            // Accept only the literal prefix of a direct exec_command call.
            // Never evaluate JS, interpolate values, or mine surrounding prose.
            let (_, rest) = field(p, "input").split_once("exec_command(")?;
            let literal = rest
                .trim_start()
                .strip_prefix('{')?
                .trim_start()
                .trim_start_matches('"')
                .strip_prefix("cmd")?
                .trim_start_matches('"')
                .trim_start()
                .strip_prefix(':')?
                .trim_start();
            let mut chars = literal.chars();
            let quote = chars.next()?;
            if !matches!(quote, '`' | '\'' | '"') {
                return None;
            }
            let (s, _) = chars.as_str().split_once(quote)?;
            Some(s.replace("\\n", "\n"))
        }
        _ => None,
    }
}

// Check a short boundary before seeking. A truncated/replaced file restarts
// safely because a call is uniquely identified by session, call ID and ordinal.
fn boundary(file: &mut File, offset: u64) -> Result<String> {
    let mut buf = vec![0u8; offset.min(256) as usize];
    file.seek(SeekFrom::Start(offset - buf.len() as u64))?;
    file.read_exact(&mut buf)?;
    Ok(key(&[&String::from_utf8_lossy(&buf)]))
}

fn import_file(db: &mut Connection, path: &Path, rules: &Rules) -> Result<(usize, usize)> {
    let mut file = File::open(path)?;
    let size = file.metadata()?.len();
    let file_key = key(&[&path.canonicalize()?.to_string_lossy()]);
    let checkpoint = db
        .query_row(
            "SELECT offset,fingerprint FROM imports WHERE file_key=?",
            [&file_key],
            |r| Ok((r.get::<_, u64>(0)?, r.get::<_, String>(1)?)),
        )
        .optional()?;
    let mut offset = 0;
    let mut session = String::new();
    let mut turn = String::new();
    if let Some((n, state)) = checkpoint {
        let parts: Vec<_> = state.split(':').collect();
        if n <= size && parts.len() == 3 && boundary(&mut file, n)? == parts[0] {
            if n == size {
                return Ok((0, 0));
            }
            offset = n;
            session = parts[1].into();
            turn = parts[2].into();
        }
    }
    file.seek(SeekFrom::Start(offset))?;
    let mut reader = BufReader::new(file);
    let mut line = Vec::new();
    let mut count = 0;
    let mut skipped = 0;
    let mut pending = vec![];
    loop {
        line.clear();
        let n = reader.by_ref().take(LIMIT).read_until(b'\n', &mut line)? as u64;
        if n == 0 {
            break;
        }
        if !line.ends_with(b"\n") {
            if n < LIMIT {
                break;
            }
            let mut len = n;
            loop {
                line.clear();
                let n = reader.by_ref().take(LIMIT).read_until(b'\n', &mut line)? as u64;
                len += n;
                if line.ends_with(b"\n") || n < LIMIT {
                    break;
                }
            }
            if !line.ends_with(b"\n") {
                break;
            }
            offset += len;
            skipped += 1;
            continue;
        }
        offset += n;
        let Ok(row) = serde_json::from_slice::<Value>(&line) else {
            skipped += 1;
            continue;
        };
        let p = &row["payload"];
        match field(&row, "type") {
            "session_meta" => {
                if p.get("forked_from_id").is_some_and(|v| !v.is_null())
                    || p["source"].get("subagent").is_some()
                    || field(p, "source") == "subagent"
                {
                    return Ok((0, 1));
                }
                if !field(p, "id").is_empty() {
                    session = key(&[field(p, "id")]);
                }
            }
            "turn_context" | "event_msg"
                if !session.is_empty()
                    && !field(p, "turn_id").is_empty()
                    && (field(&row, "type") == "turn_context"
                        || field(p, "type") == "task_started") =>
            {
                turn = key(&[&session, field(p, "turn_id")]);
            }
            "response_item" if !session.is_empty() && !turn.is_empty() => {
                let Some(cmd) = command(p) else {
                    continue;
                };
                let labels = rules.tags(&cmd);
                let id = field(p, "call_id");
                if labels.is_empty() || id.is_empty() {
                    continue;
                }
                let Some(ts) = db.query_row(
                    "SELECT CAST((julianday(?)-2440587.5)*86400000 AS INTEGER)",
                    [field(&row, "timestamp")],
                    |r| r.get::<_, Option<i64>>(0),
                )?
                else {
                    skipped += 1;
                    continue;
                };
                pending.push((session.clone(), turn.clone(), key(&[id]), ts, labels));
            }
            _ => (),
        }
    }
    let fingerprint = format!("{}:{session}:{turn}", boundary(reader.get_mut(), offset)?);
    let tx = db.transaction()?;
    for (s, t, c, at, labels) in pending {
        count += Call {
            session: &s,
            turn: &t,
            call: &c,
            origin: "history",
            at,
            ok: None,
        }
        .record(&tx, &labels)?;
    }
    tx.execute(
        "INSERT INTO imports VALUES(?,?,?) ON CONFLICT(file_key) DO UPDATE SET
                offset=excluded.offset,fingerprint=excluded.fingerprint",
        params![file_key, offset, fingerprint],
    )?;
    tx.commit()?;
    Ok((count, skipped))
}

pub fn ingest(path: &Path, rules: &Rules) -> Result<Value> {
    if rules.is_empty() {
        return Err("configure local event labels in _events.toml before importing".into());
    }
    let mut files = vec![];
    enumerate(path, &mut files)?;
    if files.is_empty() {
        return Err("expected a JSONL file or a directory containing JSONL".into());
    }
    files.sort_unstable();
    let mut db = crate::store::open()?;
    let (mut count, mut skipped) = (0, 0);
    for file in &files {
        let (n, k) = import_file(&mut db, file, rules)?;
        count += n;
        skipped += k;
    }
    Ok(json!({"files":files.len(),"new_events":count,"skipped":skipped}))
}
