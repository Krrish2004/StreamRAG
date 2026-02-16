//! UserPromptSubmit hook: injects graph-aware planning context before Claude plans.
//!
//! When the user asks a code relationship question (e.g., "what breaks if I
//! refactor X?"), this hook provides relevant graph context BEFORE Claude starts
//! exploring, so it can go straight to the right files instead of grepping blindly.

use serde::{Deserialize, Serialize};

/// Minimum prompt length to consider for classification.
const MIN_PROMPT_LENGTH: usize = 5;

/// Maximum characters for graph context output.
#[allow(dead_code)]
const MAX_OUTPUT_CHARS: usize = 500;

/// Input data read from stdin.
#[derive(Debug, Clone, Deserialize)]
pub struct HookInput {
    #[serde(default)]
    pub hook_event_name: Option<String>,
    #[serde(default)]
    pub user_prompt: Option<String>,
    #[serde(default)]
    pub session_id: Option<String>,
    #[serde(default)]
    pub project_path: Option<String>,
}

/// Output produced by this hook.
#[derive(Debug, Clone, Serialize)]
pub struct HookOutput {
    #[serde(rename = "systemMessage", skip_serializing_if = "Option::is_none")]
    pub system_message: Option<String>,
}

impl HookOutput {
    pub fn empty() -> Self {
        Self { system_message: None }
    }

    pub fn with_context(msg: String) -> Self {
        Self {
            system_message: Some(msg),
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

/// Extract tokens from a user prompt for entity scanning.
/// Splits on whitespace and common punctuation, returning tokens >= 2 chars.
#[allow(dead_code)]
pub(crate) fn extract_tokens(prompt: &str) -> Vec<String> {
    let mut tokens = Vec::new();
    let mut current = String::new();
    for ch in prompt.chars() {
        if ch.is_alphanumeric() || ch == '_' || ch == '.' || ch == '/' {
            current.push(ch);
        } else {
            if current.len() >= 2 {
                let trimmed = current.trim_matches(&['.', '/'][..]).to_string();
                if trimmed.len() >= 2 {
                    tokens.push(trimmed);
                }
            }
            current.clear();
        }
    }
    if current.len() >= 2 {
        let trimmed = current.trim_matches(&['.', '/'][..]).to_string();
        if trimmed.len() >= 2 {
            tokens.push(trimmed);
        }
    }
    tokens
}

/// Main entry point for the pre_user_prompt hook.
pub fn run() -> Result<(), Box<dyn std::error::Error>> {
    let input = match parse_input() {
        Some(input) => input,
        None => {
            print_output(&HookOutput::empty());
            return Ok(());
        }
    };

    // Only trigger on UserPromptSubmit events
    match input.hook_event_name.as_deref() {
        Some("UserPromptSubmit") => { /* continue */ },
        _ => {
            print_output(&HookOutput::empty());
            return Ok(());
        }
    }

    // Get user prompt
    let _user_prompt = match &input.user_prompt {
        Some(p) if p.len() >= MIN_PROMPT_LENGTH => p.clone(),
        _ => {
            print_output(&HookOutput::empty());
            return Ok(());
        }
    };

    // No daemon available -- no context to inject
    print_output(&HookOutput::empty());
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
    use streamrag_core::classify::classify_explore_prompt;

    #[test]
    fn test_extract_tokens_simple() {
        let tokens = extract_tokens("what breaks if I change process_change?");
        assert!(tokens.contains(&"what".to_string()));
        assert!(tokens.contains(&"breaks".to_string()));
        assert!(tokens.contains(&"change".to_string()));
        assert!(tokens.contains(&"process_change".to_string()));
    }

    #[test]
    fn test_extract_tokens_with_paths() {
        let tokens = extract_tokens("look at src/bridge.py and main.rs");
        assert!(tokens.contains(&"src/bridge.py".to_string()));
        assert!(tokens.contains(&"main.rs".to_string()));
    }

    #[test]
    fn test_extract_tokens_short_filtered() {
        let tokens = extract_tokens("a b cd ef");
        assert!(!tokens.contains(&"a".to_string()));
        assert!(!tokens.contains(&"b".to_string()));
        assert!(tokens.contains(&"cd".to_string()));
        assert!(tokens.contains(&"ef".to_string()));
    }

    #[test]
    fn test_extract_tokens_empty() {
        let tokens = extract_tokens("");
        assert!(tokens.is_empty());
    }

    #[test]
    fn test_extract_tokens_dotted() {
        let tokens = extract_tokens("import streamrag.bridge.DeltaGraphBridge");
        assert!(tokens.contains(&"import".to_string()));
        assert!(tokens.contains(&"streamrag.bridge.DeltaGraphBridge".to_string()));
    }

    #[test]
    fn test_truncate_output_short() {
        let short = "hello";
        assert_eq!(truncate_output(short), short);
    }

    #[test]
    fn test_truncate_output_long() {
        let long = "x".repeat(1000);
        let result = truncate_output(&long);
        // MAX_OUTPUT_CHARS is 500, so 1000 chars should be truncated
        assert!(result.len() < 1000);
        assert!(result.ends_with("... (truncated)"));
    }

    #[test]
    fn test_truncate_output_exceeds_limit() {
        let long = "x".repeat(600);
        let result = truncate_output(&long);
        assert!(result.len() < 600);
        assert!(result.ends_with("... (truncated)"));
    }

    #[test]
    fn test_parse_input_user_prompt() {
        let input = parse_input_from_str(
            r#"{"hook_event_name":"UserPromptSubmit","user_prompt":"what calls process_change?"}"#,
        ).unwrap();
        assert_eq!(
            input.hook_event_name.as_deref(),
            Some("UserPromptSubmit")
        );
        assert_eq!(
            input.user_prompt.as_deref(),
            Some("what calls process_change?")
        );
    }

    #[test]
    fn test_parse_input_empty_string() {
        assert!(parse_input_from_str("").is_none());
    }

    #[test]
    fn test_parse_input_short_prompt() {
        let input = parse_input_from_str(
            r#"{"hook_event_name":"UserPromptSubmit","user_prompt":"hi"}"#,
        ).unwrap();
        // Prompt is too short (< MIN_PROMPT_LENGTH)
        assert!(input.user_prompt.unwrap().len() < MIN_PROMPT_LENGTH);
    }

    #[test]
    fn test_hook_output_empty_serialization() {
        let output = HookOutput::empty();
        let json = serde_json::to_string(&output).unwrap();
        assert_eq!(json, "{}");
    }

    #[test]
    fn test_hook_output_with_context_serialization() {
        let output = HookOutput::with_context("[StreamRAG] Relevant graph context:\nfoo".to_string());
        let json = serde_json::to_string(&output).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&json).unwrap();
        assert!(parsed["systemMessage"].as_str().unwrap().contains("StreamRAG"));
    }

    #[test]
    fn test_classify_relationship_query() {
        // Verify the classify function works with typical user prompts
        let result = classify_explore_prompt("find all usages of process_change");
        assert!(result.is_some());
        let (cmd, args) = result.unwrap();
        assert_eq!(cmd, "callers");
        assert_eq!(args, vec!["process_change"]);
    }

    #[test]
    fn test_classify_non_relationship_query() {
        let result = classify_explore_prompt("how does this project work?");
        assert!(result.is_none());
    }
}
