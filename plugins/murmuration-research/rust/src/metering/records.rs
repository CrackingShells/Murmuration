//! The record file of an agent (`<agent>.jsonl`): one line that says whose it is and where its first call was sent, then a line per request with its tokens, time, endpoint and model, and no price.
//! It outlives the transcript: a line is only appended, and a read from the start of the transcript replaces the file with one that keeps every request it held.
//! A request written again (it grew after a stop) has two lines; the last one counts.

use super::resume::{crc32, Files, Resume};
use super::transcript::{estimate, Req};
use super::Agent;
use crate::json::{self, dumped, obj, str_of, Value};
use crate::platform::{names, plain_open, replace};
use crate::text::{self, text, Text};
use std::collections::{BTreeMap, HashMap};
use std::io::{self, Read, Seek, SeekFrom, Write};
use std::path::Path;

const RECORD_FORMAT: i64 = 1;
const ENDPOINTS: &str = "endpoints";

/// The record files of a store's harness folder, by agent: the sessions that record each. And how many entries of the usage folder are skipped, being a symlink or no folder.
pub(crate) fn record_files(harness: &Path) -> (BTreeMap<String, Vec<String>>, u32) {
    let usage = harness.join("usage");
    let (mut files, mut skipped): (BTreeMap<String, Vec<String>>, u32) = (BTreeMap::new(), 0);
    for session in names(&usage) {
        let dir = usage.join(&session);
        if !dir.symlink_metadata().is_ok_and(|m| m.is_dir()) {
            // a hidden file is the system's, no session
            skipped += u32::from(!session.starts_with('.'));
            continue;
        }
        for name in names(&dir) {
            if let Some(aid) = name.strip_suffix(".jsonl") {
                files.entry(aid.to_string()).or_default().push(session.clone());
            }
        }
    }
    (files, skipped)
}

/// The endpoints a session's main thread was seen to use: `usage/<session>/endpoints`, which is no agent's record file. A line `{"ts", "endpoint"}`
/// is added at the first tool batch and at each later one that finds another endpoint, so a batch that finds the noted one only reads it.
pub(super) fn note_endpoint(harness: &Path, session: &str, endpoint: Option<&str>, now: f64) -> io::Result<()> {
    let dir = harness.join("usage").join(session);
    let path = dir.join(ENDPOINTS);
    let mut old = String::new();
    match plain_open(&path, false, false) {
        Ok(mut f) => f.read_to_string(&mut old)?,
        Err(e) if e.kind() == io::ErrorKind::NotFound => 0,
        Err(e) => return Err(e),
    };
    let named = endpoint.map_or(Value::Null, |e| Value::Str(text(e)));
    let noted = old.lines().rev().find_map(|l| json::loads(l).ok());
    if noted.is_some_and(|l| host_of(&l).as_deref() == endpoint) {
        return Ok(());
    }
    std::fs::create_dir_all(&dir)?;
    let mut f = plain_open(&path, true, true)?;
    f.seek(SeekFrom::End(0))?;
    f.write_all(line_of(vec![("ts", Value::Float(now)), ("endpoint", named)]).as_bytes())
}

/// The notes of the main thread's endpoint, in the order written: when, and the host name when it could be told.
pub(super) fn noted_endpoints(harness: &Path, session: &str) -> Vec<(f64, Option<String>)> {
    let mut noted = String::new();
    let read = plain_open(&harness.join("usage").join(session).join(ENDPOINTS), false, false).and_then(|mut f| f.read_to_string(&mut noted));
    let lines = read.is_ok().then_some(noted.as_str()).into_iter().flat_map(str::lines).filter_map(|l| json::loads(l).ok());
    let note = |l: Value| match l.get("ts") {
        Some(Value::Float(ts)) => Some((*ts, host_of(&l))),
        _ => None,
    };
    lines.filter_map(note).collect()
}

/// The parent `.meta.json` beside the transcript names: an agent's id, `main` for one the main thread started, nothing when it cannot be told.
fn parent(transcript: &str) -> Value {
    let meta = format!("{}.meta.json", transcript.strip_suffix(".jsonl").unwrap_or(transcript));
    let Some(meta) = std::fs::read_to_string(meta).ok().and_then(|s| json::loads(&s).ok()) else {
        return Value::Null;
    };
    match meta.get("parentAgentId") {
        Some(Value::Str(t)) => Value::Str(t.clone()),
        _ if matches!(meta.get("spawnDepth"), Some(Value::Int(d)) if d == "1") => Value::Str(text("main")),
        _ => Value::Null,
    }
}

fn line_of(items: Vec<(&str, Value)>) -> String {
    dumped(&obj(items)) + "\n"
}

fn header(agent: &Agent, session: &str, endpoint: Option<&str>) -> String {
    let s = |x: &str| Value::Str(text(x));
    line_of(vec![("v", Value::Int(RECORD_FORMAT.to_string())), ("host", s("claude-code")), ("session", s(session)), ("agent", s(agent.id)), ("parent", parent(agent.transcript)), ("transcript", s(agent.transcript)), ("endpoint", endpoint.map_or(Value::Null, s))])
}

fn record(key: &Option<Text>, r: &Req, kind: &str) -> String {
    let int = |n: i128| Value::Int(n.to_string());
    let opt = |t: Option<Text>| t.map_or(Value::Null, Value::Str);
    let unsplit = r.cw - r.cw5 - r.cw1;
    line_of(vec![
        ("v", int(RECORD_FORMAT.into())),
        ("request", opt(key.clone())),
        ("ts", r.ts.map_or(Value::Null, Value::Float)),
        ("endpoint", opt(r.endpoint.as_deref().map(text))),
        ("model", opt(r.model.clone())),
        ("kind", Value::Str(text(kind))),
        ("input", int(r.inp)),
        ("cache_read", int(r.cr)),
        ("cache_write_5m", int(r.cw5)),
        ("cache_write_1h", int(r.cw1)),
        ("cache_write_unsplit", if unsplit > 0 { int(unsplit) } else { Value::Null }),
        ("output", int(r.out)),
        ("output_estimate", estimate(r).map_or(Value::Null, int)),
        ("speed", opt(r.fast.then(|| text("fast")))),
    ])
}

/// Makes the record file with its first line, when the agent has none yet.
pub(super) fn create(files: &Files, agent: &Agent, session: &str, endpoint: Option<&str>) -> io::Result<()> {
    std::fs::create_dir_all(&files.dir)?;
    replace(&files.records, header(agent, session, endpoint).as_bytes())
}

/// A request of this read: its key, itself, its kind, and whether it is to be recorded now.
type Item<'a> = (&'a Option<Text>, &'a mut Req, &'static str, bool);

/// Writes the requests this read closes, at a stop the open ones too, and the answered compaction calls; says whether it wrote.
pub(super) fn write(files: &Files, agent: &Agent, session: &str, r: &mut Resume, stop: bool) -> io::Result<bool> {
    let upto = if stop { r.tail.len() } else { r.leave };
    let turns = r.tail.iter_mut().enumerate().map(|(i, (k, q))| (&*k, q, "turn", i < upto));
    let mut items: Vec<Item> = turns.chain(r.calls.done.iter_mut().map(|(k, q)| (&*k, q, "compaction", true))).collect();
    if r.fresh {
        return rebuild(files, agent, session, &mut r.reclen, &mut items);
    }
    let mut out = String::new();
    for (key, req, kind, due) in &mut items {
        // a call that was read again holds no mark: one that does is recorded as it is
        if !*due || !req.counts() || (*kind == "compaction" && req.written.is_some()) {
            continue;
        }
        let line = record(key, req, kind);
        let mark = crc32(line.as_bytes());
        if req.written != Some(mark) {
            req.written = Some(mark);
            out += &line;
        }
    }
    if out.is_empty() {
        return Ok(false);
    }
    let mut f = plain_open(&files.records, true, false)?;
    f.seek(SeekFrom::End(0))?;
    f.write_all(out.as_bytes())?;
    r.reclen += out.len() as u64;
    Ok(true)
}

/// The last line of each request, with what it says, in the order the requests first appear.
type Latest<'a> = (Vec<Option<Text>>, HashMap<Option<Text>, (&'a str, Value)>);

fn latest<'a>(lines: impl Iterator<Item = &'a str>) -> Latest<'a> {
    let mut order: Vec<Option<Text>> = Vec::new();
    let mut kept = HashMap::new();
    for line in lines {
        let Ok(rec) = json::loads(line) else { continue };
        let key = match rec.get("request") {
            Some(Value::Str(t)) => Some(t.clone()),
            Some(Value::Null) => None,
            _ => continue,
        };
        if kept.insert(key.clone(), (line, rec)).is_none() {
            order.push(key);
        }
    }
    (order, kept)
}

fn host_of(rec: &Value) -> Option<String> {
    str_of(rec.get("endpoint")).map(|t| text::string(&t))
}

pub(super) type Recorded = (Option<String>, Vec<(Option<Text>, Req)>, Option<String>);

/// What a record file holds: the agent's transcript, its requests (the output tokens being the ones charged), and the endpoint of the line written last that names one.
/// A line without its newline is still being written and is left out.
pub(super) fn read(file: &[u8]) -> Recorded {
    let file = String::from_utf8_lossy(file);
    let mut lines = file.split_inclusive('\n').filter(|l| l.ends_with('\n'));
    let transcript = lines.next().and_then(|l| json::loads(l).ok()).and_then(|h| str_of(h.get("transcript"))).map(|t| text::string(&t));
    let endpoint = file.rsplit('\n').filter_map(|l| json::loads(l).ok()).find_map(|rec| host_of(&rec));
    let (order, mut kept) = latest(lines);
    let requests = order.into_iter().filter_map(|key| {
        let (_, rec) = kept.remove(&key)?;
        let n = |k: &str| match rec.get(k) {
            Some(Value::Int(s)) => s.parse::<i128>().unwrap_or(0),
            _ => 0,
        };
        let text_of = |k: &str| str_of(rec.get(k));
        let ts = match rec.get("ts") {
            Some(Value::Float(t)) => Some(*t),
            _ => None,
        };
        let (cw5, cw1) = (n("cache_write_5m"), n("cache_write_1h"));
        let req = Req { ts, endpoint: host_of(&rec), model: text_of("model"), fast: text_of("speed").is_some_and(|s| text::eq(&s, "fast")), inp: n("input"), out: n("output").max(n("output_estimate")),
                        cr: n("cache_read"), cw: cw5 + cw1 + n("cache_write_unsplit"), cw5, cw1, call: text_of("kind").is_some_and(|s| text::eq(&s, "compaction")), ..Req::default() };
        Some((key, req))
    });
    (transcript, requests.collect(), endpoint)
}

/// After a read from the start: the old file's requests, each as the transcript now gives it when it still holds it (at the endpoint first noted), then the new ones.
/// A request the transcript no longer holds stays as it was. One it still holds in part (cut in the middle of its lines) is written with what is left, and that line counts.
fn rebuild(files: &Files, agent: &Agent, session: &str, reclen: &mut u64, items: &mut [Item]) -> io::Result<bool> {
    let mut old = Vec::new();
    plain_open(&files.records, false, false)?.read_to_end(&mut old)?;
    let old = String::from_utf8_lossy(&old);
    let mut lines = old.split_inclusive('\n').filter(|l| l.ends_with('\n'));
    // the first line stays while it names the transcript read (a start only derives the path, and a later event can name another) and no parent is found that it lacks (the host writes `.meta.json` after the start)
    let named = |h: &Value| !matches!(h.get("parent"), None | Some(Value::Null)) || matches!(parent(agent.transcript), Value::Null);
    let first = lines.next().and_then(|l| json::loads(l).ok().filter(|h| h.get("agent").is_some()).map(|h| (l, h)));
    let mut out = match first {
        Some((line, h)) if str_of(h.get("transcript")).is_some_and(|t| text::eq(&t, agent.transcript)) && named(&h) => line.to_string(),
        first => header(agent, session, first.and_then(|(_, h)| host_of(&h)).as_deref()),
    };
    let (order, kept) = latest(lines);
    let at: HashMap<Option<Text>, usize> = items.iter().enumerate().map(|(i, item)| (item.0.clone(), i)).collect();
    let mut done = vec![false; items.len()];
    for key in &order {
        let Some((line, rec)) = kept.get(key) else { continue };
        match at.get(key) {
            // INDEX: `at` holds positions of `items`, which `done` matches
            Some(&i) if items[i].1.counts() => {
                let (_, req, kind, _) = &mut items[i];
                req.endpoint = host_of(rec);
                let new = record(key, req, kind);
                req.written = Some(crc32(new.as_bytes()));
                out += &new;
                done[i] = true;
            }
            _ => out += line,
        }
    }
    for ((key, req, kind, due), done) in items.iter_mut().zip(done) {
        if !done && *due && req.counts() {
            let new = record(key, req, kind);
            req.written = Some(crc32(new.as_bytes()));
            out += &new;
        }
    }
    *reclen = out.len() as u64;
    if out.as_str() == old {
        return Ok(false);
    }
    replace(&files.records, out.as_bytes())?;
    Ok(true)
}

#[cfg(test)]
mod tests {
    use super::note_endpoint;

    #[test]
    fn the_endpoint_of_a_main_thread_is_noted_when_it_changes_and_only_then() {
        let dir = std::env::temp_dir().join(format!("mf-endpoints-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        for (now, endpoint) in [Some("a"), Some("a"), Some("b"), None, None, Some("a")].into_iter().enumerate() {
            note_endpoint(&dir, "s", endpoint, now as f64).unwrap(); // CAST: a few
        }
        let noted = std::fs::read_to_string(dir.join("usage").join("s").join("endpoints")).unwrap();
        let want = [("0.0", "\"a\""), ("2.0", "\"b\""), ("3.0", "null"), ("5.0", "\"a\"")].map(|(t, e)| format!("{{\"ts\": {t}, \"endpoint\": {e}}}\n"));
        assert_eq!(noted, want.concat());
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
