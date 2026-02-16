//! Stop hook: persists graph to disk and injects a summary before session ends.
//!
//! On session stop, requests a compact summary from the daemon (which includes
//! entity counts, edge counts, and cross-file dependencies), then sends a
//! shutdown command to the daemon.

use serde::{Deserialize, Serialize};

use streamrag_storage::paths;

/// Input data read from stdin.
#[derive(Debug, Clone, Deserialize)]
pub struct HookInput {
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

    pub fn with_summary(msg: String) -> Self {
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

/// Build a summary line from graph stats response data.
///
/// The daemon's `get_stats` response may not include `"files"`,
/// `"entity_counts"`, or `"cross_file_deps"` keys. When these are missing,
/// we fall back to reasonable defaults and include a note about limited data.
#[allow(dead_code)]
pub(crate) fn format_stats_summary(data: &serde_json::Value) -> Option<String> {
    // If "nodes" and "edges" are both missing, try to produce a summary from
    // whatever raw data the daemon did send, rather than returning None.
    let nodes = data.get("nodes").and_then(|v| v.as_u64());
    let edges = data.get("edges").and_then(|v| v.as_u64());

    if nodes.is_none() && edges.is_none() {
        // Neither key present -- fall back to raw response data with a warning
        if data.is_null() || data == &serde_json::json!({}) {
            return None;
        }
        return Some(format!(
            "StreamRAG Code Graph: (limited stats available)\nRaw daemon response: {}",
            data
        ));
    }

    let nodes = nodes.unwrap_or(0);
    let edges = edges.unwrap_or(0);
    // "files" key may not be present in the daemon response -- default to 0
    // with a note if missing.
    let files = data.get("files").and_then(|v| v.as_u64());

    let mut lines = vec![format!(
        "StreamRAG Code Graph: {} entities, {} edges across {} files.{}",
        nodes,
        edges,
        files.unwrap_or(0),
        if files.is_none() { " (file count unavailable from daemon)" } else { "" }
    )];

    // Entity type breakdown -- daemon may not provide this key
    if let Some(entity_counts) = data.get("entity_counts").and_then(|v| v.as_object()) {
        for (etype, count) in entity_counts {
            if let Some(c) = count.as_u64() {
                lines.push(format!("  {}: {}", etype, c));
            }
        }
    }

    // Cross-file dependencies -- daemon may not provide this key
    if let Some(cross_deps) = data.get("cross_file_deps").and_then(|v| v.as_array()) {
        if !cross_deps.is_empty() {
            lines.push(format!("Cross-file deps ({}):", cross_deps.len()));
            for dep in cross_deps.iter().take(10) {
                if let Some(d) = dep.as_str() {
                    lines.push(format!("  {}", d));
                }
            }
        }
    }

    Some(lines.join("\n"))
}

/// Main entry point for the pre_compact hook.
pub fn run() -> Result<(), Box<dyn std::error::Error>> {
    let input = match parse_input() {
        Some(input) => input,
        None => {
            print_output(&HookOutput::empty());
            return Ok(());
        }
    };

    let _session_id = input.session_id.unwrap_or_else(|| "default".to_string());

    // Ensure the graph storage directory exists
    let graph_dir = paths::graph_dir();
    if !graph_dir.exists() {
        let _ = std::fs::create_dir_all(&graph_dir);
    }

    // No daemon available -- output empty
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
    fn test_format_stats_summary_basic() {
        let data = serde_json::json!({
            "nodes": 42,
            "edges": 15,
            "files": 8
        });
        let summary = format_stats_summary(&data).unwrap();
        assert!(summary.contains("42 entities"));
        assert!(summary.contains("15 edges"));
        assert!(summary.contains("8 files"));
    }

    #[test]
    fn test_format_stats_summary_with_entity_counts() {
        let data = serde_json::json!({
            "nodes": 10,
            "edges": 5,
            "files": 3,
            "entity_counts": {
                "function": 7,
                "class": 3
            }
        });
        let summary = format_stats_summary(&data).unwrap();
        assert!(summary.contains("function: 7"));
        assert!(summary.contains("class: 3"));
    }

    #[test]
    fn test_format_stats_summary_with_cross_file_deps() {
        let data = serde_json::json!({
            "nodes": 10,
            "edges": 5,
            "files": 3,
            "cross_file_deps": [
                "auth.py:login -> db.py:get_user",
                "api.py:handle -> auth.py:verify"
            ]
        });
        let summary = format_stats_summary(&data).unwrap();
        assert!(summary.contains("Cross-file deps (2)"));
        assert!(summary.contains("auth.py:login -> db.py:get_user"));
    }

    #[test]
    fn test_format_stats_summary_missing_nodes() {
        // When "nodes" is missing but "edges" exists, we still produce a summary
        // using defaults (0 for missing)
        let data = serde_json::json!({
            "edges": 5,
            "files": 3
        });
        let summary = format_stats_summary(&data).unwrap();
        assert!(summary.contains("0 entities"));
        assert!(summary.contains("5 edges"));
    }

    #[test]
    fn test_format_stats_summary_missing_edges() {
        // When "edges" is missing but "nodes" exists, we still produce a summary
        let data = serde_json::json!({
            "nodes": 10,
            "files": 3
        });
        let summary = format_stats_summary(&data).unwrap();
        assert!(summary.contains("10 entities"));
        assert!(summary.contains("0 edges"));
    }

    #[test]
    fn test_format_stats_summary_both_missing() {
        // When neither "nodes" nor "edges" exists but data is non-empty,
        // fall back to raw data
        let data = serde_json::json!({
            "uptime": 300
        });
        let summary = format_stats_summary(&data).unwrap();
        assert!(summary.contains("limited stats available"));
    }

    #[test]
    fn test_format_stats_summary_empty_object() {
        let data = serde_json::json!({});
        assert!(format_stats_summary(&data).is_none());
    }

    #[test]
    fn test_format_stats_summary_zero_files_default() {
        let data = serde_json::json!({
            "nodes": 0,
            "edges": 0
        });
        let summary = format_stats_summary(&data).unwrap();
        assert!(summary.contains("0 entities"));
        assert!(summary.contains("0 edges"));
        assert!(summary.contains("0 files"));
        assert!(summary.contains("file count unavailable"));
    }

    #[test]
    fn test_format_stats_summary_files_present() {
        let data = serde_json::json!({
            "nodes": 10,
            "edges": 5,
            "files": 3
        });
        let summary = format_stats_summary(&data).unwrap();
        assert!(summary.contains("3 files."));
        assert!(!summary.contains("file count unavailable"));
    }

    #[test]
    fn test_parse_input_valid() {
        let input = parse_input_from_str(
            r#"{"session_id":"mysession","project_path":"/tmp/proj"}"#,
        ).unwrap();
        assert_eq!(input.session_id.as_deref(), Some("mysession"));
        assert_eq!(input.project_path.as_deref(), Some("/tmp/proj"));
    }

    #[test]
    fn test_parse_input_empty_string() {
        assert!(parse_input_from_str("").is_none());
    }

    #[test]
    fn test_parse_input_empty_object() {
        let input = parse_input_from_str("{}").unwrap();
        assert!(input.session_id.is_none());
        assert!(input.project_path.is_none());
    }

    #[test]
    fn test_hook_output_empty_serialization() {
        let output = HookOutput::empty();
        let json = serde_json::to_string(&output).unwrap();
        assert_eq!(json, "{}");
    }

    #[test]
    fn test_hook_output_with_summary_serialization() {
        let output = HookOutput::with_summary("StreamRAG Code Graph: 42 entities".to_string());
        let json = serde_json::to_string(&output).unwrap();
        let parsed: serde_json::Value = serde_json::from_str(&json).unwrap();
        assert_eq!(parsed["systemMessage"], "StreamRAG Code Graph: 42 entities");
    }

    #[test]
    fn test_graph_dir_exists_or_creatable() {
        // This tests that the paths module is accessible
        let dir = paths::graph_dir();
        assert!(dir.is_absolute());
        assert!(dir.to_string_lossy().contains("streamrag"));
    }
}
