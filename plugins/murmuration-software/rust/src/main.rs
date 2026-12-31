//! `murmuration`: the Murmuration plugin's hook entry points in one binary.
//!
//! ```text
//! murmuration usage --transcript <file>
//! murmuration --version
//! ```
//!
//! murmuration budget    agent budgets, time notes and the hand-off notice (no Python side); murmuration handback    the port of scripts/handback.py; murmuration git_guard    the lean front of scripts/git_guard.py; murmuration registry    the lean front of scripts/registry.py.
//! For the hooks other than `budget`, which has no Python side, an event the port does not model is handed to the Python script (`$CLAUDE_PLUGIN_ROOT/scripts/run_hook.py`) before anything is written.
//! `usage` prints what a transcript cost, as JSON: `format` (1), per model its requests, tokens by type and USD as the budget hook charges them, and `unpriced_requests`.
//! `output` is the charged count (see `metering::ModelTotals`). Exit 2 on other arguments, 1 with a message when the file cannot be read. Provisional: not yet a contract.
//! `--version` prints the release `MURMURATION_VERSION` named at compile time (CI sets it before the build), else `(unreleased build)`.

#![deny(unsafe_code)]
#![deny(warnings)]

mod budget;
mod git_guard;
mod handback;
mod hook;
mod json;
mod metering;
mod platform;
mod profile;
mod registry;
mod tables;
mod text;

use std::io::{Read, Write};
use std::process::ExitCode;

/// Stack for the decision thread: JSON nested to the interpreter's limit recurses deeply.
const STACK_BYTES: usize = 256 * 1024 * 1024;

/// Where the Python scripts are: `$CLAUDE_PLUGIN_ROOT/scripts` (Claude Code sets it for every plugin hook), and when it is not set the nearest `scripts` (or `python`, or `core/python`) folder
/// above the binary that holds `run_hook.py` and `handback.py`, so that a binary run without the variable still gives the answer of the Python hooks.
fn scripts_dir() -> Option<std::path::PathBuf> {
    if let Some(root) = std::env::var_os("CLAUDE_PLUGIN_ROOT").filter(|r| !r.is_empty()) {
        return Some(std::path::Path::new(&root).join("scripts"));
    }
    let exe = std::env::current_exe().ok()?;
    exe.ancestors().skip(1).take(8).flat_map(|dir| ["scripts", "python", "core/python"].map(|rel| dir.join(rel))).find(|d| d.join("run_hook.py").is_file() && d.join("handback.py").is_file())
}

/// The answer when the Python script cannot be run: the git guard denies (a guard that cannot look must not wave a command through), every other hook stays silent.
fn unreachable(which: &str) -> ExitCode {
    if which == "git_guard" {
        let mut o = std::io::stdout().lock();
        let _ = o.write_all(br#"{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"Git guard (genuine, sent by the hook that runs you): the guard's Python script could not be started (CLAUDE_PLUGIN_ROOT unset and no scripts folder near the binary, or no python), so this command was not checked. Safe form: ask the user to run it."}}"#);
        let _ = o.write_all(b"\n").and_then(|()| o.flush());
    }
    ExitCode::SUCCESS
}

/// Runs the Python script for an event the port does not model, with the same stdin; its stdout and exit code are ours.
fn delegate(which: &str, raw: &[u8]) -> ExitCode {
    use std::process::{Command, Stdio};
    #[cfg(feature = "testclock")]
    if let Some(p) = std::env::var_os("MURMURATION_DELEGATE_LOG") {
        if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(p) {
            let _ = writeln!(f, "{which}");
        }
    }
    let Some(scripts) = scripts_dir() else {
        return unreachable(which);
    };
    let script = scripts.join("run_hook.py");
    let mut cmd = Command::new(platform::python_cmd());
    cmd.arg("-S").arg("-I");
    #[cfg(feature = "testclock")]
    if let Some(shim) = std::env::var_os("MURMURATION_DELEGATE_SHIM") {
        // the replay's fixed clock for the Python side
        cmd.arg(shim).arg(&scripts).arg(which);
    } else {
        cmd.arg(&script).arg(which);
    }
    #[cfg(not(feature = "testclock"))]
    cmd.arg(&script).arg(which);
    let Ok(mut child) = cmd.stdin(Stdio::piped()).spawn() else {
        return unreachable(which);
    };
    if let Some(mut stdin) = child.stdin.take() {
        let _ = stdin.write_all(raw);
    }
    match child.wait().ok().and_then(|s| s.code()) {
        Some(0) | None => ExitCode::SUCCESS,
        Some(c) => ExitCode::from(u8::try_from(c).unwrap_or(1)),
    }
}

/// Runs `f` on a thread whose stack holds the deepest JSON the parser accepts.
fn on_big_stack<T: Send + 'static>(f: impl FnOnce() -> T + Send + 'static) -> std::io::Result<std::thread::Result<T>> {
    std::thread::Builder::new().stack_size(STACK_BYTES).spawn(f).map(std::thread::JoinHandle::join)
}

fn print_usage(transcript: String) -> ExitCode {
    let file = transcript.clone();
    let failure = match on_big_stack(move || {
        let prices = metering::Prices::read("."); // the local file of the folder it is run in
        for problem in &prices.problems {
            eprintln!("murmuration usage: {problem}");
        }
        metering::transcript_usage(&file, &prices).map(|t| usage_json(&t))
    }) {
        Ok(Ok(Ok(out))) => {
            println!("{out}");
            return ExitCode::SUCCESS;
        }
        Ok(Ok(Err(e))) => e.to_string(),
        Ok(Err(_)) => "the read failed".to_string(),
        Err(e) => e.to_string(),
    };
    eprintln!("murmuration usage: {transcript}: {failure}");
    ExitCode::FAILURE
}

fn usage_json(totals: &metering::Totals) -> String {
    use json::Value;
    let int = |n: i128| Value::Int(n.to_string());
    let obj = |fields: Vec<(&str, Value)>| Value::Obj(fields.into_iter().map(|(k, v)| (text::text(k), v)).collect());
    let models = totals.models.iter().map(|(name, m)| {
        let fields = vec![
            ("requests", int(m.requests.into())),
            ("input", int(m.input)),
            ("output", int(m.output)),
            ("cache_read", int(m.cache_read)),
            ("cache_write_5m", int(m.cache_write_5m)),
            ("cache_write_1h", int(m.cache_write_1h)),
            ("usd", m.usd.map_or(Value::Null, Value::Float)),
        ];
        (name.clone(), obj(fields))
    });
    let mut out = String::new();
    json::dump(&obj(vec![("format", int(1)), ("models", Value::Obj(models.collect())), ("unpriced_requests", int(totals.unpriced.into()))]), &mut out);
    out
}

fn run_hook(which: &'static str) -> ExitCode {
    let mut raw = Vec::new();
    if std::io::stdin().read_to_end(&mut raw).is_err() {
        return ExitCode::SUCCESS;
    }
    let input = raw.clone();
    let worker = on_big_stack(move || {
        let Ok(s) = String::from_utf8(input) else {
            return Ok(None);
        };
        let s = if s.is_empty() { String::from("{}") } else { s };
        let Ok(event) = json::loads(&s) else {
            return Ok(None);
        };
        match which {
            "budget" => budget::run(&event).map_err(hook::Stop::from),
            "git_guard" => git_guard::run(&event),
            "registry" => registry::run(&event),
            _ => handback::run(&event),
        }
    });
    match worker {
        Ok(Ok(Ok(Some(out)))) => {
            let mut o = std::io::stdout().lock();
            let _ = o.write_all(out.as_bytes()).and_then(|()| o.flush());
            ExitCode::SUCCESS
        }
        Ok(Ok(Ok(None) | Err(hook::Stop::Silent))) => ExitCode::SUCCESS,
        // `budget` has no Python side: a panic or a thread that cannot start ends it silently
        _ if which == "budget" => ExitCode::SUCCESS,
        Ok(Ok(Err(hook::Stop::Delegate))) | Ok(Err(_)) | Err(_) => delegate(which, &raw),
    }
}

fn usage_error() -> ExitCode {
    eprintln!("usage: murmuration budget | handback | git_guard | registry | usage --transcript <file> | --version");
    ExitCode::from(2)
}

fn main() -> ExitCode {
    let mut args = std::env::args().skip(1);
    match args.next().as_deref() {
        Some("budget") => run_hook("budget"),
        Some("handback") => run_hook("handback"),
        Some("git_guard") => run_hook("git_guard"),
        Some("registry") => run_hook("registry"),
        Some("usage") => match (args.next().as_deref(), args.next(), args.next()) {
            (Some("--transcript"), Some(file), None) => print_usage(file),
            _ => usage_error(),
        },
        Some("--version" | "-V") => {
            // not CARGO_PKG_VERSION: the release bump rewrites plugin.json only, so CI stamps the version it is about to cut
            let version = option_env!("MURMURATION_VERSION").filter(|v| !v.is_empty());
            println!("murmuration {}", version.unwrap_or("(unreleased build)"));
            ExitCode::SUCCESS
        }
        _ => usage_error(),
    }
}
