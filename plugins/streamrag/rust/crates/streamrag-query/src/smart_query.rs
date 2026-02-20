//! Natural language query router for StreamRAG.
//!
//! Maps informal questions to [`QueryCommand`] variants using regex patterns.
//! Port of `streamrag/smart_query.py` (236 lines).

use once_cell::sync::Lazy;
use regex::Regex;

use crate::commands::{QueryCommand, VisualizeArgs, VisualizeFormat, VisualizeType};

/// Regex to extract `--depth N` or `--depth=N` from a query string.
static DEPTH_RE: Lazy<Regex> =
    Lazy::new(|| Regex::new(r"--depth[=\s]+(\d+)").unwrap());

// ---------------------------------------------------------------------------
// Pattern table
// ---------------------------------------------------------------------------

/// A compiled NL pattern with its associated command builder.
struct NlPattern {
    regex: Regex,
    command: &'static str,
    /// Which capture group holds the first argument (None = no arg).
    arg_group: Option<usize>,
}

/// Stop words that should not be captured as entity names.
static STOP_WORDS: Lazy<Vec<&'static str>> = Lazy::new(|| {
    vec![
        "me", "the", "a", "an", "this", "that", "my", "your", "it", "its",
    ]
});

/// All NL patterns, tried in order. First match wins.
static NL_PATTERNS: Lazy<Vec<NlPattern>> = Lazy::new(|| {
    // Helper to build a pattern entry. Panics at init time if the regex is invalid.
    fn p(pattern: &str, command: &'static str, arg_group: Option<usize>) -> NlPattern {
        NlPattern {
            regex: Regex::new(pattern).unwrap_or_else(|e| {
                panic!("bad NL regex for '{}': {}", command, e)
            }),
            command,
            arg_group,
        }
    }

    vec![
        // ---- Callers / who calls ----
        p(r"(?i)(?:who|what)\s+(?:calls?|invokes?|uses?)\s+(\S+)", "callers", Some(1)),
        p(r"(?i)callers?\s+(?:of\s+)?(\S+)", "callers", Some(1)),
        p(r"(?i)where\s+is\s+(\S+)\s+(?:called|used|invoked)", "callers", Some(1)),

        // ---- Callees / what does X call ----
        p(r"(?i)what\s+does\s+(\S+)\s+(?:call|invoke|use|import)", "callees", Some(1)),
        p(r"(?i)callees?\s+(?:of\s+)?(\S+)", "callees", Some(1)),
        p(r"(?i)(\S+)\s+(?:calls?|depends\s+on)\s+what", "callees", Some(1)),

        // ---- Reverse dependencies (before forward deps so "reverse deps" matches first) ----
        p(r"(?i)^rdeps\s+(\S+)", "rdeps", Some(1)),
        p(r"(?i)reverse\s+dep(?:endencie)?s\s+(?:of\s+|for\s+)?(\S+)", "rdeps", Some(1)),
        p(r"(?i)what\s+depends\s+on\s+(\S+)", "rdeps", Some(1)),
        p(r"(?i)what\s+(?:files?|modules?)\s+(?:use|import|require)\s+(\S+)", "rdeps", Some(1)),
        p(r"(?i)dependents?\s+(?:of\s+)?(\S+)", "rdeps", Some(1)),

        // ---- Forward dependencies (file-level) ----
        p(r"(?i)(?:forward\s+)?dep(?:endencie)?s\s+(?:of\s+|for\s+)?(\S+)", "deps", Some(1)),
        p(r"(?i)what\s+(?:does|files?)\s+(\S+)\s+(?:depend|import|require)", "deps", Some(1)),

        // ---- Impact analysis ----
        p(r"(?i)(?:impact|affected)\s+(?:of\s+|by\s+|from\s+)?(?:(?:changes?\s+(?:to\s+|in\s+))|(?:(?:changing|modifying|editing)\s+))?(\S+)", "impact", Some(1)),
        p(r"(?i)what\s+(?:is|would\s+be)\s+affected\s+(?:by|if)\s+(?:I\s+)?(?:change|modify|edit)\s+(\S+)", "impact", Some(1)),
        p(r"(?i)what\s+\w+\s+(?:would|will|could|are|get)\s+(?:be\s+)?affected\s+(?:by|if|when)\s+(?:\w+\s+)?(?:chang(?:e|ing)|modify(?:ing)?|edit(?:ing)?)\s+(\S+)", "impact", Some(1)),
        p(r"(?i)(?:files?|modules?)\s+(?:that\s+)?(?:would|will|could|are|get)\s+(?:be\s+)?affected\s+(?:by\s+)?(?:changes?\s+(?:to|in)\s+)?(\S+)", "impact", Some(1)),

        // ---- Dead code ----
        p(r"(?i)(?:dead|unused|unreachable)\s+(?:code|functions?|classes?)", "dead", None),
        p(r"(?i)find\s+(?:dead|unused)\s+code", "dead", None),

        // ---- Cycles ----
        p(r"(?i)(?:circular|cyclic)\s+(?:dep(?:endencie)?s?|imports?)", "cycles", None),
        p(r"(?i)(?:find\s+)?cycles?", "cycles", None),

        // ---- Path ----
        p(r"(?i)(?:path|route|chain)\s+(?:from\s+)?(\S+)\s+(?:to|->)\s+(\S+)", "path", None),
        p(r"(?i)how\s+(?:does|is)\s+(\S+)\s+(?:connected|related|linked)\s+to\s+(\S+)", "path", None),

        // ---- Search ----
        p(r"(?i)(?:search|find|look\s+for)\s+(?:entities?\s+)?(?:matching\s+|named?\s+)?['\x22]?(\S+?)['\x22]?$", "search", Some(1)),
        p(r"(?i)(?:entities?|functions?|classes?)\s+(?:matching|like|named)\s+['\x22]?(\S+?)['\x22]?$", "search", Some(1)),

        // ---- Summary ----
        p(r"(?i)(?:summary|overview|architecture|stats|statistics)", "summary", None),

        // ---- Visualize ----
        p(r"(?i)(?:visuali[zs]e|diagram|show\s+graph)\s*(?:of\s+)?(\S+)?", "visualize", Some(1)),

        // ---- Entity detail ----
        p(r"(?i)(?:detail|info|about)\s+(?:of\s+|for\s+|on\s+)?(\S+)", "entity", Some(1)),
        p(r"(?i)(?:show|describe|explain)\s+(?:me\s+)?(?:the\s+)?(?:details?\s+(?:of|for|about)\s+)?(\S+)", "entity", Some(1)),

        // ---- Exports ----
        p(r"(?i)(?:exports?|public\s+API)\s+(?:of\s+|for\s+|from\s+)?(\S+)", "exports", Some(1)),
        p(r"(?i)what\s+does\s+(\S+)\s+export", "exports", Some(1)),
    ]
});

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

/// Classify a natural language query into a [`QueryCommand`].
///
/// Returns `None` if no pattern matches.
pub fn classify_query(query: &str) -> Option<QueryCommand> {
    let original = query.trim().trim_end_matches('?');

    // Extract --depth N / --depth=N before pattern matching
    let depth: Option<u32> = DEPTH_RE.captures(original).and_then(|cap| {
        cap.get(1)
            .and_then(|m| m.as_str().parse::<u32>().ok())
            .map(|d| d.clamp(1, 10))
    });

    // Strip the --depth flag so it doesn't interfere with entity extraction
    let cleaned = DEPTH_RE.replace(original, "");
    let cleaned = cleaned.trim();

    for pat in NL_PATTERNS.iter() {
        let m = match pat.regex.captures(cleaned) {
            Some(cap) => cap,
            None => continue,
        };

        match pat.command {
            "path" => {
                // Path needs two capture groups
                let g1 = match m.get(1) {
                    Some(g) => g.as_str().to_string(),
                    None => continue,
                };
                let g2 = match m.get(2) {
                    Some(g) => g.as_str().to_string(),
                    None => continue,
                };
                return Some(QueryCommand::Path(g1, g2));
            }
            _ => {
                let arg = if let Some(group_idx) = pat.arg_group {
                    match m.get(group_idx) {
                        Some(g) => {
                            let val = g.as_str();
                            if STOP_WORDS.contains(&val.to_lowercase().as_str()) {
                                continue;
                            }
                            Some(val.to_string())
                        }
                        None => {
                            // Optional group didn't match (e.g., visualize with no target)
                            None
                        }
                    }
                } else {
                    None
                };

                return match pat.command {
                    "callers" => Some(QueryCommand::Callers(arg?)),
                    "callees" => Some(QueryCommand::Callees(arg?)),
                    "deps" => Some(QueryCommand::Deps(arg?)),
                    "rdeps" => Some(QueryCommand::Rdeps(arg?, depth)),
                    "impact" => Some(QueryCommand::Impact(arg?, None)),
                    "dead" => Some(QueryCommand::Dead),
                    "cycles" => Some(QueryCommand::Cycles),
                    "search" => Some(QueryCommand::Search(arg?)),
                    "summary" => Some(QueryCommand::Summary),
                    "visualize" => Some(QueryCommand::Visualize(VisualizeArgs {
                        format: VisualizeFormat::Mermaid,
                        viz_type: VisualizeType::File,
                        depth: depth.unwrap_or(2),
                        target: arg,
                    })),
                    "entity" => Some(QueryCommand::Entity(arg?)),
                    "exports" => Some(QueryCommand::Exports(arg?)),
                    _ => None,
                };
            }
        }
    }

    None
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;

    /// Assert that a query classifies to the expected command variant.
    fn assert_cmd(query: &str, expected_cmd: &str) {
        let cmd = classify_query(query);
        assert!(
            cmd.is_some(),
            "Expected '{}' to classify as '{}' but got None",
            query,
            expected_cmd,
        );
        let label = match cmd.unwrap() {
            QueryCommand::Callers(_) => "callers",
            QueryCommand::Callees(_) => "callees",
            QueryCommand::Deps(_) => "deps",
            QueryCommand::Rdeps(_, _) => "rdeps",
            QueryCommand::Entity(_) => "entity",
            QueryCommand::File(_) => "file",
            QueryCommand::Impact(_, _) => "impact",
            QueryCommand::Dead => "dead",
            QueryCommand::Cycles => "cycles",
            QueryCommand::Search(_) => "search",
            QueryCommand::Path(_, _) => "path",
            QueryCommand::Exports(_) => "exports",
            QueryCommand::Stats => "stats",
            QueryCommand::Ask(_) => "ask",
            QueryCommand::Visualize(_) => "visualize",
            QueryCommand::Summary => "summary",
        };
        assert_eq!(
            label, expected_cmd,
            "Query '{}': expected '{}', got '{}'",
            query, expected_cmd, label,
        );
    }

    // --- Callers ---
    #[test]
    fn test_callers_who_calls() {
        assert_cmd("what calls process_change", "callers");
    }

    #[test]
    fn test_callers_of() {
        assert_cmd("callers of foo", "callers");
    }

    #[test]
    fn test_callers_where_is_used() {
        assert_cmd("where is foo called", "callers");
    }

    // --- Callees ---
    #[test]
    fn test_callees_what_does() {
        assert_cmd("what does foo call", "callees");
    }

    #[test]
    fn test_callees_of() {
        assert_cmd("callees of bar", "callees");
    }

    #[test]
    fn test_callees_calls_what() {
        assert_cmd("foo calls what", "callees");
    }

    // --- Reverse deps ---
    #[test]
    fn test_rdeps_reverse() {
        assert_cmd("reverse deps of bridge.py", "rdeps");
    }

    #[test]
    fn test_rdeps_what_depends_on() {
        assert_cmd("what depends on bridge.py", "rdeps");
    }

    #[test]
    fn test_rdeps_what_files_use() {
        assert_cmd("what files use models.py", "rdeps");
    }

    // --- Forward deps ---
    #[test]
    fn test_deps_forward() {
        assert_cmd("dependencies of main.py", "deps");
    }

    #[test]
    fn test_deps_what_does_import() {
        // "what does X import" matches the callees pattern first (same as Python ordering)
        assert_cmd("what does main.py import", "callees");
    }

    #[test]
    fn test_deps_what_files_depend() {
        assert_cmd("what files main.py depend", "deps");
    }

    // --- Impact ---
    #[test]
    fn test_impact_of() {
        assert_cmd("impact of models.py", "impact");
    }

    #[test]
    fn test_impact_what_affected() {
        assert_cmd("what would be affected if I change bridge.py", "impact");
    }

    // --- Dead code ---
    #[test]
    fn test_dead_code() {
        assert_cmd("find dead code", "dead");
    }

    #[test]
    fn test_unused_functions() {
        assert_cmd("unused functions", "dead");
    }

    // --- Cycles ---
    #[test]
    fn test_cycles() {
        assert_cmd("circular dependencies", "cycles");
    }

    #[test]
    fn test_find_cycles() {
        assert_cmd("find cycles", "cycles");
    }

    // --- Path ---
    #[test]
    fn test_path_from_to() {
        let cmd = classify_query("path from foo to bar");
        assert!(cmd.is_some());
        match cmd.unwrap() {
            QueryCommand::Path(src, dst) => {
                assert_eq!(src, "foo");
                assert_eq!(dst, "bar");
            }
            other => panic!("Expected Path, got {:?}", other),
        }
    }

    #[test]
    fn test_how_connected() {
        let cmd = classify_query("how is foo connected to bar");
        assert!(cmd.is_some());
        match cmd.unwrap() {
            QueryCommand::Path(src, dst) => {
                assert_eq!(src, "foo");
                assert_eq!(dst, "bar");
            }
            other => panic!("Expected Path, got {:?}", other),
        }
    }

    // --- Search ---
    #[test]
    fn test_search() {
        assert_cmd("search test_.*", "search");
    }

    #[test]
    fn test_find_entities() {
        assert_cmd("find entities matching test_foo", "search");
    }

    // --- Summary ---
    #[test]
    fn test_summary() {
        assert_cmd("summary", "summary");
    }

    #[test]
    fn test_architecture() {
        assert_cmd("architecture", "summary");
    }

    // --- Visualize ---
    #[test]
    fn test_visualize_file() {
        let cmd = classify_query("visualize bridge.py");
        assert!(cmd.is_some());
        match cmd.unwrap() {
            QueryCommand::Visualize(args) => {
                assert_eq!(args.target, Some("bridge.py".to_string()));
            }
            other => panic!("Expected Visualize, got {:?}", other),
        }
    }

    #[test]
    fn test_diagram_no_target() {
        let cmd = classify_query("diagram");
        assert!(cmd.is_some());
        match cmd.unwrap() {
            QueryCommand::Visualize(args) => {
                assert!(args.target.is_none());
            }
            other => panic!("Expected Visualize, got {:?}", other),
        }
    }

    // --- Entity ---
    #[test]
    fn test_entity_detail() {
        assert_cmd("detail of MyClass", "entity");
    }

    #[test]
    fn test_show_entity() {
        assert_cmd("show details of MyClass", "entity");
    }

    // --- Exports ---
    #[test]
    fn test_exports() {
        assert_cmd("exports of models.py", "exports");
    }

    #[test]
    fn test_what_exports() {
        assert_cmd("what does models.py export", "exports");
    }

    // --- No match ---
    #[test]
    fn test_no_match_empty() {
        let result = classify_query("");
        assert!(result.is_none());
    }

    // --- Stop words ---
    #[test]
    fn test_stop_word_skipped() {
        // "callers of the" should not match because "the" is a stop word
        let result = classify_query("callers of the");
        assert!(result.is_none());
    }

    // --- Case insensitive ---
    #[test]
    fn test_case_insensitive() {
        assert_cmd("What Calls process_change", "callers");
    }

    #[test]
    fn test_question_mark_stripped() {
        assert_cmd("what calls foo?", "callers");
    }

    // --- Depth extraction ---
    #[test]
    fn test_rdeps_with_depth_flag() {
        let cmd = classify_query("rdeps bridge.py --depth 3");
        assert!(cmd.is_some());
        match cmd.unwrap() {
            QueryCommand::Rdeps(file, depth) => {
                assert_eq!(file, "bridge.py");
                assert_eq!(depth, Some(3));
            }
            other => panic!("Expected Rdeps, got {:?}", other),
        }
    }

    #[test]
    fn test_rdeps_with_depth_equals() {
        let cmd = classify_query("what depends on models.py --depth=5");
        assert!(cmd.is_some());
        match cmd.unwrap() {
            QueryCommand::Rdeps(file, depth) => {
                assert_eq!(file, "models.py");
                assert_eq!(depth, Some(5));
            }
            other => panic!("Expected Rdeps, got {:?}", other),
        }
    }

    #[test]
    fn test_rdeps_depth_clamped_to_10() {
        let cmd = classify_query("rdeps foo.py --depth 99");
        assert!(cmd.is_some());
        match cmd.unwrap() {
            QueryCommand::Rdeps(_, depth) => {
                assert_eq!(depth, Some(10));
            }
            other => panic!("Expected Rdeps, got {:?}", other),
        }
    }

    #[test]
    fn test_rdeps_no_depth() {
        let cmd = classify_query("rdeps bridge.py");
        assert!(cmd.is_some());
        match cmd.unwrap() {
            QueryCommand::Rdeps(file, depth) => {
                assert_eq!(file, "bridge.py");
                assert_eq!(depth, None);
            }
            other => panic!("Expected Rdeps, got {:?}", other),
        }
    }

    #[test]
    fn test_visualize_with_depth() {
        let cmd = classify_query("visualize bridge.py --depth 4");
        assert!(cmd.is_some());
        match cmd.unwrap() {
            QueryCommand::Visualize(args) => {
                assert_eq!(args.target, Some("bridge.py".to_string()));
                assert_eq!(args.depth, 4);
            }
            other => panic!("Expected Visualize, got {:?}", other),
        }
    }

    #[test]
    fn test_visualize_default_depth() {
        let cmd = classify_query("visualize bridge.py");
        assert!(cmd.is_some());
        match cmd.unwrap() {
            QueryCommand::Visualize(args) => {
                assert_eq!(args.depth, 2);
            }
            other => panic!("Expected Visualize, got {:?}", other),
        }
    }
}
