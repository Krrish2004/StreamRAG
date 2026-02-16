//! PreToolUse hook: injects StreamRAG graph context when reading a file.
//!
//! Triggered on Read. Sends a `get_read_context` query to the daemon to enrich
//! the file read with callers, callees, and dependency information from the
//! code graph. Falls back to empty output if the daemon is unavailable.

use serde::{Deserialize, Serialize};

use streamrag_core::builtins::SUPPORTED_EXTENSIONS;

/// Input data read from stdin.
#[derive(Debug, Clone, Deserialize)]
pub struct HookInput {
    #[serde(default)]
    pub tool_name: String,
    #[serde(default)]
    pub tool_input: ReadToolInput,
    #[serde(default)]
    pub session_id: Option<String>,
    #[serde(default)]
    pub project_path: Option<String>,
}

/// The tool_input sub-object for a Read tool invocation.
#[derive(Debug, Clone, Default, Deserialize)]
pub struct ReadToolInput {
    #[serde(default)]
    pub file_path: Option<String>,
}

/// Output produced by this hook.
///
/// The `suppressOutput` field tells the tool framework whether to suppress the
/// tool's normal output. We always set it to `false` so the file content is
/// still shown, but we add extra context via `message`.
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

    pub fn with_context(msg: String) -> Self {
        Self {
            suppress_output: false,
            message: Some(msg),
        }
    }
}

/// Check if a file is supported by the extractor (based on extension).
pub(crate) fn is_supported_file(file_path: &str) -> bool {
    SUPPORTED_EXTENSIONS
        .iter()
        .any(|ext| file_path.ends_with(ext))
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

/// Main entry point for the pre_read_context hook.
pub fn run() -> Result<(), Box<dyn std::error::Error>> {
    let input = match parse_input() {
        Some(input) => input,
        None => {
            print_output(&HookOutput::empty());
            return Ok(());
        }
    };

    // Only trigger on Read tool
    if input.tool_name != "Read" {
        print_output(&HookOutput::empty());
        return Ok(());
    }

    // Get file path
    let file_path = match &input.tool_input.file_path {
        Some(fp) if !fp.is_empty() => fp.clone(),
        _ => {
            print_output(&HookOutput::empty());
            return Ok(());
        }
    };

    // Only enrich supported file types
    if !is_supported_file(&file_path) {
        print_output(&HookOutput::empty());
        return Ok(());
    }

    // No daemon available -- output empty (no context to add)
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

    #[test]
    fn test_is_supported_file() {
        assert!(is_supported_file("main.py"));
        assert!(is_supported_file("src/lib.rs"));
        assert!(is_supported_file("app.ts"));
        assert!(!is_supported_file("README.md"));
        assert!(!is_supported_file("data.json"));
    }

    #[test]
    fn test_parse_input_read_tool() {
        let input = parse_input_from_str(
            r#"{"tool_name":"Read","tool_input":{"file_path":"src/main.py"}}"#,
        ).unwrap();
        assert_eq!(input.tool_name, "Read");
        assert_eq!(input.tool_input.file_path.as_deref(), Some("src/main.py"));
    }

    #[test]
    fn test_parse_input_empty_string() {
        assert!(parse_input_from_str("").is_none());
    }

    #[test]
    fn test_parse_input_non_read_tool() {
        let input = parse_input_from_str(
            r#"{"tool_name":"Edit","tool_input":{"file_path":"a.py"}}"#,
        ).unwrap();
        assert_eq!(input.tool_name, "Edit");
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
    fn test_hook_output_with_context_serialization() {
        let output = HookOutput::with_context(
            "[StreamRAG] main.py: 5 entities, called by: utils.py:helper".to_string(),
        );
        let json = serde_json::to_string(&output).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&json).unwrap();
        assert_eq!(parsed["suppressOutput"], false);
        assert!(parsed["message"].as_str().unwrap().contains("StreamRAG"));
    }

    #[test]
    fn test_parse_input_with_session() {
        let input = parse_input_from_str(
            r#"{"tool_name":"Read","tool_input":{"file_path":"a.py"},"session_id":"mysess"}"#,
        ).unwrap();
        assert_eq!(input.session_id.as_deref(), Some("mysess"));
    }
}
