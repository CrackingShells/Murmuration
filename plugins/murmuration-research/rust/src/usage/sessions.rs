//! `murmuration usage --folder`: what the sessions Claude Code ran in some folders cost, as JSON (format 2).
//!
//! A session is listed when the first `cwd` of its transcript is one of the folders or below one. Its figure is Claude Code's final record where that stands for it, else a live count,
//! and `basis` says which; the agent rows are always the live count, as a final total cannot be split. The first folder is the lab: its `.murmuration/prices.json` counts, and the store,
//! when it exists, is where the records of the threads the hook keeps none of are brought up to date. A session's budgeted records are read from the store the hook wrote for it, which
//! another worktree has its own of, and its endpoint notes from the stores of all the folders, as the hook writes them where the session is at the time. Not priced: web search fees, which Claude Code's own figure includes.

use super::{int, money, prices_of, requests_of, spent, string, Lab};
use crate::budget;
use crate::hook::{self, iso_local, make_harness, HARNESS};
use crate::json::{self, dumped, obj, str_of, Value};
use crate::metering::{self, Facts, Kept, Prices, Sum, Whole, MAIN_THREAD};
use crate::platform::{self, names};
use crate::text::{self, text};
use std::cell::Cell;
use std::collections::{hash_map::Entry, BTreeMap, HashMap, HashSet};
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};

/// The lines of a transcript looked through for its folder and its `--agent` setting.
const HEAD_LINES: usize = 300;
/// Claude Code cuts a longer project folder name.
const NAME_PREFIX: usize = 100;

/// Where Claude Code keeps the transcripts.
fn projects() -> Option<PathBuf> {
    let set = std::env::var_os("CLAUDE_CONFIG_DIR").filter(|d| !d.is_empty()).map(PathBuf::from);
    set.or_else(|| platform::home_dir().map(|h| h.join(".claude"))).map(|d| d.join("projects"))
}

/// A path as paths are compared: Windows ignores case and takes either slash.
fn comparable(path: &str) -> PathBuf {
    if platform::OS == platform::Os::Windows {
        PathBuf::from(path.to_lowercase().replace('/', "\\"))
    } else {
        PathBuf::from(path)
    }
}

/// A session of one of the folders, as its first lines and its files give it.
struct Found {
    id: String,
    transcript: PathBuf,
    folder: String,
    cwd: String,
    /// the label of its main thread
    main: String,
    /// when its first prompt was queued: a fork copies the messages of its parent, and queues its own first prompt after the parent did
    queued: Option<i64>,
}

/// The first `cwd` of a transcript, its `--agent` name and the time of its first queued prompt, which in a fork follows all it copied. Nothing when the file cannot be opened.
fn head(transcript: &Path) -> Option<(Option<String>, Option<String>, Option<i64>)> {
    let (mut cwd, mut setting, mut queued) = (None, None, None);
    let file = std::fs::File::open(transcript).ok()?;
    for (at, line) in BufReader::new(file).split(b'\n').map_while(Result::ok).enumerate() {
        if at >= HEAD_LINES && (cwd.is_none() || queued.is_some()) {
            break;
        }
        let line = String::from_utf8_lossy(&line);
        let wanted = at < HEAD_LINES && (cwd.is_none() && line.contains("\"cwd\"") || setting.is_none() && line.contains("\"agent-setting\""));
        if !(wanted || queued.is_none() && line.contains("\"queue-operation\"")) {
            continue;
        }
        let Ok(rec) = json::loads(&line) else { continue };
        let string_of = |key: &str| str_of(rec.get(key)).map(|t| text::string(&t)).filter(|s| !s.is_empty());
        let is = |kind: &str| str_of(rec.get("type")).is_some_and(|t| text::eq(&t, kind));
        cwd = cwd.or_else(|| string_of("cwd"));
        if is("agent-setting") {
            setting = setting.or_else(|| string_of("agentSetting"));
        }
        if is("queue-operation") {
            queued = queued.or_else(|| string_of("timestamp").and_then(|t| hook::parse_iso(&t).ok().flatten()));
        }
        if cwd.is_some() && setting.is_some() && queued.is_some() {
            break;
        }
    }
    Some((cwd, setting, queued))
}

/// The sessions run in `folders` or below them, and how many transcripts could not be opened. A project folder is opened only when its name starts with a folder's encoded name.
fn find(projects: &Path, folders: &[String]) -> (Vec<Found>, u64) {
    let encoded = |f: &String| f.chars().map(|c| if c.is_ascii_alphanumeric() { c } else { '-' }).take(NAME_PREFIX).collect::<String>();
    let prefixes: Vec<String> = folders.iter().map(encoded).collect();
    let (mut found, mut unread) = (Vec::new(), 0);
    for project in names(projects).into_iter().filter(|n| prefixes.iter().any(|p| n.starts_with(p.as_str()))) {
        let dir = projects.join(project);
        for name in names(&dir) {
            let Some(id) = name.strip_suffix(".jsonl").filter(|id| budget::safe_id(id)) else { continue };
            let transcript = dir.join(&name);
            if !transcript.metadata().is_ok_and(|m| m.is_file()) {
                continue;
            }
            let Some((cwd, setting, queued)) = head(&transcript) else {
                unread += 1;
                continue;
            };
            let Some(cwd) = cwd else { continue };
            let at = comparable(&cwd);
            let Some(folder) = folders.iter().filter(|f| at.starts_with(comparable(f))).max_by_key(|f| f.len()) else { continue };
            let main = setting.map_or_else(|| "main thread".to_string(), |s| format!("{s} (main thread)"));
            found.push(Found { id: id.to_string(), transcript, folder: folder.clone(), cwd, main, queued });
        }
    }
    (found, unread)
}

/// The session the first record of a transcript names. A copy of another session's agent names that one.
fn named_session(transcript: &Path) -> Option<String> {
    let file = std::fs::File::open(transcript).ok()?;
    let mut lines = BufReader::new(file).split(b'\n').take(HEAD_LINES).map_while(Result::ok);
    lines.find_map(|line| str_of(json::loads(&String::from_utf8_lossy(&line)).ok()?.get("sessionId")).map(|t| text::string(&t)))
}

/// Adds the agents whose transcript or `.meta.json` lies in `dir` or below it, each with its transcript when there is one.
fn agent_files(dir: &Path, agents: &mut BTreeMap<String, (Option<PathBuf>, PathBuf)>) {
    for name in names(dir) {
        let path = dir.join(&name);
        if path.symlink_metadata().is_ok_and(|m| m.is_dir()) {
            agent_files(&path, agents);
            continue;
        }
        let Some(rest) = name.strip_prefix("agent-") else { continue };
        let (Some(id), transcript) = rest.strip_suffix(".jsonl").map_or((rest.strip_suffix(".meta.json"), false), |id| (Some(id), true)) else { continue };
        if !budget::safe_id(id) {
            continue;
        }
        let agent = agents.entry(id.to_string()).or_insert_with(|| (None, dir.join(format!("agent-{id}.meta.json"))));
        if transcript && path.metadata().is_ok_and(|m| m.is_file()) {
            agent.0 = Some(path);
        }
    }
}

/// An agent's name from its `.meta.json` (`name`, else `agentType`), else `subagent` and the start of its id.
fn label(meta: Option<&Path>, id: &str) -> String {
    let meta = meta.filter(|m| m.metadata().is_ok_and(|m| m.is_file())).and_then(|m| std::fs::read_to_string(m).ok()).and_then(|s| json::loads(&s).ok());
    let named = meta.and_then(|m| ["name", "agentType"].iter().find_map(|k| str_of(m.get(k)).filter(|v| !v.is_empty())));
    named.map_or_else(|| format!("subagent {}", id.chars().take(6).collect::<String>()), |n| text::string(&n))
}

/// The requests of one agent of a session.
struct Agent {
    label: String,
    requests: Vec<Kept>,
    /// its transcript was copied from another session: its requests count there first
    copy: bool,
}

/// A store whose records the query reads. What holds it is the lab its files are read within.
struct Store {
    lab: Lab,
    /// the sessions that record each agent the hook keeps records of
    recorded: BTreeMap<String, Vec<String>>,
}

impl Store {
    fn open(root: PathBuf, harness: &Path) -> Self {
        let (recorded, skipped) = metering::record_files(harness);
        Self { lab: Lab { root, skipped: Cell::new(skipped) }, recorded }
    }
}

/// What the query reads from and writes to.
struct Query<'a> {
    /// the harness folder of `--store`, when there is one: the only one written
    own: Option<PathBuf>,
    /// where `--store` lies in the first folder, and so where another folder keeps its own
    place: Option<PathBuf>,
    /// the stores read, by harness folder
    stores: BTreeMap<PathBuf, Store>,
    prices: &'a Prices,
    write: bool,
    /// who counts each request, by its id
    seen: HashMap<text::Text, usize>,
    copied: u64,
}

impl Query<'_> {
    /// Keeps of `requests`, which the session numbered `by` holds, those whose id no thread read before holds. Says whether another session counts one of them.
    fn once(&mut self, by: usize, requests: &mut Vec<Kept>) -> bool {
        let (before, mut elsewhere) = (requests.len(), false);
        requests.retain(|k| match k.key.clone().map(|key| self.seen.entry(key)) {
            Some(Entry::Occupied(counted)) => {
                elsewhere |= *counted.get() != by && k.counts();
                false
            }
            Some(Entry::Vacant(first)) => {
                first.insert(by);
                true
            }
            None => true,
        });
        self.copied += (before - requests.len()) as u64;
        elsewhere
    }

    /// The harness folder of the store `at` keeps where `--store` keeps the lab's own, now among those read, and the folder it must lie within.
    fn store_at(&mut self, at: &Path) -> Option<PathBuf> {
        let (root, store) = (at.canonicalize().ok()?, at.join(self.place.as_deref()?).canonicalize().ok()?);
        if !(store.is_dir() && store.starts_with(&root)) {
            return None;
        }
        let harness = store.join(HARNESS);
        self.stores.entry(harness.clone()).or_insert_with(|| Store::open(root, &harness));
        Some(harness)
    }

    /// The harness folder that speaks of a session: in the store the hook wrote for it, the nearest from its `cwd` up to its folder (as `hook::lab_root` finds it), else in `--store`.
    fn harness_of(&mut self, session: &Found) -> Option<PathBuf> {
        let top = comparable(&session.folder);
        let mut up = Path::new(&session.cwd).ancestors().take_while(|at| comparable(&at.to_string_lossy()).starts_with(&top));
        up.find_map(|at| self.store_at(at)).or_else(|| self.own.clone())
    }

    /// The session's agents, and how many of them have requests that cannot all be known. `harness` is the session's.
    fn agents(&self, session: &Found, harness: Option<&Path>) -> (Vec<Agent>, usize) {
        let store = harness.and_then(|h| Some((h, self.stores.get(h)?)));
        let recorded = |id: &str| store.and_then(|(_, s)| s.recorded.get(id)).is_some_and(|s| s.contains(&session.id));
        let mut agents = BTreeMap::new();
        let folder = session.transcript.with_extension("");
        agent_files(&folder.join("subagents"), &mut agents);
        // an agent whose files Claude Code removed is still known by its records
        for id in store.into_iter().flat_map(|(_, s)| s.recorded.keys()).filter(|id| recorded(id)) {
            agents.entry(id.clone()).or_insert_with(|| (None, PathBuf::new()));
        }
        let (mut out, mut missing) = (Vec::new(), 0);
        let main = session.transcript.to_string_lossy();
        for (id, (transcript, meta)) in agents {
            let budgeted = store.filter(|_| recorded(&id));
            let copy = transcript.as_deref().and_then(named_session).is_some_and(|s| s != session.id);
            let (whole, requests) = match (budgeted, transcript) {
                (Some((harness, store)), _) => {
                    let (sessions, write) = (std::slice::from_ref(&session.id), self.write && self.own.as_deref() == Some(harness));
                    let (kept, any, whole) = requests_of(&store.lab, harness, &id, sessions, self.prices, write, &mut HashSet::new());
                    (any && whole == Whole::Yes, kept)
                }
                (None, Some(path)) => {
                    let read = metering::thread_requests(self.own.as_deref(), &session.id, &id, &path.to_string_lossy(), &main, self.prices, self.write);
                    read.map_or((false, Vec::new()), |(kept, _)| (true, kept))
                }
                (_, None) => (false, Vec::new()),
            };
            missing += usize::from(!whole);
            out.push(Agent { label: label(Some(&meta), &id), requests, copy });
        }
        (out, missing)
    }
}

/// The tokens of a session or of them all: the cache writes as one count, and by duration where that is known of every one of them.
fn with_writes(s: &Sum, split: bool) -> Value {
    let by = |n: i128| if split { int(n) } else { Value::Null };
    obj(vec![
        ("input", int(s.input)),
        ("output", int(s.output)),
        ("cache_read", int(s.cache_read)),
        ("cache_write", int(s.cache_write_5m + s.cache_write_1h)),
        ("cache_write_5m", by(s.cache_write_5m)),
        ("cache_write_1h", by(s.cache_write_1h)),
    ])
}

pub(super) fn of_folders(folders: &[String], store: Option<&str>, write: bool) -> Result<String, String> {
    let projects = projects().ok_or("no home folder to find the transcripts in")?;
    query(&projects, folders, store, write)
}

fn query(projects: &Path, folders: &[String], store: Option<&str>, write: bool) -> Result<String, String> {
    let folders: Vec<String> = folders.iter().map(|f| std::path::absolute(f).map_or_else(|_| f.clone(), |p| p.to_string_lossy().into_owned())).collect();
    let lab_root = folders.first().ok_or("no folder")?;
    let prices = Prices::read(lab_root);
    // as for a store query, what holds the store as it was named is the lab: nothing is read or written behind a store that is a symlink out of it
    let dir = store.and_then(|s| Path::new(s).canonicalize().ok()).filter(|d| d.is_dir());
    let root = store.and_then(|s| Path::new(s).parent().map(|p| if p.as_os_str().is_empty() { Path::new(".") } else { p }));
    let root = root.and_then(|p| p.canonicalize().ok()).unwrap_or_default();
    let place = store.and_then(|s| std::path::absolute(s).ok()?.strip_prefix(lab_root).ok().map(Path::to_path_buf));
    let write = write && dir.as_ref().is_some_and(|d| d.starts_with(&root));
    let harness = match &dir {
        Some(d) if write => Some(make_harness(d).map_err(|e| e.to_string())?),
        Some(d) => Some(d.join(HARNESS)),
        None => None,
    };
    let lock = harness.as_deref().filter(|_| write).and_then(|h| budget::lock_agent(h, "usage-query").ok());
    let stores = harness.iter().map(|h| (h.clone(), Store::open(root.clone(), h))).collect();
    let mut query = Query { own: harness, place, stores, prices: &prices, write: lock.is_some(), seen: HashMap::new(), copied: 0 };
    // a session that moved to another folder's worktree has its endpoint noted in the store there
    for folder in &folders {
        query.store_at(Path::new(folder));
    }

    // every main thread first: a final record counts for the session it names, whichever transcript holds it
    let mut facts = Facts::default();
    let mut read = Vec::new();
    let (found, unread) = find(projects, &folders);
    for session in found {
        let path = session.transcript.to_string_lossy().into_owned();
        let main = metering::thread_requests(query.own.as_deref(), &session.id, MAIN_THREAD, &path, &path, &prices, query.write);
        let (copied, requests, whole) = main.map_or_else(
            || (0, Vec::new(), false),
            |(requests, own)| {
                let copied = own.copied();
                facts.merge(own);
                (copied, requests, true)
            },
        );
        read.push((copied, session, requests, whole));
    }
    // a request a fork copied counts in the session it was copied from, which is read first: the one whose first prompt was queued first, else the one with fewer copies, else the one that ended
    let ended = |id: &str| facts.has_final(id);
    read.sort_by_cached_key(|(copied, session, ..)| (session.queued.unwrap_or(i64::MAX), *copied, !ended(&session.id), session.id.clone()));

    // a request counts once: in its own session's files before a copy of them
    let mut sessions = Vec::new();
    for (at, (_, session, mut main, whole)) in read.into_iter().enumerate() {
        let mut shared = query.once(at, &mut main);
        let harness = query.harness_of(&session);
        let (mut agents, missing) = query.agents(&session, harness.as_deref());
        agents.iter_mut().filter(|a| !a.copy).for_each(|a| shared |= query.once(at, &mut a.requests));
        sessions.push((session, main, agents, whole, missing, shared));
    }
    let mut listed = Vec::new();
    for (at, (session, main, mut agents, whole, missing, mut shared)) in sessions.into_iter().enumerate() {
        agents.iter_mut().filter(|a| a.copy).for_each(|a| shared |= query.once(at, &mut a.requests));
        let (count, mut labels, mut threads) = (agents.len(), vec![session.main.clone()], vec![main]);
        for agent in agents {
            labels.push(agent.label);
            threads.push(agent.requests);
        }
        let stores = query.stores.keys().map(PathBuf::as_path);
        let figure = metering::figure(&session.id, threads, &facts, stores, &prices, whole && missing == 0, shared);
        listed.push((figure, labels, session, count, missing));
    }
    listed.sort_by(|a, b| a.0.start.unwrap_or(f64::MAX).total_cmp(&b.0.start.unwrap_or(f64::MAX)).then_with(|| a.2.id.cmp(&b.2.id)));

    let mut sessions = Vec::new();
    let mut by_agent: BTreeMap<(String, String), Sum> = BTreeMap::new();
    let (mut total, mut split) = (Sum::default(), true);
    let (mut usd_priced, mut unpriced, mut unpriced_tokens, mut unknown) = (0.0, 0_i64, 0_i128, 0_i64);
    for (figure, labels, session, count, missing) in listed {
        for (thread, model, sum) in &figure.rows {
            // INDEX: a thread of the figure is a position in `labels`
            by_agent.entry((labels[*thread].clone(), text::string(model))).or_default().merge(sum);
        }
        let from_prices = !figure.claude;
        total.merge(&figure.tokens);
        split &= figure.split;
        usd_priced += figure.usd_priced;
        if from_prices {
            unpriced += figure.live.unpriced;
            unpriced_tokens += figure.live.unpriced_tokens;
        }
        unknown += i64::from(figure.usd.is_none());
        let source = figure.usd.map(|_| if figure.claude { "claude_code" } else { "prices" });
        sessions.push(obj(vec![
            ("id", string(&session.id)),
            ("folder", string(&session.folder)),
            ("cwd", string(&session.cwd)),
            ("start", figure.start.map_or(Value::Null, |t| string(&iso_local(t, false)))),
            ("basis", string(if figure.last_final { "final" } else { "live" })),
            ("agents", int(count as i128)),
            ("agents_missing", int(missing as i128)),
            ("tokens", with_writes(&figure.tokens, figure.split)),
            ("usd", figure.usd.map_or(Value::Null, money)),
            ("usd_priced", money(figure.usd_priced)),
            ("usd_source", source.map_or(Value::Null, string)),
            ("prices", if from_prices { prices_of(&figure.live) } else { Value::Arr(Vec::new()) }),
        ]));
    }
    let by_agent = by_agent.into_iter().map(|((agent, model), sum)| {
        let Value::Obj(mut row) = spent(&sum) else { return Value::Null };
        row.splice(0..0, [(text("agent"), string(&agent)), (text("model"), string(&model))]);
        Value::Obj(row)
    });
    let totals = obj(vec![
        ("requests", int(total.requests.into())),
        ("tokens", with_writes(&total, split)),
        ("usd", if unknown > 0 { Value::Null } else { money(usd_priced) }),
        ("usd_priced", money(usd_priced)),
        ("unpriced_requests", int(unpriced.into())),
        ("unpriced_tokens", int(unpriced_tokens)),
        ("sessions_with_unknown_cost", int(unknown.into())),
    ]);
    Ok(dumped(&obj(vec![
        ("format", int(2)),
        ("projects_dir", string(&projects.to_string_lossy())),
        ("sessions", Value::Arr(sessions)),
        ("by_agent", Value::Arr(by_agent.collect())),
        ("totals", totals),
        ("copied_requests", int(query.copied.into())),
        ("not_counted", Value::Arr(["web search fees outside Claude Code's own figure", "compaction calls the host kept no log of (Claude Code before 2.1.345 practically never writes one)"].map(string).into())),
        ("price_problems", Value::Arr(prices.problems.iter().map(|p| string(p)).collect())),
        ("skipped_files", int(query.stores.values().map(|s| i128::from(s.lab.skipped.get())).sum::<i128>() + i128::from(unread))),
    ])))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The mistake this stands against: a session shows another figure than the table of R03 section 8 asks for (a total of another session or of an earlier run, a live count where the
    /// total stands or the reverse, a figure of public prices at another endpoint), a copy counted twice or in the fork, or a main thread listed among the agents of the store.
    #[test]
    fn each_session_of_a_folder_shows_its_final_total_where_it_stands_and_a_live_count_elsewhere() {
        let tmp = std::env::temp_dir().join(format!("murmuration-sessions-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&tmp);
        let lab = tmp.join("lab");
        let lab_name = lab.to_string_lossy().into_owned();
        let project_of = |cwd: &Path| tmp.join("projects").join(cwd.to_string_lossy().chars().map(|c| if c.is_ascii_alphanumeric() { c } else { '-' }).collect::<String>());
        let project = project_of(&lab);
        let tree = tmp.join("tree");
        let store = lab.join("store");
        let put = |path: PathBuf, lines: &[String]| {
            std::fs::create_dir_all(path.parent().unwrap_or(&path)).unwrap();
            let mut all = std::fs::read_to_string(&path).unwrap_or_default();
            all.extend(lines.iter().map(|l| format!("{l}\n")));
            std::fs::write(path, all).unwrap();
        };
        let cwd = dumped(&string(&lab_name));
        let line = |sid: &str, id: &str, min: u32, input: u32| {
            format!(r#"{{"type":"assistant","sessionId":"{sid}","cwd":{cwd},"timestamp":"2026-12-01T10:{min:02}:00.000+00:00","requestId":"{id}","message":{{"model":"m","usage":{{"input_tokens":{input},"output_tokens":0}},"content":[]}}}}"#)
        };
        let total = |sid: &str, usd: u32, input: u32, more: &str| {
            format!(r#"{{"type":"cost-state","sessionId":"{sid}","totalCostUSD":{usd},"modelUsage":{{"m":{{"inputTokens":{input},"cacheCreationInputTokens":7,"cacheCreationEphemeral1hInputTokens":3}}}}{more}}}"#)
        };
        let main = |sid: &str| project.join(format!("{sid}.jsonl"));
        // one dollar per input token at another endpoint and at any, so that a live count reads as its tokens
        put(lab.join(".murmuration").join("prices.json"), &[r#"{"prices":[{"endpoint":"*","model":"m","input":1e6,"output":0,"cache_read":0,"cache_write_5m":0,"cache_write_1h":0,"source":"t","date":"2026-12-01"}]}"#.to_string()]);
        // ended twice: the later total counts, and an agent's requests are in it
        put(main("ended"), &[line("ended", "a", 1, 10), total("ended", 100, 11, ""), line("ended", "b", 3, 10), total("ended", 200, 40, "")]);
        put(project.join("ended").join("subagents").join("agent-x1.jsonl"), &[line("ended", "c", 2, 5)]);
        // x1 has a budget: the hook's record file of it is read, and no second one made
        let x1 = project.join("ended").join("subagents").join("agent-x1.jsonl");
        put(store.join(HARNESS).join("usage").join("ended").join("x1.jsonl"), &[format!(r#"{{"v":1,"agent":"x1","transcript":{}}}"#, dumped(&string(&x1.to_string_lossy())))]);
        // the folder of an earlier session holds a copy of an agent of a later one: it counts in the later one
        put(main("old"), &[line("old", "o", 6, 1), total("old", 700, 50, "")]);
        for holder in ["old", "partly"] {
            put(project.join(holder).join("subagents").join("agent-y.jsonl"), &[line("partly", "j", 9, 4)]);
        }
        // a fork: it holds the requests and the total of the session it was forked from, and ran on
        put(main("fork"), &[line("ended", "a", 1, 10), total("ended", 100, 11, ""), line("fork", "d", 4, 20)]);
        put(main("resumed"), &[line("resumed", "e", 5, 30), total("resumed", 300, 30, ""), line("resumed", "f", 7, 1)]);
        put(main("elsewhere"), &[line("elsewhere", "g", 8, 40), total("elsewhere", 400, 41, "").replace(r#","cacheCreationEphemeral1hInputTokens":3"#, "")]);
        put(main("partly"), &[line("partly", "h", 9, 50), total("partly", 500, 55, r#","hasUnknownModelCost":true"#).replace(r#""cacheCreationInputTokens":7,"cacheCreationEphemeral1hInputTokens":3"#, r#""cacheCreationInputTokens":0"#)]);
        put(store.join(HARNESS).join("usage").join("elsewhere").join("endpoints"), &[r#"{"ts": 1.0, "endpoint": "gateway"}"#.to_string()]);
        // one log for a session: the call that names no agent is the main thread's, the other the agent's; the fork carries a copy
        let call = |sid: &str, id: &str, run: &str, input: u32| {
            [
                format!(r#"{{"type":"attachment","uuid":"s-{id}","sessionId":"{sid}","attachment":{{"type":"model_call","source":"compact","sent":{{"model":"m","from":{{"runs":[{{"agentId":"{run}"}}]}}}}}}}}"#),
                format!(r#"{{"type":"attachment","uuid":"c-{id}","parentUuid":"s-{id}","timestamp":"2026-12-01T10:02:00.000+00:00","attachment":{{"type":"model_call","source":"compact","came":{{"requestId":"{id}","usage":{{"input_tokens":{input},"output_tokens":0}}}}}}}}"#),
            ]
        };
        let log = |sid: &str| project.join(sid).join("subagents").join("model-calls").join("calls.jsonl.record");
        put(log("ended"), &[call("ended", "k", "model-calls", 100), call("ended", "l", "x1", 1000)].concat());
        put(log("fork"), &call("ended", "k", "model-calls", 100));
        // and one logged after the total of its session, which stands
        put(log("ended"), &call("ended", "late", "model-calls", 2).map(|l| l.replace("10:02", "10:09")));
        // another worktree, and a lab below one: each session's endpoint and budgeted agents are on record in the store the hook wrote for it
        let trees = [("away", tree.clone(), tree.clone(), 11, 60), ("nested", tree.join("sub").join("deeper"), tree.join("sub"), 12, 70)];
        for (sid, cwd, home, min, input) in &trees {
            let own = line(sid, &format!("m-{sid}"), *min, *input).replace(&dumped(&string(&lab_name)), &dumped(&string(&cwd.to_string_lossy())));
            put(project_of(cwd).join(format!("{sid}.jsonl")), &[own, total(sid, 999, input + 8, "")]);
            std::fs::create_dir_all(cwd).unwrap();
            put(home.join("store").join(HARNESS).join("usage").join(sid).join("endpoints"), &[r#"{"ts": 1.0, "endpoint": "gateway"}"#.to_string()]);
        }
        let z1 = project_of(&tree).join("away").join("subagents").join("agent-z1.jsonl");
        put(z1.clone(), &[line("away", "n", 11, 7)]);
        let theirs = tree.join("store").join(HARNESS).join("usage").join("away");
        put(theirs.join("z1.jsonl"), &[format!(r#"{{"v":1,"agent":"z1","transcript":{}}}"#, dumped(&string(&z1.to_string_lossy())))]);
        // a record that covers less than the transcript holds
        put(main("short"), &[line("short", "s1", 13, 50), line("short", "s2", 14, 50), total("short", 600, 60, "")]);
        // a fork under its own id, whose record holds its parent's cost: the parent is the one whose first prompt was queued first, whatever the ids say, and a fork of a fork follows
        let queued = |sid: &str, min: u32| format!(r#"{{"type":"queue-operation","operation":"enqueue","sessionId":"{sid}","timestamp":"2026-12-01T10:{min:02}:00.000+00:00"}}"#);
        for [parent, fork] in [["q1", "q2"], ["r2", "r1"]] {
            let first = format!("{parent}-a");
            put(main(parent), &[queued(parent, 19), line(parent, &first, 20, 8), total(parent, 800, 8, "")]);
            put(main(fork), &[queued(fork, 30), line(fork, &first, 20, 8), line(fork, &format!("{fork}-b"), 31, 2), total(fork, 900, 10, "")]);
        }
        put(main("r0"), &[queued("r0", 40), line("r0", "r2-a", 20, 8), line("r0", "r1-b", 31, 2), line("r0", "r0-c", 41, 3), total("r0", 950, 13, "")]);
        // a session that moved to another worktree has its endpoint noted in the store there
        put(main("moved"), &[line("moved", "p", 15, 6), total("moved", 900, 6, "")]);
        put(tree.join("store").join(HARNESS).join("usage").join("moved").join("endpoints"), &[r#"{"ts": 1.0, "endpoint": "gateway"}"#.to_string()]);
        let writes = |t: &Value| ["cache_write", "cache_write_5m", "cache_write_1h"].map(|k| t.get(k).map_or_else(|| "-".to_string(), dumped)).join("/");
        let summary = || {
            let folders = [lab_name.clone(), tree.to_string_lossy().into_owned()];
            let out = query(&tmp.join("projects"), &folders, Some(&store.to_string_lossy()), true).unwrap();
            let out = json::loads(&out).unwrap();
            let Some(Value::Arr(sessions)) = out.get("sessions") else { panic!("no sessions") };
            let of = |s: &Value, key: &str| dumped(s.get(key).unwrap()).replace('"', "");
            let seen: Vec<String> = sessions
                .iter()
                .map(|s| {
                    let t = s.get("tokens").unwrap();
                    format!("{} {} usd={} {} input={} writes={}", of(s, "id"), of(s, "basis"), of(s, "usd"), of(s, "usd_source"), of(t, "input"), writes(t))
                })
                .collect();
            let Some(Value::Arr(rows)) = out.get("by_agent") else { panic!("no rows") };
            let rows: Vec<String> = rows.iter().map(|r| format!("{} {}", of(r, "agent"), of(r.get("tokens").unwrap(), "input"))).collect();
            (seen, rows, of(&out, "copied_requests"), writes(out.get("totals").unwrap().get("tokens").unwrap()))
        };
        let first = summary();
        assert_eq!(first.0, [
            "ended final usd=200.0 claude_code input=40 writes=7/4/3",
            "fork live usd=20.0 prices input=20 writes=0/0/0",
            "resumed live usd=31.0 prices input=31 writes=0/0/0",
            "old live usd=1.0 prices input=1 writes=0/0/0",
            "elsewhere final usd=40.0 prices input=41 writes=7/null/null",
            "partly final usd=54.0 prices input=55 writes=0/0/0",
            "away final usd=67.0 prices input=68 writes=7/4/3",
            "nested final usd=70.0 prices input=78 writes=7/4/3",
            "short live usd=100.0 prices input=100 writes=0/0/0",
            "moved final usd=6.0 prices input=6 writes=7/4/3",
            "q1 final usd=800.0 claude_code input=8 writes=7/4/3",
            "r2 final usd=800.0 claude_code input=8 writes=7/4/3",
            "q2 live usd=2.0 prices input=2 writes=0/0/0",
            "r1 live usd=2.0 prices input=2 writes=0/0/0",
            "r0 live usd=3.0 prices input=3 writes=0/0/0",
        ]);
        assert_eq!(first.1, ["main thread 523", "subagent x1 1005", "subagent y 4", "subagent z1 7"]);
        assert_eq!((first.2.as_str(), first.3.as_str()), ("7", "49/null/null"));
        // a second query reads on from where the first stopped, and the totals it read stand
        assert_eq!(summary(), first);
        // the main thread's calls gone from the log, and its resume point: the records alone still say which requests are calls
        std::fs::remove_file(log("ended")).unwrap();
        put(log("ended"), &call("ended", "l", "x1", 1000));
        std::fs::remove_file(store.join(HARNESS).join("usage").join("ended").join("unlisted").join("main.resume")).unwrap();
        assert_eq!(summary(), first);
        put(main("ended"), &[line("ended", "i", 10, 2)]);
        assert_eq!(summary().0[0], "ended live usd=1129.0 prices input=1129 writes=0/0/0");
        // the store's agents are those the hook records, and x1 has its one record file
        let usage = store.join(HARNESS).join("usage");
        assert_eq!(metering::record_files(&store.join(HARNESS)).0.into_keys().collect::<Vec<_>>(), ["x1"]);
        assert!(!usage.join("ended").join("unlisted").join("x1.jsonl").exists() && usage.join("ended").join("unlisted").join("main.jsonl").exists());
        // another worktree's store is read, never written
        assert!(!usage.join("away").join("unlisted").join("z1.jsonl").exists());
        assert_eq!((platform::names(&tree.join("store").join(HARNESS)), platform::names(&theirs)), (vec!["usage".to_string()], vec!["endpoints".to_string(), "z1.jsonl".to_string()]));
        std::fs::remove_dir_all(&tmp).unwrap();
    }
}
