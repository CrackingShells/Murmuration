//! Prices: USD of one request from a dated price, or unknown.
//!
//! `<lab>/.murmuration/prices.json`, then `~/.config/murmuration/prices.json`, then the shipped table. A file is `{"prices": [row, ...]}`.

use super::plain_host;
use super::transcript::Req;
use crate::json::{self, Value};
use crate::{hook, platform, text};
use std::path::{Path, PathBuf};

/// The one endpoint the shipped table holds for.
const PUBLIC: &str = "api.anthropic.com";
const SHIPPED_DATE: &str = "2026-12-28";

/// The keys of a row's rates, in the order of `Rates`.
const RATE_KEYS: [&str; 5] = ["input", "output", "cache_read", "cache_write_5m", "cache_write_1h"];
const ROW_KEYS: [&str; 6] = ["endpoint", "model", "above", "from", "source", "date"];

/// USD per million tokens: input, output, cache read, cache write 5 minutes, cache write 1 hour. Nothing = unknown.
type Rates = [Option<f64>; 5];

/// The public list prices.
const SHIPPED: [(&str, [f64; 5]); 7] = [
    ("claude-fable-5-1", [10.0, 50.0, 0.25, 12.5, 20.0]),
    ("claude-fable-5-2", [8.0, 40.0, 0.20, 10.0, 16.0]),
    ("claude-haiku-5-5", [0.10, 0.50, 0.01, 0.125, 0.20]),
    ("claude-opus-5-5", [4.0, 20.0, 0.20, 5.0, 8.0]),
    ("claude-opus-5-6", [4.0, 20.0, 0.20, 5.0, 8.0]),
    ("claude-sonnet-5-5", [2.0, 10.0, 0.10, 2.5, 4.0]),
    ("claude-sonnet-5-6", [2.0, 10.0, 0.10, 2.5, 4.0]),
];
/// Haiku 5.5 with a prompt of more than 100,000 tokens.
const SHIPPED_ABOVE: (&str, i128, [f64; 5]) = ("claude-haiku-5-5", 100_000, [0.50, 2.50, 0.05, 0.625, 1.0]);

/// One price: of a model at an endpoint, from a day on.
struct Row {
    /// a host name, or `*` for any
    endpoint: String,
    model: String,
    /// the first day (days since the epoch, UTC) it holds; nothing = where no dated row does
    from: Option<i64>,
    rates: Rates,
    /// the rates of a request whose prompt has more tokens than this
    above: Option<(i128, Rates)>,
    source: String,
    date: String,
}

/// What a request costs, and where the price comes from.
#[cfg_attr(not(test), allow(dead_code))] // source and date: for `murmuration usage` and the ledger
pub(super) struct Cost<'a> {
    pub(super) usd: f64,
    pub(super) source: &'a str,
    pub(super) date: &'a str,
}

/// The prices a call knows, the nearest list first.
pub(crate) struct Prices {
    levels: Vec<Vec<Row>>,
    /// the price files and rows that were skipped, each with its file
    pub(crate) problems: Vec<String>,
}

impl Prices {
    /// The prices of a call in the lab `root`: its own file, the user's, the shipped table. An absent file costs one look.
    pub(crate) fn read(root: &str) -> Self {
        let home = if platform::OS == platform::Os::Windows { "USERPROFILE" } else { "HOME" };
        Self::of(root, std::env::var_os(home).filter(|h| !h.is_empty()).map(PathBuf::from).as_deref())
    }

    fn of(root: &str, home: Option<&Path>) -> Self {
        let local = Path::new(root).join(".murmuration").join("prices.json");
        let global = home.map(|h| h.join(".config").join("murmuration").join("prices.json"));
        let mut problems = Vec::new();
        let mut levels: Vec<Vec<Row>> = [Some(local), global].into_iter().flatten().filter_map(|path| file_rows(&path, &mut problems)).collect();
        levels.extend(Self::shipped().levels);
        Self { levels, problems }
    }

    /// The shipped table, for the public endpoint only.
    pub(crate) fn shipped() -> Self {
        let rates = |p: [f64; 5]| p.map(Some);
        let rows = SHIPPED.iter().map(|&(model, p)| {
            let (long, over, at) = SHIPPED_ABOVE;
            let above = (model == long).then(|| (over, rates(at)));
            Row { endpoint: PUBLIC.into(), model: model.into(), from: None, rates: rates(p), above, source: "shipped".into(), date: SHIPPED_DATE.into() }
        });
        Self { levels: vec![rows.collect()], problems: Vec::new() }
    }

    /// The shipped prices at any endpoint.
    #[cfg(test)]
    pub(super) fn anywhere() -> Self {
        let mut prices = Self::shipped();
        for row in prices.levels.iter_mut().flatten() {
            row.endpoint = "*".into();
        }
        prices
    }

    /// The row for a request: in the nearest list that has one that applies; there, one for its endpoint before one for any, one for its name before one for its name without the date.
    fn row(&self, r: &Req) -> Option<&Row> {
        let name = r.model.as_ref().map(|t| text::string(t))?;
        let day = r.ts.map(|t| (t / 86_400.0).floor() as i64); // CAST: days of this era fit i64
        let names = [name.as_str(), undated(&name)];
        self.levels.iter().find_map(|rows| {
            [r.endpoint.as_deref(), Some("*")].into_iter().flatten().find_map(|endpoint| {
                names.iter().find_map(|name| {
                    // nothing sorts below every day: an undated row yields to any dated one that applies
                    rows.iter().filter(|w| w.endpoint == endpoint && w.model == *name && w.from.is_none_or(|from| day.is_some_and(|d| from <= d))).max_by_key(|w| w.from)
                })
            })
        })
    }

    /// The cost of a request with `out` output tokens, at twice the price in fast mode; nothing when no price applies or one it needs is unknown.
    pub(super) fn price(&self, r: &Req, out: i128) -> Option<Cost<'_>> {
        let row = self.row(r)?;
        let rates = match &row.above {
            Some((over, rates)) if r.inp + r.cr + r.cw > *over => rates,
            _ => &row.rates,
        };
        let tokens = [r.inp, out, r.cr, cache_write_5m(r), r.cw1];
        let mut usd = 0.0;
        for (n, rate) in tokens.into_iter().zip(rates) {
            if n != 0 {
                usd += (n as f64) * (*rate)?; // CAST: token counts are far below 2^52
            }
        }
        Some(Cost { usd: usd / 1e6 * if r.fast { 2.0 } else { 1.0 }, source: &row.source, date: &row.date })
    }
}

/// The rows of a price file that can be read; nothing when there is no file. What is left out is named in `problems`.
fn file_rows(path: &Path, problems: &mut Vec<String>) -> Option<Vec<Row>> {
    let meta = std::fs::metadata(path).ok()?;
    let file = path.display().to_string();
    let read = || {
        if !meta.is_file() {
            return Err("not a regular file".to_string()); // a FIFO would hold the hook
        }
        let raw = std::fs::read(path).map_err(|e| e.to_string())?;
        let raw = std::str::from_utf8(raw.strip_prefix(b"\xef\xbb\xbf").unwrap_or(&raw)).map_err(|e| e.to_string())?;
        match json::loads_strict(raw).ok().and_then(|v| v.get("prices").cloned()) {
            Some(Value::Arr(rows)) => Ok(rows),
            _ => Err("not {\"prices\": [...]}".to_string()),
        }
    };
    let rows = read().map_err(|e| problems.push(format!("{file}: {e}"))).ok()?;
    let good = rows.iter().enumerate().filter_map(|(i, v)| row_of(v, &file).map_err(|e| problems.push(format!("{file}: row {}: {e}", i + 1))).ok());
    Some(good.collect())
}

/// The keys of an object, each one of `allowed` or `extra`: a mistyped key must not pass as an absent one.
fn known_keys(v: &Value, extra: &[&str]) -> Result<(), String> {
    let Value::Obj(items) = v else {
        return Err("not an object".to_string());
    };
    let known = |k: &str| RATE_KEYS.contains(&k) || extra.contains(&k);
    items.iter().map(|(k, _)| text::string(k)).find(|k| !known(k)).map_or(Ok(()), |k| Err(format!("unknown key {k}")))
}

fn rates_of(v: &Value) -> Result<Rates, String> {
    let mut rates = [None; 5];
    for (rate, key) in rates.iter_mut().zip(RATE_KEYS) {
        let n = match v.get(key) {
            None | Some(Value::Null) => continue,
            Some(Value::Int(s)) => s.parse::<f64>().ok(),
            Some(Value::Float(f)) => Some(*f),
            Some(_) => None,
        };
        *rate = Some(n.filter(|n| n.is_finite() && *n >= 0.0).ok_or_else(|| format!("{key} is not a price"))?);
    }
    Ok(rates)
}

fn row_of(v: &Value, file: &str) -> Result<Row, String> {
    known_keys(v, &ROW_KEYS)?;
    let string = |key: &str| match v.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::Str(t)) => Ok(Some(text::string(t))),
        Some(_) => Err(format!("{key} is not a string")),
    };
    let needed = |key: &str| string(key)?.filter(|s| !s.is_empty()).ok_or_else(|| format!("no {key}"));
    let from = string("from")?
        .map(|d| match hook::parse_iso(&format!("{d}T00:00:00Z")) {
            Ok(Some(us)) => Ok(us.div_euclid(86_400_000_000)),
            _ => Err("from is not a date YYYY-MM-DD".to_string()),
        })
        .transpose()?;
    let above = match v.get("above") {
        None | Some(Value::Null) => None,
        Some(a) => {
            known_keys(a, &["tokens"])?;
            let over = match a.get("tokens") {
                Some(Value::Int(s)) => s.parse::<i128>().ok(),
                _ => None,
            };
            Some((over.ok_or("above has no whole number of tokens")?, rates_of(a)?))
        }
    };
    let (endpoint, model) = (needed("endpoint")?.to_ascii_lowercase(), needed("model")?);
    if endpoint != "*" && !plain_host(&endpoint, endpoint.matches(':').count() > 1) {
        return Err("endpoint is not a host name or *".to_string()); // it would never match
    }
    Ok(Row { endpoint, model, from, rates: rates_of(v)?, above, source: string("source")?.unwrap_or_else(|| file.to_string()), date: string("date")?.unwrap_or_default() })
}

/// A model name without a trailing `-YYYYMMDD`.
fn undated(name: &str) -> &str {
    let b = name.as_bytes();
    if b.len() >= 9 && b[b.len() - 9] == b'-' && b[b.len() - 8..].iter().all(u8::is_ascii_digit) {
        return &name[..name.len() - 9];
    }
    name
}

/// The cache write tokens charged at the 5 minute price: those said to be, and those of unsaid duration.
pub(super) fn cache_write_5m(r: &Req) -> i128 {
    r.cw5 + 0.max(r.cw - r.cw5 - r.cw1)
}

#[cfg(test)]
mod tests {
    use super::{Prices, Req, Row};
    use crate::text::text;

    fn req(model: &str, endpoint: Option<&str>, day: Option<i64>) -> Req {
        Req { model: Some(text(model)), endpoint: endpoint.map(str::to_string), ts: day.map(|d| d as f64 * 86_400.0 + 1.0), ..Req::default() }
    }

    fn row(endpoint: &str, model: &str, from: Option<i64>, input: f64, source: &str) -> Row {
        Row { endpoint: endpoint.into(), model: model.into(), from, rates: [Some(input), None, None, None, None], above: None, source: source.into(), date: "2026-10-01".into() }
    }

    fn usd(prices: &Prices, r: &Req) -> Option<f64> {
        prices.price(r, r.out).map(|c| c.usd)
    }

    /// The nearer file wins per endpoint and model; what cannot be read is named and the rest holds.
    fn precedence() {
        let dir = std::env::temp_dir().join(format!("mf-price-{}", std::process::id()));
        let (root, home) = (dir.join("lab"), dir.join("home"));
        let write = |folder: std::path::PathBuf, body: &str| {
            std::fs::create_dir_all(&folder).unwrap();
            std::fs::write(folder.join("prices.json"), body).unwrap();
        };
        let entry = |model: &str, input: u32| format!(r#"{{"endpoint": "api.anthropic.com", "model": "{model}", "input": {input}}}"#);
        let lab = root.join(".murmuration");
        write(home.join(".config").join("murmuration"), &format!(r#"{{"prices": [{}, {}]}}"#, entry("claude-sonnet-5-5", 6), entry("claude-opus-5-5", 8)));
        let typo = entry("claude-opus-5-5", 1).replace("\"input\"", "\"inptu\"");
        write(lab.clone(), &format!(r#"{{"prices": [{typo}, {}]}}"#, entry("claude-sonnet-5-5", 9)));
        let read = || Prices::of(root.to_str().unwrap(), Some(&home));
        let got = |p: &Prices, model: &str| usd(p, &Req { inp: 1_000_000, ..req(model, Some("api.anthropic.com"), Some(20_000)) });
        let p = read();
        assert_eq!([got(&p, "claude-sonnet-5-5"), got(&p, "claude-opus-5-5"), got(&p, "claude-fable-5-1")], [Some(9.0), Some(8.0), Some(10.0)], "local, global, shipped");
        assert_eq!(p.problems.len(), 1, "{:?}", p.problems);
        assert!(p.problems[0].ends_with("prices.json: row 1: unknown key inptu"), "{}", p.problems[0]);
        write(lab, "{not json");
        let p = read();
        assert_eq!((got(&p, "claude-sonnet-5-5"), p.problems.len()), (Some(6.0), 1), "a broken file is skipped");
        std::fs::remove_dir_all(&dir).unwrap();
    }

    /// G2. A request is charged a guessed or wrongly chosen price, or more than the host name of its endpoint is kept.
    #[test]
    fn a_cost_comes_from_the_price_that_applies_or_is_unknown() {
        let shipped = Prices::shipped();
        let public = Some("api.anthropic.com");
        // one request per rule of the shipped table, at the published USD per million tokens
        let cases: [(&str, [i128; 6], bool, f64); 7] = [
            ("claude-sonnet-5-5", [2, 1000, 0, 0, 0, 0], false, 0.010_004),
            ("claude-sonnet-5-5-20261001", [0, 1000, 0, 0, 0, 0], false, 0.01), // a dated name
            ("claude-opus-5-5", [1000, 1000, 0, 0, 0, 0], true, 0.048),         // fast: twice the price
            ("claude-haiku-5-5", [1, 1000, 60_000, 40_000, 0, 0], false, 0.030_500_5), // over 100,000 of prompt, the cache included
            ("claude-sonnet-5-5", [0, 0, 0, 100_000, 0, 100_000], false, 0.4),  // 1-hour writes
            ("claude-sonnet-5-5", [0, 0, 0, 100_000, 0, 0], false, 0.25),       // writes of unsaid duration, at the 5-minute price
            ("claude-sonnet-5-5", [0, 0, 100_000, 0, 0, 0], false, 0.01),
        ];
        for (model, [inp, out, cr, cw, cw5, cw1], fast, want) in cases {
            let r = Req { inp, out, cr, cw, cw5, cw1, fast, ..req(model, public, Some(100)) };
            let got = shipped.price(&r, out).unwrap_or_else(|| panic!("{model}: unknown"));
            assert!((got.usd - want).abs() < 1e-9, "{model}: {} for {want}", got.usd);
            assert_eq!((got.source, got.date), ("shipped", "2026-12-28"));
        }
        let one = |model: &str, endpoint, day| Req { inp: 1_000_000, ..req(model, endpoint, day) };
        // no guess: a model without a row, the public prices elsewhere, an unknown endpoint
        for (model, endpoint) in [("claude-next-9", public), ("claude-sonnet-5-5", Some("gateway.test")), ("claude-sonnet-5-5", None)] {
            assert_eq!(usd(&shipped, &one(model, endpoint, Some(100))), None, "{model} at {endpoint:?}");
        }
        let book = Prices {
            levels: vec![vec![
                row("gateway.test", "m", Some(100), 2.0, "new"),
                row("gateway.test", "m", None, 1.0, "undated"),
                row("gateway.test", "m", Some(50), 3.0, "old"),
                row("gateway.test", "later", Some(100), 5.0, "dated only"),
                row("*", "any", None, 7.0, "any"),
            ]],
            problems: Vec::new(),
        };
        let at = |model, day| usd(&book, &one(model, Some("gateway.test"), day));
        assert_eq!(at("m", Some(100)), Some(2.0), "the day a price starts");
        assert_eq!(at("m", Some(99)), Some(3.0), "the day before");
        assert_eq!(at("m", Some(49)), Some(1.0), "before every dated row");
        assert_eq!(at("m", None), Some(1.0), "no time: undated rows only");
        assert_eq!((at("later", Some(99)), at("later", None)), (None, None));
        assert_eq!(usd(&book, &one("any", None, Some(1))), Some(7.0), "an unknown endpoint takes a `*` row");
        assert_eq!(usd(&book, &one("m", None, Some(100))), None, "and no other");
        // a rate the row does not give is unknown once it is needed
        assert_eq!(usd(&book, &Req { out: 1, ..one("m", Some("gateway.test"), Some(100)) }), None);
        precedence();
        // of the endpoint, the host name only
        for (url, host) in [("https://user:sk-secret@Gateway.Test:4000/v1?key=sk#x", Some("gateway.test")), ("sk-secret", None), ("https://u:p/ss@gateway.test", None)] {
            assert_eq!(super::super::host_of(url).as_deref(), host, "{url}");
        }
    }
}
