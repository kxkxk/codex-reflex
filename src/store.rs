use crate::Result;
use rusqlite::{Connection, OptionalExtension};
use sha2::{Digest, Sha256};
use std::env;
use std::fs;
use std::os::unix::fs::{DirBuilderExt, PermissionsExt};
use std::path::PathBuf;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

pub fn key(parts: &[&str]) -> String {
    let mut h = Sha256::new();
    for part in parts {
        h.update(part.len().to_le_bytes());
        h.update(part.as_bytes());
    }
    // Local correlation IDs, not authentication tokens.
    format!("{:x}", h.finalize())[..32].into()
}

pub fn now() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis() as i64
}

pub fn path() -> Result<PathBuf> {
    let dir = if let Some(p) = env::var_os("REFLEX_HOME") {
        PathBuf::from(p)
    } else {
        let base = match env::var_os("XDG_STATE_HOME") {
            Some(s) => PathBuf::from(s),
            None => PathBuf::from(env::var("HOME")?).join(".local/state"),
        };
        base.join("codex-reflex")
    };
    if !dir.is_absolute() {
        return Err("state directory must be absolute".into());
    }
    Ok(dir.join("reflex.sqlite3"))
}

pub fn open() -> Result<Connection> {
    let db = path()?;
    let dir = db.parent().unwrap();
    fs::DirBuilder::new()
        .recursive(true)
        .mode(0o700)
        .create(dir)?;
    let meta = dir.symlink_metadata()?;
    if !meta.is_dir() || meta.permissions().mode() & 0o077 != 0 || db.is_symlink() {
        return Err("use a private (0700) state directory without symlinks".into());
    }
    let conn = Connection::open(&db)?;
    conn.busy_timeout(Duration::from_millis(1200))?;
    let version: i64 = conn.query_row("PRAGMA user_version", [], |r| r.get(0))?;
    match version {
        0 => {
            fs::set_permissions(db, fs::Permissions::from_mode(0o600))?;
            conn.execute_batch("PRAGMA journal_mode=WAL; BEGIN IMMEDIATE;")?;
            conn.execute_batch(include_str!("schema.sql"))?;
            conn.execute_batch("COMMIT")?;
        }
        1 => (),
        _ => return Err("unsupported state schema".into()),
    }
    Ok(conn)
}

#[derive(Default)]
pub struct Policy {
    pub revision: i64,
    pub paused: Option<String>,
    pub rules: Option<Vec<u16>>,
}

pub fn policy(db: &Connection, plugin: &str, version: &str) -> Result<Policy> {
    let row = db
        .query_row(
            "SELECT c.revision,c.paused,r.rules FROM controls c
         LEFT JOIN revisions r ON c.revision=r.id AND c.plugin=r.plugin AND c.version=r.version
         WHERE c.plugin=? AND c.version=?",
            [plugin, version],
            |r| {
                Ok((
                    r.get::<_, i64>(0)?,
                    r.get(1)?,
                    r.get::<_, Option<String>>(2)?,
                ))
            },
        )
        .optional()?;
    match row {
        None => Ok(Policy::default()),
        Some((revision, paused, raw)) => {
            if revision != 0 && raw.is_none() {
                return Err("missing active revision".into());
            }
            Ok(Policy {
                revision,
                paused,
                rules: raw.map(|s| serde_json::from_str(&s)).transpose()?,
            })
        }
    }
}
