//! `murmuration usage`: what a transcript or a lab's store cost, as JSON.
//!
//! For a store it lists the agents the hook's log, state files and record files know, with their runs, tokens and cost. With `--since`, an agent's window opens at its first run
//! that began then or later, and an agent without one is not listed. A cost that is not wholly known is null (`usd_priced` holds the part that is), never 0: so is that of an agent whose
//! requests cannot all be known (a record file of it is not read, or its transcript is there and cannot be read, or is gone and no record stands) and, in a window, of an agent with a request
//! without a time.
//! An agent with no requests on record (it ended before records were kept) has the USD the hook's log holds (`cost_from`), and null tokens.

use crate::budget::{self, Limits};
use crate::hook::{self, path_text, round, HARNESS, LOG};
use crate::json::{self, dumped, obj, str_of, Value};
use crate::metering::{self, plain_file, plain_open, Kept, Prices, Sum, Whole};
use crate::on_big_stack;
use crate::text::{self, text, Text};
use std::cell::Cell;
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::ExitCode;

/// Caps on what is read: a state file, the log and the registry, a record file; the agents listed.
const STATE_CAP: u64 = 1 << 16;
const LOG_CAP: u64 = 1 << 25;
const RECORD_CAP: u64 = 1 << 26;
const MAX_AGENTS: usize = 5000;
/// characters of a name or a type taken from the log
const MAX_TEXT: usize = 200;
/// The log's lines that only an agent at work causes; others (`named`, `leaf_report_unchecked`) can follow its `end`.
const AT_WORK: [&str; 6] = ["start", "note", "raise", "stop", "halt", "deny"];

/// The arguments after `usage`; nothing when they are not as the usage line says.
pub(crate) fn run(args: Vec<String>) -> Option<ExitCode> {
    let mut args = args.into_iter();
    let (mut transcript, mut store, mut since, mut read_only) = (None, None, None, false);
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--transcript" => transcript = Some(args.next()?),
            "--store" => store = Some(args.next()?),
            "--since" => since = Some(args.next()?),
            "--read-only" => read_only = true,
            _ => return None,
        }
    }
    let (what, work): (String, Box<dyn FnOnce() -> Result<String, String> + Send>) = match (transcript, store) {
        (Some(file), None) if since.is_none() && !read_only => (file.clone(), Box::new(move || of_transcript(&file))),
        (None, Some(dir)) => (dir.clone(), Box::new(move || of_store(&dir, since.as_deref(), !read_only))),
        _ => return None,
    };
    let failure = match on_big_stack(work) {
        Ok(Ok(Ok(out))) => {
            println!("{out}");
            return Some(ExitCode::SUCCESS);
        }
        Ok(Ok(Err(e))) => e,
        Ok(Err(_)) => "the read failed".to_string(),
        Err(e) => e.to_string(),
    };
    eprintln!("murmuration usage: {what}: {failure}");
    Some(ExitCode::FAILURE)
}

// ---- JSON ----

fn int(n: i128) -> Value {
    Value::Int(n.to_string())
}

fn string(s: &str) -> Value {
    Value::Str(text(s))
}

/// An amount of money, to a millionth.
fn money(usd: f64) -> Value {
    Value::Float(round(usd, 6))
}

fn number(v: Option<&Value>) -> Option<f64> {
    match v {
        Some(Value::Float(f)) => Some(*f),
        Some(Value::Int(s)) => s.parse().ok(),
        _ => None,
    }
    .filter(|f| f.is_finite())
}

fn tokens(s: &Sum) -> Value {
    obj(vec![("input", int(s.input)), ("output", int(s.output)), ("cache_read", int(s.cache_read)), ("cache_write_5m", int(s.cache_write_5m)), ("cache_write_1h", int(s.cache_write_1h))])
}

// ---- a transcript ----

fn of_transcript(file: &str) -> Result<String, String> {
    let prices = Prices::read("."); // the local file of the folder it is run in
    for problem in &prices.problems {
        eprintln!("murmuration usage: {problem}");
    }
    let models = metering::transcript_usage(file, &prices).map_err(|e| e.to_string())?;
    let mut total = Sum::default();
    let models: Vec<_> = models.iter().map(|(name, m)| {
        total.merge(m);
        (text::string(name), spent(m))
    }).collect();
    Ok(dumped(&obj(vec![("format", int(2)), ("models", obj(models)), ("totals", spent(&total))])))
}

/// The requests, tokens and cost of a sum, unrounded: USD is null when part of it is unknown.
fn spent(s: &Sum) -> Value {
    obj(vec![
        ("requests", int(s.requests.into())),
        ("tokens", tokens(s)),
        ("usd", s.usd().map_or(Value::Null, Value::Float)),
        ("usd_priced", Value::Float(s.usd_priced())),
        ("unpriced_requests", int(s.unpriced.into())),
        ("unpriced_tokens", int(s.unpriced_tokens)),
    ])
}

// ---- a store ----

/// The lab's files are read through here: a regular file inside the lab, up to a cap.
struct Lab {
    root: PathBuf,
    /// the files left unread: outside the lab, not a regular file, or over their cap
    skipped: Cell<u32>,
}

impl Lab {
    /// The bytes of a file; nothing when there is none. A file that resolves outside the lab is refused.
    fn read(&self, path: &Path, cap: u64) -> Result<Option<Vec<u8>>, String> {
        let Ok(real) = path.canonicalize() else {
            // a symlink that leads nowhere is a file that is refused, not an absent one
            return if path.symlink_metadata().is_ok() { Err(format!("{} cannot be resolved", path.display())) } else { Ok(None) };
        };
        if !real.starts_with(&self.root) {
            return Err(format!("{} is outside the lab", path.display()));
        }
        let mut data = Vec::new();
        plain_open(path, false, false).and_then(|f| f.take(cap + 1).read_to_end(&mut data)).map_err(|e| format!("cannot read {}: {e}", path.display()))?;
        if data.len() as u64 > cap {
            return Err(format!("{} is over the cap of {cap} bytes", path.display()));
        }
        Ok(Some(data))
    }

    /// `read`, with a file that cannot be read counted as skipped.
    fn read_or_skip(&self, path: &Path, cap: u64) -> Option<Vec<u8>> {
        self.read(path, cap).unwrap_or_else(|_| {
            self.skipped.set(self.skipped.get() + 1);
            None
        })
    }
}

/// The names of the entries of a folder of the store; none when it is not a folder.
fn names(dir: &Path) -> Vec<String> {
    let Ok(entries) = std::fs::read_dir(dir) else { return Vec::new() };
    let mut names: Vec<String> = entries.filter_map(Result::ok).filter_map(|e| e.file_name().into_string().ok()).collect();
    names.sort();
    names
}

/// What the hook's log says of an agent.
#[derive(Default)]
struct Logged {
    name: Option<Text>,
    kind: Option<Text>,
    /// the runs that began in the window, and when the first of them did (microseconds, and as written)
    runs: i64,
    first: Option<(i64, Text)>,
    running: bool,
    /// its last run ended, inside the window or not: a stop records the open requests
    stopped: bool,
    active_s: Option<f64>,
    last_event: Option<Text>,
    last_t: Option<Text>,
    /// what `used` says: what it gained in the window, whether it says anything, and whether part of the cost is unknown
    used: f64,
    gained: f64,
    figures: bool,
    unknown: bool,
}

impl Logged {
    fn line(&mut self, rec: &Value, t: i64, written: &Text, since: Option<i64>) {
        for (slot, key) in [(&mut self.name, "name"), (&mut self.kind, "type")] {
            if let Some(mut v) = str_of(rec.get(key)) {
                v.truncate(MAX_TEXT);
                *slot = Some(v);
            }
        }
        let event = str_of(rec.get("event")).map(|e| text::string(&e)).unwrap_or_default();
        let new = since.is_none_or(|s| t >= s);
        if event == "start" {
            if rec.get("base_usd").is_some() {
                self.used = 0.0; // a new count begins
            }
            if new {
                self.runs += 1;
                if self.first.as_ref().is_none_or(|(at, _)| t < *at) {
                    self.first = Some((t, written.clone()));
                }
            }
        }
        // without a window, a line before the first `start` counts too: the log may have been cut
        let counted = new && (self.runs > 0 || since.is_none());
        let partly = number(rec.get("unpriced")).is_some_and(|n| n > 0.0);
        if let Some(used) = number(rec.get("used")) {
            if counted {
                self.gained += (used - self.used).max(0.0);
                self.figures = true;
                self.unknown |= partly;
            }
            self.used = used;
        } else if counted && matches!(rec.get("used"), Some(Value::Null)) {
            self.figures = true;
            self.unknown = true;
        }
        if event == "end" || AT_WORK.contains(&event.as_str()) {
            self.stopped = event == "end";
            if new && counted {
                self.running = !self.stopped;
            }
        }
        if let Some(a) = number(rec.get("active_s")) {
            self.active_s = Some(a);
        }
        self.last_event = str_of(rec.get("event"));
        self.last_t = Some(written.clone());
    }
}

fn read_log(lab: &Lab, path: &Path, since: Option<i64>) -> Result<BTreeMap<String, Logged>, String> {
    let mut agents: BTreeMap<String, Logged> = BTreeMap::new();
    let mut started = BTreeSet::new();
    let data = lab.read(path, LOG_CAP)?.unwrap_or_default();
    for line in data.split(|&b| b == b'\n') {
        let Ok(rec) = json::loads(&String::from_utf8_lossy(line)) else { continue };
        let (Some(aid), Some(written)) = (str_of(rec.get("agent_id")), str_of(rec.get("t"))) else { continue };
        let Some(t) = path_text(&written).ok().and_then(|s| hook::parse_iso(&s).ok().flatten()) else { continue };
        let aid = text::string(&aid);
        if str_of(rec.get("event")).is_some_and(|e| text::eq(&e, "start")) {
            started.insert(aid.clone());
        }
        agents.entry(aid).or_default().line(&rec, t, &written, since);
    }
    // an id only other lines name (a guard's refusal of another plugin's agent) is not one of ours
    agents.retain(|aid, _| started.contains(aid));
    Ok(agents)
}

/// The last line of each id of the registry's file: (name, leaf).
fn read_registry(lab: &Lab, path: &Path) -> BTreeMap<String, (Option<Text>, Option<Text>)> {
    let data = lab.read_or_skip(path, LOG_CAP).unwrap_or_default();
    let lines = data.split(|&b| b == b'\n').filter_map(|l| json::loads(&String::from_utf8_lossy(l)).ok());
    lines.filter_map(|r| Some((text::string(&str_of(r.get("id"))?), (str_of(r.get("name")), str_of(r.get("leaf")).filter(|l| !l.is_empty()))))).collect()
}

/// The limits of each agent with a state file; the hook's binary writes `state/`, which wins over the file 0.5.0 wrote beside it.
fn read_states(lab: &Lab, harness: &Path) -> BTreeMap<String, Option<Limits>> {
    let mut states = BTreeMap::new();
    for dir in [harness.to_path_buf(), harness.join("state")] {
        for name in names(&dir) {
            // an agent id has no dot: `<agent>.scan.json`, which an earlier version kept there, and other tools' files are no states
            let Some(aid) = name.strip_suffix(".json").filter(|a| !a.contains('.')) else { continue };
            let data = lab.read_or_skip(&dir.join(&name), STATE_CAP);
            let state = data.and_then(|d| json::loads(String::from_utf8_lossy(&d).trim_start_matches('\u{feff}')).ok());
            let Some(state @ Value::Obj(_)) = state else { continue };
            if let Some(limits) = budget::limits(&state) {
                states.insert(aid.to_string(), Some(limits));
            } else {
                states.entry(aid.to_string()).or_insert(None);
            }
        }
    }
    states
}

/// The record files of each agent, by session. A session folder that is a symlink or no folder is skipped and counted.
fn record_files(lab: &Lab, harness: &Path) -> BTreeMap<String, Vec<String>> {
    let usage = harness.join("usage");
    let mut files: BTreeMap<String, Vec<String>> = BTreeMap::new();
    for session in names(&usage) {
        let dir = usage.join(&session);
        if !dir.symlink_metadata().is_ok_and(|m| m.is_dir()) {
            // a hidden file is the system's, no session
            lab.skipped.set(lab.skipped.get() + u32::from(!session.starts_with('.')));
            continue;
        }
        for name in names(&dir) {
            if let Some(aid) = name.strip_suffix(".jsonl") {
                files.entry(aid.to_string()).or_default().push(session.clone());
            }
        }
    }
    files
}

/// An agent's requests in every session that records it, each id once over the store (`seen`); whether a record file was read, and whether those requests are all of them.
fn requests_of(lab: &Lab, harness: &Path, aid: &str, sessions: &[String], prices: &Prices, write: bool, seen: &mut HashSet<Text>) -> (Vec<Kept>, bool, Whole) {
    let (mut out, mut any, mut all) = (Vec::<Kept>::new(), false, Whole::Yes);
    let mut at: HashMap<Text, usize> = HashMap::new();
    // the hook's lock of this agent, held while its files are brought up to date; without it nothing is written
    let lock = (write && !sessions.is_empty()).then(|| budget::lock_agent(harness, aid).ok()).flatten();
    for session in sessions {
        let records = harness.join("usage").join(session).join(format!("{aid}.jsonl"));
        if !plain_file(&records) {
            lab.skipped.set(lab.skipped.get() + 1);
            all = Whole::No;
            continue;
        }
        let Some(data) = lab.read_or_skip(&records, RECORD_CAP) else {
            all = Whole::No;
            continue;
        };
        any = true;
        let (kept, whole) = metering::kept_requests(harness, session, aid, &data, prices, budget::pick_raise, lock.is_some());
        all = all.max(whole);
        for k in kept {
            // of this agent's copies the better one stays, and an id another agent holds stays with it
            match k.key.clone() {
                Some(key) => match at.get(&key) {
                    // INDEX: `at` holds positions of `out`
                    Some(&i) if k.rank() > out[i].rank() => out[i] = k,
                    None if seen.insert(key.clone()) => {
                        at.insert(key, out.len());
                        out.push(k);
                    }
                    _ => {}
                },
                None => out.push(k),
            }
        }
    }
    (out, any, all)
}

fn of_store(store: &str, since: Option<&str>, write: bool) -> Result<String, String> {
    let since = match since {
        Some(s) => Some(hook::parse_iso(s).ok().flatten().ok_or_else(|| format!("--since {s}: not a time such as 2026-12-31T10:00:00+09:00"))?),
        None => None,
    };
    let dir = Path::new(store).canonicalize().map_err(|e| format!("{store}: {e}"))?;
    // the lab is what holds the store as it was named: a store that is a symlink out of it is not read
    let root = match Path::new(store).parent() {
        Some(p) if !p.as_os_str().is_empty() => p.canonicalize(),
        _ => Path::new(".").canonicalize(),
    }
    .map_err(|e| e.to_string())?;
    let prices = Prices::read(&root.to_string_lossy());
    let lab = Lab { root, skipped: Cell::new(0) };
    let harness = dir.join(HARNESS);
    let mut log = read_log(&lab, &dir.join(LOG), since)?;
    let registry = read_registry(&lab, &dir.join("agents.jsonl"));
    let mut states = read_states(&lab, &harness);
    let mut records = record_files(&lab, &harness);

    let mut ids: BTreeSet<&String> = log.keys().chain(states.keys()).chain(records.keys()).collect();
    // the registry only names what these list, so no path is made of an id the hook would refuse
    ids.retain(|a| {
        let safe = budget::safe_id(a);
        lab.skipped.set(lab.skipped.get() + u32::from(!safe));
        safe
    });
    let mut ids: Vec<(Option<i64>, String)> = ids.into_iter().map(|a| (log.get(a).and_then(|l| l.first.as_ref()).map(|f| f.0), a.clone())).collect();
    ids.retain(|(first, _)| since.is_none() || first.is_some());
    ids.sort();
    // past the cap the latest are listed
    let cut = ids.len().saturating_sub(MAX_AGENTS);
    ids.drain(..cut);

    let mut seen = HashSet::new();
    let mut agents = Vec::new();
    let mut total = Sum::default();
    let (mut total_usd, mut unknown, mut without_tokens, mut untimed) = (0.0, 0_i64, 0_i64, 0_i64);
    for (first, aid) in ids {
        let entry = log.remove(&aid).unwrap_or_default();
        let sessions = records.remove(&aid).unwrap_or_default();
        let (requests, recorded, all) = requests_of(&lab, &harness, &aid, &sessions, &prices, write, &mut seen);
        let all = all == Whole::Yes || (all == Whole::IfStopped && entry.stopped);
        let mut sum = Sum::default();
        let mut lost = 0; // its requests that no window can be said to hold
        for r in &requests {
            match (first, r.ts()) {
                // CAST: microseconds of this era are exact in an f64
                (Some(from), Some(ts)) if since.is_some() && ts < from as f64 / 1e6 => {}
                (_, None) if since.is_some() => lost += i64::from(r.counts()),
                _ => sum.add(r, &prices),
            }
        }
        let from_log = requests.is_empty() && (entry.figures || !recorded);
        let (usd, priced) = if from_log {
            ((entry.figures && !entry.unknown).then_some(entry.gained), entry.gained)
        } else {
            (sum.usd().filter(|_| all && lost == 0), sum.usd_priced())
        };
        untimed += lost;
        total_usd += priced;
        unknown += i64::from(usd.is_none());
        without_tokens += i64::from(from_log);
        total.merge(&sum);
        let limits = states.remove(&aid).flatten();
        let (name, leaf) = registry.get(&aid).cloned().unwrap_or_default();
        let opt = |t: Option<Text>| t.map_or(Value::Null, Value::Str);
        let figure = |f: Option<f64>| f.map_or(Value::Null, Value::Float);
        let fraction = match (&limits, usd) {
            (Some(l), Some(u)) if l.usd > 0.0 => Value::Float(round(u / l.usd, 4)),
            _ => Value::Null,
        };
        let prices_taken = sum.prices.iter().map(|(source, date)| obj(vec![("source", string(source)), ("date", string(date))])).collect();
        agents.push(obj(vec![
            ("agent_id", string(&aid)),
            ("name", opt(entry.name.or(name))),
            ("type", opt(entry.kind)),
            ("role", opt(limits.as_ref().map(|l| l.role.clone()))),
            ("leaf", opt(leaf)),
            ("limit_usd", figure(limits.as_ref().map(|l| l.usd))),
            ("limit_min", figure(limits.as_ref().map(|l| l.minutes))),
            ("runs", int(entry.runs.into())),
            ("running", Value::Bool(entry.running)),
            ("active_s", figure(entry.active_s.or(limits.as_ref().map(|l| l.active_s)))),
            ("last_event", opt(entry.last_event)),
            ("last_event_t", opt(entry.last_t)),
            ("requests", if from_log { Value::Null } else { int(sum.requests.into()) }),
            ("tokens", if from_log { Value::Null } else { tokens(&sum) }),
            ("usd", usd.map_or(Value::Null, money)),
            ("usd_priced", money(priced)),
            ("fraction", fraction),
            ("unpriced_requests", int(sum.unpriced.into())),
            ("unpriced_tokens", int(sum.unpriced_tokens)),
            ("cost_from", string(if from_log { "harness.jsonl" } else { "records" })),
            ("prices", Value::Arr(prices_taken)),
        ]));
    }
    let totals = obj(vec![
        ("requests", int(total.requests.into())),
        ("tokens", tokens(&total)),
        ("usd", if unknown > 0 { Value::Null } else { money(total_usd) }),
        ("usd_priced", money(total_usd)),
        ("unpriced_requests", int(total.unpriced.into())),
        ("unpriced_tokens", int(total.unpriced_tokens)),
        ("agents_with_unknown_cost", int(unknown.into())),
        ("agents_without_tokens", int(without_tokens.into())),
        ("untimed_requests", int(untimed.into())),
    ]);
    Ok(dumped(&obj(vec![
        ("format", int(2)),
        ("agents", Value::Arr(agents)),
        ("totals", totals),
        ("not_counted", Value::Arr(["main threads", "other plugins' agents", "compaction calls that name no agent"].map(string).into())),
        ("price_problems", Value::Arr(prices.problems.iter().map(|p| string(p)).collect())),
        ("skipped_files", int(lab.skipped.get().into())),
        ("truncated", Value::Bool(cut > 0)),
    ])))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// G7. The mistake this stands against: the query lists the wrong agents, runs or tokens (a run or a request from before `--since` counted, a late request missed, a copied one counted twice).
    #[test]
    fn a_store_query_counts_the_agents_runs_and_tokens_since_its_start_time() {
        let tmp = std::env::temp_dir().join(format!("murmuration-usage-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&tmp);
        let store = tmp.join("lab").join("store");
        let at = |min: u32| format!("2026-12-01T10:{min:02}:00.000+00:00");
        let put = |path: PathBuf, lines: &[String]| {
            std::fs::create_dir_all(path.parent().unwrap_or(&path)).unwrap();
            std::fs::write(path, lines.iter().map(|l| format!("{l}\n")).collect::<String>()).unwrap();
        };
        let event = |aid: &str, event: &str, min: u32, more: &str| format!(r#"{{"event":"{event}","agent_id":"{aid}","type":"x:implementer","t":"{}"{more}}}"#, at(min));
        put(store.join(LOG), &[
            event("a1", "start", 0, ""), event("a1", "end", 1, ""), event("b2", "start", 1, ""), event("b2", "end", 2, ""), event("a1", "start", 10, ""), event("a1", "end", 11, ""),
            event("c3", "start", 12, ""), event("c3", "end", 13, r#","used":0.5"#), event("d4", "start", 14, ""),
            // e5 has the log alone: `used` runs on over a resume (1.0 to 1.25), `base_usd` begins a new count (0.5), and lines after an end do not mean running
            event("e5", "start", 2, r#","base_usd":0.0"#), event("e5", "end", 3, r#","used":1.0"#), event("e5", "start", 15, ""), event("e5", "end", 16, r#","used":1.25"#),
            event("e5", "start", 18, r#","base_usd":0.0"#), event("e5", "end", 19, r#","used":0.5"#), event("e5", "named", 20, ""), event("e5", "leaf_report_unchecked", 20, ""),
            event("f6", "start", 21, ""), event("g7", "start", 22, ""),
            // an id that is no file name: no agent, and no path is made of it
            event("../../escape", "start", 23, ""),
        ]);
        let seconds = |min: u32| hook::parse_iso(&at(min)).ok().flatten().unwrap() / 1_000_000;
        let record = |id: &str, min: u32, input: u32| format!(r#"{{"v":1,"request":"{id}","ts":{}.0,"endpoint":"h","model":"m","input":{input},"output":1,"output_estimate":0}}"#, seconds(min) + 1);
        let header = |aid: &str| {
            let transcript = tmp.join("host").join("s1").join("subagents").join(format!("agent-{aid}.jsonl"));
            (format!(r#"{{"v":1,"agent":"{aid}","transcript":{}}}"#, dumped(&string(&transcript.to_string_lossy()))), transcript)
        };
        let usage = store.join(HARNESS).join("usage");
        let (head, transcript) = header("a1");
        put(usage.join("s1").join("a1.jsonl"), &[head, record("r0", 0, 1000), record("r1", 10, 10)]);
        // the transcript also holds a request the record file does not
        let line = |id: &str, input: u32| format!(r#"{{"type":"assistant","timestamp":"{}","requestId":"{id}","message":{{"model":"m","usage":{{"input_tokens":{input},"output_tokens":1}},"content":[]}}}}"#, at(10).replace(":00.000", ":30.000"));
        put(transcript, &[line("r1", 10), line("r2", 200)]);
        put(usage.join("s1").join("b2.jsonl"), &[header("b2").0, record("r3", 1, 5000)]);
        // a copied session, and a request without a time: its window is not known, so neither is the cost
        let untimed = r#"{"v":1,"request":"r4","endpoint":"h","model":"m","input":7,"output":1,"output_estimate":0}"#.to_string();
        put(usage.join("s2").join("d4.jsonl"), &[header("d4").0, record("r1", 10, 10), untimed]);

        // f6 and g7 have only the header: f6's transcript is not there, so nothing is known of it; g7's is there and holds nothing yet
        put(usage.join("s1").join("f6.jsonl"), &[header("f6").0]);
        let (head, transcript) = header("g7");
        put(usage.join("s1").join("g7.jsonl"), &[head]);
        put(transcript, &[]);
        // a query that writes takes an agent's lock: what stands beside the store, or behind a symlinked lock, stays as it is
        let victims = [tmp.join("lab").join("escape.lock"), tmp.join("victim")];
        victims.iter().for_each(|v| put(v.clone(), &["keep".to_string()]));
        #[cfg(unix)]
        std::os::unix::fs::symlink(&victims[1], store.join(HARNESS).join("g7.lock")).unwrap();

        let out = json::loads(&of_store(&store.to_string_lossy(), Some(&at(9)), false).unwrap()).unwrap();
        of_store(&store.to_string_lossy(), Some(&at(9)), true).unwrap();
        let after = victims.map(|v| std::fs::read_to_string(v).unwrap());
        let _ = std::fs::remove_dir_all(&tmp);
        assert_eq!(after, ["keep\n", "keep\n"]);
        let Some(Value::Arr(agents)) = out.get("agents") else { panic!("no agents") };
        let seen: Vec<String> = agents
            .iter()
            .map(|a| {
                let input = a.get("tokens").and_then(|t| t.get("input"));
                let usd = dumped(a.get("usd").unwrap());
                let running = dumped(a.get("running").unwrap());
                format!("{} running={running} runs={} requests={} input={} usd_priced={} usd={usd}", text::string(&str_of(a.get("agent_id")).unwrap()), number(a.get("runs")).unwrap(), dumped(a.get("requests").unwrap()), input.map_or_else(|| "null".into(), dumped), number(a.get("usd_priced")).unwrap())
            })
            .collect();
        assert_eq!(seen, [
            "a1 running=false runs=1 requests=2 input=210 usd_priced=0 usd=null",
            "c3 running=false runs=1 requests=null input=null usd_priced=0.5 usd=0.5",
            "d4 running=true runs=1 requests=0 input=0 usd_priced=0 usd=null",
            "e5 running=false runs=2 requests=null input=null usd_priced=0.75 usd=0.75",
            "f6 running=true runs=1 requests=0 input=0 usd_priced=0 usd=null",
            "g7 running=true runs=1 requests=0 input=0 usd_priced=0 usd=0.0",
        ]);
    }
}
