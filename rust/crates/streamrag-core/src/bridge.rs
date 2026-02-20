//! DeltaGraphBridge: Main pipeline for incremental graph updates.
//!
//! Port of `streamrag/bridge.py` (1188 lines).

use std::collections::{HashMap, HashSet, VecDeque};

use crate::builtins::{
    is_test_file, BUILTINS, COMMON_ATTR_METHODS, JAVA_EXTERNAL_PREFIXES,
    KNOWN_EXTERNAL_PACKAGES, KNOWN_RUST_CRATES, NODE_STDLIB_MODULES, STDLIB_MODULES,
    SUPPORTED_EXTENSIONS,
};
use crate::graph::LiquidGraph;
use crate::models::{
    generate_node_id, ASTEntity, CodeChange, EdgeType, EntityType, GraphEdge, GraphNode,
    GraphOperation,
};

/// Maximum number of files to cache full content for.
const MAX_FILE_CONTENTS: usize = 500;

/// Confidence level for edge resolution.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Confidence {
    None,
    Low,
    Medium,
    High,
}

impl Confidence {
    pub fn as_str(&self) -> &'static str {
        match self {
            Confidence::None => "none",
            Confidence::Low => "low",
            Confidence::Medium => "medium",
            Confidence::High => "high",
        }
    }
}

/// Stats for name resolution.
#[derive(Debug, Clone, Default)]
pub struct ResolutionStats {
    pub total_attempted: u64,
    pub resolved: u64,
    pub ambiguous: u64,
    pub to_test_file: u64,
    pub external_skipped: u64,
}

/// Trait for code entity extraction.
/// Implemented by ExtractorRegistry in the streamrag-extract crate.
pub trait CodeExtractor: Send + Sync {
    fn extract(&self, source: &str, file_path: &str) -> Vec<ASTEntity>;
}

/// Score how similar two file paths are by shared directory prefix.
/// Handles both Unix `/` and Windows `\` path separators.
fn path_similarity(file_a: &str, file_b: &str) -> i32 {
    let parts_a: Vec<&str> = file_a.split(['/', '\\']).collect();
    let parts_b: Vec<&str> = file_b.split(['/', '\\']).collect();
    let mut shared = 0i32;
    for (a, b) in parts_a.iter().zip(parts_b.iter()) {
        if a == b {
            shared += 1;
        } else {
            break;
        }
    }
    shared
}

/// Check if two entities overlap in position.
fn positions_overlap(e1: &ASTEntity, e2: &ASTEntity) -> bool {
    e1.line_start <= e2.line_end && e2.line_start <= e1.line_end
}

/// Orchestrates incremental graph updates from code changes.
///
/// Pipeline: semantic gate -> delta computation -> removals (first!) ->
/// additions -> modifications -> two-pass edge resolution -> cache updates.
pub struct DeltaGraphBridge {
    pub graph: LiquidGraph,
    file_contents: HashMap<String, String>,
    tracked_files: HashSet<String>,
    dependency_index: HashMap<String, HashSet<String>>,
    module_file_index: HashMap<String, String>,
    module_file_collisions: HashSet<String>,
    last_confidence: Confidence,
    pub resolution_stats: ResolutionStats,
    extractor: Option<Box<dyn CodeExtractor>>,
}

impl DeltaGraphBridge {
    pub fn new(
        graph: Option<LiquidGraph>,
        extractor: Option<Box<dyn CodeExtractor>>,
    ) -> Self {
        Self {
            graph: graph.unwrap_or_default(),
            file_contents: HashMap::new(),
            tracked_files: HashSet::new(),
            dependency_index: HashMap::new(),
            module_file_index: HashMap::new(),
            module_file_collisions: HashSet::new(),
            last_confidence: Confidence::None,
            resolution_stats: ResolutionStats::default(),
            extractor,
        }
    }

    /// Returns true if an extractor is available.
    pub fn has_extractor(&self) -> bool {
        self.extractor.is_some()
    }

    /// Set or replace the extractor. Useful after calling `snapshot()`,
    /// which cannot clone the extractor.
    pub fn set_extractor(&mut self, ext: Box<dyn CodeExtractor>) {
        self.extractor = Some(ext);
    }

    /// Extract entities from source code using the registered extractor.
    fn extract_entities(&self, source: &str, file_path: &str) -> Vec<ASTEntity> {
        if let Some(ref ext) = self.extractor {
            ext.extract(source, file_path)
        } else {
            Vec::new()
        }
    }

    /// Check if two versions differ semantically (not just whitespace/comments).
    pub fn is_semantic_change(
        &self,
        old_content: &str,
        new_content: &str,
        file_path: &str,
    ) -> bool {
        self.is_semantic_change_with_entities(old_content, new_content, file_path)
            .0
    }

    /// Like `is_semantic_change` but also returns the parsed entities so
    /// callers can reuse them without re-parsing.
    fn is_semantic_change_with_entities(
        &self,
        old_content: &str,
        new_content: &str,
        file_path: &str,
    ) -> (bool, Vec<ASTEntity>, Vec<ASTEntity>) {
        let old_entities = self.extract_entities(old_content, file_path);
        let new_entities = self.extract_entities(new_content, file_path);

        // If new content fails to parse (empty result on non-empty source) but old
        // content parsed successfully, treat as semantic change so the graph gets
        // updated and stale nodes are not left behind.
        if !new_content.trim().is_empty() && new_entities.is_empty() && !old_entities.is_empty() {
            return (true, old_entities, new_entities);
        }

        let old_sigs: HashSet<(&str, &str)> = old_entities
            .iter()
            .map(|e| (e.name.as_str(), e.signature_hash.as_str()))
            .collect();
        let new_sigs: HashSet<(&str, &str)> = new_entities
            .iter()
            .map(|e| (e.name.as_str(), e.signature_hash.as_str()))
            .collect();
        let changed = old_sigs != new_sigs;
        (changed, old_entities, new_entities)
    }

    /// Compute (added, removed, modified) entities between two file versions.
    ///
    /// Includes rename detection via entity_type + position_overlap + structure_hash.
    pub fn compute_delta(
        &self,
        file_path: &str,
        old_content: &str,
        new_content: &str,
    ) -> (Vec<ASTEntity>, Vec<ASTEntity>, Vec<ASTEntity>) {
        let old_entities = self.extract_entities(old_content, file_path);
        let new_entities = self.extract_entities(new_content, file_path);
        self.compute_delta_from_entities(old_entities, new_entities)
    }

    /// Compute delta from pre-parsed entity lists (avoids redundant extraction).
    fn compute_delta_from_entities(
        &self,
        old_entities: Vec<ASTEntity>,
        new_entities: Vec<ASTEntity>,
    ) -> (Vec<ASTEntity>, Vec<ASTEntity>, Vec<ASTEntity>) {
        // NOTE: If duplicate entity names exist, HashMap::collect() keeps the last one.
        // This is intentional — scoped naming (e.g., "ClassName.method") ensures uniqueness
        // in practice, and keeping the last occurrence is the desired behavior if duplicates
        // ever arise (e.g., from re-definitions).
        let old_map: HashMap<&str, &ASTEntity> =
            old_entities.iter().map(|e| (e.name.as_str(), e)).collect();
        let new_map: HashMap<&str, &ASTEntity> =
            new_entities.iter().map(|e| (e.name.as_str(), e)).collect();

        let old_names: HashSet<&str> = old_map.keys().copied().collect();
        let new_names: HashSet<&str> = new_map.keys().copied().collect();

        let mut potentially_removed: HashSet<&str> = old_names.difference(&new_names).copied().collect();
        let potentially_added: HashSet<&str> = new_names.difference(&old_names).copied().collect();

        // Rename detection
        let mut renamed: Vec<ASTEntity> = Vec::new();
        let mut matched_added: HashSet<&str> = HashSet::new();

        for old_name in potentially_removed.clone() {
            let old_entity = old_map[old_name];
            for &new_name in &potentially_added {
                if matched_added.contains(new_name) {
                    continue;
                }
                let new_entity = new_map[new_name];
                if old_entity.entity_type == new_entity.entity_type
                    && positions_overlap(old_entity, new_entity)
                    && old_entity.structure_hash == new_entity.structure_hash
                {
                    let mut renamed_entity = new_entity.clone();
                    renamed_entity.old_name = Some(old_name.to_string());
                    renamed.push(renamed_entity);
                    matched_added.insert(new_name);
                    potentially_removed.remove(old_name);
                    break;
                }
            }
        }

        let final_added: HashSet<&str> = potentially_added
            .difference(&matched_added)
            .copied()
            .collect();

        let added: Vec<ASTEntity> = final_added
            .iter()
            .map(|n| new_map[*n].clone())
            .collect();
        let removed: Vec<ASTEntity> = potentially_removed
            .iter()
            .map(|n| old_map[*n].clone())
            .collect();

        // Modification detection
        let common_names: HashSet<&str> = old_names.intersection(&new_names).copied().collect();
        let mut modified: Vec<ASTEntity> = Vec::new();
        for name in common_names {
            if old_map[name].signature_hash != new_map[name].signature_hash {
                modified.push(new_map[name].clone());
            }
        }

        // Renames are appended to modified
        modified.extend(renamed);

        (added, removed, modified)
    }

    /// Main pipeline: process a code change and return graph operations.
    ///
    /// 1. Semantic gate
    /// 2. Compute delta
    /// 3. Process removals (first!)
    /// 4. Process additions
    /// 5. Process modifications (handles renames)
    /// 6. Two-pass edge resolution
    /// 7. Update caches
    ///
    /// Returns an empty Vec if the extractor is `None` (e.g. on a snapshot).
    /// Callers should check `has_extractor()` if they need to distinguish
    /// "no semantic change" from "no extractor available".
    pub fn process_change(&mut self, change: &CodeChange) -> Vec<GraphOperation> {
        if self.extractor.is_none() {
            eprintln!("WARNING: process_change called on a DeltaGraphBridge with no extractor (snapshot?). Returning empty ops.");
            return Vec::new();
        }

        let file_path = &change.file_path;
        let old_content = &change.old_content;
        let new_content = &change.new_content;

        // 1. SEMANTIC GATE (also caches parsed entities to avoid re-extraction)
        let (is_semantic, old_entities, new_entities) =
            self.is_semantic_change_with_entities(old_content, new_content, file_path);
        if !is_semantic {
            // Do NOT cache content when is_semantic_change returned false due to
            // a parse failure (extractor returned empty for non-empty content).
            // This avoids poisoning the cache with broken content.
            let parse_failed = new_entities.is_empty() && !new_content.trim().is_empty();
            if !parse_failed {
                self.file_contents
                    .insert(file_path.clone(), new_content.clone());
            }
            self.tracked_files.insert(file_path.clone());
            self.evict_file_cache();
            return Vec::new();
        }

        // 2. COMPUTE DELTA (reuses cached entities from semantic gate)
        let (added, removed, modified) =
            self.compute_delta_from_entities(old_entities, new_entities);

        let mut operations: Vec<GraphOperation> = Vec::new();

        // 3. PROCESS REMOVALS (first!)
        for entity in &removed {
            let node_id =
                generate_node_id(file_path, entity.entity_type, &entity.name);

            // Capture callers before removal
            let mut had_callers: Vec<String> = Vec::new();
            for edge in self.graph.get_incoming_edges(&node_id) {
                if let Some(src) = self.graph.get_node(&edge.source_id) {
                    if src.file_path != *file_path {
                        had_callers.push(src.name.clone());
                    }
                }
            }

            self.graph.remove_node(&node_id);
            let mut props = HashMap::new();
            props.insert(
                "name".to_string(),
                serde_json::Value::String(entity.name.clone()),
            );
            if !had_callers.is_empty() {
                props.insert(
                    "had_callers".to_string(),
                    serde_json::json!(had_callers),
                );
            }
            operations.push(GraphOperation {
                op_type: crate::models::OpType::RemoveNode,
                node_id: node_id.clone(),
                node_type: entity.entity_type,
                properties: props,
                edges: Vec::new(),
            });
        }

        // 4. PROCESS ADDITIONS (imports first so edges exist for call resolution)
        let mut sorted_added = added;
        sorted_added.sort_by(|a, b| {
            let a_pri = if a.entity_type == EntityType::Import { 0 } else { 1 };
            let b_pri = if b.entity_type == EntityType::Import { 0 } else { 1 };
            a_pri.cmp(&b_pri).then_with(|| a.name.cmp(&b.name))
        });

        for entity in &sorted_added {
            let node_id =
                generate_node_id(file_path, entity.entity_type, &entity.name);
            let node = Self::entity_to_node(entity, &node_id, file_path);
            self.graph.add_node(node.clone());

            // First-pass edge creation
            let edges = self.create_first_pass_edges(entity, &node_id, file_path);

            // Reverse import sweep: link existing import nodes to this new definition
            if matches!(
                entity.entity_type,
                EntityType::Function | EntityType::Class | EntityType::Variable
            ) {
                let import_links = self.find_reverse_import_links(&entity.name, file_path, &node_id);
                for (src_id, tgt_id) in import_links {
                    self.graph.add_edge(GraphEdge {
                        source_id: src_id,
                        target_id: tgt_id,
                        edge_type: EdgeType::Imports,
                        properties: HashMap::new(),
                    });
                }
            }

            operations.push(GraphOperation {
                op_type: crate::models::OpType::AddNode,
                node_id: node_id.clone(),
                node_type: entity.entity_type,
                properties: node.properties.clone(),
                edges,
            });
        }

        // 5. PROCESS MODIFICATIONS
        for entity in &modified {
            if let Some(ref old_name) = entity.old_name {
                // Rename: remove old, add new
                let old_node_id =
                    generate_node_id(file_path, entity.entity_type, old_name);

                // Capture incoming edges before removal so they can be re-created
                // with the new target node ID.
                let incoming_edges: Vec<GraphEdge> = self
                    .graph
                    .get_incoming_edges(&old_node_id)
                    .iter()
                    .map(|e| (*e).clone())
                    .collect();

                self.graph.remove_node(&old_node_id);

                let new_node_id =
                    generate_node_id(file_path, entity.entity_type, &entity.name);
                let mut node = Self::entity_to_node(entity, &new_node_id, file_path);
                node.properties.insert(
                    "renamed_from".to_string(),
                    serde_json::Value::String(old_name.clone()),
                );
                self.graph.add_node(node);

                // Re-create incoming edges pointing to the new node ID
                for old_edge in incoming_edges {
                    self.graph.add_edge(GraphEdge {
                        source_id: old_edge.source_id,
                        target_id: new_node_id.clone(),
                        edge_type: old_edge.edge_type,
                        properties: old_edge.properties,
                    });
                }

                // Create first-pass outgoing edges for the renamed entity so
                // calls/inherits/type_refs are available immediately, not just
                // after the second-pass resolve_pending_edges.
                self.create_first_pass_edges(entity, &new_node_id, file_path);
            } else {
                // Body change: update existing node
                let node_id =
                    generate_node_id(file_path, entity.entity_type, &entity.name);
                if let Some(existing) = self.graph.get_node_mut(&node_id) {
                    existing.line_start = entity.line_start;
                    existing.line_end = entity.line_end;
                    Self::update_node_properties(&mut existing.properties, entity);

                    // Clear stale outgoing edges.
                    // Note: Uses and Defines are NOT removed here because no
                    // creation logic exists for them in the pipeline -- removing
                    // them would permanently lose these edges.
                    let stale: Vec<(String, String, EdgeType)> = self
                        .graph
                        .get_outgoing_edges(&node_id)
                        .iter()
                        .filter(|e| {
                            matches!(
                                e.edge_type,
                                EdgeType::Calls
                                    | EdgeType::Inherits
                                    | EdgeType::UsesType
                                    | EdgeType::DecoratedBy
                                    | EdgeType::Imports
                            )
                        })
                        .map(|e| {
                            (
                                e.source_id.clone(),
                                e.target_id.clone(),
                                e.edge_type,
                            )
                        })
                        .collect();
                    for (src, tgt, et) in stale {
                        self.graph.remove_edge(&src, &tgt, et);
                    }
                } else {
                    // Node doesn't exist: add it
                    let node = Self::entity_to_node(entity, &node_id, file_path);
                    self.graph.add_node(node);
                }
            }

            let node_id =
                generate_node_id(file_path, entity.entity_type, &entity.name);
            let mut props = HashMap::new();
            props.insert(
                "signature_hash".to_string(),
                serde_json::Value::String(entity.signature_hash.clone()),
            );
            props.insert(
                "name".to_string(),
                serde_json::Value::String(entity.name.clone()),
            );
            if let Some(ref old_name) = entity.old_name {
                props.insert(
                    "renamed_from".to_string(),
                    serde_json::Value::String(old_name.clone()),
                );
            }
            operations.push(GraphOperation {
                op_type: crate::models::OpType::UpdateNode,
                node_id,
                node_type: entity.entity_type,
                properties: props,
                edges: Vec::new(),
            });
        }

        // 6. TWO-PASS EDGE RESOLUTION
        let all_changed: Vec<&ASTEntity> = sorted_added
            .iter()
            .chain(modified.iter())
            .collect();
        for entity in all_changed {
            let source_id =
                generate_node_id(file_path, entity.entity_type, &entity.name);
            self.resolve_pending_edges(entity, &source_id, file_path);
        }

        // 7. UPDATE CACHES
        self.file_contents
            .insert(file_path.clone(), new_content.clone());
        self.tracked_files.insert(file_path.clone());
        self.evict_file_cache();
        self.update_dependency_index(file_path);
        self.update_module_file_index(file_path);

        operations
    }

    /// Find existing import nodes that should link to a newly-added definition.
    /// Checks the import node's `imports` property to verify the module
    /// actually resolves to the file containing the new definition.
    fn find_reverse_import_links(
        &self,
        entity_name: &str,
        file_path: &str,
        target_id: &str,
    ) -> Vec<(String, String)> {
        let mut links = Vec::new();
        for node in self.graph.get_all_nodes() {
            if node.node_type == EntityType::Import
                && node.name == entity_name
                && node.file_path != file_path
                && !self.edge_exists(&node.id, target_id, EdgeType::Imports)
            {
                // Verify the import's module resolves to the target file
                let module_matches = if let Some(imports) = node.properties.get("imports") {
                    if let Some(arr) = imports.as_array() {
                        arr.iter().any(|pair| {
                            if let Some(pair_arr) = pair.as_array() {
                                if pair_arr.len() == 2 {
                                    if let Some(module) = pair_arr[0].as_str() {
                                        if module.is_empty() {
                                            return true; // No module info; allow match
                                        }
                                        if let Some(resolved) = self.module_file_index.get(module) {
                                            return resolved == file_path;
                                        }
                                    }
                                }
                            }
                            false
                        })
                    } else {
                        true // No array data; allow match for backward compat
                    }
                } else {
                    true // No imports property; allow match for backward compat
                };

                if module_matches {
                    links.push((node.id.clone(), target_id.to_string()));
                }
            }
        }
        links
    }

    /// Convert an ASTEntity to a GraphNode.
    fn entity_to_node(entity: &ASTEntity, node_id: &str, file_path: &str) -> GraphNode {
        let mut properties = HashMap::new();
        properties.insert(
            "signature_hash".to_string(),
            serde_json::Value::String(entity.signature_hash.clone()),
        );
        properties.insert(
            "calls".to_string(),
            serde_json::json!(entity.calls),
        );
        properties.insert(
            "uses".to_string(),
            serde_json::json!(entity.uses),
        );
        properties.insert(
            "inherits".to_string(),
            serde_json::json!(entity.inherits),
        );
        properties.insert(
            "imports".to_string(),
            serde_json::json!(entity.imports),
        );
        properties.insert(
            "type_refs".to_string(),
            serde_json::json!(entity.type_refs),
        );
        properties.insert(
            "params".to_string(),
            serde_json::json!(entity.params),
        );
        properties.insert(
            "decorators".to_string(),
            serde_json::json!(entity.decorators),
        );
        GraphNode {
            id: node_id.to_string(),
            node_type: entity.entity_type,
            name: entity.name.clone(),
            file_path: file_path.to_string(),
            line_start: entity.line_start,
            line_end: entity.line_end,
            properties,
        }
    }

    /// Update node properties from an entity (for modifications).
    fn update_node_properties(
        properties: &mut HashMap<String, serde_json::Value>,
        entity: &ASTEntity,
    ) {
        properties.insert(
            "signature_hash".to_string(),
            serde_json::Value::String(entity.signature_hash.clone()),
        );
        properties.insert("calls".to_string(), serde_json::json!(entity.calls));
        properties.insert("uses".to_string(), serde_json::json!(entity.uses));
        properties.insert("inherits".to_string(), serde_json::json!(entity.inherits));
        properties.insert("imports".to_string(), serde_json::json!(entity.imports));
        properties.insert("type_refs".to_string(), serde_json::json!(entity.type_refs));
        properties.insert("params".to_string(), serde_json::json!(entity.params));
        properties.insert(
            "decorators".to_string(),
            serde_json::json!(entity.decorators),
        );
    }

    /// Create edges during the first pass (within-file lookups).
    fn create_first_pass_edges(
        &mut self,
        entity: &ASTEntity,
        source_id: &str,
        file_path: &str,
    ) -> Vec<(String, EdgeType)> {
        let mut edges: Vec<(String, EdgeType)> = Vec::new();

        // Calls edges
        for called_name in &entity.calls {
            let mut target = self.find_target_node(called_name, file_path, EntityType::Function);
            let mut confidence = self.last_confidence;
            if target.is_none() {
                target = self.find_target_node_inner(called_name, file_path, EntityType::Class, false);
                confidence = self.last_confidence;
            }
            if let Some(ref tgt) = target {
                if tgt.id != source_id && !self.edge_exists(source_id, &tgt.id, EdgeType::Calls) {
                    self.graph.add_edge(GraphEdge {
                        source_id: source_id.to_string(),
                        target_id: tgt.id.clone(),
                        edge_type: EdgeType::Calls,
                        properties: Self::confidence_props(confidence),
                    });
                    edges.push((tgt.id.clone(), EdgeType::Calls));
                }
            }
        }

        // Inherits edges
        for base_name in &entity.inherits {
            let target = self.find_target_node(base_name, file_path, EntityType::Class);
            let confidence = self.last_confidence;
            if let Some(ref tgt) = target {
                if tgt.id != source_id
                    && !self.edge_exists(source_id, &tgt.id, EdgeType::Inherits)
                {
                    self.graph.add_edge(GraphEdge {
                        source_id: source_id.to_string(),
                        target_id: tgt.id.clone(),
                        edge_type: EdgeType::Inherits,
                        properties: Self::confidence_props(confidence),
                    });
                    edges.push((tgt.id.clone(), EdgeType::Inherits));
                }
            }
        }

        // Import edges
        if entity.entity_type == EntityType::Import {
            for (module, imported_name) in &entity.imports {
                if imported_name == "*" {
                    let star_edges =
                        self.expand_star_import(source_id, file_path, module);
                    edges.extend(star_edges);
                    continue;
                }
                let target =
                    self.find_import_target(imported_name, file_path, module);
                if let Some(ref tgt) = target {
                    if tgt.id != source_id
                        && !self.edge_exists(source_id, &tgt.id, EdgeType::Imports)
                    {
                        let mut props = HashMap::new();
                        props.insert(
                            "module".to_string(),
                            serde_json::Value::String(module.clone()),
                        );
                        props.insert(
                            "name".to_string(),
                            serde_json::Value::String(imported_name.clone()),
                        );
                        props.insert(
                            "confidence".to_string(),
                            serde_json::Value::String("high".to_string()),
                        );
                        self.graph.add_edge(GraphEdge {
                            source_id: source_id.to_string(),
                            target_id: tgt.id.clone(),
                            edge_type: EdgeType::Imports,
                            properties: props,
                        });
                        edges.push((tgt.id.clone(), EdgeType::Imports));
                    }
                }
            }
        }

        // Type reference edges
        for type_name in &entity.type_refs {
            let target = self.find_target_node(type_name, file_path, EntityType::Class);
            let confidence = self.last_confidence;
            if let Some(ref tgt) = target {
                if tgt.id != source_id
                    && !self.edge_exists(source_id, &tgt.id, EdgeType::UsesType)
                {
                    self.graph.add_edge(GraphEdge {
                        source_id: source_id.to_string(),
                        target_id: tgt.id.clone(),
                        edge_type: EdgeType::UsesType,
                        properties: Self::confidence_props(confidence),
                    });
                    edges.push((tgt.id.clone(), EdgeType::UsesType));
                }
            }
        }

        // Decorator edges
        for dec_name in &entity.decorators {
            let mut target =
                self.find_target_node(dec_name, file_path, EntityType::Function);
            let mut confidence = self.last_confidence;
            if target.is_none() {
                target = self.find_target_node_inner(dec_name, file_path, EntityType::Class, false);
                confidence = self.last_confidence;
            }
            if let Some(ref tgt) = target {
                if tgt.id != source_id
                    && !self.edge_exists(source_id, &tgt.id, EdgeType::DecoratedBy)
                {
                    self.graph.add_edge(GraphEdge {
                        source_id: source_id.to_string(),
                        target_id: tgt.id.clone(),
                        edge_type: EdgeType::DecoratedBy,
                        properties: Self::confidence_props(confidence),
                    });
                    edges.push((tgt.id.clone(), EdgeType::DecoratedBy));
                }
            }
        }

        edges
    }

    /// Two-pass edge resolution: prefer cross-file matches.
    ///
    /// Uses count_attempt=false because the first pass already counted each
    /// call in total_attempted/external_skipped.  This pass only adds to
    /// 'resolved' when it finds a target the first pass missed.
    fn resolve_pending_edges(
        &mut self,
        entity: &ASTEntity,
        source_id: &str,
        file_path: &str,
    ) {
        // Resolve inherits edges
        for base_name in &entity.inherits {
            let target = self.find_target_node_inner(base_name, file_path, EntityType::Class, false);
            let confidence = self.last_confidence;
            if let Some(ref tgt) = target {
                if tgt.id != source_id
                    && !self.edge_exists(source_id, &tgt.id, EdgeType::Inherits)
                {
                    self.graph.add_edge(GraphEdge {
                        source_id: source_id.to_string(),
                        target_id: tgt.id.clone(),
                        edge_type: EdgeType::Inherits,
                        properties: Self::confidence_props(confidence),
                    });
                }
            }
        }

        // Resolve calls edges
        for called_name in &entity.calls {
            let mut target =
                self.find_target_node_inner(called_name, file_path, EntityType::Function, false);
            let mut confidence = self.last_confidence;
            if target.is_none() {
                target = self.find_target_node_inner(called_name, file_path, EntityType::Class, false);
                confidence = self.last_confidence;
            }
            if let Some(ref tgt) = target {
                if tgt.id != source_id
                    && !self.edge_exists(source_id, &tgt.id, EdgeType::Calls)
                {
                    self.graph.add_edge(GraphEdge {
                        source_id: source_id.to_string(),
                        target_id: tgt.id.clone(),
                        edge_type: EdgeType::Calls,
                        properties: Self::confidence_props(confidence),
                    });
                }
            }
        }

        // Resolve import edges
        if entity.entity_type == EntityType::Import {
            for (module, imported_name) in &entity.imports {
                if imported_name == "*" {
                    self.expand_star_import(source_id, file_path, module);
                    continue;
                }
                let target =
                    self.find_import_target(imported_name, file_path, module);
                if let Some(ref tgt) = target {
                    if tgt.id != source_id
                        && !self.edge_exists(source_id, &tgt.id, EdgeType::Imports)
                    {
                        let mut props = HashMap::new();
                        props.insert(
                            "module".to_string(),
                            serde_json::Value::String(module.clone()),
                        );
                        props.insert(
                            "name".to_string(),
                            serde_json::Value::String(imported_name.clone()),
                        );
                        props.insert(
                            "confidence".to_string(),
                            serde_json::Value::String("high".to_string()),
                        );
                        self.graph.add_edge(GraphEdge {
                            source_id: source_id.to_string(),
                            target_id: tgt.id.clone(),
                            edge_type: EdgeType::Imports,
                            properties: props,
                        });
                    }
                }
            }
        }

        // Reverse import resolution: if this is a definition, link import nodes to it
        if matches!(
            entity.entity_type,
            EntityType::Function | EntityType::Class | EntityType::Variable
        ) {
            let import_links =
                self.find_reverse_import_links(&entity.name, file_path, source_id);
            for (src_id, tgt_id) in import_links {
                self.graph.add_edge(GraphEdge {
                    source_id: src_id,
                    target_id: tgt_id,
                    edge_type: EdgeType::Imports,
                    properties: Self::confidence_props(Confidence::High),
                });
            }
        }

        // Resolve type reference edges
        for type_name in &entity.type_refs {
            let target = self.find_target_node_inner(type_name, file_path, EntityType::Class, false);
            let confidence = self.last_confidence;
            if let Some(ref tgt) = target {
                if tgt.id != source_id
                    && !self.edge_exists(source_id, &tgt.id, EdgeType::UsesType)
                {
                    self.graph.add_edge(GraphEdge {
                        source_id: source_id.to_string(),
                        target_id: tgt.id.clone(),
                        edge_type: EdgeType::UsesType,
                        properties: Self::confidence_props(confidence),
                    });
                }
            }
        }

        // Resolve decorator edges
        for dec_name in &entity.decorators {
            let mut target =
                self.find_target_node_inner(dec_name, file_path, EntityType::Function, false);
            let mut confidence = self.last_confidence;
            if target.is_none() {
                target = self.find_target_node_inner(dec_name, file_path, EntityType::Class, false);
                confidence = self.last_confidence;
            }
            if let Some(ref tgt) = target {
                if tgt.id != source_id
                    && !self.edge_exists(source_id, &tgt.id, EdgeType::DecoratedBy)
                {
                    self.graph.add_edge(GraphEdge {
                        source_id: source_id.to_string(),
                        target_id: tgt.id.clone(),
                        edge_type: EdgeType::DecoratedBy,
                        properties: Self::confidence_props(confidence),
                    });
                }
            }
        }
    }

    /// Expand `from module import *` into individual import edges.
    fn expand_star_import(
        &mut self,
        source_id: &str,
        _file_path: &str,
        module: &str,
    ) -> Vec<(String, EdgeType)> {
        let mut edges: Vec<(String, EdgeType)> = Vec::new();
        let target_file = match self.module_file_index.get(module) {
            Some(f) => f.clone(),
            None => return edges,
        };

        let export_names = self.get_module_exports(&target_file);
        for name in export_names {
            // Find the definition node in the target file
            let target_id = {
                let mut found = None;
                for node in self.graph.get_all_nodes() {
                    if node.name == name
                        && matches!(
                            node.node_type,
                            EntityType::Function | EntityType::Class | EntityType::Variable
                        )
                        && node.file_path == target_file
                    {
                        found = Some(node.id.clone());
                        break;
                    }
                }
                found
            };
            if let Some(tgt_id) = target_id {
                if !self.edge_exists(source_id, &tgt_id, EdgeType::Imports) {
                    let mut props = HashMap::new();
                    props.insert(
                        "module".to_string(),
                        serde_json::Value::String(module.to_string()),
                    );
                    props.insert(
                        "name".to_string(),
                        serde_json::Value::String(name),
                    );
                    props.insert(
                        "confidence".to_string(),
                        serde_json::Value::String("medium".to_string()),
                    );
                    props.insert(
                        "via_star".to_string(),
                        serde_json::Value::Bool(true),
                    );
                    self.graph.add_edge(GraphEdge {
                        source_id: source_id.to_string(),
                        target_id: tgt_id.clone(),
                        edge_type: EdgeType::Imports,
                        properties: props,
                    });
                    edges.push((tgt_id, EdgeType::Imports));
                }
            }
        }
        edges
    }

    /// Follow a chain of import nodes to find the actual definition.
    fn follow_import_chain(&self, import_node_id: &str, max_hops: usize) -> Option<GraphNode> {
        let mut visited: HashSet<String> = HashSet::new();
        visited.insert(import_node_id.to_string());
        let mut current_id = import_node_id.to_string();

        for _ in 0..max_hops {
            let mut found_next = false;
            for edge in self.graph.get_outgoing_edges(&current_id) {
                if edge.edge_type == EdgeType::Imports {
                    if let Some(target) = self.graph.get_node(&edge.target_id) {
                        if matches!(
                            target.node_type,
                            EntityType::Function | EntityType::Class | EntityType::Variable
                        ) {
                            return Some(target.clone());
                        }
                        if target.node_type == EntityType::Import
                            && !visited.contains(&target.id)
                        {
                            visited.insert(target.id.clone());
                            current_id = target.id.clone();
                            found_next = true;
                            break;
                        }
                    }
                }
            }
            if !found_next {
                break;
            }
        }
        None
    }

    /// Find the definition node that an import refers to.
    fn find_import_target(
        &self,
        name: &str,
        current_file: &str,
        module: &str,
    ) -> Option<GraphNode> {
        // Strategy 1: Use module path to find the exact target file
        if !module.is_empty() {
            if let Some(target_file) = self.module_file_index.get(module) {
                let target_file = target_file.clone();
                // Try definition node
                for node in self.graph.get_all_nodes() {
                    if node.name == name
                        && matches!(
                            node.node_type,
                            EntityType::Function | EntityType::Class | EntityType::Variable
                        )
                        && node.file_path == target_file
                    {
                        return Some(node.clone());
                    }
                }
                // Try import node and follow chain
                for node in self.graph.get_all_nodes() {
                    if node.name == name
                        && node.node_type == EntityType::Import
                        && node.file_path == target_file
                    {
                        if let Some(definition) = self.follow_import_chain(&node.id, 5) {
                            return Some(definition);
                        }
                    }
                }
            }
        }

        // Strategy 2: Fallback — prefer cross-file, then same-file
        let mut cross_file: Option<GraphNode> = None;
        let mut same_file: Option<GraphNode> = None;

        for node in self.graph.get_all_nodes() {
            if node.name == name
                && matches!(
                    node.node_type,
                    EntityType::Function | EntityType::Class | EntityType::Variable
                )
            {
                if node.file_path != current_file {
                    if cross_file.is_none() {
                        cross_file = Some(node.clone());
                    }
                } else {
                    same_file = Some(node.clone());
                }
            }
        }

        if cross_file.is_some() {
            return cross_file;
        }
        if same_file.is_some() {
            return same_file;
        }

        // Strategy 3: Follow re-export chains from cross-file import nodes
        for node in self.graph.get_all_nodes() {
            if node.name == name
                && node.node_type == EntityType::Import
                && node.file_path != current_file
            {
                if let Some(definition) = self.follow_import_chain(&node.id, 5) {
                    return Some(definition);
                }
            }
        }

        None
    }

    /// Get set of file paths that this file imports from via import edges.
    fn get_imported_file_paths(&self, file_path: &str) -> HashSet<String> {
        let mut result: HashSet<String> = HashSet::new();
        let nodes = self.graph.get_nodes_by_file(file_path);
        for node in nodes {
            if node.node_type == EntityType::Import {
                for edge in self.graph.get_outgoing_edges(&node.id) {
                    if edge.edge_type == EdgeType::Imports {
                        if let Some(target) = self.graph.get_node(&edge.target_id) {
                            result.insert(target.file_path.clone());
                        }
                    }
                }
            }
        }
        result
    }

    /// Resolve an import receiver name to its source file.
    fn resolve_receiver_to_file(
        &self,
        receiver: &str,
        current_file: &str,
    ) -> Option<String> {
        let nodes = self.graph.get_nodes_by_file(current_file);
        for node in nodes {
            if node.node_type == EntityType::Import && node.name == receiver {
                // Follow import edge to find target file
                for edge in self.graph.get_outgoing_edges(&node.id) {
                    if edge.edge_type == EdgeType::Imports {
                        if let Some(target) = self.graph.get_node(&edge.target_id) {
                            return Some(target.file_path.clone());
                        }
                    }
                }
                // No edge yet — try module index from import metadata
                if let Some(imports) = node.properties.get("imports") {
                    if let Some(arr) = imports.as_array() {
                        for pair in arr {
                            if let Some(pair_arr) = pair.as_array() {
                                if pair_arr.len() == 2 {
                                    if let Some(module) = pair_arr[0].as_str() {
                                        if !module.is_empty() {
                                            if let Some(fp) =
                                                self.module_file_index.get(module)
                                            {
                                                return Some(fp.clone());
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        // Try module-to-file index directly
        self.module_file_index.get(receiver).cloned()
    }

    /// Check if a name refers to an external/builtin symbol that cannot be in the graph.
    fn is_external_name(&self, name: &str, current_file: &str) -> bool {
        // Python builtins
        if BUILTINS.contains(name) {
            return true;
        }

        // Determine file extension
        let ext = current_file
            .rsplit_once('.')
            .map(|(_, e)| e)
            .unwrap_or("");

        // Qualified name checks
        if let Some((receiver, _method)) = name.split_once('.') {
            // Receiver is a builtin type (e.g. Path.open, Enum.value, Dict.get)
            if BUILTINS.contains(receiver) {
                return true;
            }

            // Python stdlib or known external package
            if STDLIB_MODULES.contains(receiver) || KNOWN_EXTERNAL_PACKAGES.contains(receiver) {
                return true;
            }

            // Node.js stdlib modules
            if matches!(ext, "ts" | "tsx" | "js" | "jsx" | "mjs" | "cjs") {
                if NODE_STDLIB_MODULES.contains(receiver) {
                    return true;
                }
            }

            // Rust crates
            if ext == "rs" && KNOWN_RUST_CRATES.contains(receiver) {
                return true;
            }

            // Java external packages
            if ext == "java" {
                for prefix in JAVA_EXTERNAL_PREFIXES {
                    if name.starts_with(prefix) {
                        return true;
                    }
                }
            }

            // Unresolvable receiver heuristic: lowercase receiver with no match
            // in module_file_index and no match as a class in the graph
            if !receiver.is_empty()
                && receiver.starts_with(|c: char| c.is_lowercase())
            {
                if !self.module_file_index.contains_key(receiver) {
                    let has_class = self
                        .graph
                        .get_node_ids_by_name(receiver)
                        .map(|ids| {
                            ids.iter().any(|id| {
                                self.graph
                                    .get_node(id)
                                    .map(|n| n.node_type == EntityType::Class)
                                    .unwrap_or(false)
                            })
                        })
                        .unwrap_or(false);
                    if !has_class {
                        return true;
                    }
                }
            }

            // Inherited framework method heuristic: Class.common_method where the
            // scoped name is NOT defined in the graph (e.g. Pydantic model_dump)
            if COMMON_ATTR_METHODS.contains(_method) {
                let scoped_exists = self
                    .graph
                    .get_node_ids_by_name(name)
                    .map(|ids| !ids.is_empty())
                    .unwrap_or(false);
                if !scoped_exists {
                    return true;
                }
            }
        }

        false
    }

    /// Find a target node by name with import-context disambiguation.
    ///
    /// PERF NOTE: Several methods in the resolution pipeline (find_target_node,
    /// find_import_target, find_reverse_import_links, find_in_class_file,
    /// find_in_parent_classes, index_suffix_fallback, expand_star_import)
    /// call get_all_nodes() which does O(N) full-graph scans. For K entities
    /// in an N-node graph this creates O(K * R * N) work per change. A future
    /// optimization would use secondary indexes (e.g., nodes_by_name +
    /// nodes_by_file) to avoid the full scans.
    ///
    /// 8-tier priority:
    /// 1. Qualified name resolution (receiver → file → method in file)
    /// 2. Exact match from imported file
    /// 3. Exact match cross-file
    /// 4. Exact match same-file
    /// 5. Suffix match (.name) from imported file
    /// 6. Suffix match cross-file
    /// 7. Suffix match same-file
    /// 8. Fallback get_node_by_name
    ///
    /// When `count_attempt` is false, does not increment `total_attempted`
    /// (used for function→class fallback to avoid double-counting).
    fn find_target_node(
        &mut self,
        name: &str,
        current_file: &str,
        expected_type: EntityType,
    ) -> Option<GraphNode> {
        self.find_target_node_inner(name, current_file, expected_type, true)
    }

    fn find_target_node_inner(
        &mut self,
        name: &str,
        current_file: &str,
        expected_type: EntityType,
        count_attempt: bool,
    ) -> Option<GraphNode> {
        self.last_confidence = Confidence::None;

        // External detection: skip names that can't be in the graph
        if self.is_external_name(name, current_file) {
            if count_attempt {
                self.resolution_stats.external_skipped += 1;
            }
            return None;
        }

        if count_attempt {
            self.resolution_stats.total_attempted += 1;
        }

        // Qualified name resolution: "receiver.method"
        if name.contains('.') {
            if let Some((receiver, method)) = name.split_once('.') {
                // Class-name qualified: find class node directly
                if !receiver.is_empty()
                    && receiver.starts_with(|c: char| c.is_uppercase())
                    && !BUILTINS.contains(receiver)
                {
                    if let Some(result) = self.find_in_class_file(
                        receiver, method, name, expected_type, current_file,
                    ) {
                        return Some(result);
                    }
                }

                // Import-based resolution: resolve receiver as module/import
                if !BUILTINS.contains(receiver) {
                    let receiver_file =
                        self.resolve_receiver_to_file(receiver, current_file);
                    if let Some(ref rf) = receiver_file {
                        for node in self.graph.get_all_nodes() {
                            if node.node_type == expected_type
                                && node.file_path == *rf
                                && (node.name == method
                                    || node.name == name
                                    || node.name.ends_with(&format!(".{}", method)))
                            {
                                self.last_confidence = Confidence::High;
                                self.resolution_stats.resolved += 1;
                                if is_test_file(&node.file_path) {
                                    self.resolution_stats.to_test_file += 1;
                                }
                                return Some(node.clone());
                            }
                        }
                    }
                }
            }
        }

        let imported_files = self.get_imported_file_paths(current_file);
        let caller_is_test = is_test_file(current_file);
        let suffix = format!(".{}", name);

        let mut cross_file_imported: Option<GraphNode> = None;
        let mut cross_file_any: Option<GraphNode> = None;
        let mut cross_file_any_score: i32 = -1;
        let mut same_file: Option<GraphNode> = None;

        let mut suffix_cross_imported: Option<GraphNode> = None;
        let mut suffix_cross_any: Option<GraphNode> = None;
        let mut suffix_cross_any_score: i32 = -1;
        let mut suffix_same_file: Option<GraphNode> = None;

        let mut candidate_count = 0;

        for node in self.graph.get_all_nodes() {
            if node.node_type != expected_type {
                continue;
            }

            let test_penalty = !caller_is_test && is_test_file(&node.file_path);

            if node.name == name {
                candidate_count += 1;
                if node.file_path == current_file {
                    same_file = Some(node.clone());
                } else if imported_files.contains(&node.file_path) {
                    cross_file_imported = Some(node.clone());
                } else {
                    let mut score = path_similarity(current_file, &node.file_path);
                    if test_penalty {
                        score -= 1000;
                    }
                    if score > cross_file_any_score {
                        cross_file_any = Some(node.clone());
                        cross_file_any_score = score;
                    }
                }
            } else if node.name.ends_with(&suffix) {
                candidate_count += 1;
                if node.file_path == current_file {
                    suffix_same_file = Some(node.clone());
                } else if imported_files.contains(&node.file_path) {
                    suffix_cross_imported = Some(node.clone());
                } else {
                    let mut score = path_similarity(current_file, &node.file_path);
                    if test_penalty {
                        score -= 1000;
                    }
                    if score > suffix_cross_any_score {
                        suffix_cross_any = Some(node.clone());
                        suffix_cross_any_score = score;
                    }
                }
            }
        }

        if candidate_count > 1 {
            self.resolution_stats.ambiguous += 1;
        }

        let result = if cross_file_imported.is_some() {
            self.last_confidence = Confidence::High;
            cross_file_imported
        } else if cross_file_any.is_some() {
            self.last_confidence = Confidence::Medium;
            cross_file_any
        } else if same_file.is_some() {
            self.last_confidence = Confidence::Medium;
            same_file
        } else if suffix_cross_imported.is_some() {
            self.last_confidence = Confidence::Medium;
            suffix_cross_imported
        } else if suffix_cross_any.is_some() {
            self.last_confidence = Confidence::Low;
            suffix_cross_any
        } else if suffix_same_file.is_some() {
            self.last_confidence = Confidence::Low;
            suffix_same_file
        } else {
            None
        };

        if let Some(ref r) = result {
            self.resolution_stats.resolved += 1;
            if is_test_file(&r.file_path) {
                self.resolution_stats.to_test_file += 1;
            }
            return result;
        }

        // Inheritance chain traversal
        if name.contains('.') && expected_type == EntityType::Function {
            if let Some(inherited) = self.find_in_parent_classes(name) {
                self.last_confidence = Confidence::Low;
                self.resolution_stats.resolved += 1;
                if is_test_file(&inherited.file_path) {
                    self.resolution_stats.to_test_file += 1;
                }
                return Some(inherited);
            }
        }

        // Index-based suffix fallback for bare names
        if !name.contains('.') && expected_type == EntityType::Function {
            if let Some(fallback) =
                self.index_suffix_fallback(name, current_file, caller_is_test, &imported_files)
            {
                return Some(fallback);
            }
        }

        // Final fallback: get_node_by_name, prefer non-test nodes
        if let Some(node_ids) = self.graph.get_node_ids_by_name(name) {
            let mut best: Option<GraphNode> = None;
            for nid in node_ids {
                if let Some(node) = self.graph.get_node(nid) {
                    if !caller_is_test && is_test_file(&node.file_path) {
                        if best.is_none() {
                            best = Some(node.clone());
                        }
                    } else {
                        self.last_confidence = Confidence::Low;
                        self.resolution_stats.resolved += 1;
                        if is_test_file(&node.file_path) {
                            self.resolution_stats.to_test_file += 1;
                        }
                        return Some(node.clone());
                    }
                }
            }
            if best.is_some() {
                self.last_confidence = Confidence::Low;
                self.resolution_stats.resolved += 1;
                self.resolution_stats.to_test_file += 1;
            }
            return best;
        }

        None
    }

    /// Find a method in the file where a class is defined.
    fn find_in_class_file(
        &mut self,
        class_name: &str,
        method: &str,
        full_name: &str,
        expected_type: EntityType,
        _current_file: &str,
    ) -> Option<GraphNode> {
        let class_ids: Vec<String> = self
            .graph
            .get_node_ids_by_name(class_name)
            .map(|s| s.iter().cloned().collect())
            .unwrap_or_default();

        for cid in &class_ids {
            if let Some(cnode) = self.graph.get_node(cid) {
                if cnode.node_type == EntityType::Class {
                    let class_file = cnode.file_path.clone();
                    for node in self.graph.get_all_nodes() {
                        if node.node_type == expected_type
                            && node.file_path == class_file
                            && (node.name == full_name
                                || node.name == method
                                || node.name.ends_with(&format!(".{}", method)))
                        {
                            self.last_confidence = Confidence::High;
                            self.resolution_stats.resolved += 1;
                            if is_test_file(&node.file_path) {
                                self.resolution_stats.to_test_file += 1;
                            }
                            return Some(node.clone());
                        }
                    }
                }
            }
        }
        None
    }

    /// Walk inheritance chain to find a method defined in a parent class.
    fn find_in_parent_classes(&self, qualified_name: &str) -> Option<GraphNode> {
        let (class_name, method) = qualified_name.rsplit_once('.')?;

        // Find the class node
        for node in self.graph.get_all_nodes() {
            if node.node_type == EntityType::Class && node.name == class_name {
                // BFS up inheritance chain (max 5 levels)
                let mut visited: HashSet<String> = HashSet::new();
                visited.insert(node.id.clone());
                let mut queue = vec![node.id.clone()];

                for _ in 0..5 {
                    if queue.is_empty() {
                        break;
                    }
                    let mut next_queue = Vec::new();
                    for nid in &queue {
                        for edge in self.graph.get_outgoing_edges(nid) {
                            if edge.edge_type == EdgeType::Inherits
                                && !visited.contains(&edge.target_id)
                            {
                                visited.insert(edge.target_id.clone());
                                if let Some(parent) = self.graph.get_node(&edge.target_id) {
                                    next_queue.push(edge.target_id.clone());
                                    let target_name = format!("{}.{}", parent.name, method);
                                    for fn_node in self.graph.get_all_nodes() {
                                        if fn_node.node_type == EntityType::Function
                                            && fn_node.name == target_name
                                        {
                                            return Some(fn_node.clone());
                                        }
                                    }
                                }
                            }
                        }
                    }
                    queue = next_queue;
                }
            }
        }
        None
    }

    /// Index-based suffix fallback for bare function names.
    fn index_suffix_fallback(
        &mut self,
        name: &str,
        current_file: &str,
        caller_is_test: bool,
        imported_files: &HashSet<String>,
    ) -> Option<GraphNode> {
        let suffix_target = format!(".{}", name);
        let mut candidates: Vec<GraphNode> = Vec::new();

        for node in self.graph.get_all_nodes() {
            if node.name.ends_with(&suffix_target)
                && node.node_type == EntityType::Function
                && (caller_is_test || !is_test_file(&node.file_path))
            {
                candidates.push(node.clone());
            }
        }

        if candidates.len() == 1 {
            self.last_confidence = Confidence::Low;
            self.resolution_stats.resolved += 1;
            if is_test_file(&candidates[0].file_path) {
                self.resolution_stats.to_test_file += 1;
            }
            return Some(candidates.remove(0));
        } else if !candidates.is_empty() {
            // Prefer imported file
            for c in &candidates {
                if imported_files.contains(&c.file_path) {
                    self.last_confidence = Confidence::Low;
                    self.resolution_stats.resolved += 1;
                    if is_test_file(&c.file_path) {
                        self.resolution_stats.to_test_file += 1;
                    }
                    return Some(c.clone());
                }
            }
            // Best path similarity
            let best = candidates
                .iter()
                .max_by_key(|c| path_similarity(current_file, &c.file_path))
                .unwrap()
                .clone();
            self.last_confidence = Confidence::Low;
            self.resolution_stats.resolved += 1;
            if is_test_file(&best.file_path) {
                self.resolution_stats.to_test_file += 1;
            }
            return Some(best);
        }

        None
    }

    /// Check if an edge already exists.
    fn edge_exists(&self, source_id: &str, target_id: &str, edge_type: EdgeType) -> bool {
        for edge in self.graph.get_outgoing_edges(source_id) {
            if edge.target_id == target_id && edge.edge_type == edge_type {
                return true;
            }
        }
        false
    }

    fn confidence_props(confidence: Confidence) -> HashMap<String, serde_json::Value> {
        let mut props = HashMap::new();
        props.insert(
            "confidence".to_string(),
            serde_json::Value::String(confidence.as_str().to_string()),
        );
        props
    }

    /// Evict file cache entries if over limit, using random selection
    /// to avoid bias toward any particular file path prefix.
    fn evict_file_cache(&mut self) {
        if self.file_contents.len() > MAX_FILE_CONTENTS {
            let excess = self.file_contents.len() - MAX_FILE_CONTENTS;
            // Use a simple hash-based pseudo-random selection to pick eviction
            // candidates without pulling in a full RNG dependency.
            let mut keys: Vec<String> = self.file_contents.keys().cloned().collect();
            // Shuffle using a deterministic-per-call but non-alphabetical ordering
            // based on hashing each key with the current cache size as a seed.
            let seed = self.file_contents.len() as u64;
            keys.sort_by(|a, b| {
                use std::hash::{Hash, Hasher};
                let hash_key = |k: &str| -> u64 {
                    let mut hasher = std::collections::hash_map::DefaultHasher::new();
                    seed.hash(&mut hasher);
                    k.hash(&mut hasher);
                    hasher.finish()
                };
                hash_key(a).cmp(&hash_key(b))
            });
            for k in keys.into_iter().take(excess) {
                self.file_contents.remove(&k);
            }
        }
    }

    /// Update the dependency index for a file.
    fn update_dependency_index(&mut self, file_path: &str) {
        // Remove stale entries for this file before adding new ones,
        // similar to what remove_file does.
        self.dependency_index.retain(|_, files| {
            files.remove(file_path);
            !files.is_empty()
        });

        let nodes = self.graph.get_nodes_by_file(file_path);
        for node in nodes {
            if let Some(calls) = node.properties.get("calls") {
                if let Some(arr) = calls.as_array() {
                    for called in arr {
                        if let Some(called_name) = called.as_str() {
                            if !BUILTINS.contains(called_name)
                                && !COMMON_ATTR_METHODS.contains(called_name)
                            {
                                self.dependency_index
                                    .entry(called_name.to_string())
                                    .or_default()
                                    .insert(file_path.to_string());
                            }
                        }
                    }
                }
            }
        }
    }

    /// Register file path as module path with all suffix variants.
    fn update_module_file_index(&mut self, file_path: &str) {
        let mut module_path = file_path.replace(['/', '\\'], ".");
        for ext in SUPPORTED_EXTENSIONS.iter() {
            if module_path.ends_with(ext) {
                module_path = module_path[..module_path.len() - ext.len()].to_string();
                break;
            }
        }
        let module_path = module_path.trim_start_matches('.').to_string();
        if module_path.is_empty() {
            return;
        }
        let parts: Vec<&str> = module_path.split('.').collect();
        for i in 0..parts.len() {
            let suffix: String = parts[i..].join(".");
            if let Some(existing) = self.module_file_index.get(&suffix) {
                if existing != file_path {
                    self.module_file_collisions.insert(suffix.clone());
                    // Remove the ambiguous suffix so resolution falls through
                    // to longer, unambiguous suffixes.
                    self.module_file_index.remove(&suffix);
                }
            } else if !self.module_file_collisions.contains(&suffix) {
                self.module_file_index
                    .insert(suffix, file_path.to_string());
            }
        }
    }

    /// Find files affected by a change using BFS.
    ///
    /// Phase 1: Direct dependency index lookup (uses `changed_entity_name`)
    /// Phase 2: Cross-file edges pointing TO ALL entities in the changed file
    ///          (intentionally ignores `changed_entity_name` -- scanning all
    ///          entities in the file captures transitive dependents that would
    ///          be missed by filtering to the single changed entity)
    /// Phase 3: Transitive BFS following graph edges (capped at max_depth,
    ///          also intentionally scans all entities per file for completeness)
    pub fn get_affected_files(
        &self,
        changed_file: &str,
        changed_entity_name: &str,
        max_depth: u32,
    ) -> Vec<String> {
        let mut affected: HashSet<String> = HashSet::new();
        let mut queue: VecDeque<(String, u32)> = VecDeque::new();

        // Phase 1: Direct dependencies from index
        if let Some(direct) = self.dependency_index.get(changed_entity_name) {
            for f in direct {
                if f != changed_file {
                    affected.insert(f.clone());
                    queue.push_back((f.clone(), 1));
                }
            }
        }

        // Phase 2: Cross-file edges pointing TO entities in the changed file
        let changed_nodes = self.graph.get_nodes_by_file(changed_file);
        for node in changed_nodes {
            for edge in self.graph.get_incoming_edges(&node.id) {
                if let Some(source_node) = self.graph.get_node(&edge.source_id) {
                    if source_node.file_path != changed_file
                        && !affected.contains(&source_node.file_path)
                    {
                        affected.insert(source_node.file_path.clone());
                        queue.push_back((source_node.file_path.clone(), 1));
                    }
                }
            }
        }

        // Phase 3: Transitive BFS following INCOMING edges
        let mut visited: HashSet<String> = affected.clone();
        while let Some((current_file, depth)) = queue.pop_front() {
            if depth >= max_depth {
                continue;
            }
            let file_nodes = self.graph.get_nodes_by_file(&current_file);
            for node in file_nodes {
                for edge in self.graph.get_incoming_edges(&node.id) {
                    if matches!(
                        edge.edge_type,
                        EdgeType::Calls | EdgeType::Imports | EdgeType::Inherits
                    ) {
                        if let Some(source_node) = self.graph.get_node(&edge.source_id) {
                            if source_node.file_path != changed_file
                                && !visited.contains(&source_node.file_path)
                            {
                                visited.insert(source_node.file_path.clone());
                                affected.insert(source_node.file_path.clone());
                                queue.push_back((source_node.file_path.clone(), depth + 1));
                            }
                        }
                    }
                }
            }
        }

        affected.into_iter().collect()
    }

    /// Find affected files with direct vs transitive grouping.
    ///
    /// Phase 1+2 results → "direct", Phase 3 results → "transitive".
    /// Matches Python's `get_affected_files_structured()`.
    pub fn get_affected_files_structured(
        &self,
        changed_file: &str,
        changed_entity_name: &str,
        max_depth: u32,
    ) -> (Vec<String>, Vec<String>) {
        let mut direct: HashSet<String> = HashSet::new();
        let mut queue: VecDeque<(String, u32)> = VecDeque::new();

        // Phase 1: Direct dependencies from index
        if let Some(deps) = self.dependency_index.get(changed_entity_name) {
            for f in deps {
                if f != changed_file {
                    direct.insert(f.clone());
                    queue.push_back((f.clone(), 1));
                }
            }
        }

        // Phase 2: Cross-file edges pointing TO entities in the changed file
        let changed_nodes = self.graph.get_nodes_by_file(changed_file);
        for node in changed_nodes {
            for edge in self.graph.get_incoming_edges(&node.id) {
                if let Some(source_node) = self.graph.get_node(&edge.source_id) {
                    if source_node.file_path != changed_file
                        && !direct.contains(&source_node.file_path)
                    {
                        direct.insert(source_node.file_path.clone());
                        queue.push_back((source_node.file_path.clone(), 1));
                    }
                }
            }
        }

        // Phase 3: Transitive BFS following INCOMING edges
        let mut visited: HashSet<String> = direct.clone();
        let mut transitive: HashSet<String> = HashSet::new();
        while let Some((current_file, depth)) = queue.pop_front() {
            if depth >= max_depth {
                continue;
            }
            let file_nodes = self.graph.get_nodes_by_file(&current_file);
            for node in file_nodes {
                for edge in self.graph.get_incoming_edges(&node.id) {
                    if matches!(
                        edge.edge_type,
                        EdgeType::Calls | EdgeType::Imports | EdgeType::Inherits
                    ) {
                        if let Some(source_node) = self.graph.get_node(&edge.source_id) {
                            if source_node.file_path != changed_file
                                && !visited.contains(&source_node.file_path)
                            {
                                visited.insert(source_node.file_path.clone());
                                transitive.insert(source_node.file_path.clone());
                                queue.push_back((source_node.file_path.clone(), depth + 1));
                            }
                        }
                    }
                }
            }
        }

        (direct.into_iter().collect(), transitive.into_iter().collect())
    }

    /// Remove all nodes and edges for a file.
    pub fn remove_file(&mut self, file_path: &str) -> Vec<GraphOperation> {
        let mut operations: Vec<GraphOperation> = Vec::new();
        let nodes: Vec<GraphNode> = self
            .graph
            .get_nodes_by_file(file_path)
            .into_iter()
            .cloned()
            .collect();

        for node in &nodes {
            self.graph.remove_node(&node.id);
            let mut props = HashMap::new();
            props.insert(
                "name".to_string(),
                serde_json::Value::String(node.name.clone()),
            );
            operations.push(GraphOperation {
                op_type: crate::models::OpType::RemoveNode,
                node_id: node.id.clone(),
                node_type: node.node_type,
                properties: props,
                edges: Vec::new(),
            });
        }

        // Clean bridge caches
        self.file_contents.remove(file_path);
        self.tracked_files.remove(file_path);

        // Clean dependency index entries referencing this file
        self.dependency_index.retain(|_, files| {
            files.remove(file_path);
            !files.is_empty()
        });

        // Clean module_file_index entries pointing to this file
        let keys_to_remove: Vec<String> = self
            .module_file_index
            .iter()
            .filter(|(_, v)| *v == file_path)
            .map(|(k, _)| k.clone())
            .collect();
        for key in keys_to_remove {
            self.module_file_index.remove(&key);
            self.module_file_collisions.remove(&key);
        }

        operations
    }

    /// Get module exports: __all__ if defined, else all top-level names.
    pub fn get_module_exports(&self, file_path: &str) -> Vec<String> {
        let nodes = self.graph.get_nodes_by_file(file_path);

        // Check for __all__
        for node in &nodes {
            if node.name == "__all__" && node.node_type == EntityType::Variable {
                if let Some(uses) = node.properties.get("uses") {
                    if let Some(arr) = uses.as_array() {
                        return arr
                            .iter()
                            .filter_map(|v| v.as_str().map(String::from))
                            .collect();
                    }
                }
            }
        }

        // Fallback: all top-level names (no dot = not nested)
        nodes
            .iter()
            .filter(|n| {
                matches!(
                    n.node_type,
                    EntityType::Function | EntityType::Class | EntityType::Variable
                ) && !n.name.contains('.')
                    && n.name != "__all__"
            })
            .map(|n| n.name.clone())
            .collect()
    }

    /// Check for new circular dependencies involving the changed file.
    pub fn check_new_cycles(&self, file_path: &str) -> Vec<Vec<String>> {
        let all_cycles = self.graph.find_cycles(true);
        all_cycles
            .into_iter()
            .filter(|c| c.contains(&file_path.to_string()))
            .collect()
    }

    /// Check for dead code in the changed file only.
    pub fn check_new_dead_code(&self, file_path: &str) -> Vec<GraphNode> {
        let all_dead = self.graph.find_dead_code(None, None, true, true);
        all_dead
            .into_iter()
            .filter(|n| n.file_path == file_path)
            .cloned()
            .collect()
    }

    /// Deep copy the bridge.
    pub fn snapshot(&self) -> DeltaGraphBridge {
        DeltaGraphBridge {
            graph: self.graph.snapshot(),
            file_contents: self.file_contents.clone(),
            tracked_files: self.tracked_files.clone(),
            dependency_index: self.dependency_index.clone(),
            module_file_index: self.module_file_index.clone(),
            module_file_collisions: self.module_file_collisions.clone(),
            last_confidence: self.last_confidence,
            resolution_stats: self.resolution_stats.clone(),
            extractor: None, // Extractor is not cloneable; must be re-provided via set_extractor()
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A simple test extractor that recognizes function and class patterns.
    struct TestExtractor;

    impl CodeExtractor for TestExtractor {
        fn extract(&self, source: &str, _file_path: &str) -> Vec<ASTEntity> {
            use sha2::{Digest, Sha256};
            let mut entities = Vec::new();
            let lines: Vec<&str> = source.lines().collect();
            for (i, line) in lines.iter().enumerate() {
                let trimmed = line.trim();
                if trimmed.starts_with("def ") {
                    let name = trimmed["def ".len()..]
                        .split('(')
                        .next()
                        .unwrap_or("")
                        .trim()
                        .to_string();
                    if !name.is_empty() {
                        // Collect body lines until next def/class or end
                        let mut body_end = lines.len();
                        for j in (i + 1)..lines.len() {
                            let t = lines[j].trim();
                            if t.starts_with("def ") || t.starts_with("class ") {
                                body_end = j;
                                break;
                            }
                        }
                        let body = lines[i..body_end].join("\n");
                        let sig_hash = hex::encode(&Sha256::digest(body.as_bytes())[..6]);
                        let mut e = ASTEntity::new(
                            EntityType::Function,
                            name.clone(),
                            (i + 1) as u32,
                            body_end as u32,
                        );
                        e.signature_hash = sig_hash;
                        e.structure_hash = format!("struct_{}", name);
                        entities.push(e);
                    }
                } else if trimmed.starts_with("class ") {
                    let rest = &trimmed["class ".len()..];
                    let name = rest
                        .split(|c: char| c == '(' || c == ':' || c.is_whitespace())
                        .next()
                        .unwrap_or("")
                        .trim()
                        .to_string();
                    if !name.is_empty() {
                        let mut e = ASTEntity::new(
                            EntityType::Class,
                            name.clone(),
                            (i + 1) as u32,
                            (i + 1) as u32,
                        );
                        e.signature_hash = format!("sig_{}", name);
                        e.structure_hash = format!("struct_{}", name);
                        entities.push(e);
                    }
                } else if trimmed.starts_with("from ") || trimmed.starts_with("import ") {
                    // Simple import parsing
                    if trimmed.starts_with("from ") {
                        let parts: Vec<&str> = trimmed.splitn(4, ' ').collect();
                        if parts.len() >= 4 && parts[2] == "import" {
                            let module = parts[1].to_string();
                            let name = parts[3].to_string();
                            let mut e = ASTEntity::new(
                                EntityType::Import,
                                name.clone(),
                                (i + 1) as u32,
                                (i + 1) as u32,
                            );
                            e.signature_hash = format!("import:{}:{}", module, name);
                            e.imports = vec![(module, name)];
                            entities.push(e);
                        }
                    }
                }
            }
            entities
        }
    }

    fn make_bridge() -> DeltaGraphBridge {
        DeltaGraphBridge::new(None, Some(Box::new(TestExtractor)))
    }

    #[test]
    fn test_is_semantic_change() {
        let bridge = make_bridge();
        let old = "def foo():\n    pass\n";
        let new = "def foo():\n    return 1\n";
        // Different signature hashes → semantic change
        assert!(bridge.is_semantic_change(old, new, "test.py"));

        // Same content → no semantic change
        assert!(!bridge.is_semantic_change(old, old, "test.py"));
    }

    #[test]
    fn test_compute_delta_added() {
        let bridge = make_bridge();
        let old = "";
        let new = "def foo():\n    pass\n";
        let (added, removed, modified) = bridge.compute_delta("test.py", old, new);
        assert_eq!(added.len(), 1);
        assert_eq!(added[0].name, "foo");
        assert!(removed.is_empty());
        assert!(modified.is_empty());
    }

    #[test]
    fn test_compute_delta_removed() {
        let bridge = make_bridge();
        let old = "def foo():\n    pass\n";
        let new = "";
        let (added, removed, _modified) = bridge.compute_delta("test.py", old, new);
        assert!(added.is_empty());
        assert_eq!(removed.len(), 1);
        assert_eq!(removed[0].name, "foo");
    }

    #[test]
    fn test_process_change_adds_node() {
        let mut bridge = make_bridge();
        let change = CodeChange {
            file_path: "test.py".to_string(),
            old_content: String::new(),
            new_content: "def hello():\n    pass\n".to_string(),
            cursor_position: (0, 0),
            change_type: crate::models::ChangeType::Replace,
        };
        let ops = bridge.process_change(&change);
        assert!(!ops.is_empty());
        // Check that the node was added to the graph
        let nodes = bridge.graph.get_nodes_by_file("test.py");
        assert!(nodes.iter().any(|n| n.name == "hello"));
    }

    #[test]
    fn test_process_change_removes_node() {
        let mut bridge = make_bridge();
        // First add
        let change1 = CodeChange {
            file_path: "test.py".to_string(),
            old_content: String::new(),
            new_content: "def hello():\n    pass\n".to_string(),
            cursor_position: (0, 0),
            change_type: crate::models::ChangeType::Replace,
        };
        bridge.process_change(&change1);
        assert!(!bridge.graph.get_nodes_by_file("test.py").is_empty());

        // Then remove
        let change2 = CodeChange {
            file_path: "test.py".to_string(),
            old_content: "def hello():\n    pass\n".to_string(),
            new_content: String::new(),
            cursor_position: (0, 0),
            change_type: crate::models::ChangeType::Replace,
        };
        let ops = bridge.process_change(&change2);
        assert!(ops.iter().any(|op| op.op_type == crate::models::OpType::RemoveNode));
    }

    #[test]
    fn test_remove_file() {
        let mut bridge = make_bridge();
        let change = CodeChange {
            file_path: "test.py".to_string(),
            old_content: String::new(),
            new_content: "def hello():\ndef world():\n".to_string(),
            cursor_position: (0, 0),
            change_type: crate::models::ChangeType::Replace,
        };
        bridge.process_change(&change);
        assert!(!bridge.graph.get_nodes_by_file("test.py").is_empty());

        let ops = bridge.remove_file("test.py");
        assert!(!ops.is_empty());
        assert!(bridge.graph.get_nodes_by_file("test.py").is_empty());
    }

    #[test]
    fn test_module_file_index() {
        let mut bridge = make_bridge();
        bridge.update_module_file_index("api/auth/service.py");

        assert_eq!(
            bridge.module_file_index.get("service"),
            Some(&"api/auth/service.py".to_string())
        );
        assert_eq!(
            bridge.module_file_index.get("auth.service"),
            Some(&"api/auth/service.py".to_string())
        );
        assert_eq!(
            bridge.module_file_index.get("api.auth.service"),
            Some(&"api/auth/service.py".to_string())
        );
    }

    #[test]
    fn test_path_similarity() {
        assert_eq!(path_similarity("src/api/auth.py", "src/api/users.py"), 2);
        assert_eq!(path_similarity("src/api/auth.py", "tests/test_auth.py"), 0);
        assert_eq!(path_similarity("a/b/c.py", "a/b/d.py"), 2);
    }

    #[test]
    fn test_positions_overlap() {
        let e1 = ASTEntity::new(EntityType::Function, "a".to_string(), 1, 10);
        let e2 = ASTEntity::new(EntityType::Function, "b".to_string(), 5, 15);
        assert!(positions_overlap(&e1, &e2));

        let e3 = ASTEntity::new(EntityType::Function, "c".to_string(), 11, 20);
        assert!(!positions_overlap(&e1, &e3));

        // Same start line
        let e4 = ASTEntity::new(EntityType::Function, "d".to_string(), 1, 5);
        assert!(positions_overlap(&e1, &e4));
    }

    #[test]
    fn test_snapshot() {
        let mut bridge = make_bridge();
        let change = CodeChange {
            file_path: "test.py".to_string(),
            old_content: String::new(),
            new_content: "def foo():\n    pass\n".to_string(),
            cursor_position: (0, 0),
            change_type: crate::models::ChangeType::Replace,
        };
        bridge.process_change(&change);

        let snap = bridge.snapshot();
        assert!(!snap.graph.get_nodes_by_file("test.py").is_empty());
    }

    #[test]
    fn test_get_module_exports() {
        let mut bridge = make_bridge();
        let change = CodeChange {
            file_path: "api/service.py".to_string(),
            old_content: String::new(),
            new_content: "def public_fn():\n    pass\ndef another():\n    pass\n".to_string(),
            cursor_position: (0, 0),
            change_type: crate::models::ChangeType::Replace,
        };
        bridge.process_change(&change);

        let exports = bridge.get_module_exports("api/service.py");
        assert!(exports.contains(&"public_fn".to_string()));
        assert!(exports.contains(&"another".to_string()));
    }

    #[test]
    fn test_semantic_gate_blocks_whitespace_only() {
        let mut bridge = make_bridge();
        let change1 = CodeChange {
            file_path: "test.py".to_string(),
            old_content: String::new(),
            new_content: "def foo():\n    pass\n".to_string(),
            cursor_position: (0, 0),
            change_type: crate::models::ChangeType::Replace,
        };
        bridge.process_change(&change1);

        // Whitespace-only change (same entities) should return empty ops
        let change2 = CodeChange {
            file_path: "test.py".to_string(),
            old_content: "def foo():\n    pass\n".to_string(),
            new_content: "def foo():\n    pass\n".to_string(),
            cursor_position: (0, 0),
            change_type: crate::models::ChangeType::Replace,
        };
        let ops = bridge.process_change(&change2);
        assert!(ops.is_empty());
    }
}
