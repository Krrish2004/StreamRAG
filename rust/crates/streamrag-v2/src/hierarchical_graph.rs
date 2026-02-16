//! Hierarchical graph with HOT/WARM/COLD zones for prioritized updates.
//!
//! Zone transitions:
//! - File opened -> promote to HOT, deps promoted to WARM
//! - File closed -> demote to WARM (not COLD, in case reopened)
//! - HOT limit exceeded -> oldest non-open file demoted to WARM
//!
//! Update priority (lower = higher priority):
//! - Base 100
//! - -50 if open
//! - -30 if accessed <60s ago
//! - +20 if test file

use std::collections::{HashMap, HashSet};
use std::time::{SystemTime, UNIX_EPOCH};

use streamrag_core::graph::LiquidGraph;

/// The zone a file belongs to in the hierarchical graph.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Zone {
    /// Open files, sync updates, <10ms target
    Hot,
    /// Transitive deps / recent files, async queue
    Warm,
    /// Everything else, lazy/on-demand
    Cold,
}

/// Configuration for the hierarchical graph.
#[derive(Debug, Clone)]
pub struct HierarchicalGraphConfig {
    pub max_hot_files: usize,
    pub warm_delay_ms: f64,
    pub cold_stale_seconds: f64,
}

impl Default for HierarchicalGraphConfig {
    fn default() -> Self {
        Self {
            max_hot_files: 10,
            warm_delay_ms: 100.0,
            cold_stale_seconds: 300.0,
        }
    }
}

/// Tracks the state of a file in the hierarchical graph.
#[derive(Debug, Clone)]
pub struct FileState {
    pub file_path: String,
    pub zone: Zone,
    pub is_open: bool,
    pub last_access: f64,
    pub last_update: f64,
    pub priority: f64,
}

impl FileState {
    fn new(file_path: String, last_access: f64) -> Self {
        Self {
            file_path,
            zone: Zone::Cold,
            is_open: false,
            last_access,
            last_update: 0.0,
            priority: 100.0,
        }
    }
}

/// Graph with zone-based caching for open/recent/cold files.
pub struct HierarchicalGraph {
    pub graph: LiquidGraph,
    pub config: HierarchicalGraphConfig,
    file_states: HashMap<String, FileState>,
    hot_files: HashSet<String>,
    warm_files: HashSet<String>,
    cold_files: HashSet<String>,
    /// Monotonic counter used as a time source. Each call to `now()` increments it.
    /// This provides a monotonically increasing value suitable for ordering events
    /// without depending on wall-clock time in tests.
    monotonic_counter: f64,
}

/// Returns the current time as seconds since the UNIX epoch.
fn epoch_secs() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs_f64()
}

impl HierarchicalGraph {
    pub fn new(graph: Option<LiquidGraph>, config: Option<HierarchicalGraphConfig>) -> Self {
        Self {
            graph: graph.unwrap_or_default(),
            config: config.unwrap_or_default(),
            file_states: HashMap::new(),
            hot_files: HashSet::new(),
            warm_files: HashSet::new(),
            cold_files: HashSet::new(),
            monotonic_counter: epoch_secs(),
        }
    }

    /// Returns a monotonically increasing timestamp. Each call advances the counter
    /// so that distinct events always receive distinct timestamps.
    fn now(&mut self) -> f64 {
        let real = epoch_secs();
        if real > self.monotonic_counter {
            self.monotonic_counter = real;
        } else {
            // Nudge forward to guarantee monotonicity even when wall-clock
            // resolution is too coarse (common in fast unit tests).
            self.monotonic_counter += 1e-9;
        }
        self.monotonic_counter
    }

    /// Ensure a `FileState` exists for the given path, creating one in `Cold` zone
    /// if it doesn't exist yet.
    fn ensure_file_state(&mut self, file_path: &str) -> &mut FileState {
        if !self.file_states.contains_key(file_path) {
            let ts = self.now();
            let state = FileState::new(file_path.to_string(), ts);
            self.file_states.insert(file_path.to_string(), state);
            self.cold_files.insert(file_path.to_string());
        }
        self.file_states.get_mut(file_path).unwrap()
    }

    /// Mark a file as opened -> promote to HOT zone.
    /// Dependencies of the file are promoted to WARM.
    pub fn open_file(&mut self, file_path: &str) {
        let ts = self.now();
        {
            let state = self.ensure_file_state(file_path);
            state.is_open = true;
            state.last_access = ts;
        }
        self.promote_to_zone(file_path, Zone::Hot);

        // Promote dependencies to WARM
        let nodes = self.graph.get_nodes_by_file(file_path);
        let node_ids: Vec<String> = nodes.iter().map(|n| n.id.clone()).collect();

        let mut deps_to_warm: Vec<String> = Vec::new();
        for node_id in &node_ids {
            let edges = self.graph.get_outgoing_edges(node_id);
            for edge in edges {
                if let Some(target) = self.graph.get_node(&edge.target_id) {
                    if target.file_path != file_path {
                        deps_to_warm.push(target.file_path.clone());
                    }
                }
            }
        }

        for dep_path in deps_to_warm {
            self.ensure_file_state(&dep_path);
            let zone = self.file_states[&dep_path].zone;
            if zone == Zone::Cold {
                self.promote_to_zone(&dep_path, Zone::Warm);
            }
        }

        // Check HOT eviction
        self.evict_hot_if_needed();
    }

    /// Mark a file as closed -> demote to WARM (not COLD).
    pub fn close_file(&mut self, file_path: &str) {
        {
            let state = self.ensure_file_state(file_path);
            state.is_open = false;
        }
        self.promote_to_zone(file_path, Zone::Warm);
    }

    /// Record a file access (read/edit without open).
    pub fn access_file(&mut self, file_path: &str) {
        let ts = self.now();
        let state = self.ensure_file_state(file_path);
        state.last_access = ts;
    }

    /// Get the current zone of a file.
    pub fn get_zone(&self, file_path: &str) -> Zone {
        self.file_states
            .get(file_path)
            .map(|s| s.zone)
            .unwrap_or(Zone::Cold)
    }

    /// Calculate update priority (lower = higher priority).
    ///
    /// - Base 100
    /// - -50 if file is open
    /// - -30 if accessed less than 60s ago
    /// - +20 if "test" appears in the file path (case-insensitive)
    pub fn get_update_priority(&mut self, file_path: &str) -> f64 {
        let now = self.now();
        let state = self.ensure_file_state(file_path);
        let mut priority = 100.0;

        if state.is_open {
            priority -= 50.0;
        }

        let elapsed = now - state.last_access;
        if elapsed < 60.0 {
            priority -= 30.0;
        }

        if file_path.to_lowercase().contains("test") {
            priority += 20.0;
        }

        priority
    }

    /// Get all files in a zone (returns a cloned set).
    pub fn get_files_by_zone(&self, zone: Zone) -> HashSet<String> {
        match zone {
            Zone::Hot => self.hot_files.clone(),
            Zone::Warm => self.warm_files.clone(),
            Zone::Cold => self.cold_files.clone(),
        }
    }

    /// Move a file to a specific zone.
    pub fn promote_to_zone(&mut self, file_path: &str, zone: Zone) {
        // Remove from current zone
        self.hot_files.remove(file_path);
        self.warm_files.remove(file_path);
        self.cold_files.remove(file_path);

        // Add to new zone
        match zone {
            Zone::Hot => {
                self.hot_files.insert(file_path.to_string());
            }
            Zone::Warm => {
                self.warm_files.insert(file_path.to_string());
            }
            Zone::Cold => {
                self.cold_files.insert(file_path.to_string());
            }
        }

        // Create a FileState entry if one doesn't exist yet, so the zone
        // set and file_states map stay consistent.
        if !self.file_states.contains_key(file_path) {
            let ts = self.now();
            let mut state = FileState::new(file_path.to_string(), ts);
            state.zone = zone;
            self.file_states.insert(file_path.to_string(), state);
        } else {
            self.file_states.get_mut(file_path).unwrap().zone = zone;
        }
    }

    /// Evict oldest non-open file from HOT if the limit is exceeded.
    ///
    /// **Limitation:** When all files in the HOT zone are open, no candidates
    /// are available for eviction and the loop breaks. Combined with
    /// `open_file` promoting to HOT *before* calling this method, the HOT
    /// zone can grow unboundedly while files remain open, violating
    /// `max_hot_files`. This is acceptable because open files are expected
    /// to be in the HOT zone by design.
    pub fn evict_hot_if_needed(&mut self) {
        while self.hot_files.len() > self.config.max_hot_files {
            // Find oldest non-open file in HOT
            let candidates: Vec<String> = self
                .hot_files
                .iter()
                .filter(|fp| {
                    self.file_states
                        .get(*fp)
                        .map(|s| !s.is_open)
                        .unwrap_or(false)
                })
                .cloned()
                .collect();

            if candidates.is_empty() {
                break;
            }

            let oldest = candidates
                .iter()
                .min_by(|a, b| {
                    let a_access = self.file_states.get(*a).map(|s| s.last_access).unwrap_or(0.0);
                    let b_access = self.file_states.get(*b).map(|s| s.last_access).unwrap_or(0.0);
                    a_access
                        .partial_cmp(&b_access)
                        .unwrap_or(std::cmp::Ordering::Equal)
                })
                .cloned()
                .unwrap();

            self.promote_to_zone(&oldest, Zone::Warm);
        }
    }

    /// Get stats about the current zone distribution.
    pub fn get_stats(&self) -> HashMap<&'static str, usize> {
        let mut stats = HashMap::new();
        stats.insert("hot_files", self.hot_files.len());
        stats.insert("warm_files", self.warm_files.len());
        stats.insert("cold_files", self.cold_files.len());
        stats.insert("total_files", self.file_states.len());
        stats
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

    #[test]
    fn test_new_file_starts_cold() {
        let mut hg = HierarchicalGraph::new(None, None);
        assert_eq!(hg.get_zone("src/foo.rs"), Zone::Cold);
        hg.ensure_file_state("src/foo.rs");
        assert_eq!(hg.get_zone("src/foo.rs"), Zone::Cold);
    }

    #[test]
    fn test_open_promotes_to_hot() {
        let mut hg = HierarchicalGraph::new(None, None);
        hg.open_file("src/main.rs");
        assert_eq!(hg.get_zone("src/main.rs"), Zone::Hot);
        assert!(hg.get_files_by_zone(Zone::Hot).contains("src/main.rs"));
    }

    #[test]
    fn test_close_demotes_to_warm() {
        let mut hg = HierarchicalGraph::new(None, None);
        hg.open_file("src/main.rs");
        assert_eq!(hg.get_zone("src/main.rs"), Zone::Hot);

        hg.close_file("src/main.rs");
        assert_eq!(hg.get_zone("src/main.rs"), Zone::Warm);
        assert!(hg.get_files_by_zone(Zone::Warm).contains("src/main.rs"));
        assert!(!hg.get_files_by_zone(Zone::Hot).contains("src/main.rs"));
    }

    #[test]
    fn test_access_updates_last_access() {
        let mut hg = HierarchicalGraph::new(None, None);
        hg.ensure_file_state("src/foo.rs");
        let first_access = hg.file_states["src/foo.rs"].last_access;

        hg.access_file("src/foo.rs");
        let second_access = hg.file_states["src/foo.rs"].last_access;
        assert!(second_access >= first_access);
    }

    #[test]
    fn test_open_promotes_deps_to_warm() {
        let mut graph = LiquidGraph::new();
        graph.add_node(make_node("a", "foo", "src/main.rs", EntityType::Function));
        graph.add_node(make_node("b", "bar", "src/lib.rs", EntityType::Function));
        graph.add_edge(make_edge("a", "b", EdgeType::Calls));

        let mut hg = HierarchicalGraph::new(Some(graph), None);
        hg.open_file("src/main.rs");

        assert_eq!(hg.get_zone("src/main.rs"), Zone::Hot);
        assert_eq!(hg.get_zone("src/lib.rs"), Zone::Warm);
    }

    #[test]
    fn test_open_does_not_promote_same_file_deps() {
        let mut graph = LiquidGraph::new();
        graph.add_node(make_node("a", "foo", "src/main.rs", EntityType::Function));
        graph.add_node(make_node("b", "bar", "src/main.rs", EntityType::Function));
        graph.add_edge(make_edge("a", "b", EdgeType::Calls));

        let mut hg = HierarchicalGraph::new(Some(graph), None);
        hg.open_file("src/main.rs");

        // "b" is in same file as "a", should not be tracked separately as WARM
        // It's in the hot file's set since it's the same file
        assert_eq!(hg.get_zone("src/main.rs"), Zone::Hot);
    }

    #[test]
    fn test_evict_hot_when_limit_exceeded() {
        let config = HierarchicalGraphConfig {
            max_hot_files: 2,
            ..Default::default()
        };
        let mut hg = HierarchicalGraph::new(None, Some(config));

        hg.open_file("a.rs");
        hg.open_file("b.rs");
        hg.open_file("c.rs");

        // All 3 are open, so none can be evicted
        assert_eq!(hg.get_files_by_zone(Zone::Hot).len(), 3);

        // Close the first file then open a new one to trigger eviction
        hg.close_file("a.rs");
        // a.rs is now WARM
        assert_eq!(hg.get_zone("a.rs"), Zone::Warm);

        // Re-open to make it hot again, then close b.rs so it can be evicted
        hg.open_file("a.rs");
        hg.close_file("b.rs");
        // b.rs should be WARM now
        assert_eq!(hg.get_zone("b.rs"), Zone::Warm);
    }

    #[test]
    fn test_evict_oldest_non_open() {
        let config = HierarchicalGraphConfig {
            max_hot_files: 2,
            ..Default::default()
        };
        let mut hg = HierarchicalGraph::new(None, Some(config));

        // Open and then close files to make them hot but not open
        hg.open_file("a.rs");
        hg.file_states.get_mut("a.rs").unwrap().is_open = false;

        hg.open_file("b.rs");
        hg.file_states.get_mut("b.rs").unwrap().is_open = false;

        // Now open a third file - should trigger eviction of a.rs (oldest)
        hg.open_file("c.rs");

        assert_eq!(hg.get_zone("c.rs"), Zone::Hot);
        // a.rs was oldest, should be evicted to warm
        assert_eq!(hg.get_zone("a.rs"), Zone::Warm);
    }

    #[test]
    fn test_priority_open_file_gets_boost() {
        let mut hg = HierarchicalGraph::new(None, None);
        hg.open_file("src/main.rs");

        let priority = hg.get_update_priority("src/main.rs");
        // open: -50, recent access: -30 => 100 - 50 - 30 = 20
        assert!((priority - 20.0).abs() < 0.01);
    }

    #[test]
    fn test_priority_test_file_penalty() {
        let mut hg = HierarchicalGraph::new(None, None);
        hg.open_file("tests/test_foo.rs");

        let priority = hg.get_update_priority("tests/test_foo.rs");
        // open: -50, recent: -30, test: +20 => 100 - 50 - 30 + 20 = 40
        assert!((priority - 40.0).abs() < 0.01);
    }

    #[test]
    fn test_priority_cold_recently_accessed() {
        let mut hg = HierarchicalGraph::new(None, None);
        hg.access_file("src/lib.rs");

        let priority = hg.get_update_priority("src/lib.rs");
        // not open: 0, recent: -30 => 100 - 30 = 70
        assert!((priority - 70.0).abs() < 0.01);
    }

    #[test]
    fn test_get_files_by_zone_returns_clone() {
        let mut hg = HierarchicalGraph::new(None, None);
        hg.open_file("a.rs");
        hg.close_file("b.rs");

        let hot = hg.get_files_by_zone(Zone::Hot);
        let warm = hg.get_files_by_zone(Zone::Warm);
        let cold = hg.get_files_by_zone(Zone::Cold);

        assert!(hot.contains("a.rs"));
        assert!(warm.contains("b.rs"));
        assert!(cold.is_empty());
    }

    #[test]
    fn test_promote_to_zone_removes_from_old() {
        let mut hg = HierarchicalGraph::new(None, None);
        hg.open_file("a.rs");
        assert!(hg.get_files_by_zone(Zone::Hot).contains("a.rs"));

        hg.promote_to_zone("a.rs", Zone::Cold);
        assert!(!hg.get_files_by_zone(Zone::Hot).contains("a.rs"));
        assert!(hg.get_files_by_zone(Zone::Cold).contains("a.rs"));
    }

    #[test]
    fn test_get_stats() {
        let mut hg = HierarchicalGraph::new(None, None);
        hg.open_file("hot.rs");
        hg.close_file("warm.rs");
        hg.ensure_file_state("cold.rs");

        let stats = hg.get_stats();
        assert_eq!(*stats.get("hot_files").unwrap(), 1);
        assert_eq!(*stats.get("warm_files").unwrap(), 1);
        assert_eq!(*stats.get("cold_files").unwrap(), 1);
        assert_eq!(*stats.get("total_files").unwrap(), 3);
    }

    #[test]
    fn test_default_config() {
        let config = HierarchicalGraphConfig::default();
        assert_eq!(config.max_hot_files, 10);
        assert!((config.warm_delay_ms - 100.0).abs() < f64::EPSILON);
        assert!((config.cold_stale_seconds - 300.0).abs() < f64::EPSILON);
    }

    #[test]
    fn test_multiple_open_close_cycles() {
        let mut hg = HierarchicalGraph::new(None, None);

        hg.open_file("a.rs");
        assert_eq!(hg.get_zone("a.rs"), Zone::Hot);

        hg.close_file("a.rs");
        assert_eq!(hg.get_zone("a.rs"), Zone::Warm);

        hg.open_file("a.rs");
        assert_eq!(hg.get_zone("a.rs"), Zone::Hot);

        hg.close_file("a.rs");
        assert_eq!(hg.get_zone("a.rs"), Zone::Warm);
    }

    #[test]
    fn test_warm_dep_not_promoted_again_if_already_warm() {
        let mut graph = LiquidGraph::new();
        graph.add_node(make_node("a", "foo", "src/main.rs", EntityType::Function));
        graph.add_node(make_node("b", "bar", "src/dep.rs", EntityType::Function));
        graph.add_edge(make_edge("a", "b", EdgeType::Calls));

        let mut hg = HierarchicalGraph::new(Some(graph), None);

        // First open promotes dep to WARM
        hg.open_file("src/main.rs");
        assert_eq!(hg.get_zone("src/dep.rs"), Zone::Warm);

        // Manually promote dep to HOT
        hg.promote_to_zone("src/dep.rs", Zone::Hot);
        assert_eq!(hg.get_zone("src/dep.rs"), Zone::Hot);

        // Re-open main - dep is already HOT so should NOT be demoted to WARM
        hg.close_file("src/main.rs");
        hg.open_file("src/main.rs");
        assert_eq!(hg.get_zone("src/dep.rs"), Zone::Hot);
    }
}
