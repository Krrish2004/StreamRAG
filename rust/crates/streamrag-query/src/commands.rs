//! Query commands for the StreamRAG code graph.
//!
//! Port of `scripts/query_graph.py` -- 16 query commands that operate on
//! a [`LiquidGraph`] and [`DeltaGraphBridge`], returning structured JSON results.

use std::collections::{BTreeMap, BTreeSet, HashSet};

use serde_json::json;

use streamrag_core::bridge::DeltaGraphBridge;
use streamrag_core::graph::LiquidGraph;
use streamrag_core::models::{EntityType, GraphEdge, GraphNode};

use crate::visualize;

// Thread-local recursion guard to prevent `cmd_ask` -> `classify_query` ->
// `execute` -> `cmd_ask` infinite recursion.
thread_local! {
    static IN_CMD_ASK: std::cell::Cell<bool> = const { std::cell::Cell::new(false) };
}

// ---------------------------------------------------------------------------
// Public types
// ---------------------------------------------------------------------------

/// Arguments for the visualize sub-command.
#[derive(Debug, Clone)]
pub struct VisualizeArgs {
    pub format: VisualizeFormat,
    pub viz_type: VisualizeType,
    pub depth: u32,
    pub target: Option<String>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum VisualizeFormat {
    Mermaid,
    Dot,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum VisualizeType {
    File,
    Entity,
    Inheritance,
}

/// All supported query commands.
#[derive(Debug, Clone)]
pub enum QueryCommand {
    Callers(String),
    Callees(String),
    Deps(String),
    Rdeps(String, Option<u32>),
    Entity(String),
    File(String),
    Impact(String, Option<String>),
    Dead,
    Cycles,
    Search(String),
    Path(String, String),
    Exports(String),
    Stats,
    Ask(String),
    Visualize(VisualizeArgs),
    Summary,
}

/// Result of executing a query command.
#[derive(Debug, Clone)]
pub struct QueryResult {
    pub command: String,
    pub data: serde_json::Value,
}

// ---------------------------------------------------------------------------
// Helpers (ported from Python)
// ---------------------------------------------------------------------------

/// Resolve a name to graph nodes using progressive matching.
///
/// 1. Exact name match
/// 2. Suffix match (e.g., "foo" matches "Bar.foo")
/// 3. Regex fallback
fn resolve_name<'a>(graph: &'a LiquidGraph, name: &str) -> Vec<&'a GraphNode> {
    // 1. Exact match
    let exact = graph.query(None, None, Some(name));
    if !exact.is_empty() {
        return exact;
    }

    // 2. Suffix match
    let suffix = format!(".{}", name);
    let suffix_matches: Vec<&GraphNode> = graph
        .get_all_nodes()
        .into_iter()
        .filter(|n| n.name.ends_with(&suffix))
        .collect();
    if !suffix_matches.is_empty() {
        return suffix_matches;
    }

    // 3. Regex fallback
    let escaped = regex::escape(name);
    if let Ok(matches) = graph.query_regex(&escaped, None, None) {
        if !matches.is_empty() {
            return matches;
        }
    }

    Vec::new()
}

/// Try to find a file in the graph, supporting partial path matching.
///
/// Uses a `BTreeSet` for deterministic iteration order so that the same
/// partial match always resolves to the same file across runs.
fn resolve_file_path(graph: &LiquidGraph, file_path: &str) -> Option<String> {
    // Exact match first
    if !graph.get_nodes_by_file(file_path).is_empty() {
        return Some(file_path.to_string());
    }

    // Partial match -- use BTreeSet for deterministic (sorted) iteration
    let all_files: BTreeSet<String> = graph
        .get_all_nodes()
        .iter()
        .map(|n| n.file_path.clone())
        .collect();

    for fp in &all_files {
        if fp.ends_with(file_path) || fp.contains(file_path) {
            return Some(fp.clone());
        }
    }

    None
}

fn format_node_json(node: &GraphNode) -> serde_json::Value {
    json!({
        "name": node.name,
        "type": node.node_type.as_str(),
        "file": node.file_path,
        "line_start": node.line_start,
        "line_end": node.line_end,
        "id": node.id,
    })
}

fn format_edge_json(graph: &LiquidGraph, edge: &GraphEdge, direction: &str) -> serde_json::Value {
    if direction == "out" {
        let target = graph.get_node(&edge.target_id);
        let name = target
            .map(|t| t.name.as_str())
            .unwrap_or(&edge.target_id);
        let confidence = edge
            .properties
            .get("confidence")
            .and_then(|v| v.as_str())
            .unwrap_or("");
        json!({
            "direction": "out",
            "edge_type": edge.edge_type.as_str(),
            "name": name,
            "file": target.map(|t| t.file_path.as_str()).unwrap_or(""),
            "line_start": target.map(|t| t.line_start).unwrap_or(0),
            "confidence": confidence,
        })
    } else {
        let source = graph.get_node(&edge.source_id);
        let name = source
            .map(|s| s.name.as_str())
            .unwrap_or(&edge.source_id);
        let confidence = edge
            .properties
            .get("confidence")
            .and_then(|v| v.as_str())
            .unwrap_or("");
        json!({
            "direction": "in",
            "edge_type": edge.edge_type.as_str(),
            "name": name,
            "file": source.map(|s| s.file_path.as_str()).unwrap_or(""),
            "line_start": source.map(|s| s.line_start).unwrap_or(0),
            "confidence": confidence,
        })
    }
}

// ---------------------------------------------------------------------------
// Command implementations
// ---------------------------------------------------------------------------

fn cmd_callers(graph: &LiquidGraph, name: &str) -> QueryResult {
    let nodes = resolve_name(graph, name);
    if nodes.is_empty() {
        return QueryResult {
            command: "callers".to_string(),
            data: json!({"error": format!("No entity found matching '{}'", name)}),
        };
    }

    let mut results = Vec::new();
    for node in &nodes {
        let incoming = graph.get_incoming_edges(&node.id);
        let edges: Vec<serde_json::Value> = incoming
            .iter()
            .map(|e| format_edge_json(graph, e, "in"))
            .collect();
        results.push(json!({
            "entity": format_node_json(node),
            "callers": edges,
        }));
    }

    QueryResult {
        command: "callers".to_string(),
        data: json!(results),
    }
}

fn cmd_callees(graph: &LiquidGraph, name: &str) -> QueryResult {
    let nodes = resolve_name(graph, name);
    if nodes.is_empty() {
        return QueryResult {
            command: "callees".to_string(),
            data: json!({"error": format!("No entity found matching '{}'", name)}),
        };
    }

    let mut results = Vec::new();
    for node in &nodes {
        let outgoing = graph.get_outgoing_edges(&node.id);
        let edges: Vec<serde_json::Value> = outgoing
            .iter()
            .map(|e| format_edge_json(graph, e, "out"))
            .collect();
        results.push(json!({
            "entity": format_node_json(node),
            "callees": edges,
        }));
    }

    QueryResult {
        command: "callees".to_string(),
        data: json!(results),
    }
}

fn cmd_deps(graph: &LiquidGraph, file_arg: &str) -> QueryResult {
    let file_path = match resolve_file_path(graph, file_arg) {
        Some(fp) => fp,
        None => {
            return QueryResult {
                command: "deps".to_string(),
                data: json!({"error": format!("No entities found in '{}'", file_arg)}),
            }
        }
    };

    let nodes = graph.get_nodes_by_file(&file_path);
    let mut deps: BTreeSet<(String, String)> = BTreeSet::new();
    for node in &nodes {
        for edge in graph.get_outgoing_edges(&node.id) {
            if let Some(target) = graph.get_node(&edge.target_id) {
                if target.file_path != file_path {
                    deps.insert((
                        target.file_path.clone(),
                        edge.edge_type.as_str().to_string(),
                    ));
                }
            }
        }
    }

    let dep_list: Vec<serde_json::Value> = deps
        .iter()
        .map(|(f, et)| json!({"file": f, "edge_type": et}))
        .collect();

    QueryResult {
        command: "deps".to_string(),
        data: json!({"file": file_path, "dependencies": dep_list}),
    }
}

fn cmd_rdeps(
    graph: &LiquidGraph,
    bridge: &DeltaGraphBridge,
    file_arg: &str,
    depth: Option<u32>,
) -> QueryResult {
    let file_path = match resolve_file_path(graph, file_arg) {
        Some(fp) => fp,
        None => {
            return QueryResult {
                command: "rdeps".to_string(),
                data: json!({"error": format!("No entities found in '{}'", file_arg)}),
            }
        }
    };

    let max_depth = depth.unwrap_or(1).clamp(1, 10);

    if max_depth <= 1 {
        // Original 1-hop behavior (unchanged)
        let nodes = graph.get_nodes_by_file(&file_path);
        let mut rdeps: BTreeSet<(String, String)> = BTreeSet::new();
        for node in &nodes {
            for edge in graph.get_incoming_edges(&node.id) {
                if let Some(source) = graph.get_node(&edge.source_id) {
                    if source.file_path != file_path {
                        rdeps.insert((
                            source.file_path.clone(),
                            edge.edge_type.as_str().to_string(),
                        ));
                    }
                }
            }
        }
        let rdep_list: Vec<serde_json::Value> = rdeps
            .iter()
            .map(|(f, et)| json!({"file": f, "edge_type": et}))
            .collect();
        QueryResult {
            command: "rdeps".to_string(),
            data: json!({"file": file_path, "reverse_dependencies": rdep_list}),
        }
    } else {
        // Multi-hop with direct/transitive grouping
        let nodes = graph.get_nodes_by_file(&file_path);
        let mut all_direct: BTreeSet<String> = BTreeSet::new();
        let mut all_transitive: BTreeSet<String> = BTreeSet::new();
        for node in &nodes {
            let (direct, transitive) =
                bridge.get_affected_files_structured(&file_path, &node.name, max_depth);
            all_direct.extend(direct);
            all_transitive.extend(transitive);
        }
        // Remove any file that appears in both (direct wins)
        for d in &all_direct {
            all_transitive.remove(d);
        }
        let direct_list: Vec<&str> = all_direct.iter().map(|s| s.as_str()).collect();
        let transitive_list: Vec<&str> = all_transitive.iter().map(|s| s.as_str()).collect();
        QueryResult {
            command: "rdeps".to_string(),
            data: json!({
                "file": file_path,
                "depth": max_depth,
                "direct": direct_list,
                "transitive": transitive_list,
            }),
        }
    }
}

fn cmd_file(graph: &LiquidGraph, file_arg: &str) -> QueryResult {
    let file_path = match resolve_file_path(graph, file_arg) {
        Some(fp) => fp,
        None => {
            return QueryResult {
                command: "file".to_string(),
                data: json!({"error": format!("No entities found in '{}'", file_arg)}),
            }
        }
    };

    let mut nodes: Vec<&GraphNode> = graph.get_nodes_by_file(&file_path);
    nodes.sort_by_key(|n| n.line_start);

    let mut entity_list = Vec::new();
    for node in &nodes {
        let outgoing: Vec<serde_json::Value> = graph
            .get_outgoing_edges(&node.id)
            .iter()
            .map(|e| format_edge_json(graph, e, "out"))
            .collect();
        let incoming: Vec<serde_json::Value> = graph
            .get_incoming_edges(&node.id)
            .iter()
            .map(|e| format_edge_json(graph, e, "in"))
            .collect();

        entity_list.push(json!({
            "node": format_node_json(node),
            "outgoing": outgoing,
            "incoming": incoming,
        }));
    }

    QueryResult {
        command: "file".to_string(),
        data: json!({"file": file_path, "entity_count": nodes.len(), "entities": entity_list}),
    }
}

fn cmd_entity(graph: &LiquidGraph, name: &str) -> QueryResult {
    let nodes = resolve_name(graph, name);
    if nodes.is_empty() {
        return QueryResult {
            command: "entity".to_string(),
            data: json!({"error": format!("No entity found matching '{}'", name)}),
        };
    }

    let mut results = Vec::new();
    for node in &nodes {
        let outgoing: Vec<serde_json::Value> = graph
            .get_outgoing_edges(&node.id)
            .iter()
            .map(|e| format_edge_json(graph, e, "out"))
            .collect();
        let incoming: Vec<serde_json::Value> = graph
            .get_incoming_edges(&node.id)
            .iter()
            .map(|e| format_edge_json(graph, e, "in"))
            .collect();

        // Collect non-empty properties
        let mut props = serde_json::Map::new();
        for (k, v) in &node.properties {
            if !v.is_null() {
                match v {
                    serde_json::Value::String(s) if s.is_empty() => continue,
                    serde_json::Value::Array(a) if a.is_empty() => continue,
                    _ => {
                        props.insert(k.clone(), v.clone());
                    }
                }
            }
        }

        results.push(json!({
            "name": node.name,
            "type": node.node_type.as_str(),
            "file": node.file_path,
            "lines": format!("{}-{}", node.line_start, node.line_end),
            "id": node.id,
            "properties": props,
            "outgoing": outgoing,
            "incoming": incoming,
        }));
    }

    QueryResult {
        command: "entity".to_string(),
        data: json!(results),
    }
}

fn cmd_impact(
    graph: &LiquidGraph,
    bridge: &DeltaGraphBridge,
    file_arg: &str,
    entity_name: Option<&str>,
) -> QueryResult {
    let file_path = match resolve_file_path(graph, file_arg) {
        Some(fp) => fp,
        None => {
            return QueryResult {
                command: "impact".to_string(),
                data: json!({"error": format!("No entities found in '{}'", file_arg)}),
            }
        }
    };

    let all_affected: BTreeSet<String> = if let Some(ename) = entity_name {
        bridge
            .get_affected_files(&file_path, ename, 3)
            .into_iter()
            .collect()
    } else {
        let nodes = graph.get_nodes_by_file(&file_path);
        let mut combined: BTreeSet<String> = BTreeSet::new();
        for node in &nodes {
            let affected = bridge.get_affected_files(&file_path, &node.name, 3);
            combined.extend(affected);
        }
        combined
    };

    let affected_list: Vec<&str> = all_affected.iter().map(|s| s.as_str()).collect();

    QueryResult {
        command: "impact".to_string(),
        data: json!({
            "file": file_path,
            "entity": entity_name.unwrap_or(""),
            "affected_files": affected_list,
        }),
    }
}

fn cmd_dead(graph: &LiquidGraph) -> QueryResult {
    let mut dead = graph.find_dead_code(None, None, true, true);
    dead.sort_by(|a, b| {
        a.file_path
            .cmp(&b.file_path)
            .then_with(|| a.line_start.cmp(&b.line_start))
    });

    let dead_list: Vec<serde_json::Value> = dead.iter().map(|n| format_node_json(n)).collect();

    // NOTE: The command name here is "dead_code" to match the daemon's command
    // dispatch (server.rs uses "dead_code"). The NL classifier uses "dead"
    // internally but the QueryCommand::Dead variant maps to "dead_code" when
    // sent to the daemon via parse_query_for_daemon() in main.rs.
    QueryResult {
        command: "dead_code".to_string(),
        data: json!({"count": dead.len(), "dead_code": dead_list}),
    }
}

fn cmd_cycles(graph: &LiquidGraph) -> QueryResult {
    let cycles = graph.find_cycles(false);

    let cycle_list: Vec<serde_json::Value> = cycles
        .iter()
        .enumerate()
        .map(|(i, cycle)| {
            json!({
                "index": i + 1,
                "files": cycle,
                "display": cycle.join(" -> "),
            })
        })
        .collect();

    QueryResult {
        command: "cycles".to_string(),
        data: json!({"count": cycles.len(), "cycles": cycle_list}),
    }
}

fn cmd_search(graph: &LiquidGraph, pattern: &str) -> QueryResult {
    let matches = match graph.query_regex(pattern, None, None) {
        Ok(m) => m,
        Err(e) => {
            return QueryResult {
                command: "search".to_string(),
                data: json!({"error": format!("Invalid regex: {}", e)}),
            }
        }
    };

    let mut sorted = matches;
    sorted.sort_by(|a, b| {
        a.file_path
            .cmp(&b.file_path)
            .then_with(|| a.line_start.cmp(&b.line_start))
    });

    let result_list: Vec<serde_json::Value> =
        sorted.iter().map(|n| format_node_json(n)).collect();

    QueryResult {
        command: "search".to_string(),
        data: json!({"pattern": pattern, "count": sorted.len(), "results": result_list}),
    }
}

fn cmd_path(graph: &LiquidGraph, src_name: &str, dst_name: &str) -> QueryResult {
    let src_nodes = resolve_name(graph, src_name);
    if src_nodes.is_empty() {
        return QueryResult {
            command: "path".to_string(),
            data: json!({"error": format!("No entity found matching '{}'", src_name)}),
        };
    }
    let dst_nodes = resolve_name(graph, dst_name);
    if dst_nodes.is_empty() {
        return QueryResult {
            command: "path".to_string(),
            data: json!({"error": format!("No entity found matching '{}'", dst_name)}),
        };
    }

    for src in &src_nodes {
        for dst in &dst_nodes {
            if let Some(path) = graph.find_path(&src.id, &dst.id, None, 50) {
                let steps: Vec<serde_json::Value> = path
                    .iter()
                    .map(|nid| {
                        if let Some(node) = graph.get_node(nid) {
                            json!({
                                "name": node.name,
                                "file": node.file_path,
                                "line_start": node.line_start,
                            })
                        } else {
                            json!({"id": nid})
                        }
                    })
                    .collect();
                return QueryResult {
                    command: "path".to_string(),
                    data: json!({
                        "source": src.name,
                        "target": dst.name,
                        "path": steps,
                    }),
                };
            }
        }
    }

    QueryResult {
        command: "path".to_string(),
        data: json!({
            "error": format!("No path found from '{}' to '{}'", src_name, dst_name),
        }),
    }
}

fn cmd_exports(graph: &LiquidGraph, bridge: &DeltaGraphBridge, file_arg: &str) -> QueryResult {
    let file_path = match resolve_file_path(graph, file_arg) {
        Some(fp) => fp,
        None => file_arg.to_string(),
    };

    let mut exports = bridge.get_module_exports(&file_path);
    exports.sort();

    QueryResult {
        command: "exports".to_string(),
        data: json!({"file": file_path, "exports": exports}),
    }
}

fn cmd_stats(graph: &LiquidGraph, bridge: &DeltaGraphBridge) -> QueryResult {
    let stats = &bridge.resolution_stats;
    let total = stats.total_attempted;
    let resolved = stats.resolved;
    let ambiguous = stats.ambiguous;
    let to_test = stats.to_test_file;
    let external_skipped = stats.external_skipped;
    let rate = if total > 0 {
        (resolved as f64 / total as f64) * 100.0
    } else {
        0.0
    };

    let files: HashSet<&str> = graph
        .get_all_nodes()
        .iter()
        .map(|n| n.file_path.as_str())
        .collect();

    QueryResult {
        command: "stats".to_string(),
        data: json!({
            "total_attempted": total,
            "external_skipped": external_skipped,
            "resolved": resolved,
            "resolution_rate": format!("{:.1}%", rate),
            "ambiguous": ambiguous,
            "resolved_to_test": to_test,
            "node_count": graph.node_count(),
            "edge_count": graph.edge_count(),
            "file_count": files.len(),
        }),
    }
}

fn cmd_ask(
    graph: &LiquidGraph,
    bridge: &DeltaGraphBridge,
    question: &str,
) -> QueryResult {
    // Guard against infinite recursion: cmd_ask -> classify_query -> execute -> cmd_ask
    let already_in_ask = IN_CMD_ASK.with(|flag| flag.get());
    if already_in_ask {
        return QueryResult {
            command: "ask".to_string(),
            data: json!({
                "error": format!("Could not understand query: '{}'", question),
                "suggestions": [
                    "what calls process_change",
                    "what depends on bridge.py",
                    "impact of models.py",
                    "find dead code",
                    "path from foo to bar",
                    "search test_.*",
                    "summary",
                    "visualize bridge.py",
                ]
            }),
        };
    }

    // Delegate to smart_query with the recursion guard set
    IN_CMD_ASK.with(|flag| flag.set(true));
    let result = if let Some(cmd) = crate::smart_query::classify_query(question) {
        execute(&cmd, graph, bridge)
    } else {
        QueryResult {
            command: "ask".to_string(),
            data: json!({
                "error": format!("Could not understand query: '{}'", question),
                "suggestions": [
                    "what calls process_change",
                    "what depends on bridge.py",
                    "impact of models.py",
                    "find dead code",
                    "path from foo to bar",
                    "search test_.*",
                    "summary",
                    "visualize bridge.py",
                ]
            }),
        }
    };
    IN_CMD_ASK.with(|flag| flag.set(false));

    result
}

fn cmd_visualize(graph: &LiquidGraph, args: &VisualizeArgs) -> QueryResult {
    let output = match (&args.viz_type, &args.format) {
        // File-level visualizations
        (VisualizeType::File, VisualizeFormat::Mermaid) => {
            visualize::generate_mermaid(graph, args.target.as_deref())
        }
        (VisualizeType::File, VisualizeFormat::Dot) => {
            visualize::generate_dot(graph, args.target.as_deref())
        }
        // Entity-level visualizations (require a target entity name)
        (VisualizeType::Entity, VisualizeFormat::Mermaid) => {
            let entity_name = args.target.as_deref().unwrap_or("");
            if entity_name.is_empty() {
                "Error: entity visualization requires a target entity name".to_string()
            } else {
                visualize::generate_entity_mermaid(graph, entity_name, args.depth)
            }
        }
        (VisualizeType::Entity, VisualizeFormat::Dot) => {
            let entity_name = args.target.as_deref().unwrap_or("");
            if entity_name.is_empty() {
                "Error: entity visualization requires a target entity name".to_string()
            } else {
                visualize::generate_entity_dot(graph, entity_name, args.depth)
            }
        }
        // Inheritance visualizations
        (VisualizeType::Inheritance, VisualizeFormat::Mermaid) => {
            visualize::generate_inheritance_mermaid(graph, args.target.as_deref())
        }
        (VisualizeType::Inheritance, VisualizeFormat::Dot) => {
            visualize::generate_inheritance_dot(graph, args.target.as_deref())
        }
    };

    QueryResult {
        command: "visualize".to_string(),
        data: json!({
            "format": match args.format {
                VisualizeFormat::Mermaid => "mermaid",
                VisualizeFormat::Dot => "dot",
            },
            "type": match args.viz_type {
                VisualizeType::File => "file",
                VisualizeType::Entity => "entity",
                VisualizeType::Inheritance => "inheritance",
            },
            "output": output,
        }),
    }
}

fn cmd_summary(graph: &LiquidGraph) -> QueryResult {
    let all_nodes = graph.get_all_nodes();

    // Collect files and type counts
    let mut files: BTreeSet<&str> = BTreeSet::new();
    let mut type_counts: BTreeMap<&str, usize> = BTreeMap::new();
    for node in &all_nodes {
        files.insert(&node.file_path);
        *type_counts.entry(node.node_type.as_str()).or_insert(0) += 1;
    }

    // Key classes by method count
    let mut class_methods: BTreeMap<String, usize> = BTreeMap::new();
    for node in &all_nodes {
        if node.name.contains('.') && node.node_type == EntityType::Function {
            if let Some((cls_name, _)) = node.name.rsplit_once('.') {
                *class_methods.entry(cls_name.to_string()).or_insert(0) += 1;
            }
        }
    }
    let mut class_list: Vec<(String, usize)> = class_methods.into_iter().collect();
    class_list.sort_by(|a, b| b.1.cmp(&a.1));
    class_list.truncate(10);

    // Entry points: highest cross-file fan-in
    let mut fan_in: BTreeMap<String, usize> = BTreeMap::new();
    for node in &all_nodes {
        let incoming = graph.get_incoming_edges(&node.id);
        let cross_file_count = incoming
            .iter()
            .filter(|e| {
                graph
                    .get_node(&e.source_id)
                    .is_some_and(|src| src.file_path != node.file_path)
            })
            .count();
        if cross_file_count > 0 {
            fan_in.insert(node.name.clone(), cross_file_count);
        }
    }
    let mut fan_in_list: Vec<(String, usize)> = fan_in.into_iter().collect();
    fan_in_list.sort_by(|a, b| b.1.cmp(&a.1));
    fan_in_list.truncate(10);

    // Core utilities: highest cross-file fan-out
    let mut fan_out: BTreeMap<String, usize> = BTreeMap::new();
    for node in &all_nodes {
        let outgoing = graph.get_outgoing_edges(&node.id);
        let cross_file_count = outgoing
            .iter()
            .filter(|e| {
                graph
                    .get_node(&e.target_id)
                    .is_some_and(|tgt| tgt.file_path != node.file_path)
            })
            .count();
        if cross_file_count > 0 {
            fan_out.insert(node.name.clone(), cross_file_count);
        }
    }
    let mut fan_out_list: Vec<(String, usize)> = fan_out.into_iter().collect();
    fan_out_list.sort_by(|a, b| b.1.cmp(&a.1));
    fan_out_list.truncate(10);

    // Hot spots: files with most cross-file edges
    let mut file_cross_edges: BTreeMap<String, usize> = BTreeMap::new();
    for node in &all_nodes {
        let fp = &node.file_path;
        let outgoing_cross = graph
            .get_outgoing_edges(&node.id)
            .iter()
            .filter(|e| {
                graph
                    .get_node(&e.target_id)
                    .is_some_and(|tgt| tgt.file_path != *fp)
            })
            .count();
        let incoming_cross = graph
            .get_incoming_edges(&node.id)
            .iter()
            .filter(|e| {
                graph
                    .get_node(&e.source_id)
                    .is_some_and(|src| src.file_path != *fp)
            })
            .count();
        let total = outgoing_cross + incoming_cross;
        if total > 0 {
            *file_cross_edges.entry(fp.clone()).or_insert(0) += total;
        }
    }
    let mut hot_spots: Vec<(String, usize)> = file_cross_edges.into_iter().collect();
    hot_spots.sort_by(|a, b| b.1.cmp(&a.1));
    hot_spots.truncate(10);

    QueryResult {
        command: "summary".to_string(),
        data: json!({
            "node_count": graph.node_count(),
            "edge_count": graph.edge_count(),
            "file_count": files.len(),
            "type_counts": type_counts,
            "key_classes": class_list.iter().map(|(c, n)| json!({"class": c, "methods": n})).collect::<Vec<_>>(),
            "entry_points": fan_in_list.iter().map(|(name, count)| json!({"name": name, "cross_file_callers": count})).collect::<Vec<_>>(),
            "core_utilities": fan_out_list.iter().map(|(name, count)| json!({"name": name, "cross_file_deps": count})).collect::<Vec<_>>(),
            "hot_spots": hot_spots.iter().map(|(fp, count)| json!({"file": fp, "cross_file_edges": count})).collect::<Vec<_>>(),
        }),
    }
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

/// Execute a query command against the graph and bridge.
pub fn execute(cmd: &QueryCommand, graph: &LiquidGraph, bridge: &DeltaGraphBridge) -> QueryResult {
    match cmd {
        QueryCommand::Callers(name) => cmd_callers(graph, name),
        QueryCommand::Callees(name) => cmd_callees(graph, name),
        QueryCommand::Deps(file) => cmd_deps(graph, file),
        QueryCommand::Rdeps(file, depth) => cmd_rdeps(graph, bridge, file, *depth),
        QueryCommand::Entity(name) => cmd_entity(graph, name),
        QueryCommand::File(file) => cmd_file(graph, file),
        QueryCommand::Impact(file, entity) => {
            cmd_impact(graph, bridge, file, entity.as_deref())
        }
        QueryCommand::Dead => cmd_dead(graph),
        QueryCommand::Cycles => cmd_cycles(graph),
        QueryCommand::Search(pattern) => cmd_search(graph, pattern),
        QueryCommand::Path(src, dst) => cmd_path(graph, src, dst),
        QueryCommand::Exports(file) => cmd_exports(graph, bridge, file),
        QueryCommand::Stats => cmd_stats(graph, bridge),
        QueryCommand::Ask(question) => cmd_ask(graph, bridge, question),
        QueryCommand::Visualize(args) => cmd_visualize(graph, args),
        QueryCommand::Summary => cmd_summary(graph),
    }
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;
    use streamrag_core::models::EdgeType;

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

    fn make_test_graph() -> LiquidGraph {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "foo", "src/lib.py", EntityType::Function));
        g.add_node(make_node("b", "bar", "src/lib.py", EntityType::Function));
        g.add_node(make_node("c", "baz", "src/main.py", EntityType::Function));
        g.add_node(make_node(
            "d",
            "MyClass",
            "src/models.py",
            EntityType::Class,
        ));
        g.add_node(make_node(
            "e",
            "MyClass.method",
            "src/models.py",
            EntityType::Function,
        ));
        g.add_edge(make_edge("a", "b", EdgeType::Calls));
        g.add_edge(make_edge("c", "a", EdgeType::Calls));
        g.add_edge(make_edge("c", "d", EdgeType::Imports));
        g.add_edge(make_edge("d", "e", EdgeType::Defines));
        g
    }

    fn make_test_bridge(graph: LiquidGraph) -> DeltaGraphBridge {
        DeltaGraphBridge::new(Some(graph), None)
    }

    #[test]
    fn test_callers() {
        let g = make_test_graph();
        let b = make_test_bridge(g.clone());
        let result = execute(&QueryCommand::Callers("foo".to_string()), &g, &b);
        assert_eq!(result.command, "callers");
        let arr = result.data.as_array().unwrap();
        assert!(!arr.is_empty());
        // foo has one caller: baz (from main.py)
        let callers = arr[0]["callers"].as_array().unwrap();
        assert_eq!(callers.len(), 1);
    }

    #[test]
    fn test_callees() {
        let g = make_test_graph();
        let b = make_test_bridge(g.clone());
        let result = execute(&QueryCommand::Callees("foo".to_string()), &g, &b);
        assert_eq!(result.command, "callees");
        let arr = result.data.as_array().unwrap();
        assert!(!arr.is_empty());
        // foo calls bar
        let callees = arr[0]["callees"].as_array().unwrap();
        assert_eq!(callees.len(), 1);
    }

    #[test]
    fn test_deps() {
        let g = make_test_graph();
        let b = make_test_bridge(g.clone());
        let result = execute(&QueryCommand::Deps("src/main.py".to_string()), &g, &b);
        assert_eq!(result.command, "deps");
        let deps = result.data["dependencies"].as_array().unwrap();
        // main.py -> lib.py (calls) and models.py (imports)
        assert_eq!(deps.len(), 2);
    }

    #[test]
    fn test_rdeps() {
        let g = make_test_graph();
        let b = make_test_bridge(g.clone());
        let result = execute(&QueryCommand::Rdeps("src/lib.py".to_string(), None), &g, &b);
        assert_eq!(result.command, "rdeps");
        let rdeps = result.data["reverse_dependencies"].as_array().unwrap();
        // lib.py is depended on by main.py
        assert_eq!(rdeps.len(), 1);
    }

    #[test]
    fn test_rdeps_depth_2() {
        let g = make_test_graph();
        let b = make_test_bridge(g.clone());
        let result = execute(&QueryCommand::Rdeps("src/lib.py".to_string(), Some(2)), &g, &b);
        assert_eq!(result.command, "rdeps");
        // Structured output has direct and transitive keys
        assert!(result.data["direct"].is_array());
        assert!(result.data["transitive"].is_array());
        assert_eq!(result.data["depth"], 2);
    }

    #[test]
    fn test_file() {
        let g = make_test_graph();
        let b = make_test_bridge(g.clone());
        let result = execute(&QueryCommand::File("src/lib.py".to_string()), &g, &b);
        assert_eq!(result.command, "file");
        let entities = result.data["entities"].as_array().unwrap();
        assert_eq!(entities.len(), 2); // foo and bar
    }

    #[test]
    fn test_entity() {
        let g = make_test_graph();
        let b = make_test_bridge(g.clone());
        let result = execute(&QueryCommand::Entity("foo".to_string()), &g, &b);
        assert_eq!(result.command, "entity");
        let arr = result.data.as_array().unwrap();
        assert!(!arr.is_empty());
        assert_eq!(arr[0]["name"], "foo");
    }

    #[test]
    fn test_entity_not_found() {
        let g = make_test_graph();
        let b = make_test_bridge(g.clone());
        let result = execute(
            &QueryCommand::Entity("nonexistent".to_string()),
            &g,
            &b,
        );
        assert!(result.data["error"].is_string());
    }

    #[test]
    fn test_dead_code() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "main", "src/lib.py", EntityType::Function));
        g.add_node(make_node(
            "b",
            "used_fn",
            "src/lib.py",
            EntityType::Function,
        ));
        g.add_node(make_node(
            "c",
            "dead_fn",
            "src/lib.py",
            EntityType::Function,
        ));
        g.add_edge(make_edge("a", "b", EdgeType::Calls));

        let b = make_test_bridge(g.clone());
        let result = execute(&QueryCommand::Dead, &g, &b);
        assert_eq!(result.command, "dead_code");
        let dead = result.data["dead_code"].as_array().unwrap();
        assert_eq!(dead.len(), 1);
        assert_eq!(dead[0]["name"], "dead_fn");
    }

    #[test]
    fn test_cycles() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "a", "a.py", EntityType::Function));
        g.add_node(make_node("b", "b", "b.py", EntityType::Function));
        g.add_edge(make_edge("a", "b", EdgeType::Imports));
        g.add_edge(make_edge("b", "a", EdgeType::Imports));

        let b = make_test_bridge(g.clone());
        let result = execute(&QueryCommand::Cycles, &g, &b);
        assert_eq!(result.command, "cycles");
        let count = result.data["count"].as_u64().unwrap();
        assert!(count >= 1);
    }

    #[test]
    fn test_search() {
        let g = make_test_graph();
        let b = make_test_bridge(g.clone());
        let result = execute(&QueryCommand::Search("ba.*".to_string()), &g, &b);
        assert_eq!(result.command, "search");
        let results = result.data["results"].as_array().unwrap();
        // bar and baz match ba.*
        assert_eq!(results.len(), 2);
    }

    #[test]
    fn test_search_invalid_regex() {
        let g = make_test_graph();
        let b = make_test_bridge(g.clone());
        let result = execute(&QueryCommand::Search("[invalid".to_string()), &g, &b);
        assert!(result.data["error"].is_string());
    }

    #[test]
    fn test_path() {
        let g = make_test_graph();
        let b = make_test_bridge(g.clone());
        // baz -> foo -> bar via calls edges
        let result = execute(
            &QueryCommand::Path("baz".to_string(), "bar".to_string()),
            &g,
            &b,
        );
        assert_eq!(result.command, "path");
        let path = result.data["path"].as_array().unwrap();
        assert_eq!(path.len(), 3);
    }

    #[test]
    fn test_path_not_found() {
        let g = make_test_graph();
        let b = make_test_bridge(g.clone());
        let result = execute(
            &QueryCommand::Path("bar".to_string(), "baz".to_string()),
            &g,
            &b,
        );
        assert!(result.data["error"].is_string());
    }

    #[test]
    fn test_stats() {
        let g = make_test_graph();
        let b = make_test_bridge(g.clone());
        let result = execute(&QueryCommand::Stats, &g, &b);
        assert_eq!(result.command, "stats");
        assert_eq!(result.data["node_count"], 5);
    }

    #[test]
    fn test_summary() {
        let g = make_test_graph();
        let b = make_test_bridge(g.clone());
        let result = execute(&QueryCommand::Summary, &g, &b);
        assert_eq!(result.command, "summary");
        assert_eq!(result.data["node_count"], 5);
        assert!(result.data["file_count"].as_u64().unwrap() > 0);
    }

    #[test]
    fn test_exports() {
        let g = make_test_graph();
        let b = make_test_bridge(g.clone());
        let result = execute(
            &QueryCommand::Exports("src/lib.py".to_string()),
            &g,
            &b,
        );
        assert_eq!(result.command, "exports");
        let exports = result.data["exports"].as_array().unwrap();
        // foo and bar are top-level functions
        assert_eq!(exports.len(), 2);
    }

    #[test]
    fn test_resolve_name_suffix() {
        let g = make_test_graph();
        // "method" should match "MyClass.method" via suffix matching
        let results = resolve_name(&g, "method");
        assert_eq!(results.len(), 1);
        assert_eq!(results[0].name, "MyClass.method");
    }

    #[test]
    fn test_resolve_file_path_partial() {
        let g = make_test_graph();
        let resolved = resolve_file_path(&g, "lib.py");
        assert_eq!(resolved, Some("src/lib.py".to_string()));
    }

    #[test]
    fn test_visualize_command() {
        let g = make_test_graph();
        let b = make_test_bridge(g.clone());
        let args = VisualizeArgs {
            format: VisualizeFormat::Mermaid,
            viz_type: VisualizeType::File,
            depth: 2,
            target: None,
        };
        let result = execute(&QueryCommand::Visualize(args), &g, &b);
        assert_eq!(result.command, "visualize");
        let output = result.data["output"].as_str().unwrap();
        assert!(output.contains("graph LR"));
    }
}
