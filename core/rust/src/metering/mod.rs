//! What a transcript cost: the requests it holds, priced as the hook charges them.
//!
//! Nothing here knows of budgets, ledgers or hand-backs. `agent_usage` reads only what an agent's transcript gained since the last call, `context_size` the main thread's tail.

mod price;
mod resume;
mod transcript;

use crate::hook::{sum, Num};
use crate::text::Text;
use price::{cache_write_5m, figures_of};
use resume::{load_resume, plain_file, save_resume, scan_path};
use std::collections::{BTreeMap, BTreeSet};
use std::io;
use std::path::Path;
use transcript::{charged_output, requests, scan, scan_resume};

pub(crate) use transcript::context_size;

/// Says of a coordinator message's text what the caller keeps of it, if anything, and whether it holds a value the caller cannot read.
pub(crate) type Pick = fn(&[u32]) -> (Option<Text>, bool);

/// The kinds of value a transcript held that could not be read: `line`, `tokens`, `content`, `model`, `request_id`, `time`, `raise`.
pub(crate) type Skipped = BTreeSet<String>;

/// A coordinator message the caller picked.
#[derive(Clone)]
pub(crate) struct Picked {
    /// what the pick kept of the message
    pub(crate) text: Text,
    pub(crate) ts: Option<f64>,
    /// the requests read before it
    n: usize,
    /// USD of those requests
    pub(crate) usd_before: Num,
}

/// What a transcript says so far.
pub(crate) struct Usage {
    /// the first user message
    pub(crate) brief: Text,
    pub(crate) usd: Num,
    /// with the output tokens as the transcript records them
    pub(crate) usd_recorded: Num,
    pub(crate) requests: i64,
    /// requests of a model without a price
    pub(crate) unpriced: i64,
    pub(crate) picked: Vec<Picked>,
    pub(crate) skipped: Skipped,
}

/// A transcript under 64 KiB is read whole, and no resume point is kept for it: the read costs less than the file.
const SCAN_MIN: u64 = 1 << 16;

/// The usage of an agent's transcript, or nothing when it cannot be opened. `dir` is the store's harness folder, where the resume point is kept; the caller holds the agent's lock.
/// `endpoint` is noted on the requests this call reads first.
pub(crate) fn agent_usage(dir: &Path, agent: &str, transcript: &str, pick: Pick, endpoint: Option<&str>) -> Option<Usage> {
    scan_agent(dir, agent, transcript, SCAN_MIN, pick, endpoint)
}

/// The host name of the model endpoint this environment sends requests to; nothing when it cannot be told (another cloud provider, or a base URL without a plain host name).
/// Nothing else of the URL is kept: no path, no user part, no key.
pub(crate) fn endpoint() -> Option<String> {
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
    let rest = url.split_once("://").map_or(url, |(_, rest)| rest);
    let (authority, path) = rest.split_at(rest.find(['/', '?', '#']).unwrap_or(rest.len()));
    if path.contains('@') {
        return None; // a `/` inside a password: what stands before it is not the host
    }
    let authority = authority.rsplit_once('@').map_or(authority, |(_, host)| host);
    let (host, port, v6) = match authority.strip_prefix('[').and_then(|a| a.split_once(']')) {
        Some((host, port)) => (host, port.strip_prefix(':').unwrap_or(port), true),
        None => authority.split_once(':').map_or((authority, "", false), |(host, port)| (host, port, false)),
    };
    let plain = |c: char| c.is_ascii_alphanumeric() || matches!(c, '.' | '-' | '_') || (v6 && c == ':');
    (!host.is_empty() && host.chars().all(plain) && port.chars().all(|c| c.is_ascii_digit())).then(|| host.to_ascii_lowercase())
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
    /// as the hook charges it
    pub(crate) usd: f64,
}

/// A whole transcript, by model name as the transcript writes it (empty when it writes none).
pub(crate) struct Totals {
    pub(crate) models: BTreeMap<Text, ModelTotals>,
    /// requests of a model without a price, charged at a fallback price
    pub(crate) unpriced: i64,
}

/// The totals of a transcript, read whole with the reader and the price of `agent_usage`; no resume point.
pub(crate) fn transcript_usage(transcript: &str) -> io::Result<Totals> {
    std::fs::File::open(transcript)?;
    let requests = requests(transcript).ok_or_else(|| io::Error::other("cannot be read"))?;
    let mut totals = Totals { models: BTreeMap::new(), unpriced: 0 };
    let mut costs: BTreeMap<Text, Vec<f64>> = BTreeMap::new();
    for (_, r) in &requests {
        let (cost, _, live, unpriced) = figures_of(r);
        let name = r.model.clone().unwrap_or_default();
        costs.entry(name.clone()).or_default().push(cost);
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
        m.usd = costs.get(name).map_or(0.0, |c| sum(c).f());
    }
    totals.models.retain(|_, m| m.requests > 0 || m.usd > 0.0); // Claude Code's own `<synthetic>` records hold nothing
    Ok(totals)
}

/// `agent_usage` that keeps a resume point from `min` bytes on.
/// A resume file that is not a regular file (a symlink, a FIFO) is refused: the transcript is read whole and nothing is written.
fn scan_agent(dir: &Path, aid: &str, path: &str, min: u64, pick: Pick, endpoint: Option<&str>) -> Option<Usage> {
    let Ok(meta) = std::fs::metadata(path) else {
        return None;
    };
    if !(plain_file(&scan_path(dir, aid, "json")) && plain_file(&scan_path(dir, aid, "bin"))) {
        return scan(path, pick);
    }
    let prev = load_resume(dir, aid);
    if prev.is_none() && meta.len() < min {
        return scan(path, pick);
    }
    let prev_off = prev.as_ref().map(|p| p.off);
    let (usage, resume) = scan_resume(path, prev, pick, endpoint)?;
    if resume.fresh || prev_off != Some(resume.off) {
        let _ = save_resume(dir, aid, &resume);
    }
    Some(usage)
}
