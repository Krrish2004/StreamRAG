use std::fmt;
use std::io;

use serde::{Deserialize, Serialize};

use streamrag_core::graph::LiquidGraph;
use streamrag_core::models::{GraphEdge, GraphNode};

use crate::paths;

// ---------------------------------------------------------------------------
// Error type
// ---------------------------------------------------------------------------

/// Errors that can occur during graph serialization or deserialization.
#[derive(Debug)]
pub enum StorageError {
    /// An I/O error occurred (file read/write/rename).
    Io(io::Error),
    /// JSON serialization or deserialization failed.
    Json(serde_json::Error),
    /// The snapshot file has a format version newer than we support.
    UnsupportedVersion { found: u32, max_supported: u32 },
}

impl fmt::Display for StorageError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            StorageError::Io(err) => write!(f, "storage I/O error: {}", err),
            StorageError::Json(err) => write!(f, "storage JSON error: {}", err),
            StorageError::UnsupportedVersion {
                found,
                max_supported,
            } => write!(
                f,
                "state file format v{} is newer than supported v{}; please update StreamRAG",
                found, max_supported
            ),
        }
    }
}

impl std::error::Error for StorageError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            StorageError::Io(err) => Some(err),
            StorageError::Json(err) => Some(err),
            StorageError::UnsupportedVersion { .. } => None,
        }
    }
}

impl From<io::Error> for StorageError {
    fn from(err: io::Error) -> Self {
        StorageError::Io(err)
    }
}

impl From<serde_json::Error> for StorageError {
    fn from(err: serde_json::Error) -> Self {
        StorageError::Json(err)
    }
}

// ---------------------------------------------------------------------------
// Snapshot format (version 3)
// ---------------------------------------------------------------------------

/// Current on-disk format version.
const CURRENT_FORMAT_VERSION: u32 = 3;

/// Metadata attached to every graph snapshot.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SnapshotMetadata {
    /// Number of nodes at save time.
    pub node_count: usize,
    /// Number of edges at save time.
    pub edge_count: usize,
}

/// On-disk representation of a [`LiquidGraph`].
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GraphSnapshot {
    /// Format version (currently 3).
    pub version: u32,
    /// All nodes in the graph.
    pub nodes: Vec<GraphNode>,
    /// All edges in the graph (directed).
    pub edges: Vec<GraphEdge>,
    /// Summary metadata.
    pub metadata: SnapshotMetadata,
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

/// Persist a [`LiquidGraph`] to `~/.claude/streamrag/{session}.json`.
///
/// The directory is created if it does not exist. The write is atomic: data is
/// first written to a temporary file in the same directory, then renamed into
/// place so that readers never see a partially-written file.
pub fn save(graph: &LiquidGraph, session: &str) -> Result<(), StorageError> {
    let dir = paths::graph_dir();
    std::fs::create_dir_all(&dir)?;

    // Bug H16 fix: Use the sanitized session ID for the temp file path as well,
    // so that raw session strings with "/" or ".." don't write to unexpected locations.
    let sanitized = paths::sanitize_session(session);
    let dest = paths::graph_path(session);

    // Collect nodes and edges from the graph.
    let nodes: Vec<GraphNode> = graph.get_all_nodes().into_iter().cloned().collect();
    let edges: Vec<GraphEdge> = graph.get_all_edges().into_iter().cloned().collect();

    // Bug M24 fix: Don't clone nodes and edges -- use references for metadata
    // counts and move the owned Vecs directly into the snapshot.
    let node_count = nodes.len();
    let edge_count = edges.len();

    let snapshot = GraphSnapshot {
        version: CURRENT_FORMAT_VERSION,
        nodes,
        edges,
        metadata: SnapshotMetadata {
            node_count,
            edge_count,
        },
    };

    let json = serde_json::to_string(&snapshot)?;

    // Atomic write: write to a temp file in the same directory, then rename.
    let tmp_path = dir.join(format!(".{}.tmp", sanitized));
    std::fs::write(&tmp_path, json.as_bytes())?;
    std::fs::rename(&tmp_path, &dest)?;

    Ok(())
}

/// Load a [`LiquidGraph`] from `~/.claude/streamrag/{session}.json`.
///
/// The graph is fully rebuilt with all six indexes by replaying `add_node` and
/// `add_edge` calls.
pub fn load(session: &str) -> Result<LiquidGraph, StorageError> {
    let path = paths::graph_path(session);
    let data = std::fs::read_to_string(&path)?;
    let snapshot: GraphSnapshot = serde_json::from_str(&data)?;

    if snapshot.version > CURRENT_FORMAT_VERSION {
        return Err(StorageError::UnsupportedVersion {
            found: snapshot.version,
            max_supported: CURRENT_FORMAT_VERSION,
        });
    }

    let mut graph = LiquidGraph::new();

    for node in snapshot.nodes {
        graph.add_node(node);
    }

    for edge in snapshot.edges {
        graph.add_edge(edge);
    }

    Ok(graph)
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;
    use streamrag_core::models::{EdgeType, EntityType};

    /// Helper: build a minimal [`GraphNode`].
    fn make_node(id: &str, name: &str, file: &str, etype: EntityType) -> GraphNode {
        GraphNode {
            id: id.to_string(),
            node_type: etype,
            name: name.to_string(),
            file_path: file.to_string(),
            line_start: 1,
            line_end: 10,
            properties: HashMap::new(),
        }
    }

    /// Helper: build a minimal [`GraphEdge`].
    fn make_edge(src: &str, tgt: &str, etype: EdgeType) -> GraphEdge {
        GraphEdge {
            source_id: src.to_string(),
            target_id: tgt.to_string(),
            edge_type: etype,
            properties: HashMap::new(),
        }
    }

    #[test]
    fn test_snapshot_roundtrip_json() {
        let snapshot = GraphSnapshot {
            version: CURRENT_FORMAT_VERSION,
            nodes: vec![make_node("a", "foo", "src/lib.rs", EntityType::Function)],
            edges: vec![],
            metadata: SnapshotMetadata {
                node_count: 1,
                edge_count: 0,
            },
        };

        let json = serde_json::to_string(&snapshot).unwrap();
        let parsed: GraphSnapshot = serde_json::from_str(&json).unwrap();

        assert_eq!(parsed.version, CURRENT_FORMAT_VERSION);
        assert_eq!(parsed.nodes.len(), 1);
        assert_eq!(parsed.nodes[0].name, "foo");
        assert_eq!(parsed.metadata.node_count, 1);
        assert_eq!(parsed.metadata.edge_count, 0);
    }

    #[test]
    fn test_snapshot_with_edges_roundtrip() {
        let snapshot = GraphSnapshot {
            version: CURRENT_FORMAT_VERSION,
            nodes: vec![
                make_node("a", "foo", "src/lib.rs", EntityType::Function),
                make_node("b", "bar", "src/lib.rs", EntityType::Function),
            ],
            edges: vec![make_edge("a", "b", EdgeType::Calls)],
            metadata: SnapshotMetadata {
                node_count: 2,
                edge_count: 1,
            },
        };

        let json = serde_json::to_string_pretty(&snapshot).unwrap();
        let parsed: GraphSnapshot = serde_json::from_str(&json).unwrap();

        assert_eq!(parsed.nodes.len(), 2);
        assert_eq!(parsed.edges.len(), 1);
        assert_eq!(parsed.edges[0].edge_type, EdgeType::Calls);
    }

    #[test]
    fn test_unsupported_version_detection() {
        let json = r#"{
            "version": 999,
            "nodes": [],
            "edges": [],
            "metadata": { "node_count": 0, "edge_count": 0 }
        }"#;

        let snapshot: GraphSnapshot = serde_json::from_str(json).unwrap();
        assert!(snapshot.version > CURRENT_FORMAT_VERSION);
    }

    #[test]
    fn test_save_and_load_roundtrip() {
        // Use a unique session name to avoid conflicts with parallel tests.
        let session = &format!("_test_roundtrip_{}", std::process::id());

        let mut graph = LiquidGraph::new();
        graph.add_node(make_node("n1", "alpha", "src/a.rs", EntityType::Function));
        graph.add_node(make_node("n2", "beta", "src/b.rs", EntityType::Class));
        graph.add_edge(make_edge("n1", "n2", EdgeType::Uses));

        // Save.
        save(&graph, session).expect("save should succeed");

        // Load.
        let loaded = load(session).expect("load should succeed");

        assert_eq!(loaded.node_count(), 2);
        assert_eq!(loaded.edge_count(), 1);

        // Verify nodes are present and indexes rebuilt.
        let n1 = loaded.get_node("n1").expect("n1 should exist");
        assert_eq!(n1.name, "alpha");
        let n2 = loaded.get_node("n2").expect("n2 should exist");
        assert_eq!(n2.name, "beta");

        // Verify edges restored.
        let outgoing = loaded.get_outgoing_edges("n1");
        assert_eq!(outgoing.len(), 1);
        assert_eq!(outgoing[0].target_id, "n2");
        assert_eq!(outgoing[0].edge_type, EdgeType::Uses);

        let incoming = loaded.get_incoming_edges("n2");
        assert_eq!(incoming.len(), 1);
        assert_eq!(incoming[0].source_id, "n1");

        // Verify secondary indexes via query.
        let by_file = loaded.get_nodes_by_file("src/a.rs");
        assert_eq!(by_file.len(), 1);
        assert_eq!(by_file[0].id, "n1");

        let by_name = loaded.get_node_by_name("beta");
        assert!(by_name.is_some());
        assert_eq!(by_name.unwrap().id, "n2");

        // Cleanup.
        let _ = std::fs::remove_file(paths::graph_path(session));
    }

    #[test]
    fn test_save_creates_directory() {
        // Saving should not fail even if the directory didn't previously exist
        // (create_dir_all handles the case where it already exists).
        let session = &format!("_test_mkdir_{}", std::process::id());

        let graph = LiquidGraph::new();
        save(&graph, session).expect("save should succeed on empty graph");

        let loaded = load(session).expect("load should succeed");
        assert_eq!(loaded.node_count(), 0);
        assert_eq!(loaded.edge_count(), 0);

        // Cleanup.
        let _ = std::fs::remove_file(paths::graph_path(session));
    }

    #[test]
    fn test_load_nonexistent_returns_io_error() {
        let result = load("_nonexistent_session_xyz_999");
        assert!(result.is_err());
        match result.unwrap_err() {
            StorageError::Io(e) => {
                assert_eq!(e.kind(), io::ErrorKind::NotFound);
            }
            other => panic!("expected Io(NotFound), got {:?}", other),
        }
    }

    #[test]
    fn test_load_corrupt_json_returns_json_error() {
        let session = &format!("_test_corrupt_{}", std::process::id());
        let dir = paths::graph_dir();
        std::fs::create_dir_all(&dir).unwrap();
        let path = paths::graph_path(session);
        std::fs::write(&path, b"NOT VALID JSON").unwrap();

        let result = load(session);
        assert!(result.is_err());
        match result.unwrap_err() {
            StorageError::Json(_) => {}
            other => panic!("expected Json error, got {:?}", other),
        }

        // Cleanup.
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn test_load_future_version_returns_unsupported() {
        let session = &format!("_test_version_{}", std::process::id());
        let dir = paths::graph_dir();
        std::fs::create_dir_all(&dir).unwrap();
        let path = paths::graph_path(session);

        let json = r#"{
            "version": 999,
            "nodes": [],
            "edges": [],
            "metadata": { "node_count": 0, "edge_count": 0 }
        }"#;
        std::fs::write(&path, json.as_bytes()).unwrap();

        let result = load(session);
        assert!(result.is_err());
        match result.unwrap_err() {
            StorageError::UnsupportedVersion {
                found,
                max_supported,
            } => {
                assert_eq!(found, 999);
                assert_eq!(max_supported, CURRENT_FORMAT_VERSION);
            }
            other => panic!("expected UnsupportedVersion, got {:?}", other),
        }

        // Cleanup.
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn test_save_overwrites_existing() {
        let session = &format!("_test_overwrite_{}", std::process::id());

        // First save: 1 node.
        let mut g1 = LiquidGraph::new();
        g1.add_node(make_node("x", "first", "f.rs", EntityType::Variable));
        save(&g1, session).unwrap();

        // Second save: 2 nodes.
        let mut g2 = LiquidGraph::new();
        g2.add_node(make_node("y", "second", "f.rs", EntityType::Function));
        g2.add_node(make_node("z", "third", "f.rs", EntityType::Class));
        save(&g2, session).unwrap();

        let loaded = load(session).unwrap();
        assert_eq!(loaded.node_count(), 2);
        assert!(loaded.get_node("x").is_none()); // old node gone
        assert!(loaded.get_node("y").is_some());
        assert!(loaded.get_node("z").is_some());

        // Cleanup.
        let _ = std::fs::remove_file(paths::graph_path(session));
    }

    #[test]
    fn test_node_properties_preserved() {
        let session = &format!("_test_props_{}", std::process::id());

        let mut graph = LiquidGraph::new();
        let mut props = HashMap::new();
        props.insert(
            "decorators".to_string(),
            serde_json::Value::Array(vec![serde_json::Value::String(
                "property".to_string(),
            )]),
        );
        graph.add_node(GraphNode {
            id: "p1".to_string(),
            node_type: EntityType::Function,
            name: "my_prop".to_string(),
            file_path: "src/lib.rs".to_string(),
            line_start: 5,
            line_end: 8,
            properties: props,
        });

        save(&graph, session).unwrap();
        let loaded = load(session).unwrap();

        let node = loaded.get_node("p1").unwrap();
        let decorators = node.properties.get("decorators").unwrap();
        assert!(decorators.is_array());
        assert_eq!(decorators.as_array().unwrap().len(), 1);

        // Cleanup.
        let _ = std::fs::remove_file(paths::graph_path(session));
    }

    #[test]
    fn test_storage_error_display() {
        let io_err = StorageError::Io(io::Error::new(io::ErrorKind::NotFound, "gone"));
        assert!(io_err.to_string().contains("I/O error"));

        let ver_err = StorageError::UnsupportedVersion {
            found: 10,
            max_supported: 3,
        };
        let msg = ver_err.to_string();
        assert!(msg.contains("v10"));
        assert!(msg.contains("v3"));
    }
}
