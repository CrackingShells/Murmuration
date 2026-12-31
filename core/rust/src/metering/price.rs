//! Prices: USD of one request from a dated price, or unknown.

use super::transcript::Req;
use crate::text;

/// The one endpoint the shipped table holds for.
const PUBLIC: &str = "api.anthropic.com";
const SHIPPED_DATE: &str = "2026-12-28";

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
}

impl Prices {
    /// The shipped table, for the public endpoint only.
    pub(crate) fn shipped() -> Self {
        let rates = |p: [f64; 5]| p.map(Some);
        let rows = SHIPPED.iter().map(|&(model, p)| {
            let (long, over, at) = SHIPPED_ABOVE;
            let above = (model == long).then(|| (over, rates(at)));
            Row { endpoint: PUBLIC.into(), model: model.into(), from: None, rates: rates(p), above, source: "shipped".into(), date: SHIPPED_DATE.into() }
        });
        Self { levels: vec![rows.collect()] }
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
        // of the endpoint, the host name only
        for (url, host) in [("https://user:sk-secret@Gateway.Test:4000/v1?key=sk#x", Some("gateway.test")), ("sk-secret", None), ("https://u:p/ss@gateway.test", None)] {
            assert_eq!(super::super::host_of(url).as_deref(), host, "{url}");
        }
    }
}
