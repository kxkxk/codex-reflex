//! One lossy classifier for live hooks and historical calls. Never run shell text.
use crate::store::key;
use crate::Result;
use rusqlite::{params, Connection};
use serde::Deserialize;
use serde_json::Value;
use std::{fs, path::Path};

pub fn field<'a>(v: &'a Value, name: &str) -> &'a str {
    v.get(name).and_then(Value::as_str).unwrap_or_default()
}

#[derive(Default, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Rules {
    #[serde(default)]
    event: Vec<Event>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Event {
    tool: String,
    tag: String,
    #[serde(default)]
    args: Vec<String>,
}

impl Rules {
    pub fn load(dir: &Path) -> Result<Self> {
        let path = dir.join("_events.toml");
        if !path.try_exists()? {
            return Ok(Self::default());
        }
        let rules: Self = toml::from_str(&fs::read_to_string(path)?)?;
        if rules.event.iter().any(|e| {
            e.tool.is_empty()
                || e.tag.is_empty()
                || e.tag.len() > 48
                || !e
                    .tag
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"_.-".contains(&b))
        }) {
            return Err("invalid local event label".into());
        }
        Ok(rules)
    }

    pub fn is_empty(&self) -> bool {
        self.event.is_empty()
    }

    fn tag(&self, segment: &str) -> Option<&str> {
        let mut words = segment
            .split_ascii_whitespace()
            .skip_while(|s| matches!(*s, "sudo" | "command" | "env" | "time") || s.contains('='));
        let tool = words.next()?.rsplit('/').next()?;
        let args: Vec<_> = words.take(20).collect();
        self.event
            .iter()
            .find(|e| e.tool == tool && e.args.iter().all(|a| args.contains(&a.as_str())))
            .map(|e| e.tag.as_str())
    }

    pub fn tags(&self, command: &str) -> Vec<&str> {
        let mut out = vec![];
        for part in command.split([';', '&', '|', '\n']) {
            if let Some(t) = self.tag(part) {
                if out.last() != Some(&t) {
                    out.push(t);
                }
            }
            if out.len() >= 24 {
                break;
            }
        }
        out
    }
}

pub struct Call<'a> {
    pub session: &'a str,
    pub turn: &'a str,
    pub call: &'a str,
    pub at: i64,
    pub origin: &'static str,
    pub ok: Option<bool>,
}

impl Call<'_> {
    pub fn record(&self, db: &Connection, tags: &[&str]) -> Result<usize> {
        if self.session.is_empty() || self.turn.is_empty() || self.call.is_empty() {
            return Ok(0);
        }
        let mut inserted = 0;
        for (i, tag) in tags.iter().enumerate() {
            let id = key(&[self.session, self.call, &i.to_string()]);
            // A compound shell's exit status does not describe every subcommand.
            let ok = if tags.len() == 1 { self.ok } else { None };
            let new = db.execute(
                "INSERT OR IGNORE INTO events(id,session,turn,at,tag,ok,origin) VALUES (?,?,?,?,?,?,?)",
                params![id,self.session,self.turn,self.at,tag,ok,self.origin])?;
            inserted += new;
            if new == 0 && ok.is_some() {
                db.execute(
                    "UPDATE events SET ok=?,origin='hook' WHERE id=? AND tag=? AND ok IS NULL",
                    params![ok, id, tag],
                )?;
            }
        }
        Ok(inserted)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn command_names_only() {
        let rules: Rules = toml::from_str(
            r#"
            [[event]]
            tool="tool-a"
            args=["show"]
            tag="a"
            [[event]]
            tool="tool-b"
            tag="b"
        "#,
        )
        .unwrap();
        assert_eq!(rules.tags("tool-a show item && tool-b file"), ["a", "b"]);
        assert!(rules.tags("echo tool-a show; tool-a unknown").is_empty());
        assert!(Rules::default().tags("tool-a show").is_empty());
    }
}
