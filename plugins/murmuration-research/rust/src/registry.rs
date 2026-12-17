//! `registry`: the lean front of `scripts/registry.py` (one line per started subagent in `<store>/agents.jsonl`).
//!
//! Only a SubagentStart of an agent with an id registers anything; every other event is silent here without starting Python. That event is handed to the Python script,
//! which reads the brief for the leaf and writes the line: the answer and the file are the script's, byte for byte.

use crate::hook::{Stop, R};
use crate::json::Value;
use crate::text::eq;

/// `Ok(None)`: nothing to do; `Err(Stop::Delegate)`: the Python script registers the agent.
pub(crate) fn run(event: &Value) -> R<Option<String>> {
    let started = matches!(event.get("hook_event_name"), Some(Value::Str(s)) if eq(s, "SubagentStart"));
    let has_id = matches!(event.get("agent_id"), Some(Value::Str(s)) if !s.is_empty());
    if started && has_id {
        Err(Stop::Delegate)
    } else {
        Ok(None)
    }
}

#[cfg(test)]
mod tests {
    use super::run;
    use crate::hook::Stop;
    use crate::json::loads;

    fn verdict(event: &str) -> &'static str {
        match run(&loads(event).expect("json")) {
            Ok(None) => "silent",
            Err(Stop::Delegate) => "python",
            _ => "other",
        }
    }

    #[test]
    fn only_the_start_of_an_agent_with_an_id_goes_to_python() {
        assert_eq!(verdict(r#"{"hook_event_name":"SubagentStart","agent_id":"a1"}"#), "python");
        for e in [r#"{"hook_event_name":"SubagentStart"}"#, r#"{"hook_event_name":"SubagentStart","agent_id":""}"#, r#"{"hook_event_name":"SubagentStart","agent_id":7}"#,
                  r#"{"hook_event_name":"SubagentStop","agent_id":"a1"}"#, "[]", "null"] {
            assert_eq!(verdict(e), "silent", "{e}");
        }
    }
}
