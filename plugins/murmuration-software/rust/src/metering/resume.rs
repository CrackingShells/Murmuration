//! The resume point of an agent's transcript (`<agent>.resume` and `<agent>.rows`, beside its record file): where the last read ended and what it had accumulated.
//! It can be lost or damaged at no cost: the transcript is then read from its start.

use super::transcript::{Calls, Req};
use super::{Picked, Skipped};
use crate::json::{self, dumped, obj, Value};
use crate::platform::{plain_open, replace};
use crate::text::{self, text, Text};
use std::collections::HashSet;
use std::path::{Path, PathBuf};

/// Format of the saved resume point.
const SCAN_FORMAT: i64 = 5;
/// The last requests stay open (whole, with a hash of each content block): a streamed request spans a few records; a later record of a closed one means a cold read.
pub(super) const SCAN_KEEP: usize = 8;

/// The bytes before the offset that must be as they were. The host only appends to a transcript; a rewrite in
/// place (same inode) is caught when it touches these bytes, and not before them.
pub(super) const SCAN_WINDOW: usize = 4096;
/// Bytes of a closed request in `.rows`: ten little-endian words (key hash, time, the six token counts, characters of content, model and endpoint numbers with the fast bit).
pub(super) const ROW: usize = 80;
/// The time word of a request without one.
const NO_TIME: u64 = u64::MAX;

/// The closed requests of a transcript, in order.
#[derive(Default)]
pub(super) struct Closed {
    /// the key hash of each, and the request without its content blocks
    pub(super) rows: Vec<(u64, Req)>,
    /// the model names and endpoint hosts the rows number, from 1
    models: Vec<Text>,
    endpoints: Vec<String>,
    /// crc32 of the `.rows` bytes
    crc: u32,
}

/// A final record (`cost-state`) of Claude Code: what a session had cost when a run of it ended.
#[derive(Clone)]
pub(super) struct Final {
    /// the session it names, which need not be that of the file holding it
    pub(super) session: Text,
    /// when each of the session's final records was written, in order: the time of the last timed line before it, as a record has none
    pub(super) ends: Vec<f64>,
    /// Claude Code's own figure, at public prices
    pub(super) usd: f64,
    /// Claude Code says that its figure leaves out a model it has no price for
    pub(super) unknown: bool,
    /// input, output, cache read, cache write 5 minutes and 1 hour, over all its models
    pub(super) tokens: [i128; 5],
    /// the record says how long each model's cache writes last; where it does not, the two counts of writes are only a sum
    pub(super) split: bool,
}

/// What transcripts say of sessions, beside their requests.
#[derive(Clone, Default)]
pub(crate) struct Facts {
    /// the last final record of each session there is one of
    pub(super) finals: Vec<Final>,
    /// the usage records of a session's transcript that name another session: copies, which a fork holds
    pub(super) copied: u64,
}

impl Facts {
    /// A transcript of a fork holds more copies than the one it was forked from.
    pub(crate) fn copied(&self) -> u64 {
        self.copied
    }

    pub(crate) fn has_final(&self, session: &str) -> bool {
        self.finals.iter().any(|f| text::eq(&f.session, session))
    }

    /// Takes in a final record: of two of a session, the later one counts.
    pub(super) fn record(&mut self, mut new: Final) {
        if let Some(i) = self.finals.iter().position(|f| f.session == new.session) {
            let mut old = self.finals.swap_remove(i);
            // a total never falls, so it decides between records of one time
            let later = (new.ends.last(), new.usd) >= (old.ends.last(), old.usd);
            let mut ends = std::mem::take(&mut old.ends);
            ends.append(&mut new.ends);
            ends.sort_by(f64::total_cmp);
            ends.dedup();
            new = Final { ends, ..if later { new } else { old } };
        }
        self.finals.push(new);
    }

    /// Takes in the final records of another transcript.
    pub(crate) fn merge(&mut self, other: Self) {
        other.finals.into_iter().for_each(|f| self.record(f));
    }
}

/// A resume point as it was saved.
pub(super) struct Saved {
    pub(super) off: u64,
    pub(super) dev: u64,
    pub(super) ino: u64,
    pub(super) tailcrc: u32,
    /// the time of the last timed line read
    pub(super) ts: Option<f64>,
    pub(super) brief: Option<Text>,
    pub(super) closed: Closed,
    /// the open requests
    pub(super) tail: Vec<(Option<Text>, Req)>,
    pub(super) picked: Vec<Picked>,
    pub(super) skipped: Skipped,
    pub(super) calls: Calls,
    pub(super) facts: Facts,
    /// length of the record file
    pub(super) reclen: u64,
}

/// Where a read of the transcript ended and what it has accumulated.
pub(super) struct Resume {
    pub(super) off: u64,
    pub(super) dev: u64,
    pub(super) ino: u64,
    pub(super) tailcrc: u32,
    /// read from the start (no resume point, or one that did not fit)
    pub(super) fresh: bool,
    pub(super) ts: Option<f64>,
    pub(super) brief: Option<Text>,
    /// the requests closed before this read
    pub(super) closed: Closed,
    /// the requests that were open or are new; the first `leave` of them close now
    pub(super) tail: Vec<(Option<Text>, Req)>,
    pub(super) leave: usize,
    pub(super) picked: Vec<Picked>,
    pub(super) skipped: Skipped,
    pub(super) calls: Calls,
    pub(super) facts: Facts,
    pub(super) reclen: u64,
    /// bytes this read took from the file (not saved)
    #[cfg_attr(not(test), allow(dead_code))]
    pub(super) read: u64,
}

/// The bytes that stand for a request key in its hash: `0` for none, else `1` and the UTF-8 (a lone surrogate as three bytes).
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
pub(super) fn crc32_from(prev: u32, data: &[u8]) -> u32 {
    let mut c = !prev;
    for &b in data {
        // INDEX: the index is masked to 8 bits
        c = CRC_TABLE[usize::from((c as u8) ^ b)] ^ (c >> 8); // CAST: the low byte
    }
    !c
}

pub(super) fn crc32(data: &[u8]) -> u32 {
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

/// 64 bits for a request key: crc32 and adler32 of its bytes. A clash costs a cold read, nothing else.
pub(super) fn key_hash(key: &Option<Text>) -> u64 {
    let raw = key_bytes(key);
    u64::from(adler32(&raw)) << 32 | u64::from(crc32(&raw))
}

#[cfg(unix)]
pub(super) fn identity(m: &std::fs::Metadata) -> (u64, u64) {
    use std::os::unix::fs::MetadataExt;
    (m.dev(), m.ino())
}

#[cfg(not(unix))]
pub(super) fn identity(_: &std::fs::Metadata) -> (u64, u64) {
    (0, 0)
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

fn vs(s: Option<&str>) -> Value {
    s.map_or(Value::Null, |s| Value::Str(text(s)))
}

/// A request kept whole, as `[key, {..}]`.
fn entry((k, q): &(Option<Text>, Req)) -> Value {
    let mut blocks: Vec<u64> = q.blocks.iter().copied().collect();
    blocks.sort();
    let e = obj(vec![
        ("ts", vo(q.ts)),
        ("endpoint", vs(q.endpoint.as_deref())),
        ("model", vt(&q.model)),
        ("fast", Value::Bool(q.fast)),
        ("blocks", Value::Arr(blocks.into_iter().map(vi).collect())),
        ("chars", vi(q.chars)),
        ("finished", Value::Bool(q.finished)),
        ("in", vi(q.inp)),
        ("out", vi(q.out)),
        ("cr", vi(q.cr)),
        ("cw", vi(q.cw)),
        ("cw5", vi(q.cw5)),
        ("cw1", vi(q.cw1)),
        ("written", q.written.map_or(Value::Null, vi)),
    ]);
    Value::Arr(vec![vt(k), e])
}

fn dump_resume(r: &Resume) -> String {
    let closed = &r.closed;
    let tail: Vec<Value> = r.tail.iter().skip(r.leave).map(entry).collect();
    let open = r.calls.open.iter().map(|(link, model)| Value::Arr(vec![Value::Str(link.clone()), Value::Str(model.clone())]));
    let calls = obj(vec![("off", vi(r.calls.off)), ("open", Value::Arr(open.collect())), ("done", Value::Arr(r.calls.done.iter().map(entry).collect()))]);
    let picked: Vec<Value> = r.picked.iter().map(|p| obj(vec![("text", Value::Str(p.text.clone())), ("ts", vo(p.ts)), ("n", vi(p.n))])).collect();
    let mut body = vec![
        ("v", vi(SCAN_FORMAT)),
        ("off", vi(r.off)),
        ("dev", vi(r.dev)),
        ("ino", vi(r.ino)),
        ("tailcrc", vi(r.tailcrc)),
        ("ts", vo(r.ts)),
        ("brief", vt(&r.brief)),
        ("nclosed", vi(closed.rows.len() + r.leave)), // the rows that close now are only in `.rows`
        ("bincrc", vi(closed.crc)),
        ("models", Value::Arr(closed.models.iter().map(|m| Value::Str(m.clone())).collect())),
        ("endpoints", Value::Arr(closed.endpoints.iter().map(|h| Value::Str(text(h))).collect())),
        ("reclen", vi(r.reclen)),
        ("tail", Value::Arr(tail)),
        ("picked", Value::Arr(picked)),
        ("calls", calls),
        ("skipped", Value::Arr(r.skipped.iter().map(|k| Value::Str(text(k))).collect())),
    ];
    // an agent's transcript says nothing of its session, and its resume point stays as it was
    if r.facts.copied > 0 || !r.facts.finals.is_empty() {
        let last = r.facts.finals.iter().map(|f| {
            let tokens = Value::Arr(f.tokens.iter().map(vi).collect());
            let ends = Value::Arr(f.ends.iter().map(|&t| vf(t)).collect());
            Value::Arr(vec![Value::Str(f.session.clone()), ends, vf(f.usd), Value::Bool(f.unknown), tokens, Value::Bool(f.split)])
        });
        body.push(("facts", obj(vec![("copied", vi(r.facts.copied)), ("finals", Value::Arr(last.collect()))])));
    }
    dumped(&obj(body))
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

/// The files of one agent, under the harness folder's `usage/<session>/`.
pub(super) struct Files {
    pub(super) dir: PathBuf,
    pub(super) records: PathBuf,
    pub(super) resume: PathBuf,
    pub(super) rows: PathBuf,
}

impl Files {
    pub(super) fn new(harness: &Path, session: &str, agent: &str) -> Self {
        let dir = harness.join("usage").join(session);
        let file = |ext: &str| dir.join(format!("{agent}.{ext}"));
        Self { records: file("jsonl"), resume: file("resume"), rows: file("rows"), dir }
    }
}

fn row_of(hash: u64, r: &Req, model: u64, endpoint: u64) -> [u8; ROW] {
    // characters serve the estimate only: a finished request is stored without them, which reads back as charged its count
    let chars = if r.finished { 0 } else { r.chars };
    // CAST: the counts were read as i64, the numbers of a table are far below 2^31
    let words = [hash, r.ts.map_or(NO_TIME, f64::to_bits), r.inp as u64, r.out as u64, r.cr as u64, r.cw as u64, r.cw5 as u64, r.cw1 as u64, chars as u64, model | endpoint << 32 | u64::from(r.fast) << 63];
    let mut row = [0u8; ROW];
    for (to, word) in row.chunks_mut(8).zip(words) {
        to.copy_from_slice(&word.to_le_bytes());
    }
    row
}

/// The number of `x` in `table`, from 1 (0 for none), added when new.
fn number<T: PartialEq + Clone>(table: &mut Vec<T>, x: Option<&T>) -> u64 {
    let Some(x) = x else {
        return 0;
    };
    let i = table.iter().position(|y| y == x).unwrap_or_else(|| {
        table.push(x.clone());
        table.len() - 1
    });
    i as u64 + 1
}

fn closed_of(row: &[u8], closed: &Closed) -> Option<(u64, Req)> {
    let mut words = [0u64; 10];
    for (word, from) in words.iter_mut().zip(row.chunks(8)) {
        *word = u64::from_le_bytes(from.try_into().ok()?);
    }
    let [hash, ts, inp, out, cr, cw, cw5, cw1, chars, packed] = words;
    // CAST: the low and high halves, and counts written from i64
    let (model, endpoint) = (packed as u32 as usize, (packed >> 32) as usize & 0x7FFF_FFFF);
    let count = |w: u64| i128::from(w as i64);
    let req = Req {
        ts: (ts != NO_TIME).then(|| f64::from_bits(ts)),
        model: match model {
            0 => None,
            n => Some(closed.models.get(n - 1)?.clone()),
        },
        endpoint: match endpoint {
            0 => None,
            n => Some(closed.endpoints.get(n - 1)?.clone()),
        },
        fast: packed >> 63 == 1,
        inp: count(inp),
        out: count(out),
        cr: count(cr),
        cw: count(cw),
        cw5: count(cw5),
        cw1: count(cw1),
        chars: usize::try_from(chars).ok()?,
        ..Req::default()
    };
    Some((hash, req))
}

/// The saved resume point of this agent's transcript, or None (missing, refused, malformed, another format).
pub(super) fn load_resume(files: &Files) -> Option<Saved> {
    use std::io::Read;
    let mut bytes = Vec::new();
    plain_open(&files.resume, false, false).ok()?.read_to_end(&mut bytes).ok()?;
    let d = json::loads(&String::from_utf8(bytes).ok()?).ok()?;
    let mut bin = plain_open(&files.rows, false, false).ok()?;
    let size = bin.metadata().ok()?.len();
    // CAST: ROW is 80
    let n = int_in(d.get("nclosed"), 0, i128::from(size / ROW as u64)).and_then(|n| usize::try_from(n).ok())?;
    let mut rows = Vec::with_capacity(n * ROW);
    if bin.by_ref().take((n * ROW) as u64).read_to_end(&mut rows).is_err() || rows.len() != n * ROW {
        return None;
    }
    parse_resume(&d, &rows)
}

fn strings(v: Option<&Value>) -> Option<Vec<Text>> {
    let Some(Value::Arr(items)) = v else {
        return None;
    };
    items.iter().map(|x| if let Value::Str(t) = x { Some(t.clone()) } else { None }).collect()
}

/// The requests of a list of `entry`s, each key once.
fn entries(v: Option<&Value>) -> Option<Vec<(Option<Text>, Req)>> {
    let Some(Value::Arr(items)) = v else { return None };
    let mut out: Vec<(Option<Text>, Req)> = Vec::with_capacity(items.len());
    let mut seen_keys: HashSet<Option<Text>> = HashSet::new();
    let tok = |k: &str, e: &Value| int_in(e.get(k), -(1 << 62), 1 << 62);
    for it in items {
        let Value::Arr(pair) = it else { return None };
        let (k, e) = (pair.first()?, pair.get(1)?);
        let key = opt_t(Some(k))?;
        if !seen_keys.insert(key.clone()) {
            return None;
        }
        let Some(Value::Arr(hashes)) = e.get("blocks") else { return None };
        let blocks: HashSet<u64> = hashes.iter().map(|h| num_u64(Some(h))).collect::<Option<_>>()?;
        let Some(Value::Bool(fast)) = e.get("fast") else { return None };
        let Some(Value::Bool(finished)) = e.get("finished") else { return None };
        let written = match e.get("written") {
            Some(Value::Null) => None,
            v => Some(u32::try_from(int_in(v, 0, i128::from(u32::MAX))?).ok()?),
        };
        let endpoint = opt_t(e.get("endpoint"))?.map(|h| text::string(&h));
        let chars = usize::try_from(num_u64(e.get("chars"))?).ok()?;
        let req = Req { ts: opt_f(e.get("ts"))?, endpoint, model: opt_t(e.get("model"))?, fast: *fast, blocks, chars, finished: *finished, written, inp: tok("in", e)?, out: tok("out", e)?, cr: tok("cr", e)?, cw: tok("cw", e)?, cw5: tok("cw5", e)?, cw1: tok("cw1", e)?, call: false };
        out.push((key, req));
    }
    Some(out)
}

fn parse_facts(d: &Value) -> Option<Facts> {
    let Some(Value::Arr(items)) = d.get("finals") else { return None };
    let last = items.iter().map(|it| {
        let Value::Arr(f) = it else { return None };
        let [Value::Str(session), Value::Arr(ends), usd, Value::Bool(unknown), Value::Arr(tokens), Value::Bool(split)] = f.as_slice() else { return None };
        let ends = ends.iter().map(|t| num_f(Some(t))).collect::<Option<_>>()?;
        let tokens = tokens.iter().map(|n| int_in(Some(n), 0, i128::MAX)).collect::<Option<Vec<_>>>()?;
        Some(Final { session: session.clone(), ends, usd: num_f(Some(usd))?, unknown: *unknown, tokens: tokens.try_into().ok()?, split: *split })
    });
    Some(Facts { finals: last.collect::<Option<_>>()?, copied: num_u64(d.get("copied"))? })
}

fn parse_resume(d: &Value, rows: &[u8]) -> Option<Saved> {
    if int_in(d.get("v"), 0, i128::MAX)? != i128::from(SCAN_FORMAT) {
        return None;
    }
    let crc = crc32(rows);
    if i128::from(crc) != int_in(d.get("bincrc"), 0, i128::from(u32::MAX))? {
        return None;
    }
    let mut closed = Closed { models: strings(d.get("models"))?, endpoints: strings(d.get("endpoints"))?.iter().map(|h| text::string(h)).collect(), crc, rows: Vec::new() };
    for row in rows.chunks(ROW) {
        let shut = closed_of(row, &closed)?;
        closed.rows.push(shut);
    }
    let tail = entries(d.get("tail"))?;
    let calls = d.get("calls")?;
    let Some(Value::Arr(items)) = calls.get("open") else { return None };
    let open = items.iter().map(|it| match strings(Some(it))?.as_slice() {
        [link, model] => Some((link.clone(), model.clone())),
        _ => None,
    });
    let calls = Calls { off: num_u64(calls.get("off"))?, open: open.collect::<Option<_>>()?, done: entries(calls.get("done"))?.into_iter().map(|(key, req)| (key, Req { call: true, ..req })).collect() };
    let Some(Value::Arr(ps)) = d.get("picked") else { return None };
    let mut picked = Vec::with_capacity(ps.len());
    for p in ps {
        let n_at = usize::try_from(int_in(p.get("n"), 0, i128::try_from(closed.rows.len() + tail.len()).ok()?)?).ok()?;
        let Some(Value::Str(text)) = p.get("text") else { return None };
        picked.push(Picked { text: text.clone(), ts: opt_f(p.get("ts"))?, n: n_at });
    }
    let skipped = strings(d.get("skipped"))?.iter().map(|k| text::string(k)).collect();
    let tailcrc = u32::try_from(int_in(d.get("tailcrc"), 0, i128::from(u32::MAX))?).ok()?;
    let brief = opt_t(d.get("brief"))?;
    let facts = d.get("facts").map_or(Some(Facts::default()), parse_facts)?;
    Some(Saved { off: num_u64(d.get("off"))?, dev: num_u64(d.get("dev"))?, ino: num_u64(d.get("ino"))?, tailcrc, ts: opt_f(d.get("ts"))?, brief, closed, tail, picked, skipped, calls, facts, reclen: num_u64(d.get("reclen"))? })
}

/// Appends the rows of the requests just closed to `.rows` (past what `.resume` named, which a crash may have left longer), then replaces `.resume`.
pub(super) fn save_resume(files: &Files, r: &mut Resume) -> std::io::Result<()> {
    use std::io::{Seek, SeekFrom, Write};
    let base = r.closed.rows.len();
    let mut bytes = Vec::with_capacity(r.leave * ROW);
    for (key, q) in r.tail.iter().take(r.leave) {
        let model = number(&mut r.closed.models, q.model.as_ref());
        let endpoint = number(&mut r.closed.endpoints, q.endpoint.as_ref());
        let hash = key_hash(key);
        bytes.extend(row_of(hash, q, model, endpoint));
    }
    r.closed.crc = crc32_from(r.closed.crc, &bytes);
    let mut fh = plain_open(&files.rows, true, true)?;
    fh.seek(SeekFrom::Start((base * ROW) as u64))?;
    fh.write_all(&bytes)?;
    let end = fh.stream_position()?;
    fh.set_len(end)?;
    replace(&files.resume, dump_resume(r).as_bytes())
}
