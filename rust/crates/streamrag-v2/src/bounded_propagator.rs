//! Bounded propagator: priority-based ripple with sync/async phases.
//!
//! Propagation phases:
//! 1. Find affected files via BFS on cross-file edges (depth-limited)
//! 2. Prioritize all affected files
//! 3. Phase 1 SYNC: process top files up to `max_sync_updates` or `sync_timeout_ms`
//! 4. Phase 2 ASYNC: queue next batch up to `max_async_updates` (min-heap)
//! 5. Everything else: DEFERRED
//!
//! Priority formula (lower = higher priority):
//!     priority = depth * depth_penalty
//!              - open_file_boost (if open)
//!              - recent_edit_boost (if edited in last 5 min)
//!              + test_file_penalty (if 'test' in path)
//!              + 50 (if 'generated' or 'build' in path)

use std::cmp::Reverse;
use std::collections::{BinaryHeap, HashMap, HashSet, VecDeque};
use std::time::{Instant, SystemTime, UNIX_EPOCH};

use streamrag_core::graph::LiquidGraph;

/// Configuration for the bounded propagator.
#[derive(Debug, Clone)]
pub struct PropagatorConfig {
    pub max_sync_updates: usize,
    pub max_async_updates: usize,
    pub max_depth: u32,
    pub sync_timeout_ms: f64,
    pub open_file_boost: f64,
    pub recent_edit_boost: f64,
    pub test_file_penalty: f64,
    pub depth_penalty: f64,
}

impl Default for PropagatorConfig {
    fn default() -> Self {
        Self {
            max_sync_updates: 5,
            max_async_updates: 50,
            max_depth: 3,
            sync_timeout_ms: 50.0,
            open_file_boost: 100.0,
            recent_edit_boost: 50.0,
            test_file_penalty: 30.0,
            depth_penalty: 20.0,
        }
    }
}

/// A pending propagation item in the priority queue.
///
/// Uses a wrapper with `Ord` so it can be placed in a `BinaryHeap<Reverse<_>>`.
/// Lower priority values are processed first (min-heap via `Reverse`).
#[derive(Debug, Clone)]
pub struct PendingPropagation {
    pub priority: f64,
    pub file_path: String,
    pub depth: u32,
    pub source_file: String,
}

impl PartialEq for PendingPropagation {
    fn eq(&self, other: &Self) -> bool {
        self.priority == other.priority && self.file_path == other.file_path
    }
}

impl Eq for PendingPropagation {}

impl PartialOrd for PendingPropagation {
    fn partial_cmp(&self, other: &Self) -> Option<std::cmp::Ordering> {
        Some(self.cmp(other))
    }
}

impl Ord for PendingPropagation {
    fn cmp(&self, other: &Self) -> std::cmp::Ordering {
        self.priority.total_cmp(&other.priority)
    }
}

/// Result of a propagation pass.
#[derive(Debug, Clone)]
pub struct PropagationResult {
    pub sync_processed: Vec<String>,
    pub async_queued: Vec<String>,
    pub deferred: Vec<String>,
    pub total_affected: usize,
    pub sync_time_ms: f64,
}

impl PropagationResult {
    fn new() -> Self {
        Self {
            sync_processed: Vec::new(),
            async_queued: Vec::new(),
            deferred: Vec::new(),
            total_affected: 0,
            sync_time_ms: 0.0,
        }
    }
}

/// Application start time used as the reference point for monotonic time.
static MONO_EPOCH: std::sync::OnceLock<(Instant, f64)> = std::sync::OnceLock::new();

/// Returns a monotonically increasing time value in seconds.
///
/// Uses `std::time::Instant` (truly monotonic, immune to NTP adjustments)
/// anchored to the wall-clock time at first call so that values remain
/// comparable with timestamps stored as seconds-since-UNIX-epoch.
fn monotonic_secs() -> f64 {
    let &(ref base_instant, base_epoch) = MONO_EPOCH.get_or_init(|| {
        let epoch = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_secs_f64();
        (Instant::now(), epoch)
    });
    base_epoch + base_instant.elapsed().as_secs_f64()
}

/// Priority-based change propagation with bounded processing.
pub struct BoundedPropagator {
    pub graph: LiquidGraph,
    pub config: PropagatorConfig,
    async_queue: BinaryHeap<Reverse<PendingPropagation>>,
    open_files: HashSet<String>,
    recent_edits: HashMap<String, f64>,
}

impl BoundedPropagator {
    pub fn new(graph: Option<LiquidGraph>, config: Option<PropagatorConfig>) -> Self {
        Self {
            graph: graph.unwrap_or_default(),
            config: config.unwrap_or_default(),
            async_queue: BinaryHeap::new(),
            open_files: HashSet::new(),
            recent_edits: HashMap::new(),
        }
    }

    /// Update the set of currently open files.
    pub fn set_open_files(&mut self, files: HashSet<String>) {
        self.open_files = files;
    }

    /// Record that a file was recently edited.
    pub fn record_edit(&mut self, file_path: &str) {
        self.recent_edits
            .insert(file_path.to_string(), monotonic_secs());
    }

    /// Record an edit with a specific timestamp (useful for testing).
    pub fn record_edit_at(&mut self, file_path: &str, timestamp: f64) {
        self.recent_edits
            .insert(file_path.to_string(), timestamp);
    }

    /// Compute update priority for a file (lower = higher priority).
    ///
    /// Formula:
    ///   priority = depth * depth_penalty
    ///            - open_file_boost (if open)
    ///            - recent_edit_boost (if edited in last 5 min)
    ///            + test_file_penalty (if 'test' in path)
    ///            + 50 (if 'generated' or 'build' in path)
    pub fn compute_priority(&self, file_path: &str, depth: u32) -> f64 {
        let mut priority = (depth as f64) * self.config.depth_penalty;

        if self.open_files.contains(file_path) {
            priority -= self.config.open_file_boost;
        }

        // Check if edited in last 5 minutes (300 seconds)
        if let Some(&edit_time) = self.recent_edits.get(file_path) {
            if (monotonic_secs() - edit_time) < 300.0 {
                priority -= self.config.recent_edit_boost;
            }
        }

        let path_lower = file_path.to_lowercase();
        if path_lower.contains("test") {
            priority += self.config.test_file_penalty;
        }

        if path_lower.contains("generated") || path_lower.contains("build") {
            priority += 50.0;
        }

        priority
    }

    /// Compute priority using an explicit "now" timestamp (useful for testing).
    pub fn compute_priority_at(&self, file_path: &str, depth: u32, now: f64) -> f64 {
        let mut priority = (depth as f64) * self.config.depth_penalty;

        if self.open_files.contains(file_path) {
            priority -= self.config.open_file_boost;
        }

        if let Some(&edit_time) = self.recent_edits.get(file_path) {
            if (now - edit_time) < 300.0 {
                priority -= self.config.recent_edit_boost;
            }
        }

        let path_lower = file_path.to_lowercase();
        if path_lower.contains("test") {
            priority += self.config.test_file_penalty;
        }

        if path_lower.contains("generated") || path_lower.contains("build") {
            priority += 50.0;
        }

        priority
    }

    /// Find affected files via BFS on cross-file *incoming* edges (depth-limited).
    ///
    /// Returns a list of (file_path, depth) tuples. The changed file itself is not
    /// included in the result.
    pub fn find_affected_files(
        &self,
        changed_file: &str,
        graph: Option<&LiquidGraph>,
    ) -> Vec<(String, u32)> {
        let g = graph.unwrap_or(&self.graph);
        let mut affected: Vec<(String, u32)> = Vec::new();
        let mut visited: HashSet<String> = HashSet::new();
        visited.insert(changed_file.to_string());
        let mut queue: VecDeque<(String, u32)> = VecDeque::new();
        queue.push_back((changed_file.to_string(), 0));

        while let Some((current_file, depth)) = queue.pop_front() {
            if depth >= self.config.max_depth {
                continue;
            }

            let nodes = g.get_nodes_by_file(&current_file);
            for node in nodes {
                let edges = g.get_incoming_edges(&node.id);
                for edge in edges {
                    if let Some(source) = g.get_node(&edge.source_id) {
                        if !visited.contains(&source.file_path) {
                            visited.insert(source.file_path.clone());
                            affected.push((source.file_path.clone(), depth + 1));
                            queue.push_back((source.file_path.clone(), depth + 1));
                        }
                    }
                }
            }
        }

        affected
    }

    /// Execute bounded propagation.
    ///
    /// 1. Find affected files via BFS
    /// 2. Prioritize all affected files
    /// 3. Phase 1 SYNC: process top files up to max_sync_updates or sync_timeout_ms
    /// 4. Phase 2 ASYNC: queue next batch up to max_async_updates
    /// 5. Everything else: DEFERRED
    pub fn propagate<F>(
        &mut self,
        changed_file: &str,
        mut update_fn: Option<&mut F>,
        graph: Option<&LiquidGraph>,
    ) -> PropagationResult
    where
        F: FnMut(&str),
    {
        let mut result = PropagationResult::new();

        // 1. Find affected files
        let affected = self.find_affected_files(changed_file, graph);
        result.total_affected = affected.len();

        if affected.is_empty() {
            return result;
        }

        // 2. Prioritize -- capture `now` once to avoid wall-clock skew across
        //    priority computations within the same propagation pass.
        let now = monotonic_secs();
        let mut prioritized: Vec<PendingPropagation> = affected
            .iter()
            .map(|(fp, depth)| PendingPropagation {
                priority: self.compute_priority_at(fp, *depth, now),
                file_path: fp.clone(),
                depth: *depth,
                source_file: changed_file.to_string(),
            })
            .collect();
        prioritized.sort_by(|a, b| {
            a.priority
                .partial_cmp(&b.priority)
                .unwrap_or(std::cmp::Ordering::Equal)
        });

        // 3. Phase 1: SYNC
        let sync_start = Instant::now();
        let mut sync_count = 0;

        for item in &prioritized {
            if sync_count >= self.config.max_sync_updates {
                break;
            }
            let elapsed_ms = sync_start.elapsed().as_secs_f64() * 1000.0;
            if elapsed_ms >= self.config.sync_timeout_ms {
                break;
            }

            if let Some(ref mut f) = update_fn {
                f(&item.file_path);
            }
            result.sync_processed.push(item.file_path.clone());
            sync_count += 1;
        }

        result.sync_time_ms = sync_start.elapsed().as_secs_f64() * 1000.0;
        let remaining = &prioritized[sync_count..];

        // 4. Phase 2: ASYNC
        let async_end = remaining.len().min(self.config.max_async_updates);
        let async_items = &remaining[..async_end];
        for item in async_items {
            self.async_queue.push(Reverse(item.clone()));
            result.async_queued.push(item.file_path.clone());
        }

        // 5. Phase 3: DEFERRED
        let deferred_items = &remaining[async_end..];
        for item in deferred_items {
            result.deferred.push(item.file_path.clone());
        }

        result
    }

    /// Process items from the async queue.
    ///
    /// Returns a list of file paths that were processed.
    pub fn process_async_queue<F>(
        &mut self,
        max_items: usize,
        mut update_fn: Option<&mut F>,
    ) -> Vec<String>
    where
        F: FnMut(&str),
    {
        let mut processed: Vec<String> = Vec::new();
        let count = max_items.min(self.async_queue.len());

        for _ in 0..count {
            if let Some(Reverse(item)) = self.async_queue.pop() {
                if let Some(ref mut f) = update_fn {
                    f(&item.file_path);
                }
                processed.push(item.file_path);
            }
        }

        processed
    }

    /// The number of items in the async queue.
    pub fn async_queue_size(&self) -> usize {
        self.async_queue.len()
    }

    /// Clear the entire async queue.
    pub fn clear_async_queue(&mut self) {
        self.async_queue.clear();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;
    use streamrag_core::models::{EdgeType, EntityType, GraphEdge, GraphNode};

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

    fn make_graph_with_deps() -> LiquidGraph {
        // File dependency chain: a.rs -> b.rs -> c.rs -> d.rs
        // Where a.rs imports b.rs, b.rs imports c.rs, c.rs imports d.rs
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a1", "func_a", "a.rs", EntityType::Function));
        g.add_node(make_node("b1", "func_b", "b.rs", EntityType::Function));
        g.add_node(make_node("c1", "func_c", "c.rs", EntityType::Function));
        g.add_node(make_node("d1", "func_d", "d.rs", EntityType::Function));

        // a -> b (a calls b)
        g.add_edge(make_edge("a1", "b1", EdgeType::Calls));
        // b -> c
        g.add_edge(make_edge("b1", "c1", EdgeType::Calls));
        // c -> d
        g.add_edge(make_edge("c1", "d1", EdgeType::Calls));

        g
    }

    #[test]
    fn test_default_config() {
        let config = PropagatorConfig::default();
        assert_eq!(config.max_sync_updates, 5);
        assert_eq!(config.max_async_updates, 50);
        assert_eq!(config.max_depth, 3);
        assert!((config.sync_timeout_ms - 50.0).abs() < f64::EPSILON);
        assert!((config.open_file_boost - 100.0).abs() < f64::EPSILON);
        assert!((config.recent_edit_boost - 50.0).abs() < f64::EPSILON);
        assert!((config.test_file_penalty - 30.0).abs() < f64::EPSILON);
        assert!((config.depth_penalty - 20.0).abs() < f64::EPSILON);
    }

    #[test]
    fn test_set_open_files() {
        let mut bp = BoundedPropagator::new(None, None);
        let files: HashSet<String> = ["a.rs", "b.rs"].iter().map(|s| s.to_string()).collect();
        bp.set_open_files(files.clone());
        assert_eq!(bp.open_files, files);
    }

    #[test]
    fn test_record_edit() {
        let mut bp = BoundedPropagator::new(None, None);
        bp.record_edit("a.rs");
        assert!(bp.recent_edits.contains_key("a.rs"));
    }

    #[test]
    fn test_compute_priority_base() {
        let bp = BoundedPropagator::new(None, None);
        // depth=0, no open files, no edits, no test/generated path
        let priority = bp.compute_priority("src/lib.rs", 0);
        assert!((priority - 0.0).abs() < 0.01);
    }

    #[test]
    fn test_compute_priority_with_depth() {
        let bp = BoundedPropagator::new(None, None);
        // depth=2, depth_penalty=20 => 40
        let priority = bp.compute_priority("src/lib.rs", 2);
        assert!((priority - 40.0).abs() < 0.01);
    }

    #[test]
    fn test_compute_priority_open_file_boost() {
        let mut bp = BoundedPropagator::new(None, None);
        bp.set_open_files(["src/lib.rs"].iter().map(|s| s.to_string()).collect());

        // depth=1 => 20 - 100 = -80
        let priority = bp.compute_priority("src/lib.rs", 1);
        assert!((priority - (-80.0)).abs() < 0.01);
    }

    #[test]
    fn test_compute_priority_recent_edit_boost() {
        let mut bp = BoundedPropagator::new(None, None);
        let now = monotonic_secs();
        bp.record_edit_at("src/lib.rs", now - 10.0); // edited 10s ago

        // depth=1 => 20, recent edit => -50, total = -30
        let priority = bp.compute_priority_at("src/lib.rs", 1, now);
        assert!((priority - (-30.0)).abs() < 0.01);
    }

    #[test]
    fn test_compute_priority_stale_edit_no_boost() {
        let mut bp = BoundedPropagator::new(None, None);
        let now = monotonic_secs();
        bp.record_edit_at("src/lib.rs", now - 400.0); // edited 400s ago (>300)

        // depth=1 => 20, stale edit => no boost
        let priority = bp.compute_priority_at("src/lib.rs", 1, now);
        assert!((priority - 20.0).abs() < 0.01);
    }

    #[test]
    fn test_compute_priority_test_file_penalty() {
        let bp = BoundedPropagator::new(None, None);
        // depth=0, test in path => +30
        let priority = bp.compute_priority("tests/test_main.rs", 0);
        assert!((priority - 30.0).abs() < 0.01);
    }

    #[test]
    fn test_compute_priority_generated_file_penalty() {
        let bp = BoundedPropagator::new(None, None);
        // depth=0, generated in path => +50
        let priority = bp.compute_priority("src/generated/types.rs", 0);
        assert!((priority - 50.0).abs() < 0.01);
    }

    #[test]
    fn test_compute_priority_build_file_penalty() {
        let bp = BoundedPropagator::new(None, None);
        // depth=0, build in path => +50
        let priority = bp.compute_priority("build/output.rs", 0);
        assert!((priority - 50.0).abs() < 0.01);
    }

    #[test]
    fn test_find_affected_files_empty_graph() {
        let bp = BoundedPropagator::new(None, None);
        let affected = bp.find_affected_files("a.rs", None);
        assert!(affected.is_empty());
    }

    #[test]
    fn test_find_affected_files_incoming_edges() {
        let graph = make_graph_with_deps();
        // d.rs changed. Who depends on d.rs?
        // c1 -> d1 (c calls d), so c.rs depends on d.rs
        // b1 -> c1 (b calls c), so b.rs depends on c.rs (depth 2)
        // a1 -> b1 (a calls b), so a.rs depends on b.rs (depth 3, limited by max_depth=3)
        let bp = BoundedPropagator::new(Some(graph), None);
        let affected = bp.find_affected_files("d.rs", None);

        let affected_files: HashSet<String> =
            affected.iter().map(|(f, _)| f.clone()).collect();
        assert!(affected_files.contains("c.rs"));
        assert!(affected_files.contains("b.rs"));
        assert!(affected_files.contains("a.rs"));
    }

    #[test]
    fn test_find_affected_files_depth_limited() {
        let graph = make_graph_with_deps();
        let config = PropagatorConfig {
            max_depth: 1,
            ..Default::default()
        };
        let bp = BoundedPropagator::new(Some(graph), Some(config));
        let affected = bp.find_affected_files("d.rs", None);

        // Only depth 1: c.rs
        assert_eq!(affected.len(), 1);
        assert_eq!(affected[0].0, "c.rs");
        assert_eq!(affected[0].1, 1);
    }

    #[test]
    fn test_find_affected_files_excludes_changed_file() {
        let graph = make_graph_with_deps();
        let bp = BoundedPropagator::new(Some(graph), None);
        let affected = bp.find_affected_files("d.rs", None);

        let affected_files: HashSet<String> =
            affected.iter().map(|(f, _)| f.clone()).collect();
        assert!(!affected_files.contains("d.rs"));
    }

    #[test]
    fn test_propagate_no_affected() {
        let mut bp = BoundedPropagator::new(None, None);
        let result = bp.propagate::<fn(&str)>("a.rs", None, None);
        assert_eq!(result.total_affected, 0);
        assert!(result.sync_processed.is_empty());
        assert!(result.async_queued.is_empty());
        assert!(result.deferred.is_empty());
    }

    #[test]
    fn test_propagate_sync_phase() {
        let graph = make_graph_with_deps();
        let config = PropagatorConfig {
            max_sync_updates: 2,
            max_async_updates: 50,
            sync_timeout_ms: 5000.0, // large timeout so we don't hit it
            ..Default::default()
        };
        let mut bp = BoundedPropagator::new(Some(graph), Some(config));

        let mut processed: Vec<String> = Vec::new();
        let mut update_fn = |file_path: &str| {
            processed.push(file_path.to_string());
        };

        let result = bp.propagate("d.rs", Some(&mut update_fn), None);

        // max_sync_updates=2, so 2 should be sync processed
        assert_eq!(result.sync_processed.len(), 2);
        assert_eq!(processed.len(), 2);
        // Total affected should be 3 (a.rs, b.rs, c.rs)
        assert_eq!(result.total_affected, 3);
        // Remaining 1 should be in async
        assert_eq!(result.async_queued.len(), 1);
    }

    #[test]
    fn test_propagate_all_three_phases() {
        // Build a bigger graph: changed -> f1, f2, ..., f10
        let mut graph = LiquidGraph::new();
        graph.add_node(make_node("changed", "func_changed", "changed.rs", EntityType::Function));
        for i in 0..10 {
            let id = format!("n{}", i);
            let name = format!("func_{}", i);
            let file = format!("f{}.rs", i);
            graph.add_node(make_node(&id, &name, &file, EntityType::Function));
            // Each file depends on the changed file (incoming edge)
            graph.add_edge(make_edge(&id, "changed", EdgeType::Calls));
        }

        let config = PropagatorConfig {
            max_sync_updates: 3,
            max_async_updates: 4,
            max_depth: 3,
            sync_timeout_ms: 5000.0,
            ..Default::default()
        };
        let mut bp = BoundedPropagator::new(Some(graph), Some(config));

        let result = bp.propagate::<fn(&str)>("changed.rs", None, None);

        assert_eq!(result.total_affected, 10);
        assert_eq!(result.sync_processed.len(), 3);
        assert_eq!(result.async_queued.len(), 4);
        assert_eq!(result.deferred.len(), 3);
    }

    #[test]
    fn test_propagate_with_update_callback() {
        let graph = make_graph_with_deps();
        let config = PropagatorConfig {
            max_sync_updates: 10,
            sync_timeout_ms: 5000.0,
            ..Default::default()
        };
        let mut bp = BoundedPropagator::new(Some(graph), Some(config));

        let mut updated_files: Vec<String> = Vec::new();
        let mut update_fn = |file_path: &str| {
            updated_files.push(file_path.to_string());
        };

        bp.propagate("d.rs", Some(&mut update_fn), None);

        assert_eq!(updated_files.len(), 3);
    }

    #[test]
    fn test_process_async_queue() {
        let graph = make_graph_with_deps();
        let config = PropagatorConfig {
            max_sync_updates: 1,
            max_async_updates: 10,
            sync_timeout_ms: 5000.0,
            ..Default::default()
        };
        let mut bp = BoundedPropagator::new(Some(graph), Some(config));

        // Propagate to populate async queue
        bp.propagate::<fn(&str)>("d.rs", None, None);
        assert!(bp.async_queue_size() > 0);

        let mut processed_files: Vec<String> = Vec::new();
        let mut update_fn = |file_path: &str| {
            processed_files.push(file_path.to_string());
        };

        let result = bp.process_async_queue(10, Some(&mut update_fn));
        assert!(!result.is_empty());
        assert_eq!(result.len(), processed_files.len());
    }

    #[test]
    fn test_process_async_queue_respects_max_items() {
        let graph = make_graph_with_deps();
        let config = PropagatorConfig {
            max_sync_updates: 0, // all go to async
            max_async_updates: 10,
            sync_timeout_ms: 0.0, // timeout immediately to push everything to non-sync
            ..Default::default()
        };
        let mut bp = BoundedPropagator::new(Some(graph), Some(config));

        bp.propagate::<fn(&str)>("d.rs", None, None);
        let queue_size = bp.async_queue_size();

        // Process only 1
        let result = bp.process_async_queue::<fn(&str)>(1, None);
        assert_eq!(result.len(), 1);
        assert_eq!(bp.async_queue_size(), queue_size - 1);
    }

    #[test]
    fn test_async_queue_size() {
        let bp = BoundedPropagator::new(None, None);
        assert_eq!(bp.async_queue_size(), 0);
    }

    #[test]
    fn test_clear_async_queue() {
        let graph = make_graph_with_deps();
        let config = PropagatorConfig {
            max_sync_updates: 0,
            max_async_updates: 10,
            sync_timeout_ms: 0.0,
            ..Default::default()
        };
        let mut bp = BoundedPropagator::new(Some(graph), Some(config));

        bp.propagate::<fn(&str)>("d.rs", None, None);
        assert!(bp.async_queue_size() > 0);

        bp.clear_async_queue();
        assert_eq!(bp.async_queue_size(), 0);
    }

    #[test]
    fn test_propagation_result_default() {
        let result = PropagationResult::new();
        assert!(result.sync_processed.is_empty());
        assert!(result.async_queued.is_empty());
        assert!(result.deferred.is_empty());
        assert_eq!(result.total_affected, 0);
        assert!((result.sync_time_ms - 0.0).abs() < f64::EPSILON);
    }

    #[test]
    fn test_pending_propagation_ordering() {
        let low = PendingPropagation {
            priority: -50.0,
            file_path: "low.rs".to_string(),
            depth: 1,
            source_file: "x.rs".to_string(),
        };
        let high = PendingPropagation {
            priority: 100.0,
            file_path: "high.rs".to_string(),
            depth: 3,
            source_file: "x.rs".to_string(),
        };

        // In a min-heap (Reverse), lower priority should come first
        let mut heap: BinaryHeap<Reverse<PendingPropagation>> = BinaryHeap::new();
        heap.push(Reverse(high));
        heap.push(Reverse(low));

        let first = heap.pop().unwrap().0;
        assert_eq!(first.file_path, "low.rs");
        assert!((first.priority - (-50.0)).abs() < f64::EPSILON);
    }

    #[test]
    fn test_propagate_prioritizes_open_files_first() {
        let graph = make_graph_with_deps();
        let config = PropagatorConfig {
            max_sync_updates: 10,
            sync_timeout_ms: 5000.0,
            ..Default::default()
        };
        let mut bp = BoundedPropagator::new(Some(graph), Some(config));

        // Mark c.rs as open (closer dep, should get boosted)
        bp.set_open_files(["c.rs"].iter().map(|s| s.to_string()).collect());

        let result = bp.propagate::<fn(&str)>("d.rs", None, None);

        // c.rs should be first because it gets the open_file_boost (-100)
        assert_eq!(result.sync_processed[0], "c.rs");
    }

    #[test]
    fn test_propagate_sync_time_recorded() {
        let graph = make_graph_with_deps();
        let mut bp = BoundedPropagator::new(Some(graph), None);

        let result = bp.propagate::<fn(&str)>("d.rs", None, None);
        // sync_time_ms should be non-negative
        assert!(result.sync_time_ms >= 0.0);
    }
}
