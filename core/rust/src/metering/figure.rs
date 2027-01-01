//! A session's figure: Claude Code's final record where it stands for the session, else the live count of its requests, by the table of release C's design (R03 section 8).

use super::price::PUBLIC;
use super::records::noted_endpoints;
use super::resume::{Facts, Final};
use super::{Kept, Prices, Sum};
use crate::text::{self, Text};
use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;

/// What a session cost.
pub(crate) struct Figure {
    /// the tokens and requests are Claude Code's final record's, not the live count's (the requests are counted live either way)
    pub(crate) last_final: bool,
    pub(crate) tokens: Sum,
    /// the cache writes of `tokens` are known by duration; if not, only their sum is
    pub(crate) split: bool,
    /// the requests counted live, at the prices on this machine
    pub(crate) live: Sum,
    /// nothing when it is not wholly known
    pub(crate) usd: Option<f64>,
    /// the part of it that is
    pub(crate) usd_priced: f64,
    /// `usd` is Claude Code's own figure
    pub(crate) claude: bool,
    /// the one endpoint on record for the whole session
    pub(crate) endpoint: Option<String>,
    /// the time of its first request
    pub(crate) start: Option<f64>,
    /// the live count by thread (the index of `threads`) and model
    pub(crate) rows: Vec<(usize, Text, Sum)>,
}

/// The endpoint a request of the main thread's process at `at` was sent to, from the notes of the main thread: the final records at `ends` separate the runs of Claude Code, and a run keeps one endpoint.
/// A run without a note takes that of the run before.
fn noted_at(notes: &[(f64, Option<String>)], ends: &[f64], at: f64) -> Option<String> {
    let run = |t: f64| ends.iter().filter(|&&end| end < t).count();
    let here = || notes.iter().filter(|n| run(n.0) == run(at));
    let note = here().rfind(|n| n.0 <= at).or_else(|| here().next()).or_else(|| notes.iter().rfind(|n| n.0 < at));
    note.and_then(|n| n.1.clone())
}

/// The figure of `session` from its `threads` (the requests of the main thread and of each agent, each once), what the transcripts say of sessions (`facts`), and the endpoints noted in `harness`.
/// `whole` says that the threads hold every request of the session, `shared` that another session counts some that this one holds too.
///
/// A final record stands for the session only when it covers what is counted for it: no request of a transcript follows it, another session counts none of its requests, and it holds
/// at least their input, cache read and cache write tokens. Output is left out, as a transcript gives an estimate of it; so are compaction calls, which only the host's log holds.
pub(crate) fn figure(id: &str, mut threads: Vec<Vec<Kept>>, facts: &Facts, harness: Option<&Path>, prices: &Prices, whole: bool, shared: bool) -> Figure {
    let notes = harness.map(|h| noted_endpoints(h, id)).unwrap_or_default();
    let last: Option<&Final> = facts.finals.iter().find(|f| text::eq(&f.session, id));
    let ends = last.map_or(&[][..], |f| &f.ends);
    let mut endpoints: BTreeSet<Option<String>> = notes.iter().map(|n| n.1.clone()).collect();
    let (mut live, mut start, mut sent) = (Sum::default(), None::<f64>, Sum::default());
    let mut rows: BTreeMap<(usize, Text), Sum> = BTreeMap::new();
    let mut later = false;
    for (thread, requests) in threads.iter_mut().enumerate() {
        for kept in requests.iter_mut().filter(|k| k.counts()) {
            if kept.req.endpoint.is_none() {
                kept.req.endpoint = kept.req.ts.and_then(|t| noted_at(&notes, ends, t));
            }
            endpoints.insert(kept.req.endpoint.clone());
            start = [start, kept.ts()].into_iter().flatten().reduce(f64::min);
            if !kept.req.call {
                later |= matches!((ends.last(), kept.ts()), (Some(end), Some(t)) if t > *end);
                sent.add(kept, prices);
            }
            live.add(kept, prices);
            rows.entry((thread, kept.req.model.clone().unwrap_or_default())).or_default().add(kept, prices);
        }
    }
    let covers = |f: &&Final| {
        let [input, _, cache_read, cache_write_5m, cache_write_1h] = f.tokens;
        input >= sent.input && cache_read >= sent.cache_read && cache_write_5m + cache_write_1h >= sent.cache_write_5m + sent.cache_write_1h
    };
    let last = last.filter(|f| !later && !shared && covers(f));
    let public = endpoints.iter().flatten().all(|host| host == PUBLIC);
    let claude = last.filter(|f| public && !f.unknown);
    let tokens = last.map_or_else(|| live.clone(), |f| {
        let [input, output, cache_read, cache_write_5m, cache_write_1h] = f.tokens;
        Sum { requests: live.requests, input, output, cache_read, cache_write_5m, cache_write_1h, ..Sum::default() }
    });
    let usd = claude.map(|f| f.usd).or_else(|| live.usd().filter(|_| whole));
    Figure {
        last_final: last.is_some(),
        usd_priced: claude.map_or_else(|| live.usd_priced(), |f| f.usd),
        claude: claude.is_some(),
        usd,
        endpoint: (endpoints.len() == 1).then(|| endpoints.pop_first().flatten()).flatten(),
        start,
        rows: rows.into_iter().map(|((thread, model), sum)| (thread, model, sum)).collect(),
        tokens,
        split: last.is_none_or(|f| f.split),
        live,
    }
}

#[cfg(test)]
mod tests {
    use super::noted_at;

    /// The mistake this stands against: a request is priced at an endpoint its run of Claude Code did not use (a session resumed under another one).
    #[test]
    fn a_request_takes_the_endpoint_noted_in_its_run() {
        let note = |t: f64, e: &str| (t, Some(e.to_string()));
        // runs: up to 10, up to 20 (no note), after 20
        let (notes, ends) = ([note(2.0, "a"), note(25.0, "b")], [10.0, 20.0]);
        let at = |t: f64| noted_at(&notes, &ends, t);
        assert_eq!([1.0, 9.0, 15.0, 21.0, 30.0].map(at), ["a", "a", "a", "b", "b"].map(|e| Some(e.to_string())));
        assert_eq!(noted_at(&[], &ends, 5.0), None);
    }
}
