//! Semantic paths: fully qualified entity addressing with scope-aware extraction.
//!
//! Port of `streamrag/v2/semantic_path.py` (204 lines).
//!
//! Provides [`SemanticPath`] for uniquely identifying code entities and
//! [`ScopeAwareExtractor`] for extracting them from source. For Rust files,
//! uses `syn::visit` to walk the AST. For other languages, falls back to
//! regex-based extractors from `streamrag_extract`.

use sha2::{Digest, Sha256};
use streamrag_core::models::EntityType;
use streamrag_extract::registry::create_default_registry;
use syn::visit::Visit;

// ---------------------------------------------------------------------------
// Hashing
// ---------------------------------------------------------------------------

/// SHA256[:length] of text (hex-encoded).
fn sha256_short(text: &str, length: usize) -> String {
    let hash = Sha256::digest(text.as_bytes());
    let full = hex::encode(hash);
    full[..length.min(full.len())].to_string()
}

// ---------------------------------------------------------------------------
// SemanticPath
// ---------------------------------------------------------------------------

/// Fully qualified entity address.
///
/// Encodes file location, nesting scope, entity kind, name, and a
/// content-derived signature hash. Two paths with the same `unique_id`
/// represent the same logical entity with the same implementation.
#[derive(Debug, Clone, Hash, Eq, PartialEq)]
pub struct SemanticPath {
    /// File containing the entity.
    pub file_path: String,
    /// Nesting scope chain, e.g. `["UserService", "get_user"]` for a nested item.
    pub scope_chain: Vec<String>,
    /// Kind of entity (function, class, variable, import).
    pub entity_type: EntityType,
    /// Simple name of the entity.
    pub name: String,
    /// Content-derived signature hash.
    pub signature_hash: String,
    /// Start line (1-indexed).
    pub line_start: u32,
    /// End line (1-indexed, inclusive).
    pub line_end: u32,
}

impl SemanticPath {
    /// Fully qualified name: `file_path::scope::entity_type::name`.
    pub fn fqn(&self) -> String {
        if self.scope_chain.is_empty() {
            // Top-level entity: avoid double `::` separator
            format!(
                "{}::{}::{}",
                self.file_path,
                self.entity_type.as_str(),
                self.name
            )
        } else {
            let scope = self.scope_chain.join("::");
            format!(
                "{}::{}::{}::{}",
                self.file_path,
                scope,
                self.entity_type.as_str(),
                self.name
            )
        }
    }

    /// Unique identifier based on FQN and signature hash.
    pub fn unique_id(&self) -> String {
        sha256_short(&format!("{}::{}", self.fqn(), self.signature_hash), 16)
    }

    /// Nesting depth (0 = top-level).
    pub fn scope_depth(&self) -> usize {
        self.scope_chain.len()
    }
}

// ---------------------------------------------------------------------------
// Lookup helpers
// ---------------------------------------------------------------------------

/// LEGB-like name resolution: search from innermost to outermost scope.
///
/// Given a `name` and the current `scope_chain`, walks outward through
/// scope levels looking for a matching entity.
pub fn resolve_name<'a>(
    name: &str,
    scope_chain: &[String],
    paths: &'a [SemanticPath],
) -> Option<&'a SemanticPath> {
    for i in (0..=scope_chain.len()).rev() {
        let search_scope = &scope_chain[..i];
        for path in paths {
            if path.name == name && path.scope_chain == search_scope {
                return Some(path);
            }
        }
    }
    None
}

// ---------------------------------------------------------------------------
// ScopeAwareExtractor
// ---------------------------------------------------------------------------

/// Enhanced extractor that produces [`SemanticPath`] objects.
///
/// For Rust files, uses `syn::visit` to walk the AST with full scope tracking.
/// For other languages, delegates to the `streamrag_extract` registry and
/// wraps the resulting `ASTEntity` values as `SemanticPath`s.
pub struct ScopeAwareExtractor {
    file_path: String,
}

impl ScopeAwareExtractor {
    /// Create a new extractor for the given file.
    pub fn new(file_path: &str) -> Self {
        Self {
            file_path: file_path.to_string(),
        }
    }

    /// Extract all semantic paths from source code.
    pub fn extract(&self, source: &str) -> Vec<SemanticPath> {
        let file_path = &self.file_path;
        if source.trim().is_empty() {
            return Vec::new();
        }

        if file_path.ends_with(".rs") {
            self.extract_rust(source)
        } else {
            self.extract_via_registry(source)
        }
    }

    /// Rust extraction using `syn::visit`.
    fn extract_rust(&self, source: &str) -> Vec<SemanticPath> {
        let file = match syn::parse_file(source) {
            Ok(f) => f,
            Err(_) => return Vec::new(),
        };

        let mut visitor = RustScopeVisitor {
            file_path: self.file_path.clone(),
            scope_chain: Vec::new(),
            paths: Vec::new(),
            source: source.to_string(),
        };
        visitor.visit_file(&file);
        visitor.paths
    }

    /// Fallback extraction: use the registry and wrap results.
    fn extract_via_registry(&self, source: &str) -> Vec<SemanticPath> {
        let registry = create_default_registry();
        let extractor = match registry.get_extractor(&self.file_path) {
            Some(e) => e,
            None => return Vec::new(),
        };

        let entities = extractor.extract(source, &self.file_path);
        entities
            .into_iter()
            .map(|e| {
                // Infer scope from dotted names (e.g. "Foo.bar" -> scope=["Foo"], name="bar")
                let (scope_chain, name) = split_scoped_name(&e.name);
                SemanticPath {
                    file_path: self.file_path.clone(),
                    scope_chain,
                    entity_type: e.entity_type,
                    name,
                    signature_hash: if e.signature_hash.is_empty() {
                        sha256_short(&format!("{}:{}", e.entity_type, e.name), 12)
                    } else {
                        e.signature_hash
                    },
                    line_start: e.line_start,
                    line_end: e.line_end,
                }
            })
            .collect()
    }
}

/// Split a dotted name like "Foo.bar.baz" into (["Foo", "bar"], "baz").
fn split_scoped_name(full_name: &str) -> (Vec<String>, String) {
    let parts: Vec<&str> = full_name.split('.').collect();
    if parts.len() <= 1 {
        (Vec::new(), full_name.to_string())
    } else {
        let scope: Vec<String> = parts[..parts.len() - 1].iter().map(|s| s.to_string()).collect();
        let name = parts[parts.len() - 1].to_string();
        (scope, name)
    }
}

// ---------------------------------------------------------------------------
// Rust AST scope visitor
// ---------------------------------------------------------------------------

/// Walks the Rust AST, tracking scope nesting, and produces SemanticPaths.
struct RustScopeVisitor {
    file_path: String,
    scope_chain: Vec<String>,
    paths: Vec<SemanticPath>,
    source: String,
}

impl RustScopeVisitor {
    /// Get (line_start, line_end) from a proc_macro2::Span.
    fn span_lines(&self, span: proc_macro2::Span) -> (u32, u32) {
        let start = span.start();
        let end = span.end();
        if start.line == 0 && end.line == 0 {
            let s = self.source[..start.column.min(self.source.len())]
                .matches('\n')
                .count() as u32
                + 1;
            return (s, s);
        }
        (start.line as u32, end.line as u32)
    }

    /// Build a function signature string for hashing.
    fn fn_sig_string(&self, sig: &syn::Signature) -> String {
        let args: Vec<String> = sig
            .inputs
            .iter()
            .map(|arg| match arg {
                syn::FnArg::Receiver(_) => "self".to_string(),
                syn::FnArg::Typed(pt) => {
                    use quote::ToTokens;
                    pt.ty.to_token_stream().to_string()
                }
            })
            .collect();
        let defaults_count = 0; // Rust doesn't have default args in the same way
        format!("func({})[d={}]", args.join(","), defaults_count)
    }

    /// Build a body hash from the token stream.
    fn body_hash<T: quote::ToTokens>(&self, node: &T) -> String {
        let tokens = node.to_token_stream().to_string();
        sha256_short(&tokens, 8)
    }

    /// Record a function/method.
    fn record_function(&mut self, sig: &syn::Signature, body: &syn::Block) {
        let name = sig.ident.to_string();
        let scope = self.scope_chain.clone();

        let fn_sig = self.fn_sig_string(sig);
        let body_h = self.body_hash(body);
        let sig_hash = sha256_short(&format!("{}|body:{}", fn_sig, body_h), 12);

        let (line_start, _) = self.span_lines(sig.fn_token.span);
        let (_, line_end) = self.span_lines(body.brace_token.span.close());
        let line_end = line_end.max(line_start);

        self.paths.push(SemanticPath {
            file_path: self.file_path.clone(),
            scope_chain: scope.clone(),
            entity_type: EntityType::Function,
            name: name.clone(),
            signature_hash: sig_hash,
            line_start,
            line_end,
        });

        // Extract parameters as first-class entities
        for arg in &sig.inputs {
            match arg {
                syn::FnArg::Receiver(_) => {
                    let param_scope = {
                        let mut s = scope.clone();
                        s.push(name.clone());
                        s
                    };
                    self.paths.push(SemanticPath {
                        file_path: self.file_path.clone(),
                        scope_chain: param_scope,
                        entity_type: EntityType::Variable,
                        name: "self".to_string(),
                        signature_hash: sha256_short("param:self", 12),
                        line_start,
                        line_end: line_start,
                    });
                }
                syn::FnArg::Typed(pt) => {
                    use quote::ToTokens;
                    let param_name = pt.pat.to_token_stream().to_string();
                    let param_scope = {
                        let mut s = scope.clone();
                        s.push(name.clone());
                        s
                    };
                    self.paths.push(SemanticPath {
                        file_path: self.file_path.clone(),
                        scope_chain: param_scope,
                        entity_type: EntityType::Variable,
                        name: param_name.clone(),
                        signature_hash: sha256_short(
                            &format!("param:{}", param_name),
                            12,
                        ),
                        line_start,
                        line_end: line_start,
                    });
                }
            }
        }
    }
}

impl<'ast> Visit<'ast> for RustScopeVisitor {
    // ── Free functions ──────────────────────────────────────────────

    fn visit_item_fn(&mut self, node: &'ast syn::ItemFn) {
        self.record_function(&node.sig, &node.block);

        let name = node.sig.ident.to_string();
        self.scope_chain.push(name);
        syn::visit::visit_item_fn(self, node);
        self.scope_chain.pop();
    }

    // ── Impl blocks ────────────────────────────────────────────────

    fn visit_item_impl(&mut self, node: &'ast syn::ItemImpl) {
        use quote::ToTokens;
        let type_name = node.self_ty.to_token_stream().to_string().replace(' ', "");

        let (line_start, _) = self.span_lines(node.impl_token.span);
        let (_, line_end) = self.span_lines(node.brace_token.span.close());

        // Record the impl block as a class-level entity
        let base_names: Vec<String> = if let Some((_, path, _)) = &node.trait_ {
            path.segments
                .iter()
                .map(|s| s.ident.to_string())
                .collect::<Vec<_>>()
        } else {
            Vec::new()
        };

        let body_h = self.body_hash(node);
        let sig_hash = sha256_short(
            &format!("class({})|body:{}", base_names.join(","), body_h),
            12,
        );

        self.paths.push(SemanticPath {
            file_path: self.file_path.clone(),
            scope_chain: self.scope_chain.clone(),
            entity_type: EntityType::Class,
            name: type_name.clone(),
            signature_hash: sig_hash,
            line_start,
            line_end,
        });

        self.scope_chain.push(type_name);
        syn::visit::visit_item_impl(self, node);
        self.scope_chain.pop();
    }

    // ── Methods inside impl blocks ─────────────────────────────────

    fn visit_impl_item_fn(&mut self, node: &'ast syn::ImplItemFn) {
        self.record_function(&node.sig, &node.block);

        let name = node.sig.ident.to_string();
        self.scope_chain.push(name);
        syn::visit::visit_impl_item_fn(self, node);
        self.scope_chain.pop();
    }

    // ── Structs ────────────────────────────────────────────────────

    fn visit_item_struct(&mut self, node: &'ast syn::ItemStruct) {
        let name = node.ident.to_string();
        let (line_start, _) = self.span_lines(node.struct_token.span);

        let line_end = match &node.fields {
            syn::Fields::Named(f) => self.span_lines(f.brace_token.span.close()).1,
            syn::Fields::Unnamed(f) => self.span_lines(f.paren_token.span.close()).1,
            syn::Fields::Unit => {
                if let Some(semi) = node.semi_token {
                    self.span_lines(semi.span).1
                } else {
                    line_start
                }
            }
        };

        let body_h = self.body_hash(node);
        let sig_hash = sha256_short(&format!("class()|body:{}", body_h), 12);

        self.paths.push(SemanticPath {
            file_path: self.file_path.clone(),
            scope_chain: self.scope_chain.clone(),
            entity_type: EntityType::Class,
            name: name.clone(),
            signature_hash: sig_hash,
            line_start,
            line_end,
        });

        self.scope_chain.push(name);
        syn::visit::visit_item_struct(self, node);
        self.scope_chain.pop();
    }

    // ── Enums ──────────────────────────────────────────────────────

    fn visit_item_enum(&mut self, node: &'ast syn::ItemEnum) {
        let name = node.ident.to_string();
        let (line_start, _) = self.span_lines(node.enum_token.span);
        let (_, line_end) = self.span_lines(node.brace_token.span.close());

        let body_h = self.body_hash(node);
        let sig_hash = sha256_short(&format!("class()|body:{}", body_h), 12);

        self.paths.push(SemanticPath {
            file_path: self.file_path.clone(),
            scope_chain: self.scope_chain.clone(),
            entity_type: EntityType::Class,
            name: name.clone(),
            signature_hash: sig_hash,
            line_start,
            line_end,
        });

        self.scope_chain.push(name);
        syn::visit::visit_item_enum(self, node);
        self.scope_chain.pop();
    }

    // ── Traits ─────────────────────────────────────────────────────

    fn visit_item_trait(&mut self, node: &'ast syn::ItemTrait) {
        let name = node.ident.to_string();
        let (line_start, _) = self.span_lines(node.trait_token.span);
        let (_, line_end) = self.span_lines(node.brace_token.span.close());

        let mut base_names = Vec::new();
        for bound in &node.supertraits {
            if let syn::TypeParamBound::Trait(tb) = bound {
                let trait_name = tb
                    .path
                    .segments
                    .iter()
                    .map(|s| s.ident.to_string())
                    .collect::<Vec<_>>()
                    .join("::");
                base_names.push(trait_name);
            }
        }

        let body_h = self.body_hash(node);
        let sig_hash = sha256_short(
            &format!("class({})|body:{}", base_names.join(","), body_h),
            12,
        );

        self.paths.push(SemanticPath {
            file_path: self.file_path.clone(),
            scope_chain: self.scope_chain.clone(),
            entity_type: EntityType::Class,
            name: name.clone(),
            signature_hash: sig_hash,
            line_start,
            line_end,
        });

        self.scope_chain.push(name);
        syn::visit::visit_item_trait(self, node);
        self.scope_chain.pop();
    }

    // ── Trait methods (default impls) ──────────────────────────────

    fn visit_trait_item_fn(&mut self, node: &'ast syn::TraitItemFn) {
        let name = node.sig.ident.to_string();
        let (line_start, _) = self.span_lines(node.sig.fn_token.span);

        // Trait methods may or may not have a default body
        let line_end = if let Some(ref block) = node.default {
            self.span_lines(block.brace_token.span.close()).1
        } else if let Some(ref semi) = node.semi_token {
            self.span_lines(semi.span).1
        } else {
            line_start
        };

        let fn_sig = self.fn_sig_string(&node.sig);
        let body_h = if let Some(ref block) = node.default {
            self.body_hash(block)
        } else {
            "no_body".to_string()
        };
        let sig_hash = sha256_short(&format!("{}|body:{}", fn_sig, body_h), 12);

        self.paths.push(SemanticPath {
            file_path: self.file_path.clone(),
            scope_chain: self.scope_chain.clone(),
            entity_type: EntityType::Function,
            name: name.clone(),
            signature_hash: sig_hash,
            line_start,
            line_end,
        });

        // Parameters
        let scope = self.scope_chain.clone();
        for arg in &node.sig.inputs {
            match arg {
                syn::FnArg::Receiver(_) => {
                    let mut param_scope = scope.clone();
                    param_scope.push(name.clone());
                    self.paths.push(SemanticPath {
                        file_path: self.file_path.clone(),
                        scope_chain: param_scope,
                        entity_type: EntityType::Variable,
                        name: "self".to_string(),
                        signature_hash: sha256_short("param:self", 12),
                        line_start,
                        line_end: line_start,
                    });
                }
                syn::FnArg::Typed(pt) => {
                    use quote::ToTokens;
                    let param_name = pt.pat.to_token_stream().to_string();
                    let mut param_scope = scope.clone();
                    param_scope.push(name.clone());
                    self.paths.push(SemanticPath {
                        file_path: self.file_path.clone(),
                        scope_chain: param_scope,
                        entity_type: EntityType::Variable,
                        name: param_name.clone(),
                        signature_hash: sha256_short(
                            &format!("param:{}", param_name),
                            12,
                        ),
                        line_start,
                        line_end: line_start,
                    });
                }
            }
        }

        self.scope_chain.push(name);
        syn::visit::visit_trait_item_fn(self, node);
        self.scope_chain.pop();
    }

    // ── Constants ──────────────────────────────────────────────────

    fn visit_item_const(&mut self, node: &'ast syn::ItemConst) {
        let name = node.ident.to_string();
        let (line_start, _) = self.span_lines(node.const_token.span);
        let line_end = self.span_lines(node.semi_token.span).1;

        use quote::ToTokens;
        let val_str = node.expr.to_token_stream().to_string();
        let sig_hash = sha256_short(&format!("var:{}|{}", name, val_str), 12);

        self.paths.push(SemanticPath {
            file_path: self.file_path.clone(),
            scope_chain: self.scope_chain.clone(),
            entity_type: EntityType::Variable,
            name,
            signature_hash: sig_hash,
            line_start,
            line_end,
        });

        syn::visit::visit_item_const(self, node);
    }

    // ── Statics ────────────────────────────────────────────────────

    fn visit_item_static(&mut self, node: &'ast syn::ItemStatic) {
        let name = node.ident.to_string();
        let (line_start, _) = self.span_lines(node.static_token.span);
        let line_end = self.span_lines(node.semi_token.span).1;

        use quote::ToTokens;
        let val_str = node.expr.to_token_stream().to_string();
        let sig_hash = sha256_short(&format!("var:{}|{}", name, val_str), 12);

        self.paths.push(SemanticPath {
            file_path: self.file_path.clone(),
            scope_chain: self.scope_chain.clone(),
            entity_type: EntityType::Variable,
            name,
            signature_hash: sig_hash,
            line_start,
            line_end,
        });

        syn::visit::visit_item_static(self, node);
    }

    // ── Use (imports) ──────────────────────────────────────────────

    fn visit_item_use(&mut self, node: &'ast syn::ItemUse) {
        let (line_start, _) = self.span_lines(node.use_token.span);
        let line_end = self.span_lines(node.semi_token.span).1;

        let pairs = flatten_use_tree(&node.tree, "");
        for (module, import_name) in pairs {
            let sig = format!("import:{}:{}", module, import_name);
            self.paths.push(SemanticPath {
                file_path: self.file_path.clone(),
                scope_chain: self.scope_chain.clone(),
                entity_type: EntityType::Import,
                name: import_name,
                signature_hash: sha256_short(&sig, 12),
                line_start,
                line_end,
            });
        }

        syn::visit::visit_item_use(self, node);
    }

    // ── Modules ────────────────────────────────────────────────────

    fn visit_item_mod(&mut self, node: &'ast syn::ItemMod) {
        let mod_name = node.ident.to_string();
        let (line_start, _) = self.span_lines(node.mod_token.span);

        let line_end = if let Some((ref brace, _)) = node.content {
            self.span_lines(brace.span.close()).1
        } else if let Some(semi) = node.semi {
            self.span_lines(semi.span).1
        } else {
            line_start
        };

        let body_h = self.body_hash(node);
        let sig_hash = sha256_short(&format!("mod:{}|body:{}", mod_name, body_h), 12);

        self.paths.push(SemanticPath {
            file_path: self.file_path.clone(),
            scope_chain: self.scope_chain.clone(),
            entity_type: EntityType::ModuleCode,
            name: mod_name.clone(),
            signature_hash: sig_hash,
            line_start,
            line_end,
        });

        if node.content.is_some() {
            self.scope_chain.push(mod_name);
            syn::visit::visit_item_mod(self, node);
            self.scope_chain.pop();
        }
    }

    // ── Type aliases ───────────────────────────────────────────────

    fn visit_item_type(&mut self, node: &'ast syn::ItemType) {
        let name = node.ident.to_string();
        let (line_start, _) = self.span_lines(node.type_token.span);
        let line_end = self.span_lines(node.semi_token.span).1;

        use quote::ToTokens;
        let type_str = node.ty.to_token_stream().to_string();
        let sig_hash = sha256_short(&format!("var:{}|{}", name, type_str), 12);

        self.paths.push(SemanticPath {
            file_path: self.file_path.clone(),
            scope_chain: self.scope_chain.clone(),
            entity_type: EntityType::Variable,
            name,
            signature_hash: sig_hash,
            line_start,
            line_end,
        });

        syn::visit::visit_item_type(self, node);
    }
}

// ---------------------------------------------------------------------------
// Use-tree flattening (same logic as in streamrag-extract)
// ---------------------------------------------------------------------------

/// Flatten a `syn::UseTree` into a list of `(module_path, imported_name)`.
fn flatten_use_tree(tree: &syn::UseTree, prefix: &str) -> Vec<(String, String)> {
    match tree {
        syn::UseTree::Path(p) => {
            let new_prefix = if prefix.is_empty() {
                p.ident.to_string()
            } else {
                format!("{}::{}", prefix, p.ident)
            };
            flatten_use_tree(&p.tree, &new_prefix)
        }
        syn::UseTree::Name(n) => {
            vec![(prefix.to_string(), n.ident.to_string())]
        }
        syn::UseTree::Rename(r) => {
            vec![(prefix.to_string(), r.rename.to_string())]
        }
        syn::UseTree::Glob(_) => {
            vec![(prefix.to_string(), "*".to_string())]
        }
        syn::UseTree::Group(g) => g
            .items
            .iter()
            .flat_map(|item| flatten_use_tree(item, prefix))
            .collect(),
    }
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;

    // ── SemanticPath basics ─────────────────────────────────────────

    #[test]
    fn test_fqn_top_level() {
        let path = SemanticPath {
            file_path: "src/main.rs".to_string(),
            scope_chain: Vec::new(),
            entity_type: EntityType::Function,
            name: "main".to_string(),
            signature_hash: "abc123".to_string(),
            line_start: 1,
            line_end: 10,
        };
        assert_eq!(path.fqn(), "src/main.rs::function::main");
    }

    #[test]
    fn test_fqn_nested() {
        let path = SemanticPath {
            file_path: "src/lib.rs".to_string(),
            scope_chain: vec!["UserService".to_string()],
            entity_type: EntityType::Function,
            name: "get_user".to_string(),
            signature_hash: "def456".to_string(),
            line_start: 10,
            line_end: 20,
        };
        assert_eq!(
            path.fqn(),
            "src/lib.rs::UserService::function::get_user"
        );
    }

    #[test]
    fn test_fqn_deeply_nested() {
        let path = SemanticPath {
            file_path: "src/lib.rs".to_string(),
            scope_chain: vec!["Outer".to_string(), "Inner".to_string()],
            entity_type: EntityType::Function,
            name: "helper".to_string(),
            signature_hash: "xyz".to_string(),
            line_start: 5,
            line_end: 15,
        };
        assert_eq!(
            path.fqn(),
            "src/lib.rs::Outer::Inner::function::helper"
        );
    }

    // ── unique_id ───────────────────────────────────────────────────

    #[test]
    fn test_unique_id_deterministic() {
        let path = SemanticPath {
            file_path: "src/main.rs".to_string(),
            scope_chain: Vec::new(),
            entity_type: EntityType::Function,
            name: "main".to_string(),
            signature_hash: "abc123".to_string(),
            line_start: 1,
            line_end: 10,
        };
        let id1 = path.unique_id();
        let id2 = path.unique_id();
        assert_eq!(id1, id2);
        assert_eq!(id1.len(), 16);
    }

    #[test]
    fn test_unique_id_different_for_different_sig() {
        let path1 = SemanticPath {
            file_path: "src/main.rs".to_string(),
            scope_chain: Vec::new(),
            entity_type: EntityType::Function,
            name: "main".to_string(),
            signature_hash: "v1".to_string(),
            line_start: 1,
            line_end: 10,
        };
        let path2 = SemanticPath {
            file_path: "src/main.rs".to_string(),
            scope_chain: Vec::new(),
            entity_type: EntityType::Function,
            name: "main".to_string(),
            signature_hash: "v2".to_string(),
            line_start: 1,
            line_end: 10,
        };
        assert_ne!(path1.unique_id(), path2.unique_id());
    }

    // ── scope_depth ─────────────────────────────────────────────────

    #[test]
    fn test_scope_depth() {
        let top = SemanticPath {
            file_path: "f".to_string(),
            scope_chain: Vec::new(),
            entity_type: EntityType::Function,
            name: "a".to_string(),
            signature_hash: "".to_string(),
            line_start: 1,
            line_end: 1,
        };
        assert_eq!(top.scope_depth(), 0);

        let nested = SemanticPath {
            file_path: "f".to_string(),
            scope_chain: vec!["A".to_string(), "B".to_string()],
            entity_type: EntityType::Function,
            name: "c".to_string(),
            signature_hash: "".to_string(),
            line_start: 1,
            line_end: 1,
        };
        assert_eq!(nested.scope_depth(), 2);
    }

    // ── resolve_name ────────────────────────────────────────────────

    #[test]
    fn test_resolve_name_local() {
        let paths = vec![
            SemanticPath {
                file_path: "f".to_string(),
                scope_chain: Vec::new(),
                entity_type: EntityType::Variable,
                name: "x".to_string(),
                signature_hash: "".to_string(),
                line_start: 1,
                line_end: 1,
            },
            SemanticPath {
                file_path: "f".to_string(),
                scope_chain: vec!["foo".to_string()],
                entity_type: EntityType::Variable,
                name: "x".to_string(),
                signature_hash: "".to_string(),
                line_start: 5,
                line_end: 5,
            },
        ];

        // From within "foo" scope, should resolve to the local "x"
        let result = resolve_name("x", &["foo".to_string()], &paths);
        assert!(result.is_some());
        assert_eq!(result.unwrap().scope_chain, vec!["foo".to_string()]);

        // From top-level, should resolve to the global "x"
        let result = resolve_name("x", &[], &paths);
        assert!(result.is_some());
        assert!(result.unwrap().scope_chain.is_empty());
    }

    #[test]
    fn test_resolve_name_fallback_to_outer() {
        let paths = vec![
            SemanticPath {
                file_path: "f".to_string(),
                scope_chain: Vec::new(),
                entity_type: EntityType::Variable,
                name: "config".to_string(),
                signature_hash: "".to_string(),
                line_start: 1,
                line_end: 1,
            },
        ];

        // From within "foo" scope, should fallback to global "config"
        let result = resolve_name("config", &["foo".to_string()], &paths);
        assert!(result.is_some());
        assert_eq!(result.unwrap().name, "config");
    }

    #[test]
    fn test_resolve_name_not_found() {
        let paths = vec![
            SemanticPath {
                file_path: "f".to_string(),
                scope_chain: Vec::new(),
                entity_type: EntityType::Variable,
                name: "x".to_string(),
                signature_hash: "".to_string(),
                line_start: 1,
                line_end: 1,
            },
        ];
        let result = resolve_name("y", &[], &paths);
        assert!(result.is_none());
    }

    // ── ScopeAwareExtractor: Rust source ────────────────────────────

    #[test]
    fn test_extract_rust_function() {
        let src = r#"
fn hello(x: i32, y: String) -> bool {
    true
}
"#;
        let extractor = ScopeAwareExtractor::new("test.rs");
        let paths = extractor.extract(src);

        // Should have the function itself + parameters
        let fns: Vec<_> = paths
            .iter()
            .filter(|p| p.entity_type == EntityType::Function)
            .collect();
        assert_eq!(fns.len(), 1);
        assert_eq!(fns[0].name, "hello");
        assert!(fns[0].scope_chain.is_empty());
    }

    #[test]
    fn test_extract_rust_parameters() {
        let src = r#"
fn hello(x: i32, y: String) -> bool {
    true
}
"#;
        let extractor = ScopeAwareExtractor::new("test.rs");
        let paths = extractor.extract(src);

        let params: Vec<_> = paths
            .iter()
            .filter(|p| {
                p.entity_type == EntityType::Variable
                    && p.scope_chain == vec!["hello".to_string()]
            })
            .collect();
        assert_eq!(params.len(), 2);
        let param_names: Vec<_> = params.iter().map(|p| p.name.as_str()).collect();
        assert!(param_names.contains(&"x"));
        assert!(param_names.contains(&"y"));
    }

    #[test]
    fn test_extract_rust_struct() {
        let src = r#"
pub struct Config {
    pub name: String,
    pub count: usize,
}
"#;
        let extractor = ScopeAwareExtractor::new("test.rs");
        let paths = extractor.extract(src);

        let structs: Vec<_> = paths
            .iter()
            .filter(|p| p.entity_type == EntityType::Class)
            .collect();
        assert_eq!(structs.len(), 1);
        assert_eq!(structs[0].name, "Config");
    }

    #[test]
    fn test_extract_rust_impl_with_methods() {
        let src = r#"
struct Foo;

impl Foo {
    fn new() -> Self {
        Foo
    }
    fn bar(&self, x: i32) -> String {
        format!("{}", x)
    }
}
"#;
        let extractor = ScopeAwareExtractor::new("test.rs");
        let paths = extractor.extract(src);

        // Should find the struct, the impl, and the methods
        let fns: Vec<_> = paths
            .iter()
            .filter(|p| p.entity_type == EntityType::Function)
            .collect();
        let fn_names: Vec<_> = fns.iter().map(|f| f.name.as_str()).collect();
        assert!(fn_names.contains(&"new"));
        assert!(fn_names.contains(&"bar"));

        // Methods should be scoped under "Foo"
        for f in &fns {
            assert!(
                f.scope_chain.contains(&"Foo".to_string()),
                "method '{}' should be scoped under Foo, got {:?}",
                f.name,
                f.scope_chain
            );
        }
    }

    #[test]
    fn test_extract_rust_enum() {
        let src = r#"
pub enum Shape {
    Circle(f64),
    Rectangle { width: f64, height: f64 },
}
"#;
        let extractor = ScopeAwareExtractor::new("test.rs");
        let paths = extractor.extract(src);

        let enums: Vec<_> = paths
            .iter()
            .filter(|p| p.entity_type == EntityType::Class && p.name == "Shape")
            .collect();
        assert_eq!(enums.len(), 1);
    }

    #[test]
    fn test_extract_rust_trait() {
        let src = r#"
pub trait Drawable: Clone + Send {
    fn draw(&self);
}
"#;
        let extractor = ScopeAwareExtractor::new("test.rs");
        let paths = extractor.extract(src);

        let traits: Vec<_> = paths
            .iter()
            .filter(|p| p.entity_type == EntityType::Class && p.name == "Drawable")
            .collect();
        assert_eq!(traits.len(), 1);

        // Should also have the trait method
        let methods: Vec<_> = paths
            .iter()
            .filter(|p| {
                p.entity_type == EntityType::Function
                    && p.scope_chain.contains(&"Drawable".to_string())
            })
            .collect();
        assert_eq!(methods.len(), 1);
        assert_eq!(methods[0].name, "draw");
    }

    #[test]
    fn test_extract_rust_imports() {
        let src = r#"
use std::collections::HashMap;
use std::io::{Read, Write};
"#;
        let extractor = ScopeAwareExtractor::new("test.rs");
        let paths = extractor.extract(src);

        let imports: Vec<_> = paths
            .iter()
            .filter(|p| p.entity_type == EntityType::Import)
            .collect();
        let import_names: Vec<_> = imports.iter().map(|i| i.name.as_str()).collect();
        assert!(import_names.contains(&"HashMap"));
        assert!(import_names.contains(&"Read"));
        assert!(import_names.contains(&"Write"));
    }

    #[test]
    fn test_extract_rust_const() {
        let src = r#"
const MAX_SIZE: usize = 1024;
"#;
        let extractor = ScopeAwareExtractor::new("test.rs");
        let paths = extractor.extract(src);

        let vars: Vec<_> = paths
            .iter()
            .filter(|p| p.entity_type == EntityType::Variable && p.name == "MAX_SIZE")
            .collect();
        assert_eq!(vars.len(), 1);
    }

    #[test]
    fn test_extract_rust_module() {
        let src = r#"
mod utils {
    pub fn helper() -> bool {
        true
    }
}
"#;
        let extractor = ScopeAwareExtractor::new("test.rs");
        let paths = extractor.extract(src);

        let mods: Vec<_> = paths
            .iter()
            .filter(|p| p.entity_type == EntityType::ModuleCode)
            .collect();
        assert_eq!(mods.len(), 1);
        assert_eq!(mods[0].name, "utils");

        // Helper should be scoped under "utils"
        let fns: Vec<_> = paths
            .iter()
            .filter(|p| p.entity_type == EntityType::Function && p.name == "helper")
            .collect();
        assert_eq!(fns.len(), 1);
        assert_eq!(fns[0].scope_chain, vec!["utils".to_string()]);
    }

    // ── Empty / invalid ─────────────────────────────────────────────

    #[test]
    fn test_extract_empty() {
        let extractor = ScopeAwareExtractor::new("test.rs");
        assert!(extractor.extract("").is_empty());
        assert!(extractor.extract("   \n  ").is_empty());
    }

    #[test]
    fn test_extract_invalid_rust() {
        let extractor = ScopeAwareExtractor::new("test.rs");
        let paths = extractor.extract("fn foo( {{ broken");
        assert!(paths.is_empty());
    }

    // ── Signature hash consistency ──────────────────────────────────

    #[test]
    fn test_signature_hash_populated() {
        let src = "fn foo() { }\n";
        let extractor = ScopeAwareExtractor::new("test.rs");
        let paths = extractor.extract(src);
        let fns: Vec<_> = paths
            .iter()
            .filter(|p| p.entity_type == EntityType::Function)
            .collect();
        assert_eq!(fns.len(), 1);
        assert!(!fns[0].signature_hash.is_empty());
        assert_eq!(fns[0].signature_hash.len(), 12);
    }

    #[test]
    fn test_signature_hash_deterministic() {
        let src = "fn foo(x: i32) -> bool { true }\n";
        let extractor = ScopeAwareExtractor::new("test.rs");
        let paths1 = extractor.extract(src);
        let paths2 = extractor.extract(src);
        let fn1 = paths1.iter().find(|p| p.name == "foo").unwrap();
        let fn2 = paths2.iter().find(|p| p.name == "foo").unwrap();
        assert_eq!(fn1.signature_hash, fn2.signature_hash);
        assert_eq!(fn1.unique_id(), fn2.unique_id());
    }

    // ── Registry fallback for non-Rust files ────────────────────────

    #[test]
    fn test_extract_non_rust_returns_empty() {
        // Non-Rust files are handled by Python-side extractors, not the Rust crate.
        let src = "def hello():\n    print('hi')\n\nclass Foo:\n    pass\n";
        let extractor = ScopeAwareExtractor::new("test.py");
        let paths = extractor.extract(src);
        assert!(paths.is_empty());
    }

    // ── split_scoped_name ───────────────────────────────────────────

    #[test]
    fn test_split_scoped_name_simple() {
        let (scope, name) = split_scoped_name("foo");
        assert!(scope.is_empty());
        assert_eq!(name, "foo");
    }

    #[test]
    fn test_split_scoped_name_dotted() {
        let (scope, name) = split_scoped_name("Foo.bar.baz");
        assert_eq!(scope, vec!["Foo".to_string(), "bar".to_string()]);
        assert_eq!(name, "baz");
    }

    // ── Complex scenario ────────────────────────────────────────────

    #[test]
    fn test_full_file_extraction() {
        let src = r#"
use std::collections::HashMap;

const VERSION: u32 = 1;

pub struct Config {
    name: String,
}

impl Config {
    pub fn new(name: String) -> Self {
        Config { name }
    }
}

mod internal {
    pub fn helper() -> bool {
        true
    }
}
"#;
        let extractor = ScopeAwareExtractor::new("src/config.rs");
        let paths = extractor.extract(src);

        // Check all entity types present
        let types: std::collections::HashSet<EntityType> =
            paths.iter().map(|p| p.entity_type).collect();
        assert!(types.contains(&EntityType::Import));
        assert!(types.contains(&EntityType::Variable));
        assert!(types.contains(&EntityType::Class));
        assert!(types.contains(&EntityType::Function));
        assert!(types.contains(&EntityType::ModuleCode));

        // Check scoping
        let new_fn = paths
            .iter()
            .find(|p| p.name == "new" && p.entity_type == EntityType::Function)
            .expect("should find Config::new");
        assert!(new_fn.scope_chain.contains(&"Config".to_string()));

        let helper = paths
            .iter()
            .find(|p| p.name == "helper" && p.entity_type == EntityType::Function)
            .expect("should find internal::helper");
        assert!(helper.scope_chain.contains(&"internal".to_string()));
    }
}
