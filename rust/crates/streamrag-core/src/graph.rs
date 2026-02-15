use std::collections::{HashMap, HashSet, VecDeque};

use regex::Regex;

use crate::builtins::{is_test_file, FRAMEWORK_DEAD_CODE_PATTERNS};
use crate::models::{EdgeType, EntityType, GraphEdge, GraphNode};

/// Direction for BFS traversal.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Direction {
    Outgoing,
    Incoming,
    Both,
}

/// In-memory graph with 6 indexes for fast lookups.
///
/// Indexes maintained on every add/remove:
/// - nodes: id -> GraphNode (primary store)
/// - nodes_by_file: file_path -> {node_ids}
/// - nodes_by_type: entity_type -> {node_ids}
/// - nodes_by_name: name -> {node_ids}
/// - outgoing_edges: source_id -> [edges]
/// - incoming_edges: target_id -> [edges]
#[derive(Debug, Clone)]
pub struct LiquidGraph {
    nodes: HashMap<String, GraphNode>,
    nodes_by_file: HashMap<String, HashSet<String>>,
    nodes_by_type: HashMap<EntityType, HashSet<String>>,
    nodes_by_name: HashMap<String, HashSet<String>>,
    outgoing_edges: HashMap<String, Vec<GraphEdge>>,
    incoming_edges: HashMap<String, Vec<GraphEdge>>,
}

impl Default for LiquidGraph {
    fn default() -> Self {
        Self::new()
    }
}

impl LiquidGraph {
    pub fn new() -> Self {
        Self {
            nodes: HashMap::new(),
            nodes_by_file: HashMap::new(),
            nodes_by_type: HashMap::new(),
            nodes_by_name: HashMap::new(),
            outgoing_edges: HashMap::new(),
            incoming_edges: HashMap::new(),
        }
    }

    /// Add a node to the graph, updating all indexes.
    ///
    /// If a node with the same ID already exists, its old entries are removed
    /// from secondary indexes before inserting the new ones. Edges are NOT
    /// cascade-deleted — only the index bookkeeping is cleaned up.
    pub fn add_node(&mut self, node: GraphNode) {
        // Clean up stale secondary index entries when overwriting an existing node ID
        if let Some(old_node) = self.nodes.get(&node.id) {
            if let Some(file_set) = self.nodes_by_file.get_mut(&old_node.file_path) {
                file_set.remove(&node.id);
                if file_set.is_empty() {
                    self.nodes_by_file.remove(&old_node.file_path);
                }
            }
            if let Some(type_set) = self.nodes_by_type.get_mut(&old_node.node_type) {
                type_set.remove(&node.id);
                if type_set.is_empty() {
                    self.nodes_by_type.remove(&old_node.node_type);
                }
            }
            if let Some(name_set) = self.nodes_by_name.get_mut(&old_node.name) {
                name_set.remove(&node.id);
                if name_set.is_empty() {
                    self.nodes_by_name.remove(&old_node.name);
                }
            }
        }

        self.nodes_by_file
            .entry(node.file_path.clone())
            .or_default()
            .insert(node.id.clone());
        self.nodes_by_type
            .entry(node.node_type)
            .or_default()
            .insert(node.id.clone());
        self.nodes_by_name
            .entry(node.name.clone())
            .or_default()
            .insert(node.id.clone());
        self.nodes.insert(node.id.clone(), node);
    }

    /// Remove a node and cascade-remove all its edges.
    pub fn remove_node(&mut self, node_id: &str) -> Option<GraphNode> {
        let node = self.nodes.remove(node_id)?;

        // Remove from secondary indexes
        if let Some(file_set) = self.nodes_by_file.get_mut(&node.file_path) {
            file_set.remove(node_id);
            if file_set.is_empty() {
                self.nodes_by_file.remove(&node.file_path);
            }
        }

        if let Some(type_set) = self.nodes_by_type.get_mut(&node.node_type) {
            type_set.remove(node_id);
            if type_set.is_empty() {
                self.nodes_by_type.remove(&node.node_type);
            }
        }

        if let Some(name_set) = self.nodes_by_name.get_mut(&node.name) {
            name_set.remove(node_id);
            if name_set.is_empty() {
                self.nodes_by_name.remove(&node.name);
            }
        }

        // Cascade-remove outgoing edges and their incoming references
        if let Some(outgoing) = self.outgoing_edges.remove(node_id) {
            for edge in &outgoing {
                if let Some(incoming) = self.incoming_edges.get_mut(&edge.target_id) {
                    incoming.retain(|e| e.source_id != node_id);
                    if incoming.is_empty() {
                        self.incoming_edges.remove(&edge.target_id);
                    }
                }
            }
        }

        // Cascade-remove incoming edges and their outgoing references
        if let Some(incoming) = self.incoming_edges.remove(node_id) {
            for edge in &incoming {
                if let Some(outgoing) = self.outgoing_edges.get_mut(&edge.source_id) {
                    outgoing.retain(|e| e.target_id != node_id);
                    if outgoing.is_empty() {
                        self.outgoing_edges.remove(&edge.source_id);
                    }
                }
            }
        }

        Some(node)
    }

    /// Add a directed edge to the graph.
    ///
    /// If an identical edge (same source, target, and edge_type) already exists,
    /// this is a no-op.
    pub fn add_edge(&mut self, edge: GraphEdge) {
        // Check for duplicate edge
        if let Some(existing) = self.outgoing_edges.get(&edge.source_id) {
            if existing.iter().any(|e| {
                e.target_id == edge.target_id && e.edge_type == edge.edge_type
            }) {
                return;
            }
        }

        self.outgoing_edges
            .entry(edge.source_id.clone())
            .or_default()
            .push(edge.clone());
        self.incoming_edges
            .entry(edge.target_id.clone())
            .or_default()
            .push(edge);
    }

    /// Remove a specific edge by source, target, and type.
    pub fn remove_edge(
        &mut self,
        source_id: &str,
        target_id: &str,
        edge_type: EdgeType,
    ) -> Option<GraphEdge> {
        let mut removed = None;

        if let Some(outgoing) = self.outgoing_edges.get_mut(source_id) {
            if let Some(idx) = outgoing
                .iter()
                .position(|e| e.target_id == target_id && e.edge_type == edge_type)
            {
                removed = Some(outgoing.remove(idx));
            }
            if outgoing.is_empty() {
                self.outgoing_edges.remove(source_id);
            }
        }

        if let Some(incoming) = self.incoming_edges.get_mut(target_id) {
            if let Some(idx) = incoming
                .iter()
                .position(|e| e.source_id == source_id && e.edge_type == edge_type)
            {
                incoming.remove(idx);
            }
            if incoming.is_empty() {
                self.incoming_edges.remove(target_id);
            }
        }

        removed
    }

    /// Get a node by ID.
    pub fn get_node(&self, node_id: &str) -> Option<&GraphNode> {
        self.nodes.get(node_id)
    }

    /// Get a mutable reference to a node by ID.
    pub fn get_node_mut(&mut self, node_id: &str) -> Option<&mut GraphNode> {
        self.nodes.get_mut(node_id)
    }

    /// Get the first node matching a name.
    /// Uses deterministic ordering (smallest ID) to ensure consistent results
    /// when multiple nodes share the same name.
    pub fn get_node_by_name(&self, name: &str) -> Option<&GraphNode> {
        let node_ids = self.nodes_by_name.get(name)?;
        let first_id = node_ids.iter().min()?;
        self.nodes.get(first_id)
    }

    /// Get all nodes in a file.
    pub fn get_nodes_by_file(&self, file_path: &str) -> Vec<&GraphNode> {
        match self.nodes_by_file.get(file_path) {
            Some(ids) => ids.iter().filter_map(|id| self.nodes.get(id)).collect(),
            None => Vec::new(),
        }
    }

    /// Get all node IDs in a file.
    pub fn get_node_ids_by_file(&self, file_path: &str) -> Option<&HashSet<String>> {
        self.nodes_by_file.get(file_path)
    }

    /// Get all node IDs matching a name.
    pub fn get_node_ids_by_name(&self, name: &str) -> Option<&HashSet<String>> {
        self.nodes_by_name.get(name)
    }

    /// Get all nodes in the graph.
    pub fn get_all_nodes(&self) -> Vec<&GraphNode> {
        self.nodes.values().collect()
    }

    /// Get all edges in the graph.
    pub fn get_all_edges(&self) -> Vec<&GraphEdge> {
        self.outgoing_edges
            .values()
            .flat_map(|edges| edges.iter())
            .collect()
    }

    /// Get all edges originating from a node.
    pub fn get_outgoing_edges(&self, node_id: &str) -> Vec<&GraphEdge> {
        match self.outgoing_edges.get(node_id) {
            Some(edges) => edges.iter().collect(),
            None => Vec::new(),
        }
    }

    /// Get all edges pointing to a node.
    pub fn get_incoming_edges(&self, node_id: &str) -> Vec<&GraphEdge> {
        match self.incoming_edges.get(node_id) {
            Some(edges) => edges.iter().collect(),
            None => Vec::new(),
        }
    }

    /// Check if a node has incoming edges.
    pub fn has_incoming_edges(&self, node_id: &str) -> bool {
        self.incoming_edges
            .get(node_id)
            .is_some_and(|e| !e.is_empty())
    }

    /// Query nodes by intersecting index sets with AND logic.
    /// No filters = return everything.
    pub fn query(
        &self,
        file_path: Option<&str>,
        entity_type: Option<EntityType>,
        name: Option<&str>,
    ) -> Vec<&GraphNode> {
        let mut result_ids: Option<HashSet<&String>> = None;

        if let Some(fp) = file_path {
            let ids: HashSet<&String> = self
                .nodes_by_file
                .get(fp)
                .map(|s| s.iter().collect())
                .unwrap_or_default();
            result_ids = Some(match result_ids {
                None => ids,
                Some(existing) => existing.intersection(&ids).copied().collect(),
            });
        }

        if let Some(et) = entity_type {
            let ids: HashSet<&String> = self
                .nodes_by_type
                .get(&et)
                .map(|s| s.iter().collect())
                .unwrap_or_default();
            result_ids = Some(match result_ids {
                None => ids,
                Some(existing) => existing.intersection(&ids).copied().collect(),
            });
        }

        if let Some(n) = name {
            let ids: HashSet<&String> = self
                .nodes_by_name
                .get(n)
                .map(|s| s.iter().collect())
                .unwrap_or_default();
            result_ids = Some(match result_ids {
                None => ids,
                Some(existing) => existing.intersection(&ids).copied().collect(),
            });
        }

        match result_ids {
            None => self.nodes.values().collect(),
            Some(ids) => ids.into_iter().filter_map(|id| self.nodes.get(id)).collect(),
        }
    }

    /// Query nodes where name matches a regex pattern.
    pub fn query_regex(
        &self,
        name_pattern: &str,
        file_path: Option<&str>,
        entity_type: Option<EntityType>,
    ) -> Result<Vec<&GraphNode>, regex::Error> {
        let re = Regex::new(name_pattern)?;
        let candidates = self.query(file_path, entity_type, None);
        Ok(candidates
            .into_iter()
            .filter(|n| re.is_match(&n.name))
            .collect())
    }

    /// BFS traversal from a starting node.
    /// Returns list of (node, depth) tuples, excluding the start node.
    pub fn traverse(
        &self,
        start_node_id: &str,
        edge_types: Option<&[EdgeType]>,
        direction: Direction,
        max_depth: u32,
    ) -> Vec<(&GraphNode, u32)> {
        let mut visited: HashSet<&str> = HashSet::new();
        visited.insert(start_node_id);
        let mut result: Vec<(&GraphNode, u32)> = Vec::new();
        let mut queue: VecDeque<(&str, u32)> = VecDeque::new();
        queue.push_back((start_node_id, 0));

        while let Some((current_id, depth)) = queue.pop_front() {
            if depth >= max_depth {
                continue;
            }

            let mut edges: Vec<&GraphEdge> = Vec::new();
            if direction == Direction::Outgoing || direction == Direction::Both {
                edges.extend(self.get_outgoing_edges(current_id));
            }
            if direction == Direction::Incoming || direction == Direction::Both {
                edges.extend(self.get_incoming_edges(current_id));
            }

            for edge in edges {
                if let Some(types) = edge_types {
                    if !types.contains(&edge.edge_type) {
                        continue;
                    }
                }
                let next_id = if edge.source_id == current_id {
                    &edge.target_id
                } else {
                    &edge.source_id
                };
                if !visited.contains(next_id.as_str()) {
                    visited.insert(next_id);
                    if let Some(node) = self.get_node(next_id) {
                        result.push((node, depth + 1));
                        queue.push_back((next_id, depth + 1));
                    }
                }
            }
        }

        result
    }

    /// Find potentially dead code: nodes with no incoming edges.
    pub fn find_dead_code(
        &self,
        entry_point_names: Option<&HashSet<String>>,
        entry_point_types: Option<&HashSet<EntityType>>,
        exclude_tests: bool,
        exclude_framework: bool,
    ) -> Vec<&GraphNode> {
        let default_names: HashSet<String> = ["main", "__main__", "__module__"]
            .iter()
            .map(|s| s.to_string())
            .collect();
        let default_types: HashSet<EntityType> = [
            EntityType::Import,
            EntityType::ModuleCode,
            EntityType::Variable,
        ]
        .into_iter()
        .collect();

        let entry_names = entry_point_names.unwrap_or(&default_names);
        let entry_types = entry_point_types.unwrap_or(&default_types);

        let mut dead: Vec<&GraphNode> = Vec::new();

        for node in self.nodes.values() {
            if entry_names.contains(&node.name) || entry_types.contains(&node.node_type) {
                continue;
            }

            // Exclude dunder methods — called implicitly
            let bare = if node.name.contains('.') {
                node.name.rsplit('.').next().unwrap_or(&node.name)
            } else {
                &node.name
            };
            if bare.starts_with("__") && bare.ends_with("__") {
                continue;
            }

            if exclude_tests && is_test_file(&node.file_path) {
                continue;
            }

            if exclude_framework
                && FRAMEWORK_DEAD_CODE_PATTERNS
                    .iter()
                    .any(|p| bare.starts_with(p))
            {
                continue;
            }

            // Skip @property methods
            if let Some(serde_json::Value::Array(decorators)) =
                node.properties.get("decorators")
            {
                if decorators
                    .iter()
                    .any(|d| d.as_str() == Some("property"))
                {
                    continue;
                }
            }

            if !self.has_incoming_edges(&node.id) {
                if node.name.contains('.') && self.is_polymorphic_override(node) {
                    continue;
                }
                if self.is_nested_in_override(node) {
                    continue;
                }
                dead.push(node);
            }
        }

        dead
    }

    /// Check if a method overrides a parent class method that is called polymorphically.
    fn is_polymorphic_override(&self, node: &GraphNode) -> bool {
        let parts: Vec<&str> = node.name.rsplitn(2, '.').collect();
        if parts.len() != 2 {
            return false;
        }
        let method_name = parts[0];
        let class_name = parts[1];

        // Find the class node (prefer same file)
        let class_node_ids = match self.nodes_by_name.get(class_name) {
            Some(ids) => ids,
            None => return false,
        };

        let mut class_node: Option<&GraphNode> = None;
        for nid in class_node_ids {
            if let Some(n) = self.nodes.get(nid) {
                if n.node_type == EntityType::Class {
                    if n.file_path == node.file_path {
                        class_node = Some(n);
                        break;
                    }
                    if class_node.is_none() {
                        class_node = Some(n);
                    }
                }
            }
        }

        let class_node = match class_node {
            Some(n) => n,
            None => return false,
        };

        // BFS up inheritance chain via "inherits" edges (max 5 levels)
        let mut visited: HashSet<&str> = HashSet::new();
        visited.insert(&class_node.id);
        let mut queue: VecDeque<(&str, u32)> = VecDeque::new();
        queue.push_back((&class_node.id, 0));

        while let Some((current_id, depth)) = queue.pop_front() {
            if depth >= 5 {
                continue;
            }
            for edge in self.get_outgoing_edges(current_id) {
                if edge.edge_type != EdgeType::Inherits {
                    continue;
                }
                let parent_id = &edge.target_id;
                if visited.contains(parent_id.as_str()) {
                    continue;
                }
                visited.insert(parent_id);

                let parent_node = match self.nodes.get(parent_id.as_str()) {
                    Some(n) => n,
                    None => continue,
                };

                let parent_method_name = format!("{}.{}", parent_node.name, method_name);
                if let Some(pm_ids) = self.nodes_by_name.get(&parent_method_name) {
                    for pm_id in pm_ids {
                        if let Some(pm) = self.nodes.get(pm_id) {
                            // Check if parent method is abstract
                            if let Some(serde_json::Value::Array(decorators)) =
                                pm.properties.get("decorators")
                            {
                                if decorators
                                    .iter()
                                    .any(|d| d.as_str() == Some("abstractmethod"))
                                {
                                    return true;
                                }
                            }
                            // Check if parent method has incoming edges
                            if self.has_incoming_edges(pm_id) {
                                return true;
                            }
                        }
                    }
                }

                queue.push_back((parent_id, depth + 1));
            }
        }

        false
    }

    /// Check if a node is a nested function inside a method that is not dead.
    /// Only considers parent nodes in the same file to avoid cross-file
    /// name collisions producing false negatives in dead code detection.
    fn is_nested_in_override(&self, node: &GraphNode) -> bool {
        let dot_count = node.name.matches('.').count();
        if dot_count < 2 {
            return false;
        }
        let parent_name = &node.name[..node.name.rfind('.').unwrap()];
        if let Some(parent_ids) = self.nodes_by_name.get(parent_name) {
            for pid in parent_ids {
                if let Some(parent) = self.nodes.get(pid) {
                    // Only consider parents in the same file
                    if parent.file_path != node.file_path {
                        continue;
                    }
                    if self.has_incoming_edges(pid) {
                        return true;
                    }
                    if parent.name.contains('.') && self.is_polymorphic_override(parent) {
                        return true;
                    }
                }
            }
        }
        false
    }

    /// Check if target is reachable from source via directed edges.
    pub fn is_reachable(
        &self,
        source_id: &str,
        target_id: &str,
        edge_types: Option<&[EdgeType]>,
        max_depth: u32,
    ) -> bool {
        if source_id == target_id {
            return true;
        }

        let mut visited: HashSet<&str> = HashSet::new();
        visited.insert(source_id);
        let mut queue: VecDeque<(&str, u32)> = VecDeque::new();
        queue.push_back((source_id, 0));

        while let Some((current_id, depth)) = queue.pop_front() {
            if depth >= max_depth {
                continue;
            }
            for edge in self.get_outgoing_edges(current_id) {
                if let Some(types) = edge_types {
                    if !types.contains(&edge.edge_type) {
                        continue;
                    }
                }
                if edge.target_id == target_id {
                    return true;
                }
                if !visited.contains(edge.target_id.as_str()) {
                    visited.insert(&edge.target_id);
                    queue.push_back((&edge.target_id, depth + 1));
                }
            }
        }

        false
    }

    /// Find shortest path from source to target. Returns list of node IDs, or None.
    pub fn find_path(
        &self,
        source_id: &str,
        target_id: &str,
        edge_types: Option<&[EdgeType]>,
        max_depth: u32,
    ) -> Option<Vec<String>> {
        if source_id == target_id {
            return Some(vec![source_id.to_string()]);
        }

        let mut visited: HashSet<String> = HashSet::new();
        visited.insert(source_id.to_string());
        let mut parent: HashMap<String, String> = HashMap::new();
        let mut queue: VecDeque<(String, u32)> = VecDeque::new();
        queue.push_back((source_id.to_string(), 0));

        while let Some((current_id, depth)) = queue.pop_front() {
            if depth >= max_depth {
                continue;
            }
            for edge in self.get_outgoing_edges(&current_id) {
                if let Some(types) = edge_types {
                    if !types.contains(&edge.edge_type) {
                        continue;
                    }
                }
                if !visited.contains(&edge.target_id) {
                    visited.insert(edge.target_id.clone());
                    parent.insert(edge.target_id.clone(), current_id.clone());
                    if edge.target_id == target_id {
                        let mut path = vec![target_id.to_string()];
                        let mut cur = target_id.to_string();
                        while let Some(p) = parent.get(&cur) {
                            path.push(p.clone());
                            cur = p.clone();
                        }
                        path.reverse();
                        return Some(path);
                    }
                    queue.push_back((edge.target_id.clone(), depth + 1));
                }
            }
        }

        None
    }

    /// Find circular file-level dependencies using iterative DFS.
    pub fn find_cycles(&self, exclude_tests: bool) -> Vec<Vec<String>> {
        // Build file-level adjacency
        let mut file_adj: HashMap<&str, HashSet<&str>> = HashMap::new();
        for edge_list in self.outgoing_edges.values() {
            for edge in edge_list {
                let src = match self.nodes.get(&edge.source_id) {
                    Some(n) => n,
                    None => continue,
                };
                let tgt = match self.nodes.get(&edge.target_id) {
                    Some(n) => n,
                    None => continue,
                };
                if src.file_path == tgt.file_path {
                    continue;
                }
                if exclude_tests
                    && (is_test_file(&src.file_path) || is_test_file(&tgt.file_path))
                {
                    continue;
                }
                file_adj
                    .entry(&src.file_path)
                    .or_default()
                    .insert(&tgt.file_path);
            }
        }

        // Iterative DFS-based cycle detection
        const WHITE: u8 = 0;
        const GRAY: u8 = 1;
        const BLACK: u8 = 2;

        let mut color: HashMap<&str, u8> = HashMap::new();
        let mut path: Vec<&str> = Vec::new();
        let mut cycles: Vec<Vec<String>> = Vec::new();

        let mut all_files: HashSet<&str> = HashSet::new();
        for node in self.nodes.values() {
            if exclude_tests && is_test_file(&node.file_path) {
                continue;
            }
            all_files.insert(&node.file_path);
        }

        let mut sorted_files: Vec<&str> = all_files.into_iter().collect();
        sorted_files.sort();

        for start in &sorted_files {
            if *color.get(start).unwrap_or(&WHITE) != WHITE {
                continue;
            }

            // Stack holds (node, index_into_sorted_neighbors)
            let neighbors: Vec<&str> = {
                let mut n: Vec<&str> = file_adj
                    .get(start)
                    .map(|s| s.iter().copied().collect())
                    .unwrap_or_default();
                n.sort();
                n
            };
            let mut stack: Vec<(&str, Vec<&str>, usize)> = vec![(start, neighbors, 0)];
            color.insert(start, GRAY);
            path.push(start);

            while let Some((current, neighbors, idx)) = stack.last_mut() {
                if *idx < neighbors.len() {
                    let neighbor = neighbors[*idx];
                    *idx += 1;

                    let neighbor_color = *color.get(neighbor).unwrap_or(&WHITE);
                    if neighbor_color == GRAY {
                        // Found a cycle
                        if let Some(cycle_start) = path.iter().position(|&p| p == neighbor) {
                            let mut cycle: Vec<String> =
                                path[cycle_start..].iter().map(|s| s.to_string()).collect();
                            cycle.push(neighbor.to_string());
                            cycles.push(cycle);
                        }
                    } else if neighbor_color == WHITE {
                        color.insert(neighbor, GRAY);
                        path.push(neighbor);
                        let next_neighbors: Vec<&str> = {
                            let mut n: Vec<&str> = file_adj
                                .get(neighbor)
                                .map(|s| s.iter().copied().collect())
                                .unwrap_or_default();
                            n.sort();
                            n
                        };
                        stack.push((neighbor, next_neighbors, 0));
                    }
                } else {
                    let current = *current;
                    path.pop();
                    color.insert(current, BLACK);
                    stack.pop();
                }
            }
        }

        // Normalize, deduplicate, and filter superset cycles
        let mut seen: HashSet<Vec<String>> = HashSet::new();
        let mut unique: Vec<Vec<String>> = Vec::new();

        for cycle in &cycles {
            // Remove trailing duplicate (A->B->A => [A, B])
            let core: Vec<String> = if cycle.len() > 1 {
                cycle[..cycle.len() - 1].to_vec()
            } else {
                cycle.clone()
            };

            // Rotate to start with lexicographically smallest file
            if !core.is_empty() {
                let min_idx = core
                    .iter()
                    .enumerate()
                    .min_by(|(_, a), (_, b)| a.cmp(b))
                    .map(|(i, _)| i)
                    .unwrap_or(0);
                let mut rotated = core[min_idx..].to_vec();
                rotated.extend_from_slice(&core[..min_idx]);

                if !seen.contains(&rotated) {
                    seen.insert(rotated.clone());
                    unique.push(rotated);
                }
            }
        }

        // All unique cycles are valid distinct cycles; no superset filtering
        // is applied because A->B->C->D->A is genuinely distinct from A->B->A.
        let mut result: Vec<Vec<String>> = Vec::new();
        for cycle in unique {
            // Re-add trailing node to match output format
            let mut c = cycle;
            if let Some(first) = c.first().cloned() {
                c.push(first);
            }
            result.push(c);
        }

        result
    }

    /// Compute a deterministic hash of the entire graph.
    pub fn compute_hash(&self) -> String {
        use sha2::{Digest, Sha256};

        let mut node_strs: Vec<String> = self
            .nodes
            .values()
            .map(|n| format!("{}:{}:{}", n.id, n.node_type.as_str(), n.name))
            .collect();
        node_strs.sort();

        let mut edge_strs: Vec<String> = Vec::new();
        for edges in self.outgoing_edges.values() {
            for e in edges {
                edge_strs.push(format!(
                    "{}->{}:{}",
                    e.source_id,
                    e.target_id,
                    e.edge_type.as_str()
                ));
            }
        }
        edge_strs.sort();

        let mut combined = node_strs;
        combined.extend(edge_strs);
        let joined = combined.join("|");

        let hash = Sha256::digest(joined.as_bytes());
        hex::encode(&hash[..8])
    }

    /// Deep copy the entire graph.
    pub fn snapshot(&self) -> LiquidGraph {
        self.clone()
    }

    /// Number of nodes in the graph.
    pub fn node_count(&self) -> usize {
        self.nodes.len()
    }

    /// Number of edges in the graph.
    pub fn edge_count(&self) -> usize {
        self.outgoing_edges.values().map(|e| e.len()).sum()
    }
}

impl std::fmt::Display for LiquidGraph {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(
            f,
            "LiquidGraph(nodes={}, edges={})",
            self.node_count(),
            self.edge_count()
        )
    }
}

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

    #[test]
    fn test_add_and_get_node() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "src/lib.rs", EntityType::Function));

        assert!(g.get_node("a").is_some());
        assert_eq!(g.get_node("a").unwrap().name, "foo");
        assert!(g.get_node("b").is_none());
    }

    #[test]
    fn test_add_and_get_edge() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "src/lib.rs", EntityType::Function));
        g.add_node(make_node("b", "bar", "src/lib.rs", EntityType::Function));
        g.add_edge(make_edge("a", "b", EdgeType::Calls));

        assert_eq!(g.get_outgoing_edges("a").len(), 1);
        assert_eq!(g.get_incoming_edges("b").len(), 1);
        assert_eq!(g.edge_count(), 1);
    }

    #[test]
    fn test_remove_node_cascades_edges() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "src/lib.rs", EntityType::Function));
        g.add_node(make_node("b", "bar", "src/lib.rs", EntityType::Function));
        g.add_node(make_node("c", "baz", "src/lib.rs", EntityType::Function));
        g.add_edge(make_edge("a", "b", EdgeType::Calls));
        g.add_edge(make_edge("c", "b", EdgeType::Calls));

        let removed = g.remove_node("b");
        assert!(removed.is_some());
        assert_eq!(g.node_count(), 2);
        assert_eq!(g.edge_count(), 0);
        assert!(g.get_outgoing_edges("a").is_empty());
        assert!(g.get_outgoing_edges("c").is_empty());
    }

    #[test]
    fn test_remove_edge() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "src/lib.rs", EntityType::Function));
        g.add_node(make_node("b", "bar", "src/lib.rs", EntityType::Function));
        g.add_edge(make_edge("a", "b", EdgeType::Calls));

        let removed = g.remove_edge("a", "b", EdgeType::Calls);
        assert!(removed.is_some());
        assert_eq!(g.edge_count(), 0);
    }

    #[test]
    fn test_get_node_by_name() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "src/lib.rs", EntityType::Function));
        assert!(g.get_node_by_name("foo").is_some());
        assert!(g.get_node_by_name("bar").is_none());
    }

    #[test]
    fn test_get_nodes_by_file() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "src/lib.rs", EntityType::Function));
        g.add_node(make_node("b", "bar", "src/lib.rs", EntityType::Function));
        g.add_node(make_node("c", "baz", "src/main.rs", EntityType::Function));

        assert_eq!(g.get_nodes_by_file("src/lib.rs").len(), 2);
        assert_eq!(g.get_nodes_by_file("src/main.rs").len(), 1);
        assert_eq!(g.get_nodes_by_file("nonexistent.rs").len(), 0);
    }

    #[test]
    fn test_query_with_filters() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "src/lib.rs", EntityType::Function));
        g.add_node(make_node("b", "bar", "src/lib.rs", EntityType::Class));
        g.add_node(make_node("c", "foo", "src/main.rs", EntityType::Function));

        // Query by name
        let results = g.query(None, None, Some("foo"));
        assert_eq!(results.len(), 2);

        // Query by file + type
        let results = g.query(
            Some("src/lib.rs"),
            Some(EntityType::Function),
            None,
        );
        assert_eq!(results.len(), 1);
        assert_eq!(results[0].name, "foo");

        // No filters = all
        let results = g.query(None, None, None);
        assert_eq!(results.len(), 3);
    }

    #[test]
    fn test_query_regex() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "test_foo", "src/lib.rs", EntityType::Function));
        g.add_node(make_node("b", "test_bar", "src/lib.rs", EntityType::Function));
        g.add_node(make_node("c", "main", "src/lib.rs", EntityType::Function));

        let results = g.query_regex("test_.*", None, None).unwrap();
        assert_eq!(results.len(), 2);
    }

    #[test]
    fn test_traverse_bfs() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "a", "f.rs", EntityType::Function));
        g.add_node(make_node("b", "b", "f.rs", EntityType::Function));
        g.add_node(make_node("c", "c", "f.rs", EntityType::Function));
        g.add_edge(make_edge("a", "b", EdgeType::Calls));
        g.add_edge(make_edge("b", "c", EdgeType::Calls));

        let results = g.traverse("a", None, Direction::Outgoing, 3);
        assert_eq!(results.len(), 2);
        assert_eq!(results[0].0.name, "b");
        assert_eq!(results[0].1, 1);
        assert_eq!(results[1].0.name, "c");
        assert_eq!(results[1].1, 2);
    }

    #[test]
    fn test_traverse_max_depth() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "a", "f.rs", EntityType::Function));
        g.add_node(make_node("b", "b", "f.rs", EntityType::Function));
        g.add_node(make_node("c", "c", "f.rs", EntityType::Function));
        g.add_edge(make_edge("a", "b", EdgeType::Calls));
        g.add_edge(make_edge("b", "c", EdgeType::Calls));

        let results = g.traverse("a", None, Direction::Outgoing, 1);
        assert_eq!(results.len(), 1);
        assert_eq!(results[0].0.name, "b");
    }

    #[test]
    fn test_find_dead_code() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "main", "src/lib.rs", EntityType::Function));
        g.add_node(make_node("b", "used_fn", "src/lib.rs", EntityType::Function));
        g.add_node(make_node("c", "dead_fn", "src/lib.rs", EntityType::Function));
        g.add_edge(make_edge("a", "b", EdgeType::Calls));

        let dead = g.find_dead_code(None, None, true, true);
        assert_eq!(dead.len(), 1);
        assert_eq!(dead[0].name, "dead_fn");
    }

    #[test]
    fn test_is_reachable() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "a", "f.rs", EntityType::Function));
        g.add_node(make_node("b", "b", "f.rs", EntityType::Function));
        g.add_node(make_node("c", "c", "f.rs", EntityType::Function));
        g.add_edge(make_edge("a", "b", EdgeType::Calls));
        g.add_edge(make_edge("b", "c", EdgeType::Calls));

        assert!(g.is_reachable("a", "c", None, 10));
        assert!(!g.is_reachable("c", "a", None, 10));
        assert!(g.is_reachable("a", "a", None, 10));
    }

    #[test]
    fn test_find_path() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "a", "f.rs", EntityType::Function));
        g.add_node(make_node("b", "b", "f.rs", EntityType::Function));
        g.add_node(make_node("c", "c", "f.rs", EntityType::Function));
        g.add_edge(make_edge("a", "b", EdgeType::Calls));
        g.add_edge(make_edge("b", "c", EdgeType::Calls));

        let path = g.find_path("a", "c", None, 10);
        assert_eq!(path, Some(vec!["a".to_string(), "b".to_string(), "c".to_string()]));

        let path = g.find_path("c", "a", None, 10);
        assert!(path.is_none());
    }

    #[test]
    fn test_find_cycles() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "a", "a.py", EntityType::Function));
        g.add_node(make_node("b", "b", "b.py", EntityType::Function));
        g.add_node(make_node("c", "c", "c.py", EntityType::Function));
        g.add_edge(make_edge("a", "b", EdgeType::Imports));
        g.add_edge(make_edge("b", "c", EdgeType::Imports));
        g.add_edge(make_edge("c", "a", EdgeType::Imports));

        let cycles = g.find_cycles(false);
        assert_eq!(cycles.len(), 1);
        // Cycle should start with lexicographically smallest and end with the same
        assert_eq!(cycles[0].first(), Some(&"a.py".to_string()));
        assert_eq!(cycles[0].last(), Some(&"a.py".to_string()));
        assert_eq!(cycles[0].len(), 4); // [a.py, b.py, c.py, a.py]
    }

    #[test]
    fn test_compute_hash_deterministic() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "f.rs", EntityType::Function));
        g.add_node(make_node("b", "bar", "f.rs", EntityType::Function));
        g.add_edge(make_edge("a", "b", EdgeType::Calls));

        let h1 = g.compute_hash();
        let h2 = g.compute_hash();
        assert_eq!(h1, h2);
        assert_eq!(h1.len(), 16);
    }

    #[test]
    fn test_snapshot_independence() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "f.rs", EntityType::Function));

        let snap = g.snapshot();
        g.add_node(make_node("b", "bar", "f.rs", EntityType::Function));

        assert_eq!(snap.node_count(), 1);
        assert_eq!(g.node_count(), 2);
    }

    #[test]
    fn test_node_count_and_edge_count() {
        let mut g = LiquidGraph::new();
        assert_eq!(g.node_count(), 0);
        assert_eq!(g.edge_count(), 0);

        g.add_node(make_node("a", "a", "f.rs", EntityType::Function));
        g.add_node(make_node("b", "b", "f.rs", EntityType::Function));
        g.add_edge(make_edge("a", "b", EdgeType::Calls));

        assert_eq!(g.node_count(), 2);
        assert_eq!(g.edge_count(), 1);
    }

    #[test]
    fn test_display() {
        let g = LiquidGraph::new();
        assert_eq!(format!("{}", g), "LiquidGraph(nodes=0, edges=0)");
    }
}
