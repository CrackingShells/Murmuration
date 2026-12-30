//! The price table and the formula: USD per request.

use super::transcript::Req;
use crate::hook::{Stop, R};
use crate::text::{self, Text};

pub(super) const CHARS_PER_TOKEN: f64 = 1.3;
pub(super) const LONG_HAIKU: [f64; 5] = [0.50, 2.50, 0.05, 0.625, 1.0];

/// `PRICES` of budget.py: USD per million tokens (input, output, cache read, cache write 5 minutes, cache write 1 hour). Sorted by name, the order `scan_sig` writes.
pub(super) const PRICES: [(&str, [f64; 5]); 7] = [
    ("claude-fable-5-1", [10.0, 50.0, 0.25, 12.5, 20.0]),
    ("claude-fable-5-2", [8.0, 40.0, 0.20, 10.0, 16.0]),
    ("claude-haiku-5-5", [0.10, 0.50, 0.01, 0.125, 0.20]),
    ("claude-opus-5-5", [4.0, 20.0, 0.20, 5.0, 8.0]),
    ("claude-opus-5-6", [4.0, 20.0, 0.20, 5.0, 8.0]),
    ("claude-sonnet-5-5", [2.0, 10.0, 0.10, 2.5, 4.0]),
    ("claude-sonnet-5-6", [2.0, 10.0, 0.10, 2.5, 4.0]),
];

pub(super) fn row(name: &str) -> Option<[f64; 5]> {
    PRICES.iter().find(|(m, _)| *m == name).map(|(_, p)| *p)
}

pub(super) fn price_row(model: &Option<Text>) -> R<String> {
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

/// The figures of an open request: cost, recorded cost, live, unpriced.
pub(super) fn figures_of(r: &Req) -> R<(f64, f64, i64, i64)> {
    let chars: usize = r.blocks.iter().map(Vec::len).sum();
    let est = (chars as f64 / CHARS_PER_TOKEN) as i128;
    let cost = usd_of(&r.model, r, r.out.max(est))?;
    let recorded = usd_of(&r.model, r, r.out)?;
    let synthetic = r.model.as_ref().is_some_and(|m| text::eq(m, "<synthetic>"));
    let live = !synthetic || r.inp + r.out + r.cr + r.cw != 0;
    let unpriced = live && row(&price_row(&r.model)?).is_none();
    Ok((cost, recorded, i64::from(live), i64::from(unpriced)))
}
