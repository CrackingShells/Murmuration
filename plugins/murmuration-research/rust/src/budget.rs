//! `budget`: notes at 50, 75, 87.5, 93.75 and 100+ percent, the 150 percent block, dispatch records, raises.
//!
//! It prints the hook's answer, always exits 0, and writes `<store>/harness.jsonl` and the state files. It has no Python side: a value it cannot read
//! counts as absent and is logged, and nothing here can ask for a delegation (the hook fails only with an I/O error).

use crate::hook::{self, harness_dir, log_line, make_harness, now, opt_text, path_text, round, Num, Rec, J};
use crate::json::{self, Value};
use crate::metering::{agent_usage, context_size, note_main_endpoint, Agent, Prices, Spend, Start, Usage};
use crate::platform::{self, plain_open, replace};
use crate::profile;
use crate::text::{self, text, Text};
use std::fs::File;
use std::io;
use std::path::{Path, PathBuf};

const SCHEDULE: [f64; 4] = [0.5, 0.75, 0.875, 0.9375];
const OVER_AT: f64 = 1.0;
const HARD_AT: f64 = 1.5;
const HALT_AFTER: i64 = 3;
const PENDING_TTL: f64 = 600.0;
const FLOOR_USD: f64 = 0.30;
const FLOOR_MIN: f64 = 3.0;
const BASIS: &str = "input and cache exact; output = max(recorded, content chars / 1.3)";
const OVER_SENTENCE: &str = "If one or two more steps finish the result, finish it. Otherwise hand back now: what you have, what is missing, and what more budget would buy.";

/// The event's fields. One of a type the platform does not send counts as absent, and is named in `unreadable` if an event that logs those names can carry it.
struct Ev {
    cwd: Option<String>,
    kind: Option<String>,
    tool_name: Option<String>,
    agent_id: Option<Text>,
    agent_type: Option<Text>,
    tool_input: Option<Value>,
    tool_use_id: Option<Text>,
    /// `tool_response.agentId` of an Agent call's answer: a non-empty string, else nothing.
    answer_agent: Option<Text>,
    transcript_path: Option<Text>,
    agent_transcript_path: Option<Text>,
    mode: Option<Text>,
    handback_in_batch: bool,
    unreadable: Vec<&'static str>,
}

/// The string at `key`; a value of another type is named in `bad`.
fn string_field(v: &Value, key: &'static str, bad: &mut Vec<&'static str>) -> Option<Text> {
    opt_text(v.get(key)).map_or_else(
        |_| {
            bad.push(key);
            None
        },
        |t| t.cloned(),
    )
}

/// `string_field` of a string that becomes part of a path or a comparison: it must be fit for a path.
fn path_field(v: &Value, key: &'static str, bad: &mut Vec<&'static str>) -> Option<Text> {
    let t = string_field(v, key, bad)?;
    if path_text(&t).is_err() {
        bad.push(key);
        return None;
    }
    Some(t)
}

fn event(v: &Value) -> Ev {
    let mut bad = Vec::new();
    let handback_in_batch = match v.get("tool_calls") {
        Some(Value::Arr(items)) => items.iter().any(|c| matches!(c.get("tool_name"), Some(Value::Str(t)) if text::eq(t, "SubagentHandback"))),
        _ => false,
    };
    let tool_input = v.get("tool_input").filter(|o| matches!(o, Value::Obj(_))).cloned();
    let as_string = |t: Option<Text>| t.map(|t| text::string(&t));
    Ev {
        cwd: as_string(path_field(v, "cwd", &mut bad)),
        kind: as_string(path_field(v, "hook_event_name", &mut Vec::new())),
        tool_name: as_string(path_field(v, "tool_name", &mut Vec::new())),
        agent_id: path_field(v, "agent_id", &mut bad).filter(|t| !t.is_empty()),
        agent_type: string_field(v, "agent_type", &mut bad),
        tool_input,
        tool_use_id: string_field(v, "tool_use_id", &mut bad),
        answer_agent: match v.get("tool_response") {
            Some(r @ Value::Obj(_)) => match r.get("agentId") {
                Some(Value::Str(t)) if !t.is_empty() => Some(t.clone()),
                _ => None,
            },
            _ => None,
        },
        transcript_path: path_field(v, "transcript_path", &mut bad),
        agent_transcript_path: path_field(v, "agent_transcript_path", &mut bad),
        mode: string_field(v, "permission_mode", &mut bad),
        handback_in_batch,
        unreadable: bad,
    }
}

/// One line per value that was skipped. The dispatch, each start and each stop of an agent write them, and a start for a dispatch record it cannot read: a value
/// that stays unreadable is logged again each time, a brief's figure at dispatch, start and stop, then at every resume.
fn log_unreadable(root: &str, who: &Rec, what: &[&str]) -> io::Result<()> {
    for w in what {
        let mut r = who.clone();
        r.set("event", J::S("unreadable".into())).set("what", J::S((*w).into()));
        log_line(root, &r)?;
    }
    Ok(())
}

// ---- the brief's lines ----

/// The first line that is `<prefix><figure>` (`^<prefix>(\d+(?:\.\d+)?)[ \t]*$`, multiline), and its figure.
fn figure_line<'a>(t: &'a [u32], prefix: &str) -> Option<(&'a [u32], &'a [u32])> {
    let pre = text(prefix);
    for line in t.split(|&c| c == 10) {
        if !line.starts_with(&pre) {
            continue;
        }
        let rest = &line[pre.len()..];
        let mut i = 0;
        let digits = |i: &mut usize| {
            let s = *i;
            while *i < rest.len() && text::is_digit(rest[*i]) {
                *i += 1;
            }
            *i - s
        };
        if digits(&mut i) == 0 {
            continue;
        }
        if i < rest.len() && rest[i] == 46 {
            let save = i;
            i += 1;
            if digits(&mut i) == 0 {
                i = save;
            }
        }
        if !rest[i..].iter().all(|&c| c == 32 || c == 9) {
            continue;
        }
        return Some((line, &rest[..i]));
    }
    None
}

/// What the first figure line of `prefix` holds: `None` without one, `Some(None)` for a figure that cannot be read (other digits than ASCII, too large, or too small to divide by).
fn line_figure(t: &[u32], prefix: &str) -> Option<Option<f64>> {
    let (_, num) = figure_line(t, prefix)?;
    let s: String = num.iter().filter_map(|&c| char::from_u32(c)).collect();
    Some(s.parse::<f64>().ok().filter(|&x| x.is_finite() && (x == 0.0 || x >= 1e-6)))
}

const FIGURES: [&str; 2] = ["Budget: USD ", "Time: min "];

/// The USD and the minutes a coordinator's message adds: its figure lines, when readable and above zero.
fn raise_in(t: &[u32]) -> [Option<f64>; 2] {
    FIGURES.map(|p| line_figure(t, p).flatten().filter(|&x| x > 0.0))
}

/// Of a coordinator's message that raises a limit, the figure lines (all `raise_in` reads); and whether a figure of it cannot be read.
pub(crate) fn pick_raise(t: &[u32]) -> (Option<Text>, bool) {
    let unreadable = FIGURES.iter().any(|p| line_figure(t, p) == Some(None));
    if raise_in(t) == [None, None] {
        return (None, unreadable);
    }
    let lines: Vec<Text> = FIGURES.iter().filter_map(|p| figure_line(t, p)).map(|(line, _)| line.to_vec()).collect();
    (Some(text::join_with(&lines, '\n')), unreadable)
}

/// The figure a brief sets and whether it set it.
fn figure(brief: &[u32], prefix: &str, default: f64) -> (f64, bool) {
    match line_figure(brief, prefix).flatten() {
        Some(x) if x > 0.0 => (x, true),
        _ => (default, false),
    }
}

/// The names of the brief's figures that cannot be read.
fn unreadable_figures(brief: &[u32]) -> Vec<&'static str> {
    FIGURES.iter().zip(["budget_usd", "time_min"]).filter(|(p, _)| line_figure(brief, p) == Some(None)).map(|(_, name)| name).collect()
}

fn budget_for(role: &str, brief: &[u32]) -> (f64, bool) {
    figure(brief, FIGURES[0], profile::get().usd(role))
}

fn time_for(role: &str, brief: &[u32]) -> (f64, bool) {
    figure(brief, FIGURES[1], profile::get().minutes(role))
}

// ---- state ----

#[derive(Clone)]
struct St {
    role: Text,
    b: f64,
    t: f64,
    /// the point the spend is counted from
    start: Start,
    /// USD taken off the spend since `start`: what a state of 0.5.0 had counted before its agent started; else 0
    offset: f64,
    acc: f64,
    run_start: f64,
    run_open: bool,
    last_seen: f64,
    k: i64,
    raises_done: i64,
    stops: i64,
    ceil_req: i64,
    brief_read: bool,
    warned: bool,
}

/// The version of the state this binary writes, in `.harness/state/<agent_id>.json`. A state of 0.5.0, `.harness/<agent_id>.json`, has no version; it is read and left as it is.
const STATE_VERSION: i64 = 1;
const KEYS: [&str; 17] = [
    "v", "role", "B", "T", "start_requests", "start_time", "offset_usd", "acc", "run_start", "run_open", "last_seen", "k", "raises_done", "stops", "ceil_req", "brief_read", "warned",
];
const KEYS_0_5: [&str; 15] = ["role", "B", "T", "base", "base_recorded", "acc", "run_start", "run_open", "last_seen", "k", "raises_done", "stops", "ceil_req", "brief_read", "warned"];

fn dump_state(st: &St) -> String {
    let mut o = String::from("{");
    let mut first = true;
    let mut put = |k: &str, v: J| {
        if !first {
            o.push_str(", ");
        }
        first = false;
        json::dump_str(&text(k), &mut o);
        o.push_str(": ");
        hook::dump_j(&v, &mut o);
    };
    put("v", J::I(STATE_VERSION));
    put("role", J::T(st.role.clone()));
    put("B", J::F(st.b));
    put("T", J::F(st.t));
    put("start_requests", J::I(st.start.requests as i64));
    put("start_time", J::F(st.start.time));
    put("offset_usd", J::F(st.offset));
    put("acc", J::F(st.acc));
    put("run_start", J::F(st.run_start));
    put("run_open", J::B(st.run_open));
    put("last_seen", J::F(st.last_seen));
    put("k", J::I(st.k));
    put("raises_done", J::I(st.raises_done));
    put("stops", J::I(st.stops));
    put("ceil_req", J::I(st.ceil_req));
    put("brief_read", J::B(st.brief_read));
    put("warned", J::B(st.warned));
    o.push('}');
    o
}

fn num_of(v: &Value) -> Option<Num> {
    match v {
        Value::Float(x) => Some(Num::F(*x)),
        Value::Int(s) if s == "0" => Some(Num::I0),
        _ => None,
    }
}

fn float_of(v: &Value) -> Option<f64> {
    match v {
        Value::Float(x) if x.is_finite() => Some(*x),
        _ => None,
    }
}

fn int64(v: &Value) -> Option<i64> {
    match v {
        Value::Int(s) => s.parse().ok(),
        _ => None,
    }
}

fn bool_of(v: &Value) -> Option<bool> {
    match v {
        Value::Bool(b) => Some(*b),
        _ => None,
    }
}

/// The state of an object with the keys of this binary, or of 0.5.0, each of its type; nothing otherwise. A state of 0.5.0 counts every request, and the compaction calls from `now` on, less its amount at the start.
fn parse_state(v: &Value, now: f64) -> Option<St> {
    let Value::Obj(items) = v else {
        return None;
    };
    let names: Vec<String> = items.iter().map(|(k, _)| text::string(k)).collect();
    let g = |k: &str| v.get(k);
    let (start, offset) = if g("v").is_some() {
        if names != KEYS || int64(g("v")?)? != STATE_VERSION {
            return None;
        }
        let start = Start { requests: usize::try_from(int64(g("start_requests")?)?).ok()?, time: float_of(g("start_time")?)? };
        (start, float_of(g("offset_usd")?)?)
    } else {
        // 0.5.0 wrote either list; the value of `base_recorded` is ignored
        let without: Vec<&str> = KEYS_0_5.iter().copied().filter(|k| *k != "base_recorded").collect();
        if names != KEYS_0_5 && names != without {
            return None;
        }
        (Start { requests: 0, time: now }, num_of(g("base")?)?.f())
    };
    let st = St {
        role: match g("role")? {
            Value::Str(t) => t.clone(),
            _ => return None,
        },
        b: float_of(g("B")?)?,
        t: float_of(g("T")?)?,
        start,
        offset,
        acc: float_of(g("acc")?)?,
        run_start: float_of(g("run_start")?)?,
        run_open: bool_of(g("run_open")?)?,
        last_seen: float_of(g("last_seen")?)?,
        k: int64(g("k")?)?,
        raises_done: int64(g("raises_done")?)?,
        stops: int64(g("stops")?)?,
        ceil_req: int64(g("ceil_req")?)?,
        brief_read: bool_of(g("brief_read")?)?,
        warned: bool_of(g("warned")?)?,
    };
    if st.b < 1e-6 && st.b != 0.0 || st.t < 1e-6 && st.t != 0.0 || st.b < 0.0 || st.t < 0.0 {
        return None;
    }
    Some(st)
}

/// The limits a state file of either format holds.
pub(crate) struct Limits {
    pub(crate) role: Text,
    pub(crate) usd: f64,
    pub(crate) minutes: f64,
    pub(crate) active_s: f64,
}

pub(crate) fn limits(state: &Value) -> Option<Limits> {
    parse_state(state, 0.0).map(|s| Limits { role: s.role, usd: s.b, minutes: s.t, active_s: s.acc })
}

/// The state this binary writes, and the one 0.5.0 wrote.
fn state_files(root: &str, aid: &str) -> io::Result<[PathBuf; 2]> {
    let (harness, name) = (harness_dir(root)?, format!("{aid}.json"));
    Ok([harness.join("state").join(&name), harness.join(name)])
}

/// What `load_state` found: nothing (no file, not JSON, or JSON `null`), a JSON value that is not a readable state (the hook stays silent and leaves the file), or a state.
enum Loaded {
    Nothing,
    Bad,
    State(St),
}

/// The agent's state: this binary's, else the one 0.5.0 left.
fn load_state(root: &str, aid: &str, now: f64) -> io::Result<Loaded> {
    let [new, old] = state_files(root, aid)?;
    let path = if new.exists() { new } else { old };
    let Ok(bytes) = std::fs::read(&path) else {
        return Ok(Loaded::Nothing);
    };
    let Ok(s) = String::from_utf8(bytes) else {
        return Ok(Loaded::Nothing);
    };
    Ok(match json::loads(&s) {
        Ok(Value::Null) => Loaded::Nothing,
        Ok(v) => parse_state(&v, now).map_or(Loaded::Bad, Loaded::State),
        Err(text::Fault::Recursion) => Loaded::Bad,
        Err(_) => Loaded::Nothing,
    })
}

fn save_state(root: &str, aid: &str, st: &St) -> io::Result<()> {
    let [path, _] = state_files(root, aid)?;
    if let Some(folder) = path.parent() {
        std::fs::create_dir_all(folder)?;
    }
    replace(&path, dump_state(st).as_bytes())
}

// ---- the text ----

fn pct(frac: f64) -> i128 {
    let p = (frac * 100.0 + 0.5) as i128;
    if frac < 1.0 {
        p.min(99)
    } else {
        p.max(100)
    }
}

/// `used` is the priced part of the spend; `unknown` the tokens of the requests without a price, which it leaves out.
fn line(used: f64, unknown: i64, b: f64, minutes: f64, t: f64) -> String {
    let money = match unknown {
        0 => format!("Spent {used:.2} of USD {b:.2} ({}%)", pct(used / b)),
        _ if used > 0.0 => format!("Spent at least {used:.2} of USD {b:.2} ({}%), cost unknown for {unknown} tokens", pct(used / b)),
        _ => format!("Spent {unknown} tokens, cost unknown, of USD {b:.2}"),
    };
    format!("{money}; {minutes:.1} of {} min ({}%)", hook::fmt_g(t), pct(minutes / t))
}

fn note_text(used: f64, unknown: i64, b: f64, minutes: f64, t: f64, frac: f64) -> String {
    line(used, unknown, b, minutes, t) + &if frac >= OVER_AT { format!(". {OVER_SENTENCE}") } else { String::new() }
}

fn stop_text(used: f64, unknown: i64, b: f64, minutes: f64, t: f64) -> String {
    line(used, unknown, b, minutes, t) + ". Hand back now with SubagentHandback: what you have, what is missing, and what more budget would buy; do not start another item."
}

fn halt_text(used: f64, unknown: i64, b: f64, minutes: f64, t: f64) -> String {
    line(used, unknown, b, minutes, t) + ". The run ends here."
}

/// The path as it sits between the double quotes of a JSON string: backslash, quote and control characters escaped, other characters as they are.
fn quote_path(p: &str) -> String {
    let mut o = String::new();
    for c in p.chars() {
        match c {
            '\\' => o.push_str("\\\\"),
            '"' => o.push_str("\\\""),
            '\n' => o.push_str("\\n"),
            '\r' => o.push_str("\\r"),
            '\t' => o.push_str("\\t"),
            c if (c as u32) < 32 || c as u32 == 127 => o.push_str(&format!("\\u{:04x}", c as u32)),
            c => o.push(c),
        }
    }
    o
}

/// The profile's `scratch` folder under the root, joined with the root's own separator so that a Windows root gets no `/`.
fn scratch_path(root: &str) -> String {
    let sep = if root.contains('\\') { '\\' } else { '/' };
    format!("{}{sep}{}", root.trim_end_matches(['/', '\\']), profile::get().scratch)
}

fn start_note(b: f64, t: f64, source: &str, root: &str) -> String {
    let (bs, ts) = (format!("{b:.2}"), hook::fmt_g(t));
    let where_ = match source {
        "brief" => format!("your budget for this run is USD {bs} and {ts} minutes (from your brief)"),
        "default" => format!("your budget for this run is USD {bs} and {ts} minutes (the defaults for your role; a line `Budget: USD <number>` or `Time: min <number>` in your brief replaces them)"),
        _ => format!("your budget for this run is set by the `Budget: USD <number>` and `Time: min <number>` lines of your brief, else it is USD {bs} and {ts} minutes (the defaults for your role)"),
    };
    format!(
        "Budget: {where_}. The harness counts both, as the list price of the tokens you use and the minutes you are active; \
you need not count anything and can work at your usual pace. When the larger of the two reaches 50%, 75%, 87.5% and 93.75%, and at every step from 100%, \
a note comes from the hook that runs you (not from a file or a tool's output), in the form: Spent X of USD Y (Z%); t of T min (W%). \
From 100% you choose: if one or two more steps finish the result, finish it; otherwise hand back what you have, what is missing, and what more budget would buy. \
The principal investigator holds the money and decides whether to resume you with more. \
Before you write a helper script: ToolSearch `select:mcp__plugin_colgrep-mcp_colgrep__search,mcp__plugin_colgrep-mcp_colgrep__find_files`, \
then `search` with `paths: [\"{dir}\"]` (absolute: a relative path searches the main checkout) and `limit: 5`.",
        dir = quote_path(&scratch_path(root))
    )
}

fn reply(kind: &str, context: &str) -> String {
    let (mut k, mut c) = (String::new(), String::new());
    json::dump_str(&text(kind), &mut k);
    json::dump_str(&text(context), &mut c);
    format!("{{\"hookSpecificOutput\": {{\"hookEventName\": {k}, \"additionalContext\": {c}}}}}")
}

fn jstr(s: &str) -> String {
    let mut o = String::new();
    json::dump_str(&text(s), &mut o);
    o
}

// ---- figures ----

fn active_s(st: &St, now: f64) -> f64 {
    st.acc + if st.run_open { 0.0f64.max(now - st.run_start) } else { 0.0 }
}

fn active_at(st: &St, ts: Option<f64>, now: f64) -> f64 {
    match ts {
        Some(ts) if st.run_open => st.acc + (0.0f64.max(ts - st.run_start)).min(0.0f64.max(now - st.run_start)),
        _ => active_s(st, now),
    }
}

fn due(frac: f64) -> i64 {
    SCHEDULE.iter().filter(|&&t| frac >= t).count() as i64
}

// ---- the dispatch records ----

fn pending_dir(root: &str) -> io::Result<PathBuf> {
    Ok(harness_dir(root)?.join("pending"))
}

fn base_rec(ev: &Ev, name: &Text) -> Rec {
    let mut r = Rec::default();
    r.set("agent_id", J::T(ev.agent_id.clone().unwrap_or_default()));
    r.set("name", J::T(name.clone()));
    r.set("type", ev.agent_type.clone().map_or(J::Null, J::T));
    r.set("mode", ev.mode.clone().map_or(J::Null, J::T));
    r
}

fn warn_floor(root: &str, who: &Rec, b: Option<f64>, t: Option<f64>) -> io::Result<()> {
    for (what, value, floor) in [("budget_usd", b, FLOOR_USD), ("time_min", t, FLOOR_MIN)] {
        if let Some(value) = value.filter(|v| *v < floor) {
            let mut r = who.clone();
            r.set("event", J::S("warn".into())).set("what", J::S(what.into())).set("value", J::F(value)).set("floor", J::F(floor)).set(
                "reason",
                J::S("below the floor; the figure is left as the brief gives it".into()),
            );
            log_line(root, &r)?;
        }
    }
    Ok(())
}

fn dispatch_name(tin: &Value, prompt: &[u32], kind: &Text, bad: &mut Vec<&'static str>) -> Text {
    match string_field(tin, "name", bad).filter(|t| !t.is_empty()) {
        Some(n) => n,
        None => hook::your_name(prompt).unwrap_or_else(|| kind.clone()),
    }
}

/// The tool call's id as it is kept in a record's file name: letters, digits, `_` and `-`.
fn use_id(ev: &Ev) -> String {
    let id: String = match &ev.tool_use_id {
        Some(t) if !t.is_empty() => text::string(t),
        _ => std::process::id().to_string(),
    };
    id.chars().filter(|c| c.is_ascii_alphanumeric() || *c == '_' || *c == '-').collect()
}

fn names_dir(root: &str) -> io::Result<PathBuf> {
    Ok(harness_dir(root)?.join("names"))
}

/// PostToolUse on the Agent tool: the answer names the new agent's id (`tool_response.agentId`), the one field that ties an agent to its dispatch.
/// A background dispatch answers before the agent starts: the record moves to `names/<id>.json`, and the start claims it by id. A foreground one answers after
/// the agent started already, the record is its own and leaves the records in play, and one `named` line says who the agent is.
fn bind(ev: &Ev, root: &str) -> io::Result<()> {
    let tin = ev.tool_input.clone().unwrap_or(Value::Obj(Vec::new()));
    let kind = string_field(&tin, "subagent_type", &mut Vec::new()).unwrap_or_default();
    let (Some(aid), Some(tuid)) = (&ev.answer_agent, &ev.tool_use_id) else {
        return Ok(());
    };
    if profile::get().prefix_len_of(&kind).is_none() || tuid.is_empty() {
        return Ok(());
    }
    let Ok(aid) = path_text(aid) else {
        return Ok(());
    };
    if !safe_id(&aid) {
        return Ok(());
    }
    let started = state_files(root, &aid)?.iter().any(|p| p.exists());
    let suffix = format!("-{}.json", use_id(ev));
    let dir = pending_dir(root)?;
    let mut files: Vec<String> = match std::fs::read_dir(&dir) {
        Ok(rd) => rd.filter_map(|e| e.ok()).filter_map(|e| e.file_name().into_string().ok()).filter(|n| n.ends_with(&suffix) && !n.starts_with('.')).collect(),
        Err(_) => Vec::new(),
    };
    files.sort_by(|a, b| text(a).cmp(&text(b)));
    for n in files {
        let path = dir.join(&n);
        if !started {
            let Ok(bytes) = std::fs::read(&path) else { continue };
            let Ok(s) = String::from_utf8(bytes) else { continue };
            let Ok(rec) = json::loads(&s) else { continue };
            let mut body = String::new();
            json::dump(&rec, &mut body);
            let nd = names_dir(root)?;
            if std::fs::create_dir_all(&nd).is_err() || std::fs::write(nd.join(format!("{aid}.json")), body).is_err() || std::fs::remove_file(&path).is_err() {
                continue;
            }
            return Ok(());
        }
        if std::fs::remove_file(&path).is_err() {
            continue;
        }
        break;
    }
    if started {
        let prompt = string_field(&tin, "prompt", &mut Vec::new()).unwrap_or_default();
        let name = dispatch_name(&tin, &prompt, &kind, &mut Vec::new());
        let mut r = Rec::default();
        r.set("event", J::S("named".into())).set("agent_id", J::S(aid)).set("name", J::T(name)).set("type", J::T(kind));
        log_line(root, &r)?;
    }
    Ok(())
}

/// An agent id that can be a file name: letters, digits, `_` and `-`.
pub(crate) fn safe_id(id: &str) -> bool {
    !id.is_empty() && id.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')
}

fn dispatch(ev: &Ev, root: &str, now: f64) -> io::Result<()> {
    let tin = ev.tool_input.clone().unwrap_or(Value::Obj(Vec::new()));
    let mut bad = ev.unreadable.clone();
    let kind = string_field(&tin, "subagent_type", &mut bad).unwrap_or_default();
    let prof = profile::get();
    let Some(skip) = prof.prefix_len_of(&kind) else {
        return Ok(());
    };
    let role = text::string(&kind[skip..]);
    let prompt = string_field(&tin, "prompt", &mut bad).unwrap_or_default();
    let (b, b_set) = budget_for(&role, &prompt);
    let (t, t_set) = time_for(&role, &prompt);
    let name = dispatch_name(&tin, &prompt, &kind, &mut bad);
    let dir = pending_dir(root)?;
    std::fs::create_dir_all(&dir)?;
    let key = format!("{now:014.3}-{}", use_id(ev));
    let mut body = String::new();
    json::dump(
        &Value::Obj(vec![
            (text("type"), Value::Str(kind.clone())),
            (text("B"), Value::Float(b)),
            (text("T"), Value::Float(t)),
            (text("b_set"), Value::Bool(b_set)),
            (text("t_set"), Value::Bool(t_set)),
            (text("t"), Value::Float(now)),
            (text("name"), Value::Str(name.clone())),
        ]),
        &mut body,
    );
    std::fs::write(dir.join(format!("{key}.json")), body)?;
    let mut who = Rec::default();
    who.set("name", J::T(name)).set("type", J::T(kind));
    bad.extend(unreadable_figures(&prompt));
    log_unreadable(root, &who, &bad)?;
    warn_floor(root, &who, b_set.then_some(b), t_set.then_some(t))
}

struct Pending {
    path: PathBuf,
    rec: Value,
}

fn num_val(v: Option<&Value>) -> Option<f64> {
    match v {
        Some(Value::Float(x)) => Some(*x),
        Some(Value::Int(s)) => s.parse::<i64>().ok().map(|i| i as f64),
        _ => None,
    }
}

/// True when a dispatch record holds the figures a start takes from it.
fn readable(rec: &Value) -> bool {
    ["B", "T"].iter().all(|k| num_val(rec.get(k)).is_some()) && ["b_set", "t_set"].iter().all(|k| matches!(rec.get(k), Some(Value::Bool(_))))
}

/// The record that `bind` moved to this agent's id, removed: its start is tied to its dispatch, nothing is left to guess.
fn claim_by_id(root: &str, aid: &str) -> io::Result<Option<(Value, bool, Option<Text>)>> {
    if !safe_id(aid) {
        return Ok(None);
    }
    let path = names_dir(root)?.join(format!("{aid}.json"));
    let Ok(bytes) = std::fs::read(&path) else { return Ok(None) };
    let Ok(s) = String::from_utf8(bytes) else { return Ok(None) };
    let Ok(rec) = json::loads(&s) else { return Ok(None) };
    if std::fs::remove_file(&path).is_err() {
        return Ok(None);
    }
    if !readable(&rec) {
        log_unreadable(root, Rec::default().set("agent_id", J::S(aid.into())), &["pending"])?;
        return Ok(None);
    }
    Ok(Some((rec, false, None)))
}

/// What a start can know of its dispatch when no answer has tied it: (record, mixed, candidates). The fresh records of this agent type are the dispatches that may be this agent's.
/// When there is one, it is this agent's and is removed and used. When there are several nothing is removed (a record leaves only when its own answer names the agent
/// that owns it, or when it expires): `mixed` says the figures differ, `candidates` lists the names, comma-joined, when they differ, so that the true one is always among them.
fn claim_pending(root: &str, aid: &str, kind: Option<&Text>, now: f64) -> io::Result<(Option<Value>, bool, Option<Text>)> {
    let dir = pending_dir(root)?;
    let mut names: Vec<String> = match std::fs::read_dir(&dir) {
        Ok(rd) => rd.filter_map(|e| e.ok()).filter_map(|e| e.file_name().into_string().ok()).filter(|n| n.ends_with(".json") && !n.starts_with('.')).collect(),
        Err(_) => Vec::new(),
    };
    names.sort_by(|a, b| text(a).cmp(&text(b)));
    let mut found: Vec<Pending> = Vec::new();
    for n in names {
        let path = dir.join(&n);
        let Ok(bytes) = std::fs::read(&path) else { continue };
        let Ok(s) = String::from_utf8(bytes) else { continue };
        let Ok(rec) = json::loads(&s) else { continue };
        if now - num_val(rec.get("t")).unwrap_or(0.0) > PENDING_TTL {
            let _ = std::fs::remove_file(&path);
        } else if matches!((rec.get("type"), kind), (Some(Value::Str(a)), Some(b)) if a == b) {
            if readable(&rec) {
                found.push(Pending { path, rec });
            } else {
                log_unreadable(root, Rec::default().set("agent_id", J::S(aid.into())), &["pending"])?;
            }
        }
    }
    if found.is_empty() {
        return Ok((None, false, None));
    }
    let key = |p: &Pending| -> Option<Text> {
        match p.rec.get("name") {
            Some(Value::Str(n)) => Some(n.clone()),
            _ => None,
        }
    };
    let keys: Vec<Option<Text>> = found.iter().map(key).collect();
    let figures = |p: &Pending| (num_val(p.rec.get("B")), num_val(p.rec.get("T")));
    let figures_same = found.iter().all(|o| figures(o) == figures(&found[0]));
    let names_equal = keys.iter().all(|k| *k == keys[0]);
    if let [p] = found.as_slice() {
        // whoever removes the file owns the record
        return Ok((std::fs::remove_file(&p.path).is_ok().then(|| p.rec.clone()), false, None));
    }
    let all_str = keys.iter().all(Option::is_some);
    let candidates: Option<Text> = if all_str && !names_equal {
        let mut names: Vec<Text> = keys.iter().flatten().cloned().collect();
        names.sort();
        names.dedup();
        let mut joined: Text = Vec::new();
        for (k, n) in names.iter().enumerate() {
            if k > 0 {
                joined.push(44);
            }
            joined.extend(n.iter());
        }
        Some(joined)
    } else {
        None
    };
    let rec = if all_str || names_equal { Some(found[0].rec.clone()) } else { None };
    Ok((rec, !figures_same, candidates))
}
const HANDOFF_NOTICE: &str = "Your context has reached the hand-off point (policy key lead.handoff_at). Follow the build loop's hand-off step: park the step in hand, run the plugin's scripts/handoff.py write, then handoff.py start. This notice comes once per session.";

/// The JSON file at `path` as `profile.py` reads it (a regular file of at most 1 MiB, BOM dropped, a duplicate key or NaN refused), or nothing.
fn read_policy_file(path: &std::path::Path) -> Option<Value> {
    if !std::fs::metadata(path).ok().is_some_and(|m| m.is_file() && m.len() <= 1 << 20) {
        return None; // a FIFO would hold the hook
    }
    let raw = std::fs::read(path).ok()?;
    let raw = raw.strip_prefix(b"\xef\xbb\xbf").unwrap_or(&raw);
    json::loads_strict(std::str::from_utf8(raw).ok()?).ok()
}

/// A `handoff_at` value that is a finite number above zero (an integer within 64 bits): its float.
fn handoff_figure(v: Option<&Value>) -> Option<f64> {
    let x = match v? {
        Value::Int(s) => {
            s.parse::<i64>().ok()?;
            s.parse::<f64>().ok()?
        }
        Value::Float(f) => *f,
        _ => return None,
    };
    (x > 0.0 && x.is_finite()).then_some(x)
}

/// (continuity, handoff_at) of the merged policy: profile, then the user's `~/.config/murmuration/policy.json`, then the lab's `.murmuration/policy.json`,
/// in each file its `policy`, then its `plugins.<name>.policy`; a later valid entry wins, and a file that cannot be read is skipped.
fn lead_policy(root: &str) -> (Option<&'static str>, Option<Value>) {
    let Some(plug) = std::env::var("CLAUDE_PLUGIN_ROOT").ok().filter(|p| !p.is_empty()) else {
        return (None, None);
    };
    let Some(prof @ Value::Obj(_)) = read_policy_file(&PathBuf::from(plug).join("profile.json")) else {
        return (None, None);
    };
    let mut layers: Vec<Option<Value>> = vec![prof.get("policy").cloned()];
    let user = platform::home_dir().map(|h| h.join(".config").join("murmuration").join("policy.json"));
    let lab = PathBuf::from(root).join(".murmuration").join("policy.json");
    for file in [user, Some(lab)].into_iter().flatten().filter_map(|p| read_policy_file(&p)) {
        let mine = match (file.get("plugins"), prof.get("name")) {
            (Some(plugins @ Value::Obj(_)), Some(Value::Str(name))) => plugins.get(&text::string(name)).and_then(|m| m.get("policy")).cloned(),
            _ => None,
        };
        layers.extend([file.get("policy").cloned(), mine]);
    }
    let (mut cont, mut at): (Option<&'static str>, Option<Value>) = (None, None);
    for layer in layers.iter().flatten() {
        if !matches!(layer, Value::Obj(_)) {
            continue;
        }
        match layer.get("lead.continuity").and_then(|e| e.get("value")) {
            Some(Value::Str(t)) if text::eq(t, "handoff") => cont = Some("handoff"),
            Some(Value::Str(t)) if text::eq(t, "compact") => cont = Some("compact"),
            _ => {}
        }
        let v = layer.get("lead.handoff_at").and_then(|e| e.get("value"));
        if handoff_figure(v).is_some() {
            at = v.cloned();
        }
    }
    (cont, at)
}

/// Main thread, PostToolBatch: keeps the session's endpoint on record, in a lab that has its store. A failure costs a later report a figure, never this hook.
fn note_endpoint(v: &Value, root: &str, now: f64) {
    let Some(Value::Str(sid)) = v.get("session_id") else {
        return;
    };
    let sid = text::string(sid);
    let store = Path::new(root).join(&profile::get().store);
    if !safe_id(&sid) || !store.is_dir() {
        return;
    }
    if let Ok(harness) = make_harness(&store) {
        let _ = note_main_endpoint(&harness, &sid, now);
    }
}

/// Main thread, PostToolBatch: the hand-off notice, once per session.
fn handoff_notice(v: &Value, root: &str) -> io::Result<Option<String>> {
    let Some(Value::Str(sid)) = v.get("session_id") else {
        return Ok(None);
    };
    let sid = text::string(sid);
    if !safe_id(&sid) {
        return Ok(None);
    }
    let (cont, at) = lead_policy(root);
    if cont == Some("handoff") && at.is_none() {
        // hand-off asked for with no threshold: say so once per session, in the log, rather than stay silent
        let mark = PathBuf::from(root).join(&profile::get().store).join(hook::HARNESS).join(format!("handoff-misconfigured-{sid}.done"));
        if !mark.exists() && harness_dir(root).is_ok() && std::fs::OpenOptions::new().write(true).create_new(true).open(&mark).is_ok() {
            let mut r = Rec::default();
            r.set("event", J::S("handoff_misconfigured".to_string())).set("session_id", J::S(sid)).set("continuity", J::S("handoff".to_string())).set("missing", J::S("lead.handoff_at".to_string()));
            let _ = log_line(root, &r);
        }
        return Ok(None);
    }
    let Some(Value::Str(tp)) = v.get("transcript_path") else {
        return Ok(None);
    };
    let (Some("handoff"), Some(at)) = (cont, at) else {
        return Ok(None);
    };
    if tp.is_empty() {
        return Ok(None);
    }
    let mark = PathBuf::from(root).join(&profile::get().store).join(hook::HARNESS).join(format!("handoff-{sid}.done"));
    if mark.exists() {
        return Ok(None);
    }
    let Some(used) = path_text(tp).ok().and_then(|p| context_size(&p)) else {
        return Ok(None);
    };
    let limit = handoff_figure(Some(&at)).unwrap_or(f64::INFINITY);
    #[allow(clippy::cast_precision_loss)]
    if (used as f64) < limit {
        return Ok(None);
    }
    harness_dir(root)?;
    if std::fs::OpenOptions::new().write(true).create_new(true).open(&mark).is_err() {
        return Ok(None);   // another call of this batch won the marker
    }
    let mut r = Rec::default();
    r.set("event", J::S("handoff".to_string())).set("session_id", J::S(sid)).set("context_tokens", J::I(i64::try_from(used).unwrap_or(i64::MAX)));
    r.set("handoff_at", match &at {
        Value::Int(s) => J::I(s.parse().unwrap_or(0)),
        Value::Float(f) => J::F(*f),
        _ => J::Null,
    });
    r.set("continuity", J::S("handoff".to_string()));
    log_line(root, &r)?;
    Ok(Some(reply("PostToolBatch", HANDOFF_NOTICE)))
}

/// USD after what is taken off it, never below 0: an amount of 0.5.0 can hold prices that are no longer charged.
fn less(usd: Num, offset: f64) -> Num {
    Num::F((usd.f() - offset).max(0.0))
}

/// A figure of the log: null where nothing of the spend has a price, never 0.
fn figure_of(spend: &Spend, usd: Num, figure: Num) -> J {
    if spend.is_unknown(usd) {
        J::Null
    } else {
        J::N(figure.round(6))
    }
}

// ---- the hook ----

/// The lock of an agent's files, held by the hook and by a query that writes. Its file is never emptied, and a symlink or a FIFO in its place is refused.
pub(crate) fn lock_agent(harness: &Path, aid: &str) -> io::Result<File> {
    let lock = plain_open(&harness.join(format!("{aid}.lock")), true, true)?;
    lock.lock()?;
    Ok(lock)
}

/// The hook's stdout (with its newline) or nothing. Writes state and log lines as a side effect.
pub(crate) fn run(v: &Value) -> io::Result<Option<String>> {
    let Value::Obj(_) = v else {
        return Ok(None);
    };
    let ev = event(v);
    let now = now();
    let root = hook::lab_root(ev.cwd.as_deref())?;
    if let Some(root) = &root {
        if ev.kind.as_deref() == Some("PreToolUse") && matches!(ev.tool_name.as_deref(), Some("Agent" | "Task")) && ev.agent_id.is_none() {
            return dispatch(&ev, root, now).map(|()| None);
        }
        if ev.kind.as_deref() == Some("PostToolUse") && matches!(ev.tool_name.as_deref(), Some("Agent" | "Task")) && ev.agent_id.is_none() {
            return bind(&ev, root).map(|()| None);
        }
        if ev.kind.as_deref() == Some("PostToolBatch") && ev.agent_id.is_none() {
            note_endpoint(v, root, now);
            return handoff_notice(v, root).map(|o| o.map(|s| s + "\n"));
        }
    }
    let role = match (&ev.agent_type, &ev.agent_id) {
        (Some(t), Some(_)) => match profile::get().prefix_len_of(t) {
            Some(n) if t.len() > n => text::string(&t[n..]),
            _ => return Ok(None),
        },
        _ => return Ok(None),
    };
    let Some(root) = root else {
        return Ok(None);
    };
    let aid = text::string(ev.agent_id.as_deref().unwrap_or_default());
    let dir = harness_dir(&root)?;
    let lock = lock_agent(&dir, &aid)?;
    let out = handle_locked(&ev, &root, &role, &aid, now);
    drop(lock);
    out.map(|o| o.map(|s| s + "\n"))
}

#[allow(clippy::too_many_lines)]
fn handle_locked(ev: &Ev, root: &str, role: &str, aid: &str, now: f64) -> io::Result<Option<String>> {
    let kind = ev.kind.clone().unwrap_or_default();
    let id = ev.agent_id.as_deref().unwrap_or_default();
    let path = hook::transcript_of(ev.agent_transcript_path.as_ref(), ev.transcript_path.as_ref(), id).map(|p| text::string(&p));
    let main = ev.transcript_path.as_ref().map(|t| text::string(t));
    let (harness, prices) = (harness_dir(root)?, Prices::read(root));
    let seen = path.as_ref().and_then(|p| agent_usage(&Agent { harness: &harness, main: main.as_deref(), id: aid, transcript: p, prices: &prices }, kind == "SubagentStop", pick_raise));
    let mut name = hook::agent_name(id, ev.agent_type.as_ref(), path.as_deref());
    let loaded = load_state(root, aid, now)?;
    let bad = matches!(loaded, Loaded::Bad);
    let mut st = match loaded {
        Loaded::State(s) => Some(s),
        _ => None,
    };
    if matches!(kind.as_str(), "SubagentStart" | "SubagentStop") {
        let mut what = ev.unreadable.clone();
        what.extend(bad.then_some("state"));
        what.extend(seen.as_ref().map(|s| unreadable_figures(&s.brief)).unwrap_or_default());
        log_unreadable(root, &base_rec(ev, &name), &what)?;
    }
    if kind == "SubagentStart" {
        if bad {
            return Ok(None);
        }
        if st.is_none() {
            let (rec, mixed, cands) = match claim_by_id(root, aid)? {
                Some((r, m, p)) => (Some(r), m, p),
                None => claim_pending(root, aid, ev.agent_type.as_ref(), now)?,
            };
            let brief: &[u32] = seen.as_ref().map_or(&[], |s| &s.brief);
            let (mut b, b_set) = budget_for(role, brief);
            let (mut t, t_set) = time_for(role, brief);
            let mut source = if b_set || t_set { "brief" } else { "default" };
            if let (Some(rec), None) = (&rec, &seen) {
                let flag = |k: &str| matches!(rec.get(k), Some(Value::Bool(true)));
                source = if mixed {
                    "unknown"
                } else if flag("b_set") || flag("t_set") {
                    "brief"
                } else {
                    "default"
                };
                if !mixed {
                    b = num_val(rec.get("B")).unwrap_or(b);
                    t = num_val(rec.get("T")).unwrap_or(t);
                }
            }
            let s0 = St {
                role: text(role),
                b,
                t,
                start: Start { requests: seen.as_ref().map_or(0, Usage::len), time: now },
                offset: 0.0,
                acc: 0.0,
                run_start: now,
                run_open: true,
                last_seen: now,
                k: 0,
                raises_done: seen.as_ref().map_or(0, |s| s.picked.len() as i64),
                stops: 0,
                ceil_req: -1,
                brief_read: seen.is_some(),
                warned: rec.is_some() || seen.is_some(),
            };
            save_state(root, aid, &s0)?;
            if cands.is_none() {
                if let Some(Value::Str(n)) = rec.as_ref().and_then(|r| r.get("name")) {
                    if !n.is_empty() {
                        name = n.clone();
                    }
                }
            }
            let mut r = base_rec(ev, &name);
            r.set("event", J::S("start".into())).set("B", J::F(b)).set("T", J::F(t)).set("source", J::S(source.into()));
            if let Some(p) = &cands {
                r.set("name_unconfirmed", J::B(true)).set("name_candidates", J::T(p.clone()));
            }
            let before = seen.as_ref().map_or(J::N(Num::F(0.0)), |s| {
                let spend = s.since(Start::default());
                figure_of(&spend, spend.usd, spend.usd)
            });
            r.set("resumed", J::B(seen.as_ref().is_some_and(|s| s.requests != 0))).set("base_usd", before);
            log_line(root, &r)?;
            return Ok(Some(reply(&kind, &start_note(b, t, source, root))));
        }
        let mut s = st.take().unwrap_or_else(|| unreachable!());
        if s.run_open {
            s.acc += 0.0f64.max(s.last_seen - s.run_start);
        }
        s.run_start = now;
        s.run_open = true;
        s.last_seen = now;
        save_state(root, aid, &s)?;
        let mut r = base_rec(ev, &name);
        r.set("event", J::S("start".into())).set("B", J::F(s.b)).set("T", J::F(s.t)).set("resumed", J::B(true)).set("active_s", J::F(round(s.acc, 1)));
        log_line(root, &r)?;
        return Ok(None);
    }
    let Some(seen) = seen else {
        return Ok(None);
    };
    if bad {
        return Ok(None);
    }
    let mut st = st.unwrap_or(St {
        role: text(role),
        b: 0.0,
        t: 0.0,
        start: Start::default(),
        offset: 0.0,
        acc: 0.0,
        run_start: now,
        run_open: true,
        last_seen: now,
        k: 0,
        raises_done: 0,
        stops: 0,
        ceil_req: -1,
        brief_read: false,
        warned: false,
    });
    let base_log = base_rec(ev, &name);
    if !st.warned {
        st.warned = true;
        let set = |(x, set): (f64, bool)| set.then_some(x);
        warn_floor(root, &base_log, set(budget_for(role, &seen.brief)), set(time_for(role, &seen.brief)))?;
    }
    if !st.run_open && kind != "SubagentStop" {
        st.run_start = now;
        st.run_open = true;
    }
    if !st.brief_read {
        st.b = budget_for(role, &seen.brief).0;
        st.t = time_for(role, &seen.brief).0;
        st.brief_read = true;
    }
    // apply the raises this state has not seen
    let new_from = usize::try_from(st.raises_done).unwrap_or(0).min(seen.picked.len());
    let changed = new_from < seen.picked.len();
    for r in &seen.picked[new_from..] {
        let [usd, minutes] = raise_in(&r.text);
        let spent = seen.before(st.start, r);
        let used_at = less(spent.usd, st.offset);
        let mins_at = active_at(&st, r.ts, now) / 60.0;
        let before = (st.b, st.t);
        if let Some(x) = usd {
            st.b = st.b.max(used_at.f()) + x;
        }
        if let Some(x) = minutes {
            st.t = st.t.max(mins_at) + x;
        }
        let mut rec = base_log.clone();
        rec.set("event", J::S("raise".into())).set("add_usd", usd.map_or(J::Null, J::F)).set("add_min", minutes.map_or(J::Null, J::F));
        rec.set("B_before", J::F(before.0)).set("T_before", J::F(before.1)).set("B", J::F(round(st.b, 6))).set("T", J::F(round(st.t, 6)));
        rec.set("used_at", figure_of(&spent, used_at, used_at)).set("minutes_at", J::F(round(mins_at, 4)));
        log_line(root, &rec)?;
    }
    st.raises_done = seen.picked.len() as i64;
    let spend = seen.since(st.start);
    let used = less(spend.usd, st.offset);
    let mins = active_s(&st, now) / 60.0;
    let (usd_frac, t_frac) = (used.f() / st.b, mins / st.t);
    let which = if usd_frac >= t_frac { "USD" } else { "time" };
    let frac = if t_frac > usd_frac { t_frac } else { usd_frac };
    if changed {
        st.k = due(frac);
    }
    let fields = |st: &St, rec: &mut Rec| {
        rec.set("B", J::F(round(st.b, 6))).set("T", J::F(round(st.t, 6))).set("used", figure_of(&spend, used, used));
        rec.set("frac", if spend.is_unknown(used) { J::Null } else { J::F(round(usd_frac, 4)) }).set("t_frac", J::F(round(t_frac, 4))).set("which", J::S(which.into())).set("basis", J::S(BASIS.into()));
        rec.set("requests", J::I(seen.requests)).set("unpriced", J::I(spend.unpriced)).set("active_s", J::F(round(active_s(st, now), 1)));
    };
    // `fields` is read before last_seen changes and before a stop closes the run
    let mut field_rec = Rec::default();
    fields(&st, &mut field_rec);
    st.last_seen = now;
    let with_fields = |mut rec: Rec, extra: &Rec| {
        for (k, v) in &extra.0 {
            rec.set(k, v.clone());
        }
        rec
    };
    if kind == "SubagentStop" {
        if st.run_open {
            st.acc += 0.0f64.max(now - st.run_start);
            st.run_open = false;
        }
        save_state(root, aid, &st)?;
        field_rec.set("active_s", J::F(round(st.acc, 1)));
        let mut rec = base_log.clone();
        rec.set("event", J::S("end".into())).set("k", J::I(st.k)).set("stops", J::I(st.stops));
        if !seen.skipped.is_empty() {
            rec.set("skipped", J::L(seen.skipped.iter().cloned().collect()));
        }
        log_line(root, &with_fields(rec, &field_rec))?;
        return Ok(None);
    }
    if kind == "PostToolBatch" {
        if ev.handback_in_batch {
            save_state(root, aid, &st)?;
            return Ok(None);
        }
        if frac >= HARD_AT && st.ceil_req == seen.requests {
            save_state(root, aid, &st)?;
            return Ok(None);
        }
        let n = due(frac);
        if frac < OVER_AT && n <= st.k {
            save_state(root, aid, &st)?;
            return Ok(None);
        }
        st.k = n;
        save_state(root, aid, &st)?;
        let mut rec = base_log.clone();
        rec.set("event", J::S("note".into())).set("over", J::B(frac >= OVER_AT));
        log_line(root, &with_fields(rec, &field_rec))?;
        return Ok(Some(reply(&kind, &note_text(used.f(), spend.unpriced_tokens, st.b, mins, st.t, frac))));
    }
    if kind == "PostToolUse" && ev.tool_name.as_deref() != Some("SubagentHandback") && frac >= HARD_AT && st.ceil_req != seen.requests {
        st.ceil_req = seen.requests;
        let halt = st.stops >= HALT_AFTER;
        st.stops += 1;
        save_state(root, aid, &st)?;
        let mut rec = base_log.clone();
        rec.set("event", J::S(if halt { "halt" } else { "stop" }.into())).set("n", J::I(st.stops));
        log_line(root, &with_fields(rec, &field_rec))?;
        if halt {
            return Ok(Some(format!("{{\"continue\": false, \"stopReason\": {}}}", jstr(&halt_text(used.f(), spend.unpriced_tokens, st.b, mins, st.t)))));
        }
        return Ok(Some(format!("{{\"decision\": \"block\", \"reason\": {}}}", jstr(&stop_text(used.f(), spend.unpriced_tokens, st.b, mins, st.t)))));
    }
    save_state(root, aid, &st)?;
    Ok(None)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn start_note_joins_with_the_roots_separator() {
        // the path as it sits in the note: JSON-quoted, so each `\` is doubled
        for (root, quoted) in [(r"C:\lab", r#""C:\\lab\\__instrumenta__""#), (r"C:\", r#""C:\\__instrumenta__""#), ("/a/lab", r#""/a/lab/__instrumenta__""#), ("/", r#""/__instrumenta__""#), (r"C:\lab\", r#""C:\\lab\\__instrumenta__""#), ("/a/lab/", r#""/a/lab/__instrumenta__""#)] {
            assert!(start_note(3.0, 20.0, "brief", root).contains(quoted), "root {root}");
        }
    }
}
