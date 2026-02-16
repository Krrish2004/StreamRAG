use std::path::PathBuf;

/// Return the StreamRAG graph storage directory: `~/.claude/streamrag/`.
///
/// Falls back to `/tmp/streamrag` if the home directory cannot be determined.
pub fn graph_dir() -> PathBuf {
    let home = dirs::home_dir().unwrap_or_else(|| PathBuf::from("/tmp"));
    home.join(".claude").join("streamrag")
}

/// Sanitize a session ID to prevent path traversal.
///
/// Bug H15 fix: Empty strings (or strings that become empty after sanitization)
/// now return "default" instead of producing hidden `.json` files.
pub(crate) fn sanitize_session(session: &str) -> String {
    let sanitized = session
        .replace(['/', '\\', '\0'], "_")
        .trim_start_matches('.')
        .to_string();

    if sanitized.is_empty() {
        "default".to_string()
    } else {
        sanitized
    }
}

/// Return the path to a session's graph JSON file: `~/.claude/streamrag/{session}.json`.
pub fn graph_path(session: &str) -> PathBuf {
    graph_dir().join(format!("{}.json", sanitize_session(session)))
}

/// Return the path to a session's Unix domain socket: `~/.claude/streamrag/{session}.sock`.
///
/// Bug L15: Warns to stderr if the path exceeds the OS socket path limit
/// (104 bytes on macOS, 108 on Linux).
pub fn socket_path(session: &str) -> PathBuf {
    let path = graph_dir().join(format!("{}.sock", sanitize_session(session)));
    let max_len: usize = if cfg!(target_os = "macos") { 104 } else { 108 };
    let path_len = path.as_os_str().len();
    if path_len > max_len {
        eprintln!(
            "streamrag-storage: warning: socket path length ({} bytes) exceeds OS limit ({} bytes): {:?}",
            path_len, max_len, path
        );
    }
    path
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_graph_dir_ends_with_streamrag() {
        let dir = graph_dir();
        assert!(dir.ends_with(".claude/streamrag"));
    }

    #[test]
    fn test_graph_path_has_json_extension() {
        let path = graph_path("my_session");
        assert_eq!(path.file_name().unwrap(), "my_session.json");
        assert!(path.starts_with(graph_dir()));
    }

    #[test]
    fn test_socket_path_has_sock_extension() {
        let path = socket_path("my_session");
        assert_eq!(path.file_name().unwrap(), "my_session.sock");
        assert!(path.starts_with(graph_dir()));
    }

    #[test]
    fn test_empty_session_produces_default() {
        // Bug H15: empty session should produce "default.json", not ".json"
        let path = graph_path("");
        assert_eq!(path.file_name().unwrap(), "default.json");
    }

    #[test]
    fn test_dot_only_session_produces_default() {
        // Bug H15: a session of "..." should produce "default.json"
        let path = graph_path("...");
        assert_eq!(path.file_name().unwrap(), "default.json");
    }

    #[test]
    fn test_different_sessions_produce_different_paths() {
        let p1 = graph_path("session_a");
        let p2 = graph_path("session_b");
        assert_ne!(p1, p2);
    }

    #[test]
    fn test_graph_dir_is_absolute() {
        let dir = graph_dir();
        assert!(dir.is_absolute());
    }
}
