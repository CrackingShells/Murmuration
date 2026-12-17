//! The plugin's profile, as the hooks read it (`handback.hook_profile`): the agent prefix, and per role the budget, the time and whether a hand-back needs a report.
//!
//! `profile.json` is read once per process from `$CLAUDE_PLUGIN_ROOT` with this crate's own JSON reader. A profile that is missing or that does not have the shape the hooks need
//! is not an error: the hooks run on the research defaults below, and `note` logs that once per lab. The defaults are the one place the crate names a plugin.

use crate::hook::{harness_dir, log_line, Rec, J};
use crate::json::{self, Value};
use crate::text::{self, text};
use std::path::Path;
use std::sync::OnceLock;

const FILE: &str = "profile.json";
const MARKER: &str = "profile.logged";
/// The research defaults: prefix, then (role, budget in USD, time in minutes, hand-back needs a report).
const RESEARCH_PREFIX: &str = "murmuration:";
const RESEARCH_ROLES: [(&str, f64, f64, bool); 4] = [("explorer", 3.0, 20.0, true), ("author", 3.0, 20.0, false), ("reproducer", 2.0, 15.0, false), ("proof-adversary", 2.0, 15.0, false)];
/// The budget and the time of a role the profile does not list.
const OTHER_USD: f64 = 2.0;
const OTHER_MIN: f64 = 15.0;

/// The values of the profile the hooks use.
#[derive(Debug, Clone)]
pub(crate) struct Profile {
    /// The agent type prefix, such as `<name>:`.
    pub prefix: String,
    /// The prefix's length in characters.
    pub prefix_len: usize,
    roles: Vec<(String, f64, f64, bool)>,
    /// `missing` or `unreadable` when the values are the research defaults.
    pub problem: Option<&'static str>,
    path: String,
}

impl Profile {
    fn research(problem: Option<&'static str>, path: String) -> Self {
        let roles = RESEARCH_ROLES.iter().map(|(r, b, t, c)| ((*r).to_string(), *b, *t, *c)).collect();
        Self { prefix: RESEARCH_PREFIX.to_string(), prefix_len: text(RESEARCH_PREFIX).len(), roles, problem, path }
    }

    fn role(&self, name: &str) -> Option<&(String, f64, f64, bool)> {
        self.roles.iter().find(|r| r.0 == name)
    }

    /// The budget in USD of a role.
    pub(crate) fn usd(&self, role: &str) -> f64 {
        self.role(role).map_or(OTHER_USD, |r| r.1)
    }

    /// The time in minutes of a role.
    pub(crate) fn minutes(&self, role: &str) -> f64 {
        self.role(role).map_or(OTHER_MIN, |r| r.2)
    }

    /// True when `agent_type` is `<prefix><role>` for a role whose hand-back needs a report.
    pub(crate) fn needs_report(&self, agent_type: &[u32]) -> bool {
        text::starts(agent_type, &self.prefix) && self.role(&text::string(&agent_type[self.prefix_len..])).is_some_and(|r| r.3)
    }
}

fn number(v: Option<&Value>) -> Option<f64> {
    let x = match v? {
        Value::Int(s) => s.parse::<f64>().ok().filter(|x| x.is_finite())?,
        Value::Float(f) => *f,
        _ => return None,
    };
    (x > 0.0).then_some(x)
}

fn named(v: Option<&Value>) -> Option<String> {
    match v? {
        Value::Str(t) if !t.is_empty() => Some(text::string(t)),
        _ => None,
    }
}

fn parse(raw: &[u8]) -> Option<Profile> {
    let raw = raw.strip_prefix(b"\xef\xbb\xbf").unwrap_or(raw);
    let data = json::loads(std::str::from_utf8(raw).ok()?).ok()?;
    named(data.get("name"))?;
    let prefix = named(data.get("prefix"))?;
    let Some(Value::Obj(table)) = data.get("roles") else {
        return None;
    };
    let mut roles = Vec::new();
    for (name, v) in table {
        let check = match v.get("handback_check") {
            Some(Value::Str(t)) if *t == text("report") => true,
            Some(Value::Str(t)) if *t == text("none") => false,
            _ => return None,
        };
        roles.push((text::string(name), number(v.get("budget_usd"))?, number(v.get("time_min"))?, check));
    }
    if roles.is_empty() {
        return None;
    }
    Some(Profile { prefix_len: text(&prefix).len(), prefix, roles, problem: None, path: String::new() })
}

/// The profile in `root`, or the research defaults with the reason.
pub(crate) fn load_profile(root: &Path) -> Profile {
    let path = root.join(FILE);
    let shown = path.to_string_lossy().into_owned();
    match std::fs::read(&path) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Profile::research(Some("missing"), shown),
        Err(_) => Profile::research(Some("unreadable"), shown),
        Ok(raw) => match parse(&raw) {
            Some(p) => Profile { path: shown, ..p },
            None => Profile::research(Some("unreadable"), shown),
        },
    }
}

/// The profile of this process: `$CLAUDE_PLUGIN_ROOT/profile.json`, read once.
pub(crate) fn get() -> &'static Profile {
    static CELL: OnceLock<Profile> = OnceLock::new();
    CELL.get_or_init(|| match std::env::var_os("CLAUDE_PLUGIN_ROOT").filter(|v| !v.is_empty()) {
        Some(root) => load_profile(Path::new(&root)),
        None => Profile::research(Some("missing"), FILE.to_string()),
    })
}

/// With a profile problem, one `profile` line in the lab's log (once per lab: a marker made atomically); never fails.
pub(crate) fn note(root: &str) {
    let p = get();
    let Some(problem) = p.problem else {
        return;
    };
    let Ok(dir) = harness_dir(root) else {
        return;
    };
    if std::fs::OpenOptions::new().write(true).create_new(true).open(dir.join(MARKER)).is_err() {
        return;
    }
    let mut r = Rec::default();
    r.set("event", J::S("profile".to_string())).set("status", J::S(problem.to_string())).set("path", J::S(p.path.clone())).set("using", J::S("research defaults".to_string()));
    let _ = log_line(root, &r);
}

#[cfg(test)]
mod tests {
    use super::*;

    fn dir(name: &str, body: Option<&str>) -> std::path::PathBuf {
        let d = std::env::temp_dir().join(format!("mf-profile-{}-{name}", std::process::id()));
        std::fs::create_dir_all(&d).unwrap();
        if let Some(b) = body {
            std::fs::write(d.join(FILE), b).unwrap();
        }
        d
    }

    #[test]
    fn reads_the_roles_the_prefix_and_the_report_flag() {
        let d = dir("ok", Some(r#"{"name": "lab", "prefix": "lab:", "roles": {"scribe": {"budget_usd": 5, "time_min": 7.5, "handback_check": "report"}, "judge": {"budget_usd": 1, "time_min": 2, "handback_check": "none"}}}"#));
        let p = load_profile(&d);
        assert!(p.problem.is_none());
        assert_eq!((p.usd("scribe"), p.minutes("scribe"), p.usd("judge"), p.usd("nobody"), p.minutes("nobody")), (5.0, 7.5, 1.0, OTHER_USD, OTHER_MIN));
        assert!(p.needs_report(&text("lab:scribe")) && !p.needs_report(&text("lab:judge")) && !p.needs_report(&text("lab:nobody")) && !p.needs_report(&text("murmuration:scribe")));
        std::fs::remove_dir_all(d).unwrap();
    }

    #[test]
    fn a_missing_or_unreadable_profile_is_the_research_defaults() {
        let bad = ["{not json", "[]", r#"{"name": "x", "prefix": "x:", "roles": {}}"#, r#"{"name": "x", "prefix": "x:", "roles": {"a": {"budget_usd": 0, "time_min": 1, "handback_check": "none"}}}"#, r#"{"name": "x", "prefix": "x:", "roles": {"a": {"budget_usd": 1, "time_min": 1, "handback_check": "maybe"}}}"#];
        for (n, body) in bad.iter().enumerate() {
            let d = dir(&format!("bad{n}"), Some(body));
            let p = load_profile(&d);
            assert_eq!((p.problem, p.prefix.as_str(), p.usd("explorer"), p.minutes("reproducer")), (Some("unreadable"), RESEARCH_PREFIX, 3.0, 15.0), "{body}");
            assert!(p.needs_report(&text("murmuration:explorer")) && !p.needs_report(&text("murmuration:author")));
            std::fs::remove_dir_all(d).unwrap();
        }
        let d = dir("none", None);
        assert_eq!(load_profile(&d).problem, Some("missing"));
        std::fs::remove_dir_all(d).unwrap();
    }
}
