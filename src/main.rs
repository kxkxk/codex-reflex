mod catalog;
mod events;
mod hooks;
mod import;
mod store;

use serde_json::json;
use std::env;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::Command;

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;
const HELP: &str = "reflex · deterministic local tasks

  list [--json] | match TEXT | do TEXT [ARGS...]
  PLUGIN [ARGS...]
  stats [--daily] | report [--day YYYY-MM-DD]
  feedback PLUGIN LABEL [--id KEY | --new] | recent
  ingest JSONL_OR_DIRECTORY | learn [--emit DIR] | run RECIPE
  evolve PLUGIN [--promote]
  rollback PLUGIN | pause PLUGIN | resume PLUGIN
  hook                   read one Codex hook event from stdin

Use COMMAND --help for plugin and analysis options.";

fn root() -> Result<PathBuf> {
    let exe = env::current_exe()?;
    let parent = exe.parent().ok_or("missing launcher path")?;
    // Only resolve relative to this executable. Never search the caller's cwd.
    for path in [parent.join(".."), parent.join("../..")] {
        if path.join("runtime/cli.py").is_file() {
            return Ok(path.canonicalize()?);
        }
    }
    Err("missing runtime next to the binary, run from a built tree or install the directory".into())
}

fn run(mut args: Vec<String>) -> Result<()> {
    let Some(sub) = args.first().map(String::as_str) else {
        println!("{HELP}");
        return Ok(());
    };
    if matches!(sub, "-h" | "--help" | "help") {
        println!("{HELP}");
        return Ok(());
    }
    if matches!(sub, "--version" | "-V") {
        println!("reflex {}", env!("CARGO_PKG_VERSION"));
        return Ok(());
    }
    let dir = catalog::directory()?;
    if sub == "ingest" && args.len() == 2 {
        println!(
            "{}",
            import::ingest(Path::new(&args[1]), &events::Rules::load(&dir)?)?
        );
        return Ok(());
    }
    let plugins = catalog::load(&dir)?;
    match sub {
        "list" => return catalog::list(&plugins, &args[1..]),
        "hook" => {
            println!("{}", hooks::handle(&dir, &plugins, &hooks::read_event()?)?);
            return Ok(());
        }
        "match" | "do" if args.len() >= 2 => {
            let mut candidates = catalog::classify(&plugins, &args[1], None)?;
            if !candidates.is_empty() && store::path()?.is_file() {
                candidates = catalog::classify(&plugins, &args[1], Some(&store::open()?))?;
            }
            let hits: Vec<_> = candidates
                .iter()
                .filter(|o| o.hit)
                .map(|o| o.plugin)
                .collect();
            if sub == "match" {
                if args.len() != 2 {
                    return Err("quote the text as a single argument".into());
                }
                println!("{}", json!({"matches":hits,"opportunities":candidates}));
                return Ok(());
            }
            if hits.len() != 1 || args.iter().skip(2).any(|a| a.starts_with("--ap")) {
                return Err(
                    "expected one unambiguous match; pass write options directly to the plugin"
                        .into(),
                );
            }
            // Natural language selects a plugin only. All operands stay separate.
            args.splice(..2, [hits[0].to_string()]);
        }
        _ => (),
    }
    drop(store::open()?);
    let err = Command::new("python3.11")
        .args(["-I", "-B"])
        .arg(root()?.join("runtime/cli.py"))
        .env("REFLEX_PLUGINS", dir)
        .arg(store::path()?)
        .args(args)
        .exec();
    Err(err.into())
}

fn main() {
    let args: Vec<_> = env::args().skip(1).collect();
    let is_hook = args.first().is_some_and(|s| s == "hook");
    if let Err(e) = run(args) {
        if is_hook {
            // Fail open without echoing malformed input (it could include secrets).
            println!("{{}}");
            eprintln!("reflex: hook skipped");
        } else {
            eprintln!("reflex: {e}");
            std::process::exit(2);
        }
    }
}
