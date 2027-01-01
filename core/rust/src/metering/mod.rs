//! What a transcript cost: the requests it holds, priced as the hook charges them.
//!
//! Nothing here knows of budgets, ledgers or hand-backs.
//! `agent_usage` reads what an agent's transcript and the session's compaction log gained since the last call.
//! `context_size` reads the end of the main thread's transcript.

// the query that reads these comes with the next commit
#![allow(dead_code, unused_imports)]

mod figure;
mod price;
mod records;
mod resume;
mod transcript;

use crate::hook::{sum, Num};
use crate::platform::plain_file;
use crate::text::Text;
pub(crate) use figure::figure;
use price::cache_write_5m;
pub(crate) use price::Prices;
pub(crate) use records::record_files;
pub(crate) use resume::Facts;
use resume::{load_resume, save_resume, Files, Resume, Saved};
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::io;
use std::path::{Path, PathBuf};
use transcript::{charged_output, read_calls, requests, scan, scan_resume, Calls, Req};

pub(crate) use transcript::context_size;

/// Says of a coordinator message's text what the caller keeps of it, if anything, and whether it holds a value the caller cannot read.
pub(crate) type Pick = fn(&[u32]) -> (Option<Text>, bool);

/// The kinds of value a call could not read: `line`, `tokens`, `content`, `model`, `request_id`, `time`, `raise`, and `price_file: <file>: <what>` for each part of a price file that is left out.
pub(crate) type Skipped = BTreeSet<String>;

/// A coordinator message the caller picked.
#[derive(Clone)]
pub(crate) struct Picked {
    /// what the pick kept of the message
    pub(crate) text: Text,
    pub(crate) ts: Option<f64>,
    /// the requests read before it
    n: usize,
}

/// A point in an agent's usage; what came before it is not counted. The default counts everything.
#[derive(Clone, Copy, Default)]
pub(crate) struct Start {
    /// the agent's own requests before it, in the order of its transcript
    pub(crate) requests: usize,
    /// compaction calls have no place among them: those after this time count, all of them when it is 0
    pub(crate) time: f64,
}

/// What a part of an agent's usage cost. With `unpriced` above 0 the figures are a lower bound: those requests are in neither.
pub(crate) struct Spend {
    pub(crate) usd: Num,
    pub(crate) unpriced: i64,
    /// the tokens of those requests
    pub(crate) unpriced_tokens: i64,
}

impl Spend {
    /// Whether `usd`, what is left of this spend after an offset, says nothing: nothing of it has a price.
    pub(crate) fn is_unknown(&self, usd: Num) -> bool {
        self.unpriced > 0 && usd.f() == 0.0
    }
}

/// What a transcript says so far. Its requests are priced when a spend is asked.
pub(crate) struct Usage<'a> {
    /// the first user message
    pub(crate) brief: Text,
    /// the agent's own requests: those closed, then the open ones
    closed: Vec<(u64, Req)>,
    tail: Vec<(Option<Text>, Req)>,
    /// its compaction calls
    calls: Vec<(Option<Text>, Req)>,
    prices: &'a Prices,
    pub(crate) requests: i64,
    pub(crate) picked: Vec<Picked>,
    pub(crate) skipped: Skipped,
}

impl<'a> Usage<'a> {
    /// Takes what a read holds, once nothing more is written from it.
    fn new(read: Resume, prices: &'a Prices) -> Self {
        let Resume { brief, closed, tail, calls, picked, skipped, .. } = read;
        let (closed, calls) = (closed.rows, calls.done);
        let mut usage = Self { brief: brief.unwrap_or_default(), closed, tail, calls, prices, requests: 0, picked, skipped };
        usage.requests = usage.turns().chain(usage.calls.iter().map(|c| &c.1)).map(|r| i64::from(r.counts())).sum();
        usage
    }

    fn turns(&self) -> impl Iterator<Item = &Req> {
        self.closed.iter().map(|c| &c.1).chain(self.tail.iter().map(|t| &t.1))
    }

    /// The number of the agent's own requests: the `Start` of what comes after them.
    pub(crate) fn len(&self) -> usize {
        self.closed.len() + self.tail.len()
    }

    /// What was spent since `start`.
    pub(crate) fn since(&self, start: Start) -> Spend {
        self.spend(start, usize::MAX, f64::INFINITY)
    }

    /// What was spent from `start` to the message.
    pub(crate) fn before(&self, start: Start, message: &Picked) -> Spend {
        self.spend(start, message.n, message.ts.unwrap_or(f64::NEG_INFINITY))
    }

    fn spend(&self, start: Start, requests: usize, time: f64) -> Spend {
        let to = requests.min(self.len());
        let from = start.requests.min(to);
        let calls = self.calls.iter().map(|c| &c.1).filter(|r| match r.ts {
            Some(at) => (start.time == 0.0 || at > start.time) && at <= time,
            None => start.time == 0.0 && time == f64::INFINITY,
        });
        let mut after = self.turns().skip(from).take(to - from).chain(calls).peekable();
        let none = after.peek().is_none();
        let mut spent = Sum::default();
        after.for_each(|r| spent.request(r, self.prices));
        // the int 0 of an empty sum when there is no request at all
        let usd = if none { Num::I0 } else { Num::F(spent.usd_priced()) };
        Spend { usd, unpriced: spent.unpriced, unpriced_tokens: i64::try_from(spent.unpriced_tokens).unwrap_or(i64::MAX) }
    }
}

/// An agent whose usage is read.
pub(crate) struct Agent<'a> {
    /// the store's harness folder
    pub(crate) harness: &'a Path,
    /// the main transcript, whose name is the session's and whose folder of the same name holds the compaction log; without it nothing is kept
    pub(crate) main: Option<&'a str>,
    pub(crate) id: &'a str,
    /// the agent's own transcript
    pub(crate) transcript: &'a str,
    pub(crate) prices: &'a Prices,
}

/// The usage of an agent's transcript and compaction calls; nothing when the transcript cannot be opened.
///
/// It keeps the agent's record file and resume point under `usage/<session>/`, so the caller holds the agent's lock.
/// At a `stop` the open requests are recorded too.
pub(crate) fn agent_usage<'a>(agent: &Agent<'a>, stop: bool, pick: Pick) -> Option<Usage<'a>> {
    let mut usage = scan_agent(agent, stop, pick, endpoint().as_deref())?;
    usage.skipped.extend(agent.prices.problems.iter().map(|p| format!("price_file: {p}")));
    Some(usage)
}

/// Keeps on record which endpoint the main thread of `session` sends its requests to now; transcripts do not say.
pub(crate) fn note_main_endpoint(harness: &Path, session: &str, now: f64) -> io::Result<()> {
    records::note_endpoint(harness, session, endpoint().as_deref(), now)
}

/// The host name of the model endpoint this environment sends requests to; nothing when it cannot be told (another cloud provider, or a base URL without a plain host name).
/// Nothing else of the URL is kept: no path, no user part, no key.
fn endpoint() -> Option<String> {
    let set = |name: &str| std::env::var(name).ok().filter(|v| !v.is_empty());
    let on = |provider: &str| set(&format!("CLAUDE_CODE_USE_{provider}")).is_some_and(|v| matches!(v.trim().to_ascii_lowercase().as_str(), "1" | "true" | "yes" | "on"));
    if ["BEDROCK", "VERTEX", "FOUNDRY", "MANTLE", "ANTHROPIC_AWS", "ANTHROPIC_GOOGLE_CLOUD"].iter().any(|p| on(p)) {
        return None;
    }
    match set("ANTHROPIC_BASE_URL") {
        Some(url) => host_of(&url),
        None => (!on("GATEWAY")).then(|| "api.anthropic.com".to_string()),
    }
}

/// The host name of a URL, in lower case; nothing when it is not plainly one.
fn host_of(url: &str) -> Option<String> {
    let url = url.trim();
    let (_, rest) = url.split_once("://")?; // without a scheme, anything could stand there, a key too
    let (authority, path) = rest.split_at(rest.find(['/', '?', '#']).unwrap_or(rest.len()));
    if path.contains('@') {
        return None; // a `/` inside a password: what stands before it is not the host
    }
    let authority = authority.rsplit_once('@').map_or(authority, |(_, host)| host);
    let (host, port, v6) = match authority.strip_prefix('[').and_then(|a| a.split_once(']')) {
        Some((host, port)) => (host, port.strip_prefix(':').unwrap_or(port), true),
        None => authority.split_once(':').map_or((authority, "", false), |(host, port)| (host, port, false)),
    };
    (plain_host(host, v6) && port.chars().all(|c| c.is_ascii_digit())).then(|| host.to_ascii_lowercase())
}

/// Whether `host` is a host name and nothing more; `v6` lets an IPv6 address have its colons.
fn plain_host(host: &str, v6: bool) -> bool {
    !host.is_empty() && host.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '-' | '_') || (v6 && c == ':'))
}

/// What some requests add up to.
#[derive(Clone, Default)]
pub(crate) struct Sum {
    pub(crate) requests: i64,
    pub(crate) input: i128,
    /// the output tokens charged, not the recorded count: for each request the larger of that count and the estimate from its content
    pub(crate) output: i128,
    pub(crate) cache_read: i128,
    /// with the cache writes of unsaid duration
    pub(crate) cache_write_5m: i128,
    pub(crate) cache_write_1h: i128,
    /// requests without a known price, and their tokens
    pub(crate) unpriced: i64,
    pub(crate) unpriced_tokens: i128,
    /// the cost of each of the others
    costs: Vec<f64>,
    /// the source and date of the prices they took
    pub(crate) prices: BTreeSet<(String, String)>,
}

impl Sum {
    pub(crate) fn add(&mut self, kept: &Kept, prices: &Prices) {
        self.request(&kept.req, prices);
    }

    fn request(&mut self, r: &Req, prices: &Prices) {
        let (out, write_5m) = (charged_output(r), cache_write_5m(r));
        self.requests += i64::from(r.counts());
        self.input += r.inp;
        self.output += out;
        self.cache_read += r.cr;
        self.cache_write_5m += write_5m;
        self.cache_write_1h += r.cw1;
        match prices.price(r, out) {
            Some(c) => {
                self.costs.push(c.usd);
                self.prices.insert((c.source.to_string(), c.date.to_string()));
            }
            None if r.counts() => {
                self.unpriced += 1;
                self.unpriced_tokens += r.inp + out + r.cr + write_5m + r.cw1;
            }
            None => {}
        }
    }

    pub(crate) fn merge(&mut self, other: &Self) {
        self.requests += other.requests;
        self.input += other.input;
        self.output += other.output;
        self.cache_read += other.cache_read;
        self.cache_write_5m += other.cache_write_5m;
        self.cache_write_1h += other.cache_write_1h;
        self.unpriced += other.unpriced;
        self.unpriced_tokens += other.unpriced_tokens;
        self.costs.extend_from_slice(&other.costs);
        self.prices.extend(other.prices.iter().cloned());
    }

    /// The cost of the requests that have a price.
    pub(crate) fn usd_priced(&self) -> f64 {
        sum(&self.costs).f()
    }

    /// The cost of them all; nothing when one of them has none.
    pub(crate) fn usd(&self) -> Option<f64> {
        (self.unpriced == 0).then(|| self.usd_priced())
    }
}

/// The totals of a transcript, by model name as it writes it (empty when it writes none).
///
/// The transcript is read whole, with the reader and the prices of `agent_usage`. No resume point is used or written, and compaction calls are not counted.
pub(crate) fn transcript_usage(transcript: &str, prices: &Prices) -> io::Result<BTreeMap<Text, Sum>> {
    std::fs::File::open(transcript)?;
    let requests = requests(transcript, endpoint().as_deref()).ok_or_else(|| io::Error::other("cannot be read"))?;
    let mut models: BTreeMap<Text, Sum> = BTreeMap::new();
    for (_, r) in &requests {
        models.entry(r.model.clone().unwrap_or_default()).or_default().request(r, prices);
    }
    models.retain(|_, m| m.requests > 0); // Claude Code's own `<synthetic>` records hold nothing
    Ok(models)
}

/// `agent_usage` with the endpoint given. `endpoint` is noted on the requests this call reads first.
/// A file of the agent that is not a regular file (a symlink, a FIFO) is refused: the transcript is read whole and nothing is written.
fn scan_agent<'a>(agent: &Agent<'a>, stop: bool, pick: Pick, endpoint: Option<&str>) -> Option<Usage<'a>> {
    let path = agent.transcript;
    let Some((main, session)) = agent.main.and_then(|m| Some((m, Path::new(m).file_stem()?.to_string_lossy()))) else {
        return scan(path, pick, endpoint).map(|read| Usage::new(read, agent.prices));
    };
    let session = session.as_ref();
    let log = PathBuf::from(main.strip_suffix(".jsonl").unwrap_or(main)).join("subagents").join("model-calls").join("calls.jsonl.record");
    let files = Files::new(agent.harness, session, agent.id);
    if !(plain_file(&files.records) && plain_file(&files.resume) && plain_file(&files.rows)) {
        let mut calls = Calls::default();
        read_calls(&log, agent.id, &mut calls, endpoint);
        return scan(path, pick, endpoint).map(|read| Usage::new(Resume { calls, ..read }, agent.prices));
    }
    // the record file says whose transcript this is from the agent's first call on, before the transcript may exist
    let mut reclen = std::fs::metadata(&files.records).map(|m| m.len()).ok();
    if reclen.is_none() && records::create(&files, agent, session, endpoint).is_ok() {
        reclen = std::fs::metadata(&files.records).map(|m| m.len()).ok();
    }
    if std::fs::metadata(path).is_err() {
        return None; // the records stand
    }
    let mut new = read_new(agent, &log, resume_of(&files, reclen), pick, endpoint)?;
    keep(&files, agent, session, &mut new, stop);
    Some(Usage::new(new.0, agent.prices))
}

/// The resume point, when it fits a record file of `reclen` bytes: another length was written since (a crash between the two), so the transcript is read from the start and merged.
fn resume_of(files: &Files, reclen: Option<u64>) -> Option<Saved> {
    load_resume(files).filter(|p| Some(p.reclen) == reclen)
}

/// What a read found: where it ended, and where the one before it had.
type New = (Resume, Option<(u64, u64)>);

/// What the transcript and the compaction log gained since `prev`; `endpoint` is noted on the requests seen first. Nothing is written.
fn read_new(agent: &Agent, log: &Path, mut prev: Option<Saved>, pick: Pick, endpoint: Option<&str>) -> Option<New> {
    let mut calls = prev.as_mut().map(|p| std::mem::take(&mut p.calls)).unwrap_or_default();
    let prev_off = prev.as_ref().map(|p| (p.off, calls.off));
    let skipped = read_calls(log, agent.id, &mut calls, endpoint);
    let mut resume = scan_resume(agent.transcript, prev, pick, endpoint)?;
    resume.skipped.extend(skipped);
    resume.calls = calls;
    Some((resume, prev_off))
}

/// Writes what a read found: the records first, so that the resume point moves only past what they hold.
fn keep(files: &Files, agent: &Agent, session: &str, new: &mut New, stop: bool) {
    let (resume, prev_off) = new;
    if let Ok(wrote) = records::write(files, agent, session, resume, stop) {
        if wrote || resume.fresh || *prev_off != Some((resume.off, resume.calls.off)) {
            let _ = save_resume(files, resume);
        }
    }
}

/// A request a store holds of an agent.
pub(crate) struct Kept {
    /// the request id, which a copy of the session repeats
    pub(crate) key: Option<Text>,
    req: Req,
}

impl Kept {
    pub(crate) fn ts(&self) -> Option<f64> {
        self.req.ts
    }

    pub(crate) fn counts(&self) -> bool {
        self.req.counts()
    }

    /// Of two copies of a request the greater is the better one: more output charged, then a known endpoint.
    pub(crate) fn rank(&self) -> (i128, bool) {
        (charged_output(&self.req), self.req.endpoint.is_some())
    }
}

/// Whether the requests found are all of the agent's; the later of two answers is the weaker one.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub(crate) enum Whole {
    Yes,
    /// the transcript is gone and no resume point fits the records: they are all only if the agent stopped, which records its open requests
    IfStopped,
    No,
}

/// An agent's requests of one session: those of its record file, whose bytes `read` gives (no answer when it gives none), and over them what its transcript and the compaction log have gained since the hook last read
/// them (the last request of a stopped agent, the open ones of a killed one). A request seen first here takes the endpoint last recorded for the agent, never this process's.
/// With `write`, and an endpoint on record, the files are brought up to date as the hook's stop does, and the caller holds the agent's lock; else nothing is written.
/// When the transcript is gone, the resume point gives the open requests and the compaction calls the records lack.
pub(crate) fn kept_requests(harness: &Path, session: &str, id: &str, read: &dyn Fn(&Path) -> Option<Vec<u8>>, prices: &Prices, pick: Pick, write: bool) -> Option<(Vec<Kept>, Whole)> {
    let files = Files::new(harness, session, id);
    let records = read(&files.records)?;
    let (transcript, mut requests, recorded) = records::read(&records);
    let mut out: Vec<Kept> = requests.drain(..).map(|(key, req)| Kept { key, req }).collect();
    let plain = plain_file(&files.records) && plain_file(&files.resume) && plain_file(&files.rows);
    let prev = if plain { resume_of(&files, Some(records.len() as u64)) } else { None };
    if transcript.as_ref().is_none_or(|t| std::fs::metadata(t).is_err_and(|e| e.kind() == io::ErrorKind::NotFound)) {
        let resumed = prev.is_some();
        if let Some(p) = prev {
            lay_over(&mut out, p.tail.into_iter().chain(p.calls.done));
        }
        let whole = match (out.is_empty(), resumed) {
            (true, _) => Whole::No,
            (false, true) => Whole::Yes,
            (false, false) => Whole::IfStopped,
        };
        return Some((out, whole));
    }
    // the transcript is a `.jsonl` file in the session's `subagents` folder, or below it
    let Some(path) = transcript.filter(|t| t.ends_with(".jsonl") && std::fs::metadata(t).is_ok_and(|m| m.is_file())) else {
        return Some((out, Whole::No));
    };
    let Some(folder) = Path::new(&path).ancestors().find(|a| a.ends_with("subagents")).and_then(Path::parent) else {
        return Some((out, Whole::No));
    };
    let main = format!("{}.jsonl", folder.display());
    let agent = Agent { harness, main: Some(&main), id, transcript: &path, prices };
    let last = prev.as_ref().and_then(|p| p.tail.iter().rev().find_map(|(_, r)| r.endpoint.clone())).or(recorded);
    let log = folder.join("subagents").join("model-calls").join("calls.jsonl.record");
    let Some(mut new) = read_new(&agent, &log, prev, pick, last.as_deref()) else {
        return Some((out, Whole::No));
    };
    // without an endpoint nothing is written: the hook would take a request stored so as read, and it would stay without a price
    if write && plain && last.is_some() {
        keep(&files, &agent, session, &mut new, true);
    }
    lay_over(&mut out, new.0.tail.into_iter().chain(new.0.calls.done));
    Some((out, Whole::Yes))
}

/// The requests of a thread the hook keeps no record of (a main thread, an agent without a budget), and what its transcript says of sessions; nothing when the transcript cannot be read.
///
/// With a `harness`, they are read on from the resume point under `usage/<session>/unlisted/`, which lists no agent for this version or 0.6.0, and from the records there when the transcript has lost them.
/// With `write`, those files are brought up to date, and the caller holds the lock. No endpoint is stored: the caller takes it from the main thread's notes.
pub(crate) fn thread_requests(harness: Option<&Path>, session: &str, id: &str, transcript: &str, main: &str, prices: &Prices, write: bool) -> Option<(Vec<Kept>, Facts)> {
    let files = harness.map(|h| Files::new(h, &format!("{session}/unlisted"), id)).filter(|f| plain_file(&f.records) && plain_file(&f.resume) && plain_file(&f.rows));
    let stored = files.as_ref().and_then(|f| std::fs::read(&f.records).ok());
    let agent = Agent { harness: harness.unwrap_or(Path::new("")), main: Some(main), id, transcript, prices };
    let log = PathBuf::from(main.strip_suffix(".jsonl").unwrap_or(main)).join("subagents").join("model-calls").join("calls.jsonl.record");
    let prev = files.as_ref().and_then(|f| resume_of(f, stored.as_ref().map(|s| s.len() as u64)));
    let mut new = read_new(&agent, &log, prev, |_| (None, false), None)?;
    if let Some(files) = files.as_ref().filter(|_| write) {
        if stored.is_some() || records::create(files, &agent, session, None).is_ok() {
            keep(files, &agent, session, &mut new, true);
        }
    }
    let mut out: Vec<Kept> = stored.map_or_else(Vec::new, |s| records::read(&s).1.into_iter().map(|(key, req)| Kept { key, req }).collect());
    let facts = std::mem::take(&mut new.0.facts);
    lay_over(&mut out, new.0.tail.into_iter().chain(new.0.calls.done));
    out.iter_mut().for_each(|k| k.req.blocks = HashSet::new()); // only a read that goes on needs them, and a query holds every thread
    Some((out, facts))
}

/// Lays what a transcript read or a resume point holds over the records' requests.
fn lay_over(out: &mut Vec<Kept>, newer: impl Iterator<Item = (Option<Text>, Req)>) {
    let mut at: HashMap<Option<Text>, usize> = out.iter().enumerate().map(|(i, k)| (k.key.clone(), i)).collect();
    for (key, mut req) in newer {
        if !req.counts() {
            continue;
        }
        match at.get(&key) {
            // INDEX: `at` holds positions of `out`
            Some(&i) => {
                let old = &mut out[i].req;
                req.endpoint = old.endpoint.take().or(req.endpoint);
                req.ts = req.ts.or(old.ts);
                *old = req;
            }
            None => {
                at.insert(key.clone(), out.len());
                out.push(Kept { key, req });
            }
        }
    }
}
