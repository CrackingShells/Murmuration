//! What a transcript cost: the requests it holds, priced as the hook charges them.
//!
//! Nothing here knows of budgets, ledgers or hand-backs. `agent_usage` reads only what an agent's transcript and the session's compaction log gained since the last call, `context_size` the main thread's tail.

mod price;
mod records;
mod resume;
mod transcript;

use crate::hook::{sum, Num};
use crate::text::Text;
use price::cache_write_5m;
pub(crate) use price::Prices;
pub(crate) use resume::replace;
use resume::{load_resume, plain_file, save_resume, Files};
use std::collections::{BTreeMap, BTreeSet};
use std::io;
use std::path::{Path, PathBuf};
use transcript::{charged_output, figures_of, read_calls, requests, scan, scan_resume, Calls};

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
    /// with the output tokens as the transcript records them
    pub(crate) usd_recorded: Num,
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

/// The figures of a request (`figures_of`).
type Figures = (f64, f64, i64, i64, i64);

/// What a transcript says so far.
pub(crate) struct Usage {
    /// the first user message
    pub(crate) brief: Text,
    /// the agent's own requests
    turns: Vec<Figures>,
    /// its compaction calls, each with its time
    calls: Vec<(Option<f64>, Figures)>,
    pub(crate) requests: i64,
    pub(crate) picked: Vec<Picked>,
    pub(crate) skipped: Skipped,
}

impl Usage {
    /// The number of the agent's own requests: the `Start` of what comes after them.
    pub(crate) fn len(&self) -> usize {
        self.turns.len()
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
        let to = requests.min(self.turns.len());
        let turns = self.turns[start.requests.min(to)..to].iter(); // INDEX: both ends are cut to the length
        let calls = self.calls.iter().filter(|(at, _)| match at {
            Some(at) => (start.time == 0.0 || *at > start.time) && *at <= time,
            None => start.time == 0.0 && time == f64::INFINITY,
        });
        let figures: Vec<Figures> = turns.copied().chain(calls.map(|c| c.1)).collect();
        let usd = |of: fn(&Figures) -> f64| sum(&figures.iter().map(of).collect::<Vec<_>>());
        Spend { usd: usd(|f| f.0), usd_recorded: usd(|f| f.1), unpriced: figures.iter().map(|f| f.3).sum(), unpriced_tokens: figures.iter().fold(0, |n, f| n.saturating_add(f.4)) }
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

/// The usage of an agent's transcript and compaction calls, or nothing when the transcript cannot be opened. Keeps the agent's record file and resume point under `usage/<session>/`; the caller holds the agent's lock.
/// At a `stop` the open requests are recorded too.
pub(crate) fn agent_usage(agent: &Agent, stop: bool, pick: Pick) -> Option<Usage> {
    let mut usage = scan_agent(agent, stop, pick, endpoint().as_deref())?;
    usage.skipped.extend(agent.prices.problems.iter().map(|p| format!("price_file: {p}")));
    Some(usage)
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

/// What the requests of one model add up to.
#[derive(Default)]
pub(crate) struct ModelTotals {
    pub(crate) requests: i64,
    pub(crate) input: i128,
    /// the output tokens charged, not the recorded count: for each request the larger of that count and the estimate from its content
    pub(crate) output: i128,
    pub(crate) cache_read: i128,
    /// with the cache writes of unsaid duration
    pub(crate) cache_write_5m: i128,
    pub(crate) cache_write_1h: i128,
    /// as the hook charges it; nothing when a request has no known price
    pub(crate) usd: Option<f64>,
}

/// A whole transcript, by model name as the transcript writes it (empty when it writes none).
pub(crate) struct Totals {
    pub(crate) models: BTreeMap<Text, ModelTotals>,
    /// requests without a known price
    pub(crate) unpriced: i64,
}

/// The totals of a transcript (without compaction calls), read whole with the reader and the price of `agent_usage`; no resume point.
pub(crate) fn transcript_usage(transcript: &str, prices: &Prices) -> io::Result<Totals> {
    std::fs::File::open(transcript)?;
    let requests = requests(transcript, endpoint().as_deref()).ok_or_else(|| io::Error::other("cannot be read"))?;
    let mut totals = Totals { models: BTreeMap::new(), unpriced: 0 };
    let mut costs: BTreeMap<Text, Vec<f64>> = BTreeMap::new();
    for (_, r) in &requests {
        let (cost, _, live, unpriced, _) = figures_of(r, prices);
        let name = r.model.clone().unwrap_or_default();
        costs.entry(name.clone()).or_default().extend((unpriced == 0).then_some(cost));
        let m = totals.models.entry(name).or_default();
        m.requests += live;
        m.input += r.inp;
        m.output += charged_output(r);
        m.cache_read += r.cr;
        m.cache_write_5m += cache_write_5m(r);
        m.cache_write_1h += r.cw1;
        totals.unpriced += unpriced;
    }
    for (name, m) in &mut totals.models {
        // fewer costs than requests: one of them has none
        let known = costs.get(name).filter(|c| c.len() as i64 >= m.requests);
        m.usd = known.map(|c| sum(c).f());
    }
    totals.models.retain(|_, m| m.requests > 0); // Claude Code's own `<synthetic>` records hold nothing
    Ok(totals)
}

/// `agent_usage` with the endpoint given. `endpoint` is noted on the requests this call reads first.
/// A file of the agent that is not a regular file (a symlink, a FIFO) is refused: the transcript is read whole and nothing is written.
fn scan_agent(agent: &Agent, stop: bool, pick: Pick, endpoint: Option<&str>) -> Option<Usage> {
    let path = agent.transcript;
    let Some((main, session)) = agent.main.and_then(|m| Some((m, Path::new(m).file_stem()?.to_string_lossy()))) else {
        return scan(path, pick, endpoint, &[], agent.prices);
    };
    let session = session.as_ref();
    let log = PathBuf::from(main.strip_suffix(".jsonl").unwrap_or(main)).join("subagents").join("model-calls").join("calls.jsonl.record");
    let files = Files::new(agent.harness, session, agent.id);
    if !(plain_file(&files.records) && plain_file(&files.resume) && plain_file(&files.rows)) {
        let mut calls = Calls::default();
        read_calls(&log, agent.id, &mut calls, endpoint);
        return scan(path, pick, endpoint, &calls.done, agent.prices);
    }
    // the record file says whose transcript this is from the agent's first call on, before the transcript may exist
    let mut reclen = std::fs::metadata(&files.records).map(|m| m.len()).ok();
    if reclen.is_none() && records::create(&files, agent, session).is_ok() {
        reclen = std::fs::metadata(&files.records).map(|m| m.len()).ok();
    }
    if std::fs::metadata(path).is_err() {
        return None; // the records stand
    }
    // a record file of another length than the resume point left was written since (a crash between the two): read from the start and merge
    let mut prev = load_resume(&files).filter(|p| Some(p.reclen) == reclen);
    let mut calls = prev.as_mut().map(|p| std::mem::take(&mut p.calls)).unwrap_or_default();
    let prev_off = prev.as_ref().map(|p| (p.off, calls.off));
    let skipped = read_calls(&log, agent.id, &mut calls, endpoint);
    let (mut usage, mut resume) = scan_resume(path, prev, pick, endpoint, &calls.done, agent.prices)?;
    usage.skipped.extend(skipped.iter().cloned());
    resume.skipped.extend(skipped);
    resume.calls = calls;
    // records first: the resume point moves only past what they hold
    if let Ok(wrote) = records::write(&files, agent, session, &mut resume, stop) {
        if wrote || resume.fresh || prev_off != Some((resume.off, resume.calls.off)) {
            let _ = save_resume(&files, &mut resume);
        }
    }
    Some(usage)
}
