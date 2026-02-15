use std::collections::HashSet;

use quote::ToTokens;
use sha2::{Digest, Sha256};
use streamrag_core::models::{ASTEntity, EntityType};
use syn::visit::Visit;

use crate::builtins::{RUST_BUILTINS, RUST_COMMON_METHODS};
use crate::traits::LanguageExtractor;

// ---------------------------------------------------------------------------
// Hashing helpers
// ---------------------------------------------------------------------------

/// SHA256[:12] of text (6 bytes = 12 hex chars).
fn sha256_short(text: &str) -> String {
    let hash = Sha256::digest(text.as_bytes());
    hex::encode(&hash[..6])
}

/// Signature hash: full token text.
fn signature_hash(tokens: &str) -> String {
    sha256_short(tokens)
}

/// Structure hash: text with entity name replaced so renames don't break it.
fn structure_hash(tokens: &str, name: &str) -> String {
    let nameless = tokens.replacen(name, "___", 1);
    sha256_short(&nameless)
}

// ---------------------------------------------------------------------------
// Span -> line helpers
// ---------------------------------------------------------------------------

/// Get (line_start, line_end) for a `proc_macro2::Span`. proc_macro2 line
/// numbering is 1-based when the `span-locations` feature is enabled; when it
/// is not, start/end are both 0. We guard against the zero case.
fn span_lines(_source: &str, span: proc_macro2::Span) -> (u32, u32) {
    let start = span.start();
    let end = span.end();
    if start.line == 0 && end.line == 0 {
        // Fallback for missing span info: span-locations feature is
        // unavailable so line/column are both 0. Return line 1 as a
        // safe default since we have no positional information.
        return (1, 1);
    }
    (start.line as u32, end.line as u32)
}

// ---------------------------------------------------------------------------
// Call / type-ref extraction helpers (walk syn expressions)
// ---------------------------------------------------------------------------

/// Collect function/method call names from an expression tree.
fn collect_calls(expr: &syn::Expr, out: &mut Vec<String>, seen: &mut HashSet<String>) {
    match expr {
        syn::Expr::Call(call) => {
            if let syn::Expr::Path(ep) = call.func.as_ref() {
                let name = path_to_string(&ep.path);
                if !name.is_empty() && seen.insert(name.clone()) {
                    out.push(name);
                }
            }
            for arg in &call.args {
                collect_calls(arg, out, seen);
            }
            collect_calls(&call.func, out, seen);
        }
        syn::Expr::MethodCall(mc) => {
            let name = mc.method.to_string();
            if seen.insert(name.clone()) {
                out.push(name);
            }
            collect_calls(&mc.receiver, out, seen);
            for arg in &mc.args {
                collect_calls(arg, out, seen);
            }
        }
        syn::Expr::Block(b) => {
            walk_block_calls(&b.block, out, seen);
        }
        syn::Expr::If(e) => {
            collect_calls(&e.cond, out, seen);
            walk_block_calls(&e.then_branch, out, seen);
            if let Some((_, else_branch)) = &e.else_branch {
                collect_calls(else_branch, out, seen);
            }
        }
        syn::Expr::Match(m) => {
            collect_calls(&m.expr, out, seen);
            for arm in &m.arms {
                collect_calls(&arm.body, out, seen);
                if let Some(g) = &arm.guard {
                    collect_calls(&g.1, out, seen);
                }
            }
        }
        syn::Expr::Binary(b) => {
            collect_calls(&b.left, out, seen);
            collect_calls(&b.right, out, seen);
        }
        syn::Expr::Unary(u) => {
            collect_calls(&u.expr, out, seen);
        }
        syn::Expr::Let(l) => {
            collect_calls(&l.expr, out, seen);
        }
        syn::Expr::Assign(a) => {
            collect_calls(&a.left, out, seen);
            collect_calls(&a.right, out, seen);
        }
        syn::Expr::Return(r) => {
            if let Some(e) = &r.expr {
                collect_calls(e, out, seen);
            }
        }
        syn::Expr::Paren(p) => {
            collect_calls(&p.expr, out, seen);
        }
        syn::Expr::Reference(r) => {
            collect_calls(&r.expr, out, seen);
        }
        syn::Expr::Try(t) => {
            collect_calls(&t.expr, out, seen);
        }
        syn::Expr::Tuple(t) => {
            for e in &t.elems {
                collect_calls(e, out, seen);
            }
        }
        syn::Expr::Array(a) => {
            for e in &a.elems {
                collect_calls(e, out, seen);
            }
        }
        syn::Expr::Index(i) => {
            collect_calls(&i.expr, out, seen);
            collect_calls(&i.index, out, seen);
        }
        syn::Expr::Field(f) => {
            collect_calls(&f.base, out, seen);
        }
        syn::Expr::Closure(c) => {
            collect_calls(&c.body, out, seen);
        }
        syn::Expr::Await(a) => {
            collect_calls(&a.base, out, seen);
        }
        syn::Expr::ForLoop(f) => {
            collect_calls(&f.expr, out, seen);
            walk_block_calls(&f.body, out, seen);
        }
        syn::Expr::While(w) => {
            collect_calls(&w.cond, out, seen);
            walk_block_calls(&w.body, out, seen);
        }
        syn::Expr::Loop(l) => {
            walk_block_calls(&l.body, out, seen);
        }
        syn::Expr::Unsafe(u) => {
            walk_block_calls(&u.block, out, seen);
        }
        syn::Expr::Async(a) => {
            walk_block_calls(&a.block, out, seen);
        }
        syn::Expr::Struct(s) => {
            for field in &s.fields {
                collect_calls(&field.expr, out, seen);
            }
            if let Some(rest) = &s.rest {
                collect_calls(rest, out, seen);
            }
        }
        syn::Expr::Cast(c) => {
            collect_calls(&c.expr, out, seen);
        }
        syn::Expr::Range(r) => {
            if let Some(s) = &r.start {
                collect_calls(s, out, seen);
            }
            if let Some(e) = &r.end {
                collect_calls(e, out, seen);
            }
        }
        syn::Expr::Macro(m) => {
            // Extract the macro name as a call.
            let macro_name = path_to_string(&m.mac.path);
            if !macro_name.is_empty() && seen.insert(macro_name.clone()) {
                out.push(macro_name);
            }
            // Recurse into the macro's token stream to find nested function calls.
            if let Ok(body) = syn::parse2::<syn::Expr>(m.mac.tokens.clone()) {
                collect_calls(&body, out, seen);
            }
            // Also try parsing as comma-separated expressions (e.g. assert_eq!(a, b)).
            if let Ok(args) = m.mac.parse_body_with(
                syn::punctuated::Punctuated::<syn::Expr, syn::Token![,]>::parse_terminated,
            ) {
                for arg in &args {
                    collect_calls(arg, out, seen);
                }
            }
        }
        _ => {}
    }
}

fn walk_block_calls(block: &syn::Block, out: &mut Vec<String>, seen: &mut HashSet<String>) {
    for stmt in &block.stmts {
        match stmt {
            syn::Stmt::Expr(e, _) => collect_calls(e, out, seen),
            syn::Stmt::Local(l) => {
                if let Some(init) = &l.init {
                    collect_calls(&init.expr, out, seen);
                    if let Some((_, div)) = &init.diverge {
                        collect_calls(div, out, seen);
                    }
                }
            }
            syn::Stmt::Item(_) | syn::Stmt::Macro(_) => {}
        }
    }
}

/// Extract all named types referenced in a `syn::Type` tree.
fn collect_type_refs(ty: &syn::Type, out: &mut Vec<String>, seen: &mut HashSet<String>) {
    match ty {
        syn::Type::Path(tp) => {
            let name = path_to_string(&tp.path);
            if !name.is_empty() && name.chars().next().unwrap_or('a').is_uppercase() && seen.insert(name.clone()) {
                out.push(name);
            }
            for seg in &tp.path.segments {
                if let syn::PathArguments::AngleBracketed(args) = &seg.arguments {
                    for arg in &args.args {
                        if let syn::GenericArgument::Type(t) = arg {
                            collect_type_refs(t, out, seen);
                        }
                    }
                }
            }
        }
        syn::Type::Reference(r) => collect_type_refs(&r.elem, out, seen),
        syn::Type::Slice(s) => collect_type_refs(&s.elem, out, seen),
        syn::Type::Array(a) => collect_type_refs(&a.elem, out, seen),
        syn::Type::Tuple(t) => {
            for e in &t.elems {
                collect_type_refs(e, out, seen);
            }
        }
        syn::Type::Paren(p) => collect_type_refs(&p.elem, out, seen),
        syn::Type::ImplTrait(it) => {
            for bound in &it.bounds {
                if let syn::TypeParamBound::Trait(tb) = bound {
                    let name = path_to_string(&tb.path);
                    if !name.is_empty()
                        && name.chars().next().unwrap_or('a').is_uppercase()
                        && seen.insert(name.clone())
                    {
                        out.push(name);
                    }
                }
            }
        }
        syn::Type::TraitObject(to) => {
            for bound in &to.bounds {
                if let syn::TypeParamBound::Trait(tb) = bound {
                    let name = path_to_string(&tb.path);
                    if !name.is_empty()
                        && name.chars().next().unwrap_or('a').is_uppercase()
                        && seen.insert(name.clone())
                    {
                        out.push(name);
                    }
                }
            }
        }
        syn::Type::Ptr(p) => collect_type_refs(&p.elem, out, seen),
        syn::Type::BareFn(f) => {
            for input in &f.inputs {
                collect_type_refs(&input.ty, out, seen);
            }
            if let syn::ReturnType::Type(_, t) = &f.output {
                collect_type_refs(t, out, seen);
            }
        }
        _ => {}
    }
}

/// Collect type refs from a function signature (params + return type).
fn collect_fn_type_refs(sig: &syn::Signature) -> Vec<String> {
    let mut out = Vec::new();
    let mut seen = HashSet::new();
    for arg in &sig.inputs {
        if let syn::FnArg::Typed(pat_type) = arg {
            collect_type_refs(&pat_type.ty, &mut out, &mut seen);
        }
    }
    if let syn::ReturnType::Type(_, ty) = &sig.output {
        collect_type_refs(ty, &mut out, &mut seen);
    }
    out
}

/// Extract parameter names from a function signature.
fn extract_params(sig: &syn::Signature) -> Vec<String> {
    let mut params = Vec::new();
    for arg in &sig.inputs {
        match arg {
            syn::FnArg::Receiver(r) => {
                if r.reference.is_some() {
                    if r.mutability.is_some() {
                        params.push("&mut self".to_string());
                    } else {
                        params.push("&self".to_string());
                    }
                } else {
                    params.push("self".to_string());
                }
            }
            syn::FnArg::Typed(pat_type) => {
                let name = pat_type.pat.to_token_stream().to_string();
                params.push(name);
            }
        }
    }
    params
}

/// Convert a `syn::Path` to a simple string. Single-segment paths return the
/// ident alone; multi-segment paths are joined with `::`.
fn path_to_string(path: &syn::Path) -> String {
    if path.segments.len() == 1 {
        path.segments[0].ident.to_string()
    } else {
        path.segments
            .iter()
            .map(|s| s.ident.to_string())
            .collect::<Vec<_>>()
            .join("::")
    }
}

/// Extract attribute names (decorators) from a slice of `syn::Attribute`.
fn extract_attributes(attrs: &[syn::Attribute]) -> Vec<String> {
    attrs
        .iter()
        .map(|attr| {
            attr.path()
                .segments
                .iter()
                .map(|s| s.ident.to_string())
                .collect::<Vec<_>>()
                .join("::")
        })
        .filter(|n| !n.is_empty())
        .collect()
}

/// Extract calls from a function body (block), filtering out Rust builtins
/// and common methods (analogous to how other language extractors filter).
fn extract_fn_calls(block: &syn::Block) -> Vec<String> {
    let mut calls = Vec::new();
    let mut seen = HashSet::new();
    walk_block_calls(block, &mut calls, &mut seen);
    calls
        .into_iter()
        .filter(|name| {
            let bare = name.rsplit("::").next().unwrap_or(name);
            !RUST_BUILTINS.contains(bare) && !RUST_COMMON_METHODS.contains(bare)
        })
        .collect()
}

// ---------------------------------------------------------------------------
// Use-tree flattening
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
        syn::UseTree::Group(g) => {
            g.items
                .iter()
                .flat_map(|item| flatten_use_tree(item, prefix))
                .collect()
        }
    }
}

// ---------------------------------------------------------------------------
// AST Visitor
// ---------------------------------------------------------------------------

struct RustVisitor<'a> {
    entities: Vec<ASTEntity>,
    scope_chain: Vec<String>,
    source: &'a str,
}

impl<'a> RustVisitor<'a> {
    fn new(source: &'a str) -> Self {
        Self {
            entities: Vec::new(),
            scope_chain: Vec::new(),
            source,
        }
    }

    /// Build a scoped name from the current scope chain + leaf name.
    fn scoped_name(&self, leaf: &str) -> String {
        if self.scope_chain.is_empty() {
            leaf.to_string()
        } else {
            format!("{}.{}", self.scope_chain.join("."), leaf)
        }
    }

    fn token_string<T: ToTokens>(&self, node: &T) -> String {
        node.to_token_stream().to_string()
    }
}

impl<'a> Visit<'a> for RustVisitor<'a> {
    // ── Free functions ────────────────────────────────────────────────

    fn visit_item_fn(&mut self, node: &'a syn::ItemFn) {
        let ident_str = node.sig.ident.to_string();
        let name = self.scoped_name(&ident_str);
        let (line_start, _) = span_lines(self.source, node.sig.fn_token.span);
        let (_, block_end) = span_lines(self.source, node.block.brace_token.span.close());
        let line_end = block_end.max(line_start);

        let calls = extract_fn_calls(&node.block);
        let type_refs = collect_fn_type_refs(&node.sig);
        let params = extract_params(&node.sig);
        let decorators = extract_attributes(&node.attrs);

        let tok = self.token_string(node);
        let sig_hash = signature_hash(&tok);
        let str_hash = structure_hash(&tok, &ident_str);

        self.entities.push(ASTEntity {
            entity_type: EntityType::Function,
            name,
            line_start,
            line_end,
            signature_hash: sig_hash,
            structure_hash: str_hash,
            calls,
            type_refs,
            params,
            decorators,
            ..ASTEntity::new(EntityType::Function, String::new(), 0, 0)
        });

        syn::visit::visit_item_fn(self, node);
    }

    // ── Impl blocks ──────────────────────────────────────────────────

    fn visit_item_impl(&mut self, node: &'a syn::ItemImpl) {
        let type_name = self.token_string(&node.self_ty).replace(' ', "");

        let scope = if let Some((_, path, _)) = &node.trait_ {
            let trait_name = path_to_string(path);
            format!("<{} as {}>", type_name, trait_name)
        } else {
            type_name.clone()
        };

        let (line_start, _) = span_lines(self.source, node.impl_token.span);
        let (_, line_end) = span_lines(self.source, node.brace_token.span.close());

        let inherits = if let Some((_, path, _)) = &node.trait_ {
            vec![path_to_string(path)]
        } else {
            Vec::new()
        };

        let decorators = extract_attributes(&node.attrs);
        let tok = self.token_string(node);

        self.entities.push(ASTEntity {
            entity_type: EntityType::Class,
            name: self.scoped_name(&scope),
            line_start,
            line_end,
            signature_hash: signature_hash(&tok),
            structure_hash: structure_hash(&tok, &type_name),
            inherits,
            decorators,
            ..ASTEntity::new(EntityType::Class, String::new(), 0, 0)
        });

        self.scope_chain.push(scope);
        syn::visit::visit_item_impl(self, node);
        self.scope_chain.pop();
    }

    // ── Methods inside impl blocks ───────────────────────────────────

    fn visit_impl_item_fn(&mut self, node: &'a syn::ImplItemFn) {
        let ident_str = node.sig.ident.to_string();
        let name = self.scoped_name(&ident_str);
        let (line_start, _) = span_lines(self.source, node.sig.fn_token.span);
        let (_, line_end) = span_lines(self.source, node.block.brace_token.span.close());

        let calls = extract_fn_calls(&node.block);
        let type_refs = collect_fn_type_refs(&node.sig);
        let params = extract_params(&node.sig);
        let decorators = extract_attributes(&node.attrs);

        let tok = self.token_string(node);
        let sig_hash = signature_hash(&tok);
        let str_hash = structure_hash(&tok, &ident_str);

        self.entities.push(ASTEntity {
            entity_type: EntityType::Function,
            name,
            line_start,
            line_end,
            signature_hash: sig_hash,
            structure_hash: str_hash,
            calls,
            type_refs,
            params,
            decorators,
            ..ASTEntity::new(EntityType::Function, String::new(), 0, 0)
        });

        syn::visit::visit_impl_item_fn(self, node);
    }

    // ── Structs ──────────────────────────────────────────────────────

    fn visit_item_struct(&mut self, node: &'a syn::ItemStruct) {
        let ident_str = node.ident.to_string();
        let name = self.scoped_name(&ident_str);
        let (line_start, _) = span_lines(self.source, node.struct_token.span);

        let line_end = match &node.fields {
            syn::Fields::Named(f) => span_lines(self.source, f.brace_token.span.close()).1,
            syn::Fields::Unnamed(f) => span_lines(self.source, f.paren_token.span.close()).1,
            syn::Fields::Unit => {
                if let Some(semi) = node.semi_token {
                    span_lines(self.source, semi.span).1
                } else {
                    line_start
                }
            }
        };

        let mut type_refs = Vec::new();
        let mut seen = HashSet::new();
        for field in &node.fields {
            collect_type_refs(&field.ty, &mut type_refs, &mut seen);
        }

        let decorators = extract_attributes(&node.attrs);
        let tok = self.token_string(node);

        self.entities.push(ASTEntity {
            entity_type: EntityType::Class,
            name,
            line_start,
            line_end,
            signature_hash: signature_hash(&tok),
            structure_hash: structure_hash(&tok, &ident_str),
            type_refs,
            decorators,
            ..ASTEntity::new(EntityType::Class, String::new(), 0, 0)
        });

        syn::visit::visit_item_struct(self, node);
    }

    // ── Enums ────────────────────────────────────────────────────────

    fn visit_item_enum(&mut self, node: &'a syn::ItemEnum) {
        let ident_str = node.ident.to_string();
        let name = self.scoped_name(&ident_str);
        let (line_start, _) = span_lines(self.source, node.enum_token.span);
        let (_, line_end) = span_lines(self.source, node.brace_token.span.close());

        let mut type_refs = Vec::new();
        let mut seen = HashSet::new();
        for variant in &node.variants {
            for field in &variant.fields {
                collect_type_refs(&field.ty, &mut type_refs, &mut seen);
            }
        }

        let decorators = extract_attributes(&node.attrs);
        let tok = self.token_string(node);

        self.entities.push(ASTEntity {
            entity_type: EntityType::Class,
            name,
            line_start,
            line_end,
            signature_hash: signature_hash(&tok),
            structure_hash: structure_hash(&tok, &ident_str),
            type_refs,
            decorators,
            ..ASTEntity::new(EntityType::Class, String::new(), 0, 0)
        });

        syn::visit::visit_item_enum(self, node);
    }

    // ── Traits ───────────────────────────────────────────────────────

    fn visit_item_trait(&mut self, node: &'a syn::ItemTrait) {
        let ident_str = node.ident.to_string();
        let name = self.scoped_name(&ident_str);
        let (line_start, _) = span_lines(self.source, node.trait_token.span);
        let (_, line_end) = span_lines(self.source, node.brace_token.span.close());

        let mut inherits = Vec::new();
        for bound in &node.supertraits {
            if let syn::TypeParamBound::Trait(tb) = bound {
                inherits.push(path_to_string(&tb.path));
            }
        }

        let decorators = extract_attributes(&node.attrs);
        let tok = self.token_string(node);

        self.entities.push(ASTEntity {
            entity_type: EntityType::Class,
            name,
            line_start,
            line_end,
            signature_hash: signature_hash(&tok),
            structure_hash: structure_hash(&tok, &ident_str),
            inherits,
            decorators,
            ..ASTEntity::new(EntityType::Class, String::new(), 0, 0)
        });

        syn::visit::visit_item_trait(self, node);
    }

    // ── Use (imports) ────────────────────────────────────────────────

    fn visit_item_use(&mut self, node: &'a syn::ItemUse) {
        let (line_start, _) = span_lines(self.source, node.use_token.span);
        let line_end = span_lines(self.source, node.semi_token.span).1;

        let pairs = flatten_use_tree(&node.tree, "");

        for (module, import_name) in pairs {
            let sig = format!("import:{}:{}", module, import_name);
            self.entities.push(ASTEntity {
                entity_type: EntityType::Import,
                name: import_name.clone(),
                line_start,
                line_end,
                signature_hash: sha256_short(&sig),
                structure_hash: sha256_short("other:import"),
                imports: vec![(module, import_name)],
                ..ASTEntity::new(EntityType::Import, String::new(), 0, 0)
            });
        }

        syn::visit::visit_item_use(self, node);
    }

    // ── Modules ──────────────────────────────────────────────────────

    fn visit_item_mod(&mut self, node: &'a syn::ItemMod) {
        let mod_name = node.ident.to_string();
        let (line_start, _) = span_lines(self.source, node.mod_token.span);

        let line_end = if let Some((ref brace, _)) = node.content {
            span_lines(self.source, brace.span.close()).1
        } else if let Some(semi) = node.semi {
            span_lines(self.source, semi.span).1
        } else {
            line_start
        };

        let name = self.scoped_name(&mod_name);
        let decorators = extract_attributes(&node.attrs);
        let tok = self.token_string(node);

        self.entities.push(ASTEntity {
            entity_type: EntityType::ModuleCode,
            name,
            line_start,
            line_end,
            signature_hash: signature_hash(&tok),
            structure_hash: structure_hash(&tok, &mod_name),
            decorators,
            ..ASTEntity::new(EntityType::ModuleCode, String::new(), 0, 0)
        });

        if node.content.is_some() {
            self.scope_chain.push(mod_name);
            syn::visit::visit_item_mod(self, node);
            self.scope_chain.pop();
        }
    }

    // ── Type aliases ─────────────────────────────────────────────────

    fn visit_item_type(&mut self, node: &'a syn::ItemType) {
        let ident_str = node.ident.to_string();
        let name = self.scoped_name(&ident_str);
        let (line_start, _) = span_lines(self.source, node.type_token.span);
        let line_end = span_lines(self.source, node.semi_token.span).1;

        let mut type_refs = Vec::new();
        let mut seen = HashSet::new();
        collect_type_refs(&node.ty, &mut type_refs, &mut seen);

        let decorators = extract_attributes(&node.attrs);
        let tok = self.token_string(node);

        self.entities.push(ASTEntity {
            entity_type: EntityType::Variable,
            name,
            line_start,
            line_end,
            signature_hash: signature_hash(&tok),
            structure_hash: structure_hash(&tok, &ident_str),
            type_refs,
            decorators,
            ..ASTEntity::new(EntityType::Variable, String::new(), 0, 0)
        });

        syn::visit::visit_item_type(self, node);
    }

    // ── Constants ────────────────────────────────────────────────────

    fn visit_item_const(&mut self, node: &'a syn::ItemConst) {
        let ident_str = node.ident.to_string();
        let name = self.scoped_name(&ident_str);
        let (line_start, _) = span_lines(self.source, node.const_token.span);
        let line_end = span_lines(self.source, node.semi_token.span).1;

        let mut type_refs = Vec::new();
        let mut seen = HashSet::new();
        collect_type_refs(&node.ty, &mut type_refs, &mut seen);

        let decorators = extract_attributes(&node.attrs);
        let tok = self.token_string(node);

        self.entities.push(ASTEntity {
            entity_type: EntityType::Variable,
            name,
            line_start,
            line_end,
            signature_hash: signature_hash(&tok),
            structure_hash: structure_hash(&tok, &ident_str),
            type_refs,
            decorators,
            ..ASTEntity::new(EntityType::Variable, String::new(), 0, 0)
        });

        syn::visit::visit_item_const(self, node);
    }

    // ── Statics ──────────────────────────────────────────────────────

    fn visit_item_static(&mut self, node: &'a syn::ItemStatic) {
        let ident_str = node.ident.to_string();
        let name = self.scoped_name(&ident_str);
        let (line_start, _) = span_lines(self.source, node.static_token.span);
        let line_end = span_lines(self.source, node.semi_token.span).1;

        let mut type_refs = Vec::new();
        let mut seen = HashSet::new();
        collect_type_refs(&node.ty, &mut type_refs, &mut seen);

        let decorators = extract_attributes(&node.attrs);
        let tok = self.token_string(node);

        self.entities.push(ASTEntity {
            entity_type: EntityType::Variable,
            name,
            line_start,
            line_end,
            signature_hash: signature_hash(&tok),
            structure_hash: structure_hash(&tok, &ident_str),
            type_refs,
            decorators,
            ..ASTEntity::new(EntityType::Variable, String::new(), 0, 0)
        });

        syn::visit::visit_item_static(self, node);
    }

    // ── macro_rules! ─────────────────────────────────────────────────

    fn visit_item_macro(&mut self, node: &'a syn::ItemMacro) {
        if node
            .mac
            .path
            .segments
            .last()
            .is_none_or(|s| s.ident != "macro_rules")
        {
            syn::visit::visit_item_macro(self, node);
            return;
        }

        if let Some(ref ident) = node.ident {
            let macro_name = ident.to_string();
            let name = self.scoped_name(&macro_name);
            let (line_start, _) =
                span_lines(self.source, node.mac.path.segments[0].ident.span());
            let end = span_lines(self.source, node.mac.delimiter.span().close()).1;
            let line_end = end.max(line_start);

            let tok = self.token_string(node);

            self.entities.push(ASTEntity {
                entity_type: EntityType::Function,
                name,
                line_start,
                line_end,
                signature_hash: signature_hash(&tok),
                structure_hash: structure_hash(&tok, &macro_name),
                ..ASTEntity::new(EntityType::Function, String::new(), 0, 0)
            });
        }

        syn::visit::visit_item_macro(self, node);
    }
}

// ---------------------------------------------------------------------------
// Public extractor
// ---------------------------------------------------------------------------

/// Rust language extractor using `syn` for full AST parsing.
pub struct RustExtractor;

impl LanguageExtractor for RustExtractor {
    fn language_id(&self) -> &'static str {
        "rust"
    }

    fn supported_extensions(&self) -> &[&'static str] {
        &[".rs"]
    }

    fn can_handle(&self, file_path: &str) -> bool {
        file_path.ends_with(".rs")
    }

    fn extract(&self, source: &str, _file_path: &str) -> Vec<ASTEntity> {
        if source.is_empty() || source.trim().is_empty() {
            return Vec::new();
        }

        let file = match syn::parse_file(source) {
            Ok(f) => f,
            Err(_) => return Vec::new(),
        };

        let mut visitor = RustVisitor::new(source);
        visitor.visit_file(&file);
        visitor.entities
    }
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;

    fn extract(source: &str) -> Vec<ASTEntity> {
        RustExtractor.extract(source, "test.rs")
    }

    fn names(entities: &[ASTEntity]) -> Vec<String> {
        entities.iter().map(|e| e.name.clone()).collect()
    }

    fn by_name<'a>(entities: &'a [ASTEntity], name: &str) -> &'a ASTEntity {
        entities
            .iter()
            .find(|e| e.name == name)
            .unwrap_or_else(|| panic!("no entity named '{}' in {:?}", name, names(entities)))
    }

    // ── Basic function ───────────────────────────────────────────────

    #[test]
    fn test_free_function() {
        let src = r#"
fn hello(x: i32, y: String) -> bool {
    println!("hi");
    true
}
"#;
        let entities = extract(src);
        let fns: Vec<_> = entities
            .iter()
            .filter(|e| e.entity_type == EntityType::Function)
            .collect();
        assert_eq!(fns.len(), 1);
        assert_eq!(fns[0].name, "hello");
        assert!(fns[0].params.contains(&"x".to_string()));
        assert!(fns[0].params.contains(&"y".to_string()));
        assert!(fns[0].type_refs.contains(&"String".to_string()));
    }

    // ── Struct ───────────────────────────────────────────────────────

    #[test]
    fn test_struct() {
        let src = r#"
pub struct Config {
    pub name: String,
    pub count: usize,
    pub inner: Option<Box<Config>>,
}
"#;
        let entities = extract(src);
        let structs: Vec<_> = entities
            .iter()
            .filter(|e| e.entity_type == EntityType::Class && e.name == "Config")
            .collect();
        assert_eq!(structs.len(), 1);
        assert!(structs[0].type_refs.contains(&"String".to_string()));
        assert!(structs[0].type_refs.contains(&"Option".to_string()));
        assert!(structs[0].type_refs.contains(&"Box".to_string()));
        assert!(structs[0].type_refs.contains(&"Config".to_string()));
    }

    // ── Enum ─────────────────────────────────────────────────────────

    #[test]
    fn test_enum() {
        let src = r#"
pub enum Shape {
    Circle(f64),
    Rectangle { width: f64, height: f64 },
    Point,
}
"#;
        let entities = extract(src);
        let enums: Vec<_> = entities
            .iter()
            .filter(|e| e.entity_type == EntityType::Class && e.name == "Shape")
            .collect();
        assert_eq!(enums.len(), 1);
    }

    // ── Trait with supertraits ───────────────────────────────────────

    #[test]
    fn test_trait_with_supertraits() {
        let src = r#"
pub trait Drawable: Clone + Send {
    fn draw(&self);
}
"#;
        let entities = extract(src);
        let traits: Vec<_> = entities
            .iter()
            .filter(|e| e.entity_type == EntityType::Class && e.name == "Drawable")
            .collect();
        assert_eq!(traits.len(), 1);
        assert!(traits[0].inherits.contains(&"Clone".to_string()));
        assert!(traits[0].inherits.contains(&"Send".to_string()));
    }

    // ── Impl block with methods ──────────────────────────────────────

    #[test]
    fn test_impl_methods() {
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
        let entities = extract(src);
        let methods: Vec<_> = entities
            .iter()
            .filter(|e| e.entity_type == EntityType::Function)
            .collect();
        let method_names: Vec<_> = methods.iter().map(|m| m.name.as_str()).collect();
        assert!(method_names.contains(&"Foo.new"));
        assert!(method_names.contains(&"Foo.bar"));

        let bar = by_name(&entities, "Foo.bar");
        assert!(bar.params.contains(&"&self".to_string()));
        assert!(bar.params.contains(&"x".to_string()));
        assert!(bar.type_refs.contains(&"String".to_string()));
    }

    // ── Impl Trait for Type ──────────────────────────────────────────

    #[test]
    fn test_impl_trait_for_type() {
        let src = r#"
struct MyStruct;

impl std::fmt::Display for MyStruct {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "MyStruct")
    }
}
"#;
        let entities = extract(src);
        let impls: Vec<_> = entities
            .iter()
            .filter(|e| e.entity_type == EntityType::Class && e.name.contains("MyStruct"))
            .collect();
        assert!(!impls.is_empty());
        let has_display_inherit = impls
            .iter()
            .any(|e| e.inherits.iter().any(|i| i.contains("Display")));
        assert!(has_display_inherit);
    }

    // ── Use/import extraction ────────────────────────────────────────

    #[test]
    fn test_use_imports() {
        let src = r#"
use std::collections::HashMap;
use std::io::{Read, Write};
use crate::models::ASTEntity;
"#;
        let entities = extract(src);
        let imports: Vec<_> = entities
            .iter()
            .filter(|e| e.entity_type == EntityType::Import)
            .collect();
        let import_names: Vec<_> = imports.iter().map(|i| i.name.as_str()).collect();
        assert!(import_names.contains(&"HashMap"));
        assert!(import_names.contains(&"Read"));
        assert!(import_names.contains(&"Write"));
        assert!(import_names.contains(&"ASTEntity"));
    }

    // ── Module ───────────────────────────────────────────────────────

    #[test]
    fn test_module() {
        let src = r#"
mod utils {
    pub fn helper() -> bool {
        true
    }
}
"#;
        let entities = extract(src);
        let mods: Vec<_> = entities
            .iter()
            .filter(|e| e.entity_type == EntityType::ModuleCode)
            .collect();
        assert_eq!(mods.len(), 1);
        assert_eq!(mods[0].name, "utils");

        let fns: Vec<_> = entities
            .iter()
            .filter(|e| e.entity_type == EntityType::Function)
            .collect();
        assert_eq!(fns.len(), 1);
        assert_eq!(fns[0].name, "utils.helper");
    }

    // ── Type alias ───────────────────────────────────────────────────

    #[test]
    fn test_type_alias() {
        let src = r#"
type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;
"#;
        let entities = extract(src);
        let aliases: Vec<_> = entities
            .iter()
            .filter(|e| e.entity_type == EntityType::Variable && e.name == "Result")
            .collect();
        assert_eq!(aliases.len(), 1);
        assert!(aliases[0].type_refs.contains(&"Box".to_string()));
    }

    // ── Const and static ─────────────────────────────────────────────

    #[test]
    fn test_const_and_static() {
        let src = r#"
const MAX_SIZE: usize = 1024;
static COUNTER: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
"#;
        let entities = extract(src);
        let vars: Vec<_> = entities
            .iter()
            .filter(|e| e.entity_type == EntityType::Variable)
            .collect();
        let var_names: Vec<_> = vars.iter().map(|v| v.name.as_str()).collect();
        assert!(var_names.contains(&"MAX_SIZE"));
        assert!(var_names.contains(&"COUNTER"));
    }

    // ── macro_rules! ─────────────────────────────────────────────────

    #[test]
    fn test_macro_rules() {
        let src = r#"
macro_rules! my_macro {
    ($x:expr) => {
        println!("{}", $x);
    };
}
"#;
        let entities = extract(src);
        let macros: Vec<_> = entities
            .iter()
            .filter(|e| e.entity_type == EntityType::Function && e.name == "my_macro")
            .collect();
        assert_eq!(macros.len(), 1);
    }

    // ── Function calls extraction ────────────────────────────────────

    #[test]
    fn test_function_calls() {
        let src = r#"
fn process() {
    let x = compute();
    let y = x.transform();
    helper(x, y);
}
"#;
        let entities = extract(src);
        let f = by_name(&entities, "process");
        assert!(f.calls.contains(&"compute".to_string()));
        assert!(f.calls.contains(&"transform".to_string()));
        assert!(f.calls.contains(&"helper".to_string()));
    }

    // ── Attributes as decorators ─────────────────────────────────────

    #[test]
    fn test_attributes() {
        let src = r#"
#[derive(Debug, Clone)]
#[serde(rename_all = "snake_case")]
pub struct Config {
    name: String,
}
"#;
        let entities = extract(src);
        let s = by_name(&entities, "Config");
        assert!(s.decorators.contains(&"derive".to_string()));
        assert!(s.decorators.contains(&"serde".to_string()));
    }

    // ── Empty / invalid source ───────────────────────────────────────

    #[test]
    fn test_empty_source() {
        assert!(extract("").is_empty());
        assert!(extract("   \n  ").is_empty());
    }

    #[test]
    fn test_invalid_source() {
        let src = "fn foo( { this is not valid rust }}}}";
        let entities = extract(src);
        assert!(entities.is_empty());
    }

    // ── Hashing consistency ──────────────────────────────────────────

    #[test]
    fn test_hashes_populated() {
        let src = r#"
fn foo() {
    bar();
}
"#;
        let entities = extract(src);
        let f = by_name(&entities, "foo");
        assert!(!f.signature_hash.is_empty());
        assert!(!f.structure_hash.is_empty());
        assert_eq!(f.signature_hash.len(), 12);
        assert_eq!(f.structure_hash.len(), 12);
    }

    #[test]
    fn test_rename_changes_signature_but_not_structure() {
        let src_a = "fn alpha() { }\n";
        let src_b = "fn beta() { }\n";
        let a = extract(src_a);
        let b = extract(src_b);
        let fa = by_name(&a, "alpha");
        let fb = by_name(&b, "beta");
        assert_ne!(fa.signature_hash, fb.signature_hash);
        assert_eq!(fa.structure_hash, fb.structure_hash);
    }

    // ── can_handle / language_id ─────────────────────────────────────

    #[test]
    fn test_can_handle() {
        let ext = RustExtractor;
        assert!(ext.can_handle("src/main.rs"));
        assert!(ext.can_handle("lib.rs"));
        assert!(!ext.can_handle("main.py"));
        assert!(!ext.can_handle("main.rst"));
    }

    #[test]
    fn test_language_id() {
        assert_eq!(RustExtractor.language_id(), "rust");
    }

    #[test]
    fn test_supported_extensions() {
        assert_eq!(RustExtractor.supported_extensions(), &[".rs"]);
    }

    // ── Complex scenario ─────────────────────────────────────────────

    #[test]
    fn test_full_file() {
        let src = r#"
use std::collections::HashMap;

const VERSION: u32 = 1;

pub trait Storage: Send + Sync {
    fn get(&self, key: &str) -> Option<String>;
}

pub struct MemoryStore {
    data: HashMap<String, String>,
}

impl Storage for MemoryStore {
    fn get(&self, key: &str) -> Option<String> {
        self.data.get(key).cloned()
    }
}

impl MemoryStore {
    pub fn new() -> Self {
        MemoryStore {
            data: HashMap::new(),
        }
    }

    pub fn insert(&mut self, key: String, value: String) {
        self.data.insert(key, value);
    }
}

mod tests {
    fn helper() -> bool {
        true
    }
}
"#;
        let entities = extract(src);

        // All expected entity types are present
        let types: HashSet<_> = entities.iter().map(|e| e.entity_type).collect();
        assert!(types.contains(&EntityType::Import));
        assert!(types.contains(&EntityType::Variable));
        assert!(types.contains(&EntityType::Class));
        assert!(types.contains(&EntityType::Function));
        assert!(types.contains(&EntityType::ModuleCode));

        // Import
        let imports: Vec<_> = entities
            .iter()
            .filter(|e| e.entity_type == EntityType::Import)
            .collect();
        assert!(imports.iter().any(|i| i.name == "HashMap"));

        // Trait supertraits
        let storage = by_name(&entities, "Storage");
        assert!(storage.inherits.contains(&"Send".to_string()));
        assert!(storage.inherits.contains(&"Sync".to_string()));

        // Struct type refs
        let store = entities
            .iter()
            .find(|e| e.entity_type == EntityType::Class && e.name == "MemoryStore")
            .expect("MemoryStore struct");
        assert!(store.type_refs.contains(&"HashMap".to_string()));

        // Scoped methods
        let fn_names: Vec<_> = entities
            .iter()
            .filter(|e| e.entity_type == EntityType::Function)
            .map(|e| e.name.clone())
            .collect();
        assert!(fn_names.contains(&"MemoryStore.new".to_string()));
        assert!(fn_names.contains(&"MemoryStore.insert".to_string()));
        // M12: trait impl methods are scoped as <Type as Trait>.method
        assert!(fn_names.contains(&"<MemoryStore as Storage>.get".to_string()));

        // Scoped module function
        assert!(fn_names.contains(&"tests.helper".to_string()));
    }
}
