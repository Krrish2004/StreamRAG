//! Rust source code parser using `syn`.
//!
//! Extracts code entities (functions, structs, enums, traits, impls, modules,
//! imports, type aliases, constants, statics, macros) from Rust source files,
//! returning them as msgpack-compatible `rmpv::Value` maps.

use std::collections::HashSet;

use rmpv::Value;
use sha2::{Digest, Sha256};
use syn::spanned::Spanned;

// ---------------------------------------------------------------------------
// Builtin filter sets (matching Python's RUST_BUILTINS and RUST_COMMON_METHODS)
// ---------------------------------------------------------------------------

fn rust_builtins() -> HashSet<&'static str> {
    [
        // Macros
        "println", "eprintln", "print", "eprint", "dbg",
        "format", "write", "writeln",
        "vec", "panic", "todo", "unimplemented", "unreachable",
        "assert", "assert_eq", "assert_ne", "debug_assert",
        "cfg", "env", "include", "include_str", "include_bytes",
        "concat", "stringify", "line", "column", "file", "module_path",
        "option_env", "matches", "compile_error",
        // Primitive types
        "bool", "char", "str", "i8", "i16", "i32", "i64", "i128", "isize",
        "u8", "u16", "u32", "u64", "u128", "usize", "f32", "f64",
        // Core types / prelude
        "Box", "Vec", "String", "Option", "Result",
        "Some", "None", "Ok", "Err",
        "Clone", "Copy", "Send", "Sync", "Sized", "Unpin",
        "Drop", "Default", "Debug", "Display",
        "Fn", "FnMut", "FnOnce",
        "Iterator", "IntoIterator", "ExactSizeIterator",
        "From", "Into", "TryFrom", "TryInto",
        "AsRef", "AsMut", "Borrow", "BorrowMut",
        "Eq", "PartialEq", "Ord", "PartialOrd", "Hash",
        "Add", "Sub", "Mul", "Div", "Rem", "Neg", "Not",
        "Deref", "DerefMut", "Index", "IndexMut",
        "Read", "Write", "Seek", "BufRead",
        "ToOwned", "ToString",
        // Keywords
        "self", "Self", "crate", "super", "pub", "mod",
        "let", "mut", "const", "static", "ref", "move",
        "async", "await", "unsafe", "extern", "dyn",
        "true", "false",
        "fn", "struct", "enum", "trait", "type", "match",
        "if", "else", "loop", "while", "for", "in",
        "break", "continue", "return",
        "impl", "where", "use",
        // Std modules / common types
        "std", "core", "alloc", "collections",
        "io", "fs", "path", "net", "sync", "thread",
        "fmt", "mem", "ptr", "ops", "iter", "num",
        "rc", "arc", "cell", "once",
        "HashMap", "HashSet", "BTreeMap", "BTreeSet", "VecDeque", "LinkedList",
        "Arc", "Rc", "Mutex", "RwLock", "Cell", "RefCell",
        "Pin", "Waker", "Future", "Poll",
        "Path", "PathBuf", "OsStr", "OsString",
        "Cow", "PhantomData",
        "process", "error", "time", "string", "convert",
        "marker", "any", "hash", "cmp", "borrow", "boxed", "pin",
        "task", "future", "slice",
    ]
    .iter()
    .copied()
    .collect()
}

fn rust_common_methods() -> HashSet<&'static str> {
    [
        "new", "default", "clone", "to_string", "to_owned",
        "unwrap", "expect", "unwrap_or", "unwrap_or_else", "unwrap_or_default",
        "is_some", "is_none", "is_ok", "is_err",
        "map", "and_then", "or_else", "map_err", "ok", "err",
        "as_ref", "as_mut", "as_str", "as_bytes", "as_slice",
        "into", "from", "try_into", "try_from",
        "iter", "into_iter", "iter_mut",
        "collect", "filter", "fold", "for_each", "any", "all",
        "find", "position", "enumerate", "zip", "chain", "take", "skip",
        "flat_map", "count", "sum", "product", "min", "max",
        "len", "is_empty", "contains", "push", "pop", "insert", "remove",
        "get", "get_mut", "entry", "or_insert", "or_default",
        "read", "write", "flush", "close",
        "lock", "unlock", "try_lock",
        "fmt", "eq", "ne", "cmp", "partial_cmp", "hash",
        "with_capacity", "capacity", "reserve", "shrink_to_fit",
        "extend", "drain", "retain", "clear", "truncate",
        "join", "split", "trim", "starts_with", "ends_with", "replace",
        "borrow", "borrow_mut", "deref", "deref_mut",
        "display", "debug",
        "first", "last", "to_vec",
    ]
    .iter()
    .copied()
    .collect()
}

fn is_builtin(name: &str, builtins: &HashSet<&str>, common_methods: &HashSet<&str>) -> bool {
    if builtins.contains(name) || common_methods.contains(name) {
        return true;
    }
    // Check the last segment of dotted names (e.g. "foo.push" -> "push")
    if let Some(dot_idx) = name.rfind('.') {
        let bare = &name[dot_idx + 1..];
        if common_methods.contains(bare) || builtins.contains(bare) {
            return true;
        }
        let receiver = &name[..dot_idx];
        if builtins.contains(receiver) {
            return true;
        }
    }
    false
}

// ---------------------------------------------------------------------------
// Hash utilities
// ---------------------------------------------------------------------------

fn sha256_short(text: &str) -> String {
    let mut hasher = Sha256::new();
    hasher.update(text.as_bytes());
    let result = hasher.finalize();
    // First 12 hex chars = first 6 bytes
    hex_encode_6(&result[..6])
}

fn hex_encode_6(bytes: &[u8]) -> String {
    let mut s = String::with_capacity(12);
    for &b in bytes {
        s.push_str(&format!("{:02x}", b));
    }
    s
}

// ---------------------------------------------------------------------------
// Source text extraction helpers
// ---------------------------------------------------------------------------


// ---------------------------------------------------------------------------
// Line number helpers
// ---------------------------------------------------------------------------

fn span_line_start(span: proc_macro2::Span) -> usize {
    span.start().line // proc_macro2 gives 1-based lines
}

fn span_line_end(span: proc_macro2::Span) -> usize {
    span.end().line
}

// ---------------------------------------------------------------------------
// Entity construction helper
// ---------------------------------------------------------------------------

#[allow(clippy::too_many_arguments)]
fn make_entity(
    entity_type: &str,
    name: &str,
    line_start: usize,
    line_end: usize,
    source_text: &str,
    calls: Vec<String>,
    inherits: Vec<String>,
    type_refs: Vec<String>,
    decorators: Vec<String>,
    imports: Vec<(String, String)>,
    params: Vec<String>,
) -> Value {
    let signature_hash = sha256_short(source_text);
    let structure_hash = sha256_short(&source_text.replacen(name, "___", 1));

    let import_values: Vec<Value> = imports
        .into_iter()
        .map(|(module, item)| {
            Value::Array(vec![Value::from(module), Value::from(item)])
        })
        .collect();

    Value::Map(vec![
        (Value::from("entity_type"), Value::from(entity_type)),
        (Value::from("name"), Value::from(name)),
        (Value::from("line_start"), Value::from(line_start as i64)),
        (Value::from("line_end"), Value::from(line_end as i64)),
        (Value::from("signature_hash"), Value::from(signature_hash)),
        (Value::from("structure_hash"), Value::from(structure_hash)),
        (
            Value::from("calls"),
            Value::Array(calls.into_iter().map(Value::from).collect()),
        ),
        (
            Value::from("inherits"),
            Value::Array(inherits.into_iter().map(Value::from).collect()),
        ),
        (
            Value::from("type_refs"),
            Value::Array(type_refs.into_iter().map(Value::from).collect()),
        ),
        (
            Value::from("decorators"),
            Value::Array(decorators.into_iter().map(Value::from).collect()),
        ),
        (Value::from("imports"), Value::Array(import_values)),
        (
            Value::from("params"),
            Value::Array(params.into_iter().map(Value::from).collect()),
        ),
    ])
}

// ---------------------------------------------------------------------------
// Call extraction from expressions
// ---------------------------------------------------------------------------

fn extract_calls_from_expr(
    expr: &syn::Expr,
    calls: &mut Vec<String>,
    seen: &mut HashSet<String>,
    builtins: &HashSet<&str>,
    common_methods: &HashSet<&str>,
) {
    match expr {
        syn::Expr::Call(call) => {
            // Function call: foo(), Foo::bar(), path::func()
            if let Some(name) = callee_name(&call.func) {
                if !is_builtin(&name, builtins, common_methods) && seen.insert(name.clone()) {
                    calls.push(name);
                }
            }
            // Recurse into arguments
            for arg in &call.args {
                extract_calls_from_expr(arg, calls, seen, builtins, common_methods);
            }
            // Recurse into the function expression itself (for chained calls)
            extract_calls_from_expr(&call.func, calls, seen, builtins, common_methods);
        }
        syn::Expr::MethodCall(method) => {
            let method_name = method.method.to_string();
            if !is_builtin(&method_name, builtins, common_methods) && seen.insert(method_name.clone()) {
                calls.push(method_name);
            }
            // Recurse into receiver and arguments
            extract_calls_from_expr(&method.receiver, calls, seen, builtins, common_methods);
            for arg in &method.args {
                extract_calls_from_expr(arg, calls, seen, builtins, common_methods);
            }
        }
        syn::Expr::Macro(mac) => {
            // Macro invocation: println!(), vec![], etc.
            let macro_name = macro_path_name(&mac.mac.path);
            if !is_builtin(&macro_name, builtins, common_methods) && seen.insert(macro_name.clone()) {
                calls.push(macro_name);
            }
        }
        syn::Expr::Block(block) => {
            extract_calls_from_block(&block.block, calls, seen, builtins, common_methods);
        }
        syn::Expr::If(expr_if) => {
            extract_calls_from_expr(&expr_if.cond, calls, seen, builtins, common_methods);
            extract_calls_from_block(&expr_if.then_branch, calls, seen, builtins, common_methods);
            if let Some((_, else_expr)) = &expr_if.else_branch {
                extract_calls_from_expr(else_expr, calls, seen, builtins, common_methods);
            }
        }
        syn::Expr::Match(expr_match) => {
            extract_calls_from_expr(&expr_match.expr, calls, seen, builtins, common_methods);
            for arm in &expr_match.arms {
                extract_calls_from_expr(&arm.body, calls, seen, builtins, common_methods);
                if let Some(guard) = &arm.guard {
                    extract_calls_from_expr(&guard.1, calls, seen, builtins, common_methods);
                }
            }
        }
        syn::Expr::Loop(expr_loop) => {
            extract_calls_from_block(&expr_loop.body, calls, seen, builtins, common_methods);
        }
        syn::Expr::While(expr_while) => {
            extract_calls_from_expr(&expr_while.cond, calls, seen, builtins, common_methods);
            extract_calls_from_block(&expr_while.body, calls, seen, builtins, common_methods);
        }
        syn::Expr::ForLoop(expr_for) => {
            extract_calls_from_expr(&expr_for.expr, calls, seen, builtins, common_methods);
            extract_calls_from_block(&expr_for.body, calls, seen, builtins, common_methods);
        }
        syn::Expr::Return(ret) => {
            if let Some(expr) = &ret.expr {
                extract_calls_from_expr(expr, calls, seen, builtins, common_methods);
            }
        }
        syn::Expr::Let(expr_let) => {
            extract_calls_from_expr(&expr_let.expr, calls, seen, builtins, common_methods);
        }
        syn::Expr::Assign(assign) => {
            extract_calls_from_expr(&assign.left, calls, seen, builtins, common_methods);
            extract_calls_from_expr(&assign.right, calls, seen, builtins, common_methods);
        }
        syn::Expr::Binary(bin) => {
            extract_calls_from_expr(&bin.left, calls, seen, builtins, common_methods);
            extract_calls_from_expr(&bin.right, calls, seen, builtins, common_methods);
        }
        syn::Expr::Unary(unary) => {
            extract_calls_from_expr(&unary.expr, calls, seen, builtins, common_methods);
        }
        syn::Expr::Reference(reference) => {
            extract_calls_from_expr(&reference.expr, calls, seen, builtins, common_methods);
        }
        syn::Expr::Try(try_expr) => {
            extract_calls_from_expr(&try_expr.expr, calls, seen, builtins, common_methods);
        }
        syn::Expr::Await(await_expr) => {
            extract_calls_from_expr(&await_expr.base, calls, seen, builtins, common_methods);
        }
        syn::Expr::Field(field) => {
            extract_calls_from_expr(&field.base, calls, seen, builtins, common_methods);
        }
        syn::Expr::Index(index) => {
            extract_calls_from_expr(&index.expr, calls, seen, builtins, common_methods);
            extract_calls_from_expr(&index.index, calls, seen, builtins, common_methods);
        }
        syn::Expr::Tuple(tuple) => {
            for elem in &tuple.elems {
                extract_calls_from_expr(elem, calls, seen, builtins, common_methods);
            }
        }
        syn::Expr::Array(array) => {
            for elem in &array.elems {
                extract_calls_from_expr(elem, calls, seen, builtins, common_methods);
            }
        }
        syn::Expr::Paren(paren) => {
            extract_calls_from_expr(&paren.expr, calls, seen, builtins, common_methods);
        }
        syn::Expr::Struct(struct_expr) => {
            for field in &struct_expr.fields {
                extract_calls_from_expr(&field.expr, calls, seen, builtins, common_methods);
            }
            if let Some(rest) = &struct_expr.rest {
                extract_calls_from_expr(rest, calls, seen, builtins, common_methods);
            }
        }
        syn::Expr::Closure(closure) => {
            extract_calls_from_expr(&closure.body, calls, seen, builtins, common_methods);
        }
        syn::Expr::Unsafe(unsafe_expr) => {
            extract_calls_from_block(&unsafe_expr.block, calls, seen, builtins, common_methods);
        }
        syn::Expr::Async(async_expr) => {
            extract_calls_from_block(&async_expr.block, calls, seen, builtins, common_methods);
        }
        syn::Expr::Cast(cast) => {
            extract_calls_from_expr(&cast.expr, calls, seen, builtins, common_methods);
        }
        syn::Expr::Range(range) => {
            if let Some(start) = &range.start {
                extract_calls_from_expr(start, calls, seen, builtins, common_methods);
            }
            if let Some(end) = &range.end {
                extract_calls_from_expr(end, calls, seen, builtins, common_methods);
            }
        }
        syn::Expr::Repeat(repeat) => {
            extract_calls_from_expr(&repeat.expr, calls, seen, builtins, common_methods);
            extract_calls_from_expr(&repeat.len, calls, seen, builtins, common_methods);
        }
        _ => {}
    }
}

fn extract_calls_from_block(
    block: &syn::Block,
    calls: &mut Vec<String>,
    seen: &mut HashSet<String>,
    builtins: &HashSet<&str>,
    common_methods: &HashSet<&str>,
) {
    for stmt in &block.stmts {
        match stmt {
            syn::Stmt::Local(local) => {
                if let Some(init) = &local.init {
                    extract_calls_from_expr(&init.expr, calls, seen, builtins, common_methods);
                    if let Some((_, diverge)) = &init.diverge {
                        extract_calls_from_expr(diverge, calls, seen, builtins, common_methods);
                    }
                }
            }
            syn::Stmt::Expr(expr, _) => {
                extract_calls_from_expr(expr, calls, seen, builtins, common_methods);
            }
            syn::Stmt::Item(_) => {
                // Nested items are handled at the top level
            }
            syn::Stmt::Macro(mac) => {
                let macro_name = macro_path_name(&mac.mac.path);
                if !is_builtin(&macro_name, builtins, common_methods)
                    && seen.insert(macro_name.clone())
                {
                    calls.push(macro_name);
                }
            }
        }
    }
}

fn callee_name(expr: &syn::Expr) -> Option<String> {
    match expr {
        syn::Expr::Path(path) => {
            // Simple function call: foo() or path::to::func()
            Some(path_to_string(&path.path))
        }
        _ => None,
    }
}

fn path_to_string(path: &syn::Path) -> String {
    path.segments
        .iter()
        .map(|seg| seg.ident.to_string())
        .collect::<Vec<_>>()
        .join("::")
}

fn macro_path_name(path: &syn::Path) -> String {
    // For macros, return just the last segment name (without !)
    if let Some(last) = path.segments.last() {
        last.ident.to_string()
    } else {
        String::new()
    }
}

// ---------------------------------------------------------------------------
// Type reference extraction from function signatures
// ---------------------------------------------------------------------------

fn extract_type_refs_from_type(
    ty: &syn::Type,
    refs: &mut Vec<String>,
    seen: &mut HashSet<String>,
    builtins: &HashSet<&str>,
) {
    match ty {
        syn::Type::Path(type_path) => {
            // Get the type name (just the last segment for simple types,
            // or the full path for qualified types)
            if let Some(last_seg) = type_path.path.segments.last() {
                let name = last_seg.ident.to_string();
                if !builtins.contains(name.as_str()) && seen.insert(name.clone()) {
                    refs.push(name);
                }
                // Recurse into generic arguments
                if let syn::PathArguments::AngleBracketed(args) = &last_seg.arguments {
                    for arg in &args.args {
                        if let syn::GenericArgument::Type(inner_ty) = arg {
                            extract_type_refs_from_type(inner_ty, refs, seen, builtins);
                        }
                    }
                }
            }
        }
        syn::Type::Reference(reference) => {
            extract_type_refs_from_type(&reference.elem, refs, seen, builtins);
        }
        syn::Type::Slice(slice) => {
            extract_type_refs_from_type(&slice.elem, refs, seen, builtins);
        }
        syn::Type::Array(array) => {
            extract_type_refs_from_type(&array.elem, refs, seen, builtins);
        }
        syn::Type::Tuple(tuple) => {
            for elem in &tuple.elems {
                extract_type_refs_from_type(elem, refs, seen, builtins);
            }
        }
        syn::Type::Paren(paren) => {
            extract_type_refs_from_type(&paren.elem, refs, seen, builtins);
        }
        syn::Type::ImplTrait(impl_trait) => {
            for bound in &impl_trait.bounds {
                if let syn::TypeParamBound::Trait(trait_bound) = bound {
                    extract_type_refs_from_path(&trait_bound.path, refs, seen, builtins);
                }
            }
        }
        syn::Type::TraitObject(trait_obj) => {
            for bound in &trait_obj.bounds {
                if let syn::TypeParamBound::Trait(trait_bound) = bound {
                    extract_type_refs_from_path(&trait_bound.path, refs, seen, builtins);
                }
            }
        }
        syn::Type::Ptr(ptr) => {
            extract_type_refs_from_type(&ptr.elem, refs, seen, builtins);
        }
        syn::Type::BareFn(bare_fn) => {
            for input in &bare_fn.inputs {
                extract_type_refs_from_type(&input.ty, refs, seen, builtins);
            }
            if let syn::ReturnType::Type(_, ret_ty) = &bare_fn.output {
                extract_type_refs_from_type(ret_ty, refs, seen, builtins);
            }
        }
        _ => {}
    }
}

fn extract_type_refs_from_path(
    path: &syn::Path,
    refs: &mut Vec<String>,
    seen: &mut HashSet<String>,
    builtins: &HashSet<&str>,
) {
    if let Some(last_seg) = path.segments.last() {
        let name = last_seg.ident.to_string();
        if !builtins.contains(name.as_str()) && seen.insert(name.clone()) {
            refs.push(name);
        }
        if let syn::PathArguments::AngleBracketed(args) = &last_seg.arguments {
            for arg in &args.args {
                if let syn::GenericArgument::Type(inner_ty) = arg {
                    extract_type_refs_from_type(inner_ty, refs, &mut HashSet::new(), builtins);
                }
            }
        }
    }
}

fn extract_fn_type_refs(
    sig: &syn::Signature,
    builtins: &HashSet<&str>,
) -> Vec<String> {
    let mut refs = Vec::new();
    let mut seen = HashSet::new();

    // Parameter types
    for input in &sig.inputs {
        match input {
            syn::FnArg::Typed(pat_type) => {
                extract_type_refs_from_type(&pat_type.ty, &mut refs, &mut seen, builtins);
            }
            syn::FnArg::Receiver(_) => {
                // self / &self / &mut self — skip
            }
        }
    }

    // Return type
    if let syn::ReturnType::Type(_, ret_ty) = &sig.output {
        extract_type_refs_from_type(ret_ty, &mut refs, &mut seen, builtins);
    }

    // Generic type bounds
    for param in &sig.generics.params {
        if let syn::GenericParam::Type(type_param) = param {
            for bound in &type_param.bounds {
                if let syn::TypeParamBound::Trait(trait_bound) = bound {
                    extract_type_refs_from_path(&trait_bound.path, &mut refs, &mut seen, builtins);
                }
            }
        }
    }

    if let Some(where_clause) = &sig.generics.where_clause {
        for predicate in &where_clause.predicates {
            if let syn::WherePredicate::Type(pred_type) = predicate {
                for bound in &pred_type.bounds {
                    if let syn::TypeParamBound::Trait(trait_bound) = bound {
                        extract_type_refs_from_path(
                            &trait_bound.path,
                            &mut refs,
                            &mut seen,
                            builtins,
                        );
                    }
                }
            }
        }
    }

    refs
}

// ---------------------------------------------------------------------------
// Parameter extraction
// ---------------------------------------------------------------------------

fn extract_params(sig: &syn::Signature) -> Vec<String> {
    let mut params = Vec::new();
    for input in &sig.inputs {
        match input {
            syn::FnArg::Receiver(_) => {
                // Skip self, &self, &mut self
            }
            syn::FnArg::Typed(pat_type) => {
                extract_pat_names(&pat_type.pat, &mut params);
            }
        }
    }
    params
}

fn extract_pat_names(pat: &syn::Pat, names: &mut Vec<String>) {
    match pat {
        syn::Pat::Ident(ident) => {
            names.push(ident.ident.to_string());
        }
        syn::Pat::Tuple(tuple) => {
            for elem in &tuple.elems {
                extract_pat_names(elem, names);
            }
        }
        syn::Pat::Struct(pat_struct) => {
            for field in &pat_struct.fields {
                extract_pat_names(&field.pat, names);
            }
        }
        syn::Pat::TupleStruct(ts) => {
            for elem in &ts.elems {
                extract_pat_names(elem, names);
            }
        }
        syn::Pat::Reference(reference) => {
            extract_pat_names(&reference.pat, names);
        }
        syn::Pat::Wild(_) => {
            names.push("_".to_string());
        }
        _ => {}
    }
}

// ---------------------------------------------------------------------------
// Decorator / attribute extraction
// ---------------------------------------------------------------------------

fn extract_decorators(attrs: &[syn::Attribute]) -> Vec<String> {
    let mut decorators = Vec::new();
    for attr in attrs {
        // Get the attribute path (e.g., "test", "derive", "cfg")
        let path = path_to_string(attr.path());

        // For derive attributes, include the arguments
        if path == "derive" {
            if let syn::Meta::List(list) = &attr.meta {
                let tokens = list.tokens.to_string();
                decorators.push(format!("derive({})", tokens));
            } else {
                decorators.push(path);
            }
        } else if path == "cfg" {
            if let syn::Meta::List(list) = &attr.meta {
                let tokens = list.tokens.to_string();
                decorators.push(format!("cfg({})", tokens));
            } else {
                decorators.push(path);
            }
        } else {
            decorators.push(path);
        }
    }
    decorators
}

// ---------------------------------------------------------------------------
// Import extraction from use statements
// ---------------------------------------------------------------------------

fn extract_imports_from_use(
    use_tree: &syn::UseTree,
    prefix: &str,
) -> Vec<(String, String)> {
    let mut imports = Vec::new();

    match use_tree {
        syn::UseTree::Path(use_path) => {
            let new_prefix = if prefix.is_empty() {
                use_path.ident.to_string()
            } else {
                format!("{}::{}", prefix, use_path.ident)
            };
            imports.extend(extract_imports_from_use(&use_path.tree, &new_prefix));
        }
        syn::UseTree::Name(use_name) => {
            let name = use_name.ident.to_string();
            imports.push((prefix.to_string(), name));
        }
        syn::UseTree::Rename(use_rename) => {
            let orig_name = use_rename.ident.to_string();
            imports.push((prefix.to_string(), orig_name));
        }
        syn::UseTree::Glob(_) => {
            imports.push((prefix.to_string(), "*".to_string()));
        }
        syn::UseTree::Group(group) => {
            for item in &group.items {
                imports.extend(extract_imports_from_use(item, prefix));
            }
        }
    }

    imports
}

// ---------------------------------------------------------------------------
// Source text for various item kinds (using quote to get full text)
// ---------------------------------------------------------------------------

/// Get source text for an item using line-based extraction.
/// This is more reliable than span-based extraction since syn spans
/// may not cover the complete item text.
fn source_text_by_lines(source: &str, line_start: usize, line_end: usize) -> String {
    let lines: Vec<&str> = source.lines().collect();
    if line_start == 0 || line_end == 0 || line_start > lines.len() {
        return String::new();
    }
    let start = line_start - 1; // Convert to 0-indexed
    let end = line_end.min(lines.len()); // Clamp
    lines[start..end].join("\n")
}

// ---------------------------------------------------------------------------
// Main parser
// ---------------------------------------------------------------------------

/// Parse Rust source code and return a msgpack value with the extracted entities.
pub fn parse_rust(source: &str, _file_path: &str) -> Value {
    if source.trim().is_empty() {
        return Value::Map(vec![
            (Value::from("ok"), Value::from(true)),
            (Value::from("entities"), Value::Array(vec![])),
        ]);
    }

    let file = match syn::parse_file(source) {
        Ok(f) => f,
        Err(e) => {
            return Value::Map(vec![
                (Value::from("ok"), Value::from(false)),
                (
                    Value::from("error"),
                    Value::from(format!("Rust parse error: {}", e)),
                ),
            ]);
        }
    };

    let builtins = rust_builtins();
    let common_methods = rust_common_methods();
    let mut entities = Vec::new();

    for item in &file.items {
        process_item(source, item, &[], &builtins, &common_methods, &mut entities);
    }

    Value::Map(vec![
        (Value::from("ok"), Value::from(true)),
        (
            Value::from("entities"),
            Value::Array(entities),
        ),
    ])
}

fn process_item(
    source: &str,
    item: &syn::Item,
    scope: &[String],
    builtins: &HashSet<&str>,
    common_methods: &HashSet<&str>,
    entities: &mut Vec<Value>,
) {
    match item {
        syn::Item::Fn(item_fn) => {
            process_fn(source, item_fn, scope, builtins, common_methods, entities);
        }
        syn::Item::Struct(item_struct) => {
            process_struct(source, item_struct, scope, builtins, entities);
        }
        syn::Item::Enum(item_enum) => {
            process_enum(source, item_enum, scope, builtins, entities);
        }
        syn::Item::Trait(item_trait) => {
            process_trait(source, item_trait, scope, builtins, common_methods, entities);
        }
        syn::Item::Impl(item_impl) => {
            process_impl(source, item_impl, scope, builtins, common_methods, entities);
        }
        syn::Item::Mod(item_mod) => {
            process_mod(source, item_mod, scope, builtins, common_methods, entities);
        }
        syn::Item::Use(item_use) => {
            process_use(source, item_use, scope, entities);
        }
        syn::Item::Type(item_type) => {
            process_type_alias(source, item_type, scope, builtins, entities);
        }
        syn::Item::Const(item_const) => {
            process_const(source, item_const, scope, builtins, entities);
        }
        syn::Item::Static(item_static) => {
            process_static(source, item_static, scope, builtins, entities);
        }
        syn::Item::Macro(item_macro) => {
            process_macro(source, item_macro, scope, entities);
        }
        _ => {}
    }
}

// ---------------------------------------------------------------------------
// Item processors
// ---------------------------------------------------------------------------

fn scoped_name(name: &str, scope: &[String]) -> String {
    if scope.is_empty() {
        name.to_string()
    } else {
        format!("{}.{}", scope.join("."), name)
    }
}

fn process_fn(
    source: &str,
    item_fn: &syn::ItemFn,
    scope: &[String],
    builtins: &HashSet<&str>,
    common_methods: &HashSet<&str>,
    entities: &mut Vec<Value>,
) {
    let name = item_fn.sig.ident.to_string();
    let scoped = scoped_name(&name, scope);

    let line_start = span_line_start(item_fn.span());
    let line_end = span_line_end(item_fn.span());
    let src_text = source_text_by_lines(source, line_start, line_end);

    let mut calls = Vec::new();
    let mut seen = HashSet::new();
    extract_calls_from_block(&item_fn.block, &mut calls, &mut seen, builtins, common_methods);

    let type_refs = extract_fn_type_refs(&item_fn.sig, builtins);
    let params = extract_params(&item_fn.sig);
    let decorators = extract_decorators(&item_fn.attrs);

    entities.push(make_entity(
        "function",
        &scoped,
        line_start,
        line_end,
        &src_text,
        calls,
        vec![],
        type_refs,
        decorators,
        vec![],
        params,
    ));
}

fn process_struct(
    source: &str,
    item_struct: &syn::ItemStruct,
    scope: &[String],
    builtins: &HashSet<&str>,
    entities: &mut Vec<Value>,
) {
    let name = item_struct.ident.to_string();
    let scoped = scoped_name(&name, scope);

    let line_start = span_line_start(item_struct.span());
    let line_end = span_line_end(item_struct.span());
    let src_text = source_text_by_lines(source, line_start, line_end);

    let decorators = extract_decorators(&item_struct.attrs);

    // Extract type refs from fields
    let mut type_refs = Vec::new();
    let mut seen = HashSet::new();
    match &item_struct.fields {
        syn::Fields::Named(fields) => {
            for field in &fields.named {
                extract_type_refs_from_type(&field.ty, &mut type_refs, &mut seen, builtins);
            }
        }
        syn::Fields::Unnamed(fields) => {
            for field in &fields.unnamed {
                extract_type_refs_from_type(&field.ty, &mut type_refs, &mut seen, builtins);
            }
        }
        syn::Fields::Unit => {}
    }

    entities.push(make_entity(
        "class",
        &scoped,
        line_start,
        line_end,
        &src_text,
        vec![],
        vec![],
        type_refs,
        decorators,
        vec![],
        vec![],
    ));
}

fn process_enum(
    source: &str,
    item_enum: &syn::ItemEnum,
    scope: &[String],
    builtins: &HashSet<&str>,
    entities: &mut Vec<Value>,
) {
    let name = item_enum.ident.to_string();
    let scoped = scoped_name(&name, scope);

    let line_start = span_line_start(item_enum.span());
    let line_end = span_line_end(item_enum.span());
    let src_text = source_text_by_lines(source, line_start, line_end);

    let decorators = extract_decorators(&item_enum.attrs);

    // Extract type refs from variant fields
    let mut type_refs = Vec::new();
    let mut seen = HashSet::new();
    for variant in &item_enum.variants {
        match &variant.fields {
            syn::Fields::Named(fields) => {
                for field in &fields.named {
                    extract_type_refs_from_type(&field.ty, &mut type_refs, &mut seen, builtins);
                }
            }
            syn::Fields::Unnamed(fields) => {
                for field in &fields.unnamed {
                    extract_type_refs_from_type(&field.ty, &mut type_refs, &mut seen, builtins);
                }
            }
            syn::Fields::Unit => {}
        }
    }

    entities.push(make_entity(
        "class",
        &scoped,
        line_start,
        line_end,
        &src_text,
        vec![],
        vec![],
        type_refs,
        decorators,
        vec![],
        vec![],
    ));
}

fn process_trait(
    source: &str,
    item_trait: &syn::ItemTrait,
    scope: &[String],
    builtins: &HashSet<&str>,
    common_methods: &HashSet<&str>,
    entities: &mut Vec<Value>,
) {
    let name = item_trait.ident.to_string();
    let scoped = scoped_name(&name, scope);

    let line_start = span_line_start(item_trait.span());
    let line_end = span_line_end(item_trait.span());
    let src_text = source_text_by_lines(source, line_start, line_end);

    let decorators = extract_decorators(&item_trait.attrs);

    // Extract supertraits as inherits
    let mut inherits = Vec::new();
    for bound in &item_trait.supertraits {
        if let syn::TypeParamBound::Trait(trait_bound) = bound {
            if let Some(last_seg) = trait_bound.path.segments.last() {
                let trait_name = last_seg.ident.to_string();
                if !builtins.contains(trait_name.as_str()) {
                    inherits.push(trait_name);
                }
            }
        }
    }

    entities.push(make_entity(
        "class",
        &scoped,
        line_start,
        line_end,
        &src_text,
        vec![],
        inherits,
        vec![],
        decorators,
        vec![],
        vec![],
    ));

    // Extract methods defined in the trait
    let trait_scope: Vec<String> = {
        let mut s = scope.to_vec();
        s.push(name.clone());
        s
    };

    for trait_item in &item_trait.items {
        if let syn::TraitItem::Fn(method) = trait_item {
            let method_name = method.sig.ident.to_string();
            let method_scoped = scoped_name(&method_name, &trait_scope);

            let method_line_start = span_line_start(method.span());
            let method_line_end = span_line_end(method.span());
            let method_src = source_text_by_lines(source, method_line_start, method_line_end);

            let mut calls = Vec::new();
            let mut seen = HashSet::new();
            if let Some(block) = &method.default {
                extract_calls_from_block(block, &mut calls, &mut seen, builtins, common_methods);
            }

            let type_refs = extract_fn_type_refs(&method.sig, builtins);
            let params = extract_params(&method.sig);
            let decorators = extract_decorators(&method.attrs);

            entities.push(make_entity(
                "function",
                &method_scoped,
                method_line_start,
                method_line_end,
                &method_src,
                calls,
                vec![],
                type_refs,
                decorators,
                vec![],
                params,
            ));
        }
    }
}

fn process_impl(
    source: &str,
    item_impl: &syn::ItemImpl,
    scope: &[String],
    builtins: &HashSet<&str>,
    common_methods: &HashSet<&str>,
    entities: &mut Vec<Value>,
) {
    // Get the type name (the Self type)
    let self_name = type_name(&item_impl.self_ty);

    // Determine if this is a trait impl
    let mut inherits = Vec::new();

    if let Some((_, trait_path, _)) = &item_impl.trait_ {
        if let Some(last_seg) = trait_path.segments.last() {
            let trait_name = last_seg.ident.to_string();
            if !builtins.contains(trait_name.as_str()) {
                inherits.push(trait_name.clone());
            }
        }
    }

    let scoped_impl = scoped_name(&self_name, scope);
    let line_start = span_line_start(item_impl.span());
    let line_end = span_line_end(item_impl.span());
    let src_text = source_text_by_lines(source, line_start, line_end);
    let decorators = extract_decorators(&item_impl.attrs);

    // Emit the impl block itself as a class entity
    entities.push(make_entity(
        "class",
        &scoped_impl,
        line_start,
        line_end,
        &src_text,
        vec![],
        inherits,
        vec![],
        decorators,
        vec![],
        vec![],
    ));

    // Process methods in the impl block
    let impl_scope: Vec<String> = {
        let mut s = scope.to_vec();
        s.push(self_name.clone());
        s
    };

    for impl_item in &item_impl.items {
        match impl_item {
            syn::ImplItem::Fn(method) => {
                let method_name = method.sig.ident.to_string();
                let method_scoped = scoped_name(&method_name, &impl_scope);

                let method_line_start = span_line_start(method.span());
                let method_line_end = span_line_end(method.span());
                let method_src = source_text_by_lines(source, method_line_start, method_line_end);

                let mut calls = Vec::new();
                let mut seen = HashSet::new();
                extract_calls_from_block(&method.block, &mut calls, &mut seen, builtins, common_methods);

                let type_refs = extract_fn_type_refs(&method.sig, builtins);
                let params = extract_params(&method.sig);
                let decorators = extract_decorators(&method.attrs);

                entities.push(make_entity(
                    "function",
                    &method_scoped,
                    method_line_start,
                    method_line_end,
                    &method_src,
                    calls,
                    vec![],
                    type_refs,
                    decorators,
                    vec![],
                    params,
                ));
            }
            syn::ImplItem::Const(item_const) => {
                let const_name = item_const.ident.to_string();
                let const_scoped = scoped_name(&const_name, &impl_scope);

                let const_line_start = span_line_start(item_const.span());
                let const_line_end = span_line_end(item_const.span());
                let const_src = source_text_by_lines(source, const_line_start, const_line_end);

                let mut type_refs = Vec::new();
                let mut seen = HashSet::new();
                extract_type_refs_from_type(&item_const.ty, &mut type_refs, &mut seen, builtins);

                entities.push(make_entity(
                    "variable",
                    &const_scoped,
                    const_line_start,
                    const_line_end,
                    &const_src,
                    vec![],
                    vec![],
                    type_refs,
                    vec![],
                    vec![],
                    vec![],
                ));
            }
            syn::ImplItem::Type(item_type) => {
                let type_alias_name = item_type.ident.to_string();
                let type_alias_scoped = scoped_name(&type_alias_name, &impl_scope);

                let type_line_start = span_line_start(item_type.span());
                let type_line_end = span_line_end(item_type.span());
                let type_src = source_text_by_lines(source, type_line_start, type_line_end);

                let mut type_refs = Vec::new();
                let mut seen = HashSet::new();
                extract_type_refs_from_type(&item_type.ty, &mut type_refs, &mut seen, builtins);

                entities.push(make_entity(
                    "variable",
                    &type_alias_scoped,
                    type_line_start,
                    type_line_end,
                    &type_src,
                    vec![],
                    vec![],
                    type_refs,
                    vec![],
                    vec![],
                    vec![],
                ));
            }
            _ => {}
        }
    }
}

fn type_name(ty: &syn::Type) -> String {
    match ty {
        syn::Type::Path(type_path) => {
            if let Some(last_seg) = type_path.path.segments.last() {
                last_seg.ident.to_string()
            } else {
                "Unknown".to_string()
            }
        }
        _ => "Unknown".to_string(),
    }
}

fn process_mod(
    source: &str,
    item_mod: &syn::ItemMod,
    scope: &[String],
    builtins: &HashSet<&str>,
    common_methods: &HashSet<&str>,
    entities: &mut Vec<Value>,
) {
    let name = item_mod.ident.to_string();
    let scoped = scoped_name(&name, scope);

    let line_start = span_line_start(item_mod.span());
    let line_end = span_line_end(item_mod.span());
    let src_text = source_text_by_lines(source, line_start, line_end);

    let decorators = extract_decorators(&item_mod.attrs);

    entities.push(make_entity(
        "module_code",
        &scoped,
        line_start,
        line_end,
        &src_text,
        vec![],
        vec![],
        vec![],
        decorators,
        vec![],
        vec![],
    ));

    // Recurse into inline module content
    if let Some((_, items)) = &item_mod.content {
        let mod_scope: Vec<String> = {
            let mut s = scope.to_vec();
            s.push(name);
            s
        };
        for item in items {
            process_item(source, item, &mod_scope, builtins, common_methods, entities);
        }
    }
}

fn process_use(
    source: &str,
    item_use: &syn::ItemUse,
    scope: &[String],
    entities: &mut Vec<Value>,
) {
    let line_start = span_line_start(item_use.span());
    let line_end = span_line_end(item_use.span());
    let src_text = source_text_by_lines(source, line_start, line_end);

    let imports = extract_imports_from_use(&item_use.tree, "");

    // Create one import entity per imported name
    for (module_path, imported_name) in &imports {
        let name = if scope.is_empty() {
            imported_name.clone()
        } else {
            format!("{}.{}", scope.join("."), imported_name)
        };

        entities.push(make_entity(
            "import",
            &name,
            line_start,
            line_end,
            &src_text,
            vec![],
            vec![],
            vec![],
            vec![],
            vec![(module_path.clone(), imported_name.clone())],
            vec![],
        ));
    }
}

fn process_type_alias(
    source: &str,
    item_type: &syn::ItemType,
    scope: &[String],
    builtins: &HashSet<&str>,
    entities: &mut Vec<Value>,
) {
    let name = item_type.ident.to_string();
    let scoped = scoped_name(&name, scope);

    let line_start = span_line_start(item_type.span());
    let line_end = span_line_end(item_type.span());
    let src_text = source_text_by_lines(source, line_start, line_end);

    let decorators = extract_decorators(&item_type.attrs);

    let mut type_refs = Vec::new();
    let mut seen = HashSet::new();
    extract_type_refs_from_type(&item_type.ty, &mut type_refs, &mut seen, builtins);

    entities.push(make_entity(
        "variable",
        &scoped,
        line_start,
        line_end,
        &src_text,
        vec![],
        vec![],
        type_refs,
        decorators,
        vec![],
        vec![],
    ));
}

fn process_const(
    source: &str,
    item_const: &syn::ItemConst,
    scope: &[String],
    builtins: &HashSet<&str>,
    entities: &mut Vec<Value>,
) {
    let name = item_const.ident.to_string();
    let scoped = scoped_name(&name, scope);

    let line_start = span_line_start(item_const.span());
    let line_end = span_line_end(item_const.span());
    let src_text = source_text_by_lines(source, line_start, line_end);

    let decorators = extract_decorators(&item_const.attrs);

    let mut type_refs = Vec::new();
    let mut seen = HashSet::new();
    extract_type_refs_from_type(&item_const.ty, &mut type_refs, &mut seen, builtins);

    entities.push(make_entity(
        "variable",
        &scoped,
        line_start,
        line_end,
        &src_text,
        vec![],
        vec![],
        type_refs,
        decorators,
        vec![],
        vec![],
    ));
}

fn process_static(
    source: &str,
    item_static: &syn::ItemStatic,
    scope: &[String],
    builtins: &HashSet<&str>,
    entities: &mut Vec<Value>,
) {
    let name = item_static.ident.to_string();
    let scoped = scoped_name(&name, scope);

    let line_start = span_line_start(item_static.span());
    let line_end = span_line_end(item_static.span());
    let src_text = source_text_by_lines(source, line_start, line_end);

    let decorators = extract_decorators(&item_static.attrs);

    let mut type_refs = Vec::new();
    let mut seen = HashSet::new();
    extract_type_refs_from_type(&item_static.ty, &mut type_refs, &mut seen, builtins);

    entities.push(make_entity(
        "variable",
        &scoped,
        line_start,
        line_end,
        &src_text,
        vec![],
        vec![],
        type_refs,
        decorators,
        vec![],
        vec![],
    ));
}

fn process_macro(
    source: &str,
    item_macro: &syn::ItemMacro,
    scope: &[String],
    entities: &mut Vec<Value>,
) {
    // macro_rules! definitions
    let name = match &item_macro.ident {
        Some(ident) => ident.to_string(),
        None => return, // Skip unnamed macro invocations at top level
    };
    let scoped = scoped_name(&name, scope);

    let line_start = span_line_start(item_macro.span());
    let line_end = span_line_end(item_macro.span());
    let src_text = source_text_by_lines(source, line_start, line_end);

    let decorators = extract_decorators(&item_macro.attrs);

    entities.push(make_entity(
        "function",
        &scoped,
        line_start,
        line_end,
        &src_text,
        vec![],
        vec![],
        vec![],
        decorators,
        vec![],
        vec![],
    ));
}

// ---------------------------------------------------------------------------
// Unit tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;

    /// Helper: parse source and return the entities array
    fn parse_entities(source: &str) -> Vec<Value> {
        let result = parse_rust(source, "test.rs");
        let map = result.as_map().unwrap();
        let ok = map.iter().find(|(k, _)| k.as_str() == Some("ok")).unwrap().1.as_bool().unwrap();
        assert!(ok, "parse failed");
        let entities = map
            .iter()
            .find(|(k, _)| k.as_str() == Some("entities"))
            .unwrap()
            .1
            .as_array()
            .unwrap()
            .clone();
        entities
    }

    /// Helper: get a field from an entity map
    fn get_field<'a>(entity: &'a Value, field: &str) -> &'a Value {
        let map = entity.as_map().unwrap();
        map.iter()
            .find(|(k, _)| k.as_str() == Some(field))
            .map(|(_, v)| v)
            .unwrap_or(&Value::Nil)
    }

    fn get_str_field(entity: &Value, field: &str) -> String {
        get_field(entity, field).as_str().unwrap_or("").to_string()
    }

    fn get_str_array(entity: &Value, field: &str) -> Vec<String> {
        get_field(entity, field)
            .as_array()
            .unwrap_or(&vec![])
            .iter()
            .filter_map(|v| v.as_str().map(|s| s.to_string()))
            .collect()
    }

    fn get_import_tuples(entity: &Value) -> Vec<(String, String)> {
        get_field(entity, "imports")
            .as_array()
            .unwrap_or(&vec![])
            .iter()
            .filter_map(|v| {
                let arr = v.as_array()?;
                if arr.len() == 2 {
                    Some((
                        arr[0].as_str()?.to_string(),
                        arr[1].as_str()?.to_string(),
                    ))
                } else {
                    None
                }
            })
            .collect()
    }

    // ── Basic function extraction ────────────────────────────────────────

    #[test]
    fn test_simple_function() {
        let source = "fn hello(name: &str) -> String {\n    format!(\"Hello, {}!\", name)\n}\n";
        let entities = parse_entities(source);

        assert_eq!(entities.len(), 1);
        assert_eq!(get_str_field(&entities[0], "entity_type"), "function");
        assert_eq!(get_str_field(&entities[0], "name"), "hello");
        assert_eq!(get_str_array(&entities[0], "params"), vec!["name"]);
    }

    #[test]
    fn test_function_with_calls() {
        let source = r#"fn process(data: &[u8]) {
    let result = compute_hash(data);
    validate(result);
}
"#;
        let entities = parse_entities(source);
        assert_eq!(entities.len(), 1);
        let calls = get_str_array(&entities[0], "calls");
        assert!(calls.contains(&"compute_hash".to_string()));
        assert!(calls.contains(&"validate".to_string()));
    }

    #[test]
    fn test_function_builtin_filtering() {
        let source = r#"fn example() {
    println!("hello");
    let v = vec![1, 2, 3];
    let s = format!("test");
    custom_func();
}
"#;
        let entities = parse_entities(source);
        assert_eq!(entities.len(), 1);
        let calls = get_str_array(&entities[0], "calls");
        // Builtins should be filtered out
        assert!(!calls.contains(&"println".to_string()));
        assert!(!calls.contains(&"vec".to_string()));
        assert!(!calls.contains(&"format".to_string()));
        // Custom function should remain
        assert!(calls.contains(&"custom_func".to_string()));
    }

    // ── Struct extraction ────────────────────────────────────────────────

    #[test]
    fn test_struct() {
        let source = r#"#[derive(Debug, Clone)]
struct MyConfig {
    name: String,
    value: CustomType,
}
"#;
        let entities = parse_entities(source);
        assert_eq!(entities.len(), 1);
        assert_eq!(get_str_field(&entities[0], "entity_type"), "class");
        assert_eq!(get_str_field(&entities[0], "name"), "MyConfig");
        let type_refs = get_str_array(&entities[0], "type_refs");
        assert!(type_refs.contains(&"CustomType".to_string()));
        // String is a builtin, should be filtered
        assert!(!type_refs.contains(&"String".to_string()));
        let decorators = get_str_array(&entities[0], "decorators");
        assert!(decorators.iter().any(|d| d.starts_with("derive(")));
    }

    // ── Enum extraction ─────────────────────────────────────────────────

    #[test]
    fn test_enum() {
        let source = r#"enum Shape {
    Circle(f64),
    Rectangle { width: f64, height: f64 },
    Point,
}
"#;
        let entities = parse_entities(source);
        assert_eq!(entities.len(), 1);
        assert_eq!(get_str_field(&entities[0], "entity_type"), "class");
        assert_eq!(get_str_field(&entities[0], "name"), "Shape");
    }

    // ── Trait extraction ────────────────────────────────────────────────

    #[test]
    fn test_trait_with_supertrait() {
        let source = r#"trait Drawable: Renderable {
    fn draw(&self);
    fn area(&self) -> f64;
}
"#;
        let entities = parse_entities(source);
        // Should have: trait itself + 2 methods
        assert!(entities.len() >= 1);
        let trait_entity = &entities[0];
        assert_eq!(get_str_field(trait_entity, "entity_type"), "class");
        assert_eq!(get_str_field(trait_entity, "name"), "Drawable");
        let inherits = get_str_array(trait_entity, "inherits");
        assert!(inherits.contains(&"Renderable".to_string()));

        // Methods should be scoped as "Drawable.draw", "Drawable.area"
        let method_names: Vec<String> = entities[1..]
            .iter()
            .map(|e| get_str_field(e, "name"))
            .collect();
        assert!(method_names.contains(&"Drawable.draw".to_string()));
        assert!(method_names.contains(&"Drawable.area".to_string()));
    }

    // ── Impl block extraction ───────────────────────────────────────────

    #[test]
    fn test_impl_block() {
        let source = r#"struct Foo;

impl Foo {
    fn new() -> Self {
        Foo
    }

    fn process(&self, data: &[u8]) -> Result<(), Error> {
        compute(data)
    }
}
"#;
        let entities = parse_entities(source);
        // Should have: struct Foo, impl Foo, Foo.new, Foo.process
        assert!(entities.len() >= 3);

        // Find the process method
        let process = entities
            .iter()
            .find(|e| get_str_field(e, "name") == "Foo.process")
            .expect("should find Foo.process");
        assert_eq!(get_str_field(process, "entity_type"), "function");
        let params = get_str_array(process, "params");
        assert_eq!(params, vec!["data"]);
        let calls = get_str_array(process, "calls");
        assert!(calls.contains(&"compute".to_string()));
    }

    #[test]
    fn test_trait_impl() {
        let source = r#"struct MyStruct;

impl MyTrait for MyStruct {
    fn do_thing(&self) {
        helper();
    }
}
"#;
        let entities = parse_entities(source);
        // Find the impl block entity
        let impl_entity = entities
            .iter()
            .find(|e| {
                get_str_field(e, "entity_type") == "class"
                    && get_str_field(e, "name") == "MyStruct"
                    && !get_str_array(e, "inherits").is_empty()
            })
            .expect("should find impl entity with inherits");
        let inherits = get_str_array(impl_entity, "inherits");
        assert!(inherits.contains(&"MyTrait".to_string()));

        // Method should be scoped
        let method = entities
            .iter()
            .find(|e| get_str_field(e, "name") == "MyStruct.do_thing")
            .expect("should find MyStruct.do_thing");
        assert_eq!(get_str_field(method, "entity_type"), "function");
    }

    // ── Module extraction ───────────────────────────────────────────────

    #[test]
    fn test_inline_module() {
        let source = r#"mod utils {
    fn helper() -> i32 {
        42
    }
}
"#;
        let entities = parse_entities(source);
        // Should have: module + function inside module
        assert!(entities.len() >= 2);

        let mod_entity = entities
            .iter()
            .find(|e| get_str_field(e, "entity_type") == "module_code")
            .expect("should find module");
        assert_eq!(get_str_field(mod_entity, "name"), "utils");

        let fn_entity = entities
            .iter()
            .find(|e| get_str_field(e, "entity_type") == "function")
            .expect("should find function");
        assert_eq!(get_str_field(fn_entity, "name"), "utils.helper");
    }

    // ── Use/import extraction ───────────────────────────────────────────

    #[test]
    fn test_use_simple() {
        let source = "use std::io::Read;\n";
        let entities = parse_entities(source);
        assert_eq!(entities.len(), 1);
        assert_eq!(get_str_field(&entities[0], "entity_type"), "import");
        assert_eq!(get_str_field(&entities[0], "name"), "Read");
        let imports = get_import_tuples(&entities[0]);
        assert_eq!(imports, vec![("std::io".to_string(), "Read".to_string())]);
    }

    #[test]
    fn test_use_group() {
        let source = "use std::collections::{HashMap, HashSet};\n";
        let entities = parse_entities(source);
        assert_eq!(entities.len(), 2);
        let names: Vec<String> = entities.iter().map(|e| get_str_field(e, "name")).collect();
        assert!(names.contains(&"HashMap".to_string()));
        assert!(names.contains(&"HashSet".to_string()));
    }

    #[test]
    fn test_use_glob() {
        let source = "use std::io::prelude::*;\n";
        let entities = parse_entities(source);
        assert_eq!(entities.len(), 1);
        let imports = get_import_tuples(&entities[0]);
        assert_eq!(
            imports,
            vec![("std::io::prelude".to_string(), "*".to_string())]
        );
    }

    // ── Type alias, const, static ───────────────────────────────────────

    #[test]
    fn test_type_alias() {
        let source = "type MyResult<T> = Result<T, MyError>;\n";
        let entities = parse_entities(source);
        assert_eq!(entities.len(), 1);
        assert_eq!(get_str_field(&entities[0], "entity_type"), "variable");
        assert_eq!(get_str_field(&entities[0], "name"), "MyResult");
        let type_refs = get_str_array(&entities[0], "type_refs");
        assert!(type_refs.contains(&"MyError".to_string()));
    }

    #[test]
    fn test_const() {
        let source = "const MAX_SIZE: usize = 1024;\n";
        let entities = parse_entities(source);
        assert_eq!(entities.len(), 1);
        assert_eq!(get_str_field(&entities[0], "entity_type"), "variable");
        assert_eq!(get_str_field(&entities[0], "name"), "MAX_SIZE");
    }

    #[test]
    fn test_static() {
        let source = "static COUNTER: AtomicU64 = AtomicU64::new(0);\n";
        let entities = parse_entities(source);
        assert_eq!(entities.len(), 1);
        assert_eq!(get_str_field(&entities[0], "entity_type"), "variable");
        assert_eq!(get_str_field(&entities[0], "name"), "COUNTER");
        let type_refs = get_str_array(&entities[0], "type_refs");
        assert!(type_refs.contains(&"AtomicU64".to_string()));
    }

    // ── Macro definition ────────────────────────────────────────────────

    #[test]
    fn test_macro_rules() {
        let source = r#"macro_rules! my_macro {
    ($x:expr) => { $x + 1 };
}
"#;
        let entities = parse_entities(source);
        assert_eq!(entities.len(), 1);
        assert_eq!(get_str_field(&entities[0], "entity_type"), "function");
        assert_eq!(get_str_field(&entities[0], "name"), "my_macro");
    }

    // ── Hash computation ────────────────────────────────────────────────

    #[test]
    fn test_hash_format() {
        let entities = parse_entities("fn foo() {}\n");
        assert_eq!(entities.len(), 1);
        let sig_hash = get_str_field(&entities[0], "signature_hash");
        let struct_hash = get_str_field(&entities[0], "structure_hash");
        // SHA256[:12] hex = 12 hex chars
        assert_eq!(sig_hash.len(), 12);
        assert_eq!(struct_hash.len(), 12);
        // Should be different since name replacement changes the text
        assert_ne!(sig_hash, struct_hash);
    }

    // ── Type ref extraction ─────────────────────────────────────────────

    #[test]
    fn test_type_refs_in_signature() {
        let source = r#"fn transform(input: CustomInput) -> CustomOutput {
    todo!()
}
"#;
        let entities = parse_entities(source);
        assert_eq!(entities.len(), 1);
        let type_refs = get_str_array(&entities[0], "type_refs");
        assert!(type_refs.contains(&"CustomInput".to_string()));
        assert!(type_refs.contains(&"CustomOutput".to_string()));
    }

    #[test]
    fn test_type_refs_builtin_filtering() {
        let source = "fn example(x: Vec<String>, y: Option<CustomType>) -> Result<(), MyError> {}\n";
        let entities = parse_entities(source);
        assert_eq!(entities.len(), 1);
        let type_refs = get_str_array(&entities[0], "type_refs");
        // Builtins like Vec, String, Option, Result should be filtered
        assert!(!type_refs.contains(&"Vec".to_string()));
        assert!(!type_refs.contains(&"String".to_string()));
        assert!(!type_refs.contains(&"Option".to_string()));
        assert!(!type_refs.contains(&"Result".to_string()));
        // Custom types should remain
        assert!(type_refs.contains(&"CustomType".to_string()));
        assert!(type_refs.contains(&"MyError".to_string()));
    }

    // ── Decorator/attribute extraction ──────────────────────────────────

    #[test]
    fn test_attributes() {
        let source = r#"#[test]
fn test_something() {
    assert_eq!(1, 1);
}
"#;
        let entities = parse_entities(source);
        assert_eq!(entities.len(), 1);
        let decorators = get_str_array(&entities[0], "decorators");
        assert!(decorators.contains(&"test".to_string()));
    }

    // ── Empty / error cases ─────────────────────────────────────────────

    #[test]
    fn test_empty_source() {
        let result = parse_rust("", "test.rs");
        let map = result.as_map().unwrap();
        let ok = map
            .iter()
            .find(|(k, _)| k.as_str() == Some("ok"))
            .unwrap()
            .1
            .as_bool()
            .unwrap();
        assert!(ok);
        let entities = map
            .iter()
            .find(|(k, _)| k.as_str() == Some("entities"))
            .unwrap()
            .1
            .as_array()
            .unwrap();
        assert!(entities.is_empty());
    }

    #[test]
    fn test_invalid_syntax() {
        let result = parse_rust("fn invalid(", "test.rs");
        let map = result.as_map().unwrap();
        let ok = map
            .iter()
            .find(|(k, _)| k.as_str() == Some("ok"))
            .unwrap()
            .1
            .as_bool()
            .unwrap();
        assert!(!ok);
    }

    // ── Method call filtering ───────────────────────────────────────────

    #[test]
    fn test_common_method_filtering() {
        let source = r#"fn example() {
    let v = Vec::new();
    v.push(1);
    v.iter().collect::<Vec<_>>();
    custom_call();
}
"#;
        let entities = parse_entities(source);
        let calls = get_str_array(&entities[0], "calls");
        // Common methods should be filtered
        assert!(!calls.contains(&"push".to_string()));
        assert!(!calls.contains(&"iter".to_string()));
        assert!(!calls.contains(&"collect".to_string()));
        assert!(!calls.contains(&"new".to_string()));
        // Custom function remains
        assert!(calls.contains(&"custom_call".to_string()));
    }

    // ── Complex real-world example ──────────────────────────────────────

    #[test]
    fn test_complex_file() {
        let source = r#"use std::io::Read;
use crate::config::Settings;

const VERSION: &str = "1.0";

#[derive(Debug)]
struct Server {
    config: Settings,
    port: u16,
}

impl Server {
    pub fn new(config: Settings) -> Self {
        Server { config, port: 8080 }
    }

    pub fn start(&self) {
        initialize_logging();
        self.bind();
    }
}

trait Handler {
    fn handle(&self, request: Request) -> Response;
}

impl Handler for Server {
    fn handle(&self, request: Request) -> Response {
        process_request(request)
    }
}

fn main() {
    let server = Server::new(Settings::default());
    server.start();
}
"#;
        let entities = parse_entities(source);

        // Check we have all expected entity types
        let types: Vec<String> = entities
            .iter()
            .map(|e| get_str_field(e, "entity_type"))
            .collect();
        assert!(types.contains(&"import".to_string()));
        assert!(types.contains(&"variable".to_string()));
        assert!(types.contains(&"class".to_string()));
        assert!(types.contains(&"function".to_string()));

        // Check scoped method names
        let names: Vec<String> = entities
            .iter()
            .map(|e| get_str_field(e, "name"))
            .collect();
        assert!(names.contains(&"Server.new".to_string()));
        assert!(names.contains(&"Server.start".to_string()));
        assert!(names.contains(&"Server.handle".to_string()));
        assert!(names.contains(&"main".to_string()));

        // Check trait impl has inherits
        let handler_impl = entities
            .iter()
            .find(|e| {
                get_str_field(e, "entity_type") == "class"
                    && !get_str_array(e, "inherits").is_empty()
                    && get_str_array(e, "inherits").contains(&"Handler".to_string())
            });
        assert!(handler_impl.is_some());

        // Check calls in start method
        let start = entities
            .iter()
            .find(|e| get_str_field(e, "name") == "Server.start")
            .unwrap();
        let calls = get_str_array(start, "calls");
        assert!(calls.contains(&"initialize_logging".to_string()));
    }

    // ── Line numbers ────────────────────────────────────────────────────

    #[test]
    fn test_line_numbers() {
        let source = "fn first() {}\n\nfn second() {}\n";
        let entities = parse_entities(source);
        assert_eq!(entities.len(), 2);

        let first_start = get_field(&entities[0], "line_start").as_i64().unwrap();
        assert_eq!(first_start, 1);

        let second_start = get_field(&entities[1], "line_start").as_i64().unwrap();
        assert_eq!(second_start, 3);
    }

    // ── Async function ──────────────────────────────────────────────────

    #[test]
    fn test_async_function() {
        let source = r#"async fn fetch_data(url: &str) -> MyResult {
    let client = create_client();
    client.get(url).await
}
"#;
        let entities = parse_entities(source);
        assert_eq!(entities.len(), 1);
        assert_eq!(get_str_field(&entities[0], "entity_type"), "function");
        assert_eq!(get_str_field(&entities[0], "name"), "fetch_data");
        let calls = get_str_array(&entities[0], "calls");
        assert!(calls.contains(&"create_client".to_string()));
    }

    // ── Generic trait bounds as type_refs ────────────────────────────────

    #[test]
    fn test_generic_bounds_type_refs() {
        let source = "fn process<T: Serialize + MyTrait>(item: T) {}\n";
        let entities = parse_entities(source);
        assert_eq!(entities.len(), 1);
        let type_refs = get_str_array(&entities[0], "type_refs");
        assert!(type_refs.contains(&"Serialize".to_string()));
        assert!(type_refs.contains(&"MyTrait".to_string()));
    }
}
