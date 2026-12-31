//! The resume point of an agent's transcript (`<agent>.scan.json` and `<agent>.scan.bin`): where the last read ended and what it had accumulated.

use super::price::{LONG_HAIKU, PRICES};
use super::transcript::{Req, CHARS_PER_TOKEN};
use super::{Picked, Skipped};
use crate::hook::Num;
use crate::json::{self, Value};
use crate::text::{self, text, Text};
use std::collections::HashSet;
use std::fs::File;
use std::path::{Path, PathBuf};

/// Format of the saved resume point (`<agent>.scan.json` and `<agent>.scan.bin`); the figures of a closed request also depend on `scan_sig`.
const SCAN_FORMAT: i64 = 4;
/// The last requests stay open (whole, with their content blocks): a streamed request spans a few records; a later record of a closed one means a cold read.
pub(super) const SCAN_KEEP: usize = 8;

/// What the figures of a closed request depend on.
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
pub(super) const SCAN_WINDOW: usize = 4096;
/// Bytes of a closed request in the `.bin`: key hash with the live and unpriced bits, cost, recorded cost (little endian).
pub(super) const ROW: usize = 24;

/// The closed requests of a transcript, in order.
#[derive(Default)]
pub(super) struct Closed {
    pub(super) hashes: Vec<u64>,
    pub(super) costs: Vec<f64>,
    pub(super) recs: Vec<f64>,
    pub(super) live: i64,
    pub(super) unpriced: i64,
    /// crc32 of the `.bin` rows
    pub(super) crc: u32,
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
}

/// Where a read of the transcript ended and what it has accumulated.
pub(super) struct Resume {
    pub(super) off: u64,
    pub(super) dev: u64,
    pub(super) ino: u64,
    pub(super) tailcrc: u32,
    pub(super) bincrc: u32,
    /// read from the start (no resume point, or one that did not fit)
    pub(super) fresh: bool,
    pub(super) ts: Option<f64>,
    pub(super) brief: Option<Text>,
    pub(super) nclosed: usize,
    pub(super) live: i64,
    pub(super) unpriced: i64,
    /// the open requests
    pub(super) tail: Vec<(Option<Text>, Req)>,
    pub(super) picked: Vec<Picked>,
    pub(super) skipped: Skipped,
    /// the rows of the requests this read closed, to write at row `base` of the `.bin`
    pub(super) rows: Vec<u8>,
    pub(super) base: usize,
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

/// 64 bits for a request key: crc32 and adler32 of its bytes, the two low bits replaced by the live and unpriced flags. A clash costs a cold read, nothing else.
pub(super) fn key_hash(key: &Option<Text>, live: i64, unpriced: i64) -> u64 {
    let raw = key_bytes(key);
    // CAST: the flags are 0 or 1
    ((u64::from(adler32(&raw)) << 32 | u64::from(crc32(&raw))) & !3) | live as u64 | (unpriced as u64) << 1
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
                ("ts", vo(q.ts)),
                ("endpoint", vs(q.endpoint.as_deref())),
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
    let picked: Vec<Value> = r.picked.iter().map(|p| obj(vec![("text", Value::Str(p.text.clone())), ("ts", vo(p.ts)), ("n", vi(p.n))])).collect();
    let body = obj(vec![
        ("v", vi(SCAN_FORMAT)),
        ("sig", Value::Str(text(&scan_sig()))),
        ("off", vi(r.off)),
        ("dev", vi(r.dev)),
        ("ino", vi(r.ino)),
        ("tailcrc", vi(r.tailcrc)),
        ("ts", vo(r.ts)),
        ("brief", vt(&r.brief)),
        ("nclosed", vi(r.nclosed)),
        ("live", vi(r.live)),
        ("unpriced", vi(r.unpriced)),
        ("bincrc", vi(r.bincrc)),
        ("tail", Value::Arr(tail)),
        ("picked", Value::Arr(picked)),
        ("skipped", Value::Arr(r.skipped.iter().map(|k| Value::Str(text(k))).collect())),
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

pub(super) fn scan_path(dir: &Path, aid: &str, ext: &str) -> PathBuf {
    dir.join(format!("{aid}.scan.{ext}"))
}

/// True when `path` is missing or a regular file: not a symlink, not a FIFO, not a folder.
pub(super) fn plain_file(path: &Path) -> bool {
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
fn plain_open(path: &Path, write: bool, create: bool) -> std::io::Result<File> {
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
pub(super) fn load_resume(dir: &Path, aid: &str) -> Option<Saved> {
    use std::io::Read;
    let Ok(mut fh) = plain_open(&scan_path(dir, aid, "json"), false, false) else {
        return None;
    };
    let mut bytes = Vec::new();
    if fh.read_to_end(&mut bytes).is_err() {
        return None;
    }
    let Ok(s) = String::from_utf8(bytes) else {
        return None;
    };
    let Ok(d) = json::loads(&s) else {
        return None;
    };
    let Ok(mut bin) = plain_open(&scan_path(dir, aid, "bin"), false, false) else {
        return None;
    };
    let Ok(size) = bin.metadata().map(|m| m.len()) else {
        return None;
    };
    // CAST: ROW is 24
    let n = int_in(d.get("nclosed"), 0, i128::from(size / ROW as u64)).and_then(|n| usize::try_from(n).ok())?;
    let mut rows = Vec::with_capacity(n * ROW);
    if bin.by_ref().take((n * ROW) as u64).read_to_end(&mut rows).is_err() || rows.len() != n * ROW {
        return None;
    }
    parse_resume(&d, &rows, n)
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
        let endpoint = opt_t(e.get("endpoint"))?.map(|h| text::string(&h));
        let req = Req { ts: opt_f(e.get("ts"))?, endpoint, model: opt_t(e.get("model"))?, fast: *fast, blocks, inp: tok("in", e)?, out: tok("out", e)?, cr: tok("cr", e)?, cw: tok("cw", e)?, cw5: tok("cw5", e)?, cw1: tok("cw1", e)? };
        tail.push((key, req));
    }
    let Some(Value::Arr(ps)) = d.get("picked") else { return None };
    let mut picked = Vec::with_capacity(ps.len());
    for p in ps {
        let n_at = usize::try_from(int_in(p.get("n"), 0, i128::try_from(n + tail.len()).ok()?)?).ok()?;
        let Some(Value::Str(text)) = p.get("text") else { return None };
        picked.push(Picked { text: text.clone(), ts: opt_f(p.get("ts"))?, n: n_at, usd_before: Num::I0 });
    }
    let Some(Value::Arr(kinds)) = d.get("skipped") else { return None };
    let skipped = kinds.iter().map(|k| if let Value::Str(t) = k { Some(text::string(t)) } else { None }).collect::<Option<Skipped>>()?;
    let tailcrc = u32::try_from(int_in(d.get("tailcrc"), 0, i128::from(u32::MAX))?).ok()?;
    let brief = opt_t(d.get("brief"))?;
    Some(Saved { off: num_u64(d.get("off"))?, dev: num_u64(d.get("dev"))?, ino: num_u64(d.get("ino"))?, tailcrc, ts: opt_f(d.get("ts"))?, brief, closed, tail, picked, skipped })
}

/// Appends the rows of the requests just closed to the `.bin` (past what the `.json` named, which a crash may have left longer), then replaces the `.json`.
pub(super) fn save_resume(dir: &Path, aid: &str, r: &Resume) -> std::io::Result<()> {
    use std::io::{Seek, SeekFrom, Write};
    let mut fh = plain_open(&scan_path(dir, aid, "bin"), true, true)?;
    fh.seek(SeekFrom::Start((r.base * ROW) as u64))?;
    fh.write_all(&r.rows)?;
    let end = fh.stream_position()?;
    fh.set_len(end)?;
    let path = scan_path(dir, aid, "json");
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
