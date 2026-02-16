//! PreToolUse hook: suggests graph queries instead of blind exploration.
//!
//! Triggered on Task (Explore) and Grep. Classifies the user's prompt or grep
//! pattern as a relationship query that the code graph can answer directly, and
//! injects graph context or a hint to use the StreamRAG query tool.

use serde::{Deserialize, Serialize};

use streamrag_core::classify::{
    build_command_str, classify_explore_prompt, classify_grep_pattern, command_description,
};

/// Input data read from stdin.
#[derive(Debug, Clone, Deserialize)]
pub struct HookInput {
    #[serde(default)]
    pub tool_name: String,
    #[serde(default)]
    pub tool_input: serde_json::Value,
    #[serde(default)]
    pub session_id: Option<String>,
    #[serde(default)]
    pub project_path: Option<String>,
}

/// Output produced by this hook.
#[derive(Debug, Clone, Serialize)]
pub struct HookOutput {
    #[serde(rename = "suppressOutput")]
    pub suppress_output: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub message: Option<String>,
}

impl HookOutput {
    pub fn empty() -> Self {
        Self {
            suppress_output: false,
            message: None,
        }
    }

    pub fn with_suggestion(msg: String) -> Self {
        Self {
            suppress_output: false,
            message: Some(msg),
        }
    }
}

/// Parse the hook input from a raw JSON string.
pub(crate) fn parse_input_from_str(raw: &str) -> Option<HookInput> {
    serde_json::from_str(raw).ok()
}

/// Parse the hook input from stdin (Claude Code pipes JSON via stdin).
pub(crate) fn parse_input() -> Option<HookInput> {
    use std::io::Read;
    let mut raw = String::new();
    std::io::stdin().read_to_string(&mut raw).ok()?;
    parse_input_from_str(&raw)
}

/// Classify a Task/Explore tool invocation.
/// Returns (command, args) if the prompt matches a relationship query pattern.
pub(crate) fn classify_task(tool_input: &serde_json::Value) -> Option<(String, Vec<String>)> {
    let subagent_type = tool_input
        .get("subagent_type")
        .and_then(|v| v.as_str())
        .unwrap_or("");
    if !subagent_type.eq_ignore_ascii_case("explore") {
        return None;
    }

    let prompt = tool_input
        .get("prompt")
        .and_then(|v| v.as_str())
        .unwrap_or("");
    let description = tool_input
        .get("description")
        .and_then(|v| v.as_str())
        .unwrap_or("");

    if prompt.is_empty() && description.is_empty() {
        return None;
    }

    if !prompt.is_empty() {
        if let Some(result) = classify_explore_prompt(prompt) {
            return Some(result);
        }
    }

    if !description.is_empty() {
        if let Some(result) = classify_explore_prompt(description) {
            return Some(result);
        }
    }

    None
}

/// Classify a Grep tool invocation.
/// Returns (command, name) if the grep pattern matches a relationship query.
pub(crate) fn classify_grep(tool_input: &serde_json::Value) -> Option<(String, String)> {
    let pattern = tool_input
        .get("pattern")
        .and_then(|v| v.as_str())
        .unwrap_or("");
    if pattern.is_empty() {
        return None;
    }
    classify_grep_pattern(pattern)
}

/// Maximum characters for graph context output.
#[allow(dead_code)]
const MAX_OUTPUT_CHARS: usize = 2000;

/// Truncate output if it exceeds the limit.
#[allow(dead_code)]
fn truncate_output(output: &str) -> String {
    if output.len() > MAX_OUTPUT_CHARS {
        let mut end = MAX_OUTPUT_CHARS;
        while !output.is_char_boundary(end) {
            end -= 1;
        }
        format!("{}\n... (truncated)", &output[..end])
    } else {
        output.to_string()
    }
}

/// Main entry point for the pre_explore_redirect hook.
pub fn run() -> Result<(), Box<dyn std::error::Error>> {
    let input = match parse_input() {
        Some(input) => input,
        None => {
            print_output(&HookOutput::empty());
            return Ok(());
        }
    };

    // Only trigger on Task or Grep
    if input.tool_name != "Task" && input.tool_name != "Grep" {
        print_output(&HookOutput::empty());
        return Ok(());
    }

    // Classify the tool invocation
    let classification = if input.tool_name == "Task" {
        classify_task(&input.tool_input)
    } else {
        classify_grep(&input.tool_input).map(|(cmd, name)| (cmd, vec![name]))
    };

    let (command, args) = match classification {
        Some(c) => c,
        None => {
            print_output(&HookOutput::empty());
            return Ok(());
        }
    };

    // Provide a hint based on classification
    if input.tool_name == "Grep" && args.len() == 1 {
        let cmd_str = build_command_str(&command, &args);
        let msg = format!(
            "[StreamRAG Hint] Looking for {} `{}`? Try:\n  {}",
            command_description(&command),
            args[0],
            cmd_str
        );
        print_output(&HookOutput::with_suggestion(msg));
    } else {
        let cmd_str = build_command_str(&command, &args);
        let msg = format!(
            "[StreamRAG] This query can be answered from the code graph.\nRun: {}",
            cmd_str
        );
        print_output(&HookOutput::with_suggestion(msg));
    }

    Ok(())
}

fn print_output(output: &HookOutput) {
    if let Ok(json) = serde_json::to_string(output) {
        println!("{}", json);
    } else {
        println!("{{}}");
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_classify_task_explore_callers() {
        let tool_input = serde_json::json!({
            "subagent_type": "explore",
            "prompt": "find all usages of process_change"
        });
        let result = classify_task(&tool_input);
        assert!(result.is_some());
        let (cmd, args) = result.unwrap();
        assert_eq!(cmd, "callers");
        assert_eq!(args, vec!["process_change"]);
    }

    #[test]
    fn test_classify_task_non_explore() {
        let tool_input = serde_json::json!({
            "subagent_type": "code",
            "prompt": "find all usages of process_change"
        });
        assert!(classify_task(&tool_input).is_none());
    }

    #[test]
    fn test_classify_task_no_match() {
        let tool_input = serde_json::json!({
            "subagent_type": "explore",
            "prompt": "how does this codebase work?"
        });
        assert!(classify_task(&tool_input).is_none());
    }

    #[test]
    fn test_classify_task_description_fallback() {
        let tool_input = serde_json::json!({
            "subagent_type": "explore",
            "prompt": "",
            "description": "find dead code"
        });
        let result = classify_task(&tool_input);
        assert!(result.is_some());
        let (cmd, _) = result.unwrap();
        assert_eq!(cmd, "dead");
    }

    #[test]
    fn test_classify_task_impact() {
        let tool_input = serde_json::json!({
            "subagent_type": "explore",
            "prompt": "impact of changing bridge.py"
        });
        let result = classify_task(&tool_input);
        assert!(result.is_some());
        let (cmd, args) = result.unwrap();
        assert_eq!(cmd, "impact");
        assert_eq!(args, vec!["bridge.py"]);
    }

    #[test]
    fn test_classify_grep_function_call() {
        let tool_input = serde_json::json!({ "pattern": "process_change(" });
        let result = classify_grep(&tool_input);
        assert!(result.is_some());
        let (cmd, name) = result.unwrap();
        assert_eq!(cmd, "callers");
        assert_eq!(name, "process_change");
    }

    #[test]
    fn test_classify_grep_import() {
        let tool_input = serde_json::json!({ "pattern": "from streamrag.bridge import" });
        let result = classify_grep(&tool_input);
        assert!(result.is_some());
        let (cmd, _) = result.unwrap();
        assert_eq!(cmd, "rdeps");
    }

    #[test]
    fn test_classify_grep_no_match() {
        let tool_input = serde_json::json!({ "pattern": "TODO:" });
        assert!(classify_grep(&tool_input).is_none());
    }

    #[test]
    fn test_classify_grep_empty_pattern() {
        let tool_input = serde_json::json!({ "pattern": "" });
        assert!(classify_grep(&tool_input).is_none());
    }

    #[test]
    fn test_truncate_output_short() {
        let short = "hello world";
        assert_eq!(truncate_output(short), short);
    }

    #[test]
    fn test_truncate_output_long() {
        let long = "a".repeat(3000);
        let result = truncate_output(&long);
        assert!(result.len() < 3000);
        assert!(result.ends_with("... (truncated)"));
    }

    #[test]
    fn test_hook_output_empty_serialization() {
        let output = HookOutput::empty();
        let json = serde_json::to_string(&output).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&json).unwrap();
        assert_eq!(parsed["suppressOutput"], false);
        assert!(parsed.get("message").is_none());
    }

    #[test]
    fn test_hook_output_with_suggestion_serialization() {
        let output =
            HookOutput::with_suggestion("[StreamRAG] Graph context:\nfoo -> bar".to_string());
        let json = serde_json::to_string(&output).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&json).unwrap();
        assert_eq!(parsed["suppressOutput"], false);
        assert!(parsed["message"].as_str().unwrap().contains("StreamRAG"));
    }

    #[test]
    fn test_parse_input_task() {
        let input = parse_input_from_str(
            r#"{"tool_name":"Task","tool_input":{"subagent_type":"explore","prompt":"find usages of foo"}}"#,
        ).unwrap();
        assert_eq!(input.tool_name, "Task");
    }

    #[test]
    fn test_parse_input_grep() {
        let input = parse_input_from_str(
            r#"{"tool_name":"Grep","tool_input":{"pattern":"process_change("}}"#,
        ).unwrap();
        assert_eq!(input.tool_name, "Grep");
    }
}
