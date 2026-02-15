//! Mermaid and DOT graph output for file and entity visualizations.
//!
//! Port of the `_visualize_*` helpers from `scripts/query_graph.py`.

use std::collections::{BTreeSet, HashMap, HashSet, VecDeque};

use streamrag_core::graph::LiquidGraph;
use streamrag_core::models::EdgeType;

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/// Make a name safe for Mermaid/DOT node IDs.
fn sanitize_id(name: &str) -> String {
    name.replace(['.', '/', '-', ' '], "_")
}

/// Escape special characters for Mermaid label text.
///
/// `"` and `]` inside `["..."]` labels break Mermaid syntax.
fn escape_mermaid(name: &str) -> String {
    name.replace(']', "#93;")
        .replace('[', "#91;")
        .replace('"', "#quot;")
}

/// Escape special characters for DOT quoted strings.
///
/// `"` and `\` inside `"..."` labels break DOT syntax.
fn escape_dot(name: &str) -> String {
    name.replace('\\', "\\\\").replace('"', "\\\"")
}

/// Extract the file basename from a path.
fn basename(path: &str) -> &str {
    path.rsplit('/').next().unwrap_or(path)
}

/// BFS to find files within `max_depth` hops (bidirectional).
fn bfs_files(
    start: &str,
    file_edges: &BTreeSet<(String, String)>,
    max_depth: u32,
) -> HashSet<String> {
    // Build bidirectional adjacency
    let mut adj: HashMap<&str, HashSet<&str>> = HashMap::new();
    for (src, tgt) in file_edges {
        adj.entry(src.as_str()).or_default().insert(tgt.as_str());
        adj.entry(tgt.as_str()).or_default().insert(src.as_str());
    }

    let mut visited: HashSet<String> = HashSet::new();
    visited.insert(start.to_string());
    let mut queue: VecDeque<(String, u32)> = VecDeque::new();
    queue.push_back((start.to_string(), 0));

    while let Some((f, d)) = queue.pop_front() {
        if d >= max_depth {
            continue;
        }
        if let Some(neighbors) = adj.get(f.as_str()) {
            for &neighbor in neighbors {
                if !visited.contains(neighbor) {
                    visited.insert(neighbor.to_string());
                    queue.push_back((neighbor.to_string(), d + 1));
                }
            }
        }
    }

    visited
}

// ---------------------------------------------------------------------------
// File-level dependency graph
// ---------------------------------------------------------------------------

/// Collect file-level edges from the graph.
fn collect_file_edges(graph: &LiquidGraph) -> (BTreeSet<String>, BTreeSet<(String, String)>) {
    let mut files: BTreeSet<String> = BTreeSet::new();
    let mut file_edges: BTreeSet<(String, String)> = BTreeSet::new();

    for node in graph.get_all_nodes() {
        files.insert(node.file_path.clone());
        for edge in graph.get_outgoing_edges(&node.id) {
            if let Some(tgt) = graph.get_node(&edge.target_id) {
                if tgt.file_path != node.file_path {
                    file_edges.insert((node.file_path.clone(), tgt.file_path.clone()));
                }
            }
        }
    }

    (files, file_edges)
}

/// Optionally filter files/edges to those within `depth` hops of `target`.
#[allow(clippy::type_complexity)]
fn filter_to_target(
    target: &str,
    files: &BTreeSet<String>,
    file_edges: &BTreeSet<(String, String)>,
    depth: u32,
) -> Option<(BTreeSet<String>, BTreeSet<(String, String)>)> {
    // Find matching file
    let matched = files
        .iter()
        .find(|f| *f == target || f.ends_with(target) || f.contains(target))?;

    let reachable = bfs_files(matched, file_edges, depth);
    let filtered_edges: BTreeSet<(String, String)> = file_edges
        .iter()
        .filter(|(s, t)| reachable.contains(s.as_str()) && reachable.contains(t.as_str()))
        .cloned()
        .collect();
    let filtered_files: BTreeSet<String> = reachable.into_iter().collect();

    Some((filtered_files, filtered_edges))
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

/// Generate a Mermaid diagram of file-level dependencies.
///
/// If `file_path` is provided, the output is scoped to files within 2 hops
/// of the target file. Otherwise, the full graph is rendered.
pub fn generate_mermaid(graph: &LiquidGraph, file_path: Option<&str>) -> String {
    let (mut files, mut file_edges) = collect_file_edges(graph);

    if let Some(target) = file_path {
        if let Some((f, e)) = filter_to_target(target, &files, &file_edges, 2) {
            files = f;
            file_edges = e;
        }
    }

    let mut lines: Vec<String> = Vec::new();
    lines.push("```mermaid".to_string());
    lines.push("graph LR".to_string());

    for f in &files {
        let sid = sanitize_id(f);
        let base = escape_mermaid(basename(f));
        lines.push(format!("    {}[\"{}\"]", sid, base));
    }

    for (src, tgt) in &file_edges {
        lines.push(format!("    {} --> {}", sanitize_id(src), sanitize_id(tgt)));
    }

    lines.push("```".to_string());
    lines.join("\n")
}

/// Generate a DOT diagram of file-level dependencies.
///
/// If `file_path` is provided, the output is scoped to files within 2 hops
/// of the target file. Otherwise, the full graph is rendered.
pub fn generate_dot(graph: &LiquidGraph, file_path: Option<&str>) -> String {
    let (mut files, mut file_edges) = collect_file_edges(graph);

    if let Some(target) = file_path {
        if let Some((f, e)) = filter_to_target(target, &files, &file_edges, 2) {
            files = f;
            file_edges = e;
        }
    }

    let mut lines: Vec<String> = Vec::new();
    lines.push("digraph file_deps {".to_string());
    lines.push("  rankdir=LR;".to_string());

    // Declare nodes with escaped labels
    for f in &files {
        let sid = sanitize_id(f);
        let base = escape_dot(basename(f));
        lines.push(format!("  {} [label=\"{}\"];", sid, base));
    }

    for (src, tgt) in &file_edges {
        lines.push(format!(
            "  \"{}\" -> \"{}\";",
            escape_dot(basename(src)),
            escape_dot(basename(tgt))
        ));
    }

    lines.push("}".to_string());
    lines.join("\n")
}

/// Generate a Mermaid entity-level call graph rooted at the given entity.
pub fn generate_entity_mermaid(graph: &LiquidGraph, entity_name: &str, depth: u32) -> String {
    let nodes = graph.query(None, None, Some(entity_name));
    if nodes.is_empty() {
        return format!("No entity found matching '{}'", entity_name);
    }

    // BFS from entity nodes
    let mut visited: HashSet<String> = HashSet::new();
    let mut edges: Vec<(String, String, String)> = Vec::new();
    let mut queue: VecDeque<(String, u32)> = VecDeque::new();

    for n in &nodes {
        visited.insert(n.id.clone());
        queue.push_back((n.id.clone(), 0));
    }

    while let Some((nid, d)) = queue.pop_front() {
        if d >= depth {
            continue;
        }
        for edge in graph.get_outgoing_edges(&nid) {
            if graph.get_node(&edge.target_id).is_some() {
                edges.push((
                    nid.clone(),
                    edge.target_id.clone(),
                    edge.edge_type.as_str().to_string(),
                ));
                if !visited.contains(&edge.target_id) {
                    visited.insert(edge.target_id.clone());
                    queue.push_back((edge.target_id.clone(), d + 1));
                }
            }
        }
    }

    let mut lines: Vec<String> = Vec::new();
    lines.push("```mermaid".to_string());
    lines.push("graph LR".to_string());

    for nid in &visited {
        if let Some(node) = graph.get_node(nid) {
            let sid = sanitize_id(nid);
            lines.push(format!("    {}[\"{}\"]", sid, escape_mermaid(&node.name)));
        }
    }

    for (src, tgt, etype) in &edges {
        lines.push(format!(
            "    {} -->|{}| {}",
            sanitize_id(src),
            escape_mermaid(etype),
            sanitize_id(tgt)
        ));
    }

    lines.push("```".to_string());
    lines.join("\n")
}

/// Generate a DOT entity-level call graph rooted at the given entity.
pub fn generate_entity_dot(graph: &LiquidGraph, entity_name: &str, depth: u32) -> String {
    let nodes = graph.query(None, None, Some(entity_name));
    if nodes.is_empty() {
        return format!("No entity found matching '{}'", entity_name);
    }

    let mut visited: HashSet<String> = HashSet::new();
    let mut edges: Vec<(String, String, String)> = Vec::new();
    let mut queue: VecDeque<(String, u32)> = VecDeque::new();

    for n in &nodes {
        visited.insert(n.id.clone());
        queue.push_back((n.id.clone(), 0));
    }

    while let Some((nid, d)) = queue.pop_front() {
        if d >= depth {
            continue;
        }
        for edge in graph.get_outgoing_edges(&nid) {
            if graph.get_node(&edge.target_id).is_some() {
                edges.push((
                    nid.clone(),
                    edge.target_id.clone(),
                    edge.edge_type.as_str().to_string(),
                ));
                if !visited.contains(&edge.target_id) {
                    visited.insert(edge.target_id.clone());
                    queue.push_back((edge.target_id.clone(), d + 1));
                }
            }
        }
    }

    let mut lines: Vec<String> = Vec::new();
    lines.push("digraph call_graph {".to_string());
    lines.push("  rankdir=LR;".to_string());

    for (src, tgt, etype) in &edges {
        let sn = graph
            .get_node(src)
            .map(|n| n.name.as_str())
            .unwrap_or(src);
        let tn = graph
            .get_node(tgt)
            .map(|n| n.name.as_str())
            .unwrap_or(tgt);
        lines.push(format!(
            "  \"{}\" -> \"{}\" [label=\"{}\"];",
            escape_dot(sn),
            escape_dot(tn),
            escape_dot(etype)
        ));
    }

    lines.push("}".to_string());
    lines.join("\n")
}

/// Generate a Mermaid inheritance hierarchy.
pub fn generate_inheritance_mermaid(graph: &LiquidGraph, filter: Option<&str>) -> String {
    let mut edges: Vec<(String, String)> = Vec::new();

    for node in graph.get_all_nodes() {
        for edge in graph.get_outgoing_edges(&node.id) {
            if edge.edge_type == EdgeType::Inherits {
                if let Some(tgt) = graph.get_node(&edge.target_id) {
                    edges.push((node.name.clone(), tgt.name.clone()));
                }
            }
        }
    }

    if let Some(target) = filter {
        edges.retain(|(child, parent)| child.contains(target) || parent.contains(target));
    }

    if edges.is_empty() {
        return "No inheritance relationships found.".to_string();
    }

    edges.sort();

    let mut lines: Vec<String> = Vec::new();
    lines.push("```mermaid".to_string());
    lines.push("graph BT".to_string());

    for (child, parent) in &edges {
        lines.push(format!(
            "    {}[\"{}\"] --> {}[\"{}\"]",
            sanitize_id(child),
            escape_mermaid(child),
            sanitize_id(parent),
            escape_mermaid(parent),
        ));
    }

    lines.push("```".to_string());
    lines.join("\n")
}

/// Generate a DOT inheritance hierarchy.
pub fn generate_inheritance_dot(graph: &LiquidGraph, filter: Option<&str>) -> String {
    let mut edges: Vec<(String, String)> = Vec::new();

    for node in graph.get_all_nodes() {
        for edge in graph.get_outgoing_edges(&node.id) {
            if edge.edge_type == EdgeType::Inherits {
                if let Some(tgt) = graph.get_node(&edge.target_id) {
                    edges.push((node.name.clone(), tgt.name.clone()));
                }
            }
        }
    }

    if let Some(target) = filter {
        edges.retain(|(child, parent)| child.contains(target) || parent.contains(target));
    }

    if edges.is_empty() {
        return "No inheritance relationships found.".to_string();
    }

    edges.sort();

    let mut lines: Vec<String> = Vec::new();
    lines.push("digraph inheritance {".to_string());
    lines.push("  rankdir=BT;".to_string());

    for (child, parent) in &edges {
        lines.push(format!(
            "  \"{}\" -> \"{}\";",
            escape_dot(child),
            escape_dot(parent)
        ));
    }

    lines.push("}".to_string());
    lines.join("\n")
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;
    use streamrag_core::models::{EntityType, GraphEdge, GraphNode};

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
        g.add_node(make_node("b", "bar", "src/utils.py", EntityType::Function));
        g.add_node(make_node("c", "baz", "src/main.py", EntityType::Function));
        g.add_edge(make_edge("a", "b", EdgeType::Calls));
        g.add_edge(make_edge("c", "a", EdgeType::Calls));
        g
    }

    #[test]
    fn test_sanitize_id() {
        assert_eq!(sanitize_id("src/lib.py"), "src_lib_py");
        assert_eq!(sanitize_id("my-file"), "my_file");
        assert_eq!(sanitize_id("Class.method"), "Class_method");
    }

    #[test]
    fn test_basename() {
        assert_eq!(basename("src/lib.py"), "lib.py");
        assert_eq!(basename("lib.py"), "lib.py");
        assert_eq!(basename("a/b/c/d.rs"), "d.rs");
    }

    #[test]
    fn test_generate_mermaid_full() {
        let g = make_test_graph();
        let output = generate_mermaid(&g, None);
        assert!(output.contains("```mermaid"));
        assert!(output.contains("graph LR"));
        assert!(output.contains("```"));
        // Should have edges between files
        assert!(output.contains("-->"));
    }

    #[test]
    fn test_generate_mermaid_filtered() {
        let g = make_test_graph();
        let output = generate_mermaid(&g, Some("lib.py"));
        assert!(output.contains("```mermaid"));
        assert!(output.contains("graph LR"));
    }

    #[test]
    fn test_generate_dot_full() {
        let g = make_test_graph();
        let output = generate_dot(&g, None);
        assert!(output.contains("digraph file_deps {"));
        assert!(output.contains("rankdir=LR;"));
        assert!(output.contains("->"));
        assert!(output.contains("}"));
    }

    #[test]
    fn test_generate_dot_filtered() {
        let g = make_test_graph();
        let output = generate_dot(&g, Some("lib.py"));
        assert!(output.contains("digraph file_deps {"));
    }

    #[test]
    fn test_generate_entity_mermaid() {
        let g = make_test_graph();
        let output = generate_entity_mermaid(&g, "foo", 2);
        assert!(output.contains("```mermaid"));
        assert!(output.contains("graph LR"));
        // Should contain the "calls" edge label
        assert!(output.contains("calls"));
    }

    #[test]
    fn test_generate_entity_mermaid_not_found() {
        let g = make_test_graph();
        let output = generate_entity_mermaid(&g, "nonexistent", 2);
        assert!(output.contains("No entity found"));
    }

    #[test]
    fn test_generate_entity_dot() {
        let g = make_test_graph();
        let output = generate_entity_dot(&g, "foo", 2);
        assert!(output.contains("digraph call_graph {"));
        assert!(output.contains("rankdir=LR;"));
    }

    #[test]
    fn test_generate_inheritance_mermaid() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "Base", "src/base.py", EntityType::Class));
        g.add_node(make_node("b", "Child", "src/child.py", EntityType::Class));
        g.add_edge(make_edge("b", "a", EdgeType::Inherits));

        let output = generate_inheritance_mermaid(&g, None);
        assert!(output.contains("```mermaid"));
        assert!(output.contains("graph BT"));
        assert!(output.contains("Child"));
        assert!(output.contains("Base"));
    }

    #[test]
    fn test_generate_inheritance_mermaid_filtered() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "Base", "src/base.py", EntityType::Class));
        g.add_node(make_node("b", "Child", "src/child.py", EntityType::Class));
        g.add_node(make_node("c", "Other", "src/other.py", EntityType::Class));
        g.add_node(make_node("d", "Sub", "src/sub.py", EntityType::Class));
        g.add_edge(make_edge("b", "a", EdgeType::Inherits));
        g.add_edge(make_edge("d", "c", EdgeType::Inherits));

        let output = generate_inheritance_mermaid(&g, Some("Base"));
        assert!(output.contains("Base"));
        assert!(output.contains("Child"));
        assert!(!output.contains("Other"));
        assert!(!output.contains("Sub"));
    }

    #[test]
    fn test_generate_inheritance_dot() {
        let mut g = LiquidGraph::new();
        g.add_node(make_node("a", "Base", "src/base.py", EntityType::Class));
        g.add_node(make_node("b", "Child", "src/child.py", EntityType::Class));
        g.add_edge(make_edge("b", "a", EdgeType::Inherits));

        let output = generate_inheritance_dot(&g, None);
        assert!(output.contains("digraph inheritance {"));
        assert!(output.contains("rankdir=BT;"));
        assert!(output.contains("\"Child\" -> \"Base\""));
    }

    #[test]
    fn test_generate_inheritance_empty() {
        let g = LiquidGraph::new();
        let output = generate_inheritance_mermaid(&g, None);
        assert_eq!(output, "No inheritance relationships found.");

        let output = generate_inheritance_dot(&g, None);
        assert_eq!(output, "No inheritance relationships found.");
    }

    #[test]
    fn test_bfs_files() {
        let mut edges = BTreeSet::new();
        edges.insert(("a.py".to_string(), "b.py".to_string()));
        edges.insert(("b.py".to_string(), "c.py".to_string()));
        edges.insert(("c.py".to_string(), "d.py".to_string()));

        let reachable = bfs_files("a.py", &edges, 1);
        assert!(reachable.contains("a.py"));
        assert!(reachable.contains("b.py"));
        assert!(!reachable.contains("c.py"));

        let reachable = bfs_files("a.py", &edges, 2);
        assert!(reachable.contains("c.py"));
        assert!(!reachable.contains("d.py"));

        let reachable = bfs_files("a.py", &edges, 3);
        assert!(reachable.contains("d.py"));
    }

    #[test]
    fn test_empty_graph_mermaid() {
        let g = LiquidGraph::new();
        let output = generate_mermaid(&g, None);
        assert!(output.contains("```mermaid"));
        assert!(output.contains("graph LR"));
        assert!(output.contains("```"));
    }

    #[test]
    fn test_empty_graph_dot() {
        let g = LiquidGraph::new();
        let output = generate_dot(&g, None);
        assert!(output.contains("digraph file_deps {"));
        assert!(output.contains("}"));
    }
}
