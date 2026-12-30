//! What a transcript cost: the requests it holds, priced as the hook charges them.
//!
//! Nothing here knows of budgets, ledgers or hand-backs. `agent_usage` reads only what an agent's transcript gained since the last call, `context_size` the main thread's tail.

mod price;
mod resume;
mod transcript;

use crate::hook::Num;
use crate::text::Text;
use resume::{load_resume, plain_file, save_resume, scan_path};
use std::collections::BTreeSet;
use std::path::Path;
use transcript::{scan, scan_resume};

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
pub(crate) fn agent_usage(dir: &Path, agent: &str, transcript: &str, pick: Pick) -> Option<Usage> {
    scan_agent(dir, agent, transcript, SCAN_MIN, pick)
}

/// `agent_usage` that keeps a resume point from `min` bytes on.
/// A resume file that is not a regular file (a symlink, a FIFO) is refused: the transcript is read whole and nothing is written.
fn scan_agent(dir: &Path, aid: &str, path: &str, min: u64, pick: Pick) -> Option<Usage> {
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
    let (usage, resume) = scan_resume(path, prev, pick)?;
    if resume.fresh || prev_off != Some(resume.off) {
        let _ = save_resume(dir, aid, &resume);
    }
    Some(usage)
}
