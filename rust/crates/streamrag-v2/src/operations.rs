//! Fine-grained graph operations with inverse support and atomic batches.
//!
//! Port of `streamrag/v2/operations.py`.

use std::collections::HashMap;

use streamrag_core::graph::LiquidGraph;
use streamrag_core::models::{EdgeType, EntityType, GraphEdge, GraphNode};

// ---------------------------------------------------------------------------
// Trait
// ---------------------------------------------------------------------------

/// A single, reversible graph mutation.
///
/// `apply` may capture state (e.g. the node that was removed) so that
/// `inverse` can undo the change.  This is why `apply` takes `&mut self`.
pub trait GraphOp: Send + Sync {
    /// Apply this operation to the graph. Returns `true` on success.
    fn apply(&mut self, graph: &mut LiquidGraph) -> bool;

    /// Return the inverse operation that undoes this one.
    fn inverse(&self) -> Box<dyn GraphOp>;
}

// ---------------------------------------------------------------------------
// AddNode
// ---------------------------------------------------------------------------

/// Add a node (and optionally edges) to the graph.
pub struct AddNode {
    pub node: GraphNode,
    pub edges: Vec<GraphEdge>,
}

impl AddNode {
    pub fn new(node: GraphNode) -> Self {
        Self {
            node,
            edges: Vec::new(),
        }
    }

    pub fn with_edges(node: GraphNode, edges: Vec<GraphEdge>) -> Self {
        Self { node, edges }
    }
}

impl GraphOp for AddNode {
    fn apply(&mut self, graph: &mut LiquidGraph) -> bool {
        if graph.get_node(&self.node.id).is_some() {
            return false;
        }
        graph.add_node(self.node.clone());
        for edge in &self.edges {
            graph.add_edge(edge.clone());
        }
        true
    }

    fn inverse(&self) -> Box<dyn GraphOp> {
        Box::new(RemoveNode {
            node_id: self.node.id.clone(),
            captured_node: Some(self.node.clone()),
            captured_edges: self.edges.clone(),
        })
    }
}

// ---------------------------------------------------------------------------
// RemoveNode
// ---------------------------------------------------------------------------

/// Remove a node and its edges from the graph.
pub struct RemoveNode {
    pub node_id: String,
    /// Captured during `apply` so that `inverse` can restore the node.
    captured_node: Option<GraphNode>,
    /// Captured outgoing edges so that `inverse` can restore them.
    captured_edges: Vec<GraphEdge>,
}

impl RemoveNode {
    pub fn new(node_id: String) -> Self {
        Self {
            node_id,
            captured_node: None,
            captured_edges: Vec::new(),
        }
    }
}

impl GraphOp for RemoveNode {
    fn apply(&mut self, graph: &mut LiquidGraph) -> bool {
        let node = match graph.get_node(&self.node_id) {
            Some(n) => n.clone(),
            None => return false,
        };

        // Capture outgoing and incoming edges before removal (cascade will delete them).
        self.captured_edges = graph
            .get_outgoing_edges(&self.node_id)
            .into_iter()
            .cloned()
            .collect::<Vec<_>>();
        let incoming: Vec<GraphEdge> = graph
            .get_incoming_edges(&self.node_id)
            .into_iter()
            .cloned()
            .collect();
        self.captured_edges.extend(incoming);

        self.captured_node = Some(node);
        graph.remove_node(&self.node_id);
        true
    }

    fn inverse(&self) -> Box<dyn GraphOp> {
        match &self.captured_node {
            Some(node) => Box::new(AddNode {
                node: node.clone(),
                edges: self.captured_edges.clone(),
            }),
            None => {
                // Fallback: create a placeholder node so the inverse is still valid.
                let placeholder = GraphNode {
                    id: self.node_id.clone(),
                    node_type: EntityType::default(),
                    name: String::new(),
                    file_path: String::new(),
                    line_start: 0,
                    line_end: 0,
                    properties: HashMap::new(),
                };
                Box::new(AddNode {
                    node: placeholder,
                    edges: Vec::new(),
                })
            }
        }
    }
}

// ---------------------------------------------------------------------------
// UpdateNode
// ---------------------------------------------------------------------------

/// Update properties on an existing node.
pub struct UpdateNode {
    pub node_id: String,
    pub updates: HashMap<String, serde_json::Value>,
    /// Keys that should be removed during `apply` (used by inverse ops
    /// to remove keys that were absent before the original operation).
    keys_to_remove: Vec<String>,
    /// Previous values captured during `apply`.
    previous_values: HashMap<String, Option<serde_json::Value>>,
}

impl UpdateNode {
    pub fn new(node_id: String, updates: HashMap<String, serde_json::Value>) -> Self {
        Self {
            node_id,
            updates,
            keys_to_remove: Vec::new(),
            previous_values: HashMap::new(),
        }
    }
}

impl GraphOp for UpdateNode {
    fn apply(&mut self, graph: &mut LiquidGraph) -> bool {
        let node = match graph.get_node_mut(&self.node_id) {
            Some(n) => n,
            None => return false,
        };
        self.previous_values.clear();
        for (key, value) in &self.updates {
            let old = node.properties.get(key).cloned();
            self.previous_values.insert(key.clone(), old);
            node.properties.insert(key.clone(), value.clone());
        }
        // Remove keys that were absent before the original operation
        for key in &self.keys_to_remove {
            node.properties.remove(key);
        }
        true
    }

    fn inverse(&self) -> Box<dyn GraphOp> {
        // Build a map that restores the old values.  Keys that were absent
        // (old_val == None) are tracked in keys_to_remove so the inverse
        // removes them instead of setting them to Null.
        let mut restore: HashMap<String, serde_json::Value> = HashMap::new();
        let mut restore_prev: HashMap<String, Option<serde_json::Value>> = HashMap::new();
        let mut keys_to_remove: Vec<String> = Vec::new();
        for (key, old_val) in &self.previous_values {
            match old_val {
                Some(val) => {
                    restore.insert(key.clone(), val.clone());
                    restore_prev.insert(key.clone(), self.updates.get(key).cloned());
                }
                None => {
                    // Key was absent before this operation; the inverse should
                    // remove it rather than setting it to Null.
                    keys_to_remove.push(key.clone());
                }
            }
        }
        Box::new(UpdateNode {
            node_id: self.node_id.clone(),
            updates: restore,
            keys_to_remove,
            previous_values: restore_prev,
        })
    }
}

// ---------------------------------------------------------------------------
// RenameNode
// ---------------------------------------------------------------------------

/// Rename a node.  The node ID stays the same; edges are preserved.
///
/// Because the Rust `LiquidGraph` keeps a private `nodes_by_name` index we
/// cannot mutate it directly.  Instead we remove the node, change its name,
/// and re-add it.  Edges are captured and restored.
pub struct RenameNode {
    pub node_id: String,
    pub old_name: String,
    pub new_name: String,
    /// Previous value of the "renamed_from" property, captured during `apply`.
    previous_renamed_from: Option<serde_json::Value>,
}

impl RenameNode {
    pub fn new(node_id: String, old_name: String, new_name: String) -> Self {
        Self {
            node_id,
            old_name,
            new_name,
            previous_renamed_from: None,
        }
    }
}

impl GraphOp for RenameNode {
    fn apply(&mut self, graph: &mut LiquidGraph) -> bool {
        let node = match graph.get_node(&self.node_id) {
            Some(n) => n.clone(),
            None => return false,
        };

        // Capture all edges (both outgoing from and incoming to this node).
        let outgoing: Vec<GraphEdge> = graph
            .get_outgoing_edges(&self.node_id)
            .into_iter()
            .cloned()
            .collect();
        let incoming: Vec<GraphEdge> = graph
            .get_incoming_edges(&self.node_id)
            .into_iter()
            .cloned()
            .collect();

        // Save previous value of "renamed_from" before overwriting.
        let prev = node.properties.get("renamed_from").cloned();

        // Remove the node (cascades edges).
        graph.remove_node(&self.node_id);

        // Re-add with new name.
        let mut renamed = node;
        renamed.name = self.new_name.clone();

        // If previous_renamed_from was pre-populated (by inverse()), restore it;
        // otherwise set renamed_from to old_name and capture the previous value.
        if let Some(ref restore_val) = self.previous_renamed_from {
            // Restoring from an inverse: put back the old property value.
            match restore_val.as_null() {
                Some(_) => { renamed.properties.remove("renamed_from"); }
                None => { renamed.properties.insert("renamed_from".to_string(), restore_val.clone()); }
            }
        } else {
            self.previous_renamed_from = prev;
            renamed
                .properties
                .insert("renamed_from".to_string(), serde_json::json!(self.old_name));
        }
        graph.add_node(renamed);

        // Restore edges.
        for e in outgoing {
            graph.add_edge(e);
        }
        for e in incoming {
            graph.add_edge(e);
        }

        true
    }

    fn inverse(&self) -> Box<dyn GraphOp> {
        // Restore the previous_renamed_from value. If there was no previous
        // value (None), use serde_json::Value::Null as a sentinel to indicate
        // the property should be removed.
        let restore = self
            .previous_renamed_from
            .clone()
            .unwrap_or(serde_json::Value::Null);
        Box::new(RenameNode {
            node_id: self.node_id.clone(),
            old_name: self.new_name.clone(),
            new_name: self.old_name.clone(),
            previous_renamed_from: Some(restore),
        })
    }
}

// ---------------------------------------------------------------------------
// MoveNode
// ---------------------------------------------------------------------------

/// Move a node to a different file / location.
///
/// Same index-update strategy as `RenameNode`: remove, mutate, re-add.
pub struct MoveNode {
    pub node_id: String,
    pub old_file_path: String,
    pub new_file_path: String,
    pub old_line_start: u32,
    pub new_line_start: u32,
    pub old_line_end: u32,
    pub new_line_end: u32,
}

impl MoveNode {
    #[allow(clippy::too_many_arguments)]
    pub fn new(
        node_id: String,
        old_file_path: String,
        new_file_path: String,
        old_line_start: u32,
        new_line_start: u32,
        old_line_end: u32,
        new_line_end: u32,
    ) -> Self {
        Self {
            node_id,
            old_file_path,
            new_file_path,
            old_line_start,
            new_line_start,
            old_line_end,
            new_line_end,
        }
    }
}

impl GraphOp for MoveNode {
    fn apply(&mut self, graph: &mut LiquidGraph) -> bool {
        let node = match graph.get_node(&self.node_id) {
            Some(n) => n.clone(),
            None => return false,
        };

        // Capture edges.
        let outgoing: Vec<GraphEdge> = graph
            .get_outgoing_edges(&self.node_id)
            .into_iter()
            .cloned()
            .collect();
        let incoming: Vec<GraphEdge> = graph
            .get_incoming_edges(&self.node_id)
            .into_iter()
            .cloned()
            .collect();

        graph.remove_node(&self.node_id);

        let mut moved = node;
        moved.file_path = self.new_file_path.clone();
        moved.line_start = self.new_line_start;
        moved.line_end = self.new_line_end;
        graph.add_node(moved);

        for e in outgoing {
            graph.add_edge(e);
        }
        for e in incoming {
            graph.add_edge(e);
        }

        true
    }

    fn inverse(&self) -> Box<dyn GraphOp> {
        Box::new(MoveNode {
            node_id: self.node_id.clone(),
            old_file_path: self.new_file_path.clone(),
            new_file_path: self.old_file_path.clone(),
            old_line_start: self.new_line_start,
            new_line_start: self.old_line_start,
            old_line_end: self.new_line_end,
            new_line_end: self.old_line_end,
        })
    }
}

// ---------------------------------------------------------------------------
// AddEdge
// ---------------------------------------------------------------------------

/// Add an edge to the graph.
pub struct AddEdge {
    pub edge: GraphEdge,
}

impl AddEdge {
    pub fn new(edge: GraphEdge) -> Self {
        Self { edge }
    }
}

impl GraphOp for AddEdge {
    fn apply(&mut self, graph: &mut LiquidGraph) -> bool {
        // Validate that both source and target nodes exist before adding the edge.
        if graph.get_node(&self.edge.source_id).is_none()
            || graph.get_node(&self.edge.target_id).is_none()
        {
            return false;
        }
        graph.add_edge(self.edge.clone());
        true
    }

    fn inverse(&self) -> Box<dyn GraphOp> {
        Box::new(RemoveEdge {
            source_id: self.edge.source_id.clone(),
            target_id: self.edge.target_id.clone(),
            edge_type: self.edge.edge_type,
            captured_edge: None,
        })
    }
}

// ---------------------------------------------------------------------------
// RemoveEdge
// ---------------------------------------------------------------------------

/// Remove an edge from the graph.
pub struct RemoveEdge {
    pub source_id: String,
    pub target_id: String,
    pub edge_type: EdgeType,
    /// Captured during `apply` for the inverse.
    captured_edge: Option<GraphEdge>,
}

impl RemoveEdge {
    pub fn new(source_id: String, target_id: String, edge_type: EdgeType) -> Self {
        Self {
            source_id,
            target_id,
            edge_type,
            captured_edge: None,
        }
    }
}

impl GraphOp for RemoveEdge {
    fn apply(&mut self, graph: &mut LiquidGraph) -> bool {
        match graph.remove_edge(&self.source_id, &self.target_id, self.edge_type) {
            Some(edge) => {
                self.captured_edge = Some(edge);
                true
            }
            None => false,
        }
    }

    fn inverse(&self) -> Box<dyn GraphOp> {
        let edge = self.captured_edge.clone().unwrap_or_else(|| GraphEdge {
            source_id: self.source_id.clone(),
            target_id: self.target_id.clone(),
            edge_type: self.edge_type,
            properties: HashMap::new(),
        });
        Box::new(AddEdge { edge })
    }
}

// ---------------------------------------------------------------------------
// RetargetEdge
// ---------------------------------------------------------------------------

/// Change the target of an existing edge.
pub struct RetargetEdge {
    pub source_id: String,
    pub old_target_id: String,
    pub new_target_id: String,
    pub edge_type: EdgeType,
}

impl RetargetEdge {
    pub fn new(
        source_id: String,
        old_target_id: String,
        new_target_id: String,
        edge_type: EdgeType,
    ) -> Self {
        Self {
            source_id,
            old_target_id,
            new_target_id,
            edge_type,
        }
    }
}

impl GraphOp for RetargetEdge {
    fn apply(&mut self, graph: &mut LiquidGraph) -> bool {
        let removed = graph.remove_edge(&self.source_id, &self.old_target_id, self.edge_type);
        match removed {
            Some(edge) => {
                let retargeted = GraphEdge {
                    source_id: self.source_id.clone(),
                    target_id: self.new_target_id.clone(),
                    edge_type: self.edge_type,
                    properties: edge.properties,
                };
                graph.add_edge(retargeted);
                true
            }
            None => false,
        }
    }

    fn inverse(&self) -> Box<dyn GraphOp> {
        Box::new(RetargetEdge {
            source_id: self.source_id.clone(),
            old_target_id: self.new_target_id.clone(),
            new_target_id: self.old_target_id.clone(),
            edge_type: self.edge_type,
        })
    }
}

// ---------------------------------------------------------------------------
// SetNodeProperty
// ---------------------------------------------------------------------------

/// Set a single property on a node.
pub struct SetNodeProperty {
    pub node_id: String,
    pub key: String,
    pub new_value: serde_json::Value,
    /// Captured old value during `apply`.
    old_value: Option<serde_json::Value>,
    /// If true, the key was absent before and the inverse should remove it.
    was_absent: bool,
}

impl SetNodeProperty {
    pub fn new(node_id: String, key: String, new_value: serde_json::Value) -> Self {
        Self {
            node_id,
            key,
            new_value,
            old_value: None,
            was_absent: false,
        }
    }
}

impl GraphOp for SetNodeProperty {
    fn apply(&mut self, graph: &mut LiquidGraph) -> bool {
        let node = match graph.get_node_mut(&self.node_id) {
            Some(n) => n,
            None => return false,
        };
        self.old_value = node.properties.get(&self.key).cloned();
        self.was_absent = self.old_value.is_none();
        if self.was_absent && self.new_value.is_null() {
            // Inverse operation: key was absent, remove it instead of setting null
            node.properties.remove(&self.key);
        } else {
            node.properties
                .insert(self.key.clone(), self.new_value.clone());
        }
        true
    }

    fn inverse(&self) -> Box<dyn GraphOp> {
        if self.was_absent {
            // Key was absent before; the inverse should remove it.
            // Use Null as a sentinel, and was_absent=true so apply() removes the key.
            Box::new(SetNodeProperty {
                node_id: self.node_id.clone(),
                key: self.key.clone(),
                new_value: serde_json::Value::Null,
                old_value: Some(self.new_value.clone()),
                was_absent: true,
            })
        } else {
            Box::new(SetNodeProperty {
                node_id: self.node_id.clone(),
                key: self.key.clone(),
                new_value: self.old_value.clone().unwrap(),
                old_value: Some(self.new_value.clone()),
                was_absent: false,
            })
        }
    }
}

// ---------------------------------------------------------------------------
// OperationBatch
// ---------------------------------------------------------------------------

/// Atomic transaction: applies all ops or rolls back on first failure.
pub struct OperationBatch {
    operations: Vec<Box<dyn GraphOp>>,
    applied: Vec<usize>,
}

impl OperationBatch {
    pub fn new(operations: Vec<Box<dyn GraphOp>>) -> Self {
        Self {
            operations,
            applied: Vec::new(),
        }
    }

    /// Apply all operations. On the first failure, roll back the ones that
    /// succeeded (best-effort) and return `false`.
    pub fn apply(&mut self, graph: &mut LiquidGraph) -> bool {
        self.applied.clear();
        for (i, op) in self.operations.iter_mut().enumerate() {
            if op.apply(graph) {
                self.applied.push(i);
            } else {
                self.rollback(graph);
                return false;
            }
        }
        true
    }

    /// Roll back applied operations via their inverses in reverse order.
    /// Best-effort: failures during rollback are logged as warnings.
    fn rollback(&mut self, graph: &mut LiquidGraph) {
        for &i in self.applied.iter().rev() {
            let mut inv = self.operations[i].inverse();
            if !inv.apply(graph) {
                eprintln!(
                    "Warning: inverse operation failed during rollback for operation index {}",
                    i
                );
            }
        }
        self.applied.clear();
    }
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;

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

    fn make_edge(src: &str, tgt: &str, etype: EdgeType) -> GraphEdge {
        GraphEdge {
            source_id: src.to_string(),
            target_id: tgt.to_string(),
            edge_type: etype,
            properties: HashMap::new(),
        }
    }

    // --- AddNode / RemoveNode round-trip ---

    #[test]
    fn test_add_node_success() {
        let mut g = LiquidGraph::new();
        let node = make_node("a", "foo", "f.rs", EntityType::Function);
        let mut op = AddNode::new(node.clone());
        assert!(op.apply(&mut g));
        assert!(g.get_node("a").is_some());
    }

    #[test]
    fn test_add_node_duplicate_fails() {
        let mut g = LiquidGraph::new();
        let node = make_node("a", "foo", "f.rs", EntityType::Function);
        g.add_node(node.clone());
        let mut op = AddNode::new(node);
        assert!(!op.apply(&mut g));
    }

    #[test]
    fn test_add_node_with_edges() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("b", "bar", "f.rs", EntityType::Function));
        let node = make_node("a", "foo", "f.rs", EntityType::Function);
        let edge = make_edge("a", "b", EdgeType::Calls);
        let mut op = AddNode::with_edges(node, vec![edge]);
        assert!(op.apply(&mut g));
        assert_eq!(g.edge_count(), 1);
    }

    #[test]
    fn test_remove_node_success() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "f.rs", EntityType::Function));
        let mut op = RemoveNode::new("a".to_string());
        assert!(op.apply(&mut g));
        assert!(g.get_node("a").is_none());
    }

    #[test]
    fn test_remove_node_missing_fails() {
        let mut g = LiquidGraph::new();
        let mut op = RemoveNode::new("nonexistent".to_string());
        assert!(!op.apply(&mut g));
    }

    #[test]
    fn test_add_remove_inverse_roundtrip() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("b", "bar", "f.rs", EntityType::Function));
        let node = make_node("a", "foo", "f.rs", EntityType::Function);
        let edge = make_edge("a", "b", EdgeType::Calls);
        let mut op = AddNode::with_edges(node, vec![edge]);
        op.apply(&mut g);
        assert_eq!(g.node_count(), 2);
        assert_eq!(g.edge_count(), 1);

        // Inverse of AddNode is RemoveNode.
        let mut inv = op.inverse();
        inv.apply(&mut g);
        assert_eq!(g.node_count(), 1);
        assert_eq!(g.edge_count(), 0);
    }

    #[test]
    fn test_remove_node_inverse_restores() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "f.rs", EntityType::Function));
        g.add_node(make_node("b", "bar", "f.rs", EntityType::Function));
        g.add_edge(make_edge("a", "b", EdgeType::Calls));

        let mut op = RemoveNode::new("a".to_string());
        op.apply(&mut g);
        assert!(g.get_node("a").is_none());
        assert_eq!(g.edge_count(), 0);

        // Inverse of RemoveNode is AddNode with captured state.
        let mut inv = op.inverse();
        inv.apply(&mut g);
        assert!(g.get_node("a").is_some());
        assert_eq!(g.get_node("a").unwrap().name, "foo");
        assert_eq!(g.edge_count(), 1);
    }

    // --- UpdateNode ---

    #[test]
    fn test_update_node_success() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "f.rs", EntityType::Function));

        let mut updates = HashMap::new();
        updates.insert("key1".to_string(), serde_json::json!("value1"));
        let mut op = UpdateNode::new("a".to_string(), updates);
        assert!(op.apply(&mut g));
        assert_eq!(
            g.get_node("a").unwrap().properties.get("key1"),
            Some(&serde_json::json!("value1"))
        );
    }

    #[test]
    fn test_update_node_missing_fails() {
        let mut g = LiquidGraph::new();
        let mut op = UpdateNode::new("x".to_string(), HashMap::new());
        assert!(!op.apply(&mut g));
    }

    #[test]
    fn test_update_node_inverse() {
        let mut g = LiquidGraph::new();
        let mut node = make_node("a", "foo", "f.rs", EntityType::Function);
        node.properties
            .insert("key1".to_string(), serde_json::json!("old_val"));
        g.add_node(node);

        let mut updates = HashMap::new();
        updates.insert("key1".to_string(), serde_json::json!("new_val"));
        let mut op = UpdateNode::new("a".to_string(), updates);
        op.apply(&mut g);
        assert_eq!(
            g.get_node("a").unwrap().properties.get("key1"),
            Some(&serde_json::json!("new_val"))
        );

        let mut inv = op.inverse();
        inv.apply(&mut g);
        assert_eq!(
            g.get_node("a").unwrap().properties.get("key1"),
            Some(&serde_json::json!("old_val"))
        );
    }

    // --- RenameNode ---

    #[test]
    fn test_rename_node_success() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "f.rs", EntityType::Function));

        let mut op = RenameNode::new("a".to_string(), "foo".to_string(), "bar".to_string());
        assert!(op.apply(&mut g));
        assert_eq!(g.get_node("a").unwrap().name, "bar");
        // Check renamed_from property.
        assert_eq!(
            g.get_node("a").unwrap().properties.get("renamed_from"),
            Some(&serde_json::json!("foo"))
        );
    }

    #[test]
    fn test_rename_node_preserves_edges() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "f.rs", EntityType::Function));
        g.add_node(make_node("b", "bar", "f.rs", EntityType::Function));
        g.add_edge(make_edge("a", "b", EdgeType::Calls));

        let mut op = RenameNode::new("a".to_string(), "foo".to_string(), "baz".to_string());
        op.apply(&mut g);
        assert_eq!(g.edge_count(), 1);
        assert_eq!(g.get_outgoing_edges("a").len(), 1);
    }

    #[test]
    fn test_rename_node_missing_fails() {
        let mut g = LiquidGraph::new();
        let mut op = RenameNode::new("x".to_string(), "old".to_string(), "new".to_string());
        assert!(!op.apply(&mut g));
    }

    #[test]
    fn test_rename_node_inverse() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "f.rs", EntityType::Function));

        let mut op = RenameNode::new("a".to_string(), "foo".to_string(), "bar".to_string());
        op.apply(&mut g);
        assert_eq!(g.get_node("a").unwrap().name, "bar");

        let mut inv = op.inverse();
        inv.apply(&mut g);
        assert_eq!(g.get_node("a").unwrap().name, "foo");
    }

    #[test]
    fn test_rename_updates_name_index() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "f.rs", EntityType::Function));

        let mut op = RenameNode::new("a".to_string(), "foo".to_string(), "bar".to_string());
        op.apply(&mut g);

        // Old name should not find the node.
        assert!(g.get_node_by_name("foo").is_none());
        // New name should find it.
        assert!(g.get_node_by_name("bar").is_some());
    }

    // --- MoveNode ---

    #[test]
    fn test_move_node_success() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "old.rs", EntityType::Function));

        let mut op = MoveNode::new(
            "a".to_string(),
            "old.rs".to_string(),
            "new.rs".to_string(),
            1,
            20,
            10,
            30,
        );
        assert!(op.apply(&mut g));
        let node = g.get_node("a").unwrap();
        assert_eq!(node.file_path, "new.rs");
        assert_eq!(node.line_start, 20);
        assert_eq!(node.line_end, 30);
    }

    #[test]
    fn test_move_node_preserves_edges() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "old.rs", EntityType::Function));
        g.add_node(make_node("b", "bar", "other.rs", EntityType::Function));
        g.add_edge(make_edge("a", "b", EdgeType::Calls));

        let mut op = MoveNode::new(
            "a".to_string(),
            "old.rs".to_string(),
            "new.rs".to_string(),
            1,
            20,
            10,
            30,
        );
        op.apply(&mut g);
        assert_eq!(g.edge_count(), 1);
    }

    #[test]
    fn test_move_node_updates_file_index() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "old.rs", EntityType::Function));

        let mut op = MoveNode::new(
            "a".to_string(),
            "old.rs".to_string(),
            "new.rs".to_string(),
            1,
            20,
            10,
            30,
        );
        op.apply(&mut g);

        assert!(g.get_nodes_by_file("old.rs").is_empty());
        assert_eq!(g.get_nodes_by_file("new.rs").len(), 1);
    }

    #[test]
    fn test_move_node_inverse() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "old.rs", EntityType::Function));

        let mut op = MoveNode::new(
            "a".to_string(),
            "old.rs".to_string(),
            "new.rs".to_string(),
            1,
            20,
            10,
            30,
        );
        op.apply(&mut g);

        let mut inv = op.inverse();
        inv.apply(&mut g);
        let node = g.get_node("a").unwrap();
        assert_eq!(node.file_path, "old.rs");
        assert_eq!(node.line_start, 1);
        assert_eq!(node.line_end, 10);
    }

    // --- AddEdge / RemoveEdge ---

    #[test]
    fn test_add_edge_success() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "f.rs", EntityType::Function));
        g.add_node(make_node("b", "bar", "f.rs", EntityType::Function));
        let mut op = AddEdge::new(make_edge("a", "b", EdgeType::Calls));
        assert!(op.apply(&mut g));
        assert_eq!(g.edge_count(), 1);
    }

    #[test]
    fn test_remove_edge_success() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "f.rs", EntityType::Function));
        g.add_node(make_node("b", "bar", "f.rs", EntityType::Function));
        g.add_edge(make_edge("a", "b", EdgeType::Calls));

        let mut op = RemoveEdge::new("a".to_string(), "b".to_string(), EdgeType::Calls);
        assert!(op.apply(&mut g));
        assert_eq!(g.edge_count(), 0);
    }

    #[test]
    fn test_remove_edge_missing_fails() {
        let mut g = LiquidGraph::new();
        let mut op = RemoveEdge::new("x".to_string(), "y".to_string(), EdgeType::Calls);
        assert!(!op.apply(&mut g));
    }

    #[test]
    fn test_add_remove_edge_inverse() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "f.rs", EntityType::Function));
        g.add_node(make_node("b", "bar", "f.rs", EntityType::Function));

        let mut op = AddEdge::new(make_edge("a", "b", EdgeType::Calls));
        op.apply(&mut g);
        assert_eq!(g.edge_count(), 1);

        let mut inv = op.inverse();
        inv.apply(&mut g);
        assert_eq!(g.edge_count(), 0);
    }

    #[test]
    fn test_remove_edge_inverse_restores() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "f.rs", EntityType::Function));
        g.add_node(make_node("b", "bar", "f.rs", EntityType::Function));
        g.add_edge(make_edge("a", "b", EdgeType::Calls));

        let mut op = RemoveEdge::new("a".to_string(), "b".to_string(), EdgeType::Calls);
        op.apply(&mut g);
        assert_eq!(g.edge_count(), 0);

        let mut inv = op.inverse();
        inv.apply(&mut g);
        assert_eq!(g.edge_count(), 1);
    }

    // --- RetargetEdge ---

    #[test]
    fn test_retarget_edge_success() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "a", "f.rs", EntityType::Function));
        g.add_node(make_node("b", "b", "f.rs", EntityType::Function));
        g.add_node(make_node("c", "c", "f.rs", EntityType::Function));
        g.add_edge(make_edge("a", "b", EdgeType::Calls));

        let mut op = RetargetEdge::new(
            "a".to_string(),
            "b".to_string(),
            "c".to_string(),
            EdgeType::Calls,
        );
        assert!(op.apply(&mut g));
        assert_eq!(g.edge_count(), 1);
        let edges = g.get_outgoing_edges("a");
        assert_eq!(edges[0].target_id, "c");
    }

    #[test]
    fn test_retarget_edge_missing_fails() {
        let mut g = LiquidGraph::new();
        let mut op = RetargetEdge::new(
            "a".to_string(),
            "b".to_string(),
            "c".to_string(),
            EdgeType::Calls,
        );
        assert!(!op.apply(&mut g));
    }

    #[test]
    fn test_retarget_edge_inverse() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "a", "f.rs", EntityType::Function));
        g.add_node(make_node("b", "b", "f.rs", EntityType::Function));
        g.add_node(make_node("c", "c", "f.rs", EntityType::Function));
        g.add_edge(make_edge("a", "b", EdgeType::Calls));

        let mut op = RetargetEdge::new(
            "a".to_string(),
            "b".to_string(),
            "c".to_string(),
            EdgeType::Calls,
        );
        op.apply(&mut g);

        let mut inv = op.inverse();
        inv.apply(&mut g);
        let edges = g.get_outgoing_edges("a");
        assert_eq!(edges[0].target_id, "b");
    }

    // --- SetNodeProperty ---

    #[test]
    fn test_set_node_property_success() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "f.rs", EntityType::Function));

        let mut op = SetNodeProperty::new(
            "a".to_string(),
            "status".to_string(),
            serde_json::json!("active"),
        );
        assert!(op.apply(&mut g));
        assert_eq!(
            g.get_node("a").unwrap().properties.get("status"),
            Some(&serde_json::json!("active"))
        );
    }

    #[test]
    fn test_set_node_property_missing_fails() {
        let mut g = LiquidGraph::new();
        let mut op = SetNodeProperty::new(
            "x".to_string(),
            "key".to_string(),
            serde_json::json!(1),
        );
        assert!(!op.apply(&mut g));
    }

    #[test]
    fn test_set_node_property_inverse() {
        let mut g = LiquidGraph::new();
        let mut node = make_node("a", "foo", "f.rs", EntityType::Function);
        node.properties
            .insert("status".to_string(), serde_json::json!("old"));
        g.add_node(node);

        let mut op = SetNodeProperty::new(
            "a".to_string(),
            "status".to_string(),
            serde_json::json!("new"),
        );
        op.apply(&mut g);

        let mut inv = op.inverse();
        inv.apply(&mut g);
        assert_eq!(
            g.get_node("a").unwrap().properties.get("status"),
            Some(&serde_json::json!("old"))
        );
    }

    // --- OperationBatch ---

    #[test]
    fn test_batch_all_succeed() {
        let mut g = LiquidGraph::new();
        let ops: Vec<Box<dyn GraphOp>> = vec![
            Box::new(AddNode::new(make_node("a", "foo", "f.rs", EntityType::Function))),
            Box::new(AddNode::new(make_node("b", "bar", "f.rs", EntityType::Function))),
            Box::new(AddEdge::new(make_edge("a", "b", EdgeType::Calls))),
        ];
        let mut batch = OperationBatch::new(ops);
        assert!(batch.apply(&mut g));
        assert_eq!(g.node_count(), 2);
        assert_eq!(g.edge_count(), 1);
    }

    #[test]
    fn test_batch_rollback_on_failure() {
        let mut g = LiquidGraph::new();
        // Pre-add "a" so the second AddNode("a") will fail.
        g.add_node(make_node("a", "foo", "f.rs", EntityType::Function));

        let ops: Vec<Box<dyn GraphOp>> = vec![
            Box::new(AddNode::new(make_node("b", "bar", "f.rs", EntityType::Function))),
            Box::new(AddNode::new(make_node("a", "dup", "f.rs", EntityType::Function))), // fails
        ];
        let mut batch = OperationBatch::new(ops);
        assert!(!batch.apply(&mut g));
        // "b" should have been rolled back.
        assert!(g.get_node("b").is_none());
        // "a" should still be the original.
        assert_eq!(g.get_node("a").unwrap().name, "foo");
    }

    #[test]
    fn test_batch_rollback_restores_graph() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("c", "baz", "f.rs", EntityType::Function));

        let ops: Vec<Box<dyn GraphOp>> = vec![
            Box::new(AddNode::new(make_node("a", "foo", "f.rs", EntityType::Function))),
            Box::new(AddEdge::new(make_edge("a", "c", EdgeType::Calls))),
            // This will fail because "d" doesn't exist to remove.
            Box::new(RemoveEdge::new("x".to_string(), "y".to_string(), EdgeType::Calls)),
        ];
        let mut batch = OperationBatch::new(ops);
        assert!(!batch.apply(&mut g));
        // Node "a" and the edge should have been rolled back.
        assert!(g.get_node("a").is_none());
        assert_eq!(g.edge_count(), 0);
        // "c" should still be there.
        assert!(g.get_node("c").is_some());
    }

    #[test]
    fn test_empty_batch_succeeds() {
        let mut g = LiquidGraph::new();
        let mut batch = OperationBatch::new(Vec::new());
        assert!(batch.apply(&mut g));
    }
}
