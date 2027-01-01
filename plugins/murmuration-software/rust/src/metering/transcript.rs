//! Reading a transcript: its records, the requests they stream, the coordinator's messages, the main thread's context size, and an agent's calls in the session's compaction log.

use super::resume::{crc32, identity, key_hash, Closed, Facts, Final, Resume, Saved, SCAN_KEEP, SCAN_WINDOW};
use super::{Pick, Picked, Skipped};
use crate::hook::{self, opt_text, path_text};
use crate::json::{self, Value};
use crate::text::{self, text, Text};
use std::collections::{HashMap, HashSet};
use std::fs::File;
use std::path::Path;

/// The output estimate of an unfinished reply: characters of content per token.
pub(super) const CHARS_PER_TOKEN: f64 = 1.3;

#[derive(Default)]
pub(super) struct Req {
    /// when its first record was written, in seconds since the epoch; a record without a time takes that of the timed line before it
    pub(super) ts: Option<f64>,
    /// the host name of the endpoint the hook saw when it first read the request
    pub(super) endpoint: Option<String>,
    pub(super) model: Option<Text>,
    pub(super) fast: bool,
    /// a hash of each content block: the text itself is not kept
    pub(super) blocks: HashSet<u64>,
    pub(super) inp: i128,
    pub(super) out: i128,
    pub(super) cr: i128,
    pub(super) cw: i128,
    pub(super) cw5: i128,
    pub(super) cw1: i128,
    /// characters of the content blocks
    pub(super) chars: usize,
    /// a record of it says why the reply stopped: its output count is the final one
    pub(super) finished: bool,
    /// crc32 of the record line written for it, once one is
    pub(super) written: Option<u32>,
    /// a compaction call, known from the log and not from the transcript
    pub(super) call: bool,
}

impl Req {
    /// Claude Code's own `<synthetic>` records without tokens are not requests.
    pub(super) fn counts(&self) -> bool {
        !self.model.as_ref().is_some_and(|m| text::eq(m, "<synthetic>")) || self.inp + self.out + self.cr + self.cw != 0
    }
}

/// The token counts and speed a `usage` object gives.
fn counts_of(usage: &Value, skipped: &mut Skipped) -> Req {
    let cc = match usage.get("cache_creation") {
        Some(c @ Value::Obj(_)) => Some(c),
        _ => None,
    };
    let mut count = |v: Option<&Value>, k: &str| int_of(v.and_then(|v| v.get(k)), skipped);
    let (inp, out, cr, cw) = (count(Some(usage), "input_tokens"), count(Some(usage), "output_tokens"), count(Some(usage), "cache_read_input_tokens"), count(Some(usage), "cache_creation_input_tokens"));
    let (cw5, cw1) = (count(cc, "ephemeral_5m_input_tokens"), count(cc, "ephemeral_1h_input_tokens"));
    Req { inp, out, cr, cw, cw5, cw1, fast: has_str(usage.get("speed"), "fast"), ..Req::default() }
}

/// The id under which a session's main thread is read: no agent's.
pub(crate) const MAIN_THREAD: &str = "main";

/// Where the read of the session's compaction log ended, and what it holds of this agent.
#[derive(Default)]
pub(super) struct Calls {
    pub(super) off: u64,
    /// the calls sent and not answered: the uuid of the last line of each, which the next one names as its parent, and the model
    pub(super) open: Vec<(Text, Text)>,
    /// the answered calls, by request id
    pub(super) done: Vec<(Option<Text>, Req)>,
}

/// Reads what the compaction log gained since `calls.off` and keeps the calls of `agent`. A `sent` line names the agent and model, and the `came` line that follows it
/// (by parent uuid, over the prompt's line) has the request id and usage. A call that names no agent is the main thread's ([`MAIN_THREAD`]), one that names several is the last one's.
/// A missing log leaves `calls` as they are, a shorter one is read from its start and the calls already kept stay. Returns the kinds of value that could not be read.
pub(super) fn read_calls(log: &Path, agent: &str, calls: &mut Calls, endpoint: Option<&str>) -> Skipped {
    use std::io::{Read, Seek, SeekFrom};
    let mut skipped = Skipped::new();
    let Ok(meta) = std::fs::metadata(log) else {
        return skipped;
    };
    if !meta.is_file() || meta.len() == calls.off {
        return skipped;
    }
    if meta.len() < calls.off {
        calls.off = 0;
        calls.open.clear();
    }
    let mut data = Vec::new();
    let read = File::open(log).and_then(|mut f| f.seek(SeekFrom::Start(calls.off)).and_then(|_| f.read_to_end(&mut data)));
    if read.is_err() {
        return skipped;
    }
    // the main thread's calls name no agent: every `sent` line is a candidate
    let main = agent == MAIN_THREAD;
    let named = if main { "\"sent\"".to_string() } else { format!("\"{agent}\"") };
    for chunk in data.split_inclusive(|&b| b == b'\n').take_while(|c| c.ends_with(b"\n")) {
        calls.off += chunk.len() as u64;
        let line = String::from_utf8_lossy(chunk);
        // only a line that can be a call of this thread, or follows an open one, is parsed
        if !(line.contains(&named) || calls.open.iter().any(|(link, _)| line.contains(&text::string(link)))) {
            continue;
        }
        let Some(rec) = parse(&line, &mut skipped) else { continue };
        let call = rec.get("attachment").filter(|a| has_str(a.get("type"), "model_call") && has_str(a.get("source"), "compact"));
        if let Some(sent) = call.and_then(|c| c.get("sent")) {
            let runs = match sent.get("from").and_then(|f| f.get("runs")) {
                Some(Value::Arr(runs)) => runs.as_slice(),
                _ => &[],
            };
            // `model-calls` is the log itself, no agent
            let by = runs.iter().filter_map(|r| r.get("agentId")).rfind(|&id| !has_str(Some(id), "model-calls"));
            let ours = by.map_or(main, |id| !main && has_str(Some(id), agent));
            if let (true, Some(Value::Str(uuid)), Some(Value::Str(model))) = (ours, rec.get("uuid"), sent.get("model")) {
                calls.open.push((uuid.clone(), model.clone()));
            }
            continue;
        }
        let Some(Value::Str(parent)) = rec.get("parentUuid") else { continue };
        let Some(i) = calls.open.iter().position(|(link, _)| link == parent) else { continue };
        let Some(came) = call.and_then(|c| c.get("came")) else {
            if let Some(Value::Str(uuid)) = rec.get("uuid") {
                calls.open[i].0.clone_from(uuid); // INDEX: `i` is a position in `open`
            }
            continue;
        };
        let (_, model) = calls.open.remove(i);
        let Some(usage @ Value::Obj(_)) = came.get("usage") else { continue }; // aborted: nothing was counted
        let key = opt_text(came.get("requestId")).ok().flatten().or_else(|| opt_text(rec.get("uuid")).ok().flatten()).cloned();
        let ts = time_of(&rec).unwrap_or_else(|()| {
            skip(&mut skipped, "time");
            None
        });
        let req = Req { ts, endpoint: endpoint.map(str::to_string), model: Some(model), call: true, ..counts_of(usage, &mut skipped) }; // BORROW: the request owns its host name
        match calls.done.iter_mut().find(|(k, _)| *k == key) {
            Some((_, done)) => *done = Req { endpoint: done.endpoint.take(), ..req },
            None => calls.done.push((key, req)),
        }
    }
    skipped
}

/// The output tokens the content of an unfinished reply amounts to; nothing for a finished one.
pub(super) fn estimate(r: &Req) -> Option<i128> {
    (!r.finished).then(|| (r.chars as f64 / CHARS_PER_TOKEN) as i128)
}

/// The output tokens charged: the recorded count, or, for an unfinished reply, the estimate when that is larger (a transcript can record a stream's first count only).
pub(super) fn charged_output(r: &Req) -> i128 {
    estimate(r).map_or(r.out, |n| r.out.max(n))
}

/// A record's time in seconds since the epoch: `Ok(None)` when it has none, `Err` when it cannot be read.
fn time_of(rec: &Value) -> Result<Option<f64>, ()> {
    match rec.get("timestamp") {
        None | Some(Value::Null) => Ok(None),
        Some(Value::Str(t)) => path_text(t).and_then(|s| hook::parse_iso(&s)).ok().flatten().map(|us| Some(us as f64 / 1e6)).ok_or(()),
        Some(_) => Err(()),
    }
}

/// The time of the last timed line before a place in the bytes read, looked for only when asked.
struct Clock {
    /// the bytes already looked through
    at: usize,
    time: Option<f64>,
}

impl Clock {
    fn before(&mut self, data: &[u8], end: usize) -> Option<f64> {
        for line in data[self.at..end].rsplit(|&b| b == b'\n' || b == b'\r') {
            let line = String::from_utf8_lossy(line);
            if !line.contains("\"timestamp\"") {
                continue;
            }
            if let Some(t) = json::loads(&line).ok().and_then(|rec| time_of(&rec).ok().flatten()) {
                self.time = Some(t);
                break;
            }
        }
        self.at = end;
        self.time
    }
}

/// `handback.dumps(v, sort_keys=True)`.
fn dump_sorted(v: &Value, out: &mut String) {
    match v {
        Value::Arr(a) => {
            out.push('[');
            for (i, x) in a.iter().enumerate() {
                if i > 0 {
                    out.push_str(", ");
                }
                dump_sorted(x, out);
            }
            out.push(']');
        }
        Value::Obj(o) => {
            let mut items: Vec<&(Text, Value)> = o.iter().collect();
            items.sort_by(|a, b| a.0.cmp(&b.0));
            out.push('{');
            for (i, (k, x)) in items.into_iter().enumerate() {
                if i > 0 {
                    out.push_str(", ");
                }
                json::dump_str(k, out);
                out.push_str(": ");
                dump_sorted(x, out);
            }
            out.push('}');
        }
        other => json::dump(other, out),
    }
}

/// The text of a content block as it is counted for the output estimate.
fn block_text(b: &Value, skipped: &mut Skipped) -> Text {
    if let Some(input) = b.get("input") {
        let mut s = String::new();
        dump_sorted(input, &mut s);
        return text(&s);
    }
    for key in ["text", "thinking"] {
        match b.get(key) {
            Some(Value::Str(t)) if !t.is_empty() => return t.clone(),
            Some(x) if x.truthy() => {
                skip(skipped, "content");
                break;
            }
            _ => {}
        }
    }
    Vec::new()
}

/// The text of a user message; `None` for a tool result.
fn plain_text(content: Option<&Value>, skipped: &mut Skipped) -> Option<Text> {
    match content {
        Some(Value::Str(t)) => Some(t.clone()),
        Some(Value::Arr(items)) => {
            let blocks: Vec<&Value> = items.iter().filter(|b| matches!(b, Value::Obj(_))).collect();
            if blocks.iter().any(|b| has_str(b.get("type"), "tool_result")) {
                return None;
            }
            let mut parts: Vec<Text> = Vec::new();
            for b in blocks.iter().filter(|b| has_str(b.get("type"), "text")) {
                match b.get("text") {
                    None => parts.push(Vec::new()),
                    Some(Value::Str(t)) => parts.push(t.clone()),
                    Some(_) => skip(skipped, "content"),
                }
            }
            Some(text::join_with(&parts, '\n'))
        }
        other => {
            if other.is_some_and(Value::truthy) {
                skip(skipped, "content");
            }
            Some(Vec::new())
        }
    }
}

fn skip(skipped: &mut Skipped, kind: &str) {
    skipped.insert(kind.to_string());
}

/// A token count: 0 when absent, and when it is not a whole number (noted).
fn int_of(v: Option<&Value>, skipped: &mut Skipped) -> i128 {
    let n = match v {
        None | Some(Value::Null) => Some(0),
        Some(Value::Bool(b)) => Some(i64::from(*b)),
        Some(Value::Int(s)) => s.parse::<i64>().ok(),
        Some(_) => None,
    };
    if n.is_none() {
        skip(skipped, "tokens");
    }
    i128::from(n.unwrap_or(0))
}

fn has_str(v: Option<&Value>, s: &str) -> bool {
    matches!(v, Some(Value::Str(t)) if text::eq(t, s))
}

/// What a final record says; nothing when it names no session or gives no total. Its time is not in it.
fn final_of(rec: &Value, skipped: &mut Skipped) -> Option<Final> {
    let Some(Value::Str(session)) = rec.get("sessionId") else { return None };
    let usd = match rec.get("totalCostUSD") {
        Some(Value::Float(f)) => *f,
        Some(Value::Int(s)) => s.parse().ok()?,
        _ => return None,
    };
    let (mut tokens, mut split) = ([0; 5], true);
    if let Some(Value::Obj(models)) = rec.get("modelUsage") {
        for (_, model) in models {
            let mut n = |key: &str| int_of(model.get(key), skipped);
            let (writes, long) = (n("cacheCreationInputTokens"), n("cacheCreationEphemeral1hInputTokens"));
            split &= writes == 0 || matches!(model.get("cacheCreationEphemeral1hInputTokens"), Some(Value::Int(_)));
            let counts = [n("inputTokens"), n("outputTokens"), n("cacheReadInputTokens"), (writes - long).max(0), long];
            tokens.iter_mut().zip(counts).for_each(|(sum, c)| *sum += c);
        }
    }
    Some(Final { session: session.clone(), ends: Vec::new(), usd, unknown: rec.get("hasUnknownModelCost").is_some_and(Value::truthy), tokens, split })
}

/// A line's record, or nothing when it is not JSON or is nested too deeply (noted).
fn parse(line: &str, skipped: &mut Skipped) -> Option<Value> {
    let rec = json::loads(line).ok();
    if rec.is_none() {
        skip(skipped, "line");
    }
    rec
}

enum Outcome {
    /// the file cannot be read
    Unreadable,
    /// the resume point does not fit the file
    Cold,
    Done(Resume),
}

/// Reads a subagent transcript from the resume point `prev`, or from its start. A last line without a newline is still being written and is left for the next read.
#[allow(clippy::too_many_lines)]
fn scan_from(path: &str, prev: Option<Saved>, pick: Pick, keep: usize, endpoint: Option<&str>) -> Outcome {
    use std::io::{Read, Seek, SeekFrom};
    let Ok(mut fh) = File::open(path) else {
        return Outcome::Unreadable;
    };
    let Ok(meta) = fh.metadata() else {
        return Outcome::Unreadable;
    };
    let (dev, ino) = identity(&meta);
    let fresh = prev.is_none();
    let mut off: u64 = 0;
    let mut data: Vec<u8> = Vec::new();
    let mut prefix: Vec<u8> = Vec::new();
    let (mut tail, mut brief, mut picked, mut closed) = (Vec::new(), None, Vec::new(), Closed::default());
    let mut skipped = Skipped::new();
    let mut facts = Facts::default();
    // a session's transcript is named after it; an agent's after the agent, and what it copies is not counted here
    let own = Path::new(path).file_stem().and_then(|s| s.to_str()).filter(|s| !s.starts_with("agent-"));
    let mut clock = Clock { at: 0, time: None };
    let mut reclen = 0;
    if let Some(p) = prev {
        off = p.off;
        if meta.len() < off || (dev, ino) != (p.dev, p.ino) {
            return Outcome::Cold;
        }
        if off > 0 {
            // CAST: the window is at most SCAN_WINDOW, and off > 0
            let win = off.min(SCAN_WINDOW as u64) as usize;
            prefix.resize(win, 0);
            if fh.seek(SeekFrom::Start(off - win as u64)).is_err() || fh.read_exact(&mut prefix).is_err() || prefix.last() != Some(&b'\n') || crc32(&prefix) != p.tailcrc {
                return Outcome::Cold;
            }
        }
        (tail, brief, picked, closed, skipped, clock.time, reclen) = (p.tail, p.brief, p.picked, p.closed, p.skipped, p.ts, p.reclen);
        facts = p.facts;
    }
    if fh.read_to_end(&mut data).is_err() {
        return Outcome::Unreadable;
    }
    let read = data.len() as u64;
    let shut: HashSet<u64> = closed.rows.iter().map(|(hash, _)| *hash).collect();
    let mut index: HashMap<Option<Text>, usize> = HashMap::new();
    for (i, (k, _)) in tail.iter().enumerate() {
        index.insert(k.clone(), i);
    }
    let mut used = 0usize;
    for chunk in data.split_inclusive(|&b| b == b'\n') {
        if chunk.last() != Some(&b'\n') {
            break;
        }
        off += chunk.len() as u64;
        used += chunk.len();
        let text = String::from_utf8_lossy(chunk);
        let normalized;
        let parts: Vec<&str> = if text.contains('\r') {
            normalized = text.replace("\r\n", "\n").replace('\r', "\n"); // a lone CR ends a line too
            normalized.split_inclusive('\n').collect()
        } else {
            vec![&text]
        };
        for line in parts {
            if brief.is_none() && line.contains("\"user\"") {
                let Some(rec) = parse(line, &mut skipped) else { continue };
                if has_str(rec.get("type"), "user") {
                    let msg = rec.get("message");
                    brief = Some(plain_text(msg.and_then(|m| m.get("content")), &mut skipped).unwrap_or_default());
                }
            } else if line.contains("\"origin\"") {
                let Some(rec) = parse(line, &mut skipped) else { continue };
                let att = rec.get("attachment");
                let (txt, origin): (Option<Text>, Option<&Value>) = if has_str(rec.get("type"), "user") {
                    let msg = rec.get("message");
                    (plain_text(msg.and_then(|m| m.get("content")), &mut skipped), rec.get("origin"))
                } else if has_str(att.and_then(|a| a.get("type")), "queued_command") {
                    let a = att.unwrap_or(&Value::Null);
                    (if let Some(Value::Str(t)) = a.get("prompt") { Some(t.clone()) } else { None }, a.get("origin"))
                } else {
                    (None, None)
                };
                if let Some(txt) = txt.filter(|t| !t.is_empty()) {
                    if has_str(origin.and_then(|o| o.get("kind")), "coordinator") {
                        let (kept, unreadable) = pick(&txt);
                        if unreadable {
                            skip(&mut skipped, "raise");
                        }
                        if let Some(text) = kept {
                            let ts = time_of(&rec).unwrap_or_else(|()| {
                                skip(&mut skipped, "time");
                                None
                            });
                            picked.push(Picked { text, ts, n: closed.rows.len() + tail.len() });
                        }
                    }
                }
            }
            if line.contains("\"cost-state\"") {
                let Some(rec) = parse(line, &mut skipped) else { continue };
                if has_str(rec.get("type"), "cost-state") {
                    if let Some(mut last) = final_of(&rec, &mut skipped) {
                        last.ends.extend(clock.before(&data, used - chunk.len()));
                        facts.record(last);
                        continue;
                    }
                }
            }
            if !line.contains("\"usage\"") {
                continue;
            }
            let Some(rec) = parse(line, &mut skipped) else { continue };
            let msg = rec.get("message");
            let usev = msg.and_then(|m| m.get("usage"));
            if !has_str(rec.get("type"), "assistant") {
                continue;
            }
            let Some(Value::Obj(_)) = usev else { continue };
            if own.is_some_and(|own| matches!(rec.get("sessionId"), Some(Value::Str(s)) if !text::eq(s, own))) {
                facts.copied += 1;
            }
            let usev = usev.unwrap_or(&Value::Null);
            let now = counts_of(usev, &mut skipped);
            let mut key: Option<Text> = None;
            for cand in [rec.get("requestId"), msg.and_then(|m| m.get("id")), rec.get("uuid")] {
                match cand {
                    None | Some(Value::Null) => key = None,
                    Some(Value::Str(t)) => {
                        key = Some(t.clone());
                        if !t.is_empty() {
                            break;
                        }
                    }
                    Some(_) => {
                        key = None;
                        skip(&mut skipped, "request_id");
                    }
                }
            }
            let model = opt_text(msg.and_then(|m| m.get("model"))).unwrap_or_else(|_| {
                skip(&mut skipped, "model");
                None
            });
            let model = model.cloned();
            let idx = match index.get(&key) {
                Some(&i) => i,
                None => {
                    if !shut.is_empty() && shut.contains(&key_hash(&key)) {
                        return Outcome::Cold; // a record of a request closed in the saved point: its content is gone
                    }
                    let ts = time_of(&rec).unwrap_or_else(|()| {
                        skip(&mut skipped, "time");
                        None
                    });
                    let ts = ts.or_else(|| clock.before(&data, used - chunk.len()));
                    tail.push((key.clone(), Req { ts, endpoint: endpoint.map(str::to_string), model: model.clone(), ..Req::default() })); // BORROW: the request owns its host name
                    index.insert(key, tail.len() - 1);
                    tail.len() - 1
                }
            };
            let old = &mut tail[idx].1;
            old.inp = old.inp.max(now.inp);
            old.out = old.out.max(now.out);
            old.cr = old.cr.max(now.cr);
            old.cw = old.cw.max(now.cw);
            old.cw5 = old.cw5.max(now.cw5);
            old.cw1 = old.cw1.max(now.cw1);
            match msg.and_then(|m| m.get("content")) {
                Some(Value::Arr(items)) => {
                    for b in items.iter().filter(|b| matches!(b, Value::Obj(_))) {
                        let t = block_text(b, &mut skipped);
                        let n = t.len();
                        if old.blocks.insert(key_hash(&Some(t))) {
                            old.chars += n;
                        }
                    }
                }
                Some(x) if x.truthy() && !matches!(x, Value::Str(_)) => skip(&mut skipped, "content"),
                _ => {}
            }
            old.fast = old.fast || now.fast;
            old.finished |= matches!(msg.and_then(|m| m.get("stop_reason")), Some(Value::Str(_)));
            let keep = old.model.as_ref().is_some_and(|m| !m.is_empty() && !text::eq(m, "<synthetic>"));
            if !keep {
                old.model = model;
            }
        }
    }
    // the oldest leave the open requests
    let leave = tail.len().saturating_sub(keep);
    let mut window = prefix;
    window.extend_from_slice(&data[..used]);
    let tailcrc = crc32(&window[window.len().saturating_sub(SCAN_WINDOW)..]);
    let ts = clock.before(&data, used);
    let resume = Resume { off, dev, ino, tailcrc, fresh, ts, brief, closed, tail, leave, picked, skipped, calls: Calls::default(), facts, reclen, read };
    Outcome::Done(resume)
}

/// `scan` from `prev` when the file still fits it, else from the start; the resume point it ends at (without the compaction log's part, which the caller keeps).
pub(super) fn scan_resume(path: &str, prev: Option<Saved>, pick: Pick, endpoint: Option<&str>) -> Option<Resume> {
    let outcome = if prev.is_some() {
        match scan_from(path, prev, pick, SCAN_KEEP, endpoint) {
            Outcome::Cold | Outcome::Unreadable => scan_from(path, None, pick, SCAN_KEEP, endpoint),
            o => o,
        }
    } else {
        scan_from(path, None, pick, SCAN_KEEP, endpoint)
    };
    match outcome {
        Outcome::Done(r) => Some(r),
        _ => None,
    }
}

/// Every request of a transcript, in the order they appear; nothing when it cannot be read.
pub(super) fn requests(path: &str, endpoint: Option<&str>) -> Option<Vec<(Option<Text>, Req)>> {
    match scan_from(path, None, |_| (None, false), usize::MAX, endpoint) {
        Outcome::Done(r) => Some(r.tail),
        _ => None,
    }
}

/// Reads a subagent transcript once; nothing when it cannot be read.
pub(super) fn scan(path: &str, pick: Pick, endpoint: Option<&str>) -> Option<Resume> {
    scan_resume(path, None, pick, endpoint)
}

// ---- the main thread's context ----

const HANDOFF_TAIL: u64 = 1 << 20;

/// The tokens in the main thread's latest context, read from the transcript's tail.
pub(crate) fn context_size(path: &str) -> Option<i128> {
    use std::io::{Read, Seek, SeekFrom};
    let Ok(mut f) = File::open(path) else {
        return None;
    };
    let Ok(size) = f.metadata().map(|m| m.len()) else {
        return None;
    };
    let start = size.saturating_sub(HANDOFF_TAIL);
    let mut data = Vec::new();
    if f.seek(SeekFrom::Start(start)).is_err() || f.read_to_end(&mut data).is_err() {
        return None;
    }
    if start > 0 {
        data = data.iter().position(|b| *b == b'\n').map_or_else(Vec::new, |i| data[i + 1..].to_vec());
    }
    for line in data.split(|b| *b == b'\n').rev() {
        if !line.windows(7).any(|w| w == b"\"usage\"") {
            continue;
        }
        let Ok(rec) = json::loads(&String::from_utf8_lossy(line)) else { continue };
        let msg = rec.get("message");
        let use_ = msg.and_then(|m| m.get("usage"));
        if !matches!(rec, Value::Obj(_)) || !has_str(rec.get("type"), "assistant") || rec.get("isSidechain").is_some_and(Value::truthy) || !matches!(use_, Some(Value::Obj(_)))
            || has_str(msg.and_then(|m| m.get("model")), "<synthetic>")
        {
            continue;
        }
        let total: i128 = ["input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"]
            .iter()
            .map(|k| match use_.and_then(|u| u.get(k)) {
                Some(Value::Int(s)) => s.parse::<i128>().unwrap_or(0),
                _ => 0,
            })
            .sum();
        if total > 0 {
            return Some(total);
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::super::resume::{load_resume, Files};
    use super::super::{kept_requests, scan_agent, Agent, Prices, Spend, Start, Usage, Whole};
    use super::*;

    #[test]
    fn context_size_is_the_last_lead_record_within_the_tail() {
        let rec = |cr: i64, extra: &str| format!("{{{extra}\"type\": \"assistant\", \"message\": {{\"model\": \"m\", \"usage\": {{\"input_tokens\": 2, \"cache_read_input_tokens\": {cr}}}}}}}\n");
        let filler = format!("{{\"type\": \"user\", \"message\": \"{}\"}}\n", "x".repeat(1000));
        let path = std::env::temp_dir().join(format!("mf-ctx-{}.jsonl", std::process::id()));
        let tokens = |body: String| {
            std::fs::write(&path, body).unwrap();
            context_size(path.to_str().unwrap())
        };
        assert_eq!(tokens(rec(10, "") + &rec(99, "\"isSidechain\": true, ")), Some(12));
        assert_eq!(tokens(rec(10, "") + &filler.repeat(1200)), None, "a record beyond the tail is not read");
        assert_eq!(tokens(rec(10, "") + &filler.repeat(10) + &rec(20, "")), Some(22));
        std::fs::remove_file(&path).unwrap();
    }

    fn asst(rid: &str, out: i64, chars: usize) -> String {
        format!("{{\"type\": \"assistant\", \"requestId\": \"{rid}\", \"message\": {{\"id\": \"m{rid}\", \"model\": \"claude-sonnet-5-5\", \"content\": [{{\"type\": \"text\", \"text\": \"{}\"}}], \"usage\": {{\"input_tokens\": 2, \"output_tokens\": {out}, \"cache_read_input_tokens\": 0, \"cache_creation_input_tokens\": 0}}}}}}\n", "x".repeat(chars))
    }

    fn coord(text: &str) -> String {
        format!("{{\"type\": \"user\", \"origin\": {{\"kind\": \"coordinator\"}}, \"timestamp\": \"2026-10-19T09:33:45.583Z\", \"message\": {{\"role\": \"user\", \"content\": \"{text}\"}}}}\n")
    }

    /// `text` with the number after the first `key` replaced by `with`.
    fn edit(text: &str, key: &str, with: &str) -> String {
        let at = text.find(key).unwrap() + key.len();
        let end = at + text[at..].find([',', '}', ']']).unwrap();
        format!("{}{with}{}", &text[..at], &text[end..])
    }

    fn shown(v: Option<&Value>) -> String {
        let mut s = String::new();
        v.into_iter().for_each(|v| json::dump(v, &mut s));
        s
    }

    /// Keeps any message that has a budget line, whole.
    fn pick(t: &[u32]) -> (Option<Text>, bool) {
        (crate::text::string(t).contains("Budget: USD ").then(|| t.to_vec()), false)
    }

    fn same(a: &Usage, b: &Usage, label: &str) {
        let bits = |u: &Usage, s: Spend| (s.usd.f().to_bits(), s.unpriced, u.requests);
        assert_eq!((bits(a, a.since(Start::default())), &a.brief), (bits(b, b.since(Start::default())), &b.brief), "{label}");
        assert_eq!(a.picked.len(), b.picked.len(), "{label}");
        for (x, y) in a.picked.iter().zip(&b.picked) {
            assert_eq!((&x.text, x.ts, x.n, bits(a, a.before(Start::default(), x))), (&y.text, y.ts, y.n, bits(b, b.before(Start::default(), y))), "{label}");
        }
    }

    #[test]
    fn a_transcript_read_in_pieces_gives_what_a_cold_read_gives_and_reads_only_the_new_bytes() {
        let dir = std::env::temp_dir().join(format!("mf-scan-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let (root, f) = (dir.clone(), dir.join("t.jsonl"));
        let fp = f.to_str().unwrap().to_string();
        let files = Files::new(&root, "s", "a1");
        let main = dir.join("s.jsonl").to_str().unwrap().to_string();
        let prices = Prices::anywhere(); // the calls below name endpoints of their own
        let agent = Agent { harness: &root, main: Some(&main), id: "a1", transcript: &fp, prices: &prices };
        let log = dir.join("s").join("subagents").join("model-calls").join("calls.jsonl.record");
        std::fs::create_dir_all(log.parent().unwrap()).unwrap();
        // before an agent's transcript is there, the first line of its record file names the hook's endpoint; where none is known, a query writes nothing a later read of the hook could complete
        let beside = dir.join("s").join("subagents").join("agent-b2.jsonl").to_str().unwrap().to_string();
        let other = Agent { harness: &root, main: Some(&main), id: "b2", transcript: &beside, prices: &prices };
        let file = Files::new(&root, "s", "b2").records;
        let held = || std::fs::read_to_string(&file).unwrap();
        for (endpoint, named) in [(Some("first"), true), (None, false)] {
            let _ = std::fs::remove_file(&file);
            assert!(scan_agent(&other, false, pick, endpoint).is_none());
            assert_eq!(held().contains("\"endpoint\": \"first\""), named, "{}", held());
        }
        std::fs::write(&beside, asst("q1", 10, 0)).unwrap();
        let before = held();
        assert_eq!(kept_requests(&root, "s", "b2", &|p| std::fs::read(p).ok(), &prices, pick, true).unwrap().0.len(), 1);
        assert_eq!(held(), before, "nothing written without an endpoint");
        // a killed agent has its last requests in the resume point alone: they count when its transcript is gone, and without the point its cost is not wholly known
        // the host writes `.meta.json` after the hook's first call: the first line names the parent from the next read on, and keeps it when that file is gone
        std::fs::write(&beside, (0..10).map(|i| asst(&format!("k{i}"), 10, 0)).collect::<String>()).unwrap();
        let meta = beside.replace(".jsonl", ".meta.json");
        std::fs::write(&meta, "{\"parentAgentId\": \"p1\"}").unwrap();
        assert!(scan_agent(&other, false, pick, Some("first")).is_some());
        std::fs::remove_file(&meta).unwrap();
        std::fs::remove_file(Files::new(&root, "s", "b2").resume).unwrap();
        assert!(scan_agent(&other, false, pick, Some("first")).is_some());
        assert!(held().contains("\"parent\": \"p1\""), "{}", held());
        std::fs::remove_file(&beside).unwrap();
        let found = || {
            let (kept, whole) = kept_requests(&root, "s", "b2", &|p| std::fs::read(p).ok(), &prices, pick, false).unwrap();
            (kept.len(), whole)
        };
        assert_eq!(found(), (10, Whole::Yes));
        std::fs::remove_file(Files::new(&root, "s", "b2").resume).unwrap();
        assert_eq!(found(), (2, Whole::IfStopped));
        let compacted = || {
            let mut calls = Calls::default();
            read_calls(&log, "a1", &mut calls, None);
            calls.done
        };
        let priced = |calls| Usage::new(Resume { calls: Calls { done: calls, ..Calls::default() }, ..scan(&fp, pick, None).unwrap() }, &prices);
        let cold = || priced(compacted());
        let records = || std::fs::read_to_string(&files.records).unwrap_or_default();
        // the last line of each request after the first line, which says whose file it is; a line never appears twice
        let recorded = || {
            let text = records();
            let mut lines = text.lines();
            assert!(lines.next().unwrap().contains("\"agent\": \"a1\""), "the first line names the agent");
            let mut all = HashMap::new();
            let mut seen = HashSet::new();
            for line in lines {
                assert!(seen.insert(line.to_string()), "a line twice: {line}");
                let rec = json::loads(line).unwrap();
                all.insert(shown(rec.get("request")), rec);
            }
            all
        };
        let id = |key: &Option<Text>| shown(Some(&key.clone().map_or(Value::Null, Value::Str)));
        // every request a cold read closes, and at a stop every one, is recorded with the cold read's counts
        let holds = |stop: bool, label: &str| {
            let turns = requests(&fp, None).unwrap();
            let got = recorded();
            let upto = if stop { turns.len() } else { turns.len().saturating_sub(SCAN_KEEP) };
            for (key, r) in turns.iter().take(upto).chain(&compacted()) {
                let rec = got.get(&id(key)).unwrap_or_else(|| panic!("{label}: {} is not recorded", id(key)));
                for (name, n) in [("input", Some(r.inp)), ("output", Some(r.out)), ("output_estimate", estimate(r)), ("cache_read", Some(r.cr))] {
                    assert_eq!(shown(rec.get(name)), n.map_or_else(|| "null".to_string(), |n| n.to_string()), "{label}: {name} of {}", id(key));
                }
            }
        };
        let append = |data: &str| {
            use std::io::Write;
            std::fs::OpenOptions::new().append(true).create(true).open(&f).unwrap().write_all(data.as_bytes()).unwrap();
        };
        let call = |label: &str| {
            let got = scan_agent(&agent, false, pick, Some("first")).unwrap();
            same(&got, &cold(), label);
            holds(false, label);
            got
        };
        let stop = |label: &str| {
            same(&scan_agent(&agent, true, pick, Some("later")).unwrap(), &cold(), label);
            holds(true, label);
        };
        let next = || {
            let prev = load_resume(&files);
            let off = prev.as_ref().map(|p| p.off);
            let r = scan_resume(&fp, prev, pick, None).unwrap();
            (r.read, std::fs::metadata(&f).unwrap().len(), off)
        };
        // the first call, before the transcript exists
        assert!(scan_agent(&agent, false, pick, None).is_none());
        assert_eq!(recorded().len(), 0, "the first line alone");
        let mut body = String::from("{\"type\": \"user\", \"message\": {\"role\": \"user\", \"content\": \"Budget: USD 1.00\"}}\n");
        for i in 0..200 {
            body += &asst(&format!("q{i}"), 100, 1000);
        }
        append(&body);
        call("cold");
        assert_eq!(next().0, 0, "nothing new: nothing read");
        let partial = asst("q200", 10, 500);
        append(&partial[..60]);
        assert_eq!(call("a partial last line").requests, 200);
        let (read, size, off) = next();
        assert_eq!((read, off), (60, Some(size - 60)), "the partial line is read, not counted");
        append(&partial[60..]);
        call("the line completes");
        append(&(asst("q201", 5, 300) + &coord("Budget: USD 2\\nGo.")));
        call("first half of a request, then a raise");
        append(&(asst("q201", 900, 300) + &asst("q202", 7, 0)));
        // the same line quoted in a tool result, or sent by anything but the coordinator, raises nothing
        append("{\"type\": \"user\", \"message\": {\"content\": [{\"type\": \"tool_result\", \"content\": \"Budget: USD 9\"}]}}\n");
        append(&coord("Budget: USD 9").replace("\"coordinator\"", "\"task-notification\""));
        let got = call("second half of the request");
        assert_eq!(got.picked.len(), 1);
        // a finished reply is charged its recorded count, however long it is: one line of it says it is finished, and that outlasts the read that saw it, in the open requests and in `.rows`
        let charged = || charged_output(&requests(&fp, None).unwrap().iter().find(|(k, _)| id(k) == "\"f\"").unwrap().1);
        append(&asst("f", 10, 2600));
        call("a reply still streaming");
        assert!(charged() > 500, "{}", charged());
        append(&asst("f", 500, 2600).replace("\"usage\"", "\"stop_reason\": \"end_turn\", \"usage\""));
        call("the reply finished");
        call("finished, read again");
        append(&asst("f", 500, 2600));
        call("a later line without a stop reason");
        assert_eq!(charged(), 500);
        (0..=SCAN_KEEP).for_each(|i| append(&asst(&format!("g{i}"), 4, 0)));
        call("the finished reply closes");
        call("closed and read again");
        let one = asst("q203", 3, 0);
        append(&one);
        let (read, size, _) = next();
        assert!(read == one.len() as u64 && size > 100_000, "one appended line: {read} of {size} bytes");
        call("one more line");
        // at a stop the open requests are recorded too, once
        stop("stop");
        let at_stop = records();
        stop("stop again");
        assert_eq!(records(), at_stop, "nothing new: nothing written");
        // resumed: a request recorded at the stop grows and closes, others follow
        append(&asst("q203", 40, 0));
        (204..214).for_each(|i| append(&asst(&format!("q{i}"), 4, 0)));
        call("after a stop");
        assert!(records().starts_with(&at_stop), "records are only appended");
        // compaction calls, from the session's log: two of this agent's open at once, one of another agent's and one of the main thread's, the log read line by line while the transcript grows
        let sent = |uuid: &str, run: &str| format!("{{\"type\": \"attachment\", \"uuid\": \"{uuid}\", \"parentUuid\": null, \"agentId\": \"model-calls\", \"attachment\": {{\"type\": \"model_call\", \"source\": \"compact\", \"sent\": {{\"model\": \"claude-sonnet-5-5\", \"from\": {{\"runs\": [{run}{{\"agentId\": \"model-calls\"}}]}}}}}}}}\n");
        let (ours, theirs) = ("{\"agentId\": \"a1\"}, ", "{\"agentId\": \"a2\"}, ");
        let prompt = |uuid: &str, parent: &str| format!("{{\"type\": \"user\", \"uuid\": \"{uuid}\", \"parentUuid\": \"{parent}\"}}\n");
        let used = "\"usage\": {\"input_tokens\": 100000, \"output_tokens\": 2000, \"cache_read_input_tokens\": 7, \"cache_creation_input_tokens\": 30, \"cache_creation\": {\"ephemeral_5m_input_tokens\": 10, \"ephemeral_1h_input_tokens\": 20}}";
        let came = |rid: &str, parent: &str, hour: u32, usage: &str| format!("{{\"type\": \"attachment\", \"uuid\": \"u{rid}\", \"parentUuid\": \"{parent}\", \"timestamp\": \"2026-10-19T{hour:02}:00:00.000Z\", \"attachment\": {{\"type\": \"model_call\", \"source\": \"compact\", \"came\": {{\"requestId\": \"{rid}\"{usage}}}}}}}\n");
        let answered = format!(", {used}");
        let written = [
            sent("s1", ours), sent("s2", ours), sent("o", theirs), sent("m", ""), prompt("p1", "s1"), prompt("po", "o"), prompt("p2", "s2"),
            came("r2", "p2", 9, &answered), came("ro", "po", 9, &answered), came("r1", "p1", 10, &answered), came("rm", "m", 9, &answered),
            sent("s3", ours), came("r3", "s3", 10, &answered), sent("s4", ours), came("r4", "s4", 10, ""), sent("s5", ours), prompt("p5", "s5"),
        ];
        let grow = |data: &str| {
            use std::io::Write;
            std::fs::OpenOptions::new().append(true).create(true).open(&log).unwrap().write_all(data.as_bytes()).unwrap();
        };
        for (i, line) in written.iter().enumerate() {
            grow(&line[..20]);
            call("a partial log line");
            grow(&line[20..]);
            if i % 3 == 0 {
                append(&asst(&format!("c{i}"), 4, 0));
            }
            call("a log line");
        }
        let got = call("all calls");
        let turns = priced(Vec::new());
        let price = 0.220_105_7;
        let usd = |u: &Usage| u.since(Start::default()).usd.f();
        let raised = |u: &Usage| u.before(Start::default(), &u.picked[0]).usd.f();
        assert!((usd(&got) - usd(&turns) - 3.0 * price).abs() < 1e-9, "three answered calls: {}", usd(&got) - usd(&turns));
        assert_eq!(got.requests, turns.requests + 3);
        assert!((raised(&got) - raised(&turns) - price).abs() < 1e-9, "one call was before the raise");
        let mut calls: Vec<String> = recorded().iter().filter(|(_, r)| shown(r.get("kind")) == "\"compaction\"").map(|(k, _)| k.clone()).collect();
        calls.sort();
        assert_eq!(calls, ["\"r1\"", "\"r2\"", "\"r3\""]);
        assert_eq!(shown(recorded()["\"r1\""].get("cache_write_1h")), "20");
        // a crash after the records were written and before the resume point was: nothing lost, nothing twice
        let saved = [std::fs::read(&files.resume).unwrap(), std::fs::read(&files.rows).unwrap()];
        (214..218).for_each(|i| append(&asst(&format!("q{i}"), 4, 0)));
        grow(&(sent("s6", ours) + &came("r6", "s6", 11, &answered)));
        call("before the crash");
        std::fs::write(&files.resume, &saved[0]).unwrap();
        std::fs::write(&files.rows, &saved[1]).unwrap();
        call("after the crash");
        assert_eq!(records().lines().count(), recorded().len() + 1, "one line per request");
        append(&asst("q3", 1, 10));
        call("an old request again: a cold read");
        assert_eq!(next().2, Some(next().1));
        stop("all recorded");
        let held = recorded();
        // the file shrinks
        std::fs::write(&f, asst("z", 5, 0)).unwrap();
        assert_eq!(next().0, next().1, "shrunk: read whole");
        call("shrunk");
        assert!(held.keys().all(|k| recorded().contains_key(k)), "a shorter transcript takes nothing back");
        // the resume point is gone: the records are merged, each request once, at the endpoint first noted
        stop("shrunk, stopped");
        let lines = || recorded().iter().map(|(k, v)| (k.clone(), shown(Some(v)))).collect::<HashMap<_, _>>();
        let kept = lines();
        std::fs::remove_file(&files.resume).unwrap();
        stop("no resume point");
        assert_eq!(records().lines().count(), recorded().len() + 1, "one line per request");
        assert_eq!(lines(), kept, "merged: the same requests, each at the endpoint first noted");
        // a transcript that cannot be read, or is gone: the records stand
        let body = std::fs::read(&f).unwrap();
        let before = records();
        std::fs::remove_file(&f).unwrap();
        std::fs::create_dir(&f).unwrap();
        assert!(scan_agent(&agent, false, pick, None).is_none());
        assert_eq!(records(), before, "unreadable");
        std::fs::remove_dir(&f).unwrap();
        assert!(scan_agent(&agent, true, pick, None).is_none());
        assert_eq!(records(), before, "deleted");
        std::fs::write(&f, body).unwrap();
        // replaced by a longer file
        let new = dir.join("new.jsonl");
        std::fs::write(&new, asst("w", 5, 0).repeat(3) + &asst("v", 5, 0)).unwrap();
        std::fs::rename(&new, &f).unwrap();
        assert_eq!(next().0, next().1, "replaced: read whole");
        call("replaced");
        // the byte before the point is not a newline
        let off = load_resume(&files).unwrap().off;
        let mut bytes = std::fs::read(&f).unwrap();
        bytes[usize::try_from(off).unwrap() - 1] = b' ';
        std::fs::write(&f, bytes).unwrap();
        assert_eq!(next().0, next().1, "no newline before the point: read whole");
        call("not a newline");
        // no state, and another format
        std::fs::remove_file(&files.resume).unwrap();
        assert!(load_resume(&files).is_none());
        call("no state");
        std::fs::write(&files.resume, "{\"v\": 0}").unwrap();
        assert!(load_resume(&files).is_none());
        call("an older format");
        // rewritten in place: same inode, same size
        std::fs::write(&f, (0..60).map(|i| asst(&format!("k{i}"), 50, 0)).collect::<String>()).unwrap();
        call("a fresh file");
        let before = std::fs::read(&f).unwrap();
        let after = String::from_utf8(before.clone()).unwrap().replace("\"output_tokens\": 50", "\"output_tokens\": 51");
        assert!(after.len() == before.len() && after.as_bytes() != before.as_slice(), "the rewrite changes bytes, not the size");
        {
            std::io::Write::write_all(&mut std::fs::OpenOptions::new().write(true).open(&f).unwrap(), after.as_bytes()).unwrap();
            assert_eq!(next().0, next().1, "rewritten in place: read whole");
            call("rewritten in place");
            assert_eq!(next().0, 0, "the cold read is saved");
        }
        // a resume file that is damaged is a cold read: a number out of range, a wrong type, a missing key, a checksum that does not match
        let good = std::fs::read_to_string(&files.resume).unwrap();
        let edits: Vec<(&str, String)> = vec![
            ("off", edit(&good, "\"off\": ", "-5")),
            ("brief", edit(&good, "\"brief\": ", "5")),
            ("model", good.replacen("\"model\"", "\"modal\"", 1)),
            ("tailcrc", edit(&good, "\"tailcrc\": ", "1")),
            ("bincrc", edit(&good, "\"bincrc\": ", "1")),
        ];
        for (label, text) in edits {
            assert_ne!(text, good, "{label}: the edit changed nothing");
            std::fs::write(&files.resume, &text).unwrap();
            if label != "tailcrc" {
                assert!(load_resume(&files).is_none(), "{label}");
            }
            call(label);
            assert!(load_resume(&files).is_some(), "{label}: saved again");
        }
        // a .bin zeroed at the same length is not trusted
        let bin = &files.rows;
        let n = std::fs::metadata(bin).unwrap().len();
        std::fs::write(bin, vec![0u8; usize::try_from(n).unwrap()]).unwrap();
        assert!(n > 0 && load_resume(&files).is_none());
        call("a zeroed .bin");
        // a symlink or a FIFO in place of a resume file is refused: no write through it, no wait (Unix: symlinks and FIFOs need it)
        #[cfg(unix)]
        {
            let target = dir.join("target");
            std::fs::write(&target, "keep").unwrap();
            for (ext, path) in [("rows", &files.rows), ("resume", &files.resume), ("jsonl", &files.records)] {
                let call = |label: &str| {
                    let got = scan_agent(&agent, false, pick, None).unwrap();
                    same(&got, &cold(), label);
                };
                std::fs::remove_file(path).unwrap();
                std::os::unix::fs::symlink(&target, path).unwrap();
                call(ext);
                assert_eq!(std::fs::read_to_string(&target).unwrap(), "keep", "{ext}");
                assert!(std::fs::symlink_metadata(path).unwrap().file_type().is_symlink());
                std::fs::remove_file(path).unwrap();
                assert!(std::process::Command::new("mkfifo").arg(path).status().unwrap().success());
                call(ext);
                std::fs::remove_file(path).unwrap();
                call(ext);
            }
        }
        // a shorter compaction log is read from its start: the calls it lost still count, and one it still holds keeps the endpoint first noted
        std::fs::remove_file(&files.records).unwrap();
        let spent = call("every call read");
        std::fs::write(&log, sent("s1", ours) + &came("r1", "s1", 10, &answered)).unwrap();
        same(&scan_agent(&agent, false, pick, Some("later")).unwrap(), &spent, "a shorter log");
        let done = load_resume(&files).unwrap().calls.done;
        assert_eq!(done.iter().find(|(k, _)| id(k) == "\"r1\"").and_then(|(_, r)| r.endpoint.as_deref()), Some("first"));
        std::fs::remove_file(&files.resume).unwrap();
        std::fs::write(&log, "").unwrap();
        // what cannot be read is left out and named, the rest counts; a lone CR ends a line, a last line without a newline waits
        let (a, b, c) = (asst("c1", 10, 0), asst("c2", 10, 0), asst("c3", 5, 0));
        let odd = b.replace("\"input_tokens\": 2", "\"input_tokens\": \"2\"").replace("\"claude-sonnet-5-5\"", "5").replace("\"c2\"", "7")
            + &asst("c4", 10, 0).replace("\"text\": \"\"", "\"text\": 5");
        std::fs::write(&f, format!("{}\r{{\"usage\": \n{odd}{}", a.trim_end(), &c[..c.len() - 2])).unwrap();
        let got = call("lines that do not parse");
        assert_eq!((got.requests, got.skipped.iter().map(String::as_str).collect::<Vec<_>>()), (3, vec!["content", "line", "model", "request_id", "tokens"]));
        std::fs::write(&f, format!("{a}{}", &c[..c.len() - 2])).unwrap();
        assert!(call("a line still being written").skipped.is_empty());
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
