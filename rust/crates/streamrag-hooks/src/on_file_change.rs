//! PostToolUse hook: feeds file edits to the daemon for incremental graph updates.
//!
//! Triggered on Edit/Write/MultiEdit/NotebookEdit. Reads JSON from stdin
//! to extract the file_path, reads the file's current content, and sends a
//! `process_change` command to the daemon. Outputs JSON to stdout.

use serde::{Deserialize, Serialize};
use std::path::Path;

use streamrag_core::builtins::SUPPORTED_EXTENSIONS;

/// Tools that trigger the on_file_change hook.
const TRIGGER_TOOLS: &[&str] = &["Edit", "Write", "MultiEdit", "NotebookEdit"];

/// Input data read from stdin.
#[derive(Debug, Clone, Deserialize)]
pub struct HookInput {
    #[serde(default)]
    pub tool_name: String,
    #[serde(default)]
    pub tool_input: ToolInput,
    #[serde(default)]
    pub session_id: Option<String>,
    #[serde(default)]
    pub project_path: Option<String>,
}

/// The tool_input sub-object containing the file_path.
#[derive(Debug, Clone, Default, Deserialize)]
pub struct ToolInput {
    #[serde(default)]
    pub file_path: Option<String>,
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

    pub fn with_message(msg: String) -> Self {
        Self {
            system_message: Some(msg),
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

/// Normalize a file path: compute relative path from project root if absolute,
/// or compute absolute path from project root if relative.
/// Returns (relative_path, absolute_path).
pub fn normalize_paths(file_path: &str, project_path: &str) -> (String, String) {
    let path = Path::new(file_path);

    if path.is_absolute() && !project_path.is_empty() {
        // file_path is absolute -- compute relative path from project root
        let base = Path::new(project_path);
        let rel_path = match path.strip_prefix(base) {
            Ok(rel) => rel.to_string_lossy().to_string(),
            Err(_) => file_path.to_string(),
        };
        (rel_path, file_path.to_string())
    } else if !path.is_absolute() && !project_path.is_empty() {
        // file_path is relative -- use project_path to construct absolute path
        let abs_path = Path::new(project_path).join(path);
        let abs_file_path = abs_path.to_string_lossy().to_string();
        (file_path.to_string(), abs_file_path)
    } else {
        // No project_path available or file_path is already what we have
        (file_path.to_string(), file_path.to_string())
    }
}

/// Main entry point for the on_file_change hook.
pub fn run() -> Result<(), Box<dyn std::error::Error>> {
    let input = match parse_input() {
        Some(input) => input,
        None => {
            print_output(&HookOutput::empty());
            return Ok(());
        }
    };

    // Check tool name
    if !TRIGGER_TOOLS.contains(&input.tool_name.as_str()) {
        print_output(&HookOutput::empty());
        return Ok(());
    }

    // Get file path
    let _file_path = match &input.tool_input.file_path {
        Some(fp) if !fp.is_empty() => fp.clone(),
        _ => {
            print_output(&HookOutput::empty());
            return Ok(());
        }
    };

    // Check if supported file type
    if !is_supported_file(&_file_path) {
        print_output(&HookOutput::empty());
        return Ok(());
    }

    // No daemon available -- output empty JSON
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
        assert!(is_supported_file("index.tsx"));
        assert!(is_supported_file("Main.java"));
        assert!(is_supported_file("util.cpp"));
        assert!(is_supported_file("util.c"));
        assert!(!is_supported_file("README.md"));
        assert!(!is_supported_file("data.json"));
        assert!(!is_supported_file("style.css"));
    }

    #[test]
    fn test_normalize_paths_absolute() {
        let (rel, abs) = normalize_paths("/home/user/project/src/main.py", "/home/user/project");
        assert_eq!(rel, "src/main.py");
        assert_eq!(abs, "/home/user/project/src/main.py");
    }

    #[test]
    fn test_normalize_paths_relative_with_project() {
        let (rel, abs) = normalize_paths("src/main.py", "/home/user/project");
        assert_eq!(rel, "src/main.py");
        assert_eq!(abs, "/home/user/project/src/main.py");
    }

    #[test]
    fn test_normalize_paths_relative_no_project() {
        let (rel, abs) = normalize_paths("src/main.py", "");
        assert_eq!(rel, "src/main.py");
        assert_eq!(abs, "src/main.py");
    }

    #[test]
    fn test_normalize_paths_outside_project() {
        let (rel, abs) = normalize_paths("/other/path/main.py", "/home/user/project");
        assert_eq!(rel, "/other/path/main.py");
        assert_eq!(abs, "/other/path/main.py");
    }

    #[test]
    fn test_parse_input_valid() {
        let input = parse_input_from_str(
            r#"{"tool_name":"Edit","tool_input":{"file_path":"src/lib.rs"}}"#,
        ).unwrap();
        assert_eq!(input.tool_name, "Edit");
        assert_eq!(input.tool_input.file_path.as_deref(), Some("src/lib.rs"));
    }

    #[test]
    fn test_parse_input_empty_string() {
        assert!(parse_input_from_str("").is_none());
    }

    #[test]
    fn test_parse_input_invalid_json() {
        assert!(parse_input_from_str("not json").is_none());
    }

    #[test]
    fn test_parse_input_with_session_and_project() {
        let input = parse_input_from_str(
            r#"{"tool_name":"Write","tool_input":{"file_path":"a.py"},"session_id":"sess1","project_path":"/tmp/proj"}"#,
        ).unwrap();
        assert_eq!(input.session_id.as_deref(), Some("sess1"));
        assert_eq!(input.project_path.as_deref(), Some("/tmp/proj"));
    }

    #[test]
    fn test_trigger_tools() {
        assert!(TRIGGER_TOOLS.contains(&"Edit"));
        assert!(TRIGGER_TOOLS.contains(&"Write"));
        assert!(TRIGGER_TOOLS.contains(&"MultiEdit"));
        assert!(TRIGGER_TOOLS.contains(&"NotebookEdit"));
        assert!(!TRIGGER_TOOLS.contains(&"Read"));
        assert!(!TRIGGER_TOOLS.contains(&"Grep"));
    }

    #[test]
    fn test_hook_output_empty_serialization() {
        let output = HookOutput::empty();
        let json = serde_json::to_string(&output).unwrap();
        assert_eq!(json, "{}");
    }

    #[test]
    fn test_hook_output_with_message_serialization() {
        let output = HookOutput::with_message("StreamRAG: 3 ops".to_string());
        let json = serde_json::to_string(&output).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&json).unwrap();
        assert_eq!(parsed["systemMessage"], "StreamRAG: 3 ops");
    }
}
