use serde::{Deserialize, Serialize};
use std::collections::HashMap;

/// A code entity extracted from the AST.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ASTEntity {
    pub entity_type: EntityType,
    pub name: String,
    pub line_start: u32,
    pub line_end: u32,
    pub signature_hash: String,
    pub structure_hash: String,
    #[serde(default)]
    pub calls: Vec<String>,
    #[serde(default)]
    pub uses: Vec<String>,
    #[serde(default)]
    pub inherits: Vec<String>,
    #[serde(default)]
    pub imports: Vec<(String, String)>,
    #[serde(default)]
    pub type_refs: Vec<String>,
    #[serde(default)]
    pub type_context: HashMap<String, String>,
    #[serde(default)]
    pub params: Vec<String>,
    #[serde(default)]
    pub decorators: Vec<String>,
    #[serde(default)]
    pub old_name: Option<String>,
}

impl ASTEntity {
    pub fn new(entity_type: EntityType, name: String, line_start: u32, line_end: u32) -> Self {
        Self {
            entity_type,
            name,
            line_start,
            line_end,
            signature_hash: String::new(),
            structure_hash: String::new(),
            calls: Vec::new(),
            uses: Vec::new(),
            inherits: Vec::new(),
            imports: Vec::new(),
            type_refs: Vec::new(),
            type_context: HashMap::new(),
            params: Vec::new(),
            decorators: Vec::new(),
            old_name: None,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
#[derive(Default)]
pub enum EntityType {
    #[default]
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

impl std::fmt::Display for EntityType {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(self.as_str())
    }
}

impl std::str::FromStr for EntityType {
    type Err = String;

    fn from_str(s: &str) -> Result<Self, Self::Err> {
        match s {
            "function" => Ok(Self::Function),
            "class" => Ok(Self::Class),
            "variable" => Ok(Self::Variable),
            "import" => Ok(Self::Import),
            "module_code" => Ok(Self::ModuleCode),
            _ => Err(format!("unknown entity type: {}", s)),
        }
    }
}

/// A node in the code graph.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GraphNode {
    pub id: String,
    pub node_type: EntityType,
    pub name: String,
    pub file_path: String,
    pub line_start: u32,
    pub line_end: u32,
    #[serde(default)]
    pub properties: HashMap<String, serde_json::Value>,
}

/// A directed edge in the code graph.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GraphEdge {
    pub source_id: String,
    pub target_id: String,
    pub edge_type: EdgeType,
    #[serde(default)]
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

impl EdgeType {
    pub fn as_str(&self) -> &'static str {
        match self {
            Self::Calls => "calls",
            Self::Imports => "imports",
            Self::Inherits => "inherits",
            Self::Uses => "uses",
            Self::UsesType => "uses_type",
            Self::Defines => "defines",
            Self::DecoratedBy => "decorated_by",
        }
    }
}

impl std::fmt::Display for EdgeType {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(self.as_str())
    }
}

impl std::str::FromStr for EdgeType {
    type Err = String;

    fn from_str(s: &str) -> Result<Self, Self::Err> {
        match s {
            "calls" => Ok(Self::Calls),
            "imports" => Ok(Self::Imports),
            "inherits" => Ok(Self::Inherits),
            "uses" => Ok(Self::Uses),
            "uses_type" => Ok(Self::UsesType),
            "defines" => Ok(Self::Defines),
            "decorated_by" => Ok(Self::DecoratedBy),
            _ => Err(format!("unknown edge type: {}", s)),
        }
    }
}

/// Represents a code change event.
#[derive(Debug, Clone)]
pub struct CodeChange {
    pub file_path: String,
    pub old_content: String,
    pub new_content: String,
    pub cursor_position: (u32, u32),
    pub change_type: ChangeType,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ChangeType {
    Insert,
    Delete,
    Replace,
}

/// A graph mutation operation.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GraphOperation {
    pub op_type: OpType,
    pub node_id: String,
    #[serde(default)]
    pub node_type: EntityType,
    #[serde(default)]
    pub properties: HashMap<String, serde_json::Value>,
    #[serde(default)]
    pub edges: Vec<(String, EdgeType)>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum OpType {
    AddNode,
    RemoveNode,
    UpdateNode,
}

/// Generate a deterministic node ID from file path, entity type, and name.
/// SHA256("{file_path}:{entity_type}:{name}")[:16] (8 bytes hex = 16 chars).
pub fn generate_node_id(file_path: &str, entity_type: EntityType, name: &str) -> String {
    use sha2::{Digest, Sha256};
    let raw = format!("{}:{}:{}", file_path, entity_type.as_str(), name);
    let hash = Sha256::digest(raw.as_bytes());
    hex::encode(&hash[..8])
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_entity_type_roundtrip() {
        for et in [
            EntityType::Function,
            EntityType::Class,
            EntityType::Variable,
            EntityType::Import,
            EntityType::ModuleCode,
        ] {
            let s = et.as_str();
            let parsed: EntityType = s.parse().unwrap();
            assert_eq!(et, parsed);
        }
    }

    #[test]
    fn test_edge_type_roundtrip() {
        for et in [
            EdgeType::Calls,
            EdgeType::Imports,
            EdgeType::Inherits,
            EdgeType::Uses,
            EdgeType::UsesType,
            EdgeType::Defines,
            EdgeType::DecoratedBy,
        ] {
            let s = et.as_str();
            let parsed: EdgeType = s.parse().unwrap();
            assert_eq!(et, parsed);
        }
    }

    #[test]
    fn test_generate_node_id_deterministic() {
        let id1 = generate_node_id("src/main.rs", EntityType::Function, "main");
        let id2 = generate_node_id("src/main.rs", EntityType::Function, "main");
        assert_eq!(id1, id2);
        assert_eq!(id1.len(), 16);
    }

    #[test]
    fn test_generate_node_id_different_inputs() {
        let id1 = generate_node_id("src/main.rs", EntityType::Function, "main");
        let id2 = generate_node_id("src/main.rs", EntityType::Class, "Main");
        assert_ne!(id1, id2);
    }

    #[test]
    fn test_ast_entity_serde() {
        let entity = ASTEntity::new(EntityType::Function, "foo".to_string(), 1, 10);
        let json = serde_json::to_string(&entity).unwrap();
        let parsed: ASTEntity = serde_json::from_str(&json).unwrap();
        assert_eq!(parsed.name, "foo");
        assert_eq!(parsed.entity_type, EntityType::Function);
    }

    #[test]
    fn test_graph_node_serde() {
        let node = GraphNode {
            id: "abc123".to_string(),
            node_type: EntityType::Function,
            name: "test_fn".to_string(),
            file_path: "src/lib.rs".to_string(),
            line_start: 1,
            line_end: 10,
            properties: HashMap::new(),
        };
        let json = serde_json::to_string(&node).unwrap();
        let parsed: GraphNode = serde_json::from_str(&json).unwrap();
        assert_eq!(parsed.id, "abc123");
    }

    #[test]
    fn test_graph_edge_serde() {
        let edge = GraphEdge {
            source_id: "a".to_string(),
            target_id: "b".to_string(),
            edge_type: EdgeType::Calls,
            properties: HashMap::new(),
        };
        let json = serde_json::to_string(&edge).unwrap();
        let parsed: GraphEdge = serde_json::from_str(&json).unwrap();
        assert_eq!(parsed.edge_type, EdgeType::Calls);
    }

    #[test]
    fn test_graph_operation_minimal_serde() {
        let json = r#"{"op_type":"add_node","node_id":"x"}"#;
        let op: GraphOperation = serde_json::from_str(json).unwrap();
        assert_eq!(op.node_id, "x");
        assert_eq!(op.op_type, OpType::AddNode);
    }
}
