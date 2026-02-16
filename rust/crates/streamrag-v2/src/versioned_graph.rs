//! Versioned graph with conflict detection and AI session management.
//!
//! Port of `streamrag/v2/versioned_graph.py`.

use std::collections::{HashMap, HashSet, VecDeque};
use std::sync::{Arc, Mutex};
use std::time::{SystemTime, UNIX_EPOCH};

use streamrag_core::graph::LiquidGraph;
use streamrag_core::models::{GraphOperation, OpType};

// ---------------------------------------------------------------------------
// Enums
// ---------------------------------------------------------------------------

/// Type of conflict detected between versions.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum ConflictType {
    /// Entity was deleted since base version.
    Deletion,
    /// Entity was renamed since base version.
    Rename,
    /// Same entity edited by both sides.
    ConcurrentEdit,
}

/// Severity of a detected conflict.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ConflictSeverity {
    /// Cannot auto-resolve.
    Error,
    /// Can potentially auto-resolve.
    Warning,
}

// ---------------------------------------------------------------------------
// Conflict
// ---------------------------------------------------------------------------

/// A conflict detected between versions.
#[derive(Debug, Clone)]
pub struct Conflict {
    pub conflict_type: ConflictType,
    pub severity: ConflictSeverity,
    pub node_id: String,
    pub description: String,
    pub existing_op: Option<GraphOperation>,
    pub proposed_op: Option<GraphOperation>,
}

// ---------------------------------------------------------------------------
// SessionResult
// ---------------------------------------------------------------------------

/// Result of completing an AI session.
#[derive(Debug, Clone)]
pub struct SessionResult {
    /// `"clean"` | `"clean_with_drift"` | `"conflicts"` | `"error"`
    pub status: String,
    pub drift: u64,
    pub conflicts: Vec<Conflict>,
    pub can_apply: bool,
}

// ---------------------------------------------------------------------------
// AISession
// ---------------------------------------------------------------------------

/// An active AI session with captured state.
#[derive(Debug, Clone)]
pub struct AISession {
    pub session_id: String,
    pub base_version: u64,
    pub snapshot: LiquidGraph,
    pub created_at: f64,
    pub completed: bool,
}

// ---------------------------------------------------------------------------
// Helper: current time as f64 seconds since UNIX epoch
// ---------------------------------------------------------------------------

fn now_secs() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs_f64()
}

// ---------------------------------------------------------------------------
// VersionedGraphInner (behind the Mutex)
// ---------------------------------------------------------------------------

struct VersionedGraphInner {
    version: u64,
    version_vector: HashMap<String, u64>,
    operation_log: VecDeque<(u64, f64, GraphOperation)>,
    max_log_size: usize,
}

// ---------------------------------------------------------------------------
// VersionedGraph
// ---------------------------------------------------------------------------

/// Thread-safe graph with version tracking and conflict detection.
///
/// Tracks:
/// - Global monotonic version counter
/// - Per-file version vector
/// - Operation log (capped at `max_log_size`)
pub struct VersionedGraph {
    /// The underlying graph. Public so that callers can mutate it directly
    /// (matching the Python API where `self.graph` is a public attribute).
    pub graph: Mutex<LiquidGraph>,
    inner: Mutex<VersionedGraphInner>,
}

impl VersionedGraph {
    pub fn new(graph: Option<LiquidGraph>, max_log_size: usize) -> Self {
        Self {
            graph: Mutex::new(graph.unwrap_or_default()),
            inner: Mutex::new(VersionedGraphInner {
                version: 0,
                version_vector: HashMap::new(),
                operation_log: VecDeque::new(),
                max_log_size,
            }),
        }
    }

    /// Create with default max log size of 1000.
    pub fn with_defaults(graph: Option<LiquidGraph>) -> Self {
        Self::new(graph, 1000)
    }

    // -- Properties ---------------------------------------------------------

    /// Current global version.
    pub fn version(&self) -> u64 {
        self.inner.lock().unwrap().version
    }

    /// Atomically read the current version and take a graph snapshot.
    ///
    /// Both locks (inner + graph) are held simultaneously so the version
    /// is guaranteed to correspond to the snapshot.
    pub fn version_and_snapshot(&self) -> (u64, LiquidGraph) {
        let inner = self.inner.lock().unwrap();
        let snapshot = self.graph.lock().unwrap().snapshot();
        (inner.version, snapshot)
    }

    // -- Operations ---------------------------------------------------------

    /// Record an operation and increment version.
    pub fn record_operation(&self, op: GraphOperation, file_path: &str) -> u64 {
        let mut inner = self.inner.lock().unwrap();
        inner.version += 1;
        let version = inner.version;
        inner
            .operation_log
            .push_back((version, now_secs(), op));

        if !file_path.is_empty() {
            inner.version_vector.insert(file_path.to_string(), version);
        }

        // Trim log if needed.
        while inner.operation_log.len() > inner.max_log_size {
            inner.operation_log.pop_front();
        }

        version
    }

    /// Get all operations since a base version.
    pub fn get_operations_since(
        &self,
        base_version: u64,
    ) -> Vec<(u64, f64, GraphOperation)> {
        let inner = self.inner.lock().unwrap();
        inner
            .operation_log
            .iter()
            .filter(|(v, _, _)| *v > base_version)
            .cloned()
            .collect()
    }

    /// Get the latest version for a file.
    pub fn get_file_version(&self, file_path: &str) -> u64 {
        let inner = self.inner.lock().unwrap();
        inner.version_vector.get(file_path).copied().unwrap_or(0)
    }

    // -- Conflict detection -------------------------------------------------

    /// Detect conflicts between existing operations and proposed changes.
    pub fn detect_conflicts(
        &self,
        base_version: u64,
        proposed_changes: &[GraphOperation],
    ) -> Vec<Conflict> {
        let mut conflicts: Vec<Conflict> = Vec::new();

        let recent_ops = self.get_operations_since(base_version);
        if recent_ops.is_empty() {
            return conflicts;
        }

        // Index existing operations by node_id.
        let mut ops_by_node: HashMap<&str, Vec<&GraphOperation>> = HashMap::new();
        for (_, _, op) in &recent_ops {
            ops_by_node.entry(&op.node_id).or_default().push(op);
        }

        for proposed in proposed_changes {
            if let Some(existing_ops) = ops_by_node.get(proposed.node_id.as_str()) {
                for existing in existing_ops {
                    // Check for deletion conflict.
                    if existing.op_type == OpType::RemoveNode {
                        conflicts.push(Conflict {
                            conflict_type: ConflictType::Deletion,
                            severity: ConflictSeverity::Error,
                            node_id: proposed.node_id.clone(),
                            description: format!(
                                "Node {} was deleted since base version",
                                proposed.node_id
                            ),
                            existing_op: Some((*existing).clone()),
                            proposed_op: Some(proposed.clone()),
                        });
                    }
                    // Check for rename conflict.
                    else if existing.properties.contains_key("renamed_from") {
                        let renamed_from = existing
                            .properties
                            .get("renamed_from")
                            .and_then(|v| v.as_str())
                            .unwrap_or("");
                        conflicts.push(Conflict {
                            conflict_type: ConflictType::Rename,
                            severity: ConflictSeverity::Warning,
                            node_id: proposed.node_id.clone(),
                            description: format!(
                                "Node {} was renamed from {}",
                                proposed.node_id, renamed_from
                            ),
                            existing_op: Some((*existing).clone()),
                            proposed_op: Some(proposed.clone()),
                        });
                    }
                    // Check for concurrent edit.
                    else if existing.op_type == OpType::UpdateNode
                        && proposed.op_type == OpType::UpdateNode
                    {
                        conflicts.push(Conflict {
                            conflict_type: ConflictType::ConcurrentEdit,
                            severity: ConflictSeverity::Warning,
                            node_id: proposed.node_id.clone(),
                            description: format!(
                                "Node {} was concurrently edited",
                                proposed.node_id
                            ),
                            existing_op: Some((*existing).clone()),
                            proposed_op: Some(proposed.clone()),
                        });
                    }
                }
            }

            // Check if proposed op references a renamed entity's old_name.
            for (_, _, op) in &recent_ops {
                if let Some(old_name_val) = op.properties.get("renamed_from") {
                    let old_name = old_name_val.as_str().unwrap_or("");
                    if !old_name.is_empty() {
                        // Check if old_name appears in the proposed op's "calls" property.
                        if let Some(calls_val) = proposed.properties.get("calls") {
                            // Parse the calls array and do exact element matching
                            // instead of substring matching on the JSON serialization.
                            let has_exact_match = calls_val
                                .as_array()
                                .map(|arr| {
                                    arr.iter()
                                        .any(|v| v.as_str() == Some(old_name))
                                })
                                .unwrap_or(false);
                            if has_exact_match {
                                conflicts.push(Conflict {
                                    conflict_type: ConflictType::Rename,
                                    severity: ConflictSeverity::Warning,
                                    node_id: proposed.node_id.clone(),
                                    description: format!(
                                        "Proposed change references renamed entity '{}'",
                                        old_name
                                    ),
                                    existing_op: Some(op.clone()),
                                    proposed_op: Some(proposed.clone()),
                                });
                            }
                        }
                    }
                }
            }
        }

        // Deduplicate conflicts: the two loops above can generate duplicate
        // Rename conflicts for the same node_id and conflict_type.
        let mut seen = HashSet::new();
        conflicts.retain(|c| {
            seen.insert((c.node_id.clone(), c.conflict_type))
        });
        conflicts
    }

    // -- Conflict resolution ------------------------------------------------

    /// Resolve rename conflicts by replacing old names with new names in
    /// `calls` and `uses` properties.
    pub fn resolve_rename_conflicts(
        &self,
        proposed_changes: &[GraphOperation],
        renames: &HashMap<String, String>,
    ) -> Vec<GraphOperation> {
        let mut resolved = Vec::with_capacity(proposed_changes.len());

        for op in proposed_changes {
            let mut new_op = GraphOperation {
                op_type: op.op_type,
                node_id: op.node_id.clone(),
                node_type: op.node_type,
                properties: op.properties.clone(),
                edges: op.edges.clone(),
            };

            // Replace in "calls".
            if let Some(serde_json::Value::Array(calls)) = new_op.properties.get("calls").cloned()
            {
                let new_calls: Vec<serde_json::Value> = calls
                    .iter()
                    .map(|c| {
                        if let Some(s) = c.as_str() {
                            if let Some(replacement) = renames.get(s) {
                                serde_json::Value::String(replacement.clone())
                            } else {
                                c.clone()
                            }
                        } else {
                            c.clone()
                        }
                    })
                    .collect();
                new_op
                    .properties
                    .insert("calls".to_string(), serde_json::Value::Array(new_calls));
            }

            // Replace in "uses".
            if let Some(serde_json::Value::Array(uses)) = new_op.properties.get("uses").cloned() {
                let new_uses: Vec<serde_json::Value> = uses
                    .iter()
                    .map(|u| {
                        if let Some(s) = u.as_str() {
                            if let Some(replacement) = renames.get(s) {
                                serde_json::Value::String(replacement.clone())
                            } else {
                                u.clone()
                            }
                        } else {
                            u.clone()
                        }
                    })
                    .collect();
                new_op
                    .properties
                    .insert("uses".to_string(), serde_json::Value::Array(new_uses));
            }

            resolved.push(new_op);
        }

        resolved
    }

    /// Filter out operations targeting deleted nodes.
    pub fn resolve_deletion_conflicts(
        &self,
        proposed_changes: &[GraphOperation],
        deleted_node_ids: &HashSet<String>,
    ) -> Vec<GraphOperation> {
        proposed_changes
            .iter()
            .filter(|op| !deleted_node_ids.contains(&op.node_id))
            .cloned()
            .collect()
    }
}

// ---------------------------------------------------------------------------
// AISessionManager
// ---------------------------------------------------------------------------

/// Manages AI sessions with version tracking.
///
/// - `start_session()` captures version + graph snapshot
/// - `complete_session()` checks for drift, detects conflicts
pub struct AISessionManager {
    vg: Arc<VersionedGraph>,
    sessions: HashMap<String, AISession>,
    max_age_seconds: f64,
    max_active: usize,
    next_id: u64,
}

impl AISessionManager {
    pub fn new(
        vg: Arc<VersionedGraph>,
        max_age_seconds: f64,
        max_active: usize,
    ) -> Self {
        Self {
            vg,
            sessions: HashMap::new(),
            max_age_seconds,
            max_active,
            next_id: 0,
        }
    }

    /// Create with default limits: 300s max age, 10 max active.
    pub fn with_defaults(vg: Arc<VersionedGraph>) -> Self {
        Self::new(vg, 300.0, 10)
    }

    /// Start a new AI session capturing current state.
    pub fn start_session(&mut self) -> AISession {
        self.cleanup_stale();

        let session_id = format!("session_{}", self.next_id);
        self.next_id += 1;

        // Acquire version and snapshot atomically to avoid TOCTTOU:
        // between two separate lock acquisitions another thread could
        // mutate the graph, making base_version inconsistent with the snapshot.
        let (base_version, snapshot) = self.vg.version_and_snapshot();

        let session = AISession {
            session_id: session_id.clone(),
            base_version,
            snapshot,
            created_at: now_secs(),
            completed: false,
        };

        self.sessions.insert(session_id, session.clone());
        session
    }

    /// Complete a session and check for conflicts.
    pub fn complete_session(
        &mut self,
        session_id: &str,
        proposed_changes: Option<&[GraphOperation]>,
    ) -> SessionResult {
        let session = match self.sessions.get_mut(session_id) {
            Some(s) => s,
            None => {
                return SessionResult {
                    status: "error".to_string(),
                    drift: 0,
                    conflicts: Vec::new(),
                    can_apply: false,
                };
            }
        };

        session.completed = true;
        let current_version = self.vg.version();
        let drift = current_version.saturating_sub(session.base_version);

        if drift == 0 {
            return SessionResult {
                status: "clean".to_string(),
                drift: 0,
                conflicts: Vec::new(),
                can_apply: true,
            };
        }

        let changes = match proposed_changes {
            Some(c) if !c.is_empty() => c,
            _ => {
                return SessionResult {
                    status: "clean_with_drift".to_string(),
                    drift,
                    conflicts: Vec::new(),
                    can_apply: true,
                };
            }
        };

        let conflicts = self.vg.detect_conflicts(session.base_version, changes);
        if !conflicts.is_empty() {
            return SessionResult {
                status: "conflicts".to_string(),
                drift,
                conflicts,
                can_apply: false,
            };
        }

        SessionResult {
            status: "clean_with_drift".to_string(),
            drift,
            conflicts: Vec::new(),
            can_apply: true,
        }
    }

    /// Look up a session by ID.
    pub fn get_session(&self, session_id: &str) -> Option<&AISession> {
        self.sessions.get(session_id)
    }

    /// Remove expired sessions and enforce `max_active` limit.
    fn cleanup_stale(&mut self) {
        let now = now_secs();

        // Remove old or completed sessions.
        let expired: Vec<String> = self
            .sessions
            .iter()
            .filter(|(_, s)| now - s.created_at > self.max_age_seconds || s.completed)
            .map(|(sid, _)| sid.clone())
            .collect();
        for sid in expired {
            self.sessions.remove(&sid);
        }

        // Enforce max active by removing the oldest.
        while self.sessions.len() >= self.max_active {
            let oldest_id = self
                .sessions
                .values()
                .min_by(|a, b| a.created_at.partial_cmp(&b.created_at).unwrap_or(std::cmp::Ordering::Equal))
                .map(|s| s.session_id.clone());
            if let Some(id) = oldest_id {
                self.sessions.remove(&id);
            } else {
                break;
            }
        }
    }
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;

    use streamrag_core::models::{EntityType, GraphNode, OpType};

    // -- Helpers ------------------------------------------------------------

    fn make_graph_op(
        op_type: OpType,
        node_id: &str,
        properties: HashMap<String, serde_json::Value>,
    ) -> GraphOperation {
        GraphOperation {
            op_type,
            node_id: node_id.to_string(),
            node_type: EntityType::Function,
            properties,
            edges: Vec::new(),
        }
    }

    fn make_node(id: &str, name: &str, file: &str) -> GraphNode {
        GraphNode {
            id: id.to_string(),
            node_type: EntityType::Function,
            name: name.to_string(),
            file_path: file.to_string(),
            line_start: 1,
            line_end: 10,
            properties: HashMap::new(),
        }
    }

    // -- VersionedGraph basic -----------------------------------------------

    #[test]
    fn test_initial_version_is_zero() {
        let vg = VersionedGraph::with_defaults(None);
        assert_eq!(vg.version(), 0);
    }

    #[test]
    fn test_record_operation_increments_version() {
        let vg = VersionedGraph::with_defaults(None);
        let op = make_graph_op(OpType::AddNode, "a", HashMap::new());
        let v1 = vg.record_operation(op.clone(), "src/lib.rs");
        assert_eq!(v1, 1);
        let v2 = vg.record_operation(op, "src/lib.rs");
        assert_eq!(v2, 2);
        assert_eq!(vg.version(), 2);
    }

    #[test]
    fn test_get_file_version() {
        let vg = VersionedGraph::with_defaults(None);
        assert_eq!(vg.get_file_version("src/lib.rs"), 0);

        let op = make_graph_op(OpType::AddNode, "a", HashMap::new());
        vg.record_operation(op, "src/lib.rs");
        assert_eq!(vg.get_file_version("src/lib.rs"), 1);
        assert_eq!(vg.get_file_version("other.rs"), 0);
    }

    #[test]
    fn test_get_operations_since() {
        let vg = VersionedGraph::with_defaults(None);
        let op1 = make_graph_op(OpType::AddNode, "a", HashMap::new());
        let op2 = make_graph_op(OpType::AddNode, "b", HashMap::new());
        let op3 = make_graph_op(OpType::UpdateNode, "a", HashMap::new());
        vg.record_operation(op1, "f1.rs");
        vg.record_operation(op2, "f2.rs");
        vg.record_operation(op3, "f1.rs");

        let since_0 = vg.get_operations_since(0);
        assert_eq!(since_0.len(), 3);

        let since_1 = vg.get_operations_since(1);
        assert_eq!(since_1.len(), 2);

        let since_3 = vg.get_operations_since(3);
        assert!(since_3.is_empty());
    }

    #[test]
    fn test_operation_log_trimming() {
        let vg = VersionedGraph::new(None, 5);
        for i in 0..10 {
            let op = make_graph_op(OpType::AddNode, &format!("n{}", i), HashMap::new());
            vg.record_operation(op, "f.rs");
        }
        // Only the last 5 should remain.
        let all = vg.get_operations_since(0);
        assert_eq!(all.len(), 5);
        // Versions 6..10
        assert_eq!(all[0].0, 6);
        assert_eq!(all[4].0, 10);
    }

    #[test]
    fn test_record_operation_empty_file_path() {
        let vg = VersionedGraph::with_defaults(None);
        let op = make_graph_op(OpType::AddNode, "a", HashMap::new());
        vg.record_operation(op, "");
        // No file version recorded for empty path.
        assert_eq!(vg.get_file_version(""), 0);
        assert_eq!(vg.version(), 1);
    }

    // -- Conflict detection -------------------------------------------------

    #[test]
    fn test_no_conflicts_when_no_drift() {
        let vg = VersionedGraph::with_defaults(None);
        let proposed = vec![make_graph_op(OpType::AddNode, "a", HashMap::new())];
        let conflicts = vg.detect_conflicts(0, &proposed);
        assert!(conflicts.is_empty());
    }

    #[test]
    fn test_deletion_conflict() {
        let vg = VersionedGraph::with_defaults(None);
        let remove_op = make_graph_op(OpType::RemoveNode, "a", HashMap::new());
        vg.record_operation(remove_op, "f.rs");

        let proposed = vec![make_graph_op(OpType::UpdateNode, "a", HashMap::new())];
        let conflicts = vg.detect_conflicts(0, &proposed);
        assert_eq!(conflicts.len(), 1);
        assert_eq!(conflicts[0].conflict_type, ConflictType::Deletion);
        assert_eq!(conflicts[0].severity, ConflictSeverity::Error);
    }

    #[test]
    fn test_rename_conflict() {
        let vg = VersionedGraph::with_defaults(None);
        let mut props = HashMap::new();
        props.insert(
            "renamed_from".to_string(),
            serde_json::json!("old_name"),
        );
        let rename_op = make_graph_op(OpType::UpdateNode, "a", props);
        vg.record_operation(rename_op, "f.rs");

        let proposed = vec![make_graph_op(OpType::UpdateNode, "a", HashMap::new())];
        let conflicts = vg.detect_conflicts(0, &proposed);
        assert!(conflicts
            .iter()
            .any(|c| c.conflict_type == ConflictType::Rename));
    }

    #[test]
    fn test_concurrent_edit_conflict() {
        let vg = VersionedGraph::with_defaults(None);
        let existing = make_graph_op(OpType::UpdateNode, "a", HashMap::new());
        vg.record_operation(existing, "f.rs");

        let proposed = vec![make_graph_op(OpType::UpdateNode, "a", HashMap::new())];
        let conflicts = vg.detect_conflicts(0, &proposed);
        assert_eq!(conflicts.len(), 1);
        assert_eq!(conflicts[0].conflict_type, ConflictType::ConcurrentEdit);
        assert_eq!(conflicts[0].severity, ConflictSeverity::Warning);
    }

    #[test]
    fn test_rename_reference_conflict() {
        let vg = VersionedGraph::with_defaults(None);
        let mut props = HashMap::new();
        props.insert(
            "renamed_from".to_string(),
            serde_json::json!("old_func"),
        );
        let rename_op = make_graph_op(OpType::UpdateNode, "x", props);
        vg.record_operation(rename_op, "f.rs");

        // Proposed op on a *different* node that references the old name in calls.
        let mut proposed_props = HashMap::new();
        proposed_props.insert(
            "calls".to_string(),
            serde_json::json!(["old_func", "other"]),
        );
        let proposed = vec![make_graph_op(OpType::AddNode, "b", proposed_props)];
        let conflicts = vg.detect_conflicts(0, &proposed);
        assert!(conflicts
            .iter()
            .any(|c| c.description.contains("old_func")));
    }

    #[test]
    fn test_no_conflict_for_unrelated_nodes() {
        let vg = VersionedGraph::with_defaults(None);
        let existing = make_graph_op(OpType::UpdateNode, "a", HashMap::new());
        vg.record_operation(existing, "f.rs");

        let proposed = vec![make_graph_op(OpType::UpdateNode, "b", HashMap::new())];
        let conflicts = vg.detect_conflicts(0, &proposed);
        assert!(conflicts.is_empty());
    }

    // -- Conflict resolution ------------------------------------------------

    #[test]
    fn test_resolve_rename_conflicts_calls() {
        let vg = VersionedGraph::with_defaults(None);
        let mut renames = HashMap::new();
        renames.insert("old_name".to_string(), "new_name".to_string());

        let mut props = HashMap::new();
        props.insert(
            "calls".to_string(),
            serde_json::json!(["old_name", "other"]),
        );
        let proposed = vec![make_graph_op(OpType::AddNode, "a", props)];

        let resolved = vg.resolve_rename_conflicts(&proposed, &renames);
        let calls = resolved[0]
            .properties
            .get("calls")
            .unwrap()
            .as_array()
            .unwrap();
        assert_eq!(calls[0].as_str().unwrap(), "new_name");
        assert_eq!(calls[1].as_str().unwrap(), "other");
    }

    #[test]
    fn test_resolve_rename_conflicts_uses() {
        let vg = VersionedGraph::with_defaults(None);
        let mut renames = HashMap::new();
        renames.insert("old_var".to_string(), "new_var".to_string());

        let mut props = HashMap::new();
        props.insert(
            "uses".to_string(),
            serde_json::json!(["old_var"]),
        );
        let proposed = vec![make_graph_op(OpType::AddNode, "a", props)];

        let resolved = vg.resolve_rename_conflicts(&proposed, &renames);
        let uses = resolved[0]
            .properties
            .get("uses")
            .unwrap()
            .as_array()
            .unwrap();
        assert_eq!(uses[0].as_str().unwrap(), "new_var");
    }

    #[test]
    fn test_resolve_deletion_conflicts() {
        let vg = VersionedGraph::with_defaults(None);
        let mut deleted = HashSet::new();
        deleted.insert("del_node".to_string());

        let proposed = vec![
            make_graph_op(OpType::UpdateNode, "del_node", HashMap::new()),
            make_graph_op(OpType::UpdateNode, "keep_node", HashMap::new()),
        ];

        let resolved = vg.resolve_deletion_conflicts(&proposed, &deleted);
        assert_eq!(resolved.len(), 1);
        assert_eq!(resolved[0].node_id, "keep_node");
    }

    // -- AISessionManager ---------------------------------------------------

    #[test]
    fn test_start_session_captures_state() {
        let vg = Arc::new(VersionedGraph::with_defaults(None));
        {
            let mut g = vg.graph.lock().unwrap();
            g.add_node(make_node("a", "foo", "f.rs"));
        }

        let mut mgr = AISessionManager::with_defaults(Arc::clone(&vg));
        let session = mgr.start_session();
        assert_eq!(session.session_id, "session_0");
        assert_eq!(session.base_version, 0);
        assert!(!session.completed);
        assert_eq!(session.snapshot.node_count(), 1);
    }

    #[test]
    fn test_session_ids_increment() {
        let vg = Arc::new(VersionedGraph::with_defaults(None));
        let mut mgr = AISessionManager::with_defaults(Arc::clone(&vg));
        let s0 = mgr.start_session();
        let s1 = mgr.start_session();
        assert_eq!(s0.session_id, "session_0");
        assert_eq!(s1.session_id, "session_1");
    }

    #[test]
    fn test_complete_session_clean() {
        let vg = Arc::new(VersionedGraph::with_defaults(None));
        let mut mgr = AISessionManager::with_defaults(Arc::clone(&vg));
        let session = mgr.start_session();

        let result = mgr.complete_session(&session.session_id, None);
        assert_eq!(result.status, "clean");
        assert_eq!(result.drift, 0);
        assert!(result.can_apply);
    }

    #[test]
    fn test_complete_session_clean_with_drift() {
        let vg = Arc::new(VersionedGraph::with_defaults(None));
        let mut mgr = AISessionManager::with_defaults(Arc::clone(&vg));
        let session = mgr.start_session();

        // Record an operation to create drift.
        let op = make_graph_op(OpType::AddNode, "x", HashMap::new());
        vg.record_operation(op, "f.rs");

        let result = mgr.complete_session(&session.session_id, None);
        assert_eq!(result.status, "clean_with_drift");
        assert_eq!(result.drift, 1);
        assert!(result.can_apply);
    }

    #[test]
    fn test_complete_session_with_conflicts() {
        let vg = Arc::new(VersionedGraph::with_defaults(None));
        let mut mgr = AISessionManager::with_defaults(Arc::clone(&vg));
        let session = mgr.start_session();

        // Record a removal operation to create a conflict.
        let remove_op = make_graph_op(OpType::RemoveNode, "a", HashMap::new());
        vg.record_operation(remove_op, "f.rs");

        let proposed = vec![make_graph_op(OpType::UpdateNode, "a", HashMap::new())];
        let result = mgr.complete_session(&session.session_id, Some(&proposed));
        assert_eq!(result.status, "conflicts");
        assert!(!result.can_apply);
        assert!(!result.conflicts.is_empty());
    }

    #[test]
    fn test_complete_session_drift_no_conflict() {
        let vg = Arc::new(VersionedGraph::with_defaults(None));
        let mut mgr = AISessionManager::with_defaults(Arc::clone(&vg));
        let session = mgr.start_session();

        // Drift on unrelated node.
        let op = make_graph_op(OpType::AddNode, "x", HashMap::new());
        vg.record_operation(op, "f.rs");

        let proposed = vec![make_graph_op(OpType::AddNode, "y", HashMap::new())];
        let result = mgr.complete_session(&session.session_id, Some(&proposed));
        assert_eq!(result.status, "clean_with_drift");
        assert_eq!(result.drift, 1);
        assert!(result.can_apply);
    }

    #[test]
    fn test_complete_session_unknown_id() {
        let vg = Arc::new(VersionedGraph::with_defaults(None));
        let mut mgr = AISessionManager::with_defaults(Arc::clone(&vg));
        let result = mgr.complete_session("nonexistent", None);
        assert_eq!(result.status, "error");
        assert!(!result.can_apply);
    }

    #[test]
    fn test_get_session() {
        let vg = Arc::new(VersionedGraph::with_defaults(None));
        let mut mgr = AISessionManager::with_defaults(Arc::clone(&vg));
        let session = mgr.start_session();
        assert!(mgr.get_session(&session.session_id).is_some());
        assert!(mgr.get_session("nonexistent").is_none());
    }

    #[test]
    fn test_cleanup_stale_removes_completed() {
        let vg = Arc::new(VersionedGraph::with_defaults(None));
        let mut mgr = AISessionManager::with_defaults(Arc::clone(&vg));

        let session = mgr.start_session();
        let sid = session.session_id.clone();

        // Complete it.
        mgr.complete_session(&sid, None);

        // Starting a new session triggers cleanup.
        let _ = mgr.start_session();
        assert!(mgr.get_session(&sid).is_none());
    }

    #[test]
    fn test_max_active_enforcement() {
        let vg = Arc::new(VersionedGraph::with_defaults(None));
        let mut mgr = AISessionManager::new(Arc::clone(&vg), 300.0, 3);

        // Start 3 sessions (fills to capacity).
        let _s0 = mgr.start_session();
        let _s1 = mgr.start_session();
        let _s2 = mgr.start_session();

        // Starting another should evict the oldest.
        let _s3 = mgr.start_session();

        // session_0 should have been evicted.
        assert!(mgr.get_session("session_0").is_none());
        // session_3 should exist.
        assert!(mgr.get_session("session_3").is_some());
    }

    #[test]
    fn test_snapshot_independence() {
        let vg = Arc::new(VersionedGraph::with_defaults(None));
        {
            let mut g = vg.graph.lock().unwrap();
            g.add_node(make_node("a", "foo", "f.rs"));
        }

        let mut mgr = AISessionManager::with_defaults(Arc::clone(&vg));
        let session = mgr.start_session();

        // Mutate the real graph after session started.
        {
            let mut g = vg.graph.lock().unwrap();
            g.add_node(make_node("b", "bar", "f.rs"));
        }

        // Session snapshot should still only have 1 node.
        assert_eq!(session.snapshot.node_count(), 1);
        // Real graph should have 2.
        assert_eq!(vg.graph.lock().unwrap().node_count(), 2);
    }

    #[test]
    fn test_thread_safety_version() {
        let vg = Arc::new(VersionedGraph::with_defaults(None));
        let vg2 = Arc::clone(&vg);

        let handle = std::thread::spawn(move || {
            for _ in 0..100 {
                let op = make_graph_op(OpType::AddNode, "a", HashMap::new());
                vg2.record_operation(op, "f.rs");
            }
        });

        for _ in 0..100 {
            let op = make_graph_op(OpType::AddNode, "b", HashMap::new());
            vg.record_operation(op, "f.rs");
        }

        handle.join().unwrap();
        assert_eq!(vg.version(), 200);
    }
}
