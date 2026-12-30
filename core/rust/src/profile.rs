//! The plugin's profile, as the hooks read it (`handback.hook_profile`): the agent prefix, and per role the budget, the time and whether a hand-back needs a report.
//!
//! `profile.json` is read once per process from `$CLAUDE_PLUGIN_ROOT` with this crate's own JSON reader. A profile that is missing or that does not have the shape the hooks need
//! is not an error: the hooks run on the research defaults below, and `note` logs that once per lab. The defaults are the one place the crate names a plugin.

use crate::hook::{self, harness_dir, log_line, Rec, J};
use crate::json::{self, Value};
use crate::text::{self, text};
#[cfg(test)]
use std::path::Path;
use std::sync::OnceLock;

const FILE: &str = "profile.json";
const MARKER: &str = "profile.logged";
/// The research defaults (`RESEARCH_FALLBACK` in handback.py): prefix, marker, store, scratch folder, the budget and the time of an unlisted role,
/// then (role, budget in USD, time in minutes, hand-back needs a report).
/// The hand-back checks of a role: none, the findings report of the research lab, the leaf report the brief names.
const NONE: u8 = 0;
const REPORT: u8 = 1;
const LEAF_REPORT: u8 = 2;
const RESEARCH_PREFIX: &str = "murmuration-research:";
/// The pre-rename prefix, kept as an alias for one release (`prefix_aliases` in the research profile).
const RESEARCH_ALIASES: [&str; 1] = ["murmuration:"];
const RESEARCH_MARKER: &str = "__statera__";
const RESEARCH_STORE: &str = "__statera__";
const RESEARCH_SCRATCH: &str = "__instrumenta__";
const RESEARCH_OTHER: (f64, f64) = (2.0, 15.0);
const RESEARCH_ROLES: [(&str, f64, f64, u8); 4] = [("explorer", 3.0, 20.0, REPORT), ("author", 3.0, 20.0, NONE), ("reproducer", 2.0, 15.0, NONE), ("proof-adversary", 2.0, 15.0, NONE)];

/// The values of the profile the hooks use.
#[derive(Debug, Clone)]
pub(crate) struct Profile {
    /// The agent type prefix, such as `<name>:`.
    pub prefix: String,
    /// The older prefixes (`prefix_aliases`) the hooks still take as this plugin's.
    pub aliases: Vec<String>,
    /// The folder whose presence makes a directory a lab.
    pub marker: String,
    /// The folder under the lab where the records go.
    pub store: String,
    /// The folder under the lab that the start note names as scratch space.
    pub scratch: String,
    other: (f64, f64),
    roles: Vec<(String, f64, f64, u8)>,
    /// `unset`, `missing` or `unreadable` when the values are the research defaults.
    pub problem: Option<&'static str>,
    cause: &'static str,
    path: String,
}

impl Profile {
    fn research(problem: Option<&'static str>, cause: &'static str, path: String) -> Self {
        let roles = RESEARCH_ROLES.iter().map(|(r, b, t, c)| ((*r).to_string(), *b, *t, *c)).collect();
        Self {
            prefix: RESEARCH_PREFIX.to_string(),
            aliases: RESEARCH_ALIASES.iter().map(|a| (*a).to_string()).collect(),
            marker: RESEARCH_MARKER.to_string(),
            store: RESEARCH_STORE.to_string(),
            scratch: RESEARCH_SCRATCH.to_string(),
            other: RESEARCH_OTHER,
            roles,
            problem,
            cause,
            path,
        }
    }

    fn role(&self, name: &str) -> Option<&(String, f64, f64, u8)> {
        self.roles.iter().find(|r| r.0 == name)
    }

    /// The budget in USD of a role.
    pub(crate) fn usd(&self, role: &str) -> f64 {
        self.role(role).map_or(self.other.0, |r| r.1)
    }

    /// The time in minutes of a role.
    pub(crate) fn minutes(&self, role: &str) -> f64 {
        self.role(role).map_or(self.other.1, |r| r.2)
    }

    /// The length in characters of the prefix, or of the first alias, that `agent_type` starts with; None when it starts with none of them.
    /// The prefix is tried first; a prefix ends with `:`, so no prefix is the start of another.
    pub(crate) fn prefix_len_of(&self, agent_type: &[u32]) -> Option<usize> {
        std::iter::once(&self.prefix).chain(self.aliases.iter()).find(|p| text::starts(agent_type, p)).map(|p| text(p).len())
    }

    /// True when `agent_type` is `<prefix><role>` (or `<alias><role>`) for a role whose hand-back needs a report.
    pub(crate) fn needs_report(&self, agent_type: &[u32]) -> bool {
        self.prefix_len_of(agent_type).is_some_and(|n| self.role(&text::string(&agent_type[n..])).is_some_and(|r| r.3 == REPORT))
    }

    /// True when `agent_type` is `<prefix><role>` (or `<alias><role>`) for a role whose hand-back needs the leaf report its brief names.
    pub(crate) fn needs_leaf_report(&self, agent_type: &[u32]) -> bool {
        self.prefix_len_of(agent_type).is_some_and(|n| self.role(&text::string(&agent_type[n..])).is_some_and(|r| r.3 == LEAF_REPORT))
    }
}

fn number(v: Option<&Value>) -> Option<f64> {
    let x = match v? {
        Value::Int(s) => s.parse::<f64>().ok()?,
        Value::Float(f) => *f,
        _ => return None,
    };
    (x > 0.0 && x.is_finite()).then_some(x)
}

fn named(v: Option<&Value>) -> Option<String> {
    match v? {
        Value::Str(t) if !t.is_empty() => Some(text::string(t)),
        _ => None,
    }
}

fn parse(raw: &[u8]) -> Option<Profile> {
    let raw = raw.strip_prefix(b"\xef\xbb\xbf").unwrap_or(raw);
    let data = json::loads_strict(std::str::from_utf8(raw).ok()?).ok()?;
    let (name, prefix) = (named(data.get("name"))?, named(data.get("prefix"))?);
    let (marker, store, scratch) = (named(data.get("marker"))?, named(data.get("store"))?, named(data.get("scratch"))?);
    let aliases = match data.get("prefix_aliases") {
        None => Vec::new(),
        Some(Value::Arr(items)) => items.iter().map(|a| named(Some(a))).collect::<Option<Vec<_>>>()?,
        Some(_) => return None,
    };
    let other = data.get("other_role")?;
    let other = (number(other.get("budget_usd"))?, number(other.get("time_min"))?);
    let Some(Value::Obj(table)) = data.get("roles") else {
        return None;
    };
    let mut roles = Vec::new();
    for (role, v) in table {
        let check = match v.get("handback_check") {
            Some(Value::Str(t)) if *t == text("report") => REPORT,
            Some(Value::Str(t)) if *t == text("leaf_report") => LEAF_REPORT,
            Some(Value::Str(t)) if *t == text("none") => NONE,
            _ => return None,
        };
        roles.push((text::string(role), number(v.get("budget_usd"))?, number(v.get("time_min"))?, check));
    }
    if roles.is_empty() || name.is_empty() {
        return None;
    }
    Some(Profile { aliases, prefix, marker, store, scratch, other, roles, problem: None, cause: "", path: String::new() })
}

/// The profile at `path` (absolute), or the research defaults with the reason.
fn load_file(path: &str) -> Profile {
    match std::fs::read(path) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Profile::research(Some("missing"), "profile.json not found", path.to_string()),
        Err(_) => Profile::research(Some("unreadable"), "profile.json is not a valid profile", path.to_string()),
        Ok(raw) => match parse(&raw) {
            Some(p) => Profile { path: path.to_string(), ..p },
            None => Profile::research(Some("unreadable"), "profile.json is not a valid profile", path.to_string()),
        },
    }
}

/// The profile of the plugin in `root` (`$CLAUDE_PLUGIN_ROOT`), or, when there is none, the research defaults: `unset` for no root, `missing` and `unreadable` as `handback.hook_profile` has them.
pub(crate) fn load_profile(root: Option<&str>) -> Profile {
    let given = root.unwrap_or("");
    let joined = if given.is_empty() { FILE.to_string() } else { format!("{}/{FILE}", given.trim_end_matches('/')) };
    let path = hook::abspath(&joined).unwrap_or(joined);
    if given.is_empty() {
        return Profile::research(Some("unset"), "CLAUDE_PLUGIN_ROOT unset", path);
    }
    load_file(&path)
}

/// The profile of this process: `$CLAUDE_PLUGIN_ROOT/profile.json`, read once.
pub(crate) fn get() -> &'static Profile {
    static CELL: OnceLock<Profile> = OnceLock::new();
    CELL.get_or_init(|| load_profile(std::env::var("CLAUDE_PLUGIN_ROOT").ok().as_deref()))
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
    r.set("event", J::S("profile".to_string())).set("status", J::S(problem.to_string())).set("cause", J::S(p.cause.to_string()));
    r.set("path", J::S(p.path.clone())).set("using", J::S("research defaults".to_string()));
    let _ = log_line(root, &r);
}

#[cfg(test)]
mod tests {
    #[test]
    fn a_leaf_report_role_is_its_own_check() {
        let raw = br#"{"name": "lab", "prefix": "lab:", "marker": "m", "store": "s", "scratch": "x", "other_role": {"budget_usd": 1, "time_min": 1},
            "roles": {"builder": {"budget_usd": 5, "time_min": 7.5, "handback_check": "leaf_report"}, "judge": {"budget_usd": 1, "time_min": 2, "handback_check": "report"}}}"#;
        let p = parse(raw).expect("a leaf_report profile is readable");
        assert!(p.needs_leaf_report(&text("lab:builder")) && !p.needs_report(&text("lab:builder")));
        assert!(p.needs_report(&text("lab:judge")) && !p.needs_leaf_report(&text("lab:judge")) && !p.needs_leaf_report(&text("other:builder")));
    }

    use super::*;

    fn dir(name: &str, body: Option<&[u8]>) -> String {
        let d = std::env::temp_dir().join(format!("mf-profile-{}-{name}", std::process::id()));
        std::fs::create_dir_all(&d).unwrap();
        if let Some(b) = body {
            std::fs::write(d.join(FILE), b).unwrap();
        }
        d.to_string_lossy().into_owned()
    }

    const GOOD: &str = r#"{"name": "lab", "prefix": "lab:", "prefix_aliases": ["old:"], "marker": "__m__", "store": "__s__", "scratch": "__x__", "other_role": {"budget_usd": 1, "time_min": 4},
        "roles": {"scribe": {"budget_usd": 5, "time_min": 7.5, "handback_check": "report"}, "judge": {"budget_usd": 1, "time_min": 2, "handback_check": "none"}}}"#;

    #[test]
    fn reads_the_roles_the_prefix_the_folders_and_the_report_flag() {
        let d = dir("ok", Some(GOOD.as_bytes()));
        let p = load_profile(Some(&d));
        assert!(p.problem.is_none());
        assert_eq!((p.marker.as_str(), p.store.as_str(), p.scratch.as_str()), ("__m__", "__s__", "__x__"));
        assert_eq!((p.usd("scribe"), p.minutes("scribe"), p.usd("judge"), p.usd("nobody"), p.minutes("nobody")), (5.0, 7.5, 1.0, 1.0, 4.0));
        assert!(p.needs_report(&text("lab:scribe")) && !p.needs_report(&text("lab:judge")) && !p.needs_report(&text("lab:nobody")) && !p.needs_report(&text("murmuration:scribe")));
        assert!(p.needs_report(&text("old:scribe")) && !p.needs_report(&text("old:judge")) && p.prefix_len_of(&text("lab:x")) == Some(4) && p.prefix_len_of(&text("old:x")) == Some(4) && p.prefix_len_of(&text("lab")).is_none());
        std::fs::remove_dir_all(d).unwrap();
    }

    #[test]
    fn a_bom_is_dropped() {
        let mut body = b"\xef\xbb\xbf".to_vec();
        body.extend_from_slice(GOOD.as_bytes());
        let d = dir("bom", Some(&body));
        assert!(load_profile(Some(&d)).problem.is_none());
        std::fs::remove_dir_all(d).unwrap();
    }

    #[test]
    fn every_state_without_a_readable_profile_is_the_research_defaults() {
        let dup = GOOD.replace(r#""name": "lab""#, r#""name": "lab", "name": "x""#);
        let nan = GOOD.replace("5,", "NaN,");
        let no_other = GOOD.replace("other_role", "other");
        let bad_alias = GOOD.replace(r#"["old:"]"#, r#""old:""#);
        let bad_alias_item = GOOD.replace(r#"["old:"]"#, "[3]");
        let zero = GOOD.replace(r#""budget_usd": 5"#, r#""budget_usd": 0"#);
        for (n, body) in ["{not json", "[]", &dup, &nan, &no_other, &zero, &bad_alias, &bad_alias_item, r#"{"name": "x", "prefix": "x:", "roles": {}}"#].iter().enumerate() {
            let d = dir(&format!("bad{n}"), Some(body.as_bytes()));
            let p = load_profile(Some(&d));
            assert_eq!((p.problem, p.prefix.as_str(), p.usd("explorer"), p.minutes("nobody")), (Some("unreadable"), RESEARCH_PREFIX, 3.0, 15.0), "{body}");
            assert!(p.needs_report(&text("murmuration-research:explorer")) && p.needs_report(&text("murmuration:explorer")) && !p.needs_report(&text("murmuration:author")));
            std::fs::remove_dir_all(d).unwrap();
        }
        let d = dir("none", None);
        assert_eq!(load_profile(Some(&d)).problem, Some("missing"));
        std::fs::remove_dir_all(d).unwrap();
        let p = load_profile(None);
        assert_eq!((p.problem, p.cause), (Some("unset"), "CLAUDE_PLUGIN_ROOT unset"));
        assert!(Path::new(&p.path).is_absolute() && p.path.ends_with(FILE));
        let shipped = Path::new(env!("CARGO_MANIFEST_DIR")).ancestors().map(|a| a.join("plugins/murmuration-research")).find(|a| a.is_dir()).unwrap();
        let shipped = load_profile(shipped.to_str());
        assert_eq!(shipped.problem, None);
        let values = |p: &Profile| (p.prefix.clone(), p.aliases.clone(), p.marker.clone(), p.store.clone(), p.scratch.clone(), p.other, p.roles.clone());
        assert_eq!(values(&p), values(&shipped), "the defaults (left) and the shipped research profile (right)");
    }
}
