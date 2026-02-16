use once_cell::sync::Lazy;
use regex::Regex;

/// Commands considered "relationship queries" that the graph can answer directly.
pub const RELATIONSHIP_COMMANDS: &[&str] = &[
    "callers", "callees", "rdeps", "deps", "impact", "dead", "cycles", "path",
];

/// Returns true if `cmd` is a relationship command.
pub fn is_relationship_command(cmd: &str) -> bool {
    RELATIONSHIP_COMMANDS.contains(&cmd)
}

struct PatternEntry {
    regex: Regex,
    command: &'static str,
}

static EXPLORE_PATTERNS: Lazy<Vec<PatternEntry>> = Lazy::new(|| {
    vec![
        PatternEntry {
            regex: Regex::new(r"(?i)(?:find|search\s+for)\s+(?:all\s+)?(?:usages?|references?|uses?)\s+(?:of\s+)?(\S+)").unwrap(),
            command: "callers",
        },
        PatternEntry {
            regex: Regex::new(r"(?i)(?:trace|follow|understand)\s+(?:the\s+)?(?:call|dependency|dep)\s+(?:chain|graph|tree)\s+(?:of\s+|for\s+|from\s+)?(\S+)").unwrap(),
            command: "callers",
        },
        PatternEntry {
            regex: Regex::new(r"(?i)(?:all\s+)?files?\s+that\s+(?:import|use|call|depend\s+on)\s+(\S+)").unwrap(),
            command: "rdeps",
        },
        PatternEntry {
            regex: Regex::new(r"(?i)(?:how|where)\s+is\s+(\S+)\s+(?:used|called|imported|referenced)").unwrap(),
            command: "callers",
        },
        PatternEntry {
            regex: Regex::new(r"(?i)(?:impact|ripple|blast\s+radius)\s+(?:of\s+)?(?:changing|modifying|editing)\s+(\S+)").unwrap(),
            command: "impact",
        },
        PatternEntry {
            regex: Regex::new(r"(?i)(?:want|going|need)\s+to\s+(?:modify|change|edit)\s+(\S+).*?(?:affect|impact)").unwrap(),
            command: "impact",
        },
        PatternEntry {
            regex: Regex::new(r"(?i)(?:files?|modules?)\s+(?:would|will|could|are|get)\s+(?:be\s+)?(?:affected|impacted).*?(?:modify|change|edit)\w*\s+(\S+)").unwrap(),
            command: "impact",
        },
        PatternEntry {
            regex: Regex::new(r"(?i)(?:find|detect|check\s+for)\s+(?:circular|cyclic)\s+(?:dep|import)").unwrap(),
            command: "cycles",
        },
        PatternEntry {
            regex: Regex::new(r"(?i)(?:find|detect|check\s+for)\s+(?:dead|unused|orphan)\s+(?:code|function|class)").unwrap(),
            command: "dead",
        },
    ]
});

struct GrepClassifier {
    regex: Regex,
    command: &'static str,
}

static GREP_CLASSIFIERS: Lazy<Vec<GrepClassifier>> = Lazy::new(|| {
    vec![
        GrepClassifier {
            regex: Regex::new(r"^(\w+)\s*\\?\(").unwrap(),
            command: "callers",
        },
        GrepClassifier {
            regex: Regex::new(r"(?:from|import)\s+(\S+)").unwrap(),
            command: "rdeps",
        },
        GrepClassifier {
            regex: Regex::new(r"(?:def|class)\s+(\w+)").unwrap(),
            command: "entity",
        },
    ]
});

/// Strip trailing punctuation from a captured argument.
fn clean_arg(arg: &str) -> String {
    arg.trim_end_matches(&['.', ',', ';', ':', '!', '?', '\'', '"', ')'][..])
        .to_string()
}

/// Classify an Explore prompt as a relationship query.
/// Returns `(command, args)` or `None`.
pub fn classify_explore_prompt(text: &str) -> Option<(String, Vec<String>)> {
    for entry in EXPLORE_PATTERNS.iter() {
        if let Some(caps) = entry.regex.captures(text) {
            let mut args = Vec::new();
            if let Some(m) = caps.get(1) {
                args.push(clean_arg(m.as_str()));
            }
            return Some((entry.command.to_string(), args));
        }
    }
    None
}

/// Classify a Grep pattern as a potential relationship query.
/// Returns `(command, name)` or `None`.
pub fn classify_grep_pattern(pattern: &str) -> Option<(String, String)> {
    for entry in GREP_CLASSIFIERS.iter() {
        if let Some(caps) = entry.regex.captures(pattern) {
            if let Some(m) = caps.get(1) {
                let name = m.as_str();
                if name.len() < 2 {
                    continue;
                }
                // Skip ALL_CAPS constants (2+ chars, allow underscores)
                if name.len() >= 2 && name.chars().all(|c| c.is_ascii_uppercase() || c == '_') {
                    continue;
                }
                return Some((entry.command.to_string(), name.to_string()));
            }
        }
    }
    None
}

/// Build a StreamRAG query command string.
///
/// NOTE: Uses a hardcoded `${CLAUDE_PLUGIN_ROOT}` shell variable literal.
/// This is intended for shell expansion only (e.g., hook scripts) and will
/// NOT work when invoked directly via `std::process::Command`.
pub fn build_command_str(command: &str, args: &[String]) -> String {
    let plugin_root = "${CLAUDE_PLUGIN_ROOT}";
    let mut parts = vec![
        format!("{}/rust/target/release/streamrag", plugin_root),
        "query".to_string(),
        command.to_string(),
    ];
    for arg in args {
        parts.push(arg.clone());
    }
    parts.join(" ")
}

/// Human-readable description for a command.
pub fn command_description(command: &str) -> &str {
    match command {
        "callers" => "callers of",
        "callees" => "callees of",
        "rdeps" => "reverse dependencies of",
        "deps" => "dependencies of",
        "impact" => "impact of",
        "entity" => "details about",
        "exports" => "exports of",
        other => other,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_classify_explore_usages() {
        let result = classify_explore_prompt("find all usages of process_change");
        assert!(result.is_some());
        let (cmd, args) = result.unwrap();
        assert_eq!(cmd, "callers");
        assert_eq!(args, vec!["process_change"]);
    }

    #[test]
    fn test_classify_explore_impact() {
        let result = classify_explore_prompt("impact of changing bridge.py");
        assert!(result.is_some());
        let (cmd, args) = result.unwrap();
        assert_eq!(cmd, "impact");
        assert_eq!(args, vec!["bridge.py"]);
    }

    #[test]
    fn test_classify_explore_cycles() {
        let result = classify_explore_prompt("find circular dependencies");
        assert!(result.is_some());
        let (cmd, _) = result.unwrap();
        assert_eq!(cmd, "cycles");
    }

    #[test]
    fn test_classify_explore_dead() {
        let result = classify_explore_prompt("find dead code");
        assert!(result.is_some());
        let (cmd, _) = result.unwrap();
        assert_eq!(cmd, "dead");
    }

    #[test]
    fn test_classify_explore_no_match() {
        let result = classify_explore_prompt("how does this codebase work?");
        assert!(result.is_none());
    }

    #[test]
    fn test_classify_grep_function_call() {
        let result = classify_grep_pattern("process_change(");
        assert!(result.is_some());
        let (cmd, name) = result.unwrap();
        assert_eq!(cmd, "callers");
        assert_eq!(name, "process_change");
    }

    #[test]
    fn test_classify_grep_import() {
        let result = classify_grep_pattern("from streamrag.bridge import");
        assert!(result.is_some());
        let (cmd, _) = result.unwrap();
        assert_eq!(cmd, "rdeps");
    }

    #[test]
    fn test_classify_grep_short_name_skipped() {
        let result = classify_grep_pattern("x(");
        assert!(result.is_none());
    }

    #[test]
    fn test_classify_grep_allcaps_skipped() {
        let result = classify_grep_pattern("MAX_SIZE(");
        assert!(result.is_none());
    }

    #[test]
    fn test_clean_arg() {
        assert_eq!(clean_arg("foo."), "foo");
        assert_eq!(clean_arg("bar,"), "bar");
        assert_eq!(clean_arg("baz)"), "baz");
        assert_eq!(clean_arg("clean"), "clean");
    }

    #[test]
    fn test_build_command_str() {
        let cmd = build_command_str("callers", &["process_change".to_string()]);
        assert!(cmd.contains("streamrag"));
        assert!(cmd.contains("callers"));
        assert!(cmd.contains("process_change"));
    }

    #[test]
    fn test_command_description() {
        assert_eq!(command_description("callers"), "callers of");
        assert_eq!(command_description("impact"), "impact of");
    }
}
