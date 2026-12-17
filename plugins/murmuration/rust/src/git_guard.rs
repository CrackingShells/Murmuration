//! `git_guard`: the lean front of `scripts/git_guard.py` (the PreToolUse deny of the git commands that destroy work).
//!
//! Almost every Bash command has no git in it. A command that spells no `git` (any letter case), and none of the characters a shell can build the word from
//! (quotes, a backslash, `$`, a backtick, a glob or a brace), cannot run git, so it is allowed here without starting Python. Every other command, and every
//! git MCP tool, is handed to the Python script, which reads the command and asks git about the work tree: the answer is the script's, byte for byte.

use crate::hook::{Stop, R};
use crate::json::Value;
use crate::text::{cp, eq, string};

/// The characters that can build a command name out of text that does not spell it.
const BUILDERS: [char; 9] = ['\'', '"', '\\', '$', '`', '?', '*', '[', '{'];

fn spells_git(t: &[u32]) -> bool {
    t.windows(3).any(|w| w.iter().zip(['g', 'i', 't']).all(|(&c, l)| c == cp(l) || c == cp(l.to_ascii_uppercase())))
}

/// `Ok(None)`: nothing to say (allowed); `Err(Stop::Delegate)`: the Python script decides.
pub(crate) fn run(event: &Value) -> R<Option<String>> {
    if !matches!(event.get("hook_event_name"), Some(Value::Str(s)) if eq(s, "PreToolUse")) {
        return Ok(None);
    }
    let (Some(Value::Str(name)), Some(Value::Obj(_))) = (event.get("tool_name"), event.get("tool_input")) else {
        return Ok(None);
    };
    if eq(name, "Bash") {
        let Some(Value::Str(command)) = event.get("tool_input").and_then(|i| i.get("command")) else {
            return Ok(None);
        };
        let builds = command.iter().any(|&c| BUILDERS.iter().any(|&b| c == cp(b)));
        return if builds || spells_git(command) { Err(Stop::Delegate) } else { Ok(None) };
    }
    let n = string(name);
    if n.starts_with("mcp__") && n.contains("__git_") {
        return Err(Stop::Delegate);
    }
    Ok(None)
}

#[cfg(test)]
mod tests {
    use super::run;
    use crate::hook::Stop;
    use crate::json::loads;

    fn verdict(tool: &str, input: &str) -> &'static str {
        let event = loads(&format!(r#"{{"hook_event_name":"PreToolUse","tool_name":"{tool}","tool_input":{input}}}"#)).expect("json");
        match run(&event) {
            Ok(None) => "allow",
            Err(Stop::Delegate) => "python",
            _ => "other",
        }
    }

    #[test]
    fn commands_without_git_or_a_way_to_spell_it_are_allowed_here() {
        for c in ["ls -la", "echo hello", "make test", "cargo build --release", ""] {
            assert_eq!(verdict("Bash", &format!(r#"{{"command":"{c}"}}"#)), "allow", "{c}");
        }
    }

    #[test]
    fn everything_that_could_be_git_goes_to_python() {
        for c in ["git stash", "GIT stash", "/usr/bin/git x", "g'i't stash", "g\\\\it stash", "g${E}it x", "gi? stash", "g[i]t x", "g{i,}t x", "echo `x`"] {
            assert_eq!(verdict("Bash", &format!(r#"{{"command":"{c}"}}"#)), "python", "{c}");
        }
        assert_eq!(verdict("mcp__git-cmds__git_push", "{}"), "python");
    }

    #[test]
    fn other_tools_and_shapes_are_silent() {
        assert_eq!(verdict("Read", r#"{"file_path":"git"}"#), "allow");
        assert_eq!(verdict("Bash", r#"{"command":5}"#), "allow");
        assert_eq!(verdict("mcp__x__status", "{}"), "allow");
        assert_eq!(verdict("Bash", r#""git stash""#), "allow");
    }
}
