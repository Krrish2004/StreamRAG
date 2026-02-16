# StreamRAG Rust Implementation Design

**Date:** 2026-02-15
**Status:** Approved
**Scope:** Full standalone Rust rewrite of StreamRAG (~7,800 lines Python -> Rust)

## Goal

Complete Rust replacement of StreamRAG. Single binary (`streamrag`) with clap subcommands. No Python dependency. Ships alongside existing Python code in the same repo under `rust/`.

## Decisions

- **Architecture:** Cargo workspace with 7 layered crates
- **Rust parsing:** `syn` crate (full AST, analogous to Python's `ast` module)
- **Other languages:** Regex-based extractors (port of Python regex extractors)
- **Integration:** Single binary with subcommands, hooks.json calls `streamrag hook <name>`
- **Async runtime:** tokio (daemon only)
- **Storage format:** JSON v3, compatible with existing Python serialization

---

## Directory Structure

```
StreamRAG/
├── streamrag/              # Existing Python (untouched)
├── rust/                   # Rust workspace root
│   ├── Cargo.toml          # Workspace manifest
│   ├── Cargo.lock
│   ├── crates/
│   │   ├── streamrag-core/
│   │   │   ├── Cargo.toml
│   │   │   └── src/
│   │   │       ├── lib.rs
│   │   │       ├── models.rs
│   │   │       ├── graph.rs
│   │   │       ├── bridge.rs
│   │   │       ├── builtins.rs
│   │   │       └── classify.rs
│   │   │
│   │   ├── streamrag-extract/
│   │   │   ├── Cargo.toml
│   │   │   └── src/
│   │   │       ├── lib.rs
│   │   │       ├── traits.rs
│   │   │       ├── registry.rs
│   │   │       ├── regex_base.rs
│   │   │       ├── rust_lang.rs
│   │   │       ├── python.rs
│   │   │       ├── typescript.rs
│   │   │       ├── javascript.rs
│   │   │       ├── cpp.rs
│   │   │       ├── c_lang.rs
│   │   │       ├── java.rs
│   │   │       └── builtins.rs
│   │   │
│   │   ├── streamrag-v2/
│   │   │   ├── Cargo.toml
│   │   │   └── src/
│   │   │       ├── lib.rs
│   │   │       ├── operations.rs
│   │   │       ├── versioned_graph.rs
│   │   │       ├── hierarchical_graph.rs
│   │   │       ├── bounded_propagator.rs
│   │   │       ├── shadow_ast.rs
│   │   │       ├── semantic_path.rs
│   │   │       ├── debouncer.rs
│   │   │       └── context_stabilizer.rs
│   │   │
│   │   ├── streamrag-query/
│   │   │   ├── Cargo.toml
│   │   │   └── src/
│   │   │       ├── lib.rs
│   │   │       ├── commands.rs
│   │   │       ├── smart_query.rs
│   │   │       └── visualize.rs
│   │   │
│   │   ├── streamrag-storage/
│   │   │   ├── Cargo.toml
│   │   │   └── src/
│   │   │       ├── lib.rs
│   │   │       ├── serialize.rs
│   │   │       └── paths.rs
│   │   │
│   │   ├── streamrag-daemon/
│   │   │   ├── Cargo.toml
│   │   │   └── src/
│   │   │       ├── lib.rs
│   │   │       ├── server.rs
│   │   │       ├── protocol.rs
│   │   │       └── client.rs
│   │   │
│   │   └── streamrag-hooks/
│   │       ├── Cargo.toml
│   │       └── src/
│   │           ├── lib.rs
│   │           ├── on_file_change.rs
│   │           ├── pre_read_context.rs
│   │           ├── pre_explore_redirect.rs
│   │           ├── pre_user_prompt.rs
│   │           └── pre_compact.rs
│   │
│   └── src/
│       └── main.rs
```

---

## Crate Dependency Graph

```
streamrag (binary)
  ├── streamrag-hooks
  │     ├── streamrag-core
  │     ├── streamrag-extract
  │     ├── streamrag-storage
  │     ├── streamrag-query
  │     └── streamrag-daemon
  ├── streamrag-daemon
  │     ├── streamrag-core
  │     ├── streamrag-extract
  │     ├── streamrag-storage
  │     ├── streamrag-query
  │     └── streamrag-v2
  ├── streamrag-query
  │     └── streamrag-core
  ├── streamrag-v2
  │     └── streamrag-core
  ├── streamrag-extract
  │     └── streamrag-core
  └── streamrag-storage
        └── streamrag-core
```

---

## Crate 1: streamrag-core

### models.rs

```rust
use serde::{Deserialize, Serialize};
use std::collections::HashMap;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ASTEntity {
    pub entity_type: EntityType,
    pub name: String,
    pub line_start: u32,
    pub line_end: u32,
    pub signature_hash: String,
    pub structure_hash: String,
    pub calls: Vec<String>,
    pub uses: Vec<String>,
    pub inherits: Vec<String>,
    pub imports: Vec<(String, String)>,
    pub type_refs: Vec<String>,
    pub type_context: HashMap<String, String>,
    pub params: Vec<String>,
    pub decorators: Vec<String>,
    pub old_name: Option<String>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EntityType {
    Function,
    Class,
    Variable,
    Import,
    ModuleCode,
}

impl EntityType {
    pub fn as_str(&self) -> &'static str {
        match self {
            Self::Function => "function",
            Self::Class => "class",
            Self::Variable => "variable",
            Self::Import => "import",
            Self::ModuleCode => "module_code",
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GraphNode {
    pub id: String,
    pub node_type: EntityType,
    pub name: String,
    pub file_path: String,
    pub line_start: u32,
    pub line_end: u32,
    pub properties: HashMap<String, serde_json::Value>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GraphEdge {
    pub source_id: String,
    pub target_id: String,
    pub edge_type: EdgeType,
    pub properties: HashMap<String, serde_json::Value>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EdgeType {
    Calls,
    Imports,
    Inherits,
    Uses,
    UsesType,
    Defines,
    DecoratedBy,
}

#[derive(Debug, Clone)]
pub struct CodeChange {
    pub file_path: String,
    pub old_content: String,
    pub new_content: String,
    pub cursor_position: (u32, u32),
    pub change_type: ChangeType,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ChangeType { Insert, Delete, Replace }

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GraphOperation {
    pub op_type: OpType,
    pub node_id: String,
    pub node_type: EntityType,
    pub properties: HashMap<String, serde_json::Value>,
    pub edges: Vec<(String, EdgeType)>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum OpType { AddNode, RemoveNode, UpdateNode }

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Confidence { None, Low, Medium, High }

pub fn generate_node_id(file_path: &str, entity_type: EntityType, name: &str) -> String {
    use sha2::{Sha256, Digest};
    let raw = format!("{}:{}:{}", file_path, entity_type.as_str(), name);
    let hash = Sha256::digest(raw.as_bytes());
    hex::encode(&hash[..8])
}
```

### graph.rs

Port of `streamrag/graph.py` — LiquidGraph with 6 indexes.

```rust
pub struct LiquidGraph {
    nodes: HashMap<String, GraphNode>,
    nodes_by_file: HashMap<String, HashSet<String>>,
    nodes_by_type: HashMap<EntityType, HashSet<String>>,
    nodes_by_name: HashMap<String, HashSet<String>>,
    outgoing_edges: HashMap<String, Vec<GraphEdge>>,
    incoming_edges: HashMap<String, Vec<GraphEdge>>,
}
```

Methods (all map 1:1 from Python):
- `add_node(&mut self, node: GraphNode)`
- `remove_node(&mut self, id: &str) -> Option<GraphNode>` — cascade-removes edges
- `add_edge(&mut self, edge: GraphEdge)`
- `remove_edge(&mut self, source: &str, target: &str, edge_type: EdgeType) -> Option<GraphEdge>`
- `get_node(&self, id: &str) -> Option<&GraphNode>`
- `get_node_by_name(&self, name: &str) -> Option<&GraphNode>`
- `get_nodes_by_file(&self, path: &str) -> Vec<&GraphNode>`
- `get_all_nodes(&self) -> Vec<&GraphNode>`
- `get_all_edges(&self) -> Vec<&GraphEdge>`
- `get_outgoing_edges(&self, id: &str) -> Vec<&GraphEdge>`
- `get_incoming_edges(&self, id: &str) -> Vec<&GraphEdge>`
- `query(&self, file: Option<&str>, entity_type: Option<EntityType>, name: Option<&str>) -> Vec<&GraphNode>` — set intersection
- `query_regex(&self, pattern: &str, ...) -> Result<Vec<&GraphNode>>`
- `traverse(&self, start: &str, edge_types: Option<&[EdgeType]>, direction: Direction, max_depth: u32) -> Vec<(&GraphNode, u32)>` — BFS
- `find_dead_code(&self, ...) -> Vec<&GraphNode>` — nodes with no incoming edges, excludes entry points/tests/framework/properties/polymorphic overrides
- `find_cycles(&self, exclude_tests: bool) -> Vec<Vec<String>>` — iterative DFS on file-level adjacency, normalize + dedupe + filter supersets
- `find_path(&self, source: &str, target: &str, ...) -> Option<Vec<String>>` — BFS shortest path
- `is_reachable(&self, source: &str, target: &str, ...) -> bool`
- `compute_hash(&self) -> String` — SHA256 of sorted node+edge strings
- `snapshot(&self) -> LiquidGraph` — deep clone

Reference: `streamrag/graph.py` (576 lines)

### bridge.rs

Port of `streamrag/bridge.py` — DeltaGraphBridge (1188 lines).

```rust
pub struct DeltaGraphBridge {
    pub graph: LiquidGraph,
    file_contents: HashMap<String, String>,       // max MAX_FILE_CONTENTS (500)
    tracked_files: HashSet<String>,
    dependency_index: HashMap<String, HashSet<String>>,
    module_file_index: HashMap<String, String>,
    module_file_collisions: HashSet<String>,
    last_confidence: Confidence,
    resolution_stats: ResolutionStats,
    registry: Option<ExtractorRegistry>,
    versioned: Option<VersionedGraph>,
    hierarchical: Option<HierarchicalGraph>,
    propagator: Option<BoundedPropagator>,
    propagating: bool,
}
```

Key methods:
- `process_change(&mut self, change: CodeChange) -> Vec<GraphOperation>` — 10-step pipeline:
  1. Semantic gate (compare entity signature sets)
  2. Compute delta (added, removed, modified with rename detection)
  3. Process removals first (capture callers before removal)
  4. Process additions (imports first, reverse import sweep)
  5. Process modifications (rename = remove old + add new, body change = update in place + clear stale edges)
  6. Two-pass edge resolution
  7. Update caches (file_contents, tracked_files, evict if >500)
  8. Record in versioned graph
  9. Bounded propagation
  10. Track in hierarchical graph
- `is_semantic_change(&self, old: &str, new: &str, path: &str) -> bool`
- `compute_delta(&self, path: &str, old: &str, new: &str) -> (Vec<ASTEntity>, Vec<ASTEntity>, Vec<ASTEntity>)`
- `_find_target_node(&self, name: &str, current_file: &str, expected_type: EntityType) -> Option<&GraphNode>` — 8-tier priority resolution with import-context disambiguation
- `_create_first_pass_edges(...)` — within-file edge creation
- `_resolve_pending_edges(...)` — cross-file edge resolution
- `_find_import_target(...)` — module path resolution, re-export chain following
- `_expand_star_import(...)` — `from X import *` expansion
- `_follow_import_chain(...)` — re-export chain traversal (max 5 hops)
- `_find_in_parent_classes(...)` — inheritance chain method lookup (max 5 levels)
- `get_affected_files(&self, file: &str, entity: &str, max_depth: u32) -> Vec<String>` — 3-phase BFS
- `remove_file(&mut self, path: &str) -> Vec<GraphOperation>`
- `get_module_exports(&self, path: &str) -> Vec<String>`
- `snapshot(&self) -> DeltaGraphBridge`

Reference: `streamrag/bridge.py` (1188 lines)

### builtins.rs

Port of `streamrag/models.py` constants:
- `BUILTINS: HashSet<&'static str>` — ~85 Python built-in names
- `COMMON_ATTR_METHODS: HashSet<&'static str>` — ~100 common methods
- `STDLIB_MODULES: HashSet<&'static str>` — ~140 Python stdlib modules
- `KNOWN_EXTERNAL_PACKAGES: HashSet<&'static str>` — ~70 third-party packages
- `FRAMEWORK_DEAD_CODE_PATTERNS: &[&str]` — `["test_", "visit_", "setUp", "tearDown"]`

Use `phf` crate or `once_cell::Lazy<HashSet>` for compile-time sets.

### classify.rs

Port of `streamrag/models.py` functions:
- `SUPPORTED_EXTENSIONS: &[&str]` — 18 extensions
- `is_test_file(path: &str) -> bool` — multi-language test file detection

---

## Crate 2: streamrag-extract

### traits.rs

```rust
pub trait LanguageExtractor: Send + Sync {
    fn can_handle(&self, file_path: &str) -> bool;
    fn extract(&self, source: &str, file_path: &str) -> Vec<ASTEntity>;
    fn language_id(&self) -> &'static str;
    fn supported_extensions(&self) -> &[&'static str];
}
```

### registry.rs

```rust
pub struct ExtractorRegistry {
    extractors: Vec<Box<dyn LanguageExtractor>>,
    extension_cache: HashMap<String, usize>,
}

impl ExtractorRegistry {
    pub fn register(&mut self, extractor: Box<dyn LanguageExtractor>);
    pub fn get_extractor(&self, file_path: &str) -> Option<&dyn LanguageExtractor>;
    pub fn can_handle(&self, file_path: &str) -> bool;
    pub fn supported_languages(&self) -> Vec<&str>;
}

pub fn create_default_registry() -> ExtractorRegistry;
```

### regex_base.rs

Shared infrastructure for regex-based extractors. Port of `streamrag/languages/regex_base.py` (360 lines).

```rust
pub trait RegexExtractorImpl {
    fn declaration_patterns(&self) -> &[(EntityType, &[&Lazy<Regex>])];
    fn import_patterns(&self) -> &[&Lazy<Regex>];
    fn parse_import_match(&self, caps: &regex::Captures) -> Vec<(String, String)>;
    fn builtin_names(&self) -> &HashSet<&'static str>;
    fn common_methods(&self) -> &HashSet<&'static str>;
}
```

Shared functions:
- `strip_comments_and_strings(source: &str) -> String` — regex replace preserving line numbers
- `find_body_end(lines: &[&str], start: usize) -> usize` — brace counting
- `extract_calls(body: &str, builtins: &HashSet<&str>, common: &HashSet<&str>) -> Vec<String>`
- `apply_scoping(entities: &mut Vec<ASTEntity>)` — nest methods in classes
- `compute_signature_hash(text: &str) -> String`
- `compute_structure_hash(text: &str, name: &str) -> String`
- `extract_entities(source: &str, extractor: &dyn RegexExtractorImpl) -> Vec<ASTEntity>` — full pipeline

### rust_lang.rs — syn-based AST extractor

```rust
use syn::{self, visit::Visit};

pub struct RustExtractor;
// language_id = "rust", extensions = [".rs"]

struct RustVisitor {
    file_path: String,
    entities: Vec<ASTEntity>,
    scope_chain: Vec<String>,
}

impl<'ast> Visit<'ast> for RustVisitor {
    fn visit_item_fn(&mut self, node: &'ast syn::ItemFn);
    fn visit_impl_item_fn(&mut self, node: &'ast syn::ImplItemFn);
    fn visit_item_struct(&mut self, node: &'ast syn::ItemStruct);
    fn visit_item_enum(&mut self, node: &'ast syn::ItemEnum);
    fn visit_item_trait(&mut self, node: &'ast syn::ItemTrait);
    fn visit_item_impl(&mut self, node: &'ast syn::ItemImpl);
    fn visit_item_use(&mut self, node: &'ast syn::ItemUse);
    fn visit_item_mod(&mut self, node: &'ast syn::ItemMod);
    fn visit_item_type(&mut self, node: &'ast syn::ItemType);
    fn visit_item_const(&mut self, node: &'ast syn::ItemConst);
    fn visit_item_static(&mut self, node: &'ast syn::ItemStatic);
    fn visit_item_macro(&mut self, node: &'ast syn::ItemMacro);
}
```

Extracts:
- Functions: name, params, return type, async/unsafe/pub, generics, attributes
- Structs/Enums: name, fields, derives, generics
- Traits: name, supertraits (inherits), methods
- Impl blocks: trait-for-type, methods (scoped as `Type.method`)
- Use statements: full path resolution, aliases
- Modules: push scope chain
- Constants/Statics: name, type
- Macros: macro_rules name
- Call extraction: walk function bodies for `ExprCall`, `ExprMethodCall`
- Type references: walk type annotations for paths

### python.rs — regex-based (no Python ast in Rust)

Port of Python regex patterns. Patterns:
- `(async )?def (?P<name>\w+)\s*\(` — functions
- `class (?P<name>\w+)\s*(\([^)]*\))?:` — classes
- `(from [\w.]+\s+)?import\s+` — imports

### typescript.rs — regex-based

Port of `streamrag/languages/typescript.py` (182 lines). Patterns for:
functions, arrow functions, classes, interfaces, enums, type aliases, methods.
Import patterns: named, default, star, require.
Type reference extraction: `: Type`, `<Type>`.
JSX component extraction: `<Component`.
Builtins: TS_BUILTINS (60+), TS_COMMON_METHODS (70+), TS_TYPE_BUILTINS (30+).

### javascript.rs — extends typescript

Port of `streamrag/languages/javascript.py` (39 lines). Subsets TypeScript:
no interfaces, enums, type aliases, type references.

### cpp.rs — regex-based

Port of `streamrag/languages/cpp.py` (154 lines). Patterns for:
functions (with templates/qualifiers), constructors/destructors, classes, structs,
enums (class), namespaces, using aliases, typedefs.
Handles raw strings: `R"delim(...)delim"`.
Builtins: CPP_BUILTINS (130+), CPP_COMMON_METHODS (50+).

### c_lang.rs — regex-based

Port of `streamrag/languages/c.py` (115 lines). Patterns for:
functions, structs, enums, unions, typedefs, #define macros.
Builtins: C_BUILTINS (100+), C_COMMON_METHODS (empty).

### java.rs — regex-based

Port of `streamrag/languages/java.py` (196 lines). Patterns for:
classes, interfaces, enums, records, annotation types, methods, constructors.
Java modifiers prefix. Annotation decorators. Type reference extraction.
Builtins: JAVA_BUILTINS (100+), JAVA_COMMON_METHODS (100+), JAVA_TYPE_BUILTINS (30+).

### builtins.rs

Port of `streamrag/languages/builtins.py` (333 lines). All per-language builtin sets as
`HashSet<&'static str>` via `once_cell::Lazy` or `phf`.

---

## Crate 3: streamrag-v2

### operations.rs

Port of `streamrag/v2/operations.py` (278 lines).

```rust
pub trait GraphOp: Send + Sync {
    fn apply(&mut self, graph: &mut LiquidGraph) -> bool;
    fn inverse(&self) -> Box<dyn GraphOp>;
}
```

9 op types: AddNode, RemoveNode, UpdateNode, RenameNode, MoveNode, AddEdge, RemoveEdge, RetargetEdge, SetNodeProperty.

OperationBatch: atomic all-or-nothing with rollback on first failure.

Key Rust note: state capture during `apply()` requires `&mut self`. Inverse returns `Box<dyn GraphOp>` (owned, heap-allocated). Rollback applies inverses in reverse order, best-effort (catches panics with `std::panic::catch_unwind` if needed, or just ignores errors).

### versioned_graph.rs

Port of `streamrag/v2/versioned_graph.py` (292 lines).

```rust
pub struct VersionedGraph {
    inner: Mutex<VersionedGraphInner>,
}

struct VersionedGraphInner {
    version: u64,
    version_vector: HashMap<String, u64>,
    operation_log: VecDeque<(u64, f64, GraphOperation)>,
    max_log_size: usize, // 1000
}

pub enum ConflictType { Deletion, Rename, ConcurrentEdit }
pub enum ConflictSeverity { Error, Warning }
pub struct Conflict { ... }
pub struct SessionResult { status: String, drift: u64, conflicts: Vec<Conflict>, can_apply: bool }

pub struct AISessionManager {
    vg: Arc<VersionedGraph>,
    sessions: HashMap<String, AISession>,
    max_age_seconds: f64,  // 300
    max_active: usize,     // 10
}
```

### hierarchical_graph.rs

Port of `streamrag/v2/hierarchical_graph.py` (170 lines).

```rust
pub enum Zone { Hot, Warm, Cold }

pub struct HierarchicalGraphConfig {
    pub max_hot_files: usize,    // 10
    pub max_warm_files: usize,   // 50
    pub warm_delay_ms: f64,      // 100.0
    pub cold_stale_seconds: f64, // 300.0
}

pub struct FileState {
    pub file_path: String,
    pub zone: Zone,
    pub is_open: bool,
    pub last_access: f64,
    pub last_update: f64,
    pub priority: f64,
}

pub struct HierarchicalGraph { ... }
```

Methods: open_file, close_file, access_file, get_zone, get_update_priority,
get_files_by_zone, _promote_to_zone, _evict_hot_if_needed.

### bounded_propagator.rs

Port of `streamrag/v2/bounded_propagator.py` (218 lines).

```rust
pub struct PropagatorConfig {
    pub max_sync_updates: usize,    // 5
    pub max_async_updates: usize,   // 50
    pub max_depth: u32,             // 3
    pub sync_timeout_ms: f64,       // 50.0
    pub open_file_boost: f64,       // 100.0
    pub recent_edit_boost: f64,     // 50.0
    pub test_file_penalty: f64,     // 30.0
    pub depth_penalty: f64,         // 20.0
}

pub struct PropagationResult {
    pub sync_processed: Vec<String>,
    pub async_queued: Vec<String>,
    pub deferred: Vec<String>,
    pub total_affected: usize,
    pub sync_time_ms: f64,
}
```

Uses `BinaryHeap<Reverse<PendingPropagation>>` for min-heap.
3-phase: sync (bounded by timeout), async (queued), deferred (discarded).

### shadow_ast.rs

Port of `streamrag/v2/shadow_ast.py` (220 lines).

Binary search over lines to find parseable regions. For Rust files, uses `syn::parse_str`
instead of Python's `ast.parse`. Regex fallback for broken code.

```rust
pub struct ParseRegion {
    pub start_line: u32,
    pub end_line: u32,
    pub status: ParseStatus,
    pub entities: Vec<ASTEntity>,
    pub confidence: f64,
    pub source: String,
}

pub enum ParseStatus { Valid, Invalid }

pub struct ShadowAST;
pub struct IncrementalShadowAST {
    region_cache: HashMap<(u32, u32), ParseRegion>,
    last_source: Option<String>,
}
```

### semantic_path.rs

Port of `streamrag/v2/semantic_path.py` (204 lines).

```rust
#[derive(Debug, Clone, Hash, Eq, PartialEq)]
pub struct SemanticPath {
    pub file_path: String,
    pub scope_chain: Vec<String>,
    pub entity_type: EntityType,
    pub name: String,
    pub signature_hash: String,
    pub line_start: u32,
    pub line_end: u32,
}

impl SemanticPath {
    pub fn fqn(&self) -> String;
    pub fn unique_id(&self) -> String;
    pub fn scope_depth(&self) -> usize;
}

pub fn find_entity_at_position(paths: &[SemanticPath], line: u32) -> Option<&SemanticPath>;
pub fn resolve_name(name: &str, scope_chain: &[String], paths: &[SemanticPath]) -> Option<&SemanticPath>;
```

ScopeAwareExtractor uses `syn::visit` for Rust (or regex for other languages).

### debouncer.rs

Port of `streamrag/v2/debouncer.py` (172 lines).

```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum DebounceTier {
    BufferOnly = -1,
    Character = 0,
    Token = 1,       // 50ms
    Statement = 2,   // 200ms
    Semantic = 3,    // 500ms
}

pub struct AdaptiveDebouncer {
    buffer: VecDeque<char>,      // max 1000
    bracket_depth: i32,
    in_string: bool,
    string_char: Option<char>,
    last_char_time: Option<f64>, // ms
    current_line: String,
    total_keystrokes: u64,
    tier_triggers: HashMap<DebounceTier, u64>,
    batches_emitted: u64,
}
```

### context_stabilizer.rs

Port of `streamrag/v2/context_stabilizer.py` (190 lines).

```rust
pub struct ContextStabilizer {
    stability_window_ms: f64,  // 300
    cached_stable: Option<StableContext>,
    last_rebuild_time: f64,
    min_token_length: usize,   // 2
}

pub struct AdaptiveContextStabilizer {
    base: ContextStabilizer,
    min_window: f64,           // 100
    max_window: f64,           // 500
    fast_threshold: f64,       // 100
    slow_threshold: f64,       // 500
    last_keystroke_time: f64,
}
```

---

## Crate 4: streamrag-query

### commands.rs

Port of `scripts/query_graph.py` — 16 query commands.

```rust
pub enum QueryCommand {
    Callers(String),
    Callees(String),
    Deps(String),
    Rdeps(String),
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

pub fn execute(cmd: &QueryCommand, graph: &LiquidGraph, bridge: &DeltaGraphBridge) -> QueryResult;
```

### smart_query.rs

Port of `streamrag/smart_query.py` (236 lines) — 30+ NL regex patterns.

### visualize.rs

Mermaid and DOT graph output for file/entity/inheritance visualizations.

---

## Crate 5: streamrag-storage

### serialize.rs

```rust
#[derive(Serialize, Deserialize)]
struct GraphSnapshot {
    version: u32,  // 3
    nodes: Vec<GraphNode>,
    edges: Vec<GraphEdge>,
    metadata: SnapshotMetadata,
}

pub fn save(graph: &LiquidGraph, session: &str) -> Result<(), StorageError>;
pub fn load(session: &str) -> Result<LiquidGraph, StorageError>;
```

### paths.rs

```rust
pub fn graph_dir() -> PathBuf;   // ~/.claude/streamrag/
pub fn graph_path(session: &str) -> PathBuf;
pub fn socket_path(session: &str) -> PathBuf;
```

---

## Crate 6: streamrag-daemon

### server.rs

```rust
pub struct StreamRAGDaemon {
    bridge: Arc<Mutex<DeltaGraphBridge>>,
    socket_path: PathBuf,
}

impl StreamRAGDaemon {
    pub async fn start(&self) -> Result<()>;
    pub async fn handle_connection(&self, stream: UnixStream) -> Result<()>;
    pub async fn handle_request(&self, req: Request) -> Response;
}
```

### protocol.rs

JSON-line IPC protocol over Unix socket. Same as Python daemon.

```rust
#[derive(Serialize, Deserialize)]
pub enum Request {
    ProcessChange { file_path: String, old_content: String, new_content: String },
    Query { command: String, args: Vec<String> },
    GetStats,
    Shutdown,
}

#[derive(Serialize, Deserialize)]
pub struct Response {
    pub status: String,
    pub data: serde_json::Value,
}
```

### client.rs

```rust
pub struct DaemonClient { socket_path: PathBuf }

impl DaemonClient {
    pub fn connect(&self) -> Result<UnixStream>;
    pub fn send(&self, req: &Request) -> Result<Response>;
    pub fn is_running(&self) -> bool;
}
```

---

## Crate 7: streamrag-hooks

Port of `hooks/scripts/*.py`. Each hook reads env/stdin, talks to daemon or direct bridge, outputs JSON to stdout.

### on_file_change.rs

PostToolUse handler for Edit/Write/MultiEdit/NotebookEdit.
Reads `TOOL_INPUT` env, extracts file_path, reads file content, sends to daemon.

### pre_read_context.rs

PreToolUse handler for Read.
Enriches file reads with callers/callees/dependencies from graph.
Outputs `{ "suppressOutput": false, "message": "..." }`.

### pre_explore_redirect.rs

PreToolUse handler for Task/Grep.
Suggests graph queries instead of blind exploration.

### pre_user_prompt.rs

UserPromptSubmit handler.
Injects graph context summary into prompt.

### pre_compact.rs

Stop handler.
Persists graph to disk before session ends.

---

## CLI Binary

```rust
use clap::{Parser, Subcommand};

#[derive(Parser)]
#[command(name = "streamrag")]
struct Cli {
    #[command(subcommand)]
    command: Commands,
}

#[derive(Subcommand)]
enum Commands {
    Hook { #[command(subcommand)] hook: HookCommand },
    Query { #[command(subcommand)] query: QuerySubcommand },
    Daemon { #[command(subcommand)] action: DaemonAction },
    Init { path: PathBuf },
    Dump,
}

#[derive(Subcommand)]
enum HookCommand {
    OnFileChange,
    PreReadContext,
    PreExploreRedirect,
    PreUserPrompt,
    PreCompact,
}

#[derive(Subcommand)]
enum DaemonAction {
    Start,
    Stop,
    Status,
}
```

---

## External Crate Dependencies

| Crate | Version | Used by | Purpose |
|-------|---------|---------|---------|
| serde | 1 | core, v2, query, storage, daemon, hooks | Serialization |
| serde_json | 1 | core, v2, query, storage, daemon, hooks | JSON |
| sha2 | 0.10 | core, extract | SHA256 hashing |
| hex | 0.4 | core, extract | Hex encoding |
| regex | 1 | core, extract, query | Regex patterns |
| once_cell | 1 | extract, query | Lazy static initialization |
| syn | 2 (full, visit) | extract | Rust AST parsing |
| quote | 1 | extract | AST stringification |
| clap | 4 (derive) | binary | CLI parsing |
| tokio | 1 (full) | daemon, binary | Async runtime |
| dirs | 5 | storage | Home directory resolution |

Zero external dependencies for core graph logic. Total: 11 crates.

---

## hooks.json Update

```json
{
  "hooks": {
    "PostToolUse": [{
      "matcher": "Edit|Write|MultiEdit|NotebookEdit",
      "hooks": [{
        "type": "command",
        "command": "${CLAUDE_PLUGIN_ROOT}/rust/target/release/streamrag hook on-file-change",
        "timeout": 10
      }]
    }],
    "PreToolUse": [
      {
        "matcher": "Read",
        "hooks": [{
          "type": "command",
          "command": "${CLAUDE_PLUGIN_ROOT}/rust/target/release/streamrag hook pre-read-context",
          "timeout": 2
        }]
      },
      {
        "matcher": "Task",
        "hooks": [{
          "type": "command",
          "command": "${CLAUDE_PLUGIN_ROOT}/rust/target/release/streamrag hook pre-explore-redirect",
          "timeout": 3
        }]
      },
      {
        "matcher": "Grep",
        "hooks": [{
          "type": "command",
          "command": "${CLAUDE_PLUGIN_ROOT}/rust/target/release/streamrag hook pre-explore-redirect",
          "timeout": 3
        }]
      }
    ],
    "UserPromptSubmit": [{
      "hooks": [{
        "type": "command",
        "command": "${CLAUDE_PLUGIN_ROOT}/rust/target/release/streamrag hook pre-user-prompt",
        "timeout": 2
      }]
    }],
    "Stop": [{
      "hooks": [{
        "type": "command",
        "command": "${CLAUDE_PLUGIN_ROOT}/rust/target/release/streamrag hook pre-compact",
        "timeout": 10
      }]
    }]
  }
}
```

---

## Testing Strategy

1. **Unit tests** — inline `#[cfg(test)]` in every module
2. **Integration tests** — `rust/tests/` directory
3. **Python parity tests** — port all 597 Python tests, verify identical behavior
4. **Benchmarks** — compare against Python for process_change latency

---

## Implementation Order

1. `streamrag-core/models.rs` — types and enums
2. `streamrag-core/builtins.rs` + `classify.rs` — constants
3. `streamrag-core/graph.rs` — LiquidGraph with all indexes
4. `streamrag-extract/traits.rs` + `registry.rs` — extractor trait
5. `streamrag-extract/regex_base.rs` — shared regex infrastructure
6. `streamrag-extract/rust_lang.rs` — syn-based Rust extractor
7. `streamrag-extract/python.rs` through `java.rs` — regex extractors
8. `streamrag-core/bridge.rs` — DeltaGraphBridge
9. `streamrag-v2/*` — all v2 modules
10. `streamrag-storage/*` — serialization
11. `streamrag-query/*` — query engine
12. `streamrag-daemon/*` — Unix socket server
13. `streamrag-hooks/*` — hook implementations
14. `src/main.rs` — CLI binary
15. Tests and benchmarks
