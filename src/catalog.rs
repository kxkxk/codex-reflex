use crate::{store, Result};
use rusqlite::Connection;
use serde::{Deserialize, Serialize};
use std::path::{Path, PathBuf};
use std::{env, fs};

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Plugin {
    pub name: String,
    pub version: String,
    pub hint: String,
    // Presentation and local tool associations stay out of the legacy JSON.
    #[serde(default, skip_serializing)]
    pub summary: Option<String>,
    #[serde(default, skip_serializing)]
    pub before: Vec<String>,
    pub topics: Vec<String>,
    pub exclude: Vec<String>,
    pub signals: Vec<Vec<String>>,
    pub rules: Vec<u16>,
}

#[derive(Serialize)]
pub struct Opportunity<'a> {
    pub plugin: &'a str,
    pub version: &'a str,
    pub hint: &'a str,
    pub mask: u16,
    pub hit: bool,
    pub paused: Option<String>,
    pub revision: i64,
}

pub fn directory() -> Result<PathBuf> {
    let path = if let Some(p) = env::var_os("REFLEX_PLUGINS") {
        PathBuf::from(p)
    } else {
        let base = match env::var_os("XDG_DATA_HOME") {
            Some(p) if !p.is_empty() => PathBuf::from(p),
            _ => PathBuf::from(env::var("HOME")?).join(".local/share"),
        };
        base.join("codex-reflex/plugins")
    };
    if !path.is_absolute() {
        return Err("REFLEX_PLUGINS must be an absolute path".into());
    }
    Ok(path)
}

pub fn load(dir: &Path) -> Result<Vec<Plugin>> {
    let mut plugins = vec![];
    if !dir.try_exists()? {
        return Ok(plugins);
    }
    for item in fs::read_dir(dir)? {
        let dir = item?.path();
        let file = dir.join("match.toml");
        if !file.is_file() {
            continue;
        }
        let p: Plugin = toml::from_str(&fs::read_to_string(&file)?)?;
        if dir.file_name().and_then(|n| n.to_str()) != Some(&p.name)
            || !p
                .name
                .bytes()
                .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
            || p.version.is_empty()
            || p.version.chars().any(char::is_control)
            || p.signals.len() > 12
            || p.signals.is_empty()
            || p.topics.is_empty()
            || p.rules.is_empty()
            || p.rules
                .iter()
                .any(|m| *m == 0 || *m >= 1 << p.signals.len())
            || p.signals.iter().any(|s| s.is_empty())
            || p.topics
                .iter()
                .chain(p.exclude.iter())
                .chain(p.signals.iter().flatten())
                .any(String::is_empty)
        {
            return Err("invalid plugin manifest".into());
        }
        plugins.push(p);
    }
    plugins.sort_by(|a, b| a.name.cmp(&b.name));
    Ok(plugins)
}

pub fn excluded(t: &str) -> bool {
    [
        "先做方案",
        "只做方案",
        "先讨论",
        "只讨论",
        "先别",
        "别执行",
        "不要",
        "不用",
        "不需要",
        "禁止",
        "不连接",
        "别连",
        "别画",
        "无需",
        "举个例子",
        "比如",
        "假如",
        "先分析",
        "仅讨论",
        "为什么",
        "怎么画",
        "如何",
        "示例",
        "写一个插件",
        "不要执行",
        "do not ",
        "don't ",
        "without ",
        "example:",
        "how to ",
        "plan only",
        "```",
    ]
    .iter()
    .any(|word| t.contains(word))
}

pub fn classify<'a>(
    plugins: &'a [Plugin],
    text: &str,
    db: Option<&Connection>,
) -> Result<Vec<Opportunity<'a>>> {
    let t = text.to_lowercase();
    if t.len() > 8192 || excluded(&t) {
        return Ok(vec![]);
    }
    let has = |words: &Vec<String>| words.iter().any(|w| t.contains(w));
    let mut result = vec![];
    for p in plugins {
        if !has(&p.topics) || has(&p.exclude) {
            continue;
        }
        let mask = p
            .signals
            .iter()
            .enumerate()
            .fold(0, |v, (i, s)| v | ((has(s) as u16) << i));
        let policy = match db {
            Some(db) => store::policy(db, &p.name, &p.version)?,
            None => store::Policy::default(),
        };
        let rules = policy.rules.as_ref().unwrap_or(&p.rules);
        let hit = policy.paused.is_none() && rules.iter().any(|&r| r != 0 && mask & r == r);
        result.push(Opportunity {
            plugin: &p.name,
            version: &p.version,
            hint: &p.hint,
            mask,
            hit,
            paused: policy.paused,
            revision: policy.revision,
        });
    }
    Ok(result)
}

pub fn list(plugins: &[Plugin], options: &[String]) -> Result<()> {
    match options {
        [] => {
            if plugins.is_empty() {
                println!("暂无已安装的反射");
            }
            let width = plugins.iter().map(|p| p.name.len()).max().unwrap_or(0);
            for p in plugins {
                let summary = p.summary.as_deref().unwrap_or(&p.hint);
                let line = summary.split_whitespace().collect::<Vec<_>>().join(" ");
                let version = p.version.trim_start_matches('v');
                println!("{:<width$}  v{}  {}", p.name, version, line);
            }
        }
        [flag] if flag == "--json" => println!("{}", serde_json::to_string(plugins)?),
        [flag] if matches!(flag.as_str(), "-h" | "--help") => println!("reflex list [--json]"),
        _ => return Err("usage: reflex list [--json]".into()),
    }
    Ok(())
}
