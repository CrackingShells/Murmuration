//! `budget`: the port of `scripts/budget.py` (notes at 50, 75, 87.5, 93.75 and 100+ percent, the 150 percent block, dispatch records, raises).
//!
//! Same stdout, same exit code (0), same lines in `<store>/harness.jsonl`, same state files. An event or a file whose shape the port does not model returns
//! `Stop::Delegate` before anything is written; the caller then runs the Python script.

use crate::hook::{self, getd, harness_dir, log_line, now, opt_text, path_text, round, sum, truthy_text, Num, Rec, Stop, J, R};
use crate::json::{self, Value};
use crate::profile;
use crate::text::{self, text, Text};
use std::collections::{HashMap, HashSet};
use std::fs::File;
use std::path::PathBuf;

const SCHEDULE: [f64; 4] = [0.5, 0.75, 0.875, 0.9375];
const OVER_AT: f64 = 1.0;
const HARD_AT: f64 = 1.5;
const HALT_AFTER: i64 = 3;
const PENDING_TTL: f64 = 600.0;
const FLOOR_USD: f64 = 0.30;
const FLOOR_MIN: f64 = 3.0;
const CHARS_PER_TOKEN: f64 = 1.3;
const BASIS: &str = "input and cache exact; output = max(recorded, content chars / 1.3)";
const OVER_SENTENCE: &str = "If one or two more steps finish the result, finish it. Otherwise hand back now: what you have, what is missing, and what more budget would buy.";
const LONG_HAIKU: [f64; 5] = [0.50, 2.50, 0.05, 0.625, 1.0];
const MAX_INPUT_DEPTH: usize = 40;

/// `PRICES` of budget.py: USD per million tokens (input, output, cache read, cache write 5 minutes, cache write 1 hour). Sorted by name, the order `scan_sig` writes.
const PRICES: [(&str, [f64; 5]); 7] = [
    ("claude-fable-5-1", [10.0, 50.0, 0.25, 12.5, 20.0]),
    ("claude-fable-5-2", [8.0, 40.0, 0.20, 10.0, 16.0]),
    ("claude-haiku-5-5", [0.10, 0.50, 0.01, 0.125, 0.20]),
    ("claude-opus-5-5", [4.0, 20.0, 0.20, 5.0, 8.0]),
    ("claude-opus-5-6", [4.0, 20.0, 0.20, 5.0, 8.0]),
    ("claude-sonnet-5-5", [2.0, 10.0, 0.10, 2.5, 4.0]),
    ("claude-sonnet-5-6", [2.0, 10.0, 0.10, 2.5, 4.0]),
];

fn row(name: &str) -> Option<[f64; 5]> {
    PRICES.iter().find(|(m, _)| *m == name).map(|(_, p)| *p)
}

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

/// `^<prefix>(\d+(?:\.\d+)?)[ \t]*$` (multiline), first matching line: its number.
fn line_figure(t: &[u32], prefix: &str) -> R<Option<f64>> {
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
        let num = &rest[..i];
        if num.iter().any(|&c| c >= 128) {
            return Err(Stop::Delegate);
        }
        let s: String = num.iter().filter_map(|&c| char::from_u32(c)).collect();
        let x: f64 = s.parse().map_err(|_| Stop::Delegate)?;
        if !x.is_finite() {
            return Err(Stop::Delegate);
        }
        return Ok(Some(x));
    }
    Ok(None)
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

// ---- the transcript ----

struct Raise {
    x: Option<f64>,
    t: Option<f64>,
    ts: Option<f64>,
    n: usize,
    usd_at: Num,
}

struct Seen {
    brief: Text,
    usd: Num,
    usd_recorded: Num,
    requests: i64,
    unpriced: i64,
    raises: Vec<Raise>,
}

#[derive(Default)]
struct Req {
    model: Option<Text>,
    fast: bool,
    blocks: HashSet<Text>,
    inp: i128,
    out: i128,
    cr: i128,
    cw: i128,
    cw5: i128,
    cw1: i128,
}

fn price_row(model: &Option<Text>) -> R<String> {
    let s = match model {
        None => String::new(),
        Some(t) => {
            if t.iter().any(|&c| c >= 128) {
                return Err(Stop::Delegate);
            }
            text::string(t)
        }
    };
    if row(&s).is_some() {
        return Ok(s);
    }
    let (core, tail) = s.strip_suffix('\n').map_or((s.as_str(), ""), |c| (c, "\n"));
    let b = core.as_bytes();
    if b.len() >= 9 && b[b.len() - 9] == b'-' && b[b.len() - 8..].iter().all(u8::is_ascii_digit) {
        return Ok(format!("{}{tail}", &core[..core.len() - 9]));
    }
    Ok(s)
}

fn usd_of(model: &Option<Text>, r: &Req, out: i128) -> R<f64> {
    let name = price_row(model)?;
    let starts_haiku = model.as_ref().is_some_and(|m| text::starts(m, "claude-haiku-5-5"));
    let p = match row(&name) {
        None => row("claude-opus-5-5").unwrap_or([0.0; 5]),
        Some(p) if starts_haiku && r.inp + r.cr + r.cw > 100_000 => {
            let _ = p;
            LONG_HAIKU
        }
        Some(p) => p,
    };
    let cw5 = r.cw5 + 0.max(r.cw - r.cw5 - r.cw1);
    let usd = ((r.inp as f64) * p[0] + (out as f64) * p[1] + (r.cr as f64) * p[2] + (cw5 as f64) * p[3] + (r.cw1 as f64) * p[4]) / 1e6;
    Ok(usd * if r.fast { 2.0 } else { 1.0 })
}

fn depth_ok(v: &Value, d: usize) -> bool {
    match v {
        Value::Arr(a) => d < MAX_INPUT_DEPTH && a.iter().all(|x| depth_ok(x, d + 1)),
        Value::Obj(o) => d < MAX_INPUT_DEPTH && o.iter().all(|(_, x)| depth_ok(x, d + 1)),
        _ => true,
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

fn block_text(b: &Value) -> R<Text> {
    if let Some(input) = b.get("input") {
        if !depth_ok(input, 0) {
            return Err(Stop::Delegate);
        }
        let mut s = String::new();
        dump_sorted(input, &mut s);
        return Ok(text(&s));
    }
    for key in ["text", "thinking"] {
        match b.get(key) {
            Some(Value::Str(t)) if !t.is_empty() => return Ok(t.clone()),
            Some(x) if x.truthy() => return Err(Stop::Delegate),
            _ => {}
        }
    }
    Ok(Vec::new())
}

fn plain_text(content: Option<&Value>) -> R<Option<Text>> {
    match content {
        Some(Value::Str(t)) => Ok(Some(t.clone())),
        Some(Value::Arr(items)) => {
            let blocks: Vec<&Value> = items.iter().filter(|b| matches!(b, Value::Obj(_))).collect();
            if blocks.iter().any(|b| matches!(b.get("type"), Some(Value::Str(t)) if text::eq(t, "tool_result"))) {
                return Ok(None);
            }
            let mut parts: Vec<Text> = Vec::new();
            for b in blocks.iter().filter(|b| matches!(b.get("type"), Some(Value::Str(t)) if text::eq(t, "text"))) {
                match b.get("text") {
                    None => parts.push(Vec::new()),
                    Some(Value::Str(t)) => parts.push(t.clone()),
                    Some(_) => return Err(Stop::Silent),
                }
            }
            Ok(Some(text::join_with(&parts, '\n')))
        }
        Some(x @ (Value::Int(_) | Value::Float(_) | Value::Bool(_))) if x.truthy() => Err(Stop::Silent),
        _ => Ok(Some(Vec::new())),
    }
}

fn or_obj(v: Option<&Value>) -> R<Option<&Value>> {
    match v {
        None => Ok(None),
        Some(x) if !x.truthy() => Ok(None),
        Some(x @ Value::Obj(_)) => Ok(Some(x)),
        Some(_) => Err(Stop::Silent),
    }
}

fn int_of(v: Option<&Value>) -> R<i128> {
    match v {
        None | Some(Value::Null) => Ok(0),
        Some(Value::Bool(b)) => Ok(i128::from(*b)),
        Some(Value::Int(s)) => s.parse::<i64>().map(i128::from).map_err(|_| Stop::Delegate),
        Some(_) => Err(Stop::Delegate),
    }
}

fn has_str(v: Option<&Value>, s: &str) -> bool {
    matches!(v, Some(Value::Str(t)) if text::eq(t, s))
}

/// Format of the saved resume point (`<agent>.scan.json` and `<agent>.scan.bin`); the figures of a closed request also depend on `scan_sig`.
const SCAN_FORMAT: i64 = 2;
/// A transcript under 64 KiB is read whole, and no resume point is kept for it: the read costs less than the file.
const SCAN_MIN: u64 = 1 << 16;
/// The last requests stay open (whole, with their content blocks): a streamed request spans a few records; a later record of a closed one means a cold read.
const SCAN_KEEP: usize = 8;

/// What the figures of a closed request depend on; the string `scan_sig` of budget.py gives.
fn scan_sig() -> String {
    let mut prices = Vec::new();
    for (m, p) in PRICES {
        prices.push(format!("{m}={:?},{:?},{:?},{:?},{:?}", p[0], p[1], p[2], p[3], p[4]));
    }
    let l = LONG_HAIKU;
    format!("{SCAN_FORMAT}|{CHARS_PER_TOKEN:?}|claude-opus-5-5|{}|{:?},{:?},{:?},{:?},{:?}", prices.join(";"), l[0], l[1], l[2], l[3], l[4])
}

/// The bytes before the offset that must be as they were. The host only appends to a transcript; a rewrite in
/// place (same inode) is caught when it touches these bytes, and not before them.
const SCAN_WINDOW: usize = 4096;
/// Bytes of a closed request in the `.bin`: key hash with the live and unpriced bits, cost, recorded cost (little endian).
const ROW: usize = 24;

/// The closed requests of a transcript, in order.
#[derive(Default)]
struct Closed {
    hashes: Vec<u64>,
    costs: Vec<f64>,
    recs: Vec<f64>,
    live: i64,
    unpriced: i64,
    /// crc32 of the `.bin` rows
    crc: u32,
}

/// A resume point as it was saved.
struct Saved {
    off: u64,
    dev: u64,
    ino: u64,
    tailcrc: u32,
    brief: Option<Text>,
    closed: Closed,
    /// the open requests
    tail: Vec<(Option<Text>, Req)>,
    raises: Vec<Raise>,
}

/// Where a read of the transcript ended and what it has accumulated.
struct Resume {
    off: u64,
    dev: u64,
    ino: u64,
    tailcrc: u32,
    bincrc: u32,
    /// read from the start (no resume point, or one that did not fit)
    fresh: bool,
    brief: Option<Text>,
    nclosed: usize,
    live: i64,
    unpriced: i64,
    /// the open requests
    tail: Vec<(Option<Text>, Req)>,
    raises: Vec<Raise>,
    /// the rows of the requests this read closed, to write at row `base` of the `.bin`
    rows: Vec<u8>,
    base: usize,
    /// bytes this read took from the file (not saved)
    #[cfg_attr(not(test), allow(dead_code))]
    read: u64,
}

enum Outcome {
    /// the file cannot be read, or has a line that is not JSON
    Unreadable,
    /// the resume point does not fit the file
    Cold,
    Done(Seen, Resume),
}

/// The bytes of a request key as `key_hash` of budget.py encodes them: `0` for none, else `1` and the UTF-8 (a lone surrogate as three bytes).
fn key_bytes(key: &Option<Text>) -> Vec<u8> {
    let Some(t) = key else {
        return vec![0];
    };
    let mut out = vec![1u8];
    for &c in t {
        // CAST: a code point is below 0x110000, each shifted part below 0x100
        match c {
            0..=0x7F => out.push(c as u8),
            0x80..=0x7FF => out.extend([0xC0 | (c >> 6) as u8, 0x80 | (c & 0x3F) as u8]),
            0x800..=0xFFFF => out.extend([0xE0 | (c >> 12) as u8, 0x80 | ((c >> 6) & 0x3F) as u8, 0x80 | (c & 0x3F) as u8]),
            _ => out.extend([0xF0 | (c >> 18) as u8, 0x80 | ((c >> 12) & 0x3F) as u8, 0x80 | ((c >> 6) & 0x3F) as u8, 0x80 | (c & 0x3F) as u8]),
        }
    }
    out
}

const CRC_TABLE: [u32; 256] = {
    let mut t = [0u32; 256];
    let mut i = 0;
    while i < 256 {
        let mut c = i as u32; // CAST: i < 256
        let mut k = 0;
        while k < 8 {
            c = if c & 1 == 1 { (c >> 1) ^ 0xEDB8_8320 } else { c >> 1 };
            k += 1;
        }
        t[i] = c;
        i += 1;
    }
    t
};

/// `zlib.crc32(data, prev)`.
fn crc32_from(prev: u32, data: &[u8]) -> u32 {
    let mut c = !prev;
    for &b in data {
        // INDEX: the index is masked to 8 bits
        c = CRC_TABLE[usize::from((c as u8) ^ b)] ^ (c >> 8); // CAST: the low byte
    }
    !c
}

fn crc32(data: &[u8]) -> u32 {
    crc32_from(0, data)
}

fn adler32(data: &[u8]) -> u32 {
    let (mut a, mut b) = (1u32, 0u32);
    for &x in data {
        a = (a + u32::from(x)) % 65521;
        b = (b + a) % 65521;
    }
    (b << 16) | a
}

/// 64 bits for a request key: crc32 and adler32 of its bytes, the two low bits replaced by the live and unpriced flags. A clash costs a cold read, nothing else.
fn key_hash(key: &Option<Text>, live: i64, unpriced: i64) -> u64 {
    let raw = key_bytes(key);
    // CAST: the flags are 0 or 1
    ((u64::from(adler32(&raw)) << 32 | u64::from(crc32(&raw))) & !3) | live as u64 | (unpriced as u64) << 1
}

/// The figures of an open request: cost, recorded cost, live, unpriced.
fn figures_of(r: &Req) -> R<(f64, f64, i64, i64)> {
    let chars: usize = r.blocks.iter().map(Vec::len).sum();
    let est = (chars as f64 / CHARS_PER_TOKEN) as i128;
    let cost = usd_of(&r.model, r, r.out.max(est))?;
    let recorded = usd_of(&r.model, r, r.out)?;
    let synthetic = r.model.as_ref().is_some_and(|m| text::eq(m, "<synthetic>"));
    let live = !synthetic || r.inp + r.out + r.cr + r.cw != 0;
    let unpriced = live && row(&price_row(&r.model)?).is_none();
    Ok((cost, recorded, i64::from(live), i64::from(unpriced)))
}

#[cfg(unix)]
fn identity(m: &std::fs::Metadata) -> (u64, u64) {
    use std::os::unix::fs::MetadataExt;
    (m.dev(), m.ino())
}

#[cfg(not(unix))]
fn identity(_: &std::fs::Metadata) -> (u64, u64) {
    (0, 0)
}

/// Reads a subagent transcript from the resume point `prev`, or from its start. A last line without a newline is still being written and is left for the next read.
#[allow(clippy::too_many_lines)]
fn scan_from(path: &str, prev: Option<Saved>) -> R<Outcome> {
    use std::io::{Read, Seek, SeekFrom};
    let Ok(mut fh) = File::open(path) else {
        return Ok(Outcome::Unreadable);
    };
    let Ok(meta) = fh.metadata() else {
        return Ok(Outcome::Unreadable);
    };
    let (dev, ino) = identity(&meta);
    let fresh = prev.is_none();
    let mut off: u64 = 0;
    let mut data: Vec<u8> = Vec::new();
    let mut prefix: Vec<u8> = Vec::new();
    let (mut tail, mut brief, mut raises, mut closed) = (Vec::new(), None, Vec::new(), Closed::default());
    if let Some(p) = prev {
        off = p.off;
        if meta.len() < off || (dev, ino) != (p.dev, p.ino) {
            return Ok(Outcome::Cold);
        }
        if off > 0 {
            // CAST: the window is at most SCAN_WINDOW, and off > 0
            let win = off.min(SCAN_WINDOW as u64) as usize;
            prefix.resize(win, 0);
            if fh.seek(SeekFrom::Start(off - win as u64)).is_err() || fh.read_exact(&mut prefix).is_err() || prefix.last() != Some(&b'\n') || crc32(&prefix) != p.tailcrc {
                return Ok(Outcome::Cold);
            }
        }
        (tail, brief, raises, closed) = (p.tail, p.brief, p.raises, p.closed);
    }
    if fh.read_to_end(&mut data).is_err() {
        return Ok(Outcome::Unreadable);
    }
    let read = data.len() as u64;
    let shut: HashSet<u64> = closed.hashes.iter().copied().collect();
    let mut index: HashMap<Option<Text>, usize> = HashMap::new();
    for (i, (k, _)) in tail.iter().enumerate() {
        index.insert(k.clone(), i);
    }
    macro_rules! parse {
        ($line:expr) => {
            match json::loads($line) {
                Ok(v) => v,
                Err(text::Fault::Recursion) => return Err(Stop::Silent),
                Err(_) => continue, // a line that is not JSON is skipped
            }
        };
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
                let rec = parse!(line);
                if has_str(getd(&rec, "type")?, "user") {
                    let msg = or_obj(rec.get("message"))?;
                    brief = Some(plain_text(msg.and_then(|m| m.get("content")))?.unwrap_or_default());
                }
            } else if line.contains("\"origin\"") {
                let rec = parse!(line);
                let att = or_obj(getd(&rec, "attachment")?)?;
                let (txt, origin): (Option<Text>, Option<&Value>) = if has_str(getd(&rec, "type")?, "user") {
                    let msg = or_obj(rec.get("message"))?;
                    (plain_text(msg.and_then(|m| m.get("content")))?, rec.get("origin"))
                } else if has_str(att.and_then(|a| a.get("type")), "queued_command") {
                    let a = att.unwrap_or(&Value::Null);
                    (if let Some(Value::Str(t)) = a.get("prompt") { Some(t.clone()) } else { None }, a.get("origin"))
                } else {
                    (None, None)
                };
                if let Some(txt) = txt.filter(|t| !t.is_empty()) {
                    let o = or_obj(origin)?;
                    if has_str(o.and_then(|o| o.get("kind")), "coordinator") {
                        let usd = line_figure(&txt, "Budget: USD ")?;
                        let mins = line_figure(&txt, "Time: min ")?;
                        if usd.is_some_and(|x| x > 0.0) || mins.is_some_and(|x| x > 0.0) {
                            let ts = match rec.get("timestamp") {
                                None | Some(Value::Null) => None,
                                Some(Value::Str(t)) => hook::parse_iso(&path_text(t)?)?.map(|us| us as f64 / 1e6),
                                Some(_) => return Err(Stop::Delegate),
                            };
                            raises.push(Raise { x: usd.filter(|&x| x > 0.0), t: mins.filter(|&x| x > 0.0), ts, n: closed.hashes.len() + tail.len(), usd_at: Num::I0 });
                        }
                    }
                }
            }
            if !line.contains("\"usage\"") {
                continue;
            }
            let rec = parse!(line);
            let msg = or_obj(getd(&rec, "message")?)?;
            let usev = msg.and_then(|m| m.get("usage"));
            if !has_str(rec.get("type"), "assistant") {
                continue;
            }
            let Some(Value::Obj(_)) = usev else { continue };
            let usev = usev.unwrap_or(&Value::Null);
            let cc = match usev.get("cache_creation") {
                Some(c @ Value::Obj(_)) => Some(c),
                _ => None,
            };
            let (inp, out, cr, cw) = (int_of(usev.get("input_tokens"))?, int_of(usev.get("output_tokens"))?, int_of(usev.get("cache_read_input_tokens"))?, int_of(usev.get("cache_creation_input_tokens"))?);
            let cw5 = int_of(cc.and_then(|c| c.get("ephemeral_5m_input_tokens")))?;
            let cw1 = int_of(cc.and_then(|c| c.get("ephemeral_1h_input_tokens")))?;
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
                    Some(_) => return Err(Stop::Delegate),
                }
            }
            let model = opt_text(msg.and_then(|m| m.get("model")))?.cloned();
            let idx = match index.get(&key) {
                Some(&i) => i,
                None => {
                    if !shut.is_empty() && (0..4).any(|f| shut.contains(&(key_hash(&key, 0, 0) | f))) {
                        return Ok(Outcome::Cold); // a record of a request closed in the saved point: its content is gone
                    }
                    tail.push((key.clone(), Req { model: model.clone(), ..Req::default() }));
                    index.insert(key, tail.len() - 1);
                    tail.len() - 1
                }
            };
            let old = &mut tail[idx].1;
            old.inp = old.inp.max(inp);
            old.out = old.out.max(out);
            old.cr = old.cr.max(cr);
            old.cw = old.cw.max(cw);
            old.cw5 = old.cw5.max(cw5);
            old.cw1 = old.cw1.max(cw1);
            match msg.and_then(|m| m.get("content")) {
                Some(Value::Arr(items)) => {
                    for b in items.iter().filter(|b| matches!(b, Value::Obj(_))) {
                        let t = block_text(b)?;
                        old.blocks.insert(t);
                    }
                }
                Some(x @ (Value::Int(_) | Value::Float(_) | Value::Bool(_))) if x.truthy() => return Err(Stop::Silent),
                _ => {}
            }
            old.fast = old.fast || has_str(usev.get("speed"), "fast");
            let keep = old.model.as_ref().is_some_and(|m| !m.is_empty() && !text::eq(m, "<synthetic>"));
            if !keep {
                old.model = model;
            }
        }
    }
    let mut figs = Vec::with_capacity(tail.len());
    for (_, r) in &tail {
        figs.push(figures_of(r)?);
    }
    let mut costs = closed.costs.clone();
    costs.extend(figs.iter().map(|f| f.0));
    let mut recorded = closed.recs.clone();
    recorded.extend(figs.iter().map(|f| f.1));
    for r in &mut raises {
        r.usd_at = sum(&costs[..r.n]);
    }
    let seen = Seen {
        brief: brief.clone().unwrap_or_default(),
        usd: sum(&costs),
        usd_recorded: sum(&recorded),
        requests: closed.live + figs.iter().map(|f| f.2).sum::<i64>(),
        unpriced: closed.unpriced + figs.iter().map(|f| f.3).sum::<i64>(),
        raises: raises.iter().map(|r| Raise { x: r.x, t: r.t, ts: r.ts, n: r.n, usd_at: r.usd_at }).collect(),
    };
    // the oldest leave the open requests: their figures go to the file
    let leave = tail.len().saturating_sub(SCAN_KEEP);
    let (mut rows, mut live, mut unpriced) = (Vec::with_capacity(leave * ROW), closed.live, closed.unpriced);
    for ((k, _), f) in tail.iter().zip(&figs).take(leave) {
        rows.extend(key_hash(k, f.2, f.3).to_le_bytes());
        rows.extend(f.0.to_le_bytes());
        rows.extend(f.1.to_le_bytes());
        live += f.2;
        unpriced += f.3;
    }
    tail.drain(..leave);
    let base = closed.hashes.len();
    let mut window = prefix;
    window.extend_from_slice(&data[..used]);
    let tailcrc = crc32(&window[window.len().saturating_sub(SCAN_WINDOW)..]);
    let bincrc = crc32_from(closed.crc, &rows);
    let resume = Resume { off, dev, ino, tailcrc, bincrc, fresh, brief, nclosed: base + leave, live, unpriced, tail, raises, rows, base, read };
    Ok(Outcome::Done(seen, resume))
}

/// `scan` from `prev` when the file still fits it, else from the start; the resume point it ends at.
fn scan_resume(path: &str, prev: Option<Saved>) -> R<Option<(Seen, Resume)>> {
    let outcome = if prev.is_some() {
        match scan_from(path, prev)? {
            Outcome::Cold | Outcome::Unreadable => scan_from(path, None)?,
            o => o,
        }
    } else {
        scan_from(path, None)?
    };
    Ok(match outcome {
        Outcome::Done(s, r) => Some((s, r)),
        _ => None,
    })
}

/// Reads a subagent transcript once. `Ok(None)` where Python returns `None` (unreadable file, a line that is not JSON).
fn scan(path: &str) -> R<Option<Seen>> {
    Ok(scan_resume(path, None)?.map(|(s, _)| s))
}

fn scan_path(root: &str, aid: &str, ext: &str) -> R<PathBuf> {
    Ok(harness_dir(root)?.join(format!("{aid}.scan.{ext}")))
}

fn vf(x: f64) -> Value {
    Value::Float(x)
}

fn vi(x: impl ToString) -> Value {
    Value::Int(x.to_string())
}

fn vo(o: Option<f64>) -> Value {
    o.map_or(Value::Null, vf)
}

fn vt(t: &Option<Text>) -> Value {
    t.clone().map_or(Value::Null, Value::Str)
}

fn obj(items: Vec<(&str, Value)>) -> Value {
    Value::Obj(items.into_iter().map(|(k, v)| (text(k), v)).collect())
}

fn dump_resume(r: &Resume) -> String {
    let tail: Vec<Value> = r
        .tail
        .iter()
        .map(|(k, q)| {
            let mut blocks: Vec<&Text> = q.blocks.iter().collect();
            blocks.sort();
            let e = obj(vec![
                ("model", vt(&q.model)),
                ("fast", Value::Bool(q.fast)),
                ("blocks", Value::Arr(blocks.into_iter().map(|b| Value::Str(b.clone())).collect())),
                ("in", vi(q.inp)),
                ("out", vi(q.out)),
                ("cr", vi(q.cr)),
                ("cw", vi(q.cw)),
                ("cw5", vi(q.cw5)),
                ("cw1", vi(q.cw1)),
            ]);
            Value::Arr(vec![vt(k), e])
        })
        .collect();
    let raises: Vec<Value> = r.raises.iter().map(|x| obj(vec![("x", vo(x.x)), ("t", vo(x.t)), ("ts", vo(x.ts)), ("n", vi(x.n))])).collect();
    let body = obj(vec![
        ("v", vi(SCAN_FORMAT)),
        ("sig", Value::Str(text(&scan_sig()))),
        ("off", vi(r.off)),
        ("dev", vi(r.dev)),
        ("ino", vi(r.ino)),
        ("tailcrc", vi(r.tailcrc)),
        ("brief", vt(&r.brief)),
        ("nclosed", vi(r.nclosed)),
        ("live", vi(r.live)),
        ("unpriced", vi(r.unpriced)),
        ("bincrc", vi(r.bincrc)),
        ("tail", Value::Arr(tail)),
        ("raises", Value::Arr(raises)),
    ]);
    let mut out = String::new();
    json::dump(&body, &mut out);
    out
}

fn num_u64(v: Option<&Value>) -> Option<u64> {
    match v {
        Some(Value::Int(s)) => s.parse().ok(),
        _ => None,
    }
}

/// An integer within `lo..=hi` (a float, a string or a bool is not one).
fn int_in(v: Option<&Value>, lo: i128, hi: i128) -> Option<i128> {
    match v {
        Some(Value::Int(s)) => s.parse::<i128>().ok().filter(|x| (lo..=hi).contains(x)),
        _ => None,
    }
}

fn num_f(v: Option<&Value>) -> Option<f64> {
    match v {
        Some(Value::Float(x)) if x.is_finite() => Some(*x),
        Some(Value::Int(s)) => s.parse::<f64>().ok(),
        _ => None,
    }
}

fn opt_f(v: Option<&Value>) -> Option<Option<f64>> {
    match v {
        Some(Value::Null) => Some(None),
        other => num_f(other).map(Some),
    }
}

fn opt_t(v: Option<&Value>) -> Option<Option<Text>> {
    match v {
        Some(Value::Null) => Some(None),
        Some(Value::Str(t)) => Some(Some(t.clone())),
        _ => None,
    }
}

/// True when `path` is missing or a regular file: not a symlink, not a FIFO, not a folder.
fn plain_file(path: &std::path::Path) -> bool {
    match std::fs::symlink_metadata(path) {
        Ok(m) => m.is_file(),
        Err(e) => e.kind() == std::io::ErrorKind::NotFound,
    }
}

/// `O_NOFOLLOW | O_NONBLOCK` of the host, or 0 where this build does not know them (the regular-file check after the open still holds).
#[cfg(all(unix, any(target_os = "macos", target_os = "ios")))]
const OPEN_SAFE: i32 = 0x0100 | 0x0004;
#[cfg(all(unix, target_os = "linux", any(target_arch = "x86_64", target_arch = "x86")))]
const OPEN_SAFE: i32 = 0o400_000 | 0o4000;
#[cfg(all(unix, target_os = "linux", any(target_arch = "aarch64", target_arch = "arm")))]
const OPEN_SAFE: i32 = 0o100_000 | 0o4000;
#[cfg(all(unix, not(any(target_os = "macos", target_os = "ios", all(target_os = "linux", any(target_arch = "x86_64", target_arch = "x86", target_arch = "aarch64", target_arch = "arm"))))))]
const OPEN_SAFE: i32 = 0;

/// Opens a regular file that is not reached through a symlink and cannot block (a FIFO is refused).
fn plain_open(path: &std::path::Path, write: bool, create: bool) -> std::io::Result<File> {
    let mut o = std::fs::OpenOptions::new();
    o.read(true).write(write).create(create).truncate(false);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        o.custom_flags(OPEN_SAFE);
    }
    let f = o.open(path)?;
    if !f.metadata()?.is_file() {
        return Err(std::io::Error::other("not a regular file"));
    }
    Ok(f)
}

/// The saved resume point of this agent's transcript, or None (missing, refused, malformed, another format or price table).
fn load_resume(root: &str, aid: &str) -> R<Option<Saved>> {
    use std::io::Read;
    let Ok(mut fh) = plain_open(&scan_path(root, aid, "json")?, false, false) else {
        return Ok(None);
    };
    let mut bytes = Vec::new();
    if fh.read_to_end(&mut bytes).is_err() {
        return Ok(None);
    }
    let Ok(s) = String::from_utf8(bytes) else {
        return Ok(None);
    };
    let Ok(d) = json::loads(&s) else {
        return Ok(None);
    };
    let Ok(mut bin) = plain_open(&scan_path(root, aid, "bin")?, false, false) else {
        return Ok(None);
    };
    let Ok(size) = bin.metadata().map(|m| m.len()) else {
        return Ok(None);
    };
    // CAST: ROW is 24
    let Some(n) = int_in(d.get("nclosed"), 0, i128::from(size / ROW as u64)).and_then(|n| usize::try_from(n).ok()) else {
        return Ok(None);
    };
    let mut rows = Vec::with_capacity(n * ROW);
    if bin.by_ref().take((n * ROW) as u64).read_to_end(&mut rows).is_err() || rows.len() != n * ROW {
        return Ok(None);
    }
    Ok(parse_resume(&d, &rows, n))
}

fn parse_resume(d: &Value, rows: &[u8], n: usize) -> Option<Saved> {
    if int_in(d.get("v"), 0, i128::MAX)? != i128::from(SCAN_FORMAT) || !matches!(d.get("sig"), Some(Value::Str(t)) if text::string(t) == scan_sig()) {
        return None;
    }
    if i128::from(crc32(rows)) != int_in(d.get("bincrc"), 0, i128::from(u32::MAX))? {
        return None;
    }
    let live = i64::try_from(int_in(d.get("live"), 0, i128::try_from(n).ok()?)?).ok()?;
    let unpriced = i64::try_from(int_in(d.get("unpriced"), 0, i128::from(live))?).ok()?;
    let mut closed = Closed { live, unpriced, crc: u32::try_from(int_in(d.get("bincrc"), 0, i128::from(u32::MAX))?).ok()?, ..Closed::default() };
    for row in rows.chunks_exact(ROW) {
        let (h, c, r) = (row.get(..8)?, row.get(8..16)?, row.get(16..)?);
        closed.hashes.push(u64::from_le_bytes(h.try_into().ok()?));
        closed.costs.push(f64::from_le_bytes(c.try_into().ok()?));
        closed.recs.push(f64::from_le_bytes(r.try_into().ok()?));
    }
    let Some(Value::Arr(items)) = d.get("tail") else { return None };
    let mut tail: Vec<(Option<Text>, Req)> = Vec::with_capacity(items.len());
    let mut seen_keys: HashSet<Option<Text>> = HashSet::new();
    let tok = |k: &str, e: &Value| int_in(e.get(k), -(1 << 62), 1 << 62);
    for it in items {
        let Value::Arr(pair) = it else { return None };
        let (k, e) = (pair.first()?, pair.get(1)?);
        let key = opt_t(Some(k))?;
        if !seen_keys.insert(key.clone()) {
            return None;
        }
        let Some(Value::Arr(bl)) = e.get("blocks") else { return None };
        let mut blocks = HashSet::new();
        for b in bl {
            let Value::Str(t) = b else { return None };
            blocks.insert(t.clone());
        }
        let Some(Value::Bool(fast)) = e.get("fast") else { return None };
        let req = Req { model: opt_t(e.get("model"))?, fast: *fast, blocks, inp: tok("in", e)?, out: tok("out", e)?, cr: tok("cr", e)?, cw: tok("cw", e)?, cw5: tok("cw5", e)?, cw1: tok("cw1", e)? };
        tail.push((key, req));
    }
    let Some(Value::Arr(rs)) = d.get("raises") else { return None };
    let mut raises = Vec::with_capacity(rs.len());
    for r in rs {
        let n_at = usize::try_from(int_in(r.get("n"), 0, i128::try_from(n + tail.len()).ok()?)?).ok()?;
        raises.push(Raise { x: opt_f(r.get("x"))?, t: opt_f(r.get("t"))?, ts: opt_f(r.get("ts"))?, n: n_at, usd_at: Num::I0 });
    }
    let tailcrc = u32::try_from(int_in(d.get("tailcrc"), 0, i128::from(u32::MAX))?).ok()?;
    let brief = opt_t(d.get("brief"))?;
    Some(Saved { off: num_u64(d.get("off"))?, dev: num_u64(d.get("dev"))?, ino: num_u64(d.get("ino"))?, tailcrc, brief, closed, tail, raises })
}

/// Appends the rows of the requests just closed to the `.bin` (past what the `.json` named, which a crash may have left longer), then replaces the `.json`.
fn save_resume(root: &str, aid: &str, r: &Resume) -> R<()> {
    use std::io::{Seek, SeekFrom, Write};
    let mut fh = plain_open(&scan_path(root, aid, "bin")?, true, true)?;
    fh.seek(SeekFrom::Start((r.base * ROW) as u64))?;
    fh.write_all(&r.rows)?;
    let end = fh.stream_position()?;
    fh.set_len(end)?;
    let path = scan_path(root, aid, "json")?;
    let tmp = PathBuf::from(format!("{}.{}.tmp", path.to_string_lossy(), std::process::id()));
    let _ = std::fs::remove_file(&tmp);
    let mut o = std::fs::OpenOptions::new();
    o.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        o.custom_flags(OPEN_SAFE & !0x0004 & !0o4000);
    }
    o.open(&tmp)?.write_all(dump_resume(r).as_bytes())?;
    std::fs::rename(&tmp, &path)?;
    Ok(())
}

/// `scan` of an agent's transcript that reads only what the file gained since the last call (the caller holds the agent's lock). A transcript under `min` bytes is read whole.
/// A resume file that is not a regular file (a symlink, a FIFO) is refused: the transcript is read whole and nothing is written.
fn scan_agent(root: &str, aid: &str, path: &str, min: u64) -> R<Option<Seen>> {
    let Ok(meta) = std::fs::metadata(path) else {
        return Ok(None);
    };
    if !(plain_file(&scan_path(root, aid, "json")?) && plain_file(&scan_path(root, aid, "bin")?)) {
        return scan(path);
    }
    let prev = load_resume(root, aid)?;
    if prev.is_none() && meta.len() < min {
        return scan(path);
    }
    let prev_off = prev.as_ref().map(|p| p.off);
    let Some((seen, resume)) = scan_resume(path, prev)? else {
        return Ok(None);
    };
    if resume.fresh || prev_off != Some(resume.off) {
        let _ = save_resume(root, aid, &resume);
    }
    Ok(Some(seen))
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

// ---- the lead's hand-off notice (`handoff_notice` in budget.py) ----

const HANDOFF_TAIL: u64 = 1 << 20;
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

/// The main thread's latest context size (`context_tokens` in budget.py); `Err` for what Python lets propagate (a recursion error), which silences the hook.
fn context_tokens(path: &str) -> R<Option<i128>> {
    use std::io::{Read, Seek, SeekFrom};
    let Ok(mut f) = File::open(path) else {
        return Ok(None);
    };
    let Ok(size) = f.metadata().map(|m| m.len()) else {
        return Ok(None);
    };
    let start = size.saturating_sub(HANDOFF_TAIL);
    let mut data = Vec::new();
    if f.seek(SeekFrom::Start(start)).is_err() || f.read_to_end(&mut data).is_err() {
        return Ok(None);
    }
    if start > 0 {
        data = data.iter().position(|b| *b == b'\n').map_or_else(Vec::new, |i| data[i + 1..].to_vec());
    }
    for line in data.split(|b| *b == b'\n').rev() {
        if !line.windows(7).any(|w| w == b"\"usage\"") {
            continue;
        }
        let rec = match json::loads(&String::from_utf8_lossy(line)) {
            Ok(v) => v,
            Err(text::Fault::Recursion) => return Err(Stop::Silent),
            Err(_) => continue,
        };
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
            return Ok(Some(total));
        }
    }
    Ok(None)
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
    let Some(used) = context_tokens(&path_text(tp)?)? else {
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
            let ps = path_text(p)?;
            if std::path::Path::new(&ps).exists() {
                scan_agent(root, aid, &ps, SCAN_MIN)?
            } else {
                None
            }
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
                raises_done: seen.as_ref().map_or(0, |s| s.raises.len() as i64),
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
    let new_from = usize::try_from(st.raises_done).unwrap_or(0).min(seen.raises.len());
    let changed = new_from < seen.raises.len();
    for r in &seen.raises[new_from..] {
        let used_at = r.usd_at.sub(st.base);
        let mins_at = active_at(&st, r.ts, now) / 60.0;
        let before = (st.b, st.t);
        if let Some(x) = r.x {
            st.b = st.b.max(used_at.f()) + x;
        }
        if let Some(x) = r.t {
            st.t = st.t.max(mins_at) + x;
        }
        let mut rec = base_log.clone();
        rec.set("event", J::S("raise".into())).set("add_usd", r.x.map_or(J::Null, J::F)).set("add_min", r.t.map_or(J::Null, J::F));
        rec.set("B_before", J::F(before.0)).set("T_before", J::F(before.1)).set("B", J::F(round(st.b, 6))).set("T", J::F(round(st.t, 6)));
        rec.set("used_at", J::N(used_at.round(6))).set("minutes_at", J::F(round(mins_at, 4)));
        log_line(root, &rec)?;
    }
    st.raises_done = seen.raises.len() as i64;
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

    #[test]
    fn context_size_is_the_last_lead_record_within_the_tail() {
        let rec = |cr: i64, extra: &str| format!("{{{extra}\"type\": \"assistant\", \"message\": {{\"model\": \"m\", \"usage\": {{\"input_tokens\": 2, \"cache_read_input_tokens\": {cr}}}}}}}\n");
        let filler = format!("{{\"type\": \"user\", \"message\": \"{}\"}}\n", "x".repeat(1000));
        let path = std::env::temp_dir().join(format!("mf-ctx-{}.jsonl", std::process::id()));
        let tokens = |body: String| {
            std::fs::write(&path, body).unwrap();
            context_tokens(path.to_str().unwrap()).unwrap()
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

    fn same(a: &Seen, b: &Seen, label: &str) {
        assert_eq!((a.usd.f().to_bits(), a.usd_recorded.f().to_bits(), a.requests, a.unpriced, &a.brief), (b.usd.f().to_bits(), b.usd_recorded.f().to_bits(), b.requests, b.unpriced, &b.brief), "{label}");
        assert_eq!(a.raises.len(), b.raises.len(), "{label}");
        for (x, y) in a.raises.iter().zip(&b.raises) {
            assert_eq!((x.x, x.t, x.ts, x.n, x.usd_at.f().to_bits()), (y.x, y.t, y.ts, y.n, y.usd_at.f().to_bits()), "{label}");
        }
    }

    #[test]
    fn a_transcript_read_in_pieces_gives_what_a_cold_read_gives_and_reads_only_the_new_bytes() {
        let dir = std::env::temp_dir().join(format!("mf-scan-{}", std::process::id()));
        std::fs::create_dir_all(dir.join("__instrumenta__")).unwrap();
        let (root, f) = (dir.to_str().unwrap().to_string(), dir.join("t.jsonl"));
        let fp = f.to_str().unwrap().to_string();
        let (_guard, aid) = ((), "a1");
        let append = |data: &str| {
            use std::io::Write;
            std::fs::OpenOptions::new().append(true).create(true).open(&f).unwrap().write_all(data.as_bytes()).unwrap();
        };
        let call = |label: &str| {
            let got = scan_agent(&root, aid, &fp, 0).unwrap().unwrap();
            same(&got, &scan(&fp).unwrap().unwrap(), label);
            got
        };
        let next = || {
            let prev = load_resume(&root, aid).unwrap();
            let off = prev.as_ref().map(|p| p.off);
            let (_, r) = scan_resume(&fp, prev).unwrap().unwrap();
            (r.read, std::fs::metadata(&f).unwrap().len(), off)
        };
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
        let got = call("second half of the request");
        assert_eq!(got.raises.len(), 1);
        let one = asst("q203", 3, 0);
        append(&one);
        let (read, size, _) = next();
        assert!(read == one.len() as u64 && size > 100_000, "one appended line: {read} of {size} bytes");
        call("one more line");
        append(&asst("q3", 1, 10));
        call("an old request again: a cold read");
        assert_eq!(next().2, Some(next().1));
        // the file shrinks
        std::fs::write(&f, asst("z", 5, 0)).unwrap();
        assert_eq!(next().0, next().1, "shrunk: read whole");
        call("shrunk");
        // replaced by a longer file
        let new = dir.join("new.jsonl");
        std::fs::write(&new, asst("w", 5, 0).repeat(3) + &asst("v", 5, 0)).unwrap();
        std::fs::rename(&new, &f).unwrap();
        assert_eq!(next().0, next().1, "replaced: read whole");
        call("replaced");
        // the byte before the point is not a newline
        let off = load_resume(&root, aid).unwrap().unwrap().off;
        let mut bytes = std::fs::read(&f).unwrap();
        bytes[usize::try_from(off).unwrap() - 1] = b' ';
        std::fs::write(&f, bytes).unwrap();
        assert_eq!(next().0, next().1, "no newline before the point: read whole");
        call("not a newline");
        // no state, and another format
        std::fs::remove_file(scan_path(&root, aid, "json").unwrap()).unwrap();
        assert!(load_resume(&root, aid).unwrap().is_none());
        call("no state");
        std::fs::write(scan_path(&root, aid, "json").unwrap(), "{\"v\": 0}").unwrap();
        assert!(load_resume(&root, aid).unwrap().is_none());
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
        // a resume file of the wrong type or range is a cold read
        let good = std::fs::read_to_string(scan_path(&root, aid, "json").unwrap()).unwrap();
        let first_tail = good.find("\"tail\": [[").map(|i| i + 10);
        assert!(first_tail.is_some(), "{good}");
        let edits: Vec<(&str, String)> = vec![
            ("off", edit(&good, "\"off\": ", "-5")),
            ("off str", edit(&good, "\"off\": ", "\"3\"")),
            ("nclosed float", edit(&good, "\"nclosed\": ", "1e30")),
            ("nclosed big", edit(&good, "\"nclosed\": ", "1000000000000000000000000000000")),
            ("live", edit(&good, "\"live\": ", "-991")),
            ("brief", edit(&good, "\"brief\": ", "5")),
            ("in", edit(&good, "\"in\": ", "\"x\"")),
            ("fast", edit(&good, "\"fast\": ", "1")),
            ("model", good.replacen("\"model\"", "\"modal\"", 1)),
            ("tailcrc", edit(&good, "\"tailcrc\": ", "1")),
            ("bincrc", edit(&good, "\"bincrc\": ", "1")),
        ];
        for (label, text) in edits {
            assert_ne!(text, good, "{label}: the edit changed nothing");
            std::fs::write(scan_path(&root, aid, "json").unwrap(), &text).unwrap();
            if label != "tailcrc" {
                assert!(load_resume(&root, aid).unwrap().is_none(), "{label}");
            }
            call(label);
            assert!(load_resume(&root, aid).unwrap().is_some(), "{label}: saved again");
        }
        // a .bin zeroed at the same length is not trusted
        let bin = scan_path(&root, aid, "bin").unwrap();
        let n = std::fs::metadata(&bin).unwrap().len();
        std::fs::write(&bin, vec![0u8; usize::try_from(n).unwrap()]).unwrap();
        assert!(n > 0 && load_resume(&root, aid).unwrap().is_none());
        call("a zeroed .bin");
        // a symlink or a FIFO in place of a resume file is refused: no write through it, no wait (Unix: symlinks and FIFOs need it)
        #[cfg(unix)]
        {
            let target = dir.join("target");
            std::fs::write(&target, "keep").unwrap();
            for ext in ["bin", "json"] {
                let path = scan_path(&root, aid, ext).unwrap();
                std::fs::remove_file(&path).unwrap();
                std::os::unix::fs::symlink(&target, &path).unwrap();
                call(ext);
                assert_eq!(std::fs::read_to_string(&target).unwrap(), "keep", "{ext}");
                assert!(std::fs::symlink_metadata(&path).unwrap().file_type().is_symlink());
                std::fs::remove_file(&path).unwrap();
                assert!(std::process::Command::new("mkfifo").arg(&path).status().unwrap().success());
                call(ext);
                std::fs::remove_file(&path).unwrap();
                call(ext);
            }
        }
        // a line that is not JSON is skipped, a lone CR ends a line, a last line without a newline waits
        let (a, b, c) = (asst("c1", 10, 0), asst("c2", 10, 0), asst("c3", 5, 0));
        std::fs::write(&f, format!("{}\rnot json\n{b}{}", a.trim_end(), &c[..40])).unwrap();
        assert_eq!(call("lines that do not parse").requests, 2);
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
