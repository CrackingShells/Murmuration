//! `budget`: the port of `scripts/budget.py` (notes at 50, 75, 87.5, 93.75 and 100+ percent, the 150 percent block, dispatch records, raises).
//!
//! Same stdout, same exit code (0), same lines in `<store>/harness.jsonl`, same state files. An event or a file whose shape the port does not model returns
//! `Stop::Delegate` before anything is written; the caller then runs the Python script.

use crate::hook::{self, harness_dir, log_line, now, opt_text, path_text, round, truthy_text, Num, Rec, Stop, J, R};
use crate::json::{self, Value};
use crate::metering::{agent_usage, context_size};
use crate::profile;
use crate::text::{self, text, Text};
use std::fs::File;
use std::path::PathBuf;

const SCHEDULE: [f64; 4] = [0.5, 0.75, 0.875, 0.9375];
const OVER_AT: f64 = 1.0;
const HARD_AT: f64 = 1.5;
const HALT_AFTER: i64 = 3;
const PENDING_TTL: f64 = 600.0;
const FLOOR_USD: f64 = 0.30;
const FLOOR_MIN: f64 = 3.0;
const BASIS: &str = "input and cache exact; output = max(recorded, content chars / 1.3)";
const OVER_SENTENCE: &str = "If one or two more steps finish the result, finish it. Otherwise hand back now: what you have, what is missing, and what more budget would buy.";

/// The event's fields, each checked for the type the platform sends.
struct Ev {
    cwd: Option<Text>,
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
    handback_in_batch: R<bool>,
}

fn small(t: Option<&Text>) -> R<Option<String>> {
    t.map(|t| path_text(t)).transpose()
}

fn event(v: &Value) -> R<Ev> {
    let tool_calls = match v.get("tool_calls") {
        Some(Value::Arr(items)) => Ok(items.iter().any(|c| matches!(c.get("tool_name"), Some(Value::Str(t)) if text::eq(t, "SubagentHandback")))),
        Some(x @ (Value::Int(_) | Value::Float(_) | Value::Bool(_))) if x.truthy() => Err(Stop::Silent),
        _ => Ok(false),
    };
    let tool_input = match v.get("tool_input") {
        None | Some(Value::Null) => None,
        Some(o @ Value::Obj(_)) => Some(o.clone()),
        Some(_) => return Err(Stop::Delegate),
    };
    Ok(Ev {
        cwd: opt_text(v.get("cwd"))?.cloned(),
        kind: small(opt_text(v.get("hook_event_name"))?)?,
        tool_name: small(opt_text(v.get("tool_name"))?)?,
        agent_id: truthy_text(v.get("agent_id"))?.cloned(),
        agent_type: opt_text(v.get("agent_type"))?.cloned(),
        tool_input,
        tool_use_id: opt_text(v.get("tool_use_id"))?.cloned(),
        answer_agent: match v.get("tool_response") {
            Some(r @ Value::Obj(_)) => match r.get("agentId") {
                Some(Value::Str(t)) if !t.is_empty() => Some(t.clone()),
                _ => None,
            },
            _ => None,
        },
        transcript_path: opt_text(v.get("transcript_path"))?.cloned(),
        agent_transcript_path: opt_text(v.get("agent_transcript_path"))?.cloned(),
        mode: opt_text(v.get("permission_mode"))?.cloned(),
        handback_in_batch: tool_calls,
    })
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

fn line_figure(t: &[u32], prefix: &str) -> R<Option<f64>> {
    let Some((_, num)) = figure_line(t, prefix) else {
        return Ok(None);
    };
    if num.iter().any(|&c| c >= 128) {
        return Err(Stop::Delegate);
    }
    let s: String = num.iter().filter_map(|&c| char::from_u32(c)).collect();
    let x: f64 = s.parse().map_err(|_| Stop::Delegate)?;
    if !x.is_finite() {
        return Err(Stop::Delegate);
    }
    Ok(Some(x))
}

const FIGURES: [&str; 2] = ["Budget: USD ", "Time: min "];

/// The USD and the minutes a coordinator's message adds: its figure lines, when above zero.
fn raise_in(t: &[u32]) -> R<[Option<f64>; 2]> {
    let [usd, mins] = FIGURES.map(|p| line_figure(t, p).map(|x| x.filter(|&x| x > 0.0)));
    Ok([usd?, mins?])
}

/// Of a coordinator's message that raises a limit, the figure lines: all `raise_in` reads.
fn pick_raise(t: &[u32]) -> R<Option<Text>> {
    if raise_in(t)? == [None, None] {
        return Ok(None);
    }
    let lines: Vec<Text> = FIGURES.iter().filter_map(|p| figure_line(t, p)).map(|(line, _)| line.to_vec()).collect();
    Ok(Some(text::join_with(&lines, '\n')))
}

/// The figure a brief sets and whether it set it.
fn figure(brief: &[u32], prefix: &str, default: f64) -> R<(f64, bool)> {
    match line_figure(brief, prefix)? {
        Some(x) if x > 0.0 => {
            if x < 1e-6 {
                return Err(Stop::Delegate);
            }
            Ok((x, true))
        }
        _ => Ok((default, false)),
    }
}

fn budget_for(role: &str, brief: &[u32]) -> R<(f64, bool)> {
    figure(brief, "Budget: USD ", profile::get().usd(role))
}

fn time_for(role: &str, brief: &[u32]) -> R<(f64, bool)> {
    figure(brief, "Time: min ", profile::get().minutes(role))
}

// ---- state ----

#[derive(Clone)]
struct St {
    role: Text,
    b: f64,
    t: f64,
    base: Num,
    base_recorded: Option<Num>,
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

const KEYS: [&str; 15] = ["role", "B", "T", "base", "base_recorded", "acc", "run_start", "run_open", "last_seen", "k", "raises_done", "stops", "ceil_req", "brief_read", "warned"];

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
    put("role", J::T(st.role.clone()));
    put("B", J::F(st.b));
    put("T", J::F(st.t));
    put("base", J::N(st.base));
    if let Some(x) = st.base_recorded {
        put("base_recorded", J::N(x));
    }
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

fn num_of(v: &Value) -> R<Num> {
    match v {
        Value::Float(x) => Ok(Num::F(*x)),
        Value::Int(s) if s == "0" => Ok(Num::I0),
        _ => Err(Stop::Delegate),
    }
}

fn float_of(v: &Value) -> R<f64> {
    match v {
        Value::Float(x) if x.is_finite() => Ok(*x),
        _ => Err(Stop::Delegate),
    }
}

fn int64(v: &Value) -> R<i64> {
    match v {
        Value::Int(s) => s.parse().map_err(|_| Stop::Delegate),
        _ => Err(Stop::Delegate),
    }
}

fn bool_of(v: &Value) -> R<bool> {
    match v {
        Value::Bool(b) => Ok(*b),
        _ => Err(Stop::Delegate),
    }
}

fn parse_state(v: &Value) -> R<St> {
    let Value::Obj(items) = v else {
        return Err(Stop::Silent);
    };
    let names: Vec<String> = items.iter().map(|(k, _)| text::string(k)).collect();
    let with: Vec<String> = KEYS.iter().map(ToString::to_string).collect();
    let without: Vec<String> = KEYS.iter().filter(|k| **k != "base_recorded").map(ToString::to_string).collect();
    if names != with && names != without {
        return Err(Stop::Delegate);
    }
    let g = |k: &str| v.get(k).ok_or(Stop::Delegate);
    let st = St {
        role: match g("role")? {
            Value::Str(t) => t.clone(),
            _ => return Err(Stop::Delegate),
        },
        b: float_of(g("B")?)?,
        t: float_of(g("T")?)?,
        base: num_of(g("base")?)?,
        base_recorded: v.get("base_recorded").map(num_of).transpose()?,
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
        return Err(Stop::Delegate);
    }
    Ok(st)
}

fn state_file(root: &str, aid: &str) -> R<PathBuf> {
    Ok(harness_dir(root)?.join(format!("{aid}.json")))
}

/// What `load_state` found: nothing (no file, not JSON, or JSON `null`), a JSON value that is not an object (Python fails when it first indexes it), or a state.
enum Loaded {
    Nothing,
    Bad,
    State(St),
}

fn load_state(root: &str, aid: &str) -> R<Loaded> {
    let path = state_file(root, aid)?;
    let Ok(bytes) = std::fs::read(&path) else {
        return Ok(Loaded::Nothing);
    };
    let Ok(s) = String::from_utf8(bytes) else {
        return Ok(Loaded::Nothing);
    };
    match json::loads(&s) {
        Ok(Value::Null) => Ok(Loaded::Nothing),
        Ok(v @ Value::Obj(_)) => Ok(Loaded::State(parse_state(&v)?)),
        Ok(_) => Ok(Loaded::Bad),
        Err(text::Fault::Recursion) => Err(Stop::Silent),
        Err(_) => Ok(Loaded::Nothing),
    }
}

fn save_state(root: &str, aid: &str, st: &St) -> R<()> {
    let path = state_file(root, aid)?;
    let tmp = PathBuf::from(format!("{}.{}.tmp", path.to_string_lossy(), std::process::id()));
    std::fs::write(&tmp, dump_state(st))?;
    std::fs::rename(&tmp, &path)?;
    Ok(())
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

fn line(used: f64, b: f64, minutes: f64, t: f64) -> String {
    format!("Spent {used:.2} of USD {b:.2} ({}%); {minutes:.1} of {} min ({}%)", pct(used / b), hook::fmt_g(t), pct(minutes / t))
}

fn note_text(used: f64, b: f64, minutes: f64, t: f64, frac: f64) -> String {
    line(used, b, minutes, t) + &if frac >= OVER_AT { format!(". {OVER_SENTENCE}") } else { String::new() }
}

fn stop_text(used: f64, b: f64, minutes: f64, t: f64) -> String {
    line(used, b, minutes, t) + ". Hand back now with SubagentHandback: what you have, what is missing, and what more budget would buy; do not start another item."
}

fn halt_text(used: f64, b: f64, minutes: f64, t: f64) -> String {
    line(used, b, minutes, t) + ". The run ends here."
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

fn pending_dir(root: &str) -> R<PathBuf> {
    Ok(harness_dir(root)?.join("pending"))
}

fn base_rec(root_id: &Ev, name: &Text) -> Rec {
    let mut r = Rec::default();
    r.set("agent_id", J::T(root_id.agent_id.clone().unwrap_or_default()));
    r.set("name", J::T(name.clone()));
    r.set("type", root_id.agent_type.clone().map_or(J::Null, J::T));
    r.set("mode", root_id.mode.clone().map_or(J::Null, J::T));
    r
}

fn warn_floor(root: &str, who: &Rec, b: Option<f64>, t: Option<f64>) -> R<()> {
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

fn dispatch_name(tin: &Value, prompt: &[u32], kind: &Text) -> R<Text> {
    Ok(match truthy_text(tin.get("name"))? {
        Some(n) => n.clone(),
        None => hook_your_name(prompt).unwrap_or_else(|| kind.clone()),
    })
}

/// The tool call's id as it is kept in a record's file name: letters, digits, `_` and `-`.
fn use_id(ev: &Ev) -> String {
    let id: String = match &ev.tool_use_id {
        Some(t) if !t.is_empty() => text::string(t),
        _ => std::process::id().to_string(),
    };
    id.chars().filter(|c| c.is_ascii_alphanumeric() || *c == '_' || *c == '-').collect()
}

fn names_dir(root: &str) -> R<PathBuf> {
    Ok(harness_dir(root)?.join("names"))
}

/// PostToolUse on the Agent tool: the answer names the new agent's id (`tool_response.agentId`), the one field that ties an agent to its dispatch.
/// A background dispatch answers before the agent starts: the record moves to `names/<id>.json`, and the start claims it by id. A foreground one answers after
/// the agent started already, the record is its own and leaves the records in play, and one `named` line says who the agent is.
fn bind(ev: &Ev, root: &str, _now: f64) -> R<Option<String>> {
    let tin = ev.tool_input.clone().unwrap_or(Value::Obj(Vec::new()));
    let kind = truthy_text(tin.get("subagent_type"))?.cloned().unwrap_or_default();
    let (Some(aid), Some(tuid)) = (&ev.answer_agent, &ev.tool_use_id) else {
        return Ok(None);
    };
    if profile::get().prefix_len_of(&kind).is_none() || tuid.is_empty() {
        return Ok(None);
    }
    let aid = path_text(aid)?;
    if !safe_id(&aid) {
        return Ok(None);
    }
    let started = state_file(root, &aid)?.exists();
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
            return Ok(None);
        }
        if std::fs::remove_file(&path).is_err() {
            continue;
        }
        break;
    }
    if started {
        let prompt = truthy_text(tin.get("prompt"))?.cloned().unwrap_or_default();
        let name = dispatch_name(&tin, &prompt, &kind)?;
        let mut r = Rec::default();
        r.set("event", J::S("named".into())).set("agent_id", J::S(aid)).set("name", J::T(name)).set("type", J::T(kind));
        log_line(root, &r)?;
    }
    Ok(None)
}

/// An agent id that can be a file name: letters, digits, `_` and `-`.
fn safe_id(id: &str) -> bool {
    !id.is_empty() && id.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')
}

fn dispatch(ev: &Ev, root: &str, now: f64) -> R<Option<String>> {
    let tin = ev.tool_input.clone().unwrap_or(Value::Obj(Vec::new()));
    let kind = match truthy_text(tin.get("subagent_type"))? {
        Some(t) => t.clone(),
        None => Vec::new(),
    };
    let prof = profile::get();
    let Some(skip) = prof.prefix_len_of(&kind) else {
        return Ok(None);
    };
    let role = text::string(&kind[skip..]);
    let prompt = truthy_text(tin.get("prompt"))?.cloned().unwrap_or_default();
    let (b, b_set) = budget_for(&role, &prompt)?;
    let (t, t_set) = time_for(&role, &prompt)?;
    let name = dispatch_name(&tin, &prompt, &kind)?;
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
    warn_floor(root, &who, b_set.then_some(b), t_set.then_some(t))?;
    Ok(None)
}

fn hook_your_name(chars: &[u32]) -> Option<Text> {
    hook::your_name(chars)
}

struct Pending {
    path: PathBuf,
    rec: Value,
}

fn num_val(v: Option<&Value>) -> R<f64> {
    match v {
        Some(Value::Float(x)) => Ok(*x),
        Some(Value::Int(s)) => s.parse::<i64>().map(|i| i as f64).map_err(|_| Stop::Delegate),
        _ => Err(Stop::Delegate),
    }
}

/// The record that `bind` moved to this agent's id, removed: its start is tied to its dispatch, nothing is left to guess.
fn claim_by_id(root: &str, aid: &str) -> R<Option<(Value, bool, Option<Text>)>> {
    if !safe_id(aid) {
        return Ok(None);
    }
    let path = names_dir(root)?.join(format!("{aid}.json"));
    let Ok(bytes) = std::fs::read(&path) else { return Ok(None) };
    let Ok(s) = String::from_utf8(bytes) else { return Ok(None) };
    let rec = match json::loads(&s) {
        Ok(v) => v,
        Err(text::Fault::Recursion) => return Err(Stop::Silent),
        Err(_) => return Ok(None),
    };
    if std::fs::remove_file(&path).is_err() {
        return Ok(None);
    }
    Ok(matches!(rec, Value::Obj(_)).then_some((rec, false, None)))
}

/// What a start can know of its dispatch when no answer has tied it: (record, mixed, candidates). The fresh records of this agent type are the dispatches that may be this agent's.
/// When there is one, it is this agent's and is removed and used. When there are several nothing is removed (a record leaves only when its own answer names the agent
/// that owns it, or when it expires): `mixed` says the figures differ, `candidates` lists the names, comma-joined, when they differ, so that the true one is always among them.
fn claim_pending(root: &str, kind: Option<&Text>, now: f64) -> R<(Option<Value>, bool, Option<Text>)> {
    let dir = pending_dir(root)?;
    let mut names: Vec<String> = match std::fs::read_dir(&dir) {
        Ok(rd) => rd.filter_map(|e| e.ok()).filter_map(|e| e.file_name().into_string().ok()).filter(|n| n.ends_with(".json") && !n.starts_with('.')).collect(),
        Err(_) => Vec::new(),
    };
    names.sort_by(|a, b| text(a).cmp(&text(b)));
    let mut parsed: Vec<Pending> = Vec::new();
    for n in names {
        let path = dir.join(&n);
        let Ok(bytes) = std::fs::read(&path) else { continue };
        let Ok(s) = String::from_utf8(bytes) else { continue };
        let Ok(rec) = json::loads(&s) else { continue };
        if !matches!(rec, Value::Obj(_)) {
            return Err(Stop::Delegate);
        }
        match rec.get("t") {
            None => {}
            Some(_) => {
                num_val(rec.get("t"))?;
            }
        }
        parsed.push(Pending { path, rec });
    }
    let mut found: Vec<Pending> = Vec::new();
    for p in parsed {
        let t = if p.rec.get("t").is_some() { num_val(p.rec.get("t"))? } else { 0.0 };
        if now - t > PENDING_TTL {
            let _ = std::fs::remove_file(&p.path);
        } else if matches!((p.rec.get("type"), kind), (Some(Value::Str(a)), Some(b)) if a == b) {
            num_val(p.rec.get("B"))?;
            num_val(p.rec.get("T"))?;
            found.push(p);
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
    let (b0, t0) = (num_val(found[0].rec.get("B"))?, num_val(found[0].rec.get("T"))?);
    let mut figures_same = true;
    for o in &found {
        if num_val(o.rec.get("B"))? != b0 || num_val(o.rec.get("T"))? != t0 {
            figures_same = false;
        }
    }
    let names_equal = keys.iter().all(|k| *k == keys[0]);
    if found.len() == 1 {
        for p in &found {
            if std::fs::remove_file(&p.path).is_err() {
                continue; // whoever removes the file owns the record
            }
            return Ok((Some(p.rec.clone()), false, None));
        }
        return Ok((None, false, None));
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

/// The JSON file at `path` as `profile.py` reads it (BOM dropped, a duplicate key or NaN refused), or nothing.
fn read_policy_file(path: &std::path::Path) -> Option<Value> {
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

/// (continuity, handoff_at) of the merged policy, as `lead_policy` in budget.py: profile, then the override's `policy`, then its `plugins.<name>.policy`; a later valid entry wins.
fn lead_policy(root: &str) -> (Option<&'static str>, Option<Value>) {
    let Some(plug) = std::env::var("CLAUDE_PLUGIN_ROOT").ok().filter(|p| !p.is_empty()) else {
        return (None, None);
    };
    let Some(prof @ Value::Obj(_)) = read_policy_file(&PathBuf::from(plug).join("profile.json")) else {
        return (None, None);
    };
    let mut layers: Vec<Option<Value>> = vec![prof.get("policy").cloned()];
    if let Some(over @ Value::Obj(_)) = read_policy_file(&PathBuf::from(root).join(".murmuration").join("policy.json")) {
        let mine = match (over.get("plugins"), prof.get("name")) {
            (Some(plugins @ Value::Obj(_)), Some(Value::Str(name))) => plugins.get(&text::string(name)).and_then(|m| m.get("policy")).cloned(),
            _ => None,
        };
        layers.extend([over.get("policy").cloned(), mine]);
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

/// Main thread, PostToolBatch: the hand-off notice, once per session (`handoff_notice` in budget.py).
fn handoff_notice(v: &Value, root: &str) -> R<Option<String>> {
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
    let Some(used) = context_size(&path_text(tp)?)? else {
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

// ---- the hook ----

/// The hook's stdout (with its newline) or nothing. Writes state and log lines as a side effect.
pub(crate) fn run(v: &Value) -> R<Option<String>> {
    let Value::Obj(_) = v else {
        return Ok(None);
    };
    let ev = event(v)?;
    let now = now();
    let root = hook::lab_root(ev.cwd.as_ref())?;
    if let Some(root) = &root {
        if ev.kind.as_deref() == Some("PreToolUse") && matches!(ev.tool_name.as_deref(), Some("Agent" | "Task")) && ev.agent_id.is_none() {
            return dispatch(&ev, root, now).map(|_| None);
        }
        if ev.kind.as_deref() == Some("PostToolUse") && matches!(ev.tool_name.as_deref(), Some("Agent" | "Task")) && ev.agent_id.is_none() {
            return bind(&ev, root, now).map(|_| None);
        }
    }
    if let Some(root) = &root {
        if ev.kind.as_deref() == Some("PostToolBatch") && ev.agent_id.is_none() {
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
    let aid = path_text(ev.agent_id.as_ref().unwrap_or(&Vec::new()))?;
    let dir = harness_dir(&root)?;
    let lock = File::create(dir.join(format!("{aid}.lock")))?;
    lock.lock()?;
    let out = handle_locked(&ev, &root, &role, &aid, now);
    drop(lock);
    out.map(|o| o.map(|s| s + "\n"))
}

#[allow(clippy::too_many_lines)]
fn handle_locked(ev: &Ev, root: &str, role: &str, aid: &str, now: f64) -> R<Option<String>> {
    let kind = ev.kind.clone().unwrap_or_default();
    let path: Option<Text> = match (&ev.agent_transcript_path, &ev.agent_id, &ev.transcript_path) {
        (Some(p), _, _) if !p.is_empty() => Some(p.clone()),
        (_, Some(id), Some(tp)) if !tp.is_empty() => {
            let mut s: Text = tp[..tp.len().saturating_sub(6)].to_vec();
            if !s.is_empty() && s.last() != Some(&47) {
                s.push(47);
            }
            s.extend(text("subagents/agent-"));
            s.extend(id.iter());
            s.extend(text(".jsonl"));
            Some(s)
        }
        _ => None,
    };
    let seen = match &path {
        Some(p) => {
            agent_usage(&harness_dir(root)?, aid, &path_text(p)?, pick_raise)?
        }
        None => None,
    };
    let mut name = hook::agent_name(ev.agent_id.as_ref(), ev.agent_type.as_ref(), ev.transcript_path.as_ref(), ev.agent_transcript_path.as_ref())?;
    let loaded = load_state(root, aid)?;
    let bad = matches!(loaded, Loaded::Bad);
    let mut st = match loaded {
        Loaded::State(s) => Some(s),
        _ => None,
    };
    if kind == "SubagentStart" {
        if bad {
            return Err(Stop::Silent);
        }
        if st.is_none() {
            let (rec, mixed, cands) = match claim_by_id(root, aid)? {
                Some((r, m, p)) => (Some(r), m, p),
                None => claim_pending(root, ev.agent_type.as_ref(), now)?,
            };
            let brief: &[u32] = seen.as_ref().map_or(&[], |s| &s.brief);
            let (mut b, b_set) = budget_for(role, brief)?;
            let (mut t, t_set) = time_for(role, brief)?;
            let mut source = if b_set || t_set { "brief" } else { "default" };
            if let (Some(rec), None) = (&rec, &seen) {
                let flag = |k: &str| match rec.get(k) {
                    Some(Value::Bool(x)) => Ok(*x),
                    _ => Err(Stop::Delegate),
                };
                source = if mixed {
                    "unknown"
                } else if flag("b_set")? || flag("t_set")? {
                    "brief"
                } else {
                    "default"
                };
                if !mixed {
                    b = num_val(rec.get("B"))?;
                    t = num_val(rec.get("T"))?;
                }
            }
            let s0 = St {
                role: text(role),
                b,
                t,
                base: seen.as_ref().map_or(Num::F(0.0), |s| s.usd),
                base_recorded: Some(seen.as_ref().map_or(Num::F(0.0), |s| s.usd_recorded)),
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
            r.set("resumed", J::B(seen.as_ref().is_some_and(|s| s.requests != 0))).set("base_usd", J::N(s0.base.round(6)));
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
        return Err(Stop::Silent);
    }
    let mut st = st.unwrap_or(St {
        role: text(role),
        b: 0.0,
        t: 0.0,
        base: Num::F(0.0),
        base_recorded: Some(Num::F(0.0)),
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
        let b = line_figure(&seen.brief, "Budget: USD ")?.map(|_| budget_for(role, &seen.brief)).transpose()?.map(|x| x.0);
        let t = line_figure(&seen.brief, "Time: min ")?.map(|_| time_for(role, &seen.brief)).transpose()?.map(|x| x.0);
        warn_floor(root, &base_log, b, t)?;
    }
    if !st.run_open && kind != "SubagentStop" {
        st.run_start = now;
        st.run_open = true;
    }
    if !st.brief_read {
        st.b = budget_for(role, &seen.brief)?.0;
        st.t = time_for(role, &seen.brief)?.0;
        st.brief_read = true;
    }
    // apply the raises this state has not seen
    let new_from = usize::try_from(st.raises_done).unwrap_or(0).min(seen.picked.len());
    let changed = new_from < seen.picked.len();
    for r in &seen.picked[new_from..] {
        let [usd, minutes] = raise_in(&r.text)?;
        let used_at = r.usd_before.sub(st.base);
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
        rec.set("used_at", J::N(used_at.round(6))).set("minutes_at", J::F(round(mins_at, 4)));
        log_line(root, &rec)?;
    }
    st.raises_done = seen.picked.len() as i64;
    let used = seen.usd.sub(st.base);
    let mins = active_s(&st, now) / 60.0;
    let (usd_frac, t_frac) = (used.f() / st.b, mins / st.t);
    let which = if usd_frac >= t_frac { "USD" } else { "time" };
    let frac = if t_frac > usd_frac { t_frac } else { usd_frac };
    if changed {
        st.k = due(frac);
    }
    let fields = |st: &St, rec: &mut Rec| {
        rec.set("B", J::F(round(st.b, 6))).set("T", J::F(round(st.t, 6))).set("used", J::N(used.round(6)));
        rec.set("used_recorded", J::N(seen.usd_recorded.sub(st.base_recorded.unwrap_or(Num::F(0.0))).round(6)));
        rec.set("frac", J::F(round(usd_frac, 4))).set("t_frac", J::F(round(t_frac, 4))).set("which", J::S(which.into())).set("basis", J::S(BASIS.into()));
        rec.set("requests", J::I(seen.requests)).set("unpriced", J::I(seen.unpriced)).set("active_s", J::F(round(active_s(st, now), 1)));
    };
    // `fields` is read before last_seen changes and before a stop closes the run, as in the Python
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
        log_line(root, &with_fields(rec, &field_rec))?;
        return Ok(None);
    }
    if kind == "PostToolBatch" {
        if ev.handback_in_batch? {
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
        return Ok(Some(reply(&kind, &note_text(used.f(), st.b, mins, st.t, frac))));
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
            return Ok(Some(format!("{{\"continue\": false, \"stopReason\": {}}}", jstr(&halt_text(used.f(), st.b, mins, st.t)))));
        }
        return Ok(Some(format!("{{\"decision\": \"block\", \"reason\": {}}}", jstr(&stop_text(used.f(), st.b, mins, st.t)))));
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
